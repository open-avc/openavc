"""A reconnect replays what the agent held, whatever the cloud sends before
it answers the resume.

After a reconnect's handshake the agent asks the cloud to replay what it
still holds (``resume``) and waits for ``resume_from``. The cloud sends some
messages of its own as a connection starts (the alert rules), and one of them
can reach the agent first. That message is kept and handled once the replay
is done, in the order it came, and the replay goes ahead: neither the held
messages nor the early one is lost.

These run the agent's own connection loop and its real resume exchange,
against a socket whose downstream frames the test lines up.
"""

from __future__ import annotations

import asyncio
import json
import logging

import pytest

import openavc.cloud.agent as agent_mod
from openavc.cloud import handshake as handshake_mod
from openavc.cloud.agent import DEFAULT_CAPABILITIES, CloudAgent
from openavc.cloud.crypto import generate_system_key
from openavc.cloud.handshake import HandshakeResult
from openavc.cloud.session import Session
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.core.supervision import Schedule
from tests.test_cloud_requests_in_flight import _returns, _Socket, _until

RULES = [{"id": "r1", "name": "Projector lamp", "rule_type": "threshold",
          "condition": {"key": "device.proj1.lamp_hours", "operator": ">", "value": 2000},
          "severity": "warning", "category": "device", "enabled": True, "is_builtin": False}]


def _signed(msg_type: str, seq: int, payload: dict) -> dict:
    """A downstream session message (the test's session takes every signature)."""
    return {"type": msg_type, "ts": "2026-12-16T12:00:00.000Z", "seq": seq,
            "session": "tok", "sig": "x", "payload": payload}


def _line_up(socket: _Socket, msg: dict) -> None:
    """Queue a whole downstream frame (sequence and signature included)."""
    socket.inbox.put_nowait(json.dumps(msg))


RESUME_FROM = {"type": "resume_from", "ts": "2026-12-16T12:00:00.000Z",
               "payload": {"replay_from_seq": 1}}


class _Reconnect:
    """An agent on its first connection, with a second one lined up behind it."""

    def __init__(self, monkeypatch):
        monkeypatch.setattr(agent_mod, "RECONNECT", Schedule(first=0.01, factor=1, cap=0.01, jitter=0))
        monkeypatch.setattr(Session, "verify_incoming", lambda self, msg: True)
        self.events = EventBus()
        self.agent = CloudAgent(StateStore(), self.events, None, {
            "endpoint": "wss://cloud.example.com/agent/v1", "system_id": "s1",
            "system_key": generate_system_key().hex(),
        })
        self.first, self.second = _Socket(), _Socket()
        self._go = asyncio.Event()
        sockets = [self.first, self.second]

        async def connect(*_args, **_kwargs):
            if sockets[0] is not self.first:
                await self._go.wait()
            return sockets.pop(0)

        result = HandshakeResult(
            session_id="s-1", session_token="tok", signing_key=b"k" * 32,
            session_expires="", enabled_capabilities=list(DEFAULT_CAPABILITIES), config={},
        )
        monkeypatch.setattr(agent_mod.websockets, "connect", connect)
        monkeypatch.setattr(agent_mod.Handshake, "perform", lambda self, **_kw: _returns(result))

    async def held_while_away(self) -> dict:
        """Connect, send a message the cloud never acknowledges, and drop the
        connection: the message waits for the next one."""
        await self.agent.connect()
        await _until(lambda: self.agent.connected)
        await self.agent._send_signed("heartbeat", {"uptime_seconds": 4242})
        await self.first.close()
        await _until(lambda: not self.agent.connected)
        return self.first.of_type("heartbeat")[-1]

    def reconnect(self) -> None:
        self._go.set()


def _replayed(socket: _Socket) -> list[dict]:
    return [m for m in socket.of_type("heartbeat") if m["payload"].get("uptime_seconds") == 4242]


@pytest.mark.asyncio
async def test_a_message_the_cloud_sends_before_resume_from_is_kept_and_the_held_ones_replayed(
    monkeypatch, caplog,
):
    run = _Reconnect(monkeypatch)
    heard: list[dict] = []

    async def rules(event, payload):
        heard.append(payload)

    run.events.on("cloud.alert_rules_update", rules)
    try:
        await run.held_while_away()
        _line_up(run.second, _signed("alert_rules_update", 1, {"rules": RULES}))
        _line_up(run.second, RESUME_FROM)
        with caplog.at_level(logging.INFO, logger="openavc.cloud.agent"):
            run.reconnect()
            await _until(lambda: run.agent.connected and heard)

        assert [m["type"] for m in run.second.sent[:2]] == ["resume", "heartbeat"]
        assert _replayed(run.second), "the held heartbeat was not replayed"
        assert heard == [{"rules": RULES}]
        assert "resume rejected" not in caplog.text

        # The next message the cloud numbers is 2: no gap, so nothing is reported.
        _line_up(run.second, _signed("ping", 2, {"nonce": "n1"}))
        await _until(lambda: run.second.of_type("pong"))
        assert run.second.of_type("gap_report") == []
    finally:
        await run.agent.stop()


@pytest.mark.asyncio
async def test_what_came_early_is_handled_in_the_order_it_came(monkeypatch):
    run = _Reconnect(monkeypatch)
    order: list[str] = []

    async def rules(event, payload):
        order.append(payload["rules"][0]["id"])

    run.events.on("cloud.alert_rules_update", rules)
    try:
        await run.held_while_away()
        _line_up(run.second, _signed("alert_rules_update", 1, {"rules": [dict(RULES[0], id="first")]}))
        _line_up(run.second, _signed("alert_rules_update", 2, {"rules": [dict(RULES[0], id="second")]}))
        _line_up(run.second, RESUME_FROM)
        run.reconnect()
        await _until(lambda: len(order) == 2)

        assert order == ["first", "second"]
        assert _replayed(run.second)
    finally:
        await run.agent.stop()


@pytest.mark.asyncio
async def test_a_resume_that_goes_unanswered_still_hands_on_what_came(monkeypatch, caplog):
    """No resume_from in time: the held messages are dropped as before, but a
    message the cloud did send in the meantime is still handled."""
    monkeypatch.setattr(handshake_mod, "HANDSHAKE_TIMEOUT", 0.2)
    run = _Reconnect(monkeypatch)
    heard: list[dict] = []

    async def rules(event, payload):
        heard.append(payload)

    run.events.on("cloud.alert_rules_update", rules)
    try:
        await run.held_while_away()
        _line_up(run.second, _signed("alert_rules_update", 1, {"rules": RULES}))
        with caplog.at_level(logging.WARNING, logger="openavc.cloud.agent"):
            run.reconnect()
            await _until(lambda: run.agent.connected and heard)

        assert heard == [{"rules": RULES}]
        assert "resume rejected" in caplog.text
        assert _replayed(run.second) == []
    finally:
        await run.agent.stop()
