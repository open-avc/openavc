"""A device whose polls go unanswered stays offline through its reconnects.

A driver whose ``poll()`` waits for the device's reply raises a timeout when
none comes, and ``max_missed_polls`` of those in a row drop the connection as
``no_response`` ("The device stopped answering: 3 polls in a row failed.").
The automatic reconnect then holds the next connection offline until the
device answers, as it does after polls that drew no reply and after missed
liveness probes. Without the hold, a device that never answers read
connected for three polls of every retry, and its Connected and Disconnected
events fired on every cycle.

What ends the hold is whatever can hear the device answer: the poll loop's
counts on a transport that keeps them, with a driver that reads replies, or
a liveness probe. For a driver neither can hear (HTTP, serial, a session of
its own), it is the first poll that does not fail for want of an answer.

These run the real DeviceManager against a TCP server on loopback.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import pytest

from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.registry import register_driver, unregister_driver

_INTERVAL = 0.1
_REPLY_WAIT = 0.05
_STOPPED = "The device stopped answering: 3 polls in a row failed."


class _AcmeAsker(BaseDriver):
    """An invented device whose poll asks for its power and waits for the
    answer, raising a timeout when none comes."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_asker_failed_polls",
        "name": "Acme Asker",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "tcp",
        "delimiter": "\r",
        "state_variables": {"power": {"type": "string", "label": "Power"}},
        "commands": {},
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._reply: asyncio.Future[str] | None = None

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def poll(self) -> None:
        self._reply = asyncio.get_running_loop().create_future()
        await self.transport.send(b"PWR?\r")
        power = await asyncio.wait_for(self._reply, _REPLY_WAIT)
        self.set_state("power", power)

    async def on_data_received(self, data: bytes) -> None:
        text = data.decode(errors="replace").strip()
        if text.startswith("PWR=") and self._reply is not None and not self._reply.done():
            self._reply.set_result(text[4:])


class _AcmeUnheard(_AcmeAsker):
    """The same poll from a driver whose replies the platform cannot count,
    so only the poll itself says whether the device answered. ``outcome`` is
    what its polls come to: "silent", "answer", or "misbehave" (the device
    answers, with something the driver chokes on)."""

    DRIVER_INFO: dict[str, Any] = {**_AcmeAsker.DRIVER_INFO, "id": "acme_unheard_failed_polls"}

    on_data_received = BaseDriver.on_data_received
    outcome = "silent"
    polls_on_sync = False

    async def _initial_sync(self) -> None:
        if self.polls_on_sync:
            with contextlib.suppress(TimeoutError):
                await self.poll()

    async def poll(self) -> None:
        await self.transport.send(b"PWR?\r")
        await asyncio.sleep(_REPLY_WAIT)
        if self.outcome == "silent":
            raise TimeoutError("no reply to PWR?")
        if self.outcome == "misbehave":
            raise ValueError("PWR=?? is not a power state")


@pytest.fixture
async def device_server():
    """A TCP server that answers ``PWR?`` with ``PWR=ON`` once ``mode`` is
    "answer", and counts the connections it accepts."""
    server_state: dict[str, Any] = {"mode": "silent", "connections": 0}

    async def handle(reader, writer):
        server_state["connections"] += 1
        try:
            while True:
                line = await reader.readuntil(b"\r")
                if line == b"PWR?\r" and server_state["mode"] == "answer":
                    writer.write(b"PWR=ON\r")
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1], server_state
    server.close()
    await server.wait_closed()


async def _managed(monkeypatch, port: int, driver_class: type[BaseDriver], **config: Any):
    """``driver_class`` under a real DeviceManager, retries 50 ms apart, with
    a record of every connected and disconnected event it emits. ``config``
    adds to the device's settings."""
    monkeypatch.setattr(
        DeviceManager, "_reconnect_delay", lambda self, device_id, attempt: 0.05
    )
    register_driver(driver_class)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    dm = DeviceManager(state, events)
    seen: list[str] = []
    events.on("device.connected.*", lambda event, payload=None: seen.append("connected"))
    events.on("device.disconnected.*", lambda event, payload=None: seen.append("disconnected"))
    await dm.add_device({
        "id": "acme1", "driver": driver_class.DRIVER_INFO["id"], "name": "Acme",
        "config": {
            "host": "127.0.0.1", "port": port,
            "poll_interval": _INTERVAL, "max_missed_polls": 3, **config,
        },
    })
    return dm, state, seen


@pytest.fixture
async def asker(monkeypatch, device_server):
    port, server = device_server
    dm, state, seen = await _managed(monkeypatch, port, _AcmeAsker)
    try:
        yield dm, state, server, seen
    finally:
        await dm.disconnect_all()
        unregister_driver(_AcmeAsker.DRIVER_INFO["id"])


async def _until(predicate: Any, timeout: float) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return predicate()


async def test_a_device_whose_polls_go_unanswered_stays_offline_across_reconnects(asker) -> None:
    dm, state, server, seen = asker
    assert await _until(lambda: state.get("device.acme1.connected") is False, 3.0)
    first_drop = server["connections"]
    # Three more held connections, each closed after its own failed polls.
    assert await _until(lambda: server["connections"] >= first_drop + 3, 6.0)
    assert state.get("device.acme1.connected") is False
    assert state.get("device.acme1.offline_reason") == "no_response"
    assert state.get("device.acme1.offline_detail") == _STOPPED
    assert seen == ["connected", "disconnected"]


async def test_a_held_device_that_starts_answering_its_polls_comes_online(asker) -> None:
    dm, state, server, seen = asker
    assert await _until(lambda: state.get("device.acme1.connected") is False, 3.0)
    assert await _until(lambda: server["connections"] >= 2, 3.0)
    server["mode"] = "answer"
    assert await _until(
        lambda: state.get("device.acme1.connected") is True
        and state.get("device.acme1.offline_reason") is None,
        3.0,
    )
    assert state.get("device.acme1.power") == "ON"
    assert seen == ["connected", "disconnected", "connected"]
    # Announced, it is an ordinary connection again: it stays up.
    await asyncio.sleep(_INTERVAL * 6)
    assert state.get("device.acme1.connected") is True


@pytest.fixture
async def unheard(monkeypatch, device_server):
    port, server = device_server
    monkeypatch.setattr(_AcmeUnheard, "outcome", "silent")
    dm, state, seen = await _managed(monkeypatch, port, _AcmeUnheard)
    try:
        yield dm, state, server, seen
    finally:
        await dm.disconnect_all()
        unregister_driver(_AcmeUnheard.DRIVER_INFO["id"])


async def test_a_device_only_its_polls_can_hear_stays_offline_across_reconnects(unheard) -> None:
    dm, state, server, seen = unheard
    assert await _until(lambda: state.get("device.acme1.connected") is False, 3.0)
    first_drop = server["connections"]
    assert await _until(lambda: server["connections"] >= first_drop + 3, 6.0)
    assert state.get("device.acme1.connected") is False
    assert state.get("device.acme1.offline_reason") == "no_response"
    assert state.get("device.acme1.offline_detail") == _STOPPED
    assert seen == ["connected", "disconnected"]


@pytest.mark.parametrize("outcome", ["answer", "misbehave"])
async def test_a_poll_that_reaches_the_device_ends_the_hold(monkeypatch, unheard, outcome) -> None:
    # A poll that fails on what the device said reached a device that is there.
    dm, state, server, seen = unheard
    assert await _until(lambda: state.get("device.acme1.connected") is False, 3.0)
    assert await _until(lambda: server["connections"] >= 2, 3.0)
    monkeypatch.setattr(_AcmeUnheard, "outcome", outcome)
    assert await _until(lambda: state.get("device.acme1.connected") is True, 3.0)
    assert await _until(lambda: state.get("device.acme1.offline_reason") is None, 3.0)
    assert seen == ["connected", "disconnected", "connected"]
    await asyncio.sleep(_INTERVAL * 6)
    assert state.get("device.acme1.connected") is True


async def test_a_held_device_that_polled_as_it_connected_is_asked_again_at_once(
    monkeypatch, device_server,
) -> None:
    # The loop leaves a full interval after a connect that polled. Held, the
    # device is waiting on that poll to read connected.
    port, _server = device_server
    monkeypatch.setattr(_AcmeUnheard, "outcome", "silent")
    monkeypatch.setattr(_AcmeUnheard, "polls_on_sync", True)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    driver = _AcmeUnheard(
        "acme1", {"host": "127.0.0.1", "port": port, "poll_interval": 30}, state, events,
    )
    driver._dropped_for_silence = True
    driver.hold_next_connect_if_silent()
    try:
        await driver.connect()
        assert driver.held_offline
        driver.outcome = "answer"
        assert await _until(lambda: state.get("device.acme1.connected") is True, 3.0)
    finally:
        await driver.disconnect()


_AcmePage = create_configurable_driver_class({
    "id": "acme_page_failed_polls",
    "name": "Acme Page",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "http",
    "default_config": {"host": "", "port": 80},
    "state_variables": {"power": {"type": "string", "label": "Power"}},
    "commands": {},
    "polling": {"interval": _INTERVAL, "queries": ["GET /power"]},
    "responses": [{"match": "PWR=(\\w+)", "set": {"power": "$1"}}],
})


@pytest.fixture
async def web_server():
    """A web server that answers the connect check whatever state the device
    is in, and ``GET /power`` only once ``mode`` is "answer"."""
    server_state: dict[str, Any] = {"mode": "silent", "checks": 0}

    async def handle(reader, writer):
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                body = b""
                if head.startswith(b"HEAD"):
                    server_state["checks"] += 1
                elif server_state["mode"] == "answer":
                    body = b"PWR=ON"
                else:
                    await reader.read()
                    return
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1], server_state
    server.close()


async def test_a_web_device_that_answers_only_the_connect_check_stays_offline(
    monkeypatch, web_server,
) -> None:
    port, server = web_server
    dm, state, seen = await _managed(monkeypatch, port, _AcmePage, timeout=_REPLY_WAIT)
    try:
        assert await _until(lambda: state.get("device.acme1.connected") is False, 5.0)
        dropped_at = server["checks"]
        assert await _until(lambda: server["checks"] >= dropped_at + 3, 10.0)
        assert state.get("device.acme1.offline_reason") == "no_response"
        assert seen == ["connected", "disconnected"]
        server["mode"] = "answer"
        assert await _until(lambda: state.get("device.acme1.connected") is True, 5.0)
        assert await _until(lambda: seen == ["connected", "disconnected", "connected"], 5.0)
        assert state.get("device.acme1.power") == "ON"
    finally:
        await dm.disconnect_all()
        unregister_driver(_AcmePage.DRIVER_INFO["id"])
