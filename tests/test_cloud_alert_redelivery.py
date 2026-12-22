"""The agent's half of keeping a raised alert until the cloud has it.

The alert monitor's messages go through ``CloudAgent.send_owned``, which
numbers and signs them without buffering; the agent hands the monitor every
ack, every ``not_taken`` and the end of every connection; and the monitor
keeps evaluating while the connection is down, holding what it raises
(``cloud/alert_outbox.py``) until the next one.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest
from websockets.exceptions import ConnectionClosed

from openavc.cloud.agent import CloudAgent
from openavc.cloud.alert_monitor import AlertMonitor
from openavc.cloud.alert_outbox import LATER, NEVER
from openavc.cloud.protocol import (
    ACK, ACTIVE_ALERTS, ALERT, ALERT_RESOLVED, HEARTBEAT, MONITORS, NOT_TAKEN,
    build_alert_payload,
)
from openavc.cloud.sequencer import Sequencer
from openavc.core.event_bus import EventBus
from openavc.core.help_requests import REQUESTED, UNREACHABLE, KEY_STATE, HelpRequests
from openavc.core.state_store import StateStore


# --- The agent's send path for what the monitor owns ---


class _StubSession:
    def sign_outgoing(self, msg):
        msg["session"] = "sess-1"
        msg["sig"] = "f" * 64

    def verify_incoming(self, msg):
        return True

    def check_rotation(self, seq):
        return None


def _agent() -> CloudAgent:
    agent = CloudAgent.__new__(CloudAgent)
    agent._sequencer = Sequencer(100)
    agent._session = _StubSession()
    agent._ws = object()
    agent._connected = True
    agent._throttles = {}
    agent._enabled_capabilities = []
    agent._sig_failure_count = 0
    agent._alert_monitor = None
    agent._help_requests = None
    agent.raw_sent = []

    async def spy_raw(raw):
        agent.raw_sent.append(json.loads(raw))

    agent._send_raw_str = spy_raw
    return agent


def _alert(alert_id: str, message: str = "Lamp hours: 1600") -> dict[str, Any]:
    return build_alert_payload(
        alert_id=alert_id, rule_id="r1", severity="warning", category="device",
        device_id="acme1", message=message, detail={},
    )


@pytest.mark.asyncio
async def test_send_owned_numbers_and_signs_a_message_and_buffers_nothing():
    agent = _agent()
    assert await agent.send_owned(ALERT, _alert("a")) == 1
    assert await agent.send_owned(ALERT, _alert("b")) == 2
    assert agent._sequencer.buffer_count == 0
    assert [m["seq"] for m in agent.raw_sent] == [1, 2]
    assert agent.raw_sent[0]["sig"] == "f" * 64
    # A buffered message after them takes the next number.
    assert await agent.send_message(HEARTBEAT, {}) is True
    assert agent.raw_sent[-1]["seq"] == 3


@pytest.mark.asyncio
async def test_send_owned_answers_later_without_a_connection_or_while_throttled():
    agent = _agent()
    agent._connected = False
    assert await agent.send_owned(ALERT, _alert("a")) is LATER
    agent._connected = True
    agent._throttles["alert"] = asyncio.Event()
    assert await agent.send_owned(ALERT, _alert("a")) is LATER
    agent._throttles = {"global": asyncio.Event()}
    assert await agent.send_owned(ALERT, _alert("a")) is LATER
    assert agent.raw_sent == []


@pytest.mark.asyncio
async def test_send_owned_answers_never_for_a_message_too_large_for_the_wire():
    agent = _agent()
    assert await agent.send_owned(ALERT, _alert("a", message="x" * 2_000_000)) is NEVER
    assert agent.raw_sent == []
    assert agent._sequencer.next_seq == 1


@pytest.mark.asyncio
async def test_send_owned_answers_later_when_the_connection_closes_under_it():
    agent = _agent()

    async def closed(raw):
        raise ConnectionClosed(None, None)

    agent._send_raw_str = closed
    assert await agent.send_owned(ALERT, _alert("a")) is LATER


# --- What the agent hands the monitor ---


class _RecordingOutbox:
    def __init__(self, owns: set[int]):
        self.owns = set(owns)
        self.calls: list[tuple] = []

    def acknowledged(self, last_seq):
        self.calls.append(("acknowledged", last_seq))

    def not_taken(self, seq, wait):
        self.calls.append(("not_taken", seq, wait))
        return seq in self.owns

    def connection_ended(self):
        self.calls.append(("connection_ended",))


class _RecordingMonitor:
    """A monitor whose outbox records what the agent hands it."""

    def __init__(self, owns: set[int] = frozenset()):
        self.outbox = _RecordingOutbox(owns)

    @property
    def calls(self) -> list[tuple]:
        return self.outbox.calls


@pytest.mark.asyncio
async def test_every_ack_reaches_the_monitor_even_one_the_sequencer_has_seen():
    agent = _agent()
    agent._alert_monitor = _RecordingMonitor()
    ack = {"type": ACK, "seq": 1, "payload": {"last_seq": 4}}
    await agent._handle_message(ack)
    await agent._handle_message({**ack, "seq": 2})
    assert agent._alert_monitor.calls == [("acknowledged", 4), ("acknowledged", 4)]


@pytest.mark.asyncio
async def test_a_not_taken_for_the_monitors_message_goes_to_the_monitor_with_its_wait():
    agent = _agent()
    agent._alert_monitor = _RecordingMonitor(owns={3})
    await agent._handle_message({
        "type": NOT_TAKEN, "seq": 1, "payload": {"seq": 3, "retry_after_seconds": 12},
    })
    assert agent._alert_monitor.calls == [("not_taken", 3, 12.0)]


@pytest.mark.asyncio
async def test_a_not_taken_wait_is_clamped_like_a_throttles():
    agent = _agent()
    agent._alert_monitor = _RecordingMonitor(owns={3})
    await agent._handle_message({
        "type": NOT_TAKEN, "seq": 1, "payload": {"seq": 3, "retry_after_seconds": "soon"},
    })
    await agent._handle_message({
        "type": NOT_TAKEN, "seq": 2, "payload": {"seq": 3, "retry_after_seconds": 1e9},
    })
    from openavc.cloud.agent import THROTTLE_MAX_SECONDS
    waits = [call[2] for call in agent._alert_monitor.calls]
    assert waits == [30.0, THROTTLE_MAX_SECONDS]


class _HelpSpy:
    def __init__(self):
        self.refused: list[str] = []

    def not_taken(self, help_id):
        self.refused.append(help_id)


@pytest.mark.asyncio
async def test_a_not_taken_help_request_leaves_the_buffer_and_the_room_hears_it_was_not_sent():
    agent = _agent()
    agent._alert_monitor = _RecordingMonitor()
    agent._help_requests = _HelpSpy()
    await agent.send_message(ALERT, {**_alert("help:h1"), "category": "help"})
    await agent.send_message(HEARTBEAT, {})
    await agent._handle_message({
        "type": NOT_TAKEN, "seq": 1, "payload": {"seq": 1, "retry_after_seconds": 10},
    })
    assert agent._help_requests.refused == ["h1"]
    assert [m["type"] for m in agent._sequencer.get_unacked_messages()] == [HEARTBEAT]


@pytest.mark.asyncio
async def test_a_not_taken_for_another_buffered_message_drops_it_and_tells_nobody():
    agent = _agent()
    agent._help_requests = _HelpSpy()
    await agent.send_message(ALERT, _alert("a"))
    await agent._handle_message({
        "type": NOT_TAKEN, "seq": 1, "payload": {"seq": 1, "retry_after_seconds": 10},
    })
    assert agent._help_requests.refused == []
    assert agent._sequencer.buffer_count == 0


@pytest.mark.asyncio
async def test_the_end_of_a_connection_tells_the_monitor_and_does_not_stop_it():
    agent = _agent()
    monitor = _RecordingMonitor()
    agent._alert_monitor = monitor
    agent._tunnel_handler = agent._state_relay = agent._cert_manager = None
    agent._ws = agent._recv_task = agent._heartbeat_task = agent._watchdog_task = None
    await agent._connection_over()
    assert monitor.calls == [("connection_ended",)]


# --- The help request the cloud did not take ---


class _HelpEngine:
    def __init__(self):
        self.state = StateStore()
        self.events = EventBus()
        self.project = None
        self.cloud_agent = None


@pytest.mark.asyncio
async def test_a_help_request_the_cloud_did_not_take_reads_unreachable():
    engine = _HelpEngine()
    helps = HelpRequests(engine)
    helps.declare_keys()

    class _Agent:
        connected = True

        async def send_message(self, msg_type, payload):
            return True

    engine.cloud_agent = _Agent()
    result = await helps.raise_request(message="Projector will not start")
    assert engine.state.get(KEY_STATE) == REQUESTED
    helps.not_taken("someone-elses")
    assert engine.state.get(KEY_STATE) == REQUESTED
    helps.not_taken(result["help_id"])
    assert engine.state.get(KEY_STATE) == UNREACHABLE


# --- The monitor keeps evaluating while the connection is down ---


class _Agent:
    """What the monitor reaches for: send_owned, and whether it is connected."""

    def __init__(self, connected: bool = False):
        self.connected = connected
        self.sent: list[tuple[str, dict]] = []
        self.answers: list[Any] = []

    async def send_owned(self, msg_type, payload):
        if not self.connected:
            return LATER
        if self.answers:
            answer = self.answers.pop(0)
            if answer is LATER or answer is NEVER:
                return answer
        self.sent.append((msg_type, payload))
        return len(self.sent)


def _rule(**condition) -> dict:
    return {
        "id": "r1", "name": "Lamp", "rule_type": "threshold", "enabled": True,
        "severity": "warning", "category": "device",
        "condition": {"key": "device.acme1.lamp_hours", "operator": ">", "value": 1500, **condition},
    }


async def _monitor(agent: _Agent, *rules: dict) -> tuple[AlertMonitor, StateStore]:
    state = StateStore()
    monitor = AlertMonitor(agent, state, EventBus())
    await monitor.start()
    monitor._on_rules_update_sync("cloud.alert_rules_update", {"rules": list(rules)})
    return monitor, state


@pytest.mark.asyncio
async def test_an_alert_raised_while_offline_goes_on_the_reconnect_with_the_time_it_was_raised():
    agent = _Agent(connected=False)
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set("device.acme1.lamp_hours", 1600)
        await monitor._drain()
        assert agent.sent == []
        held = monitor._outbox.held_ids()
        assert len(held) == 1

        agent.connected = True
        monitor.connected()
        await monitor._drain()
        types = [t for t, _ in agent.sent]
        assert types == [MONITORS, ALERT, ACTIVE_ALERTS]
        raised = agent.sent[1][1]
        assert raised["alert_id"] == held[0]
        assert agent.sent[2][1] == {"alert_ids": held}
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_an_alert_raised_and_cleared_while_offline_goes_once_as_history():
    agent = _Agent(connected=False)
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set("device.acme1.lamp_hours", 1600)
        state.set("device.acme1.lamp_hours", 100)
        agent.connected = True
        monitor.connected()
        await monitor._drain()
        alert_traffic = [(t, p) for t, p in agent.sent if t in (ALERT, ALERT_RESOLVED)]
        [(msg_type, payload)] = alert_traffic
        assert msg_type == ALERT
        assert payload["resolved_reason"] == "recovered"
        assert payload["resolved_at"] >= payload["fired_at"]
        assert agent.sent[-1] == (ACTIVE_ALERTS, {"alert_ids": []})
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_sending_stops_at_the_first_later_and_keeps_the_order():
    agent = _Agent(connected=True)
    monitor, state = await _monitor(agent, _rule(), {**_rule(), "id": "r2", "condition": {
        "key": "device.acme1.temp", "operator": ">", "value": 50}})
    try:
        state.set("device.acme1.lamp_hours", 1600)
        state.set("device.acme1.temp", 60)
        agent.answers = [LATER]
        await monitor._drain()
        assert agent.sent == []
        await monitor._drain()
        assert [p["rule_id"] for t, p in agent.sent if t == ALERT] == ["r1", "r2"]
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_a_raise_too_large_to_send_is_dropped_and_raised_again_by_the_next_reading():
    agent = _Agent(connected=True)
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set("device.acme1.lamp_hours", 1600)
        agent.answers = [NEVER]
        await monitor._drain()
        assert monitor._active_alerts == {}
        assert len(monitor._outbox) == 0
        state.set("device.acme1.lamp_hours", 1700)
        await monitor._drain()
        assert [t for t, _ in agent.sent] == [ALERT]
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_the_monitor_acks_and_not_takens_through_its_outbox():
    agent = _Agent(connected=True)
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set("device.acme1.lamp_hours", 1600)
        await monitor._drain()
        [(_, payload)] = agent.sent
        assert monitor.outbox.not_taken(1, 0) is True
        await monitor._drain()
        assert [p["alert_id"] for _, p in agent.sent] == [payload["alert_id"]] * 2
        monitor.outbox.acknowledged(2)
        assert len(monitor._outbox) == 0
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_connected_runs_the_manifest_the_sweep_and_the_active_set_once_per_connection():
    agent = _Agent(connected=True)
    monitor, state = await _monitor(agent, _rule())
    try:
        state.set("device.acme1.lamp_hours", 1600)
        await monitor._drain()
        monitor.outbox.acknowledged(len(agent.sent))
        agent.sent.clear()
        monitor.outbox.connection_ended()
        monitor.connected()
        await monitor._drain()
        # Still firing, so the sweep raises nothing new; the set names it.
        assert [t for t, _ in agent.sent] == [MONITORS, ACTIVE_ALERTS]
        assert agent.sent[1][1]["alert_ids"] == list(monitor._active_alerts.values())
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_a_host_reading_is_not_judged_while_the_connection_that_feeds_it_is_down():
    agent = _Agent(connected=True)
    rule = {**_rule(key="system.cpu_percent", value=90, duration_seconds=60), "id": "cpu"}
    monitor, state = await _monitor(agent, rule)
    try:
        state.set("system.cpu_percent", 95)
        monitor._pattern_timers["rule:cpu:system.cpu_percent"] -= 3600  # armed an hour ago
        agent.connected = False
        await monitor._run_periodic_checks(time.monotonic())
        assert monitor._active_alerts == {}
        # Back, before the first heartbeat has written a fresh reading: the
        # hold starts again from the reconnect, not from before the outage.
        agent.connected = True
        monitor.connected()
        await monitor._run_periodic_checks(time.monotonic() + 30)
        assert monitor._active_alerts == {}
        await monitor._run_periodic_checks(time.monotonic() + 61)
        assert list(monitor._active_alerts) == ["rule:cpu:system.cpu_percent"]
    finally:
        await monitor.stop()


@pytest.mark.asyncio
async def test_turning_alerts_off_drops_what_is_held_and_forgets_the_alerts_the_cloud_never_had():
    agent = _Agent(connected=False)
    monitor, state = await _monitor(agent, _rule())
    state.set("device.acme1.lamp_hours", 1600)
    assert monitor._active_alerts
    await monitor.stop()
    assert len(monitor._outbox) == 0
    assert monitor._active_alerts == {}
