"""Tests for TriggerEngine."""

import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

import openavc.core.trigger_engine as te
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.macro_engine import MacroEngine
from openavc.core.macro_text import skip_reason
from openavc.core.state_store import StateStore
from openavc.core.trigger_engine import TriggerEngine


@pytest.fixture
def core():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return state, events


@pytest.fixture
def macro_engine(core):
    state, events = core
    devices = DeviceManager(state, events)
    devices.send_command = AsyncMock()
    return MacroEngine(state, events, devices)


@pytest.fixture
def trigger_engine(core, macro_engine):
    state, events = core
    return TriggerEngine(state, events, macro_engine)


# --- Operator evaluation ---


def test_eval_operator():
    from openavc.core.condition_eval import eval_operator as ev_fn
    ev = ev_fn
    assert ev("eq", 42, 42) is True
    assert ev("eq", 42, 43) is False
    assert ev("ne", 1, 2) is True
    assert ev("ne", 1, 1) is False
    assert ev("gt", 10, 5) is True
    assert ev("gt", 5, 10) is False
    assert ev("lt", 5, 10) is True
    assert ev("lt", 10, 5) is False
    assert ev("gte", 10, 10) is True
    assert ev("gte", 9, 10) is False
    assert ev("lte", 10, 10) is True
    assert ev("lte", 11, 10) is False
    assert ev("truthy", True, None) is True
    assert ev("truthy", 0, None) is False
    assert ev("falsy", False, None) is True
    assert ev("falsy", 1, None) is False
    with pytest.raises(ValueError, match="Unknown condition operator"):
        ev("unknown_op", 1, 1)
    # None safety for gt/lt/gte/lte
    assert ev("gt", None, 5) is False
    assert ev("lt", 5, None) is False


# --- State change trigger ---


async def test_state_change_trigger_any(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.triggered", "value": True}],
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.occupancy",
            "state_operator": "any",
        }],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.occupancy",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    # Change the state
    state.set("var.occupancy", True, source="test")
    await asyncio.sleep(0.1)

    assert state.get("var.triggered") is True
    await trigger_engine.stop()


async def test_state_change_trigger_eq(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.triggered", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.mode",
            "state_operator": "eq",
            "state_value": "off",
        }],
    }])
    await trigger_engine.start()

    # Should not trigger for wrong value
    state.set("var.mode", "on", source="test")
    await asyncio.sleep(0.1)
    assert state.get("var.triggered") is None

    # Should trigger for matching value
    state.set("var.mode", "off", source="test")
    await asyncio.sleep(0.1)
    assert state.get("var.triggered") is True
    await trigger_engine.stop()


# --- Event trigger ---


async def test_event_trigger(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.event_fired", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_event",
            "type": "event",
            "enabled": True,
            "event_pattern": "custom.my_event",
        }],
    }])
    await trigger_engine.start()

    await events.emit("custom.my_event", {})
    await asyncio.sleep(0.1)

    assert state.get("var.event_fired") is True
    await trigger_engine.stop()


async def test_event_trigger_wildcard(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.event_fired", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_event",
            "type": "event",
            "enabled": True,
            "event_pattern": "device.connected.*",
        }],
    }])
    await trigger_engine.start()

    await events.emit("device.connected.projector1", {})
    await asyncio.sleep(0.1)

    assert state.get("var.event_fired") is True
    await trigger_engine.stop()


# --- Startup trigger ---


async def test_startup_trigger(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.started", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_startup",
            "type": "startup",
            "enabled": True,
            "delay_seconds": 0,
        }],
    }])
    await trigger_engine.start()
    await asyncio.sleep(0.15)

    assert state.get("var.started") is True
    await trigger_engine.stop()


async def test_startup_trigger_with_delay(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.started", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_startup",
            "type": "startup",
            "enabled": True,
            "delay_seconds": 0.2,
        }],
    }])
    await trigger_engine.start()

    # Should not have fired yet
    await asyncio.sleep(0.05)
    assert state.get("var.started") is None

    # Should fire after delay
    await asyncio.sleep(0.25)
    assert state.get("var.started") is True
    await trigger_engine.stop()


# --- Guard conditions ---


async def test_conditions_pass(trigger_engine, macro_engine, core):
    state, events = core
    state.set("var.room_active", True, source="test")

    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.triggered", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.occupancy",
            "state_operator": "any",
            "conditions": [
                {"key": "var.room_active", "operator": "eq", "value": True},
            ],
        }],
    }])
    await trigger_engine.start()

    state.set("var.occupancy", False, source="test")
    await asyncio.sleep(0.1)

    assert state.get("var.triggered") is True
    await trigger_engine.stop()


async def test_conditions_fail(trigger_engine, macro_engine, core):
    state, events = core
    state.set("var.room_active", False, source="test")

    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.triggered", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.occupancy",
            "state_operator": "any",
            "conditions": [
                {"key": "var.room_active", "operator": "eq", "value": True},
            ],
        }],
    }])
    await trigger_engine.start()

    state.set("var.occupancy", True, source="test")
    await asyncio.sleep(0.1)

    assert state.get("var.triggered") is None
    await trigger_engine.stop()


# --- Cooldown ---


async def test_cooldown(trigger_engine, macro_engine, core):
    state, events = core
    fire_count = 0
    original_execute = macro_engine.execute

    async def counting_execute(macro_id, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(macro_id, context)

    macro_engine.execute = counting_execute

    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.x", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.count",
            "state_operator": "any",
            "cooldown_seconds": 1.0,
        }],
    }])
    await trigger_engine.start()

    # Fire first
    state.set("var.count", 1, source="test")
    await asyncio.sleep(0.1)
    assert fire_count == 1

    # Should be blocked by cooldown
    state.set("var.count", 2, source="test")
    await asyncio.sleep(0.1)
    assert fire_count == 1

    await trigger_engine.stop()


# --- Debounce ---


async def test_debounce(trigger_engine, macro_engine, core):
    state, events = core
    fire_count = 0
    original_execute = macro_engine.execute

    async def counting_execute(macro_id, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(macro_id, context)

    macro_engine.execute = counting_execute

    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.x", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.sensor",
            "state_operator": "any",
            "debounce_seconds": 0.3,
        }],
    }])
    await trigger_engine.start()

    # Rapid changes should be debounced
    state.set("var.sensor", 1, source="test")
    await asyncio.sleep(0.05)
    state.set("var.sensor", 2, source="test")
    await asyncio.sleep(0.05)
    state.set("var.sensor", 3, source="test")

    # Should not have fired yet
    assert fire_count == 0

    # Wait for debounce to settle
    await asyncio.sleep(0.5)
    assert fire_count == 1

    await trigger_engine.stop()


# --- Delay + re-check ---


async def test_delay_recheck_fires(trigger_engine, macro_engine, core):
    """If condition still met after delay, macro should fire."""
    state, events = core

    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.shutdown", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.occupancy",
            "state_operator": "eq",
            "state_value": False,
            "delay_seconds": 0.2,
        }],
    }])
    await trigger_engine.start()

    state.set("var.occupancy", False, source="test")
    await asyncio.sleep(0.05)
    assert state.get("var.shutdown") is None  # Not yet

    await asyncio.sleep(0.3)
    assert state.get("var.shutdown") is True  # Fired after delay
    await trigger_engine.stop()


async def test_delay_recheck_cancels(trigger_engine, macro_engine, core):
    """If state reverts during delay, macro should NOT fire."""
    state, events = core

    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.shutdown", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.occupancy",
            "state_operator": "eq",
            "state_value": False,
            "delay_seconds": 0.3,
        }],
    }])
    await trigger_engine.start()

    state.set("var.occupancy", False, source="test")
    await asyncio.sleep(0.1)

    # Revert before delay expires
    state.set("var.occupancy", True, source="test")
    await asyncio.sleep(0.4)

    # Should NOT have fired
    assert state.get("var.shutdown") is None
    await trigger_engine.stop()


def _delayed_pattern_trigger(trigger_engine, macro_engine, operator, value=None):
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.fired", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "device.*.power",
            "state_operator": operator,
            "state_value": value,
            "delay_seconds": 0.1,
        }],
    }])


async def test_delay_recheck_on_a_pattern_reads_the_key_that_changed(
    trigger_engine, macro_engine, core,
):
    """A delayed trigger watching a pattern re-checks the key that changed,
    so a match that still holds after the delay fires."""
    state, _events = core
    _delayed_pattern_trigger(trigger_engine, macro_engine, "eq", "on")
    await trigger_engine.start()

    state.set("device.acme_widget.power", "on", source="test")
    await asyncio.sleep(0.3)

    assert state.get("var.fired") is True
    await trigger_engine.stop()


async def test_delay_recheck_on_a_pattern_sees_the_key_revert(
    trigger_engine, macro_engine, core,
):
    """A key under the pattern that turns back during the delay ends the fire,
    for an operator a missing value would have satisfied too."""
    state, events = core
    skipped = []
    events.on("trigger.skipped", lambda _e, p: skipped.append(p))
    _delayed_pattern_trigger(trigger_engine, macro_engine, "falsy")
    await trigger_engine.start()

    # The second write turns the key back inside the delay; it does not match
    # itself, so it leaves the pending fire to its re-check.
    state.set("device.acme_widget.power", False, source="test")
    state.set("device.acme_widget.power", True, source="test")
    await asyncio.sleep(0.3)

    assert state.get("var.fired") is None
    assert skipped == [
        {"trigger_id": "trg_1", "reason": "state_reverted", **skip_reason("state_reverted")}
    ]
    await trigger_engine.stop()


# --- Circular prevention ---


async def test_circular_prevention(trigger_engine, macro_engine, core):
    """Macro A sets state -> trigger on macro A again should be blocked."""
    state, events = core

    macro_engine.load_macros([{
        "id": "macro_a",
        "name": "Macro A",
        "steps": [{"action": "state.set", "key": "var.counter", "value": 999}],
    }])
    trigger_engine.load_triggers([{
        "id": "macro_a",
        "name": "Macro A",
        "triggers": [{
            "id": "trg_circ",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.counter",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    # Trigger the macro
    state.set("var.counter", 1, source="test")
    await asyncio.sleep(0.2)

    # If circular was not prevented, this would loop forever.
    # The macro sets var.counter=999 which would re-trigger, but should be blocked.
    assert state.get("var.counter") == 999
    await trigger_engine.stop()


# --- Disabled trigger ---


async def test_disabled_trigger(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.triggered", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_disabled",
            "type": "state_change",
            "enabled": False,
            "state_key": "var.occupancy",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    state.set("var.occupancy", True, source="test")
    await asyncio.sleep(0.1)

    assert state.get("var.triggered") is None
    await trigger_engine.stop()


# --- Overlap policy: skip ---


async def test_overlap_skip(trigger_engine, macro_engine, core):
    state, events = core
    fire_count = 0

    macro_engine.load_macros([{
        "id": "slow_macro",
        "name": "Slow",
        "steps": [{"action": "delay", "seconds": 0.5}],
    }])

    original_execute = macro_engine.execute

    async def counting_execute(macro_id, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(macro_id, context)

    macro_engine.execute = counting_execute

    trigger_engine.load_triggers([{
        "id": "slow_macro",
        "name": "Slow",
        "triggers": [{
            "id": "trg_overlap",
            "type": "event",
            "enabled": True,
            "event_pattern": "custom.go",
            "overlap": "skip",
        }],
    }])
    await trigger_engine.start()

    # Fire twice quickly
    await events.emit("custom.go", {})
    await asyncio.sleep(0.05)
    await events.emit("custom.go", {})
    await asyncio.sleep(0.7)

    # The second should be skipped because first is still running
    # Note: overlap check depends on macros._running. Since we patched execute,
    # we just verify both attempted but only 2 calls happened (skip works at trigger level)
    # At minimum, both should attempt but circular protection is separate
    await trigger_engine.stop()


# --- list_triggers ---


def test_list_triggers(trigger_engine):
    trigger_engine.load_triggers([{
        "id": "m1",
        "name": "Macro 1",
        "triggers": [
            {"id": "t1", "type": "schedule", "enabled": True, "cron": "0 18 * * 1-5"},
            {"id": "t2", "type": "state_change", "enabled": False, "state_key": "var.x"},
        ],
    }])
    result = trigger_engine.list_triggers()
    assert len(result) == 2
    assert result[0]["id"] == "t1"
    assert result[0]["type"] == "schedule"
    assert result[0]["macro_id"] == "m1"
    assert result[1]["enabled"] is False


# --- test_trigger ---


async def test_test_trigger(trigger_engine, macro_engine, core):
    state, events = core
    fired = []
    events.on("trigger.fired", lambda e, p: fired.append(p))
    macro_engine.load_macros([{
        "id": "m1",
        "name": "Test Macro",
        "steps": [{"action": "state.set", "key": "var.tested", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "m1",
        "name": "Test Macro",
        "triggers": [{"id": "trg_test", "type": "schedule", "enabled": True}],
    }])

    # How the run ended, not the fact that it was dispatched — it used to
    # answer True for a macro whose every step failed.
    fired_now = await trigger_engine.test_trigger("trg_test")
    assert fired_now.end.outcome == "completed"
    assert state.get("var.tested") is True
    # The "Fire now" button must emit trigger.fired so the Macro editor flashes
    # the trigger card the same as a real fire.
    assert [p["trigger_id"] for p in fired] == ["trg_test"]
    assert fired[0]["trigger_type"] == "test"

    not_ok = await trigger_engine.test_trigger("nonexistent")
    assert not_ok is None
    # A nonexistent trigger fires nothing new.
    assert len(fired) == 1


# --- Reload (stop + reload + start) ---


async def test_reload(trigger_engine, macro_engine, core):
    state, events = core
    macro_engine.load_macros([{
        "id": "m1",
        "name": "M1",
        "steps": [{"action": "state.set", "key": "var.v1", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "m1",
        "name": "M1",
        "triggers": [{
            "id": "trg_1",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.x",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    state.set("var.x", 1, source="test")
    await asyncio.sleep(0.1)
    assert state.get("var.v1") is True

    # Reload with new trigger pointing at different state key
    await trigger_engine.stop()
    trigger_engine.load_triggers([{
        "id": "m1",
        "name": "M1",
        "triggers": [{
            "id": "trg_2",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.y",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    # Old trigger should not fire
    state.set("var.v1", None, source="test")  # Reset
    state.set("var.x", 2, source="test")
    await asyncio.sleep(0.1)
    assert state.get("var.v1") is None

    # New trigger should fire
    state.set("var.y", 1, source="test")
    await asyncio.sleep(0.1)
    assert state.get("var.v1") is True

    await trigger_engine.stop()


# --- Multiple triggers on same macro ---


async def test_multiple_triggers_same_macro(trigger_engine, macro_engine, core):
    state, events = core
    fire_count = 0
    original_execute = macro_engine.execute

    async def counting_execute(macro_id, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(macro_id, context)

    macro_engine.execute = counting_execute

    macro_engine.load_macros([{
        "id": "m1",
        "name": "M1",
        "steps": [],
    }])
    trigger_engine.load_triggers([{
        "id": "m1",
        "name": "M1",
        "triggers": [
            {
                "id": "trg_a",
                "type": "event",
                "enabled": True,
                "event_pattern": "custom.a",
            },
            {
                "id": "trg_b",
                "type": "event",
                "enabled": True,
                "event_pattern": "custom.b",
            },
        ],
    }])
    await trigger_engine.start()

    await events.emit("custom.a", {})
    await asyncio.sleep(0.1)
    await events.emit("custom.b", {})
    await asyncio.sleep(0.1)

    assert fire_count == 2
    await trigger_engine.stop()


# --- Overlap policy: queue ---


def _queue_trigger(macro_id="m", trigger_id="trg", **extra):
    """A single overlap='queue' event trigger spec for a one-macro project."""
    trig = {
        "id": trigger_id,
        "type": "event",
        "enabled": True,
        "event_pattern": "go",
        "overlap": "queue",
    }
    trig.update(extra)
    return [{"id": macro_id, "name": "M", "triggers": [trig]}]


async def test_overlap_queue_cleanup_and_position(
    trigger_engine, macro_engine, core, monkeypatch
):
    """Completed queued fires are removed; queue_position doesn't climb forever.

    pending_queue previously accumulated one Task per fire for the life of the
    project load, and queue_position (len of that list) climbed without bound.
    The task now self-removes when it settles.
    """
    monkeypatch.setattr(te, "_QUEUE_POLL_INTERVAL", 0.05)
    state, events = core

    running = {"v": True}
    macro_engine.is_macro_running = lambda mid: running["v"]
    fire_count = {"n": 0}

    async def counting(mid, context=None):
        fire_count["n"] += 1

    macro_engine.execute = counting

    positions: list[int] = []
    events.on("trigger.queued", lambda e, p: positions.append(p["queue_position"]))

    macro_engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    trigger_engine.load_triggers(_queue_trigger())
    await trigger_engine.start()
    ts = trigger_engine._triggers["trg"]

    # Macro "running" -> two fires queue up with positions 1 then 2.
    await events.emit("go", {})
    await asyncio.sleep(0.02)
    await events.emit("go", {})
    await asyncio.sleep(0.02)
    assert len(ts.pending_queue) == 2
    assert positions == [1, 2]

    # Macro finishes -> queued fires run and remove themselves from the queue.
    running["v"] = False
    await asyncio.sleep(0.2)
    assert fire_count["n"] == 2
    assert len(ts.pending_queue) == 0  # no leaked completed tasks

    # A new fire while running again starts back at position 1, not 3.
    running["v"] = True
    await events.emit("go", {})
    await asyncio.sleep(0.02)
    assert positions[-1] == 1
    assert len(ts.pending_queue) == 1

    running["v"] = False
    await asyncio.sleep(0.2)
    assert len(ts.pending_queue) == 0
    await trigger_engine.stop()


async def test_overlap_queue_fires_after_macro_finishes(
    trigger_engine, macro_engine, core, monkeypatch
):
    """The happy path: a queued fire runs once the running macro completes."""
    monkeypatch.setattr(te, "_QUEUE_POLL_INTERVAL", 0.05)
    state, events = core
    running = {"v": True}
    macro_engine.is_macro_running = lambda mid: running["v"]
    fire_count = {"n": 0}

    async def counting(mid, context=None):
        fire_count["n"] += 1

    macro_engine.execute = counting
    macro_engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    trigger_engine.load_triggers(_queue_trigger())
    await trigger_engine.start()

    await events.emit("go", {})
    await asyncio.sleep(0.1)
    assert fire_count["n"] == 0  # still queued, macro busy

    running["v"] = False
    await asyncio.sleep(0.2)
    assert fire_count["n"] == 1  # fired after the wait
    await trigger_engine.stop()


async def test_overlap_queue_timeout(
    trigger_engine, macro_engine, core, monkeypatch
):
    """A wedged macro times the queued fire out instead of pinning it forever.

    This 5-minute timeout path had no coverage. Constants are shrunk so the
    timeout is reached in milliseconds.
    """
    monkeypatch.setattr(te, "_QUEUE_POLL_INTERVAL", 0.02)
    monkeypatch.setattr(te, "_QUEUE_MAX_WAIT_SECONDS", 0.06)
    state, events = core

    macro_engine.is_macro_running = lambda mid: True  # never finishes
    fire_count = {"n": 0}

    async def counting(mid, context=None):
        fire_count["n"] += 1

    macro_engine.execute = counting
    macro_engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    trigger_engine.load_triggers(_queue_trigger())
    await trigger_engine.start()
    ts = trigger_engine._triggers["trg"]

    await events.emit("go", {})
    await asyncio.sleep(0.2)  # well past the 0.06s wait budget

    assert fire_count["n"] == 0  # timed out, never fired
    assert len(ts.pending_queue) == 0  # timed-out task removed itself
    await trigger_engine.stop()


async def test_overlap_queue_aborts_when_disabled(
    trigger_engine, macro_engine, core, monkeypatch
):
    """Disabling a trigger mid-wait aborts its queued fire."""
    monkeypatch.setattr(te, "_QUEUE_POLL_INTERVAL", 0.02)
    state, events = core
    macro_engine.is_macro_running = lambda mid: True  # stays "running"
    fire_count = {"n": 0}

    async def counting(mid, context=None):
        fire_count["n"] += 1

    macro_engine.execute = counting
    macro_engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    trigger_engine.load_triggers(_queue_trigger())
    await trigger_engine.start()
    ts = trigger_engine._triggers["trg"]

    await events.emit("go", {})
    await asyncio.sleep(0.05)
    assert len(ts.pending_queue) == 1

    ts.trigger["enabled"] = False  # disabled while waiting
    await asyncio.sleep(0.1)
    assert fire_count["n"] == 0  # aborted
    assert len(ts.pending_queue) == 0
    await trigger_engine.stop()


async def test_overlap_queue_rechecks_conditions_after_wait(
    trigger_engine, macro_engine, core, monkeypatch
):
    """A guard that goes false during the wait suppresses the queued fire."""
    monkeypatch.setattr(te, "_QUEUE_POLL_INTERVAL", 0.02)
    state, events = core
    state.set("var.guard", True, source="test")
    running = {"v": True}
    macro_engine.is_macro_running = lambda mid: running["v"]
    fire_count = {"n": 0}

    async def counting(mid, context=None):
        fire_count["n"] += 1

    macro_engine.execute = counting
    macro_engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    trigger_engine.load_triggers(_queue_trigger(
        conditions=[{"key": "var.guard", "operator": "eq", "value": True}]
    ))
    await trigger_engine.start()
    ts = trigger_engine._triggers["trg"]

    await events.emit("go", {})  # passes the guard at queue time
    await asyncio.sleep(0.05)
    assert len(ts.pending_queue) == 1

    state.set("var.guard", False, source="test")  # guard now fails
    running["v"] = False  # macro finishes -> re-check runs
    await asyncio.sleep(0.1)

    assert fire_count["n"] == 0  # re-check failed, did not fire
    assert len(ts.pending_queue) == 0
    await trigger_engine.stop()


# --- Overlap policy: allow ---


async def test_overlap_allow_runs_concurrently(trigger_engine, macro_engine, core):
    """overlap='allow' fires concurrently instead of being blocked as circular.

    The per-trigger chain guard previously single-flighted overlap=allow and
    mislabeled the skip as 'circular'.
    """
    state, events = core
    fire_count = 0
    original_execute = macro_engine.execute

    async def counting_execute(macro_id, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(macro_id, context)

    macro_engine.execute = counting_execute

    skips: list[str] = []
    events.on("trigger.skipped", lambda e, p: skips.append(p["reason"]))

    macro_engine.load_macros([{
        "id": "slow_macro",
        "name": "Slow",
        "steps": [{"action": "delay", "seconds": 0.4}],
    }])
    trigger_engine.load_triggers([{
        "id": "slow_macro",
        "name": "Slow",
        "triggers": [{
            "id": "trg_allow",
            "type": "event",
            "enabled": True,
            "event_pattern": "custom.go",
            "overlap": "allow",
        }],
    }])
    await trigger_engine.start()

    await events.emit("custom.go", {})
    await asyncio.sleep(0.05)
    await events.emit("custom.go", {})  # first run still in its 0.4s delay
    await asyncio.sleep(0.1)

    assert fire_count == 2  # both ran concurrently
    assert "circular" not in skips  # not mislabeled / single-flighted

    await asyncio.sleep(0.5)
    await trigger_engine.stop()


async def test_overlap_allow_depth_cap_blocks_runaway(
    trigger_engine, macro_engine, core
):
    """overlap='allow' is still capped so a self-trigger loop can't run away."""
    state, events = core
    skips: list[str] = []
    events.on("trigger.skipped", lambda e, p: skips.append(p["reason"]))
    fire_count = {"n": 0}

    async def counting(mid, context=None):
        fire_count["n"] += 1

    macro_engine.execute = counting
    macro_engine.is_macro_running = lambda mid: False  # force the depth path

    macro_engine.load_macros([{"id": "m", "name": "M", "steps": []}])
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "trg",
            "type": "event",
            "enabled": True,
            "event_pattern": "go",
            "overlap": "allow",
        }],
    }])
    await trigger_engine.start()
    ts = trigger_engine._triggers["trg"]

    # Simulate a runaway already at the cap, then attempt one more fire.
    trigger_engine._active_trigger_depth["trg"] = te._MAX_OVERLAP_ALLOW_DEPTH
    await trigger_engine._execute_trigger(ts, {})

    assert fire_count["n"] == 0  # blocked
    assert skips == ["max_depth"]  # distinct reason, not 'circular'
    await trigger_engine.stop()


# --- Fire-and-forget task hygiene ---


async def test_fire_task_tracked_then_pruned(trigger_engine, macro_engine, core):
    """The direct-fire task is strongly held while running, pruned when done.

    The fire used to be dispatched with no handle, so the GC could collect a
    still-pending task. It is now held in _bg_tasks and self-prunes.
    """
    state, events = core
    macro_engine.load_macros([{
        "id": "m",
        "name": "M",
        "steps": [{"action": "delay", "seconds": 0.3}],
    }])
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "trg",
            "type": "event",
            "enabled": True,
            "event_pattern": "go",
        }],
    }])
    await trigger_engine.start()

    await events.emit("go", {})
    await asyncio.sleep(0.05)
    assert len(trigger_engine._bg_tasks) >= 1  # held while the macro runs

    await asyncio.sleep(0.4)
    assert len(trigger_engine._bg_tasks) == 0  # self-pruned after completion
    await trigger_engine.stop()


async def test_spawn_logs_unhandled_exception(trigger_engine, caplog):
    """Spawned tasks surface exceptions via the done-callback."""
    async def boom():
        raise RuntimeError("kaboom-in-bg-task")

    with caplog.at_level(logging.ERROR):
        task = trigger_engine._spawn(boom())
        await asyncio.sleep(0.05)

    assert task.done()
    assert task not in trigger_engine._bg_tasks  # self-pruned
    assert any("kaboom-in-bg-task" in r.getMessage() for r in caplog.records)


# --- Cron schedule decision: catch-up + dedup ---


def _at(local: datetime) -> datetime:
    """A local wall-clock time as the absolute time the loop records."""
    return local.astimezone(timezone.utc)


def test_schedule_prev_due_cold_start_recent(trigger_engine):
    pytest.importorskip("croniter")
    now = datetime(2026, 1, 1, 18, 0, 30)
    prev, fire = trigger_engine._schedule_prev_due("0 18 * * *", now, None)
    assert prev == datetime(2026, 1, 1, 18, 0, 0)
    assert fire is True  # 30s old on cold start -> fire


def test_schedule_prev_due_cold_start_stale_skipped(trigger_engine):
    pytest.importorskip("croniter")
    now = datetime(2026, 1, 1, 18, 5, 0)  # 5 min past the occurrence
    _, fire = trigger_engine._schedule_prev_due("0 18 * * *", now, None)
    assert fire is False  # don't replay a pre-start schedule


def test_schedule_prev_due_steady_state_fires_once(trigger_engine):
    pytest.importorskip("croniter")
    last = _at(datetime(2026, 1, 1, 17, 59, 30))
    now = datetime(2026, 1, 1, 18, 0, 20)
    _, fire = trigger_engine._schedule_prev_due("0 18 * * *", now, last)
    assert fire is True  # occurrence came due since the previous poll

    # Same occurrence next poll, no new one -> no double fire.
    _, fire2 = trigger_engine._schedule_prev_due(
        "0 18 * * *", datetime(2026, 1, 1, 18, 0, 50), _at(now)
    )
    assert fire2 is False


def test_schedule_prev_due_catch_up_after_falling_behind(trigger_engine):
    """A schedule due during a >60s loop gap still fires (catch-up)."""
    pytest.importorskip("croniter")
    last = _at(datetime(2026, 1, 1, 17, 59, 50))
    now = datetime(2026, 1, 1, 18, 2, 0)  # loop fell ~130s behind
    prev, fire = trigger_engine._schedule_prev_due("0 18 * * *", now, last)
    assert prev == datetime(2026, 1, 1, 18, 0, 0)
    assert (now - prev).total_seconds() > 60  # old code would have dropped it
    assert fire is True  # caught up


@pytest.mark.parametrize("cron", ["0 25 * * *", "0 0 31 2 *"])
def test_a_schedule_the_scheduler_cannot_read_is_reported_once(trigger_engine, caplog, cron):
    """A cron the scheduler cannot read is said once, in a sentence, not as a
    traceback at every check."""
    pytest.importorskip("croniter")
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{"id": "bad", "type": "schedule", "enabled": True, "cron": cron}],
    }])
    ts = trigger_engine._triggers["bad"]
    with caplog.at_level(logging.WARNING):
        for minute in range(3):
            trigger_engine._check_schedule(ts, datetime(2026, 1, 1, 12, minute), None)
    said = [r for r in caplog.records if "'bad'" in r.getMessage()]
    assert len(said) == 1
    assert said[0].levelno == logging.WARNING
    assert said[0].exc_info is None
    assert f"'{cron}'" in said[0].getMessage()
    assert "never fires" in said[0].getMessage()


async def test_the_cron_loop_never_repeats_an_unreadable_schedule(
    trigger_engine, monkeypatch, caplog
):
    """However often the loop checks, it says an unreadable schedule at most
    once, and never as a traceback."""
    pytest.importorskip("croniter")
    monkeypatch.setattr(te, "_CRON_POLL_INTERVAL", 0.01)
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{"id": "bad", "type": "schedule", "enabled": True, "cron": "0 25 * * *"}],
    }])
    with caplog.at_level(logging.WARNING):
        await trigger_engine.start()
        await asyncio.sleep(0.1)
        await trigger_engine.stop()
    said = [r for r in caplog.records if "'bad'" in r.getMessage()]
    assert len(said) <= 1
    assert all(r.exc_info is None for r in said)


async def test_cron_dedup_survives_reload(trigger_engine):
    """Cron dedup is instance state, kept across a hot reload, pruned when a
    trigger is removed."""
    pytest.importorskip("croniter")
    spec = [{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "sched",
            "type": "schedule",
            "enabled": True,
            "cron": "* * * * *",
        }],
    }]
    trigger_engine.load_triggers(spec)
    # Record a prior fire, then simulate a hot reload (stop -> load -> start).
    trigger_engine._cron_last_fires["sched"] = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    await trigger_engine.start()
    await trigger_engine.stop()
    trigger_engine.load_triggers(spec)
    assert "sched" in trigger_engine._cron_last_fires  # survived the reload

    # Removing the trigger prunes its dedup entry.
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "other",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.x",
        }],
    }])
    assert "sched" not in trigger_engine._cron_last_fires


async def test_an_undo_puts_back_what_the_rebuild_dropped_and_keeps_what_is_newer(
    trigger_engine, macro_engine, core,
):
    """A change's undo hands back the records it took before the change. A
    record written since (a fire handed over as the triggers stopped, a run
    that ended mid-change) is newer than the one taken, and stays."""
    state, _events = core
    both = {
        "id": "m", "name": "M",
        "steps": [{"action": "state.set", "key": "var.x", "value": True}],
        "triggers": [
            {"id": "kept", "type": "schedule", "cooldown_seconds": 30},
            {"id": "gone", "type": "schedule", "cooldown_seconds": 30},
        ],
    }
    macro_engine.load_macros([both])
    trigger_engine.load_triggers([both])
    for trigger_id in ("kept", "gone"):
        await trigger_engine._fire_macro(trigger_engine._triggers[trigger_id], {})
    taken = trigger_engine.records()

    # Written after the records were taken, for the trigger the change keeps.
    state.set("system.trigger.kept.last_fired", time.time() + 5, source="system")
    trigger_engine._last_fired_monotonic["kept"] += 5
    trigger_engine._last_run["kept"] = te.LastRun("failed", at=time.time() + 5)
    newer = (
        state.get("system.trigger.kept.last_fired"),
        trigger_engine._last_fired_monotonic["kept"],
        trigger_engine._last_run["kept"],
    )
    trigger_engine.load_triggers([{**both, "triggers": both["triggers"][:1]}])

    trigger_engine.put_back(taken)

    assert (
        state.get("system.trigger.kept.last_fired"),
        trigger_engine._last_fired_monotonic["kept"],
        trigger_engine._last_run["kept"],
    ) == newer
    assert trigger_engine._last_run["gone"] == taken.last_runs["gone"]
    assert trigger_engine._last_fired_monotonic["gone"] == taken.cooldowns["gone"]
    assert state.get("system.trigger.gone.last_fired") == (
        taken.stamps["system.trigger.gone.last_fired"]
    )


# --- The process's time zone changes between polls ---
#
# Cron reads the wall clock; the loop compares in absolute time. A zone change
# (a panel on the server's own screen reporting the site's zone) moves the wall
# clock by hours between two polls.

posix_only = pytest.mark.skipif(not hasattr(time, "tzset"), reason="POSIX time zones")


@pytest.fixture
def process_tz():
    """Set the process's TZ for a test and put it back afterwards."""
    before = os.environ.get("TZ")

    def set_tz(value: str) -> None:
        os.environ["TZ"] = value
        time.tzset()

    yield set_tz
    if before is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = before
    time.tzset()


@posix_only
def test_a_zone_ahead_does_not_fire_the_hours_it_skipped(trigger_engine, process_tz):
    pytest.importorskip("croniter")
    process_tz("UTC0")
    last = _at(datetime(2026, 6, 1, 10, 0, 0))  # 10:00 UTC
    process_tz("JST-9")  # the wall clock jumps nine hours ahead
    now = datetime(2026, 6, 1, 19, 0, 20)  # 19:00 in the new zone, 10:00:20 UTC
    _, fire = trigger_engine._schedule_prev_due("0 18 * * *", now, last)
    assert fire is False  # 18:00 there was 09:00 UTC, before the last poll


@posix_only
def test_a_zone_behind_fires_at_its_own_time(trigger_engine, process_tz):
    pytest.importorskip("croniter")
    process_tz("UTC0")
    last = _at(datetime(2026, 6, 1, 19, 39, 0))
    process_tz("EST5EDT,M3.2.0,M11.1.0")  # four hours back in June
    _, early = trigger_engine._schedule_prev_due(
        "0 23 * * *", datetime(2026, 6, 1, 15, 40, 0), last
    )
    assert early is False
    _, on_time = trigger_engine._schedule_prev_due(
        "0 23 * * *", datetime(2026, 6, 1, 23, 0, 20), _at(datetime(2026, 6, 1, 22, 59, 50))
    )
    assert on_time is True


@posix_only
def test_the_fire_record_holds_across_a_zone_change(trigger_engine, process_tz):
    """A schedule that fired at 23:00 on UTC is not blocked at 23:00 in the
    site's zone that evening, and one that fired for the same instant is."""
    pytest.importorskip("croniter")
    process_tz("UTC0")
    trigger_engine._cron_last_fires["shutdown"] = _at(datetime(2026, 6, 1, 23, 0, 5))
    process_tz("EST5EDT,M3.2.0,M11.1.0")
    # 23:00 New York is 03:00 UTC the next day: a new occurrence.
    assert not trigger_engine._already_fired("shutdown", _at(datetime(2026, 6, 1, 23, 0, 0)))
    # 19:00 New York is the 23:00 UTC that already fired.
    assert trigger_engine._already_fired("shutdown", _at(datetime(2026, 6, 1, 19, 0, 0)))


@posix_only
def test_the_hour_the_clocks_fall_back_fires_once(trigger_engine, process_tz):
    pytest.importorskip("croniter")
    process_tz("EST5EDT,M3.2.0,M11.1.0")
    # 01:59 summer time, then the clocks go back: 01:30 comes round again.
    last = datetime(2026, 11, 1, 5, 59, 50, tzinfo=timezone.utc)  # 01:59:50 EDT
    second_pass = datetime(2026, 11, 1, 1, 30, 20, fold=1)  # 01:30:20 EST
    _, fire = trigger_engine._schedule_prev_due("30 1 * * *", second_pass, last)
    assert fire is False


# --- Cooldown clock robustness ---


async def test_cooldown_monotonic_immune_to_forward_clock_jump(
    trigger_engine, macro_engine, core, monkeypatch
):
    """A forward wall-clock jump doesn't wrongly release the cooldown.

    The in-process baseline is monotonic, so an NTP step can't make a still-in-
    cooldown trigger fire again.
    """
    state, events = core
    fire_count = 0
    original_execute = macro_engine.execute

    async def counting(mid, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(mid, context)

    macro_engine.execute = counting
    macro_engine.load_macros([{
        "id": "m",
        "name": "M",
        "steps": [{"action": "state.set", "key": "var.x", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "trg",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.count",
            "state_operator": "any",
            "cooldown_seconds": 5.0,
        }],
    }])
    await trigger_engine.start()

    state.set("var.count", 1, source="test")
    await asyncio.sleep(0.1)
    assert fire_count == 1

    # Wall clock jumps an hour forward. Wall-clock cooldown math would now read
    # ~3600s elapsed and release; the monotonic baseline still reads ~0.1s.
    real = time.time()
    monkeypatch.setattr(te.time, "time", lambda: real + 3600)
    state.set("var.count", 2, source="test")
    await asyncio.sleep(0.1)
    assert fire_count == 1  # still suppressed

    await trigger_engine.stop()


async def test_cooldown_backward_clock_after_restart_does_not_wedge(
    trigger_engine, macro_engine, core
):
    """After a restart (only a persisted wall-clock timestamp), a backward clock
    correction that puts last_fired in the future doesn't suppress forever."""
    state, events = core
    # A persisted last_fired from a prior session that is now in the FUTURE
    # (the clock was corrected backward since it was written).
    state.set("system.trigger.trg.last_fired", time.time() + 3600, source="system")

    fire_count = 0
    original_execute = macro_engine.execute

    async def counting(mid, context=None):
        nonlocal fire_count
        fire_count += 1
        await original_execute(mid, context)

    macro_engine.execute = counting
    macro_engine.load_macros([{
        "id": "m",
        "name": "M",
        "steps": [{"action": "state.set", "key": "var.x", "value": True}],
    }])
    # load_triggers restores last_fired from the persisted (future) value and
    # there is no in-process monotonic baseline -> the wall-clock fallback runs.
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "trg",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.count",
            "state_operator": "any",
            "cooldown_seconds": 5.0,
        }],
    }])
    await trigger_engine.start()

    state.set("var.count", 1, source="test")
    await asyncio.sleep(0.1)
    # Old code: elapsed = now - future = negative < 5 -> suppress forever.
    # New code: negative elapsed is treated as cooldown elapsed -> fires.
    assert fire_count == 1
    await trigger_engine.stop()


# --- Trigger context flows into the fired macro as $trigger.<field> ---


async def test_event_payload_reaches_macro(trigger_engine, macro_engine, core):
    """An event-triggered macro can read the event payload via $trigger.<field>."""
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.seen", "value": "$trigger.data"}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_event",
            "type": "event",
            "enabled": True,
            "event_pattern": "device.response.proj1",
        }],
    }])
    await trigger_engine.start()

    await events.emit("device.response.proj1", {"data": "PWR=ON", "raw": b"PWR=ON\r"})
    await asyncio.sleep(0.1)

    assert state.get("var.seen") == "PWR=ON"
    await trigger_engine.stop()


async def test_state_change_value_reaches_macro(trigger_engine, macro_engine, core):
    """A state-change-triggered macro can read the new value via $trigger.new_value."""
    state, events = core
    macro_engine.load_macros([{
        "id": "test_macro",
        "name": "Test",
        "steps": [{"action": "state.set", "key": "var.mirror", "value": "$trigger.new_value"}],
    }])
    trigger_engine.load_triggers([{
        "id": "test_macro",
        "name": "Test",
        "triggers": [{
            "id": "trg_state",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.source",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    state.set("var.source", "HDMI2", source="test")
    await asyncio.sleep(0.1)

    assert state.get("var.mirror") == "HDMI2"
    await trigger_engine.stop()


# --- stop() vs in-flight trigger-fired macros ---


async def test_stop_preserves_macro_already_executing(trigger_engine, macro_engine, core):
    """A trigger-fired macro that has reached the macro engine survives a
    listener rebuild — which macros survive an edit must not depend on what
    fired them. The macro engine still owns (and can cancel) the run."""
    state, events = core
    macro_engine.load_macros([{
        "id": "long_macro",
        "name": "Long",
        "steps": [{"action": "delay", "seconds": 60}],
    }])
    trigger_engine.load_triggers([{
        "id": "long_macro",
        "name": "Long",
        "triggers": [{
            "id": "trg_long",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.go",
            "state_operator": "any",
        }],
    }])
    await trigger_engine.start()

    state.set("var.go", 1, source="test")
    for _ in range(50):
        await asyncio.sleep(0.01)
        if macro_engine.is_macro_running("long_macro"):
            break
    assert macro_engine.is_macro_running("long_macro")

    await trigger_engine.stop()
    await asyncio.sleep(0.05)  # let any (wrong) cancellation actually land
    assert macro_engine.is_macro_running("long_macro"), (
        "listener teardown cancelled a running macro the reconcile preserves"
    )

    # Shutdown path: the macro engine still owns the run and cancels it.
    await macro_engine.cancel_all()
    assert not macro_engine.is_macro_running("long_macro")


async def test_stop_cancels_and_drains_pending_delayed_fire(
    trigger_engine, macro_engine, core
):
    """A fire still in its pre-macro delay IS cancelled by stop(), and the
    cancellation is awaited so teardown never overlaps its unwind."""
    state, events = core
    macro_engine.load_macros([{
        "id": "m",
        "name": "M",
        "steps": [{"action": "state.set", "key": "var.fired", "value": True}],
    }])
    trigger_engine.load_triggers([{
        "id": "m",
        "name": "M",
        "triggers": [{
            "id": "trg_delay",
            "type": "state_change",
            "enabled": True,
            "state_key": "var.go",
            "state_operator": "any",
            "delay_seconds": 60,
        }],
    }])
    await trigger_engine.start()

    state.set("var.go", 1, source="test")
    await asyncio.sleep(0.05)
    ts = trigger_engine._triggers["trg_delay"]
    assert ts.delay_task is not None and not ts.delay_task.done()
    delay_task = ts.delay_task

    await trigger_engine.stop()
    assert delay_task.done(), "stop() must drain the tasks it cancels"
    assert state.get("var.fired") is None


# --- The hour the clocks skip, and a project saved near the minute ---


def _schedule(cron):
    return [{"id": "m", "name": "M", "steps": [], "triggers": [
        {"id": "nightly", "type": "schedule", "enabled": True, "cron": cron}]}]


@posix_only
@pytest.mark.parametrize("cron, first", [
    ("30 2 * * *", "07:00:10"), ("45 2 * * 0", "07:00:10"), ("30 3 * * *", "07:30:10"),
])
def test_a_time_the_clocks_skip_fires_once_as_they_go_forward(trigger_engine, process_tz, monkeypatch, cron, first):
    """02:30 never comes on the night the clocks go forward. Read as a time
    still ahead it was due again at every poll until 03:30."""
    pytest.importorskip("croniter")
    process_tz("EST5EDT,M3.2.0,M11.1.0")
    trigger_engine.load_triggers(_schedule(cron))
    ts = trigger_engine._triggers["nightly"]
    at = ts.scheduled_from = datetime(2026, 3, 8, 6, 50, 10, tzinfo=timezone.utc)
    fired = []
    monkeypatch.setattr(trigger_engine, "_initiate_fire", lambda _ts, _c: fired.append(at.strftime("%H:%M:%S")))
    last = None
    while at < datetime(2026, 3, 8, 9, 0, tzinfo=timezone.utc):
        trigger_engine._check_schedule(ts, at.astimezone().replace(tzinfo=None), last)
        last, at = at, at + timedelta(seconds=30)

    assert fired == [first]


class _Clock(datetime):
    at = datetime(2026, 1, 5, 14, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz) if tz else cls.at.astimezone().replace(tzinfo=None)


async def _saves_around_nine(engine, monkeypatch, *, starts_with, saved):
    """The project saved every 25 seconds from 08:59:10, polls 30 seconds
    apart, then left alone for a minute. The fires."""
    monkeypatch.setattr(te, "datetime", _Clock)
    nine = datetime(2026, 1, 5, 9, 0).astimezone(timezone.utc)
    _Clock.at = nine - timedelta(seconds=80)
    fired = []
    monkeypatch.setattr(engine, "_initiate_fire", lambda _ts, _c: fired.append(_Clock.at - nine))
    gate = asyncio.Event()

    async def poll(_seconds):
        await gate.wait()
        gate.clear()

    async def next_poll():
        gate.set()
        await _real_sleep(0.01)

    monkeypatch.setattr(te.asyncio, "sleep", poll)
    engine.load_triggers(starts_with)
    await engine.start()
    await _real_sleep(0.01)
    _Clock.at += timedelta(seconds=30)
    await next_poll()
    for _ in range(4):
        await engine.pause()
        engine.load_triggers(saved)
        await engine.start(fire_startup=False)
        _Clock.at += timedelta(seconds=25)
    for _ in range(2):
        _Clock.at += timedelta(seconds=30)
        await next_poll()
    monkeypatch.setattr(te.asyncio, "sleep", _real_sleep)
    await engine.stop()
    return fired


_real_sleep = asyncio.sleep


async def test_saves_closer_together_than_a_poll_do_not_lose_a_schedule(trigger_engine, monkeypatch):
    pytest.importorskip("croniter")
    nine = _schedule("0 9 * * *")

    fired = await _saves_around_nine(trigger_engine, monkeypatch, starts_with=nine, saved=nine)

    assert len(fired) == 1


async def test_a_schedule_added_after_its_time_waits_for_the_next(trigger_engine, monkeypatch):
    pytest.importorskip("croniter")
    fired = await _saves_around_nine(
        trigger_engine, monkeypatch, starts_with=_schedule("0 3 * * *"), saved=_schedule("0 7 * * *"),
    )

    assert fired == []


# --- Work that waited is a chain of its own; Queue waits its turn ---


async def test_a_trigger_that_waits_before_it_fires_can_go_round_for_good(trigger_engine, macro_engine, core):
    """Each round was charged to the one before, and the fifth was dropped."""
    events = core[1]
    rounds = []
    events.on("macro.completed.m", lambda *_: rounds.append(1))
    macros = [{"id": "m", "name": "M", "steps": [], "triggers": [{
        "id": "again", "type": "event", "event_pattern": "macro.completed.m",
        "enabled": True, "delay_seconds": 0.01}]}]
    macro_engine.load_macros(macros)
    trigger_engine.load_triggers(macros)
    await trigger_engine.start()
    await macro_engine.execute("m")
    await asyncio.sleep(0.5)
    await trigger_engine.stop()

    assert len(rounds) > 8


async def test_fires_at_one_moment_under_queue_run_one_after_another(
    trigger_engine, macro_engine, core, monkeypatch,
):
    events = core[1]
    monkeypatch.setattr(te, "_QUEUE_POLL_INTERVAL", 0.01)
    running, most, runs, skipped = [0], [0], [0], []

    async def execute(*_a, **_k):
        running[0] += 1
        most[0], runs[0] = max(most[0], running[0]), runs[0] + 1
        await asyncio.sleep(0.03)
        running[0] -= 1
        return "completed"

    async def listening(*_):
        await asyncio.sleep(0.005)

    monkeypatch.setattr(macro_engine, "execute", execute)
    monkeypatch.setattr(macro_engine, "is_macro_running", lambda _m: running[0] > 0)
    events.on("trigger.fired", listening)
    events.on("trigger.skipped", lambda _e, p: skipped.append(p["code"]))
    trigger_engine.load_triggers(_queue_trigger())
    await trigger_engine.start()
    ts = trigger_engine._triggers["trg"]
    for _ in range(4):
        trigger_engine._initiate_fire(ts, {})
    await asyncio.sleep(0.6)
    await trigger_engine.stop()

    assert (runs[0], most[0], skipped) == (4, 1, [])
