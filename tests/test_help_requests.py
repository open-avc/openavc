"""Asking for help from inside a room.

A primitive the programmer wires up, never a stock control -- so what these
pin is the behaviour a panel button, an unattended trigger and a script all
share, plus the two properties that decide whether it is a feature or just a
mail-sender:

- the room reacts immediately, whether or not the cloud is reachable, and the
  panel is told honestly which of those happened;
- an acknowledgement comes back down and lands where a label can read it.

Plus the cooldown, which is not an abuse guard -- the programmer owns the page
-- but a defence against a trigger loop firing every poll through a class.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.help_requests import (
    ACKNOWLEDGED,
    IDLE,
    KEY_ACKNOWLEDGED_AT,
    KEY_ACKNOWLEDGED_BY,
    KEY_MESSAGE,
    KEY_REQUESTED_AT,
    KEY_STATE,
    SENDING,
    UNREACHABLE,
    HelpRequests,
)
from openavc.core.state_store import StateStore


class _FakeEngine:
    """Only what HelpRequests reaches for."""

    def __init__(self, connected: bool = True):
        self.state = StateStore()
        self.events = EventBus()
        self.project = None
        self.cloud_agent = _FakeAgent() if connected else None


class _FakeAgent:
    def __init__(self):
        self.connected = True
        self.sent: list[tuple[str, dict]] = []

    async def send_message(self, msg_type, payload):
        self.sent.append((msg_type, payload))
        return True

    def withdraw_help_request(self, help_id):
        pass


@pytest.fixture
def engine():
    return _FakeEngine()


@pytest.fixture
def help_requests(engine):
    h = HelpRequests(engine)
    h.declare_keys()
    return h


def test_a_quiet_room_still_has_something_to_draw(engine, help_requests):
    """A blank label reads as a broken binding, not as nothing happening."""
    assert engine.state.get(KEY_STATE) == IDLE
    assert engine.state.get(KEY_MESSAGE) is None


@pytest.mark.asyncio
async def test_raising_sets_the_room_state_before_anything_else(engine, help_requests):
    result = await help_requests.raise_request(message="Projector will not start")

    assert result["raised"] is True
    assert engine.state.get(KEY_STATE) == SENDING
    assert engine.state.get(KEY_MESSAGE) == "Projector will not start"
    assert engine.state.get(KEY_REQUESTED_AT)


@pytest.mark.asyncio
async def test_a_bare_request_still_says_something(engine, help_requests):
    """The common case is a button whose whole meaning is 'send a person'."""
    await help_requests.raise_request()
    assert engine.state.get(KEY_MESSAGE) == "Someone asked for help"


@pytest.mark.asyncio
async def test_it_reaches_the_cloud_as_an_alert(engine, help_requests):
    """Alerts already carry routing, acknowledgement and history. Building a
    second mechanism beside them was the alternative and it buys nothing."""
    await help_requests.raise_request(message="Lecture Hall 2 needs someone")

    assert len(engine.cloud_agent.sent) == 1
    msg_type, payload = engine.cloud_agent.sent[0]
    assert msg_type == "alert"
    assert payload["category"] == "help"
    assert payload["message"] == "Lecture Hall 2 needs someone"
    assert payload["alert_id"].startswith("help:")


@pytest.mark.asyncio
async def test_the_portal_and_the_room_agree_on_when_it_was_pressed(engine, help_requests):
    """The cloud used to stamp its own receipt time as the fire time, so the
    portal read a moment later than the label in the room did. The instant is
    handed over rather than re-taken."""
    await help_requests.raise_request(message="Lecture Hall 2 needs someone")

    _, payload = engine.cloud_agent.sent[0]
    assert payload["fired_at"] == engine.state.get(KEY_REQUESTED_AT)


@pytest.mark.asyncio
async def test_an_unreachable_cloud_is_said_out_loud(help_requests):
    """A panel claiming help is coming when nothing left the building is worse
    than one saying it could not get out."""
    engine = _FakeEngine(connected=False)
    h = HelpRequests(engine)
    h.declare_keys()

    result = await h.raise_request(message="anyone?")

    assert result["sent"] is False
    assert engine.state.get(KEY_STATE) == UNREACHABLE
    # The local half still happened: a local macro can respond to this.
    assert engine.state.get(KEY_MESSAGE) == "anyone?"


@pytest.mark.asyncio
async def test_a_cloud_that_throws_does_not_take_the_room_with_it(engine, help_requests):
    engine.cloud_agent.send_message = AsyncMock(side_effect=RuntimeError("socket gone"))

    result = await help_requests.raise_request(message="still pressed")

    assert result["raised"] is True
    assert result["sent"] is False
    assert engine.state.get(KEY_STATE) == UNREACHABLE


class _Socket:
    def __init__(self):
        self.sent: list[str] = []

    async def send(self, raw):
        self.sent.append(raw)


class _Session:
    def sign_outgoing(self, msg):
        msg["sig"] = "test"


def _real_agent(throttled: str | None = None):
    """A connected CloudAgent whose send path is the real one, onto a socket
    that records what reached it. ``throttled`` names a throttle in effect,
    as the cloud's rate-limit message leaves it."""
    from openavc.cloud.agent import CloudAgent
    from openavc.cloud.sequencer import Sequencer

    agent = CloudAgent.__new__(CloudAgent)
    agent._connected = True
    agent._session = _Session()
    agent._ws = _Socket()
    agent._sequencer = Sequencer()
    agent._throttles = {}
    if throttled:
        agent._throttles[throttled] = asyncio.Event()
    return agent


@pytest.mark.asyncio
@pytest.mark.parametrize("throttled", ["global", "alert"])
async def test_a_throttled_send_is_not_called_delivered(throttled):
    """The cloud asked the agent to back off and the agent dropped the alert.
    Nothing left the building, so the panel must not say help is coming. An
    alert throttle is the likely one: a burst of monitor alerts sets it."""
    engine = _FakeEngine()
    engine.cloud_agent = _real_agent(throttled)
    h = HelpRequests(engine)
    h.declare_keys()

    result = await h.raise_request(message="Lecture Hall 2 needs someone")

    assert engine.cloud_agent._ws.sent == []
    assert result["sent"] is False
    assert engine.state.get(KEY_STATE) == UNREACHABLE


@pytest.mark.asyncio
async def test_an_unthrottled_send_is_delivered():
    engine = _FakeEngine()
    engine.cloud_agent = _real_agent()
    h = HelpRequests(engine)
    h.declare_keys()

    result = await h.raise_request(message="Lecture Hall 2 needs someone")

    assert len(engine.cloud_agent._ws.sent) == 1
    assert result["sent"] is True
    assert engine.state.get(KEY_STATE) == SENDING


@pytest.mark.asyncio
async def test_the_local_event_fires_for_a_local_macro(engine, help_requests):
    seen = []

    async def handler(event, payload):
        seen.append(payload)

    engine.events.on("help.requested", handler)
    await help_requests.raise_request(message="lights are out")
    await asyncio.sleep(0)

    assert seen and seen[0]["message"] == "lights are out"


# --- The cooldown, which exists for trigger loops rather than for people ----


@pytest.mark.asyncio
async def test_a_second_request_inside_the_cooldown_is_dropped(engine, help_requests):
    await help_requests.raise_request(message="first")
    result = await help_requests.raise_request(message="second")

    assert result["raised"] is False
    assert result["code"] == "help_cooldown"
    assert result["message"] == (
        "Help was asked for less than 300 seconds ago, and this step sends at most "
        "once in that time, so no new request was sent."
    )
    assert len(engine.cloud_agent.sent) == 1
    assert engine.state.get(KEY_MESSAGE) == "first", "the room keeps the live one"


@pytest.mark.asyncio
async def test_a_step_its_cooldown_holds_back_says_it_was_skipped(engine, help_requests):
    """A second press inside the cooldown sends nothing. The run still goes on
    to its end, but the step says it did not send, and why, where the editor
    shows a step's result, rather than reading the same as one that did."""
    macros = _macro_engine(engine, help_requests)
    macros.load_macros([{"id": "ask", "name": "Ask", "steps": [
        {"action": "help.request", "message": "x", "cooldown": 60},
    ]}])
    progress: list[dict] = []

    async def on_progress(_event, payload):
        progress.append(dict(payload))

    engine.events.on("macro.progress.ask", on_progress)

    assert await macros.execute("ask") == "completed"
    assert [p["status"] for p in progress] == ["running"]

    progress.clear()
    assert await macros.execute("ask") == "completed"
    assert progress[1:] == [{
        "macro_id": "ask", "action": "help.request", "status": "skipped",
        "code": "help_cooldown",
        "message": (
            "Help was asked for less than 60 seconds ago, and this step sends at "
            "most once in that time, so no new request was sent."
        ),
    }]
    assert len(engine.cloud_agent.sent) == 1


@pytest.mark.asyncio
async def test_a_zero_cooldown_always_sends(engine, help_requests):
    """A room that genuinely needs to shout twice must be able to."""
    await help_requests.raise_request(message="first", cooldown=0)
    result = await help_requests.raise_request(message="second", cooldown=0)

    assert result["raised"] is True
    assert len(engine.cloud_agent.sent) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("held", ["abc", [1], {"seconds": 5}], ids=repr)
async def test_a_cooldown_that_is_no_number_sends_and_then_waits_the_default(engine, help_requests, held):
    """A cooldown written as no number once failed the step on every run.
    It is read as the step's default, which Validate says to fix."""
    first = await help_requests.raise_request(message="first", cooldown=held)
    second = await help_requests.raise_request(message="second", cooldown=held)

    assert first["raised"] is True
    assert second["raised"] is False
    assert "300 seconds" in second["message"]
    assert len(engine.cloud_agent.sent) == 1


@pytest.mark.asyncio
async def test_a_cooldown_written_as_a_number_in_text_runs_as_that_number(engine, help_requests):
    """As it always has: Validate asks for a number, and the step still reads it."""
    await help_requests.raise_request(message="first", cooldown="60")
    second = await help_requests.raise_request(message="second", cooldown="60")

    assert "60 seconds" in second["message"]


async def _ask_with(engine, help_requests, **fields) -> list[dict]:
    """Run a macro whose one step asks for help with ``fields``; the local
    events it raised."""
    seen: list[dict] = []

    async def handler(_event, payload):
        seen.append(payload)

    engine.events.on("help.requested", handler)
    macros = _macro_engine(engine, help_requests)
    macros.load_macros([{"id": "ask", "name": "Ask", "steps": [{"action": "help.request", **fields}]}])
    assert await macros.execute("ask") == "completed"
    await asyncio.sleep(0)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("word", ["nonsense", "", 5, None], ids=repr)
async def test_an_urgency_an_alert_does_not_carry_is_sent_as_needs_attention(engine, help_requests, word):
    """The cloud read such a word as a warning; the room's own event now says
    the same as the alert does."""
    seen = await _ask_with(engine, help_requests, message="x", severity=word)

    _, payload = engine.cloud_agent.sent[0]
    assert payload["severity"] == "warning"
    assert seen[0]["severity"] == "warning"


@pytest.mark.asyncio
@pytest.mark.parametrize("word", ["info", "error", "critical"])
async def test_an_urgency_an_alert_carries_is_sent_as_written(engine, help_requests, word):
    await _ask_with(engine, help_requests, message="x", severity=word)

    _, payload = engine.cloud_agent.sent[0]
    assert payload["severity"] == word


@pytest.mark.asyncio
async def test_a_step_with_a_cooldown_of_no_number_runs_to_its_end(engine, help_requests):
    macros = _macro_engine(engine, help_requests)
    macros.load_macros([{"id": "ask", "name": "Ask", "steps": [
        {"action": "help.request", "message": "x", "severity": "loud", "cooldown": "abc"},
        {"action": "state.set", "key": "var.after", "value": True},
    ]}])

    assert await macros.execute("ask") == "completed"
    assert engine.state.get("var.after") is True
    _, payload = engine.cloud_agent.sent[0]
    assert payload["severity"] == "warning"


# --- The answer coming back -------------------------------------------------


@pytest.mark.asyncio
async def test_an_acknowledgement_reaches_the_panel(engine, help_requests):
    raised = await help_requests.raise_request(message="need a hand")

    await help_requests.handle_acknowledged({
        "help_id": raised["help_id"],
        "acknowledged_by": "ben@tritronicsav.com",
        "acknowledged_at": "2026-08-11T09:04:00+00:00",
    })

    assert engine.state.get(KEY_STATE) == ACKNOWLEDGED
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) == "ben@tritronicsav.com"
    assert engine.state.get(KEY_ACKNOWLEDGED_AT) == "2026-08-11T09:04:00+00:00"


@pytest.mark.asyncio
async def test_a_stale_acknowledgement_cannot_overwrite_a_newer_request(
    engine, help_requests
):
    """Two requests in a morning: answering the first must not make the room
    believe the second was picked up."""
    first = await help_requests.raise_request(message="one", cooldown=0)
    await help_requests.raise_request(message="two", cooldown=0)

    await help_requests.handle_acknowledged({
        "help_id": first["help_id"], "acknowledged_by": "someone",
    })

    assert engine.state.get(KEY_STATE) == SENDING
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) is None


@pytest.mark.asyncio
async def test_an_acknowledgement_with_no_name_still_says_something(
    engine, help_requests
):
    raised = await help_requests.raise_request(message="x")
    await help_requests.handle_acknowledged({"help_id": raised["help_id"]})
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) == "OpenAVC Cloud"


@pytest.mark.asyncio
async def test_clearing_puts_the_room_back(engine, help_requests):
    await help_requests.raise_request(message="done with this")
    help_requests.clear()

    assert engine.state.get(KEY_STATE) == IDLE
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) is None


# --- The macro step ---------------------------------------------------------


@pytest.mark.asyncio
async def test_the_macro_step_raises_it_and_resolves_the_message():
    """`$var.` in the message is most of the value: it turns "someone pressed
    help" into what is actually wrong."""
    from openavc.core.device_manager import DeviceManager
    from openavc.core.macro_engine import MacroEngine

    engine = _FakeEngine()
    help_requests = HelpRequests(engine)
    help_requests.declare_keys()
    macros = MacroEngine(
        engine.state, engine.events,
        DeviceManager(engine.state, engine.events),
        help_requests=help_requests,
    )
    engine.state.set("var.room_name", "Lecture Hall 2")
    macros.load_macros([{"id": "ask", "name": "Ask", "steps": [
        {"action": "help.request", "message": "$var.room_name needs someone"},
    ]}])

    await macros.execute("ask")

    assert engine.state.get(KEY_MESSAGE) == "Lecture Hall 2 needs someone"


@pytest.mark.asyncio
async def test_the_step_is_a_known_action():
    """A capability the runtime has and the validator rejects is not shipped."""
    from openavc.core.macro_validation import validate_macro_step

    assert validate_macro_step({"action": "help.request"}, "steps[0]") == []


@pytest.mark.asyncio
async def test_a_step_with_nothing_wired_says_so_rather_than_raising():
    """A macro asking for help is often the last thing still working; it must
    not die on the way out."""
    from openavc.core.device_manager import DeviceManager
    from openavc.core.macro_engine import MacroEngine

    state = StateStore()
    events = EventBus()
    macros = MacroEngine(state, events, DeviceManager(state, events))
    macros.load_macros([{"id": "ask", "name": "Ask", "steps": [
        {"action": "help.request"},
    ]}])

    await macros.execute("ask")  # does not raise


# --- Putting the room back --------------------------------------------------
#
# A request stays on the panel until something says it is over. That is the
# programmer's call, made with the Clear help request step: at the end of a
# session, on a schedule, or behind a Dismiss button.


def _macro_engine(engine, help_requests):
    from openavc.core.device_manager import DeviceManager
    from openavc.core.macro_engine import MacroEngine

    return MacroEngine(
        engine.state, engine.events,
        DeviceManager(engine.state, engine.events),
        help_requests=help_requests,
    )


@pytest.mark.asyncio
async def test_the_clear_step_is_a_known_action():
    from openavc.core.macro_validation import validate_macro_step

    assert validate_macro_step({"action": "help.clear"}, "steps[0]") == []


@pytest.mark.asyncio
async def test_the_clear_step_puts_the_room_back(engine, help_requests):
    macros = _macro_engine(engine, help_requests)
    macros.load_macros([
        {"id": "ask", "name": "Ask", "steps": [{"action": "help.request", "message": "x"}]},
        {"id": "off", "name": "System Off", "steps": [{"action": "help.clear"}]},
    ])
    raised = await help_requests.raise_request(message="need a hand")
    await help_requests.handle_acknowledged({
        "help_id": raised["help_id"], "acknowledged_by": "ben@example.com",
    })

    assert await macros.execute("off") == "completed"

    assert engine.state.get(KEY_STATE) == IDLE
    assert engine.state.get(KEY_MESSAGE) is None
    assert engine.state.get(KEY_REQUESTED_AT) is None
    assert engine.state.get(KEY_ACKNOWLEDGED_AT) is None
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) is None


@pytest.mark.asyncio
async def test_clearing_ends_the_cooldown(engine, help_requests):
    """The next class presses help two minutes after the last one was cleared.
    Inside the old cooldown that press would be dropped with the panel at idle,
    a button with no visible effect."""
    await help_requests.raise_request(message="first")
    help_requests.clear()

    result = await help_requests.raise_request(message="second")

    assert result["raised"] is True
    assert len(engine.cloud_agent.sent) == 2
    assert engine.state.get(KEY_STATE) == SENDING


@pytest.mark.asyncio
async def test_an_acknowledgement_after_a_clear_does_not_bring_it_back(
    engine, help_requests
):
    raised = await help_requests.raise_request(message="done with this")
    help_requests.clear()

    await help_requests.handle_acknowledged({
        "help_id": raised["help_id"], "acknowledged_by": "late@example.com",
    })

    assert engine.state.get(KEY_STATE) == IDLE
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) is None


@pytest.mark.asyncio
async def test_an_acknowledgement_after_a_restart_still_lands(engine, help_requests):
    """A request raised before a restart is still open in the cloud. Nothing
    was cleared, so the room hears that someone is coming."""
    await help_requests.handle_acknowledged({
        "help_id": "raised-before-the-restart", "acknowledged_by": "ben@example.com",
    })

    assert engine.state.get(KEY_STATE) == ACKNOWLEDGED
    assert engine.state.get(KEY_ACKNOWLEDGED_BY) == "ben@example.com"


@pytest.mark.asyncio
async def test_a_clear_during_the_relay_is_not_overwritten(engine, help_requests):
    """A clear that lands while the relay is still out must not be replaced by
    unreachable when the relay then fails."""
    async def clear_then_drop(msg_type, payload):
        help_requests.clear()
        return False

    engine.cloud_agent.send_message = clear_then_drop
    await help_requests.raise_request(message="x")

    assert engine.state.get(KEY_STATE) == IDLE


@pytest.mark.asyncio
async def test_a_clear_step_with_nothing_wired_does_not_raise():
    from openavc.core.device_manager import DeviceManager
    from openavc.core.macro_engine import MacroEngine

    state = StateStore()
    events = EventBus()
    macros = MacroEngine(state, events, DeviceManager(state, events))
    macros.load_macros([{"id": "off", "name": "Off", "steps": [{"action": "help.clear"}]}])

    assert await macros.execute("off") == "completed"
