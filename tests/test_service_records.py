"""Each service beside the project says how it is on its record
(core/runtime_services.py ``ServiceRecord``: ``system.service.<name>.state``,
``.reason`` and ``.since``): at start, where a service that is switched off
reads ``off`` and one whose start failed reads ``failed_to_start`` with why;
and while it runs, where its loop's supervisor tells the record when it is
running, retrying or has given up, with a reason written for the integrator.

No network: every connection is a fake that answers on cue.
"""

from __future__ import annotations

import asyncio
import json
import sys
import types
from typing import Any

import pytest

from openavc.core.runtime_services import ServiceRecord
from openavc.core.supervision import RETRYING, RUNNING, Schedule


def _record(state, name: str) -> dict[str, Any]:
    prefix = f"system.service.{name}"
    return {
        "state": state.get(f"{prefix}.state"),
        "reason": state.get(f"{prefix}.reason"),
    }


async def _until(check, timeout: float = 5.0) -> None:
    """Wait until ``check()`` is true, a loop turn at a time."""
    async def poll() -> None:
        while not check():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(poll(), timeout=timeout)


# --- Inter-System Communication ---------------------------------------------


class _Devices:
    async def send_command(self, *a, **k):
        return None

    def list_devices(self):
        return []


@pytest.fixture
def isc(state, events, monkeypatch):
    """An ISC manager whose mesh tells the ``isc`` record, with waits short
    enough for a test."""
    from openavc.core import isc as isc_module
    from openavc.core.isc import ISCManager

    monkeypatch.setattr(isc_module, "RECONNECT", Schedule(first=0.01))
    monkeypatch.setattr(isc_module, "AUTH_REJECTED", Schedule(first=0.01))
    state.set_event_bus(events)
    manager = ISCManager(
        state=state, events=events, devices=_Devices(),
        shared_state_patterns=["var.*"], auth_key="testkey",
        instance_id="aaaa-1111", instance_name="Test Room A",
        http_port=8080, manual_peers=[],
        tell=ServiceRecord(state, "isc").mark,
    )
    manager._running = True
    yield manager
    manager._running = False


class _Peer:
    """The far end of one outbound dial, as ``websockets.connect`` hands it
    over: the handshake answered with a welcome, then a message loop that
    stays open until ``hang_up`` is set."""

    def __init__(self, name: str = "Lobby 2") -> None:
        self.name = name
        self.sent: list[dict] = []
        self.hang_up = asyncio.Event()
        self._answers = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        from openavc.core.isc import _server_proof

        self._answers += 1
        if self._answers == 1:
            nonce = self.sent[-1].get("client_nonce", "")
            return json.dumps({
                "type": "isc.challenge", "nonce": "n",
                "server_proof": _server_proof("testkey", nonce),
            })
        return json.dumps({
            "type": "isc.welcome", "instance_id": "bbbb-2222",
            "name": self.name, "version": "9.9.9", "protocol": "1",
        })

    def __aiter__(self):
        return self

    async def __anext__(self):
        await self.hang_up.wait()
        raise StopAsyncIteration

    async def close(self) -> None:
        self.hang_up.set()


def _dials(monkeypatch, answers: list[Any]) -> None:
    """``websockets.connect`` hands out ``answers`` in turn: a _Peer that
    answers, or an exception the dial raises."""
    module = types.ModuleType("websockets")
    pending = list(answers)

    def connect(url, **kwargs):
        answer = pending.pop(0) if pending else OSError("no route to host")
        if isinstance(answer, BaseException):
            raise answer
        return answer

    module.connect = connect
    monkeypatch.setitem(sys.modules, "websockets", module)


def _manual_peer(isc, address: str = "192.0.2.9:8080") -> tuple[str, str, int]:
    """A peer typed in by address, as ISCManager.start lists it."""
    from openavc.core.isc import PeerInfo, _parse_peer_address

    host, port = _parse_peer_address(address)
    key = f"manual:{host}:{port}"
    isc._peers[key] = PeerInfo(instance_id=key, name=address, host=host, port=port, source="manual")
    return key, host, port


async def test_a_peer_reads_running_once_its_connection_is_made(isc, state, monkeypatch):
    """Running is told when the peer welcomes this system, while the
    connection is open, not when it ends."""
    peer = _Peer()
    _dials(monkeypatch, [ConnectionRefusedError("refused"), peer])
    key, host, port = _manual_peer(isc)
    loop = asyncio.create_task(isc._outbound_loop(key, host, port))
    try:
        await _until(lambda: _record(state, "isc")["state"] == RETRYING)
        await _until(lambda: "bbbb-2222" in isc._connections)
        assert _record(state, "isc") == {"state": RUNNING, "reason": ""}
    finally:
        isc._running = False
        peer.hang_up.set()
        await asyncio.wait_for(loop, timeout=5)


async def test_a_peer_that_cannot_be_reached_is_named(isc, state, monkeypatch):
    _dials(monkeypatch, [])
    key, host, port = _manual_peer(isc)
    loop = asyncio.create_task(isc._outbound_loop(key, host, port))
    try:
        await _until(lambda: _record(state, "isc")["state"] == RETRYING)
        assert _record(state, "isc")["reason"] == "Cannot reach 192.0.2.9:8080."
    finally:
        isc._running = False
        await asyncio.wait_for(loop, timeout=5)


@pytest.mark.parametrize("refusal, words", [
    ("auth_failed", "192.0.2.9:8080 refused this system's shared auth key. "
                    "Use the same key on both systems."),
    ("auth_not_configured", "192.0.2.9:8080 has no shared auth key set. "
                            "Use the same key on both systems."),
    ("server_auth_failed", "192.0.2.9:8080 does not have this system's shared auth key. "
                           "Use the same key on both systems."),
])
async def test_a_peer_that_refuses_the_key_says_which_key(isc, state, monkeypatch, refusal, words):
    from openavc.core.isc import _ISCAuthRejected

    _dials(monkeypatch, [_ISCAuthRejected(refusal)] * 50)
    key, host, port = _manual_peer(isc)
    loop = asyncio.create_task(isc._outbound_loop(key, host, port))
    try:
        await _until(lambda: _record(state, "isc")["state"] == RETRYING)
        assert _record(state, "isc")["reason"] == words
    finally:
        isc._running = False
        await asyncio.wait_for(loop, timeout=5)


async def test_a_lost_connection_names_the_peer_by_the_name_it_gave(isc, state, monkeypatch):
    peer = _Peer(name="Lobby 2")
    _dials(monkeypatch, [peer])
    key, host, port = _manual_peer(isc)
    loop = asyncio.create_task(isc._outbound_loop(key, host, port))
    try:
        await _until(lambda: "bbbb-2222" in isc._connections)
        peer.hang_up.set()
        await _until(lambda: _record(state, "isc")["state"] == RETRYING)
        assert _record(state, "isc")["reason"] == "Lost the connection to Lobby 2."
    finally:
        isc._running = False
        await asyncio.wait_for(loop, timeout=5)


async def test_every_peer_in_trouble_is_named_once(isc, state, monkeypatch):
    _dials(monkeypatch, [])
    loops = []
    for address in ("192.0.2.9:8080", "192.0.2.10:8080"):
        key, host, port = _manual_peer(isc, address)
        loops.append(asyncio.create_task(isc._outbound_loop(key, host, port)))
    try:
        await _until(lambda: (_record(state, "isc")["reason"] or "").count("Cannot reach") == 2)
        assert _record(state, "isc")["reason"] == (
            "Cannot reach 192.0.2.9:8080. Cannot reach 192.0.2.10:8080."
        )
    finally:
        isc._running = False
        await asyncio.wait_for(asyncio.gather(*loops), timeout=5)


async def test_a_peer_dropped_from_the_mesh_leaves_the_reason(isc, state, monkeypatch):
    """A peer whose loop ends (pruned, removed from the list, already
    connected the other way) is no longer anything the mesh is retrying."""
    _dials(monkeypatch, [])
    key, host, port = _manual_peer(isc)
    loop = asyncio.create_task(isc._outbound_loop(key, host, port))
    await _until(lambda: _record(state, "isc")["state"] == RETRYING)
    loop.cancel()
    with pytest.raises(asyncio.CancelledError):
        await loop
    assert _record(state, "isc") == {"state": RUNNING, "reason": ""}


async def test_the_mesh_reads_running_once_it_starts(state, events, monkeypatch):
    from openavc.core import isc as isc_module
    from openavc.core.isc import ISCManager

    async def nothing(self):
        return None

    monkeypatch.setattr(ISCManager, "_start_discovery", nothing)
    monkeypatch.setattr(isc_module.ISCManager, "_state_batch_loop", nothing)
    state.set_event_bus(events)
    manager = ISCManager(
        state=state, events=events, devices=_Devices(),
        shared_state_patterns=[], auth_key="testkey",
        instance_id="aaaa-1111", instance_name="Test Room A",
        http_port=8080, manual_peers=[],
        tell=ServiceRecord(state, "isc").mark,
    )
    await manager.start()
    try:
        assert _record(state, "isc") == {"state": RUNNING, "reason": ""}
    finally:
        await manager.stop()


# --- The cloud agent's connection ---------------------------------------------


def _agent(state):
    """A cloud agent that tells the ``cloud_agent`` record, with nothing
    behind it: each test sets what its connection does."""
    from openavc.cloud.agent import CloudAgent

    agent = CloudAgent.__new__(CloudAgent)
    agent._running = True
    agent._stopping = False
    agent._connected = False
    agent._disconnect_time = None
    agent._reconnect_count = 0
    agent._stop_reason = ""
    agent._stop_detail = ""
    agent._enabled_capabilities = []
    agent._endpoint = "wss://cloud.example.test/agent/v1"
    agent.state = state
    agent.set_service_record(ServiceRecord(state, "cloud_agent").mark)
    return agent


async def _first_failure(agent, monkeypatch, cause: BaseException | None) -> None:
    """Run the connection loop until its first failed try has been told:
    the connection raises ``cause``, or ends on its own when None."""
    from openavc.cloud import agent as agent_module

    async def connect() -> None:
        if cause is not None:
            raise cause

    async def unpair() -> None:
        return None

    async def sleep(delay, *a, **k):
        agent._running = False

    agent._connect_and_run = connect
    agent._unpair_refused_key = unpair
    monkeypatch.setattr(agent_module.asyncio, "sleep", sleep)
    await asyncio.wait_for(agent._connection_loop(), timeout=5)


def _refusal(reason: str):
    from openavc.cloud.handshake import HandshakeError

    return HandshakeError("refused", reason=reason, detail_versions=[9])


@pytest.mark.parametrize("cause, words", [
    (OSError("Name or service not known"), "Cannot reach OpenAVC Cloud."),
    (None, "Lost the connection to OpenAVC Cloud."),
    (_refusal("timestamp_expired"),
     "OpenAVC Cloud refused this system's clock, which is too far from the right time. "
     "Set the clock, or turn on network time."),
    (_refusal("unexpected_message"), "OpenAVC Cloud refused the connection."),
    (RuntimeError("boom"),
     "The connection to OpenAVC Cloud stopped on an error. The server log has the details."),
], ids=["unreachable", "closed", "clock", "refused", "error"])
async def test_a_connection_that_failed_says_why(state, monkeypatch, cause, words):
    agent = _agent(state)
    await _first_failure(agent, monkeypatch, cause)
    assert _record(state, "cloud_agent") == {"state": RETRYING, "reason": words}


async def test_a_lost_session_reads_as_a_lost_connection(state, monkeypatch):
    from openavc.cloud.session import SessionInvalid

    agent = _agent(state)
    await _first_failure(agent, monkeypatch, SessionInvalid("rotated"))
    assert _record(state, "cloud_agent") == {
        "state": RETRYING, "reason": "Lost the connection to OpenAVC Cloud.",
    }


async def test_a_protocol_the_cloud_does_not_speak_gives_up_in_its_stop_words(state, monkeypatch):
    from openavc.cloud.config import stop_sentence
    from openavc.cloud.protocol import SUPPORTED_PROTOCOL_VERSIONS
    from openavc.core.supervision import GIVEN_UP

    agent = _agent(state)
    await _first_failure(agent, monkeypatch, _refusal("version_mismatch"))
    words = stop_sentence("version_mismatch", supported=SUPPORTED_PROTOCOL_VERSIONS, required=[9])
    assert _record(state, "cloud_agent") == {"state": GIVEN_UP, "reason": words}
    assert agent._stop_detail == words


async def test_a_refused_key_gives_up_in_the_unpaired_words(state, monkeypatch):
    from openavc.cloud.config import KEY_REFUSED, UNPAIRED_WORDS
    from openavc.cloud.protocol import FATAL_REFUSAL_REASONS
    from openavc.core.supervision import GIVEN_UP

    agent = _agent(state)
    await _first_failure(agent, monkeypatch, _refusal(sorted(FATAL_REFUSAL_REASONS)[0]))
    assert _record(state, "cloud_agent") == {
        "state": GIVEN_UP, "reason": UNPAIRED_WORDS[KEY_REFUSED].sentence,
    }


async def test_an_address_that_is_not_encrypted_gives_up_at_the_start(state):
    from openavc.cloud.config import stop_sentence
    from openavc.core.supervision import GIVEN_UP

    agent = _agent(state)
    agent._endpoint = "ws://cloud.example.test/agent/v1"
    agent._system_key = b"k" * 64
    await agent.connect()
    assert _record(state, "cloud_agent") == {
        "state": GIVEN_UP,
        "reason": stop_sentence("insecure_endpoint", endpoint=agent._endpoint),
    }


async def test_the_agent_reads_connecting_until_its_first_try_ends(state, monkeypatch):
    from openavc.cloud import agent as agent_module
    from openavc.cloud.config import CONNECTING_SENTENCE

    agent = _agent(state)
    agent._system_key = b"k" * 64
    started = []

    async def loop(self):
        started.append(True)

    monkeypatch.setattr(agent_module.CloudAgent, "_connection_loop", loop)
    await agent.connect()
    await agent._connection_loop_task
    assert started
    assert _record(state, "cloud_agent") == {"state": RETRYING, "reason": CONNECTING_SENTENCE}
