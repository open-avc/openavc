"""``system.macro.<id>.running``, ``.progress`` and ``.step``: a running macro,
for a control, a macro or a script to read (``core/macro_status.py``)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.core import macro_status
from openavc.core.event_bus import EventBus
from openavc.core.macro_engine import MacroEngine
from openavc.core.macro_status import StepWindow
from openavc.core.state_store import StateStore

IDLE = (False, 0, "")
#: What the keys read for a moment once a run has reached its end.
FULL = (False, 100, "")


@pytest.fixture
def state():
    return StateStore()


@pytest.fixture
def engine(state):
    events = EventBus()
    state.set_event_bus(events)
    devices = MagicMock()
    devices.send_command = AsyncMock()
    return MacroEngine(state, events, devices)


def _keys(state, macro_id="m"):
    return tuple(state.get(f"system.macro.{macro_id}.{name}") for name in ("running", "progress", "step"))


def _note(state, seen):
    """Remember what the keys say each time a step sets ``var.mark``."""
    state.subscribe("var.mark", lambda *_: seen.append(_keys(state)))


def _mark(value, words=""):
    return {"action": "state.set", "key": "var.mark", "value": value, "description": words}


async def test_a_macro_has_its_keys_before_it_first_runs_and_loses_them_with_itself(engine, state):
    engine.load_macros([{"id": "m", "name": "M", "steps": []}, {"id": "other", "name": "O", "steps": []}])
    assert _keys(state) == _keys(state, "other") == IDLE
    engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    assert _keys(state) == IDLE
    assert _keys(state, "other") == (None, None, None)


async def test_each_step_is_an_equal_share_and_the_end_reads_full_then_idle(engine, state, monkeypatch):
    monkeypatch.setattr(macro_status, "FULL_SECONDS", 0.02)
    seen = []
    _note(state, seen)
    engine.load_macros([{"id": "m", "name": "M", "steps": [_mark(i, f"Part {i}") for i in range(4)]}])
    await engine.execute("m")
    assert seen == [(True, 0, "Part 0"), (True, 25, "Part 1"), (True, 50, "Part 2"), (True, 75, "Part 3")]
    assert _keys(state) == FULL
    await asyncio.sleep(0.1)
    assert _keys(state) == IDLE


async def test_a_run_started_while_the_last_one_reads_full_keeps_its_own_number(engine, state, monkeypatch):
    monkeypatch.setattr(macro_status, "FULL_SECONDS", 0.05)
    seen = []
    _note(state, seen)
    engine.load_macros([{"id": "m", "name": "M", "steps": [_mark(0), {"action": "delay", "seconds": 0.2}, _mark(1)]}])
    await engine.execute("m")
    await engine.execute("m")
    assert [progress for _, progress, _ in seen] == [0, 67, 0, 67]
    assert _keys(state) == FULL


async def test_a_macro_removed_while_it_reads_full_leaves_no_key(engine, state, monkeypatch):
    monkeypatch.setattr(macro_status, "FULL_SECONDS", 0.02)
    engine.load_macros([{"id": "m", "name": "M", "steps": [_mark(1)]}])
    await engine.execute("m")
    engine.load_macros([])
    await asyncio.sleep(0.1)
    assert _keys(state) == (None, None, None)


async def test_a_branch_shares_out_its_own_step(engine, state):
    seen = []
    _note(state, seen)
    branch = {"action": "conditional", "condition": {"key": "var.on", "operator": "truthy"},
              "then_steps": [_mark(1), _mark(2)], "else_steps": []}
    state.set("var.on", True)
    engine.load_macros([{"id": "m", "name": "M", "steps": [_mark(0), branch]}])
    await engine.execute("m")
    assert [progress for _, progress, _ in seen] == [0, 50, 75]


async def test_a_delay_moves_the_number_while_it_waits(engine, state, monkeypatch):
    monkeypatch.setattr(macro_status, "TICK_SECONDS", 0.05)
    seen = []
    state.subscribe("system.macro.m.progress", lambda key, old, new, source: seen.append(new))
    engine.load_macros([{"id": "m", "name": "M", "steps": [{"action": "delay", "seconds": 0.4}, _mark(1)]}])
    await engine.execute("m")
    during = [value for value in seen if 0 < value < 50]
    assert len(during) >= 2 and during == sorted(during), seen


async def test_a_cancelled_run_reads_idle(engine, state):
    engine.load_macros([{"id": "m", "name": "M", "steps": [{"action": "delay", "seconds": 30}]}])
    run = asyncio.create_task(engine.execute("m"))
    await asyncio.sleep(0.05)
    assert _keys(state)[0] is True
    await engine.cancel("m")
    await asyncio.gather(run, return_exceptions=True)
    assert _keys(state) == IDLE


async def test_a_run_that_fails_reads_idle(engine, state):
    engine.devices.send_command.side_effect = ConnectionError("away")
    step = {"action": "device.command", "device": "d", "command": "on"}
    engine.load_macros([{"id": "m", "name": "M", "steps": [step], "stop_on_error": True}])
    await asyncio.gather(engine.execute("m"), return_exceptions=True)
    assert _keys(state) == IDLE


def test_two_runs_share_the_keys_and_the_last_one_started_moves_them(state):
    status = macro_status.MacroStatus(state)
    status.declare(["m"])
    with status.running("m") as first:
        with status.running("m") as second:
            second.step(StepWindow(50, 50), "Second")
            first.step(StepWindow(10, 10), "First")
            assert _keys(state) == (True, 50, "Second")
        assert _keys(state)[0] is True
    assert _keys(state) == IDLE


def test_a_run_of_a_macro_that_was_removed_writes_nothing(state):
    status = macro_status.MacroStatus(state)
    status.declare(["m"])
    with status.running("m") as run:
        status.declare([])
        run.step(StepWindow(), "Still going")
    assert _keys(state) == (None, None, None)


async def test_the_keys_say_it_is_running_before_its_start_is_told(engine, state):
    told = []

    async def heard(event, payload):
        told.append((event, state.get("system.macro.m.running")))

    engine.events.on("macro.*", heard)
    engine.load_macros([{"id": "m", "name": "M", "steps": [_mark(1)]}])
    await engine.execute("m")
    assert told[0] == ("macro.started.m", True)
    assert told[-1] == ("macro.completed.m", False)
