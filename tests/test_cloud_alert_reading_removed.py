"""An alert whose reading went away is not reported as recovered.

An alert closes when its reading can no longer be judged. A reading that came
back is a recovery, and the cloud counts the alert's span as the time the
fault took to fix. A reading that was removed (its device deleted, or taken
down and set up again when it was edited) is not a repair, and is reported
with a reason of its own, so a service report does not count it as one.
"""

import asyncio
import uuid

import pytest

from openavc.cloud.alert_monitor import AlertMonitor
from openavc.cloud.protocol import RESOLVED_READING_REMOVED, RESOLVED_RECOVERED
from openavc.core.state_store import StateStore

from tests.test_cloud_alert_monitor import MockAgent, MockEventBus, _connect, _make_rule, alerts

KEY = "device.projector1.lamp_hours"


async def _monitor_with_an_open_alert():
    agent = MockAgent()
    state = StateStore()
    monitor = AlertMonitor(agent, state, MockEventBus())
    await _connect(monitor)
    monitor._on_rules_update_sync("cloud.alert_rules_update", {"rules": [_make_rule(
        rule_id=str(uuid.uuid4()), condition={"key": KEY, "operator": ">", "value": 1500},
    )]})
    state.set(KEY, 1600)
    await _settle(monitor)
    assert [t for t, _ in alerts(agent)] == ["alert"]
    return agent, state, monitor


async def _settle(monitor):
    await asyncio.sleep(0)
    await monitor._drain()


def _closes(agent):
    return [p for t, p in alerts(agent) if t == "alert_resolved"]


@pytest.mark.asyncio
async def test_a_reading_that_came_back_is_a_recovery():
    agent, state, monitor = await _monitor_with_an_open_alert()
    state.set(KEY, 1400)
    await _settle(monitor)
    assert [c["reason"] for c in _closes(agent)] == [RESOLVED_RECOVERED]
    await monitor.stop()


@pytest.mark.asyncio
async def test_a_blank_reading_is_still_a_recovery():
    """A key the device empties on reconnect (its offline reason) is there,
    holding nothing: the device came back."""
    agent, state, monitor = await _monitor_with_an_open_alert()
    state.set(KEY, None)
    await _settle(monitor)
    assert [c["reason"] for c in _closes(agent)] == [RESOLVED_RECOVERED]
    await monitor.stop()


@pytest.mark.asyncio
async def test_a_deleted_device_s_alert_closes_as_its_reading_removed():
    agent, state, monitor = await _monitor_with_an_open_alert()
    state.delete(KEY)
    await _settle(monitor)
    assert [c["reason"] for c in _closes(agent)] == [RESOLVED_READING_REMOVED]
    await monitor.stop()


@pytest.mark.asyncio
async def test_an_edited_device_s_alert_closes_once_as_its_reading_removed():
    """An edit takes the device down (every key deleted) and sets it up again
    (each declared variable seeded empty): one close, not a repair."""
    agent, state, monitor = await _monitor_with_an_open_alert()
    state.delete(KEY)
    state.set(KEY, None)
    await _settle(monitor)
    assert [c["reason"] for c in _closes(agent)] == [RESOLVED_READING_REMOVED]
    await monitor.stop()
