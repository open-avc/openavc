"""How a driver notices a device that went quiet, and the longest that takes.

The driver answers it (``drop_notice``, drivers/polling.py, with the probe's
half from ``probe_timing``, drivers/liveness.py), from the same readings its
poll loop and its liveness probe run on. The Device Audit's power and cable
tests and its listen step ask; the last test here fails a module that reads
the probe's knobs, or the checks behind them, off another object instead.

The devices are invented and nothing dials: each driver is handed a link
that only keeps counts.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.liveness import ProbeTiming
from openavc.transport.http_client import HTTPClientTransport
from openavc.transport.snmp import SNMPTransport

OPENAVC_PACKAGE = Path(__file__).resolve().parents[1] / "openavc"

#: The probe's knobs and the two checks that decide how a quiet device is
#: noticed, read by the driver alone.
WATCH_NAMES = frozenset({
    "HEALTH_INTERVAL_S", "HEALTH_TIMEOUT_S", "HEALTH_MAX_FAILURES",
    "_health_enabled", "_watches_for_silence",
})


class _Link:
    """A transport that only keeps counts."""

    def __init__(self) -> None:
        self.send_count = 0
        self.receive_count = 0
        self.connected = True

    async def close(self) -> None:
        self.connected = False


class _AcmePolled(BaseDriver):
    """Polls over TCP and reads what comes back: the silence check watches it."""

    DRIVER_INFO: dict[str, Any] = {"id": "acme_polled", "transport": "tcp"}

    async def send_command(self, command: str, params: dict | None = None) -> None:
        return None

    async def on_data_received(self, data: bytes) -> None:
        pass


class _AcmeProbed(_AcmePolled):
    """Has a liveness probe of its own, which turns the silence check off."""

    DRIVER_INFO: dict[str, Any] = {"id": "acme_probed", "transport": "tcp"}
    HEALTH_INTERVAL_S = 20.0
    HEALTH_TIMEOUT_S = 4.0
    HEALTH_MAX_FAILURES = 3

    async def _liveness_probe(self) -> None:
        return None


class _AcmeTold(BaseDriver):
    """Only ever tells the device things: nothing to hear back, no check."""

    DRIVER_INFO: dict[str, Any] = {"id": "acme_told", "transport": "tcp"}

    async def send_command(self, command: str, params: dict | None = None) -> None:
        return None


class _AcmeWeb(BaseDriver):
    """Polls over HTTP, where a request nobody answers fails."""

    DRIVER_INFO: dict[str, Any] = {"id": "acme_web", "transport": "http"}

    async def send_command(self, command: str, params: dict | None = None) -> None:
        return None


class _Requests:
    """A request/reply link whose requests each wait up to 4 s for an answer."""

    connected = True

    def request_deadline(self) -> float:
        return 4.0

    async def close(self) -> None:
        self.connected = False


def _driver(cls: type[BaseDriver], **config: Any) -> BaseDriver:
    drv = cls("acme1", {"host": "192.0.2.5", "port": 5000, **config}, StateStore(), EventBus())
    drv.transport = _Link()
    drv._connected = True
    return drv


def test_a_driver_with_no_probe_has_no_probe_timing():
    assert _driver(_AcmePolled).probe_timing() is None


def test_the_probe_timing_is_the_knobs_its_loop_runs_on():
    drv = _driver(_AcmeProbed)
    assert drv.probe_timing() == ProbeTiming(every=20.0, timeout=4.0, misses=3)
    # Per instance, as a YAML liveness: block sets them; a limit under one
    # is one miss, as the probe loop counts it.
    drv.HEALTH_INTERVAL_S = 2
    drv.HEALTH_MAX_FAILURES = 0
    assert drv.probe_timing() == ProbeTiming(every=2.0, timeout=4.0, misses=1)


def test_a_probe_notices_within_each_missed_probes_interval_and_deadline():
    notice = _driver(_AcmeProbed, poll_interval=5).drop_notice(5.0)
    assert notice.probe == ProbeTiming(every=20.0, timeout=4.0, misses=3)
    # The probe alone decides: the silence check is off.
    assert notice.silence_polls == 0
    assert notice.within == 72.0


def test_silence_notices_one_interval_then_the_missed_poll_limit_later():
    notice = _driver(_AcmePolled, max_missed_polls=3).drop_notice(5.0)
    assert notice.probe is None
    assert notice.silence_polls == 3
    assert notice.within == 20.0


@pytest.mark.parametrize(("configured", "polls", "within"), [(0, 1, 0.4), ("abc", 3, 0.8)])
def test_silence_reads_the_limit_as_the_poll_loop_does(configured: Any, polls: int, within: float):
    notice = _driver(_AcmePolled, max_missed_polls=configured).drop_notice(0.2)
    assert (notice.silence_polls, notice.within) == (polls, within)


def test_a_driver_that_polls_nothing_has_no_silence_to_notice():
    notice = _driver(_AcmePolled).drop_notice(0.0)
    assert notice == (None, 0, 0, 0.0)


def test_a_driver_that_reads_no_replies_has_no_silence_to_notice():
    notice = _driver(_AcmeTold).drop_notice(5.0)
    assert notice == (None, 0, 0, 0.0)


def test_failed_polls_notice_a_device_whose_requests_go_unanswered():
    """Each poll's request fails after its deadline, the next is due an
    interval later, and the missed-poll limit of them drops the device."""
    drv = _driver(_AcmeWeb, max_missed_polls=3)
    drv.transport = _Requests()
    notice = drv.drop_notice(10.0)
    assert (notice.probe, notice.silence_polls) == (None, 0)
    assert notice.failed_polls == 3
    assert notice.within == 42.0


def test_a_request_link_that_polls_nothing_has_nothing_to_fail():
    drv = _driver(_AcmeWeb)
    drv.transport = _Requests()
    assert drv.drop_notice(0.0) == (None, 0, 0, 0.0)


def test_a_request_waits_out_its_transports_deadline():
    assert HTTPClientTransport("http://192.0.2.5", timeout=7).request_deadline() == 7.0
    assert SNMPTransport("192.0.2.5", timeout=2.0, retries=1).request_deadline() == 4.0
    assert SNMPTransport("192.0.2.5", timeout=1.5, retries=0).request_deadline() == 1.5


WEB_DRIVER = {
    "id": "acme_web_yaml",
    "name": "Acme Web",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "http",
    "default_config": {"port": 80},
    "state_variables": {"power": {"type": "boolean"}},
    "commands": {"status": {"label": "Status", "method": "GET", "path": "/api/status"}},
    "polling": {"queries": ["status"]},
    "responses": [],
}


async def _answer_ok(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Answer any request 200, then close."""
    await reader.readuntil(b"\r\n\r\n")
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    await writer.drain()
    writer.close()


async def _until(check, timeout: float) -> None:
    async with asyncio.timeout(timeout):
        while not check():
            await asyncio.sleep(0.02)


async def test_an_http_driver_whose_device_went_away_drops_after_the_polls_its_notice_names():
    """The runtime and the answer agree: a YAML HTTP driver on its real
    transport says its failed polls notice, and when the device stops
    answering it is dropped by exactly that many failed requests while it
    was still connected; the notice's deadline is the transport's own.

    Counted, not timed: a stopwatch here measures the runner (a Windows
    runner stalled this process for five seconds once)."""
    server = await asyncio.start_server(_answer_ok, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    config = {
        "host": "127.0.0.1", "port": port, "poll_interval": 0.2,
        "max_missed_polls": 3, "timeout": 1,
    }
    drv = create_configurable_driver_class(WEB_DRIVER)("acme1", config, state, events)
    await drv.connect()
    failed: list[BaseException] = []
    request = drv.transport.request

    async def counted(*args: Any, **kwargs: Any) -> Any:
        try:
            return await request(*args, **kwargs)
        except Exception as exc:
            # Only the ones that count toward the drop: a request after it
            # is the reconnect's.
            if drv.connected:
                failed.append(exc)
            raise

    drv.transport.request = counted
    try:
        await _until(lambda: drv.running_poll_interval() > 0, timeout=30)
        notice = drv.drop_notice()
        assert (notice.probe, notice.silence_polls, notice.failed_polls) == (None, 0, 3)
        assert drv.transport.request_deadline() == 1.0
        assert notice.within == 3.6
        server.close()
        await server.wait_closed()
        # A guard against a hang, not a bound on how fast.
        await _until(lambda: not drv.connected, timeout=60)
        assert len(failed) == notice.failed_polls
    finally:
        server.close()
        await drv.disconnect()


async def test_with_no_interval_given_it_asks_the_running_poll_loop():
    drv = _driver(_AcmePolled)
    assert drv.drop_notice().silence_polls == 0
    drv.poll = _never_returns
    await drv.start_polling(5)
    try:
        notice = drv.drop_notice()
        assert (notice.silence_polls, notice.within) == (3, 20.0)
    finally:
        await drv.stop_polling()


async def _never_returns() -> None:
    await asyncio.Event().wait()


def _watch_name_on_another_object(node: ast.AST) -> str | None:
    """``driver.HEALTH_INTERVAL_S`` and the like, on anything but ``self``."""
    if not isinstance(node, ast.Attribute) or node.attr not in WATCH_NAMES:
        return None
    if isinstance(node.value, ast.Name) and node.value.id == "self":
        return None
    return f".{node.attr}"


def _watch_name_in_a_call(node: ast.AST) -> str | None:
    """``getattr(driver, "HEALTH_INTERVAL_S", ...)`` and the like."""
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
        return None
    if node.func.id not in ("getattr", "hasattr", "setattr") or len(node.args) < 2:
        return None
    name = node.args[1]
    if isinstance(name, ast.Constant) and name.value in WATCH_NAMES:
        return f"{node.func.id}(..., {name.value!r})"
    return None


def test_no_module_reads_how_a_driver_watches_off_another_object():
    reading = {}
    for path in sorted(OPENAVC_PACKAGE.rglob("*.py")):
        if "node_modules" in path.parts:
            continue
        found = [
            f"line {node.lineno}: {hit}"
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if (hit := _watch_name_on_another_object(node) or _watch_name_in_a_call(node))
        ]
        if found:
            reading[path.relative_to(OPENAVC_PACKAGE).as_posix()] = found
    assert reading == {}, (
        "How a driver notices a quiet device is the driver's to say: ask "
        "probe_timing() or drop_notice() instead"
    )
