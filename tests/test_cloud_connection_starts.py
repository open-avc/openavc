"""What the cloud sends, refuses, or cuts off while a connection is starting.

The agent sends a snapshot of the whole room as it connects. On a large one
that takes a while, and the session is live meanwhile: the alert rules come
in, the cloud may ask it to slow down, and the connection may drop. Run
through the agent's own connection loop against a socket a test feeds.
"""

from __future__ import annotations

import asyncio

import pytest

from openavc.cloud.protocol import STATE_BATCH
from openavc.cloud.state_relay import StateRelay
from tests.test_cloud_requests_in_flight import _Socket, _until
from tests.test_cloud_resume_order import RESUME_FROM, RULES, _line_up, _Reconnect, _signed

FEATURES = {"features": {"state_forwarding": True, "alerts": True}, "state_batch_interval": 0.01}


@pytest.fixture
async def run(monkeypatch):
    connection = _Reconnect(monkeypatch)
    connection.agent._apply_config = lambda _config: connection.agent._config.update(FEATURES)
    connection.agent._state_relay = StateRelay(connection.agent, connection.agent.state)
    yield connection
    await connection.agent.stop()


def _values(socket: _Socket, key: str) -> list:
    return [change["value"] for msg in socket.of_type(STATE_BATCH)
            for change in msg["payload"]["changes"] if change["key"] == key]


async def test_the_alert_rules_that_arrive_during_the_snapshot_are_taken(run):
    from openavc.cloud.alert_monitor import AlertMonitor

    run.agent._alert_monitor = AlertMonitor(run.agent, run.agent.state, run.events)
    sent = run.first.send

    async def slow(raw):
        await asyncio.sleep(0.02)
        await sent(raw)

    run.first.send = slow
    _line_up(run.first, _signed("alert_rules_update", 1, {"rules": RULES}))

    await run.agent.connect()
    await _until(lambda: run.agent._alert_monitor._rules)


async def test_a_connection_that_drops_during_its_snapshot_leaves_no_loop_running(run):
    from websockets.exceptions import ConnectionClosed

    async def dropped(raw):
        await asyncio.sleep(0.01)
        raise ConnectionClosed(None, None)

    run.first.send = dropped
    agent = run.agent
    await agent.connect()
    await _until(lambda: agent._heartbeat_task and not agent._ws)
    first = agent._heartbeat_task
    _line_up(run.second, RESUME_FROM)
    run.reconnect()
    await _until(lambda: agent._heartbeat_task is not first)

    assert first.done()
    assert not agent._heartbeat_task.done()


@pytest.mark.parametrize("limit", ["state_batch", "global"])
async def test_a_change_the_cloud_refused_or_asked_to_wait_with_is_sent_after(run, limit):
    state = run.agent.state
    await run.agent.connect()
    await _until(lambda: run.first.of_type(STATE_BATCH))
    state.set("device.projector.power", "on")
    await _until(lambda: _values(run.first, "device.projector.power") == ["on"])

    # The cloud took nothing it was sent just now, and says so without a name.
    _line_up(run.first, _signed("throttle", 1, {"limit": limit, "retry_after_seconds": 1}))
    await _until(lambda: run.agent.held_back(STATE_BATCH))
    state.set("device.projector.connected", False)
    await asyncio.sleep(0.1)
    assert _values(run.first, "device.projector.connected") == []

    await _until(lambda: _values(run.first, "device.projector.connected") == [False], 3)
    assert _values(run.first, "device.projector.power") == ["on", "on"]
