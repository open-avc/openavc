"""What a command's window hears from the device while it is open.

A command's window runs from the moment it is sent until it closes
(``audit/commands.py`` decides when). While it is open the audit keeps, on the
command's own record: every status value that changed, each error the driver
published for the device (``device.error``; a response rule that failed on a
reply is the run's contract event instead), each time the connection
dropped and came back, and every ``last_error`` the driver wrote, a rewrite of
the same text included. Each error and error write also keeps its
``position``, how many traffic entries the observer had heard when it came,
which places it against the requests sent around it exactly
(``audit/exchange.py``).

What the window heard is judged whole, however much of a long or chatty audit
the report keeps. :class:`WindowRecord` follows the observer while the window
is open and hears every entry and contract event, kept for the report or not,
each by the observer's number: every message sent, how many came back, and
each contract event counted. Each status value's changes are folded
(``CommandTrial.moves``: what it read before its first change and after its
last, how many times) however many there were; ``changes`` itself, the
report's copy, keeps the first ``CHANGES_KEPT``.

Four answers are the record's, and every verdict a window reaches asks it
rather than reading traffic or the store itself. Each places by position
(the observer's number for traffic, the store's write number for a status
value), never by the clock, and asks ``audit/exchange.py`` which message was
the window's own:

- :meth:`WindowRecord.sent`: did the window's own message go out, before the
  driver's call returned or within ``SEND_GRACE_SECONDS`` after it (a send
  the driver finishes just after its call). A command that returned success
  while it did not is the gate nothing else catches; a refusal that did not
  has nothing on the device to watch; a failed setting write that did may
  still have changed the setting.
- :meth:`WindowRecord.heard_back`: did anything come back after the window's
  own message. A reply heard before it answers what the driver sent earlier
  (a poll already on the way), never the command.
- :meth:`WindowRecord.reported`: which of the device's status values were
  written since the driver's call returned (a reply on its way when the
  command was sent can carry the old value), a value written again
  included; for a setting write's record, which ends at its call, since it
  opened.
- :meth:`WindowRecord.answered_with`: which of the device's status values
  were written since the window opened, as the command was sent, a value
  written again included: what a status query was answered with, its reply
  during the driver's call included (a query may send more than one
  request). A reply the driver wrote nothing from answered nothing, whatever
  the value already read.

A window has three states: ``sending`` until the driver's call returns,
``watching`` while it is open, ``done`` once it has closed. Nothing is heard
once it is done, even before the listener is closed: stopping the audit can
close a command's window before its watch has unwound.

A raise while hearing is the window's own failure. What calls these handlers
(the event bus, the state store, the traffic recorder, the driver's own
write) would log it or take it as its own, and the window would then be
judged on a record that stopped part-way. Each handler goes through the
session's ``guard_callback`` instead, and the first raise is the record's
``failure``: the commands step closes that window with it.

A command that restarts the device (``restarts_device_for``) ends
``after_reconnect_seconds`` after the driver is first back, never later than
it would have.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from openavc.audit.changes import fold_change
from openavc.audit.exchange import own_send_index
from openavc.audit.observe import EVENT_DETAIL_KEPT, recorded
from openavc.core.device_traffic import RX, TX
from openavc.drivers.reply_guard import REPLY_PROBLEM_SOURCES

if TYPE_CHECKING:
    from openavc.audit.commands import CommandTrial
    from openavc.audit.observe import ContractEvent
    from openavc.core.device_traffic import TrafficEntry

SENDING = "sending"
WATCHING = "watching"
DONE = "done"

# State changes a window's record keeps for the report.
CHANGES_KEPT = 500
# How long after the driver's call returned its own message may still go out:
# a send the driver finishes writing just after its call.
SEND_GRACE_SECONDS = 0.5
# The traffic recorder's note naming a file a command took or handed back,
# written as the platform hands the driver the file: not a byte on the wire.
FILE_NOTE_CHANNEL = "file"

# ``AuditSession.guard_callback``: a handler, its raise handed to ``fails``.
Guard = Callable[..., Callable[..., Any]]


class WindowRecord:
    """What the observer heard while one window was open, each entry by the
    observer's number: every message sent (raw chunks and file notes left
    out), how many came back, and each contract event's kind counted, the
    first ``EVENT_DETAIL_KEPT`` of each kept. Nothing a streaming device
    sends is kept here but its count, so a window holds what its own
    verdicts read.

    ``sandbox`` is the audit's: its observer numbers the traffic, its state
    store the writes. ``traffic_from`` is the observer's count when the
    window opened, ``traffic_to`` when it closed (None while open): the
    report's copy of the window's traffic is the kept entries between them
    (:meth:`kept_frames`). ``returned`` is the observer's count as the
    driver's call returned (:meth:`call_returned`; None until then, and for
    a setting write's record, which ends at its call). ``guard`` is the
    session's ``guard_callback``; ``failure`` is the first raise while
    hearing (:meth:`fail`)."""

    def __init__(self, sandbox: Any, guard: Guard) -> None:
        observer = sandbox.observer
        self.sandbox = sandbox
        self.observer = observer
        self.traffic_from = observer.heard
        self.traffic_to: int | None = None
        self.returned: int | None = None
        self.returned_at: float | None = None
        # The store's write number as the window opened and as the call
        # returned: what the device reported is what was written after.
        self.writes_from = sandbox.state.seq
        self.writes_returned: int | None = None
        self.sends: list[tuple[int, "TrafficEntry"]] = []
        # How many replies had come as each send went out, in ``sends``' order.
        self._received_before: list[int] = []
        self.received = 0
        self.event_counts: dict[str, int] = {}
        self.events: list["ContractEvent"] = []
        self.failure: BaseException | None = None
        # What the observer calls.
        self.hear_entry = guard(self._hear_entry, fails=self.fail)
        self.hear_event = guard(self._hear_event, fails=self.fail)
        observer.follow(self)

    def fail(self, exc: BaseException) -> None:
        """Hearing raised, so this record is not the whole window (the first
        raise is kept; later ones are only logged)."""
        if self.failure is None:
            self.failure = exc

    def _hear_entry(self, number: int, entry: "TrafficEntry") -> None:
        if entry.chunk:
            return
        if entry.direction == TX and entry.channel != FILE_NOTE_CHANNEL:
            self.sends.append((number, entry))
            self._received_before.append(self.received)
        elif entry.direction == RX:
            self.received += 1

    def _hear_event(self, _number: int, event: "ContractEvent") -> None:
        count = self.event_counts.get(event.kind, 0) + 1
        self.event_counts[event.kind] = count
        if count <= EVENT_DETAIL_KEPT:
            self.events.append(event)

    def call_returned(self, at: float) -> None:
        """The driver's call is over (``at``): where the traffic and the
        store stood (once; later calls change nothing)."""
        if self.returned is None:
            self.returned = self.observer.heard
            self.returned_at = at
            self.writes_returned = self.sandbox.state.seq

    def close(self) -> None:
        """Stop hearing (once; later calls change nothing)."""
        if self.traffic_to is None:
            self.traffic_to = self.observer.heard
            self.observer.unfollow(self)

    # -- the window's four answers -----------------------------------------------

    def sent(self) -> bool:
        """Did the window's own message go out: before the driver's call
        returned (every send so far while it has not), or the first after it
        within ``SEND_GRACE_SECONDS``? A poll the driver sends once that
        moment has passed is never the window's."""
        index = own_send_index(self)
        if index is None:
            return False
        number, entry = self.sends[index]
        if self.returned is None or number < self.returned:
            return True
        return entry.t <= (self.returned_at or 0.0) + SEND_GRACE_SECONDS

    def may_have_sent(self) -> bool:
        """Could the window's own message have gone out? A record that broke
        part-way cannot say it did not, so what the audit changed is still
        put back."""
        return self.failure is not None or self.sent()

    def heard_back(self) -> bool:
        """Did anything come back after the window's own message?"""
        index = own_send_index(self)
        if index is None:
            return False
        return self.received > self._received_before[index]

    def reported(self) -> set[str]:
        """The device's status values (without the ``device.<id>.`` prefix)
        written since the driver's call returned, or since the window opened
        when its return is not marked, a value written again included."""
        since = self.writes_returned if self.writes_returned is not None else self.writes_from
        return self.sandbox.written_after(since)

    def answered_with(self) -> set[str]:
        """The device's status values (without the ``device.<id>.`` prefix)
        written since the window opened, a value written again included."""
        return self.sandbox.written_after(self.writes_from)

    # -- the report's copy ---------------------------------------------------------

    def kept_frames(self) -> list["TrafficEntry"]:
        """The report's copy of the window's traffic, raw chunks left out:
        every entry the observer kept from the window's open to its close."""
        return [e for e in self.observer.kept(self.traffic_from, self.traffic_to) if not e.chunk]


class WindowListener:
    """Hears the device for one command's window, from creation until
    :meth:`close`."""

    def __init__(
        self, trial: "CommandTrial", sandbox: Any, *, guard: Guard, after_reconnect_seconds: float,
    ) -> None:
        self.trial = trial
        self.sandbox = sandbox
        self.after_reconnect_seconds = after_reconnect_seconds
        self._prefix = f"device.{sandbox.device_id}."
        device_id = sandbox.device_id
        heard = trial.heard = WindowRecord(sandbox, guard)
        self._subscription = sandbox.state.subscribe(
            f"{self._prefix}*", guard(self._on_state, fails=heard.fail),
        )
        self._handlers = [
            sandbox.events.on(f"device.error.{device_id}", guard(self._on_error, fails=heard.fail)),
            sandbox.events.on(f"device.disconnected.{device_id}", guard(self._on_gone, fails=heard.fail)),
            sandbox.events.on(f"device.connected.{device_id}", guard(self._on_back, fails=heard.fail)),
        ]
        # The store hands over every last_error write, a rewrite of the same
        # text included, which a subscriber to changes never hears.
        self._hear_error_write = guard(self._on_error_write, fails=heard.fail)
        sandbox.state.follow_error_writes(self._hear_error_write)

    def close(self) -> None:
        """Stop hearing."""
        self.trial.heard.close()
        self.sandbox.state.unfollow_error_writes(self._hear_error_write)
        self.sandbox.state.unsubscribe(self._subscription)
        for handler in self._handlers:
            self.sandbox.events.off(handler)

    def _on_error_write(self, t: float, key: str, value: Any, position: int) -> None:
        """Every ``last_error`` the driver wrote for the device itself while
        the window was open."""
        if key == f"{self._prefix}last_error":
            self.trial.error_writes.append(
                {"t": t, "error": recorded(value), "position": position},
            )

    def _on_state(self, key: str, old: Any, new: Any, _source: str = "") -> None:
        trial = self.trial
        if trial.status == DONE:
            return
        change = {
            "t": time.time(), "key": key.removeprefix(self._prefix),
            "old": recorded(old), "new": recorded(new),
        }
        if len(trial.changes) < CHANGES_KEPT:
            trial.changes.append(change)
        fold_change(trial.moves, change)

    def _on_error(self, _event: str, payload: Any = None) -> None:
        if self.trial.status == DONE:
            return
        if isinstance(payload, dict) and payload.get("source") in REPLY_PROBLEM_SOURCES:
            # The driver's own reading of a reply failing, not the device
            # refusing the command: the run counts it as a contract event.
            return
        error = payload.get("error") if isinstance(payload, dict) else payload
        self.trial.device_errors.append({
            "t": time.time(), "error": str(error or ""),
            "position": self.sandbox.observer.heard,
        })

    def _on_gone(self, _event: str, _payload: Any = None) -> None:
        trial = self.trial
        if trial.status == DONE:
            return
        now = time.time()
        if trial.went_away_at is None:
            trial.went_away_at = now
        if not _drop_open(trial):
            trial.gone_and_back.append([now, None])

    def _on_back(self, _event: str, _payload: Any = None) -> None:
        trial = self.trial
        if trial.status == DONE or not trial.gone_and_back:
            return
        if _drop_open(trial):
            trial.gone_and_back[-1][1] = time.time()
        if trial.back_at is None:
            self._first_back()

    def _first_back(self) -> None:
        trial = self.trial
        trial.back_at = time.time()
        if trial.declared.get("restarts_device_for") and trial.ends_at is not None:
            trial.ends_at = min(trial.ends_at, trial.back_at + self.after_reconnect_seconds)


def _drop_open(trial: "CommandTrial") -> bool:
    """Is the window's latest drop still waiting for the driver to come back?"""
    return bool(trial.gone_and_back) and trial.gone_and_back[-1][1] is None


def drops_seen(trial: "CommandTrial") -> list[dict[str, Any]]:
    """Each drop in the window, seconds after the send, and how long the
    driver took to come back (None when it had not)."""
    return [
        {
            "after": round(gone - trial.sent_at, 1),
            "back_after": round(again - gone, 1) if again else None,
        }
        for gone, again in trial.gone_and_back
    ]


def restart_seen(trial: "CommandTrial") -> dict[str, Any]:
    """How a declared restart went: when the device went and came back,
    timed from the send, and whether that was inside the declared window."""
    declared = trial.declared["restarts_device_for"]
    went, back = trial.went_away_at, trial.back_at
    return {
        "declared_seconds": declared,
        "went_away_after": round(went - trial.sent_at, 1) if went else None,
        "back_after": round(back - trial.sent_at, 1) if back else None,
        "away_for": round(back - went, 1) if went and back else None,
        "within_declared": (back - trial.sent_at) <= declared if back else None,
    }
