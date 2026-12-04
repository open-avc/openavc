"""
OpenAVC Cloud: THE rule for what the agent keeps of the alerts it raises,
until the cloud has them.

The alert monitor (``cloud/alert_monitor.py``) is the one holder of what it
raises. Each raised alert is a record, in the order raised: its raise message,
built when it was raised, and once it clears, its clear. Its messages are
numbered and signed by ``CloudAgent.send_owned``, which buffers nothing, so
the sequencer's buffer never holds an alert twice and its evictions cannot
drop one.

When a message leaves:

* **an ack** (``acknowledged``) delivers every message sent at or below it;
  a record leaves once each part it holds is delivered;
* **a not_taken** (``not_taken``) sends the message it names back to waiting,
  not to go again before the wait it gives;
* **the end of a connection** (``connection_ended``) sends back to waiting
  every message sent on it and not acked, since its number belonged to a
  session that is gone;
* **a raise that clears before the cloud has it** goes out carrying its clear
  (``resolved_at`` and ``resolved_reason``), and the clear is not sent apart,
  so the cloud can store it as history when it first sees it;
* **too large for the wire** (``never``) drops the record; the monitor raises
  that alert again when its reading next tells it to;
* **a person's resolve in the cloud** (``drop``, from ``alert_forget``) drops
  the record of an alert still open here: the cloud has its raise already.

The cap is ``MAX_RECORDS``, newest kept: over it, the oldest record whose alert
has cleared goes first, since history is worth the least, and only when none
has cleared the oldest open one, which the monitor then raises again. A
restart loses what is held (it is in memory, as decided): the re-raise at the
next start covers whatever is still wrong, losing only its first time.

The monitor's two latest-wins messages, the monitors manifest and the set of
alerts open here, each take one slot a newer one replaces; the manifest goes
first and the set last, read as it goes, so it names what is open then.

What goes is paced (``PACE_PER_MINUTE``): the cloud takes 30 alerts a minute
from a system and refuses the rest, so a drain of what was held while offline
never spends the minute a help request needs, which goes outside this outbox.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from openavc.cloud.protocol import ACTIVE_ALERTS, ALERT, ALERT_RESOLVED, MONITORS
from openavc.utils.logger import get_logger

log = get_logger(__name__)

class Refused(Enum):
    """Why ``CloudAgent.send_owned`` did not send a message."""

    LATER = "later"   # not connected, or throttled: it goes again in its turn
    NEVER = "never"   # too large for the wire: it never will


LATER = Refused.LATER
NEVER = Refused.NEVER

#: What numbers, signs and sends one message: ``CloudAgent.send_owned``.
SendOwned = Callable[[str, dict[str, Any]], Awaitable["int | Refused"]]

#: How many raised alerts are held at most.
MAX_RECORDS = 200

#: How many messages go in any minute, under the cloud's 30 alerts a minute.
PACE_PER_MINUTE = 25
_PACE_WINDOW_SECONDS = 60.0


@dataclass
class _Part:
    """One message: its payload, the sequence it went out under on this
    connection (None while waiting), and the wait a not_taken gave it."""

    msg_type: str
    payload: dict[str, Any]
    seq: int | None = None
    delivered: bool = False
    not_before: float = 0.0

    def waiting(self, now: float) -> bool:
        return not self.delivered and self.seq is None and self.not_before <= now


@dataclass
class _Record:
    """One raised alert: its raise until delivered, and its clear once it clears."""

    alert_id: str
    raised: _Part | None
    clear: _Part | None = None

    def parts(self) -> tuple[_Part, ...]:
        return tuple(p for p in (self.raised, self.clear) if p is not None)

    @property
    def done(self) -> bool:
        return all(p.delivered for p in self.parts())

    @property
    def is_open(self) -> bool:
        return self.clear is None

    @property
    def raise_owed(self) -> bool:
        return self.raised is not None and not self.raised.delivered


@dataclass(frozen=True)
class Outgoing:
    """A message due to go: its type, its payload, and the parts it carries."""

    msg_type: str
    payload: dict[str, Any]
    parts: tuple[_Part, ...]
    alert_id: str | None = None
    connection: int = 0


class AlertOutbox:
    """What the agent keeps of its raised alerts (the module docstring has the rule)."""

    def __init__(self, active_set: Callable[[], dict[str, Any]]) -> None:
        self._active_set_payload = active_set
        self._records: list[_Record] = []
        self._manifest: _Part | None = None
        self._active_set: _Part | None = None
        self._sent_at: deque[float] = deque()
        # Which connection a message was due on: one whose connection ended
        # while it was being sent is not marked sent (``sent``).
        self._connection = 0

    def __len__(self) -> int:
        return len(self._records)

    def held_ids(self) -> list[str]:
        """The alerts held, oldest first."""
        return [r.alert_id for r in self._records]

    # --- What the monitor hands over ---

    def hold(self, msg_type: str, payload: dict[str, Any]) -> list[str]:
        """Hold a message the monitor built; answer the open alerts the cap dropped."""
        if msg_type == ALERT:
            return self.raised(payload)
        if msg_type == ALERT_RESOLVED:
            return self.cleared(str(payload.get("alert_id", "")), payload)
        if msg_type == MONITORS:
            self.manifest(payload)
        else:
            self.active_set()
        return []

    def raised(self, payload: dict[str, Any]) -> list[str]:
        """Hold an alert's raise; answer the open alerts the cap dropped."""
        self._records.append(_Record(str(payload.get("alert_id", "")), _Part(ALERT, payload)))
        return self._trim()

    def cleared(self, alert_id: str, payload: dict[str, Any]) -> list[str]:
        """Hold an alert's clear; answer the open alerts the cap dropped."""
        clear = _Part(ALERT_RESOLVED, payload)
        record = self._find(alert_id)
        if record is None:
            self._records.append(_Record(alert_id, None, clear))
        else:
            record.clear = clear
        return self._trim()

    def manifest(self, payload: dict[str, Any]) -> None:
        """Hold the monitors manifest, replacing one not yet delivered."""
        self._manifest = _Part(MONITORS, payload)

    def active_set(self) -> None:
        """Hold the set of alerts open here, read when it goes."""
        self._active_set = _Part(ACTIVE_ALERTS, {})

    # --- Sending ---

    async def send(self, send_owned: SendOwned) -> list[str]:
        """Send what is due, in order, until the agent answers ``LATER`` (no
        connection, or the cloud has the type backing off). A message too
        large for the wire (``NEVER``) is dropped; answers the open alerts it
        dropped, which the monitor raises again when their reading tells it to."""
        dropped: list[str] = []
        for item in self.due(time.monotonic()):
            try:
                answer = await send_owned(item.msg_type, item.payload)
            except Exception:
                # Catch-all: it goes again in its turn; the send loop must not die.
                log.exception(f"Alert monitor: failed to send {item.msg_type}")
                break
            if answer is LATER:
                break
            if answer is NEVER:
                dropped += filter(None, [self.never(item)])
                continue
            self.sent(item, answer, time.monotonic())
        return dropped

    def due(self, now: float) -> list[Outgoing]:
        """The messages waiting to go, in order, as many as the pace allows."""
        out: list[Outgoing] = []
        if self._manifest is not None and self._manifest.waiting(now):
            out.append(Outgoing(MONITORS, self._manifest.payload, (self._manifest,)))
        for record in self._records:
            item = self._due_of(record, now)
            if item is not None:
                out.append(item)
        if self._active_set is not None and self._active_set.waiting(now):
            out.append(Outgoing(ACTIVE_ALERTS, self._active_set_payload(), (self._active_set,)))
        return [replace(item, connection=self._connection) for item in out[: self._room(now)]]

    @staticmethod
    def _due_of(record: _Record, now: float) -> Outgoing | None:
        """A record's message due now: its raise (carrying its clear once it has
        one) until the raise has gone on this connection, then its clear."""
        raised, clear = record.raised, record.clear
        if record.raise_owed and raised.seq is None:
            if raised.not_before > now:
                return None
            if clear is None:
                return Outgoing(ALERT, raised.payload, (raised,), record.alert_id)
            payload = {
                **raised.payload,
                "resolved_at": clear.payload.get("resolved_at"),
                "resolved_reason": clear.payload.get("reason"),
            }
            carried = clear.seq is None and not clear.delivered
            return Outgoing(ALERT, payload, (raised, clear) if carried else (raised,), record.alert_id)
        if clear is not None and clear.waiting(now):
            return Outgoing(ALERT_RESOLVED, clear.payload, (clear,), record.alert_id)
        return None

    def _room(self, now: float) -> int:
        while self._sent_at and now - self._sent_at[0] >= _PACE_WINDOW_SECONDS:
            self._sent_at.popleft()
        return max(0, PACE_PER_MINUTE - len(self._sent_at))

    def sent(self, item: Outgoing, seq: int, now: float) -> None:
        """The message went out under this sequence. One whose connection
        ended while it was being sent waits again instead: its number
        belonged to a session that is gone."""
        if item.connection != self._connection:
            return
        for part in item.parts:
            part.seq = seq
        self._sent_at.append(now)

    def never(self, item: Outgoing) -> str | None:
        """The wire refuses this message for good: drop what it carries.
        Answers the alert it was, when that alert is still open."""
        if item.alert_id is None:
            if self._manifest is not None and self._manifest in item.parts:
                self._manifest = None
            if self._active_set is not None and self._active_set in item.parts:
                self._active_set = None
            return None
        record = self._find(item.alert_id)
        if record is None:
            return None
        self._records.remove(record)
        log.error(f"Alert monitor: dropped alert {item.alert_id}: its {item.msg_type} is too large to send")
        return record.alert_id if record.is_open else None

    # --- What the cloud says ---

    def acknowledged(self, last_seq: int) -> None:
        """The cloud holds every message at or below ``last_seq``."""
        for part in self._all_parts():
            if part.seq is not None and part.seq <= last_seq:
                part.delivered = True
        self._records = [r for r in self._records if not r.done]
        self._manifest = _undelivered(self._manifest)
        self._active_set = _undelivered(self._active_set)

    def not_taken(self, seq: int, wait: float, now: float | None = None) -> bool:
        """The cloud did not take the message sent under ``seq``: it waits
        ``wait`` seconds to go again. False when no held message went under it."""
        named = [part for part in self._all_parts() if part.seq == seq and not part.delivered]
        until = (time.monotonic() if now is None else now) + wait
        for part in named:
            part.seq = None
            part.not_before = until
        return bool(named)

    def connection_ended(self) -> None:
        """Every message sent on the connection that ended and not acked waits again."""
        self._connection += 1
        for part in self._all_parts():
            if part.seq is not None and not part.delivered:
                part.seq = None

    def drop(self, alert_id: str) -> None:
        """Let go of what is held for an alert the cloud has closed (a
        person's resolve, ``alert_forget``): it already has the raise."""
        record = self._find(alert_id)
        if record is not None:
            self._records.remove(record)

    def clear(self) -> list[str]:
        """Drop everything held (the cloud asked for no alerts); answer the open
        alerts whose raise the cloud never had."""
        owed = [r.alert_id for r in self._records if r.is_open and r.raise_owed]
        self._records.clear()
        self._manifest = None
        self._active_set = None
        return owed

    # --- Helpers ---

    def _find(self, alert_id: str) -> _Record | None:
        return next((r for r in self._records if r.alert_id == alert_id), None)

    def _all_parts(self) -> list[_Part]:
        slots = [p for p in (self._manifest, self._active_set) if p is not None]
        return [part for record in self._records for part in record.parts()] + slots

    def _trim(self) -> list[str]:
        """Keep at most ``MAX_RECORDS``: the oldest cleared record goes first,
        else the oldest open one, which is answered."""
        dropped: list[str] = []
        while len(self._records) > MAX_RECORDS:
            victim = next((r for r in self._records if not r.is_open), self._records[0])
            self._records.remove(victim)
            if victim.is_open:
                dropped.append(victim.alert_id)
            log.warning(
                f"Alert monitor: more than {MAX_RECORDS} alerts waited for OpenAVC Cloud; "
                f"dropped alert {victim.alert_id}"
            )
        return dropped


def _undelivered(part: _Part | None) -> _Part | None:
    """A slot's message until it is delivered, then none."""
    return None if part is None or part.delivered else part
