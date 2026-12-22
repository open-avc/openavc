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
import contextlib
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

    @contextlib.contextmanager
    def saved_or_put_back(self):
        yield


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


# --- At start: off, failed to start, and off again when stopped ----------------


def _engine(tmp_path, *, isc_on: bool = False):
    from openavc.core.engine import Engine
    from openavc.core.project_loader import load_project

    project = {
        "openavc_version": "0.7.0",
        "project": {"id": "p", "name": "Hall A"},
        "variables": [], "macros": [], "devices": [], "device_groups": [],
        "connections": {}, "scripts": [], "plugins": {},
        "ui": {"settings": {}, "pages": [
            {"id": "main", "name": "Main", "grid": {"columns": 12, "rows": 8}, "elements": []},
        ]},
        "isc": {"enabled": isc_on, "shared_state": [], "peers": [], "auth_key": ""},
    }
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(project), encoding="utf-8")
    eng = Engine(str(path))
    eng.project = load_project(eng.project_path)
    eng._running = True
    return eng


def _did_not_start(name: str) -> dict[str, str]:
    from openavc.core.runtime_services import DID_NOT_START, FAILED_TO_START

    return {"state": FAILED_TO_START, "reason": DID_NOT_START[name]}


OFF_RECORD = {"state": "off", "reason": ""}


@pytest.fixture
def failing(monkeypatch):
    """``failing(module, name)``: the class ``name`` in ``module`` raises
    when it is built."""
    def install(module: str, name: str) -> None:
        def broken(*args, **kwargs):
            raise RuntimeError("acme part broke")

        monkeypatch.setattr(f"{module}.{name}", broken)

    return install


async def test_isc_switched_off_reads_off(tmp_path):
    eng = _engine(tmp_path)
    assert await eng._start_isc() is True
    assert _record(eng.state, "isc") == OFF_RECORD


def _isc_switched_off_for_the_system(monkeypatch) -> None:
    from openavc import system_config

    real = system_config.get_system_config()
    original = real.get
    monkeypatch.setattr(real, "get", lambda section, key, default=None: (
        False if (section, key) == ("isc", "enabled") else original(section, key, default)
    ))


async def test_isc_the_project_asks_for_on_a_system_that_switched_it_off_says_so(tmp_path, monkeypatch):
    from openavc.core.runtime_services import ISC_OFF_FOR_THE_SYSTEM

    _isc_switched_off_for_the_system(monkeypatch)
    eng = _engine(tmp_path, isc_on=True)
    assert await eng._start_isc() is True
    assert _record(eng.state, "isc") == {"state": "off", "reason": ISC_OFF_FOR_THE_SYSTEM}


async def test_isc_asked_for_by_an_edit_on_a_system_that_switched_it_off_says_so(tmp_path, monkeypatch):
    from openavc.core.runtime_services import ISC_OFF_FOR_THE_SYSTEM

    _isc_switched_off_for_the_system(monkeypatch)
    eng = _engine(tmp_path)
    await eng._start_isc()
    assert _record(eng.state, "isc") == OFF_RECORD
    eng.project.isc.enabled = True
    await eng.reconcile_runtime_services()
    assert _record(eng.state, "isc") == {"state": "off", "reason": ISC_OFF_FOR_THE_SYSTEM}
    eng.project.isc.enabled = False
    await eng.reconcile_runtime_services()
    assert _record(eng.state, "isc") == OFF_RECORD


async def test_isc_that_failed_to_start_says_so_in_the_start_records_words(tmp_path, failing):
    failing("openavc.core.isc", "ISCManager")
    eng = _engine(tmp_path, isc_on=True)
    assert await eng._start_isc() is False
    assert _record(eng.state, "isc") == _did_not_start("isc")


async def test_isc_turned_off_by_an_edit_reads_off(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    eng = _engine(tmp_path, isc_on=True)
    eng.isc = MagicMock(stop=AsyncMock())
    eng.service_records["isc"].mark(RUNNING)
    eng.project.isc.enabled = False
    await eng.reconcile_runtime_services()
    assert _record(eng.state, "isc") == OFF_RECORD


def _network(monkeypatch, *, local_only: bool) -> None:
    from types import SimpleNamespace

    from openavc import config as config_mod
    from openavc import listen

    plan = SimpleNamespace(local_only=local_only, mode="any", network_addresses=())
    monkeypatch.setattr(config_mod, "listen_plan", lambda: plan)
    monkeypatch.setattr(listen, "current", lambda: plan)


async def test_an_announcement_with_nothing_to_announce_reads_off(tmp_path, monkeypatch):
    _network(monkeypatch, local_only=True)
    eng = _engine(tmp_path)
    assert await eng._start_mdns_advertiser() is True
    assert _record(eng.state, "mdns_announcement") == OFF_RECORD


async def test_an_announcement_that_failed_to_start_says_so(tmp_path, monkeypatch, failing):
    _network(monkeypatch, local_only=False)
    failing("openavc.discovery.mdns_advertiser", "MDNSAdvertiser")
    eng = _engine(tmp_path)
    assert await eng._start_mdns_advertiser() is False
    assert _record(eng.state, "mdns_announcement") == _did_not_start("mdns_announcement")


async def test_an_announcement_stopped_by_a_settings_change_reads_off(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock, MagicMock

    _network(monkeypatch, local_only=True)
    eng = _engine(tmp_path)
    eng.mdns_advertiser = MagicMock(stop=AsyncMock())
    eng.service_records["mdns_announcement"].mark(RUNNING)
    await eng.reconcile_runtime_services()
    assert _record(eng.state, "mdns_announcement") == OFF_RECORD


def _paired(monkeypatch, tmp_path, paired: bool = True) -> None:
    from tests.helpers import pair_this_system

    pair_this_system(
        monkeypatch, tmp_path, system_id="sys-1" if paired else "", system_key="key" if paired else "",
    )


async def test_a_system_not_paired_reads_off_for_the_cloud_and_its_certificate(tmp_path, monkeypatch):
    _paired(monkeypatch, tmp_path, paired=False)
    eng = _engine(tmp_path)
    assert await eng._start_cloud_agent() is True
    assert _record(eng.state, "cloud_agent") == OFF_RECORD
    assert _record(eng.state, "cloud_certificate") == OFF_RECORD


async def test_a_cloud_agent_that_failed_to_start_says_so(tmp_path, monkeypatch, failing):
    _paired(monkeypatch, tmp_path)
    failing("openavc.cloud.agent", "CloudAgent")
    eng = _engine(tmp_path)
    assert await eng._start_cloud_agent() is False
    assert _record(eng.state, "cloud_agent") == _did_not_start("cloud_agent")
    assert _record(eng.state, "cloud_certificate") == OFF_RECORD


async def test_an_unpaired_agent_leaves_the_cloud_off(tmp_path, monkeypatch):
    """A refused key gives up, then the unpair lets the agent go: the record
    ends off, and anything the old agent says after that is not its own."""
    from unittest.mock import MagicMock

    from openavc.core.supervision import GIVEN_UP

    eng = _engine(tmp_path)
    agent = MagicMock()
    eng.cloud_agent = agent
    told = eng._cloud_told(agent)
    told(GIVEN_UP, "The cloud no longer accepts this system's key.")
    eng._cloud_agent_unpaired(agent)
    assert _record(eng.state, "cloud_agent") == OFF_RECORD
    told(RETRYING, "Lost the connection to OpenAVC Cloud.")
    assert _record(eng.state, "cloud_agent") == OFF_RECORD


async def test_update_checks_that_failed_to_start_say_so(tmp_path, failing):
    failing("openavc.updater.manager", "UpdateManager")
    eng = _engine(tmp_path)
    assert await eng._start_update_manager() is False
    assert _record(eng.state, "update_checks") == _did_not_start("update_checks")


async def test_panel_software_with_no_update_manager_reads_off(tmp_path):
    eng = _engine(tmp_path)
    assert await eng._start_panel_software() is True
    assert _record(eng.state, "panel_software") == OFF_RECORD


async def test_panel_software_that_failed_to_start_says_so(tmp_path, failing):
    from unittest.mock import MagicMock

    failing("openavc.updater.panel_software", "PanelSoftwareUpdates")
    eng = _engine(tmp_path)
    eng.update_manager = MagicMock()
    assert await eng._start_panel_software() is False
    assert _record(eng.state, "panel_software") == _did_not_start("panel_software")


def test_the_start_record_and_the_service_record_say_one_sentence():
    """A part of the start that did not start says the same words on the
    start's record (core/engine_lifecycle.py) and on its service record."""
    from openavc.core import engine_lifecycle
    from openavc.core.runtime_services import DID_NOT_START

    parts = {**engine_lifecycle._NETWORK_PARTS, "update_checks": engine_lifecycle.UPDATE_CHECKS,
             "panel_software": engine_lifecycle._PANEL_SOFTWARE}
    assert {name: part.detail for name, part in parts.items()} == DID_NOT_START


# --- While they run: the update checks and panel software updates --------------


async def test_the_update_checks_say_a_failed_check_and_a_good_one(state, tmp_path, monkeypatch):
    from unittest.mock import patch

    import httpx

    from openavc.updater.manager import UpdateManager

    monkeypatch.setattr(UpdateManager, "_firmware_host", None)
    manager = UpdateManager(
        state_store=state, data_dir=tmp_path, tell=ServiceRecord(state, "update_checks").mark,
    )
    await manager.start_auto_check()
    try:
        assert _record(state, "update_checks") == {"state": RUNNING, "reason": ""}
        real = httpx.AsyncClient

        def refused(request):
            raise httpx.ConnectError("Connection refused", request=request)

        with patch(
            "openavc.updater.checker.httpx.AsyncClient",
            lambda **_k: real(transport=httpx.MockTransport(refused)),
        ):
            answer = await manager.check_for_updates("stable")
        assert _record(state, "update_checks") == {"state": RETRYING, "reason": answer["error"]}
        assert answer["error"]

        with patch(
            "openavc.updater.checker.httpx.AsyncClient",
            lambda **_k: real(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[{
                "tag_name": "v0.0.1", "prerelease": False, "draft": False, "body": "",
                "published_at": "2026-11-01T00:00:00Z", "assets": [],
            }]))),
        ):
            await manager.check_for_updates("stable")
        assert _record(state, "update_checks") == {"state": RUNNING, "reason": ""}
    finally:
        await manager.stop_auto_check()


async def test_update_checks_switched_off_read_off_and_a_check_by_hand_leaves_it(
        state, tmp_path, monkeypatch):
    from openavc import system_config
    from openavc.updater.manager import UpdateManager

    monkeypatch.setattr(UpdateManager, "_firmware_host", None)
    real = system_config.get_system_config()
    monkeypatch.setattr(real, "get", lambda section, key, default=None: (
        False if (section, key) == ("updates", "check_enabled") else default
    ))
    manager = UpdateManager(
        state_store=state, data_dir=tmp_path, tell=ServiceRecord(state, "update_checks").mark,
    )
    await manager.start_auto_check()
    assert _record(state, "update_checks") == OFF_RECORD
    manager._tell_checks("Network error: refused")
    assert _record(state, "update_checks") == OFF_RECORD


async def test_panel_software_reads_running_while_declared_and_off_while_not(state, tmp_path):
    from openavc.updater.panel_software import PanelSoftwareUpdates

    panel = PanelSoftwareUpdates(
        state, object(), data_dir=tmp_path, poll_seconds=3600,
        tell=ServiceRecord(state, "panel_software").mark,
    )
    panel._safe_refresh()
    assert _record(state, "panel_software") == OFF_RECORD

    folder = tmp_path / "supervisor"
    folder.mkdir()
    (folder / "supervisor.json").write_text(json.dumps({
        "schema": 1, "package": "com.example.panel", "version": "0.3.27", "version_code": 30,
        "signer_sha256": "ab" * 32, "update_file": str(folder / "update.bin"),
        "request_file": str(folder / "install-request"),
        "request_format": "sha256=<lowercase hex SHA-256 of update_file>",
        "auto_install_idle_seconds": 600, "written_at": "2026-11-05T12:00:00Z",
        "last_result": None, "last_result_version": None, "last_result_message": None,
        "last_result_at": None,
    }), encoding="utf-8")
    panel._safe_refresh()
    assert _record(state, "panel_software") == {"state": RUNNING, "reason": ""}

    def broken():
        raise OSError("acme folder unreadable")

    panel.refresh = broken
    panel._safe_refresh()
    assert _record(state, "panel_software") == {
        "state": RETRYING,
        "reason": "Panel software updates stopped on an error. The server log has the details.",
    }


# --- The heartbeat carries the records ---------------------------------------


class _NoDevices:
    def list_devices(self):
        return []

    def pause_held(self, device_id):
        return None


async def test_the_heartbeat_carries_every_record_written(state):
    from openavc.cloud.heartbeat import HeartbeatCollector
    from openavc.core.supervision import GIVEN_UP

    ServiceRecord(state, "isc").mark(RUNNING)
    ServiceRecord(state, "cloud_agent").mark(GIVEN_UP, "Update OpenAVC on this system.")
    payload = await HeartbeatCollector(state, _NoDevices()).collect()
    assert [(s["name"], s["state"], s["reason"]) for s in payload["services"]] == [
        ("isc", RUNNING, ""),
        ("cloud_agent", GIVEN_UP, "Update OpenAVC on this system."),
    ]
    assert all(s["since"] == state.get(f"system.service.{s['name']}.since") for s in payload["services"])


async def test_a_heartbeat_before_any_record_is_written_carries_an_empty_list(state):
    from openavc.cloud.heartbeat import HeartbeatCollector

    payload = await HeartbeatCollector(state, _NoDevices()).collect()
    assert payload["services"] == []


def test_the_records_names_and_states_are_the_wire_contracts():
    from openavc.cloud.protocol import vocabulary
    from openavc.core.runtime_services import SERVICE_STATES, SERVICES

    assert vocabulary("services") == SERVICES
    assert vocabulary("service_states") == SERVICE_STATES


def test_the_heartbeat_declares_the_records():
    from openavc.cloud import protocol

    services = {f.name: f for f in protocol.MESSAGE_ROWS["heartbeat"].fields}["services"]
    assert services.required is False and services.since == "0.42.0"
    items = {f.name: f for f in services.items}
    assert set(items) == {"name", "state", "reason", "since"}
    assert (items["name"].vocabulary, items["state"].vocabulary) == ("services", "service_states")


async def test_a_certificate_being_asked_for_says_so(certificates, state):
    """Turned on from Settings, or asked for at the connect: the record says
    a request is under way rather than off or still waiting."""
    from openavc.cloud.cert_manager import ASKING_FOR_ONE

    await certificates.request_certificate(manual=True)
    try:
        assert _record(state, "cloud_certificate") == {"state": RETRYING, "reason": ASKING_FOR_ONE}
    finally:
        await certificates.stop()


async def test_a_renewal_under_way_keeps_a_good_certificate_running(certificates, state, tmp_path):
    from openavc import tls
    from tests.helpers import make_cloud_cert_pem

    cert_pem, key_pem = make_cloud_cert_pem(CERT_LABEL, CERT_ZONE, age_days=70, lifetime_days=90)
    tls.install_cloud_cert(tmp_path, cert_pem, key_pem)
    await certificates.request_certificate(manual=True)
    try:
        assert _record(state, "cloud_certificate") == {"state": RUNNING, "reason": ""}
    finally:
        await certificates.stop()


# --- A service whose own task ends on an error --------------------------------
#
# A task that keeps a service going and is never awaited (utils/background.py):
# its end is logged with the traceback on the service's own logger, and when
# nothing starts it again but a restart, the record reads given up with
# supervision's NEEDS_A_RESTART. A task whose end the service recovers from by
# itself (a timer the next connection arms again) is logged and nothing more.


def _logged(caplog, logger: str, exc: BaseException) -> bool:
    return any(
        r.name == logger and r.levelname == "ERROR" and r.exc_info and r.exc_info[1] is exc
        for r in caplog.records
    )


def _stopped() -> dict[str, str]:
    from openavc.core.supervision import GIVEN_UP, NEEDS_A_RESTART

    return {"state": GIVEN_UP, "reason": NEEDS_A_RESTART}


def _raises(exc: BaseException):
    async def broken(*_args, **_kwargs):
        raise exc

    return broken


async def test_a_cloud_connection_whose_loop_ends_on_an_error_reads_stopped(state, caplog):
    agent = _agent(state)
    agent._system_key = "acme-key"
    boom = RuntimeError("acme loop broke")
    agent._connection_loop = _raises(boom)
    await agent.connect()
    await _until(lambda: _record(state, "cloud_agent") == _stopped())
    assert _logged(caplog, "openavc.cloud.agent", boom)


def _mesh(state, events, monkeypatch, **patched):
    from openavc.core.isc import ISCManager

    async def nothing(self):
        return None

    monkeypatch.setattr(ISCManager, "_start_discovery", nothing)
    for name, value in {"_state_batch_loop": nothing, **patched}.items():
        monkeypatch.setattr(ISCManager, name, value)
    state.set_event_bus(events)
    return ISCManager(
        state=state, events=events, devices=_Devices(),
        shared_state_patterns=[], auth_key="testkey",
        instance_id="aaaa-1111", instance_name="Test Room A",
        http_port=8080, manual_peers=[],
        tell=ServiceRecord(state, "isc").mark,
    )


async def test_a_mesh_whose_state_sharing_ends_on_an_error_reads_stopped(
        state, events, monkeypatch, caplog):
    boom = RuntimeError("acme batch broke")
    manager = _mesh(state, events, monkeypatch, _state_batch_loop=_raises(boom))
    await manager.start()
    try:
        await _until(lambda: _record(state, "isc") == _stopped())
        assert _logged(caplog, "openavc.core.isc", boom)
        # A peer that connects afterwards does not make it read running:
        # nothing shares this system's state with it.
        manager._peer_told("192.0.2.9:8080", RUNNING, "")
        assert _record(state, "isc") == _stopped()
    finally:
        await manager.stop()


async def test_a_mesh_whose_peer_loop_ends_on_an_error_reads_stopped(
        state, events, monkeypatch, caplog):
    boom = RuntimeError("acme dial broke")
    manager = _mesh(state, events, monkeypatch, _outbound_loop_body=_raises(boom))
    await manager.start()
    try:
        manager._schedule_connect("192.0.2.9:8080", "192.0.2.9", 8080)
        await _until(lambda: _record(state, "isc") == _stopped())
        assert _logged(caplog, "openavc.core.isc", boom)
    finally:
        await manager.stop()


class _Asyncio:
    """The asyncio a module sees, with its sleep raising ``exc``."""

    def __init__(self, exc: BaseException) -> None:
        self.sleep = _raises(exc)

    def __getattr__(self, name):
        return getattr(asyncio, name)


async def test_update_checks_whose_loop_ends_on_an_error_read_stopped(
        state, tmp_path, monkeypatch, caplog):
    from openavc.updater import manager as manager_module
    from openavc.updater.manager import UpdateManager

    monkeypatch.setattr(UpdateManager, "_firmware_host", None)
    boom = RuntimeError("acme interval broke")
    monkeypatch.setattr(manager_module, "asyncio", _Asyncio(boom))
    manager = UpdateManager(
        state_store=state, data_dir=tmp_path, tell=ServiceRecord(state, "update_checks").mark,
    )
    await manager.start_auto_check()
    await _until(lambda: _record(state, "update_checks") == _stopped())
    assert _logged(caplog, "openavc.updater.manager", boom)
    # A check by hand does not start the automatic ones again.
    manager._tell_checks("")
    assert _record(state, "update_checks") == _stopped()


async def test_the_maintenance_window_loop_that_ends_on_an_error_is_logged(
        state, tmp_path, monkeypatch, caplog):
    """Its end is the automatic install's, not the checks': the record is
    the checks', and stays as it was."""
    from openavc.updater import manager as manager_module
    from openavc.updater.manager import UpdateManager

    monkeypatch.setattr(UpdateManager, "_firmware_host", None)
    monkeypatch.setattr(manager_module, "updates_itself", lambda _kind: True)
    boom = RuntimeError("acme check broke")
    monkeypatch.setattr(UpdateManager, "_maintenance_window_loop", _raises(boom))
    manager = UpdateManager(
        state_store=state, data_dir=tmp_path, tell=ServiceRecord(state, "update_checks").mark,
    )
    await manager.apply_update_policy({
        "policy": "auto",
        "maintenance_window_start": "02:00", "maintenance_window_end": "04:00",
    })
    await _until(lambda: _logged(caplog, "openavc.updater.manager", boom))
    assert _record(state, "update_checks") == {"state": None, "reason": None}


async def test_an_update_manager_start_whose_retry_ends_on_an_error_reads_stopped(
        tmp_path, monkeypatch, caplog):
    from openavc.core.runtime_services import RuntimeServicesMixin

    async def fails() -> bool:
        return False

    boom = RuntimeError("acme retry broke")
    monkeypatch.setattr(RuntimeServicesMixin, "_retry_update_manager", _raises(boom))
    eng = _engine(tmp_path)
    eng._try_update_manager = fails
    assert await eng._start_update_manager() is False
    await _until(lambda: _record(eng.state, "update_checks") == _stopped())
    assert _logged(caplog, "openavc.core.engine", boom)


async def test_panel_software_whose_loop_ends_on_an_error_reads_stopped(
        state, tmp_path, monkeypatch, caplog):
    from openavc.updater import panel_software as panel_module
    from openavc.updater.panel_software import PanelSoftwareUpdates

    monkeypatch.setattr(panel_module, "_firmware_host", lambda: None)
    boom = RuntimeError("acme poll broke")
    monkeypatch.setattr(PanelSoftwareUpdates, "_poll_loop", _raises(boom))
    panel = PanelSoftwareUpdates(
        state, object(), data_dir=tmp_path, poll_seconds=3600,
        tell=ServiceRecord(state, "panel_software").mark,
    )
    await panel.start()
    await _until(lambda: _record(state, "panel_software") == _stopped())
    assert _logged(caplog, "openavc.updater.panel_software", boom)


async def test_a_certificate_self_check_that_ends_on_an_error_is_logged(
        certificates, state, monkeypatch, caplog):
    """The next connection runs it again: logged, and the record left as it was."""
    boom = RuntimeError("acme self-check broke")
    certificates.tell_how_it_is()
    before = _record(state, "cloud_certificate")
    monkeypatch.setattr(certificates, "_connect_self_check", _raises(boom))
    await certificates.start()
    await _until(lambda: _logged(caplog, "openavc.cloud.cert_manager", boom))
    assert _record(state, "cloud_certificate") == before
    await certificates.stop()


async def test_an_alert_check_loop_that_ends_on_an_error_is_logged(state, events, monkeypatch, caplog):
    from openavc.cloud.alert_monitor import AlertMonitor

    boom = RuntimeError("acme alert check broke")
    monkeypatch.setattr(AlertMonitor, "_periodic_check_loop", _raises(boom))
    monitor = AlertMonitor(_CertAgent(state), state, events)
    await monitor.start()
    try:
        await _until(lambda: _logged(caplog, "openavc.cloud.alert_monitor", boom))
    finally:
        await monitor.stop()
