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


# --- The trusted certificate --------------------------------------------------

CERT_LABEL = "ab12cd34ef56ab78"
CERT_ZONE = "i.certtest.invalid"


class _CertAgent:
    """What the certificate manager asks of the cloud agent."""

    def __init__(self, state) -> None:
        self.state = state
        self.connected = True
        self.capabilities = ["trusted_certs"]
        self.sent: list[tuple[str, dict]] = []

    def has_capability(self, capability: str) -> bool:
        return capability in self.capabilities

    async def send_message(self, msg_type: str, payload: dict) -> None:
        self.sent.append((msg_type, payload))


class _CertSettings:
    def __init__(self, data_dir, enabled: bool = True) -> None:
        self.data_dir = data_dir
        self._values = {("tls", "cloud_cert"): enabled}

    def get(self, section, key, default=None):
        return self._values.get((section, key), default)

    def set(self, section, key, value):
        self._values[(section, key)] = value

    def save(self):
        return None


@pytest.fixture
def certificates(state, tmp_path):
    """A certificate manager that tells the ``cloud_certificate`` record."""
    from openavc import tls
    from openavc.cloud.cert_manager import CertificateManager

    tls.cloud_cert_holder().clear()
    manager = CertificateManager(
        _CertAgent(state), _CertSettings(tmp_path),
        tell=ServiceRecord(state, "cloud_certificate").mark,
    )
    yield manager
    tls.cloud_cert_holder().clear()


async def _failed_with(manager, code: str) -> None:
    await manager.request_certificate(manual=True)
    await manager.handle_cert_result(
        {"type": "cert_result", "payload": {"status": "error", "error": code, "detail": "from the cloud"}},
    )
    await manager.stop()


async def test_a_failed_issuance_says_why_and_that_it_retries(certificates, state):
    await _failed_with(certificates, "rate_limited")
    assert _record(state, "cloud_certificate") == {
        "state": RETRYING,
        "reason": "Too many certificate requests today. An automatic retry is scheduled.",
    }


async def test_a_failure_the_cloud_names_in_a_word_of_its_own_is_named(certificates, state):
    await _failed_with(certificates, "weird_code")
    assert _record(state, "cloud_certificate")["reason"] == "Issuance failed (weird_code)."


async def test_a_failure_the_cloud_names_in_anything_else_is_not_repeated(certificates, state):
    await _failed_with(certificates, "<b>Ask support</b> at once")
    assert _record(state, "cloud_certificate")["reason"] == "Issuance failed."


async def test_the_cloud_not_offering_certificates_is_a_give_up(certificates, state):
    from openavc.core.supervision import GIVEN_UP

    certificates._agent.capabilities = []
    await certificates.request_certificate(manual=True)
    assert _record(state, "cloud_certificate") == {
        "state": GIVEN_UP,
        "reason": "The cloud service does not offer trusted certificates for this system.",
    }


async def test_the_settings_page_shows_the_same_words(certificates, state):
    await _failed_with(certificates, "timeout")
    status = certificates.get_status()
    assert status["last_error_words"] == _record(state, "cloud_certificate")["reason"]
    assert status["last_error_detail"] == "from the cloud"


async def test_a_certificate_turned_off_reads_off(certificates, state):
    from openavc.core.runtime_services import OFF

    await _failed_with(certificates, "timeout")
    await certificates.disable()
    assert _record(state, "cloud_certificate") == {"state": OFF, "reason": ""}


async def test_before_the_cloud_connects_an_installed_certificate_reads_running(certificates, state, tmp_path):
    from openavc import tls
    from tests.helpers import make_cloud_cert_pem

    cert_pem, key_pem = make_cloud_cert_pem(CERT_LABEL, CERT_ZONE, age_days=10, lifetime_days=90)
    tls.install_cloud_cert(tmp_path, cert_pem, key_pem)
    certificates.tell_how_it_is()
    assert _record(state, "cloud_certificate") == {"state": RUNNING, "reason": ""}


async def test_before_the_cloud_connects_a_missing_certificate_waits_for_it(certificates, state):
    certificates.tell_how_it_is()
    assert _record(state, "cloud_certificate") == {
        "state": RETRYING,
        "reason": "Waiting for the connection to OpenAVC Cloud to ask for a certificate.",
    }


async def test_a_certificate_switched_off_reads_off_from_the_start(state, tmp_path):
    from openavc.cloud.cert_manager import CertificateManager
    from openavc.core.runtime_services import OFF

    manager = CertificateManager(
        _CertAgent(state), _CertSettings(tmp_path, enabled=False),
        tell=ServiceRecord(state, "cloud_certificate").mark,
    )
    manager.tell_how_it_is()
    assert _record(state, "cloud_certificate") == {"state": OFF, "reason": ""}


async def test_a_certificate_still_good_at_the_connect_reads_running(certificates, state, tmp_path):
    from openavc import tls
    from tests.helpers import make_cloud_cert_pem

    cert_pem, key_pem = make_cloud_cert_pem(CERT_LABEL, CERT_ZONE, age_days=10, lifetime_days=90)
    tls.install_cloud_cert(tmp_path, cert_pem, key_pem)
    await certificates.start()
    await certificates._self_check_task
    assert _record(state, "cloud_certificate") == {"state": RUNNING, "reason": ""}


# --- The network announcement -------------------------------------------------


def _announcement(state, monkeypatch, steps: list[Any]):
    """An advertiser that tells the ``mdns_announcement`` record, whose
    socket opens take ``steps`` in turn (an exception, or a socket), and
    whose announcing and responder do nothing."""
    from unittest.mock import AsyncMock

    from openavc.discovery import mdns_advertiser
    from openavc.discovery.mdns_advertiser import MDNSAdvertiser

    def create(interface_ips=None):
        step = steps.pop(0) if steps else OSError("no network yet")
        if isinstance(step, BaseException):
            raise step
        return step, ["10.0.0.5"]

    monkeypatch.setattr(mdns_advertiser, "_create_advertiser_socket", create)
    monkeypatch.setattr(mdns_advertiser, "ANNOUNCEMENT_INTERVAL", 0)
    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=0.01))
    adv = MDNSAdvertiser(
        "Acme Room", "instance-id", 8080, "1.0",
        tell=ServiceRecord(state, "mdns_announcement").mark,
    )
    adv._send_announcement = AsyncMock()
    adv._send_goodbye = AsyncMock()
    adv._responder_loop = AsyncMock()
    return adv


async def test_an_announcement_that_starts_reads_running(state, monkeypatch):
    from unittest.mock import MagicMock

    adv = _announcement(state, monkeypatch, [MagicMock()])
    await adv.start()
    try:
        assert _record(state, "mdns_announcement") == {"state": RUNNING, "reason": ""}
    finally:
        await adv.stop()


async def test_an_announcement_with_no_network_yet_retries_then_runs(state, monkeypatch):
    from unittest.mock import MagicMock

    from openavc.discovery import mdns_advertiser

    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=30))
    adv = _announcement(state, monkeypatch, [OSError("no network yet")])
    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=30))
    await adv.start()
    try:
        await _until(lambda: _record(state, "mdns_announcement")["state"] == RETRYING)
        assert _record(state, "mdns_announcement")["reason"] == (
            "No network connection is ready for the announcement yet."
        )
    finally:
        await adv.stop()

    adv = _announcement(state, monkeypatch, [OSError("no network yet"), MagicMock()])
    await adv.start()
    try:
        await _until(lambda: _record(state, "mdns_announcement")["state"] == RUNNING)
    finally:
        await adv.stop()


async def test_an_announcement_stopped_by_an_error_says_so(state, monkeypatch):
    from openavc.discovery import mdns_advertiser

    adv = _announcement(state, monkeypatch, [ValueError("a name the encoder refused")])
    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=30))
    await adv.start()
    try:
        await _until(lambda: _record(state, "mdns_announcement")["state"] == RETRYING)
        assert _record(state, "mdns_announcement")["reason"] == (
            "The announcement stopped on an error. The server log has the details."
        )
    finally:
        await adv.stop()
