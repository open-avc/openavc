"""Every loop that keeps a service beside the project going runs on the
supervisor (core/supervision.py): what ends its run is the supervisor's
give-up, asked of the loop's own fault class, and a loop whose retries meet
other systems' at one place spreads them with jitter.

The loops, one group each: the cloud agent's connection, an Inter-System
peer, a device's event stream, the trusted certificate's retry and the
network announcement's start. (Their waits are pinned by
tests/test_supervised_waits.py.) No network: every connection is a fake that
fails on cue, and every wait is recorded rather than slept.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.cloud import agent as agent_module
from openavc.cloud.agent import CloudAgent
from openavc.cloud.handshake import HandshakeError
from openavc.cloud.protocol import FATAL_REFUSAL_REASONS


class _Asyncio:
    """A module's ``asyncio`` with one call swapped, every other name the
    real module's."""

    def __init__(self, **swapped: Any) -> None:
        self.__dict__.update(swapped)

    def __getattr__(self, name: str) -> Any:
        return getattr(asyncio, name)


def _recording_sleep(waits: list[float], stop_after: int, stop):
    """An ``asyncio.sleep`` that records each wait, and calls ``stop`` once
    ``stop_after`` have been taken."""

    async def sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        waits.append(delay)
        if len(waits) >= stop_after:
            stop()
        await asyncio.sleep(0)

    return sleep


@pytest.fixture
def widest_jitter(monkeypatch):
    """Every jitter draw is its upper bound: a loop that jitters waits its
    wait times (1 + jitter)."""
    monkeypatch.setattr(random, "uniform", lambda low, high: high)


# --- The cloud agent's connection -------------------------------------------


class _State:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def set(self, key: str, value: Any, source: str | None = None) -> None:
        self.values[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)


def _agent() -> CloudAgent:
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
    agent.state = _State()
    return agent


@pytest.mark.usefixtures("widest_jitter")
async def test_the_cloud_agent_spreads_its_reconnects(monkeypatch):
    """A cloud restart drops every paired system at once; each one's waits
    are moved so they do not all knock again in the same second."""
    agent = _agent()

    async def refused() -> None:
        raise OSError("connection refused")

    agent._connect_and_run = refused
    waits: list[float] = []

    def stop() -> None:
        agent._running = False

    monkeypatch.setattr(
        agent_module, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 3, stop)),
    )
    await asyncio.wait_for(agent._connection_loop(), timeout=5)
    assert waits == pytest.approx([6.0, 12.0, 24.0])


def _refusal(reason: str) -> HandshakeError:
    return HandshakeError("refused", reason=reason, detail_versions=[9])


@pytest.mark.parametrize(
    "ending",
    [
        pytest.param(lambda agent: _refusal(sorted(FATAL_REFUSAL_REASONS)[0]), id="key_refused"),
        pytest.param(lambda agent: _refusal("version_mismatch"), id="version_mismatch"),
        pytest.param(None, id="insecure_endpoint"),
    ],
)
async def test_a_refusal_no_retry_can_win_is_the_supervisors_give_up(ending):
    agent = _agent()
    tries = 0
    unpaired: list[bool] = []

    if ending is None:
        # The real connect, to an address that is not encrypted.
        agent._endpoint = "ws://cloud.example.test/agent/v1"
        real = agent._connect_and_run

        async def connect() -> None:
            nonlocal tries
            tries += 1
            await real()
    else:
        async def connect() -> None:
            nonlocal tries
            tries += 1
            raise ending(agent)

    async def unpair() -> None:
        unpaired.append(True)

    agent._connect_and_run = connect
    agent._unpair_refused_key = unpair
    await asyncio.wait_for(agent._connection_loop(), timeout=5)

    assert tries == 1
    assert agent._reconnect.given_up is True
    if unpaired:
        assert agent._stop_reason == ""
    else:
        assert agent._running is False
        assert agent._stop_reason in ("version_mismatch", "insecure_endpoint")


async def test_a_dropped_connection_is_waited_out_from_the_first_wait(monkeypatch):
    """A connection that ended on its own (no error) is a transient fault:
    the run goes on, from the schedule's first wait."""
    agent = _agent()
    waits: list[float] = []

    async def closed() -> None:
        return None

    def stop() -> None:
        agent._running = False

    agent._connect_and_run = closed
    monkeypatch.setattr(agent_module, "RECONNECT", agent_module.Schedule(first=0.5, factor=2, cap=4))
    monkeypatch.setattr(
        agent_module, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 2, stop)),
    )
    await asyncio.wait_for(agent._connection_loop(), timeout=5)
    assert waits == [0.5, 1.0]
    assert agent._reconnect.given_up is False


# --- An Inter-System peer ----------------------------------------------------


@pytest.fixture
def isc(state, events):
    from openavc.core.isc import ISCManager

    class _Devices:
        async def send_command(self, *a, **k):
            return None

        def list_devices(self):
            return []

    state.set_event_bus(events)
    return ISCManager(
        state=state, events=events, devices=_Devices(),
        shared_state_patterns=["var.*"], auth_key="testkey",
        instance_id="aaaa-1111", instance_name="Test Room A",
        http_port=8080, manual_peers=[],
    )


async def _peer_waits(isc, monkeypatch, failures: list[Exception]) -> list[float]:
    """The waits an outbound peer takes while its connects fail with
    ``failures`` in turn; the loop ends after the last one's wait."""
    from openavc.core import isc as isc_module

    pending = list(failures)

    async def connect(peer_id, host, port, scheme):
        raise pending.pop(0)

    isc._outbound_connect = connect
    waits: list[float] = []
    real_wait_for = asyncio.wait_for

    async def wait_for(awaitable, timeout=None):
        waits.append(timeout)
        if not pending:
            isc._running = False
        return await real_wait_for(awaitable, timeout=0)

    monkeypatch.setattr(isc_module, "asyncio", _Asyncio(wait_for=wait_for))
    isc._running = True
    await real_wait_for(
        isc._outbound_loop("manual:192.0.2.9:8080", "192.0.2.9", 8080), timeout=5,
    )
    return waits


@pytest.mark.usefixtures("widest_jitter")
async def test_an_isc_peer_spreads_its_reconnects(isc, monkeypatch):
    """A room of systems that lost power together dials each other again
    at moved times, not all in the same second."""
    waits = await _peer_waits(isc, monkeypatch, [ConnectionRefusedError("refused")] * 5)
    assert waits == pytest.approx([6.0, 12.0, 24.0, 48.0, 60.0])


async def test_an_isc_peer_counts_every_failed_try_on_one_schedule(isc, monkeypatch):
    """The supervisor counts every failed try since the last connection that
    worked: a key refusal waits the long wait, and the next unreachable try
    goes on from where the schedule had got to."""
    from openavc.core import isc as isc_module
    from openavc.core.supervision import Schedule

    monkeypatch.setattr(isc_module, "RECONNECT", Schedule(first=0.01, factor=3, cap=0.09))
    monkeypatch.setattr(isc_module, "AUTH_REJECTED", Schedule(first=0.07))
    waits = await _peer_waits(isc, monkeypatch, [
        ConnectionRefusedError("refused"),
        isc_module._ISCAuthRejected("auth_failed"),
        ConnectionRefusedError("refused"),
    ])
    assert waits == [0.01, 0.07, 0.09]


async def test_the_isc_beacon_goes_on_after_an_error(isc, monkeypatch):
    """One beacon that fails for any reason leaves the next one to go out;
    a beacon loop that died left this system unseen until a restart."""
    from openavc.core import isc as isc_module

    sent: list[int] = []

    async def send(beacon: bytes) -> None:
        sent.append(len(sent))
        if len(sent) == 1:
            raise RuntimeError("acme adapter went away")
        if len(sent) == 3:
            isc._running = False

    async def sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(0)

    isc._send_beacon = send
    isc._discovery_transport = object()
    isc._running = True
    monkeypatch.setattr(isc_module, "asyncio", _Asyncio(sleep=sleep))
    await asyncio.wait_for(isc._beacon_loop(), timeout=5)
    assert sent == [0, 1, 2]


async def test_an_isc_peer_socket_is_kept_alive_on_the_mesh_numbers(isc, monkeypatch):
    """The dial sets the WebSocket's own ping: a peer that stops answering
    is dropped after the interval and the timeout, not on a library's
    defaults."""
    import websockets

    from openavc.core import isc as isc_module

    asked: dict[str, Any] = {}

    def connect(url, **kwargs):
        asked.update(kwargs)
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(websockets, "connect", connect)
    with pytest.raises(ConnectionRefusedError):
        await isc._outbound_connect("peer-1", "192.0.2.9", 8080)
    assert asked["ping_interval"] == isc_module.PING_INTERVAL
    assert asked["ping_timeout"] == isc_module.PING_TIMEOUT


def test_an_inbound_peer_socket_is_kept_alive_on_the_same_numbers():
    """An inbound peer's socket is the server's, which pings every WebSocket
    it holds: on the mesh's numbers, so a dead peer is dropped on the same
    terms whichever end dialed."""
    from openavc import main
    from openavc.core import isc as isc_module

    served = main._main_http_config()
    assert (served.ws_ping_interval, served.ws_ping_timeout) == (
        isc_module.PING_INTERVAL, isc_module.PING_TIMEOUT,
    )


# --- A device's event stream -------------------------------------------------


@pytest.mark.usefixtures("widest_jitter")
async def test_an_event_stream_spreads_its_reopens(monkeypatch):
    """A rack of devices whose streams dropped together (a switch reboot)
    reopens them at moved times, as their connections reconnect."""
    import httpx

    from openavc.transport import http_client
    from openavc.transport.http_client import SSEEventStream
    from tests.test_supervised_waits import _Client

    waits: list[float] = []
    stream: SSEEventStream | None = None

    def stop() -> None:
        stream._closed = True

    monkeypatch.setattr(
        http_client, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 3, stop)),
    )
    client = _Client([httpx.ConnectError("refused")] * 3)
    stream = SSEEventStream(client, "/events", lambda data: None, name="acme1")
    await asyncio.wait_for(stream._task, timeout=5)
    assert waits == pytest.approx([1.2, 2.4, 4.8])


async def test_a_refused_login_is_the_event_streams_give_up(monkeypatch):
    """The owner settling a refused login is the one permanent answer: the
    supervisor gives up at once and the stream ends without a wait."""
    from openavc.transport import http_client
    from openavc.transport.http_client import SSEEventStream, StreamOwner
    from tests.test_supervised_waits import _Answer

    class _Refused(_Answer):
        status_code = 401

        async def __aenter__(self) -> _Answer:
            return self

        async def __aexit__(self, *exc: Any) -> bool:
            return False

    class _RefusingClient:
        def stream(self, method: str, path: str, **kwargs: Any) -> _Refused:
            return _Refused([])

    async def unexpected_sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("a refused login waited to reopen")

    monkeypatch.setattr(http_client, "asyncio", _Asyncio(sleep=unexpected_sleep))
    answers: list[int] = []

    def on_answer(status: int) -> bool:
        answers.append(status)
        return status == 401

    stream = SSEEventStream(
        _RefusingClient(), "/events", lambda data: None, name="acme1",
        owner=StreamOwner(on_answer=on_answer),
    )
    await asyncio.wait_for(stream._task, timeout=5)
    assert answers == [401]
    assert stream._retry.given_up is True


# --- The trusted certificate's retry -----------------------------------------


@pytest.fixture
def _clean_holder():
    from openavc import tls

    tls.cloud_cert_holder().clear()
    yield
    tls.cloud_cert_holder().clear()


def _retry_in(manager) -> float:
    return manager._supervisor.left()


@pytest.mark.usefixtures("_clean_holder", "widest_jitter")
async def test_a_failed_issuance_spreads_its_daily_retry(tmp_path):
    """Systems whose issuance failed together (the cloud's certificate
    authority was down) do not all ask again in the same second a day later."""
    from openavc.cloud.cert_manager import CertificateManager
    from tests.test_cloud_cert_manager import FakeAgent, FakeSysCfg, result_msg

    manager = CertificateManager(FakeAgent(), FakeSysCfg(tmp_path))
    try:
        await manager.request_certificate(manual=True)
        await manager.handle_cert_result(
            result_msg({"status": "error", "error": "acme_failed", "detail": "boom"})
        )
        assert 1.1 * 86400 - 5 < _retry_in(manager) <= 1.1 * 86400
    finally:
        await manager.stop()


@pytest.mark.usefixtures("_clean_holder")
async def test_a_session_without_trusted_certificates_is_the_supervisors_give_up(tmp_path):
    """The cloud session does not offer trusted certificates: nothing to
    retry until a person asks again, and asking again is a fresh start."""
    from openavc.cloud.cert_manager import CertificateManager
    from tests.test_cloud_cert_manager import FakeAgent, FakeSysCfg

    agent = FakeAgent()
    agent.capabilities = ["monitoring"]
    manager = CertificateManager(agent, FakeSysCfg(tmp_path))
    try:
        assert await manager.request_certificate(manual=True) == (False, "not_available")
        assert manager._supervisor.given_up is True
        assert manager.get_status()["retry_pending"] is False

        agent.capabilities.append("trusted_certs")
        assert await manager.request_certificate(manual=True) == (True, "")
        assert manager._supervisor.given_up is False
    finally:
        await manager.stop()


async def _settle(manager) -> None:
    """The connect-time self-check a start runs, run to its end."""
    await manager.start()
    task = manager._self_check_task
    if task is not None:
        await asyncio.wait_for(task, timeout=5)


async def _requests(agent, count: int) -> None:
    for _ in range(400):
        if sum(kind == "cert_request" for kind, _ in agent.sent) >= count:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the certificate was not asked for again")


@pytest.mark.usefixtures("_clean_holder")
async def test_a_failed_issuance_still_retries_after_the_connection_drops(monkeypatch, tmp_path):
    """Every drop of the cloud connection stops the certificate manager; the
    retry it had pending comes back with the connection, for the time left,
    instead of firing only if one connection held for the whole wait."""
    from openavc.cloud import cert_manager as cert_module
    from openavc.cloud.cert_manager import CertificateManager
    from openavc.core.supervision import Schedule
    from tests.test_cloud_cert_manager import FakeAgent, FakeSysCfg, result_msg

    monkeypatch.setattr(cert_module, "RETRY", Schedule(first=0.2))
    agent = FakeAgent()
    manager = CertificateManager(agent, FakeSysCfg(tmp_path))
    try:
        await manager.request_certificate(manual=True)
        await manager.handle_cert_result(
            result_msg({"status": "error", "error": "acme_failed", "detail": "boom"})
        )
        await manager.stop()  # the connection dropped
        assert manager.get_status()["retry_pending"] is True
        await _settle(manager)  # and came back, inside the wait
        assert sum(kind == "cert_request" for kind, _ in agent.sent) == 1
        await _requests(agent, 2)  # the retry fires
    finally:
        await manager.stop()


@pytest.mark.usefixtures("_clean_holder")
async def test_a_retry_that_fell_due_while_disconnected_asks_at_the_reconnect(monkeypatch, tmp_path):
    from openavc.cloud import cert_manager as cert_module
    from openavc.cloud.cert_manager import CertificateManager
    from openavc.core.supervision import Schedule
    from tests.test_cloud_cert_manager import FakeAgent, FakeSysCfg, result_msg

    monkeypatch.setattr(cert_module, "RETRY", Schedule(first=0.05))
    agent = FakeAgent()
    manager = CertificateManager(agent, FakeSysCfg(tmp_path))
    try:
        await manager.request_certificate(manual=True)
        await manager.handle_cert_result(
            result_msg({"status": "error", "error": "acme_failed", "detail": "boom"})
        )
        await manager.stop()
        await asyncio.sleep(0.1)
        await _settle(manager)
        assert sum(kind == "cert_request" for kind, _ in agent.sent) == 2
    finally:
        await manager.stop()


# --- The network announcement's start ----------------------------------------


def _tries(monkeypatch, steps: list[Any]) -> list[Any]:
    """The advertiser's socket opens take ``steps`` in turn: an exception a
    try raises, or the socket it gets. The list left is returned."""
    from openavc.discovery import mdns_advertiser

    def create(interface_ips=None):
        step = steps.pop(0) if steps else OSError("no network yet")
        if isinstance(step, BaseException):
            raise step
        return step, ["10.0.0.5"]

    monkeypatch.setattr(mdns_advertiser, "_create_advertiser_socket", create)
    return steps


def _advertiser(monkeypatch):
    """An advertiser whose announcing and responder do nothing."""
    from openavc.discovery import mdns_advertiser
    from openavc.discovery.mdns_advertiser import MDNSAdvertiser

    monkeypatch.setattr(mdns_advertiser, "ANNOUNCEMENT_INTERVAL", 0)
    adv = MDNSAdvertiser("Acme Room", "instance-id", 8080, "1.0")
    adv._send_announcement = AsyncMock()
    adv._send_goodbye = AsyncMock()
    adv._responder_loop = AsyncMock()
    return adv


async def _until_started(adv) -> None:
    for _ in range(200):
        if adv._sock is not None:
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the advertiser never started")


def test_the_announcement_waits_are_todays():
    """5 s, doubling to 60 s, then every 60 s: no jitter, since nothing but
    this computer waits on its network coming up."""
    from openavc.discovery.mdns_advertiser import RETRY

    assert [RETRY.wait(i) for i in range(7)] == [5, 10, 20, 40, 60, 60, 60]


async def test_an_unexpected_error_on_the_first_try_leaves_the_retry_running(monkeypatch):
    """start() never raises: any failure of its first try goes to the retry."""
    from openavc.core.supervision import Schedule
    from openavc.discovery import mdns_advertiser

    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=0.01))
    adv = _advertiser(monkeypatch)
    sock = MagicMock()
    pending = _tries(monkeypatch, [ValueError("a name the encoder refused"), sock])
    await adv.start()
    await _until_started(adv)
    assert adv._sock is sock
    assert pending == []
    await adv.stop()


async def test_an_unexpected_error_on_a_retry_leaves_the_retry_running(monkeypatch):
    from openavc.core.supervision import Schedule
    from openavc.discovery import mdns_advertiser

    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=0.01))
    adv = _advertiser(monkeypatch)
    sock = MagicMock()
    pending = _tries(monkeypatch, [
        OSError("no network yet"), RuntimeError("acme adapter vanished"), sock,
    ])
    await adv.start()
    await _until_started(adv)
    assert adv._sock is sock
    assert pending == []
    await adv.stop()


async def test_a_try_that_failed_after_opening_its_socket_closes_it(monkeypatch):
    from openavc.core.supervision import Schedule
    from openavc.discovery import mdns_advertiser

    monkeypatch.setattr(mdns_advertiser, "RETRY", Schedule(first=30))
    adv = _advertiser(monkeypatch)
    sock = MagicMock()
    _tries(monkeypatch, [sock])

    async def announce() -> None:
        raise ValueError("a record the encoder refused")

    adv._send_announcement = announce
    await adv.start()
    assert adv._sock is None
    sock.close.assert_called_once()
    assert adv._retry_task is not None and not adv._retry_task.done()
    await adv.stop()



async def test_the_responder_goes_on_after_an_error(monkeypatch):
    """A query the responder could not handle leaves it answering the next:
    a responder that ended left panels unable to find this system."""
    from openavc.discovery import mdns_advertiser
    from openavc.discovery.mdns_advertiser import MDNSAdvertiser

    adv = MDNSAdvertiser("Acme Room", "instance-id", 8080, "1.0")
    adv._sock = MagicMock()
    adv._sock.recvfrom.return_value = (b"query", ("10.0.0.9", 5353))
    adv._running = True
    handled: list[int] = []

    def handle(data, addr) -> None:
        handled.append(len(handled))
        if len(handled) == 1:
            raise ValueError("a packet the parser did not expect")
        adv._running = False

    adv._handle_query = handle
    real_sleep = asyncio.sleep

    async def sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        await real_sleep(0)

    monkeypatch.setattr(mdns_advertiser, "asyncio", _Asyncio(sleep=sleep))
    await asyncio.wait_for(adv._responder_loop(), timeout=5)
    assert handled == [0, 1]
