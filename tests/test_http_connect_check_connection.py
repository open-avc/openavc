"""The HTTP connect check does not leave its connection for the next request.

Some devices answer the connect check (``HEAD /``) with an error and close the
connection without saying they will. A request sent in the moment between the
answer and the close went out on a connection already gone, and failed as
"Server disconnected without sending a response." though the device answers
the same request on a connection of its own: a setting queued with a wrong
password read as a network fault. So the check's connection is its own, and
what follows it opens another.

The device here is invented. It closes after each answer it says nothing about
closing, once the next request has arrived, so the outcome is the same on
every machine.
"""

from __future__ import annotations

import asyncio

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.command_outcome import CommandOutcomeError
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.transport.http_client import HTTPClientTransport

DRIVER = {
    "id": "acme_widget_connect_check",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "http",
    "auth": "basic",
    "default_config": {"host": "", "port": 80, "username": "acme", "password": ""},
    "state_variables": {"label": {"type": "string", "label": "Label"}},
    "device_settings": {
        "label": {
            "type": "string", "label": "Label",
            "write": {"method": "POST", "path": "/label", "body": '{"label": "{value}"}'},
        },
    },
}


@pytest.fixture
async def closing_device():
    """Answers HEAD with 405 and anything else with 401, and serves one
    request per connection: a second one meets a closed connection."""
    seen: list[tuple[int, str]] = []
    connections = 0

    async def serve(reader, writer):
        nonlocal connections
        connections += 1
        mine = connections
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            seen.append((mine, head.split(b" ", 1)[0].decode()))
            status = b"405 Method Not Allowed" if head.startswith(b"HEAD") else b"401 Unauthorized"
            writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            await reader.read(1)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    yield server.sockets[0].getsockname()[1], seen
    server.close()


async def test_a_request_right_after_the_check_gets_the_devices_answer(closing_device):
    port, seen = closing_device
    transport = HTTPClientTransport(f"http://127.0.0.1:{port}")
    await transport.open()
    try:
        assert await transport.verify()
        assert transport.verify_status == 405
        assert (await transport.post("/label", body={"label": "Rack"})).status_code == 401
    finally:
        await transport.close()
    assert seen == [(1, "HEAD"), (2, "POST")]


async def test_a_setting_written_as_the_device_connects_says_the_login_was_refused(
    closing_device, caplog,
):
    port, _seen = closing_device
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    driver = create_configurable_driver_class(DRIVER)(
        "acme1", {**DRIVER["default_config"], "host": "127.0.0.1", "port": port}, state, events,
    )
    await driver.connect()
    try:
        with pytest.raises(CommandOutcomeError) as refused:
            await driver.set_device_setting("label", "Rack")
    finally:
        await driver.disconnect()
    assert refused.value.http_status == 401
    assert "Setting 'label' was answered HTTP 401" in caplog.text
