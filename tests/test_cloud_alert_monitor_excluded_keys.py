"""A reading the cloud never gets is never judged by the alert monitor.

``state_relay.is_cloud_excluded_key`` names the keys that never leave this
system for the cloud: the agent's own ``system.cloud.*`` and the peer state
under ``isc.*``. The monitor leaves them alone on every path that judges a
reading: a change, and the sweep of the state as it stands when the system
connects, when the cloud's rules arrive and when the project changes. A sweep
that judged one raised an alert that no later change could clear, because a
change to that key is never judged.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from openavc.cloud.alert_monitor import AlertMonitor
from openavc.cloud.alert_outbox import LATER
from openavc.cloud.protocol import ACTIVE_ALERTS, ALERT, ALERT_RESOLVED
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore

#: Keys the cloud never gets, one from each excluded family.
EXCLUDED = ["isc.room2.volume", "system.cloud.latency_ms"]


class _Agent:
    """What the monitor reaches for: send_owned, and whether it is connected."""

    def __init__(self) -> None:
        self.connected = True
        self.sent: list[tuple[str, dict]] = []

    async def send_owned(self, msg_type: str, payload: dict) -> Any:
        if not self.connected:
            return LATER
        self.sent.append((msg_type, payload))
        return len(self.sent)


def _limit_rule(key: str, **condition: Any) -> dict:
    return {
        "id": "r1", "name": "Too loud", "rule_type": "threshold", "enabled": True,
        "severity": "warning", "category": "device",
        "condition": {"key": key, "operator": ">", "value": 80, **condition},
    }


def _raised(agent: _Agent) -> list[dict]:
    return [p for t, p in agent.sent if t == ALERT]


def _last_open_set(agent: _Agent) -> dict:
    return [p for t, p in agent.sent if t == ACTIVE_ALERTS][-1]


async def _connected_with(
    state: StateStore, *, cloud_rules: list[dict] = (), monitors: list[dict] = (),
) -> tuple[_Agent, AlertMonitor]:
    """Start the monitor over ``state`` as it already stands, hand it the
    cloud's rules as a push does, then do a connection's work."""
    agent = _Agent()
    monitor = AlertMonitor(agent, state, EventBus(), monitors_provider=lambda: list(monitors))
    await monitor.start()
    if cloud_rules:
        monitor._on_rules_update_sync("cloud.alert_rules_update", {"rules": list(cloud_rules)})
    monitor.connected()
    await monitor._drain()
    return agent, monitor


@pytest.mark.asyncio
@pytest.mark.parametrize("key", EXCLUDED)
async def test_a_cloud_rule_raises_nothing_on_a_reading_the_cloud_never_gets(key):
    state = StateStore()
    state.set(key, 92)
    agent, monitor = await _connected_with(state, cloud_rules=[_limit_rule(key)])
    try:
        assert _raised(agent) == []
        assert _last_open_set(agent) == {"alert_ids": []}
    finally:
        await monitor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("key", EXCLUDED)
async def test_a_project_monitor_raises_nothing_on_a_reading_the_cloud_never_gets(key):
    state = StateStore()
    state.set(key, 92)
    agent, monitor = await _connected_with(
        state, monitors=[{"key": key, "label": "Volume", "normal_min": 0, "normal_max": 80}],
    )
    try:
        assert _raised(agent) == []
        assert _last_open_set(agent) == {"alert_ids": []}
    finally:
        await monitor.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("key", EXCLUDED)
async def test_a_hold_is_never_armed_on_a_reading_the_cloud_never_gets(key):
    state = StateStore()
    state.set(key, 92)
    agent, monitor = await _connected_with(
        state, cloud_rules=[_limit_rule(key, duration_seconds=60)],
    )
    try:
        await monitor._run_periodic_checks(time.monotonic() + 120)
        await monitor._drain()
        assert _raised(agent) == []
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_a_wildcard_rule_judges_only_the_readings_the_cloud_gets():
    state = StateStore()
    state.set("var.volume", 92)
    state.set("isc.room2.volume", 92)
    agent, monitor = await _connected_with(state, cloud_rules=[_limit_rule("*.volume")])
    try:
        assert [p["detail"]["key"] for p in _raised(agent)] == ["var.volume"]

        # A change to either is judged alike: the excluded one stays left alone.
        state.set("isc.room2.volume", 95)
        state.set("var.volume", 30)
        await monitor._drain()
        assert len(_raised(agent)) == 1
        assert [t for t, _ in agent.sent if t == ALERT_RESOLVED] == [ALERT_RESOLVED]
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_the_sweep_and_a_change_leave_out_the_same_keys(monkeypatch):
    """Both paths ask the relay's one rule, so a key it excludes is left alone
    by each: a copy of the rule in the monitor would judge it on one path."""
    monkeypatch.setattr(
        "openavc.cloud.alert_monitor.is_cloud_excluded_key",
        lambda key: key == "var.backstage_level",
        raising=False,
    )
    state = StateStore()
    state.set("var.backstage_level", 92)
    state.set("var.house_level", 92)
    agent, monitor = await _connected_with(
        state, cloud_rules=[_limit_rule("var.*_level")],
    )
    try:
        # The sweep: only the key the rule leaves in.
        assert [p["detail"]["key"] for p in _raised(agent)] == ["var.house_level"]

        # A change: the same.
        state.set("var.backstage_level", 95)
        await monitor._drain()
        assert [p["detail"]["key"] for p in _raised(agent)] == ["var.house_level"]
    finally:
        await monitor.stop()
