"""An alert somebody marked resolved in the cloud (``alert_forget``).

The cloud names the system's own ids of the alerts a person closed. The alert
monitor forgets each one it still holds open, with its armed hold and what its
outbox holds of it, and judges the rule again at once, so a reading still
outside the rule raises a new alert under a new id.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from openavc.cloud.alert_monitor import AlertMonitor
from openavc.cloud.alert_outbox import LATER
from openavc.cloud.protocol import (
    ACTIVE_ALERTS, ALERT, ALERT_FORGET, ALERT_RESOLVED, MONITORS, ProtocolError,
)
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore

from tests.test_cloud_alert_redelivery import _agent as _wire_agent

KEY = "device.acme1.lamp_hours"


class _Agent:
    """What the monitor reaches for: send_owned, and whether it is connected."""

    def __init__(self, connected: bool = True):
        self.connected = connected
        self.sent: list[tuple[str, dict]] = []

    async def send_owned(self, msg_type, payload):
        if not self.connected:
            return LATER
        self.sent.append((msg_type, payload))
        return len(self.sent)


def _rule(**overrides) -> dict:
    rule = {
        "id": "r1", "name": "Lamp", "rule_type": "threshold", "enabled": True,
        "severity": "warning", "category": "device",
        "condition": {"key": KEY, "operator": ">", "value": 1500},
    }
    return {**rule, **overrides}


async def _monitor(agent: _Agent, *rules: dict) -> tuple[AlertMonitor, StateStore]:
    state = StateStore()
    monitor = AlertMonitor(agent, state, EventBus())
    await monitor.start()
    monitor._on_rules_update_sync("cloud.alert_rules_update", {"rules": list(rules)})
    return monitor, state


def _alert_traffic(agent: _Agent) -> list[tuple[str, dict]]:
    return [(t, p) for t, p in agent.sent if t in (ALERT, ALERT_RESOLVED)]


def _open_id(monitor: AlertMonitor, alert_key: str = f"rule:r1:{KEY}") -> str | None:
    return monitor._active_alerts.get(alert_key)


@pytest.mark.asyncio
async def test_a_reading_still_outside_the_rule_raises_a_new_alert_at_once():
    agent = _Agent()
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set(KEY, 1600)
        await monitor._drain()
        first = _open_id(monitor)
        assert first is not None

        # The reading has not moved, so nothing but the forget judges it again.
        monitor.forget([first])
        second = _open_id(monitor)
        assert second is not None and second != first
        await monitor._drain()
        raised = [p["alert_id"] for t, p in _alert_traffic(agent) if t == ALERT]
        assert raised == [first, second]
        assert not any(t == ALERT_RESOLVED for t, _ in _alert_traffic(agent))
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_a_reading_inside_the_resolve_band_raises_nothing_and_sends_no_clear():
    agent = _Agent()
    rule = _rule(condition={"key": KEY, "operator": ">", "value": 1500, "resolve_value": 1400})
    monitor, state = await _monitor(agent, rule)
    try:
        state.set(KEY, 1600)
        state.set(KEY, 1450)  # inside the band: still open
        first = _open_id(monitor)
        assert first is not None
        await monitor._drain()

        monitor.forget([first])
        assert _open_id(monitor) is None
        await monitor._drain()
        assert [t for t, _ in _alert_traffic(agent)] == [ALERT]

        # It is raised again when the reading next breaks the rule.
        state.set(KEY, 1700)
        assert _open_id(monitor) not in (None, first)
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_a_hold_starts_again_and_fires_after_its_duration_not_at_the_next_tick():
    agent = _Agent()
    rule = _rule(condition={"key": KEY, "operator": ">", "value": 1500, "duration_seconds": 60})
    monitor, state = await _monitor(agent, rule)
    try:
        state.set(KEY, 1600)
        monitor._pattern_timers[f"rule:r1:{KEY}"] = time.monotonic() - 120
        monitor._fire_what_has_held(time.monotonic())
        first = _open_id(monitor)
        assert first is not None

        monitor.forget([first])
        assert _open_id(monitor) is None
        armed = monitor._pattern_timers[f"rule:r1:{KEY}"]
        assert armed >= time.monotonic() - 5

        monitor._fire_what_has_held(time.monotonic() + 1)
        assert _open_id(monitor) is None
        monitor._fire_what_has_held(armed + 61)
        assert _open_id(monitor) not in (None, first)
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_a_rule_turned_off_is_not_raised_again():
    agent = _Agent()
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set(KEY, 1600)
        first = _open_id(monitor)
        monitor._on_rules_update_sync("cloud.alert_rules_update", {"rules": [_rule(enabled=False)]})
        assert _open_id(monitor) == first

        monitor.forget([first])
        assert _open_id(monitor) is None
        assert f"rule:r1:{KEY}" not in monitor._pattern_timers
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_what_the_outbox_holds_of_a_forgotten_alert_is_let_go():
    agent = _Agent(connected=False)
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set(KEY, 1600)
        first = _open_id(monitor)
        assert monitor._outbox.held_ids() == [first]

        monitor.forget([first])
        second = _open_id(monitor)
        assert monitor._outbox.held_ids() == [second]

        agent.connected = True
        monitor.connected()
        await monitor._drain()
        raised = [p["alert_id"] for t, p in agent.sent if t == ALERT]
        assert raised == [second]
        assert agent.sent[-1] == (ACTIVE_ALERTS, {"alert_ids": [second]})
        assert agent.sent[0][0] == MONITORS
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_an_id_not_open_here_changes_nothing():
    agent = _Agent()
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set(KEY, 1600)
        await monitor._drain()
        first = _open_id(monitor)
        held = monitor._outbox.held_ids()

        monitor.forget(["not-mine", "help:h1"])
        assert _open_id(monitor) == first
        assert monitor._outbox.held_ids() == held

        # One that already cleared here is not raised again either.
        state.set(KEY, 100)
        monitor.forget([first])
        assert _open_id(monitor) is None
        await monitor._drain()
        assert [t for t, _ in _alert_traffic(agent)] == [ALERT, ALERT_RESOLVED]
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_an_absence_alert_is_raised_again_at_the_next_periodic_check():
    agent = _Agent()
    rule = {
        "id": "r2", "name": "Quiet", "rule_type": "absence", "enabled": True,
        "severity": "warning", "category": "device",
        "condition": {"key_prefix": "device.acme1", "threshold_seconds": 60},
    }
    monitor, state = await _monitor(agent, rule)
    try:
        state.set(KEY, 1)
        now = time.monotonic()
        await monitor._run_periodic_checks(now + 120)
        first = _open_id(monitor, "rule:r2:acme1")
        assert first is not None

        monitor.forget([first])
        assert _open_id(monitor, "rule:r2:acme1") is None
        await monitor._run_periodic_checks(now + 150)
        assert _open_id(monitor, "rule:r2:acme1") not in (None, first)
    finally:
        await monitor.stop()


# --- The agent hands the message to the monitor ---


class _ForgetSpy:
    running = True

    def __init__(self):
        self.forgotten: list[list[str]] = []

    def forget(self, alert_ids):
        self.forgotten.append(alert_ids)


def _forget_msg(alert_ids: Any, seq: int = 1) -> dict:
    return {"type": ALERT_FORGET, "seq": seq, "payload": {"alert_ids": alert_ids}}


@pytest.mark.asyncio
async def test_the_agent_hands_alert_forget_to_the_monitor():
    agent = _wire_agent()
    agent._alert_monitor = _ForgetSpy()
    await agent._handle_message(_forget_msg(["a", "b"]))
    assert agent._alert_monitor.forgotten == [["a", "b"]]


@pytest.mark.asyncio
async def test_an_alert_forget_that_names_no_list_is_refused_and_forgets_nothing():
    # The receive loop logs a ProtocolError and reads on.
    agent = _wire_agent()
    agent._alert_monitor = _ForgetSpy()
    with pytest.raises(ProtocolError):
        await agent._handle_message(_forget_msg("a"))
    with pytest.raises(ProtocolError):
        await agent._handle_message(_forget_msg(None, seq=2))
    await agent._handle_message(_forget_msg([None, 7, "", "c"], seq=3))
    assert agent._alert_monitor.forgotten == [["c"]]


@pytest.mark.asyncio
async def test_an_alert_forget_with_no_monitor_running_changes_nothing():
    agent = _wire_agent()
    await agent._handle_message(_forget_msg(["a"]))
    spy = _ForgetSpy()
    spy.running = False
    agent._alert_monitor = spy
    await agent._handle_message(_forget_msg(["a"], seq=2))
    assert spy.forgotten == []
