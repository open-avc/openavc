"""A request from the cloud runs as its own task, so the agent keeps reading
its connection while one runs.

The receive loop hands each request (a message the wire contract gives an
answer) to the requests in flight and goes back to reading: a ping is
answered, and an ack taken, while a slow device command or a diagnostic runs.
The silence watchdog counts what arrived, so a long request is never taken
for a dead connection. A reconnect cancels no request: an answer made while
there is no connection is held and sent once the next one is up. A stop ends
the requests still running and answers each in kind, while the connection can
still carry it.

These run the agent's own receive loop, dispatch and real CommandHandler with
a device send that takes longer than the test's watchdog deadline.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

import openavc.cloud.agent as agent_mod
from openavc.cloud.agent import DEFAULT_CAPABILITIES, CloudAgent
from openavc.cloud.answer import STOPPED
from openavc.cloud.command_handler import CommandHandler
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore


class _Session:
    """Signs nothing and accepts everything: the session is not under test."""

    def verify_incoming(self, msg):
        return True

    def sign_outgoing(self, msg):
        pass

    def check_rotation(self, seq):
        pass

    def invalidate(self):
        pass


class _Socket:
    """A connection whose downstream frames a test feeds and whose upstream
    frames it reads, in the order they were sent."""

    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed = False

    async def recv(self) -> str:
        from websockets.exceptions import ConnectionClosed

        frame = await self.inbox.get()
        if frame is None:
            self.closed = True
            raise ConnectionClosed(None, None)
        return frame

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    async def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.inbox.put_nowait(None)

    def feed(self, msg_type: str, payload: dict) -> None:
        self.inbox.put_nowait(json.dumps({"type": msg_type, "payload": payload}))

    def of_type(self, msg_type: str) -> list[dict]:
        return [msg for msg in self.sent if msg["type"] == msg_type]

    def sent_before(self, first: str, then: str) -> bool:
        """Whether the first ``first`` frame went out ahead of the first
        ``then``. Order, not the loop's clock: two sends inside one tick of a
        coarse clock read the same time."""
        types = [msg["type"] for msg in self.sent]
        return types.index(first) < types.index(then)


class _Devices:
    """One device whose command takes ``delay`` seconds and answers "done"."""

    def __init__(self, delay: float):
        self.delay = delay
        self.state = StateStore()
        self.started = asyncio.Event()
        self.finished = False
        self.cancelled = False

    def params_shown(self, device_id, command, params):
        return params

    def get_driver(self, device_id):
        return None

    async def send_command(self, device_id, command, params):
        self.started.set()
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        self.finished = True
        return "done"


def _agent(delay: float) -> tuple[CloudAgent, _Socket, _Devices]:
    devices = _Devices(delay)
    events = EventBus()
    agent = CloudAgent(StateStore(), events, devices, {
        "endpoint": "wss://cloud.example.com/agent/v1", "system_id": "s1",
    })
    socket = _Socket()
    agent._ws = socket
    agent._session = _Session()
    agent._running = True
    agent._connected = True
    agent._enabled_capabilities = list(DEFAULT_CAPABILITIES)
    agent.set_command_handler(CommandHandler(agent, devices, events))
    return agent, socket, devices


def _command(socket: _Socket, request_id: str = "r1") -> None:
    socket.feed("command", {
        "request_id": request_id, "device_id": "acme1", "command": "power_on",
        "params": {}, "user_id": "u1", "user_name": "Pat",
    })


async def _until(check, timeout: float = 5.0) -> None:
    async def wait():
        while not check():
            await asyncio.sleep(0.01)

    await asyncio.wait_for(wait(), timeout)


@pytest.mark.asyncio
async def test_a_ping_is_answered_while_a_device_command_runs():
    agent, socket, devices = _agent(delay=1.0)
    loop = asyncio.create_task(agent._receive_loop())
    try:
        _command(socket)
        await asyncio.wait_for(devices.started.wait(), 1)
        socket.feed("ping", {"nonce": "n1"})

        await _until(lambda: socket.of_type("command_result"))
        assert socket.of_type("pong")[0]["payload"]["nonce"] == "n1"
        # The pong went out while the command still ran, not after it.
        assert socket.sent_before("pong", "command_result")
        assert socket.of_type("command_result")[0]["payload"]["success"] is True
    finally:
        await socket.close()
        await loop


@pytest.mark.asyncio
async def test_the_watchdog_counts_what_arrived_while_a_command_ran(monkeypatch):
    # A 3 s device send under a 1.5 s silence deadline, with pings arriving
    # while it runs: the connection stays up and the command answers.
    monkeypatch.setattr(agent_mod, "DOWNSTREAM_SILENCE_TIMEOUT", 1.5)
    monkeypatch.setattr(agent_mod, "_WATCHDOG_CHECK_INTERVAL", 0.25)
    agent, socket, devices = _agent(delay=3.0)
    agent._last_downstream_at = asyncio.get_running_loop().time()
    recv = asyncio.create_task(agent._receive_loop())
    watchdog = asyncio.create_task(agent._liveness_watchdog())
    steady = asyncio.create_task(agent._await_steady_state(recv, watchdog))

    async def pings():
        for n in range(40):
            socket.feed("ping", {"nonce": f"n{n}"})
            await asyncio.sleep(0.1)

    pinger = asyncio.create_task(pings())
    try:
        _command(socket)
        await _until(lambda: socket.of_type("command_result"), timeout=6)
        assert socket.closed is False
        assert devices.finished is True
        assert socket.of_type("command_result")[0]["payload"]["success"] is True
    finally:
        pinger.cancel()
        await socket.close()
        await asyncio.wait_for(steady, 5)


@pytest.mark.asyncio
async def test_a_dropped_connection_does_not_cancel_a_running_request():
    agent, socket, devices = _agent(delay=0.5)
    recv = asyncio.create_task(agent._receive_loop())
    _command(socket)
    await asyncio.wait_for(devices.started.wait(), 1)

    # The connection drops: the steady-state tasks end, the agent is not connected.
    await socket.close()
    await asyncio.wait_for(recv, 1)
    agent._connected = False
    agent._ws = None

    await _until(lambda: devices.finished)
    assert devices.cancelled is False
    # Nothing could be sent; the answer is held, not dropped.
    assert socket.of_type("command_result") == []

    # The next connection sends it.
    fresh = _Socket()
    agent._ws = fresh
    agent._connected = True
    await agent._send_held_answers()
    answers = fresh.of_type("command_result")
    assert [a["payload"]["request_id"] for a in answers] == ["r1"]
    assert answers[0]["payload"]["success"] is True


@pytest.mark.asyncio
async def test_a_stop_answers_each_request_it_ends():
    agent, socket, devices = _agent(delay=30)
    recv = asyncio.create_task(agent._receive_loop())
    _command(socket)
    await asyncio.wait_for(devices.started.wait(), 1)

    await agent.stop()
    await asyncio.wait_for(recv, 1)

    assert devices.cancelled is True
    answers = socket.of_type("command_result")
    assert len(answers) == 1
    answer = answers[0]["payload"]
    assert answer["request_id"] == "r1"
    assert answer["success"] is False
    assert answer["sentence"] == STOPPED


@pytest.mark.asyncio
async def test_a_stop_from_inside_a_request_does_not_cancel_that_request():
    agent, socket, _devices = _agent(delay=0)
    stopped = asyncio.Event()

    class _StopsTheAgent:
        async def handle(self, msg):
            await agent.stop()
            stopped.set()

    agent.set_command_handler(_StopsTheAgent())
    await agent._handle_message({"type": "restart", "payload": {
        "request_id": "r1", "mode": "graceful", "user_id": "u1", "user_name": "Pat",
    }})
    await asyncio.wait_for(stopped.wait(), 2)


@pytest.mark.asyncio
async def test_an_ai_tool_call_runs_as_a_request_the_stop_ends():
    from openavc.cloud.ai_tool_handler import AIToolHandler

    agent, socket, _devices = _agent(delay=0)
    handler = AIToolHandler(agent, _devices, EventBus(), project_path=None)
    started = asyncio.Event()

    async def hang(_tool_input: dict) -> dict:
        started.set()
        await asyncio.sleep(30)
        return {}

    handler._tools["get_logs"] = hang
    agent.set_ai_tool_handler(handler)
    await agent._handle_message({"type": "ai_tool_call", "payload": {
        "request_id": "t1", "tool_name": "get_logs", "tool_input": {},
    }})
    await asyncio.wait_for(started.wait(), 1)
    assert agent._in_flight.running == 1

    await agent.stop()
    assert agent._in_flight.running == 0
    answer = socket.of_type("ai_tool_result")[0]["payload"]
    assert (answer["request_id"], answer["success"], answer["error"]) == ("t1", False, STOPPED)


@pytest.mark.asyncio
async def test_a_request_past_the_limit_is_refused_in_kind(monkeypatch):
    from openavc.cloud import in_flight

    monkeypatch.setattr(in_flight, "MAX_RUNNING", 1)
    agent, socket, devices = _agent(delay=30)
    await agent._handle_message({"type": "command", "payload": {
        "request_id": "r1", "device_id": "acme1", "command": "power_on",
        "params": {}, "user_id": "u1", "user_name": "Pat",
    }})
    await asyncio.wait_for(devices.started.wait(), 1)
    await agent._handle_message({"type": "command", "payload": {
        "request_id": "r2", "device_id": "acme1", "command": "power_on",
        "params": {}, "user_id": "u1", "user_name": "Pat",
    }})

    refused = socket.of_type("command_result")
    assert [a["payload"]["request_id"] for a in refused] == ["r2"]
    assert refused[0]["payload"]["success"] is False
    assert refused[0]["payload"]["error"] == in_flight.BUSY
    await agent.stop()


def _held(agent: CloudAgent) -> list[Any]:
    return agent._in_flight.take_held()


@pytest.mark.asyncio
async def test_answers_held_past_the_limit_drop_the_oldest(monkeypatch):
    from openavc.cloud import in_flight

    monkeypatch.setattr(in_flight, "MAX_HELD", 2)
    agent, _socket, _devices = _agent(delay=0)
    agent._connected = False
    for request_id in ("r1", "r2", "r3"):
        assert await agent.send_message("command_result", {
            "request_id": request_id, "success": True,
        }) is True
    assert [payload["request_id"] for _type, payload in _held(agent)] == ["r2", "r3"]


@pytest.mark.asyncio
async def test_a_stop_forgets_the_answers_it_held():
    agent, _socket, _devices = _agent(delay=0)
    agent._connected = False
    await agent.send_message("command_result", {"request_id": "r1", "success": True})
    await agent.stop()
    assert _held(agent) == []


# An answer the cloud's throttle meets is held, not dropped: the cloud waits
# for it (an AI tool's result above all, which a chat shows as still running
# until its wait runs out), and dropping it never re-runs the request. It goes
# once the throttle lifts, once, and is held again while another still holds it.


def _throttle(agent: CloudAgent, limit: str) -> None:
    """The cloud throttles ``limit``; the test lifts it (``_lift``)."""
    agent._handle_throttle({"type": "throttle", "payload": {"limit": limit, "retry_after_seconds": 30}})


async def _lift(agent: CloudAgent, limit: str) -> None:
    agent._throttle_tasks[limit].cancel()
    await agent._unthrottle(limit, 0)


def _tool_result(request_id: str) -> dict:
    return {"request_id": request_id, "success": True, "result": {"value": request_id}, "error": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["ai_tool_result", "global"])
async def test_a_burst_of_answers_a_throttle_meets_each_goes_once_it_lifts(limit):
    agent, socket, _devices = _agent(delay=0)
    _throttle(agent, limit)

    for n in range(40):
        assert await agent.send_message("ai_tool_result", _tool_result(f"r{n}")) is True
    assert socket.of_type("ai_tool_result") == []

    await _lift(agent, limit)
    sent = socket.of_type("ai_tool_result")
    assert [m["payload"]["request_id"] for m in sent] == [f"r{n}" for n in range(40)]
    assert [m["payload"]["result"] for m in sent] == [{"value": f"r{n}"} for n in range(40)]
    assert _held(agent) == []


@pytest.mark.asyncio
async def test_an_answer_still_throttled_when_one_throttle_lifts_waits_for_the_other():
    agent, socket, _devices = _agent(delay=0)
    _throttle(agent, "global")
    _throttle(agent, "ai_tool_result")
    await agent.send_message("ai_tool_result", _tool_result("r1"))

    await _lift(agent, "global")
    assert socket.of_type("ai_tool_result") == []

    await _lift(agent, "ai_tool_result")
    assert [m["payload"]["request_id"] for m in socket.of_type("ai_tool_result")] == ["r1"]


@pytest.mark.asyncio
async def test_a_throttle_on_one_type_holds_no_other_answer():
    agent, socket, _devices = _agent(delay=0)
    _throttle(agent, "command_result")
    await agent.send_message("ai_tool_result", _tool_result("r1"))
    assert [m["payload"]["request_id"] for m in socket.of_type("ai_tool_result")] == ["r1"]
    assert _held(agent) == []


def _tunnel_open(socket: _Socket, tunnel_id: str = "tun1") -> None:
    socket.feed("tunnel_open", {
        "tunnel_id": tunnel_id, "tunnel_token": "tok",
        "tunnel_data_url": f"wss://cloud.example.com/agent/v1/tunnel/{tunnel_id}",
        "authorized_session": "owner", "stream_responses": True, "target_port": 8080,
    })


def _slow_data_socket(monkeypatch) -> tuple[asyncio.Event, dict]:
    """A data socket whose connect waits until the test lets it through."""
    from unittest.mock import AsyncMock

    from openavc.cloud import tunnel

    release = asyncio.Event()
    seen = {"cancelled": False}

    async def connect(*_args, **_kwargs):
        try:
            await release.wait()
        except asyncio.CancelledError:
            seen["cancelled"] = True
            raise
        data_ws = AsyncMock()
        data_ws.recv = AsyncMock(side_effect=asyncio.CancelledError)
        return data_ws

    monkeypatch.setattr(tunnel.websockets, "connect", connect)
    return release, seen


@pytest.mark.asyncio
async def test_a_ping_is_answered_while_a_tunnel_opens(monkeypatch):
    from openavc.cloud.tunnel import TunnelHandler

    release, _seen = _slow_data_socket(monkeypatch)
    agent, socket, _devices = _agent(delay=0)
    handler = TunnelHandler(agent)
    agent.set_tunnel_handler(handler)
    loop = asyncio.create_task(agent._receive_loop())
    try:
        _tunnel_open(socket)
        socket.feed("ping", {"nonce": "n1"})
        await _until(lambda: socket.of_type("pong"))
        assert socket.of_type("tunnel_ready") == []

        release.set()
        await _until(lambda: socket.of_type("tunnel_ready"))
        assert socket.sent_before("pong", "tunnel_ready")
    finally:
        await handler.stop()
        await socket.close()
        await loop


@pytest.mark.asyncio
async def test_a_close_while_a_tunnel_opens_ends_the_open(monkeypatch):
    from openavc.api import cloud_session
    from openavc.cloud.tunnel import TunnelHandler

    _release, seen = _slow_data_socket(monkeypatch)
    agent, socket, _devices = _agent(delay=0)
    handler = TunnelHandler(agent)
    agent.set_tunnel_handler(handler)
    sessions_before = cloud_session.active_count()
    loop = asyncio.create_task(agent._receive_loop())
    try:
        _tunnel_open(socket)
        await _until(lambda: cloud_session.active_count() == sessions_before + 1)
        socket.feed("tunnel_close", {"tunnel_id": "tun1"})

        await _until(lambda: seen["cancelled"])
        await _until(lambda: not handler._opening)
        assert handler._tunnels == {}
        assert cloud_session.active_count() == sessions_before
        assert socket.of_type("tunnel_ready") == []
        assert socket.of_type("tunnel_failed") == []
    finally:
        await handler.stop()
        await socket.close()
        await loop


@pytest.mark.asyncio
async def test_a_tunnel_whose_ready_could_not_be_sent_closes_its_data_socket(monkeypatch):
    from unittest.mock import AsyncMock

    from websockets.exceptions import ConnectionClosed

    from openavc.api import cloud_session
    from openavc.cloud import tunnel

    data_ws = AsyncMock()
    data_ws.recv = AsyncMock(side_effect=lambda: asyncio.sleep(30))

    async def connect(*_args, **_kwargs):
        return data_ws

    monkeypatch.setattr(tunnel.websockets, "connect", connect)
    agent, socket, _devices = _agent(delay=0)
    handler = tunnel.TunnelHandler(agent)
    sessions_before = cloud_session.active_count()

    async def closed(msg_type, payload):
        raise ConnectionClosed(None, None)

    agent.send_message = closed
    await handler.handle_tunnel_open({"type": "tunnel_open", "payload": {
        "tunnel_id": "tun2", "tunnel_token": "tok",
        "tunnel_data_url": "wss://cloud.example.com/agent/v1/tunnel/tun2",
        "authorized_session": "owner", "stream_responses": True, "target_port": 8080,
    }})

    assert handler._tunnels == {}
    assert cloud_session.active_count() == sessions_before
    data_ws.close.assert_awaited()


@pytest.mark.asyncio
async def test_an_answer_made_between_connections_goes_out_on_the_next(monkeypatch):
    """Through the agent's own connection loop: the connection drops while a
    command runs, the command finishes before the next connection is up, and
    its answer is sent on that connection."""
    from openavc.cloud.crypto import generate_system_key
    from openavc.cloud.handshake import HandshakeResult
    from openavc.cloud.session import Session
    from openavc.core.supervision import Schedule

    monkeypatch.setattr(agent_mod, "RECONNECT", Schedule(first=0.01, factor=1, cap=0.01, jitter=0))
    monkeypatch.setattr(Session, "verify_incoming", lambda self, msg: True)
    devices = _Devices(delay=0.3)
    events = EventBus()
    agent = CloudAgent(StateStore(), events, devices, {
        "endpoint": "wss://cloud.example.com/agent/v1", "system_id": "s1",
        "system_key": generate_system_key().hex(),
    })
    agent.set_command_handler(CommandHandler(agent, devices, events))

    first, second = _Socket(), _Socket()
    reconnect = asyncio.Event()
    sockets = [first, second]

    async def connect(*_args, **_kwargs):
        if sockets[0] is not first:
            await reconnect.wait()
        return sockets.pop(0)

    result = HandshakeResult(
        session_id="s-1", session_token="tok", signing_key=b"k" * 32,
        session_expires="", enabled_capabilities=list(DEFAULT_CAPABILITIES), config={},
    )
    monkeypatch.setattr(agent_mod.websockets, "connect", connect)
    monkeypatch.setattr(agent_mod.Handshake, "perform", lambda self, **_kw: _returns(result))
    monkeypatch.setattr(agent_mod.Handshake, "send_resume", lambda self, **_kw: _returns(1))

    await agent.connect()
    try:
        await _until(lambda: agent.connected)
        _command(first)
        await asyncio.wait_for(devices.started.wait(), 2)
        await first.close()  # the connection drops while the command runs
        await _until(lambda: not agent.connected)

        await _until(lambda: devices.finished)
        await _until(lambda: agent._in_flight.running == 0)
        assert first.of_type("command_result") == []

        reconnect.set()
        await _until(lambda: second.of_type("command_result"))
        answer = second.of_type("command_result")[0]["payload"]
        assert (answer["request_id"], answer["success"]) == ("r1", True)
        assert devices.cancelled is False
    finally:
        await agent.stop()


async def _returns(value):
    return value


@pytest.mark.asyncio
async def test_a_stop_leaves_a_system_update_to_the_version_it_comes_back_on():
    """A system update the stop ends may still install (an installer runs on
    its own once started), and the cloud settles one on the version the
    system next reports: a "stopped" answer would read it failed."""
    agent, socket, _devices = _agent(delay=0)
    started = asyncio.Event()

    class _Installing:
        async def handle(self, msg):
            started.set()
            await asyncio.sleep(30)

    agent.set_command_handler(_Installing())
    await agent._handle_message({"type": "software_update", "payload": {
        "request_id": "u1", "target_version": "9.9.9", "auto_restart": True,
        "user_id": "u", "user_name": "Pat",
    }})
    await asyncio.wait_for(started.wait(), 1)

    await agent.stop()
    assert socket.of_type("command_result") == []


@pytest.mark.asyncio
async def test_a_ping_is_answered_while_a_script_hears_new_alert_rules():
    agent, socket, _devices = _agent(delay=0)
    heard = asyncio.Event()
    release = asyncio.Event()

    async def slow_script(event, payload):
        heard.set()
        await release.wait()

    agent.events.on("cloud.alert_rules_update", slow_script)
    loop = asyncio.create_task(agent._receive_loop())
    try:
        socket.feed("alert_rules_update", {"rules": []})
        await asyncio.wait_for(heard.wait(), 1)
        socket.feed("ping", {"nonce": "n1"})
        await _until(lambda: socket.of_type("pong"))
    finally:
        release.set()
        await agent.stop()
        await socket.close()
        await loop


@pytest.mark.asyncio
async def test_a_ping_is_answered_while_a_help_acknowledgement_is_heard():
    agent, socket, _devices = _agent(delay=0)
    heard = asyncio.Event()
    release = asyncio.Event()

    class _Help:
        async def handle_acknowledged(self, payload):
            heard.set()
            await release.wait()

    agent.set_help_requests(_Help())
    loop = asyncio.create_task(agent._receive_loop())
    try:
        socket.feed("help_acknowledged", {"acknowledged_by": "Pat"})
        await asyncio.wait_for(heard.wait(), 1)
        socket.feed("ping", {"nonce": "n1"})
        await _until(lambda: socket.of_type("pong"))
    finally:
        release.set()
        await agent.stop()
        await socket.close()
        await loop


@pytest.mark.asyncio
@pytest.mark.parametrize("answer_type, produced", [
    ("ai_tool_result", {"result": "x"}),
    ("diagnostic_result", {"result": "x"}),
    ("device_commands_data", {"devices": ["x"]}),
])
async def test_an_answer_too_large_to_send_says_so_in_its_place(answer_type, produced):
    """Dropped, the cloud waited out its timeout and told the person asking
    that the system had not answered."""
    agent, socket, _devices = _agent(delay=0)
    field, value = next(iter(produced.items()))
    payload = {"request_id": "r1", "success": True, field: value * 1_100_000}

    assert await agent.send_message(answer_type, payload) is True

    [answer] = socket.of_type(answer_type)
    assert answer["payload"]["request_id"] == "r1"
    assert answer["payload"]["success"] is False
    assert answer["payload"]["error"] == "The request finished, but its answer was too large to send."
