"""An alert's wait is time that passed, not what the clock says.

A computer with no battery behind its clock starts on an old time and is put
right by the network minutes later, which can move the clock by hours at once.
A hold ("wrong for 5 minutes") or an absence rule's timeout measured on that
clock would be over in the same moment, and alert on a room that is fine.
"""

import time

import pytest

from openavc.cloud import alert_monitor
from openavc.cloud.alert_monitor import AlertMonitor
from openavc.core.device_presence import CONNECTING, PAUSED
from openavc.core.state_store import StateStore

from tests.test_cloud_alert_monitor import MockAgent, MockEventBus, _connect, _make_rule, alerts

HELD = {"key": "device.proj.status", "value": "error", "duration_seconds": 300}
SILENT = {"key_prefix": "device.", "threshold_seconds": 300}


async def _one_tick(monitor, monkeypatch):
    """The loop's own tick, without its 30 seconds."""
    async def no_wait(_seconds):
        monitor._running = False

    monkeypatch.setattr(alert_monitor.asyncio, "sleep", no_wait)
    await monitor._periodic_check_loop()
    monkeypatch.undo()


def _put_the_clock_right(monkeypatch, hours=6):
    """The wall clock jumps; no time has passed."""
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + hours * 3600)


@pytest.mark.asyncio
@pytest.mark.parametrize("rule_type, condition", [("pattern", HELD), ("absence", SILENT)])
async def test_a_clock_put_right_ends_no_wait(monkeypatch, rule_type, condition):
    agent, state = MockAgent(), StateStore()
    monitor = AlertMonitor(agent, state, MockEventBus())
    await _connect(monitor)
    monitor._on_rules_update_sync("cloud.alert_rules_update", {
        "rules": [_make_rule(rule_type=rule_type, condition=condition)],
    })
    state.set("device.proj.status", "error")

    _put_the_clock_right(monkeypatch)
    await _one_tick(monitor, monkeypatch)
    await monitor._drain()

    assert alerts(agent) == []
    await monitor.stop()


@pytest.mark.asyncio
async def test_a_clock_put_right_does_not_end_a_dial_back(monkeypatch):
    """A device let go from a pause is left alone while it dials back."""
    state = StateStore()
    monitor = AlertMonitor(MockAgent(), state, MockEventBus())
    await _connect(monitor)
    state.set("device.proj.presence", PAUSED)
    state.set("device.proj.presence", CONNECTING)

    _put_the_clock_right(monkeypatch)
    await _one_tick(monitor, monkeypatch)

    assert monitor._quiet.quiet("proj")
    await monitor.stop()
