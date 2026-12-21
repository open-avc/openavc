"""What a device sends straight after its sign-in's success prompt reaches the
reply rules, in whatever packet it arrives.

A YAML driver's ``auth:`` sign-in reads the line raw until the success
pattern matches, then puts the frame parser back. A device that announces its
state with the prompt (``OK> `` and its first status line in one write) used
to lose that line: the bytes after the match went with the sign-in's buffer.
Without a success pattern, what follows the password is still drained on
purpose. An invented device on a real loopback socket.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.sign_in import _bytes_after

HOST = "127.0.0.1"


def _definition(success_pattern: str | None = "OK> ") -> dict[str, Any]:
    auth: dict[str, Any] = {
        "type": "telnet_login",
        "username_prompt": "login: ",
        "password_prompt": "Password: ",
        "failure_pattern": "Login incorrect",
        "line_ending": "\r",
        "timeout_seconds": 2,
    }
    if success_pattern is not None:
        auth["success_pattern"] = success_pattern
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\r",
        "default_config": {"host": "", "port": 23, "username": "admin", "password": "pw"},
        "state_variables": {
            "power": {"type": "string", "label": "Power"},
            "input": {"type": "string", "label": "Input"},
        },
        "commands": {},
        "responses": [
            {"match": r"^POWER (\w+)$", "set": {"power": "$1"}},
            {"match": r"^INPUT (\w+)$", "set": {"input": "$1"}},
        ],
        "auth": auth,
    }


@pytest.fixture
async def device():
    """A loopback device that prompts for a login and, once the password
    comes, sends what the test gives it, each item as one write."""
    servers = []

    async def start(after_password: list[bytes]) -> int:
        async def serve(reader, writer):
            writer.write(b"login: ")
            await writer.drain()
            await reader.readuntil(b"\r")
            writer.write(b"Password: ")
            await writer.drain()
            await reader.readuntil(b"\r")
            for chunk in after_password:
                writer.write(chunk)
                await writer.drain()
                await asyncio.sleep(0.05)
            try:
                await reader.read()
            finally:
                writer.close()

        server = await asyncio.start_server(serve, HOST, 0)
        servers.append(server)
        return server.sockets[0].getsockname()[1]

    yield start
    for server in servers:
        server.close()


async def _connected(port: int, definition: dict[str, Any]):
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    cls = create_configurable_driver_class(definition)
    driver = cls(
        "dev1", {"host": HOST, "port": port, "username": "admin", "password": "pw"},
        state, events,
    )
    await driver.connect()
    return driver


async def _settled(driver, key: str) -> Any:
    for _ in range(50):
        if driver.get_state(key) is not None:
            break
        await asyncio.sleep(0.02)
    return driver.get_state(key)


async def test_a_status_line_in_the_same_packet_as_the_success_prompt_is_read(device):
    port = await device([b"OK> \rPOWER ON\r"])
    driver = await _connected(port, _definition())
    try:
        assert driver.get_state("connected") is True
        assert await _settled(driver, "power") == "ON"
    finally:
        await driver.disconnect()


async def test_a_partial_line_after_the_prompt_is_finished_by_the_next_packet(device):
    port = await device([b"OK> \rPOWER ON\rINP", b"UT HDMI1\r"])
    driver = await _connected(port, _definition())
    try:
        assert await _settled(driver, "power") == "ON"
        assert await _settled(driver, "input") == "HDMI1"
    finally:
        await driver.disconnect()


async def test_a_status_line_in_a_packet_of_its_own_is_read_as_before(device):
    port = await device([b"OK> ", b"POWER ON\r"])
    driver = await _connected(port, _definition())
    try:
        assert await _settled(driver, "power") == "ON"
    finally:
        await driver.disconnect()


async def test_without_a_success_pattern_what_follows_the_password_is_still_drained(device):
    port = await device([b"Welcome\rPOWER ON\r"])
    driver = await _connected(port, _definition(success_pattern=None))
    try:
        await asyncio.sleep(0.2)
        assert driver.get_state("power") is None
    finally:
        await driver.disconnect()


@pytest.mark.parametrize(
    ("buffer", "read", "after"),
    [
        (b"OK> \rPOWER ON\r", "OK> ", b"\rPOWER ON\r"),
        ("caf\u00e9 OK> ".encode() + b"\rX", "caf\u00e9 OK> ", b"\rX"),
        (b"\xff OK> \rX", "\ufffd OK> ", b"\rX"),
        (b"OK> ", "OK> ", b""),
        (b"\rX", "", b"\rX"),
    ],
)
def test_the_bytes_handed_on_are_the_ones_the_device_sent(buffer, read, after):
    assert _bytes_after(buffer, len(read)) == after
