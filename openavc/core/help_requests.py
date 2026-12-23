"""Asking for help from inside the room.

A macro step raises this. That is the whole product decision: nothing appears
on a panel that the programmer did not put there, so a client who does not want
a help button never gets one, and a client who does gets it with their own
label in their own place. The three ways in are a panel button's ``do``, a
trigger firing with nobody in the room, and a script -- and the trigger is the
one worth more than the button, because a room that has failed to power on
three times can ask before anyone thinks to.

**Local first, and honest about the rest.** The state keys and the local event
happen the instant the step runs, so a local macro can respond and the panel
reacts with no round trip. The cloud relay is a separate best-effort step: the
state says ``sending`` until the cloud confirms it has the request
(:meth:`HelpRequests.confirmed`, from its acknowledgement of the message), and
only then ``requested``. With no confirmation in ``CONFIRM_WITHIN_SECONDS``, or
the cloud's word that it did not take it, the state says ``unreachable``,
because a panel claiming help is coming when nobody was told is worse than one
saying it could not reach the cloud.

**Nothing is queued.** A help request that arrives forty minutes late arrives
after the class ended, and without the context that made it true. A connection
that drops and is back within the wait still gets the request through; once the
wait is over the agent sends it no more.

**The cooldown is not an abuse guard.** A wall panel being leaned on is the
programmer's problem to gate, and that is settled: they own the page. What
the cooldown defends against is a *trigger loop* -- "device offline" firing
every poll through a lecture -- which is an authoring mistake whose cost would
otherwise land on whoever is reading the mail. A request nobody got costs them
nothing, so it does not hold back one the cloud can be sent now. With no
connection it still does: that one would reach nobody either, and what this
system does with the event would repeat with every fire.

The room learns whether anyone heard: acknowledging in the cloud comes back
down and lands in ``system.help_acknowledged_by``, so a page can say "Help
requested 9:02. Ben acknowledged 9:04." A button with no visible effect is a
black hole, and it gets pressed four more times.

**The programmer says when it is over**, with the ``help.clear`` step: at the
end of a session, on a schedule, behind a Dismiss button. Until then the panel
keeps showing the last request. Clearing is local: the alert stays open in the
cloud until somebody there closes it.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

from openavc.core.macro_text import skip_reason
from openavc.core.macro_validation import step_field
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.engine import Engine

log = get_logger(__name__)

# The state keys a panel binds to. One current request per instance: a room has
# one help state, and a list of them is a report, which lives in the cloud.
KEY_STATE = "system.help_state"
KEY_MESSAGE = "system.help_message"
KEY_REQUESTED_AT = "system.help_requested_at"
KEY_ACKNOWLEDGED_AT = "system.help_acknowledged_at"
KEY_ACKNOWLEDGED_BY = "system.help_acknowledged_by"

# system.help_state values.
IDLE = "idle"
SENDING = "sending"
REQUESTED = "requested"
ACKNOWLEDGED = "acknowledged"
UNREACHABLE = "unreachable"

# Every key this module owns, so startup can declare them and a panel binding
# never reads a key that does not exist yet.
ALL_KEYS = (
    KEY_STATE, KEY_MESSAGE, KEY_REQUESTED_AT,
    KEY_ACKNOWLEDGED_AT, KEY_ACKNOWLEDGED_BY,
)

# The step's defaults and the most of a message it sends, from the table of
# what each step takes (macro_validation.STEP_FIELDS).
_MESSAGE = step_field("help.request", "message")
DEFAULT_COOLDOWN_SECONDS = step_field("help.request", "cooldown").default
DEFAULT_MESSAGE = _MESSAGE.default
MAX_MESSAGE_LEN = _MESSAGE.most

# The longest a request waits for the cloud to confirm it. The cloud
# acknowledges what it has stored at least every 5 seconds, and a connection
# that drops is tried again after about 5.
CONFIRM_WITHIN_SECONDS = 10.0

# The event a local macro or script can listen for. Fires on every raise,
# including one the cloud never receives, because the local half is what the
# room can act on.
EVENT_RAISED = "help.requested"
EVENT_ACKNOWLEDGED = "help.acknowledged"


def cooldown_window(cooldown: Any) -> float:
    """The seconds a help request holds the next one back, as the step runs
    its ``cooldown``: a blank, or a value that reads as no number (``"abc"``),
    is the default; one below 0 is none. Validate reports any but a number
    of seconds, 0 or more."""
    if cooldown is None:
        return DEFAULT_COOLDOWN_SECONDS
    try:
        return max(0.0, float(cooldown))
    except (TypeError, ValueError):
        return DEFAULT_COOLDOWN_SECONDS


def _is_connected(agent: Any) -> bool:
    """Whether the cloud can be sent a request now."""
    return agent is not None and bool(getattr(agent, "connected", False))


class HelpRequests:
    """Raises help requests and tracks the current one."""

    def __init__(self, engine: Engine):
        self._engine = engine
        self._last_raised_at: float = 0.0
        # The last request raised could not be sent, so nobody has it.
        self._nobody_got_it: bool = False
        self._current_id: str = ""
        # True from a clear until the next raise. The cleared request keeps its
        # id, so an acknowledgement that arrives after the clear can be told
        # apart from one for a request raised before a restart (no id at all).
        self._cleared: bool = False
        # Each request the cloud has not answered for yet, with its wait.
        self._unconfirmed: dict[str, asyncio.Task] = {}

    def declare_keys(self) -> None:
        """Publish the idle state at startup so a bound label draws something.

        Without this a panel built against these keys shows blanks until the
        first press, which reads as a broken binding rather than a quiet room.
        """
        state = self._engine.state
        state.set(KEY_STATE, IDLE)
        state.set(KEY_MESSAGE, None)
        state.set(KEY_REQUESTED_AT, None)
        state.set(KEY_ACKNOWLEDGED_AT, None)
        state.set(KEY_ACKNOWLEDGED_BY, None)

    async def raise_request(
        self,
        message: str = "",
        severity: str = "warning",
        cooldown: Any = None,
    ) -> dict[str, Any]:
        """Ask for help. Returns what happened: ``raised``, with ``sent``
        (whether it is on its way to the cloud, not yet that the cloud has
        it), and for a request the cooldown held back the reason
        (``macro_text.skip_reason``'s ``code`` and ``message``), which the
        step announces as skipped.

        ``cooldown`` of 0 disables the guard, which a room that genuinely needs
        to shout twice should be able to do; one that reads as no number is
        the default (``cooldown_window``).
        """
        window = cooldown_window(cooldown)
        agent = getattr(self._engine, "cloud_agent", None)
        remaining = self._held_back_for(window, agent)
        if remaining > 0:
            held_back = skip_reason("help_cooldown", seconds=window)
            log.info(
                "Help request not sent: %s The next can go in %ds; set the "
                "step's Send at most every to 0 to always send.",
                held_back["message"], int(remaining),
            )
            return {"raised": False, **held_back, "retry_in": int(remaining)}

        self._last_raised_at = time.monotonic()
        self._nobody_got_it = False
        text = (message or DEFAULT_MESSAGE).strip()[:MAX_MESSAGE_LEN]
        request_id = str(uuid.uuid4())
        self._current_id = request_id
        self._cleared = False
        raised_at = datetime.now(timezone.utc).isoformat()

        state = self._engine.state
        state.set(KEY_STATE, SENDING)
        state.set(KEY_MESSAGE, text)
        state.set(KEY_REQUESTED_AT, raised_at)
        state.set(KEY_ACKNOWLEDGED_AT, None)
        state.set(KEY_ACKNOWLEDGED_BY, None)

        request = {
            "help_id": request_id,
            "message": text,
            "severity": severity,
            "at": raised_at,
        }
        await self._engine.events.emit(EVENT_RAISED, dict(request))
        log.info("Help requested: %s", text)

        self._unconfirmed[request_id] = in_background(
            self._give_up_unconfirmed(agent, request_id), log,
            "Help request: the wait for the cloud's confirmation failed",
        )
        sent = await self._relay(agent, request)
        if not sent:
            self._answered(request_id, UNREACHABLE)

        return {"raised": True, "help_id": request_id, "sent": sent}

    def _held_back_for(self, window: float, agent: Any) -> float:
        """How many more seconds the last request holds the next one back; 0
        for none. One nobody got holds back none the cloud can be sent now."""
        if not self._last_raised_at or (self._nobody_got_it and _is_connected(agent)):
            return 0.0
        return max(0.0, self._last_raised_at + window - time.monotonic())

    async def _give_up_unconfirmed(self, agent: Any, request_id: str) -> None:
        """The end of a request's wait: the agent sends it no more, and the
        room is told nobody has it."""
        await asyncio.sleep(CONFIRM_WITHIN_SECONDS)
        if agent is not None:
            agent.withdraw_help_request(request_id)
        log.warning(
            "The cloud did not confirm help request %s within %g seconds, so "
            "the panel says it could not be sent.",
            request_id, CONFIRM_WITHIN_SECONDS,
        )
        self._answered(request_id, UNREACHABLE)

    async def _relay(self, agent: Any, request: dict[str, Any]) -> bool:
        """Hand the request to the cloud. Never raises; the room comes first.
        True once it is on its way: sent, or held by the agent because the
        connection closed under it, to go again if it is back in time.

        Its ``at`` is the same instant the panel reads back from
        ``system.help_requested_at``, handed over rather than re-taken, so the
        portal and the room agree on when the button was pressed.
        """
        request_id = request["help_id"]
        if not _is_connected(agent):
            log.warning(
                "Help request %s was raised locally but the cloud is not "
                "connected, so nobody outside the room has been told.",
                request_id,
            )
            return False
        from websockets.exceptions import ConnectionClosed

        try:
            from openavc.cloud.protocol import ALERT, build_alert_payload
            sent = await agent.send_message(ALERT, build_alert_payload(
                alert_id=f"help:{request_id}",
                rule_id="help",
                severity=request["severity"],
                category="help",
                device_id=None,
                message=request["message"],
                detail={
                    "help_id": request_id,
                    "raised_by": "macro",
                    "project": getattr(self._engine.project, "name", "") or "",
                },
                fired_at=request["at"],
            ))
            if not sent:
                # Connected, but the agent did not send it: the cloud has it
                # backing off (a burst of alerts does that), and nothing is
                # queued for later.
                log.warning(
                    "Help request %s was raised locally but the cloud agent "
                    "did not send it, so nobody outside the room has been told.",
                    request_id,
                )
            return bool(sent)
        except ConnectionClosed:
            return True
        except Exception:
            log.warning(
                "Help request %s could not be sent to the cloud.",
                request_id, exc_info=True,
            )
            return False

    def confirmed(self, help_id: str) -> None:
        """The cloud has this request: it acknowledged the message."""
        self._answered(help_id, REQUESTED)

    def not_taken(self, help_id: str) -> None:
        """The cloud did not take this request: it had more alerts from this
        system than it takes at once, or could not store it. Nothing is queued
        for a help request, so the panel says nobody outside the room was
        told, as it does for a request the agent could not send."""
        log.warning(
            "Help request %s did not reach the cloud, so nobody outside the room has been told.",
            help_id,
        )
        self._answered(help_id, UNREACHABLE)

    def _answered(self, request_id: str, now: str) -> None:
        """What became of a request being sent, ``REQUESTED`` or
        ``UNREACHABLE``: its wait is over, and the room is told if this is
        still the request it shows as sending. An acknowledgement that came
        first, a clear or a newer request must not be overwritten."""
        wait = self._unconfirmed.pop(request_id, None)
        if wait is not None and wait is not asyncio.current_task():
            wait.cancel()
        state = self._engine.state
        if state.get(KEY_STATE) == SENDING and self._current_id == request_id:
            state.set(KEY_STATE, now)
            self._nobody_got_it = now == UNREACHABLE

    async def handle_acknowledged(self, payload: dict[str, Any]) -> None:
        """A person in the cloud said they are on it. Tell the room.

        This is the half that makes the feature real rather than plumbing, and
        it is why the cloud gained a downstream message: acknowledgement lived
        only in the portal, and nobody in a lecture hall is reading a portal.
        """
        help_id = str(payload.get("help_id") or "")
        if self._current_id and help_id and help_id != self._current_id:
            log.debug("Acknowledgement for an older help request (%s), ignoring", help_id)
            return
        if self._cleared:
            # The programmer put the room back to idle; an answer arriving
            # after that must not put the request back on the panel.
            log.debug("Acknowledgement after the help request was cleared, ignoring")
            return

        who = str(payload.get("acknowledged_by") or "").strip() or "OpenAVC Cloud"
        at = str(payload.get("acknowledged_at") or "") or datetime.now(timezone.utc).isoformat()

        state = self._engine.state
        state.set(KEY_STATE, ACKNOWLEDGED)
        state.set(KEY_ACKNOWLEDGED_BY, who)
        state.set(KEY_ACKNOWLEDGED_AT, at)
        await self._engine.events.emit(EVENT_ACKNOWLEDGED, {
            "help_id": help_id, "acknowledged_by": who, "acknowledged_at": at,
        })
        log.info("Help request acknowledged by %s", who)

    def clear(self) -> None:
        """Put the room back to idle. The programmer decides when that is.

        It also ends the cooldown. The panel reads idle after a clear, so a
        press dropped by the cooldown would have no visible effect at all; the
        next request is a new one and goes out.
        """
        self._cleared = True
        self._last_raised_at = 0.0
        state = self._engine.state
        state.set(KEY_STATE, IDLE)
        state.set(KEY_MESSAGE, None)
        state.set(KEY_REQUESTED_AT, None)
        state.set(KEY_ACKNOWLEDGED_AT, None)
        state.set(KEY_ACKNOWLEDGED_BY, None)
