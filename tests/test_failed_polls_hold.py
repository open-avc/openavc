"""A device whose polls go unanswered stays offline through its reconnects.

A driver whose ``poll()`` waits for the device's reply raises a timeout when
none comes, and ``max_missed_polls`` of those in a row drop the connection as
``no_response`` ("The device stopped answering: 3 polls in a row failed.").
The automatic reconnect then holds the next connection offline until the
device answers, as it does after polls that drew no reply and after missed
liveness probes. Without the hold, a device that never answers read
connected for three polls of every retry, and its Connected and Disconnected
events fired on every cycle.

The hold needs something that can hear the device answer (the poll loop's
counts on a transport that keeps them, with a driver that reads replies, or
a liveness probe). A driver nothing can hear is announced on each reconnect
as before, or it would stay offline for good.

These run the real DeviceManager against a TCP server on loopback.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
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
    """The same poll from a driver that reads nothing the device sends, so
    nothing can hear it answer."""

    DRIVER_INFO: dict[str, Any] = {**_AcmeAsker.DRIVER_INFO, "id": "acme_unheard_failed_polls"}

    on_data_received = BaseDriver.on_data_received

    async def poll(self) -> None:
        await self.transport.send(b"PWR?\r")
        await asyncio.sleep(_REPLY_WAIT)
        raise TimeoutError("no reply to PWR?")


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


async def _managed(monkeypatch, port: int, driver_class: type[BaseDriver]):
    """``driver_class`` under a real DeviceManager, retries 50 ms apart, with
    a record of every connected and disconnected event it emits."""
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
            "poll_interval": _INTERVAL, "max_missed_polls": 3,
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


async def test_a_device_nothing_can_hear_is_announced_on_each_reconnect(
    monkeypatch, device_server,
) -> None:
    port, server = device_server
    dm, state, seen = await _managed(monkeypatch, port, _AcmeUnheard)
    try:
        assert await _until(lambda: seen.count("connected") >= 2, 6.0)
        assert seen[:3] == ["connected", "disconnected", "connected"]
    finally:
        await dm.disconnect_all()
        unregister_driver(_AcmeUnheard.DRIVER_INFO["id"])
