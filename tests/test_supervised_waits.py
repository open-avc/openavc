"""Every loop that keeps something going takes its waits from the supervisor.

core/supervision.py owns how long a loop waits before it tries again: a
ramp, a growing wait with a cap, and jitter. Each loop declares its own
numbers as a ``Schedule`` and asks it for every wait. One test per loop, side
by side: each swaps the loop's schedule for one with numbers no loop uses
and reads back the waits the loop actually takes, so a loop that worked a
wait out by itself (the way each one did before) fails here.

The loops: a device's reconnect, the cloud agent's connection, an
Inter-System peer's reconnect, a device's event stream, the trusted
certificate's retry, the network announcement's start, a filled-in setting's
save, the appliance's missing programs and the update manager's start. (What
ends each service loop's
run, and its jitter, is tests/test_supervised_runs.py's.) No network: every
connection is a fake that fails on cue.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from openavc import tls
from openavc.cloud import agent as agent_module
from openavc.cloud import cert_manager as cert_module
from openavc.cloud.agent import CloudAgent
from openavc.cloud.cert_manager import CertificateManager
from openavc.core import device_reconnect, isc as isc_module, learned_config
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.core.supervision import Schedule
from openavc.system import os_programs
from openavc.transport import http_client
from openavc.transport.http_client import SSEEventStream
from tests.test_cloud_cert_manager import FakeAgent, FakeSysCfg, result_msg

# A schedule no loop declares: 0.01 s, tripling, held at 0.09 s.
ODD = Schedule(first=0.01, factor=3, cap=0.09)
ODD_WAITS = [0.01, 0.03, 0.09, 0.09]


class _Asyncio:
    """A module's ``asyncio`` with one call swapped, every other name the
    real module's: the waits one loop takes are read without touching any
    other code's."""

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


# --- A device's reconnect ---------------------------------------------------


def test_a_device_reconnect_waits_the_supervisor_schedule(monkeypatch):
    """The ramp and the jitter are the schedule's; the steady wait is the
    live interval setting, which the schedule is given at every wait."""
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    dm = DeviceManager(state, events)
    dm.project_reconnect_interval = 7.0
    monkeypatch.setattr(
        device_reconnect, "RECONNECT", Schedule(first=99.0, ramp=(0.25, 0.5, 0.75)),
    )
    assert [dm._reconnect_delay("acme1", attempt) for attempt in range(5)] == [
        0.25, 0.5, 0.75, 7.0, 7.0,
    ]

    # Inside a commanded-restart window the restart schedule is asked, its
    # wait never longer than the steady interval.
    monkeypatch.setattr(device_reconnect, "RESTART_RECONNECT", Schedule(first=0.4))
    monkeypatch.setattr(dm, "restart_seconds_left", lambda device_id: 10.0)
    assert dm._reconnect_delay("acme1", 3) == 0.4


# --- The cloud agent's connection -------------------------------------------


class _State:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def set(self, key: str, value: Any, source: str = "") -> None:
        self.values[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)


async def test_the_cloud_agent_reconnect_waits_the_supervisor_schedule(monkeypatch):
    agent = CloudAgent.__new__(CloudAgent)
    agent._running = True
    agent._stopping = False
    agent._connected = False
    agent._disconnect_time = None
    agent._reconnect_count = 0
    agent.state = _State()

    async def refused() -> None:
        raise OSError("connection refused")

    agent._connect_and_run = refused
    waits: list[float] = []

    def stop() -> None:
        agent._running = False

    monkeypatch.setattr(agent_module, "RECONNECT", ODD)
    monkeypatch.setattr(
        agent_module, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 4, stop)),
    )
    await asyncio.wait_for(agent._connection_loop(), timeout=5)
    assert waits == ODD_WAITS
    assert agent._reconnect_count == 4


# --- An Inter-System peer's reconnect ---------------------------------------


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


async def test_an_isc_peer_reconnect_waits_the_supervisor_schedule(isc, monkeypatch):
    """A peer that refuses the connection waits RECONNECT's waits; one that
    refuses our key waits AUTH_REJECTED's."""
    rejected_key = {"now": False}

    async def connect(peer_id, host, port, scheme):
        if rejected_key["now"]:
            raise isc_module._ISCAuthRejected("server_auth_failed")
        raise ConnectionRefusedError("refused")

    isc._outbound_connect = connect
    waits: list[float] = []
    real_wait_for = asyncio.wait_for

    async def wait_for(awaitable, timeout=None):
        waits.append(timeout)
        if len(waits) == len(ODD_WAITS):
            rejected_key["now"] = True
        if len(waits) > len(ODD_WAITS):
            isc._running = False
        return await real_wait_for(awaitable, timeout=0)

    monkeypatch.setattr(isc_module, "RECONNECT", ODD)
    monkeypatch.setattr(isc_module, "AUTH_REJECTED", Schedule(first=0.07))
    monkeypatch.setattr(isc_module, "asyncio", _Asyncio(wait_for=wait_for))
    isc._running = True
    await real_wait_for(
        isc._outbound_loop("manual:192.0.2.9:8080", "192.0.2.9", 8080), timeout=5,
    )
    assert waits == [*ODD_WAITS, 0.07]


# --- A device's event stream ------------------------------------------------


class _Answer:
    status_code = 200
    headers: dict[str, str] = {}

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self) -> bytes:
        return b""


class _Opening:
    def __init__(self, step: Any) -> None:
        self._step = step

    async def __aenter__(self) -> _Answer:
        if isinstance(self._step, Exception):
            raise self._step
        return _Answer(self._step)

    async def __aexit__(self, *exc: Any) -> bool:
        return False


class _Client:
    """Each open takes the next step: an exception it raises, or the lines
    the stream reads before the device ends it."""

    def __init__(self, steps: list[Any]) -> None:
        self._steps = steps

    def stream(self, method: str, path: str, **kwargs: Any) -> _Opening:
        step = self._steps.pop(0) if self._steps else httpx.ConnectError("down")
        return _Opening(step)


async def test_an_event_stream_reconnect_waits_the_supervisor_schedule(monkeypatch):
    """Failed opens walk the schedule; data flowing starts it again."""
    waits: list[float] = []
    stream: SSEEventStream | None = None

    def stop() -> None:
        stream._closed = True

    monkeypatch.setattr(http_client, "STREAM_RECONNECT", ODD)
    monkeypatch.setattr(
        http_client, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 5, stop)),
    )
    client = _Client([
        httpx.ConnectError("refused"), httpx.ConnectError("refused"),
        ["data: on", ""],
        httpx.ConnectError("refused"),
    ])
    received: list[bytes] = []
    stream = SSEEventStream(client, "/events", received.append, name="acme1")
    await asyncio.wait_for(stream._task, timeout=5)
    assert waits == [0.01, 0.03, 0.01, 0.03, 0.09]
    assert received


# --- The trusted certificate's retry ----------------------------------------


@pytest.fixture
def _clean_holder():
    tls.cloud_cert_holder().clear()
    yield
    tls.cloud_cert_holder().clear()


@pytest.mark.usefixtures("_clean_holder")
async def test_the_certificate_retry_waits_the_supervisor_schedule(monkeypatch, tmp_path):
    """A failed issuance waits RETRY's wait; the cloud being busy, BUSY_RETRY's."""
    monkeypatch.setattr(cert_module, "RETRY", Schedule(first=4321))
    monkeypatch.setattr(cert_module, "BUSY_RETRY", Schedule(first=123))
    agent = FakeAgent()
    manager = CertificateManager(agent, FakeSysCfg(tmp_path))
    try:
        for error, wait in (("acme_failed", 4321), ("busy", 123)):
            await manager.request_certificate(manual=True)
            await manager.handle_cert_result(
                result_msg({"status": "error", "error": error, "detail": "boom"})
            )
            remaining = manager._supervisor.left()
            # A wait read back in the clock tick it was set in can come out a
            # rounding error over the schedule's own number.
            assert wait - 5 < remaining < wait + 0.01
    finally:
        await manager.stop()


# --- The network announcement's start retry ----------------------------------


async def test_the_announcement_start_retry_waits_the_supervisor_schedule(monkeypatch):
    from unittest.mock import AsyncMock

    from openavc.discovery import mdns_advertiser
    from openavc.discovery.mdns_advertiser import MDNSAdvertiser

    def no_network(interface_ips=None):
        raise OSError("no network yet")

    adv = MDNSAdvertiser("Acme Room", "instance-id", 8080, "1.0")
    adv._send_goodbye = AsyncMock()
    waits: list[float] = []

    def stop() -> None:
        adv._running = False

    monkeypatch.setattr(mdns_advertiser, "_create_advertiser_socket", no_network)
    monkeypatch.setattr(mdns_advertiser, "RETRY", ODD)
    monkeypatch.setattr(
        mdns_advertiser, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 4, stop)),
    )
    await adv.start()
    await asyncio.wait_for(adv._retry_task, timeout=5)
    assert waits == ODD_WAITS


# --- A filled-in setting's save ---------------------------------------------


async def test_a_failed_setting_save_retry_waits_the_supervisor_schedule(monkeypatch):
    """Per device; a save that goes through starts the schedule again."""
    monkeypatch.setattr(learned_config, "SAVE_RETRY", Schedule(first=11, factor=3, cap=99))
    engine = SimpleNamespace(_running=True)
    saves = learned_config.LearnedConfig(engine)
    saves._active = True
    report = SimpleNamespace(device_id="acme1")
    loop = asyncio.get_running_loop()

    def next_wait() -> float:
        saves._retry_later(report)
        return round(saves._retry_handles["acme1"].when() - loop.time())

    try:
        assert [next_wait() for _ in range(4)] == [11, 33, 99, 99]
        saves._saved(report)
        assert next_wait() == 11
    finally:
        saves.stop()


# --- The appliance's missing programs ---------------------------------------


async def test_the_missing_programs_retry_waits_the_supervisor_schedule(monkeypatch):
    monkeypatch.setattr(os_programs, "can_install_programs", lambda: True)
    monkeypatch.setattr(os_programs, "missing_programs", lambda: ["ssh"])
    tries = {"n": 0}

    async def install() -> bool:
        tries["n"] += 1
        return tries["n"] > 4

    async def installed() -> None:
        return None

    waits: list[float] = []
    monkeypatch.setattr(os_programs, "install_missing_programs", install)
    monkeypatch.setattr(os_programs, "RETRY", Schedule(first=0.5, factor=2, cap=1.5))
    monkeypatch.setattr(
        os_programs, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 99, lambda: None)),
    )
    await asyncio.wait_for(os_programs.ensure_programs_loop(installed), timeout=5)
    # The first wait is the start-up's, before any try; then one per failure.
    assert waits == [os_programs.FIRST_ATTEMPT_DELAY, 0.5, 1.0, 1.5, 1.5]


# --- The update manager's start ---------------------------------------------


async def test_the_update_manager_start_retry_waits_the_supervisor_schedule(monkeypatch, tmp_path):
    from openavc.core import runtime_services
    from tests.test_service_records import _engine

    def broken(*args, **kwargs):
        raise RuntimeError("acme data folder could not be read")

    eng = _engine(tmp_path)
    waits: list[float] = []

    def stop() -> None:
        eng._updates_retry.cancel()

    monkeypatch.setattr("openavc.updater.manager.UpdateManager", broken)
    monkeypatch.setattr(runtime_services, "UPDATES_RETRY", ODD)
    monkeypatch.setattr(
        runtime_services, "asyncio", _Asyncio(sleep=_recording_sleep(waits, 4, stop)),
    )
    assert await eng._start_update_manager() is False
    await asyncio.wait([eng._updates_retry], timeout=5)
    assert waits == ODD_WAITS
