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
reacts with no round trip. The cloud relay is a separate best-effort step: if
it fails the state says ``unreachable`` rather than staying at ``requested``,
because a panel claiming help is coming when nothing left the building is worse
than one saying it could not reach the cloud.

**Nothing is queued.** A help request that arrives forty minutes late arrives
after the class ended, and without the context that made it true.

**The cooldown is not an abuse guard.** A wall panel being leaned on is the
programmer's problem to gate, and that is settled: they own the page. What
the cooldown defends against is a *trigger loop* -- "device offline" firing
every poll through a lecture -- which is an authoring mistake whose cost would
otherwise land on whoever is reading the mail.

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

import time
import uuid
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

from openavc.core.macro_text import skip_reason
from openavc.core.macro_validation import step_field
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


class HelpRequests:
    """Raises help requests and tracks the current one."""

    def __init__(self, engine: Engine):
        self._engine = engine
        self._last_raised_at: float = 0.0
        self._current_id: str = ""
        # True from a clear until the next raise. The cleared request keeps its
        # id, so an acknowledgement that arrives after the clear can be told
        # apart from one for a request raised before a restart (no id at all).
        self._cleared: bool = False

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
        """Ask for help. Returns what happened: ``raised``, and for a request
        the cooldown held back the reason (``macro_text.skip_reason``'s
        ``code`` and ``message``), which the step announces as skipped.

        ``cooldown`` of 0 disables the guard, which a room that genuinely needs
        to shout twice should be able to do; one that reads as no number is
        the default (``cooldown_window``).
        """
        window = cooldown_window(cooldown)
        now = time.monotonic()
        if window and self._last_raised_at and (now - self._last_raised_at) < window:
            remaining = int(window - (now - self._last_raised_at))
            held_back = skip_reason("help_cooldown", seconds=window)
            log.info(
                "Help request not sent: %s The next can go in %ds; set the "
                "step's Send at most every to 0 to always send.",
                held_back["message"], remaining,
            )
            return {"raised": False, **held_back, "retry_in": remaining}

        self._last_raised_at = now
        text = (message or DEFAULT_MESSAGE).strip()[:MAX_MESSAGE_LEN]
        request_id = str(uuid.uuid4())
        self._current_id = request_id
        self._cleared = False
        raised_at = datetime.now(timezone.utc).isoformat()

        state = self._engine.state
        state.set(KEY_STATE, REQUESTED)
        state.set(KEY_MESSAGE, text)
        state.set(KEY_REQUESTED_AT, raised_at)
        state.set(KEY_ACKNOWLEDGED_AT, None)
        state.set(KEY_ACKNOWLEDGED_BY, None)

        await self._engine.events.emit(EVENT_RAISED, {
            "help_id": request_id,
            "message": text,
            "severity": severity,
            "at": raised_at,
        })
        log.info("Help requested: %s", text)

        delivered = await self._relay(request_id, text, severity, raised_at)
        if not delivered:
            self._unreachable(request_id)

        return {"raised": True, "help_id": request_id, "delivered": delivered}

    async def _relay(
        self, request_id: str, message: str, severity: str, raised_at: str
    ) -> bool:
        """Hand the request to the cloud. Never raises; the room comes first.

        ``raised_at`` is the same instant the panel reads back from
        ``system.help_requested_at``, handed over rather than re-taken, so the
        portal and the room agree on when the button was pressed.
        """
        agent = getattr(self._engine, "cloud_agent", None)
        if agent is None or not getattr(agent, "connected", False):
            log.warning(
                "Help request %s was raised locally but the cloud is not "
                "connected, so nobody outside the room has been told.",
                request_id,
            )
            return False
        try:
            from openavc.cloud.protocol import ALERT, build_alert_payload
            sent = await agent.send_message(ALERT, build_alert_payload(
                alert_id=f"help:{request_id}",
                rule_id="help",
                severity=severity,
                category="help",
                device_id=None,
                message=message,
                detail={
                    "help_id": request_id,
                    "raised_by": "macro",
                    "project": getattr(self._engine.project, "name", "") or "",
                },
                fired_at=raised_at,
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
        except Exception:
            log.warning(
                "Help request %s could not be sent to the cloud.",
                request_id, exc_info=True,
            )
            return False

    def not_taken(self, help_id: str) -> None:
        """The cloud did not take this request: it had more alerts from this
        system than it takes at once. Nothing is queued for a help request, so
        the panel says nobody outside the room was told, as it does for a
        request the agent could not send."""
        log.warning(
            "Help request %s did not reach the cloud, so nobody outside the room has been told.",
            help_id,
        )
        self._unreachable(help_id)

    def _unreachable(self, request_id: str) -> None:
        """Say this request did not reach the cloud, if it is still the one
        the room shows as requested: an acknowledgement that came first, or a
        newer request, must not be overwritten."""
        state = self._engine.state
        if state.get(KEY_STATE) == REQUESTED and self._current_id == request_id:
            state.set(KEY_STATE, UNREACHABLE)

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
