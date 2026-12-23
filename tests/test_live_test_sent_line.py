"""The Live Test's "sent" line is what went on the wire.

Each test sends a command through the Builder's live test to a listener on a
real socket, and holds the line the author reads to the bytes that listener
got. Invented devices ("acme_*") throughout.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest

from openavc.api.models import TestCommandRequest as CommandRequest
from openavc.api.routes.driver_test import _dry_run_command, _test_via_configurable_driver
from openavc.core.device_traffic import get_traffic_recorder
from openavc.transport.osc_codec import osc_decode_message
from openavc.transport.frame_parsers import SlipFrameParser


class _Listener:
    """Everything a device on this address was sent, in order."""

    def __init__(self) -> None:
        self.port = 0
        self.got: list[bytes] = []


@contextlib.asynccontextmanager
async def _tcp_device(reply: Callable[[bytes], bytes]) -> AsyncIterator[_Listener]:
    listener = _Listener()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(ConnectionError):
            while data := await reader.read(4096):
                listener.got.append(data)
                if answer := reply(data):
                    writer.write(answer)
                    await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    listener.port = server.sockets[0].getsockname()[1]
    try:
        yield listener
    finally:
        server.close()


@contextlib.asynccontextmanager
async def _udp_device() -> AsyncIterator[_Listener]:
    listener = _Listener()

    class _Got(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: Any) -> None:
            listener.got.append(data)

    transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
        _Got, local_addr=("127.0.0.1", 0),
    )
    listener.port = transport.get_extra_info("sockname")[1]
    try:
        yield listener
    finally:
        transport.close()


def _driver(transport: str, commands: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "id": "acme_sent",
        "name": "Acme Sent",
        "manufacturer": "Acme",
        "transport": transport,
        "default_config": {"verify_timeout": 0, **extra.pop("default_config", {})},
        "state_variables": {},
        "commands": commands,
        **extra,
    }


def _request(definition: dict[str, Any], port: int, **params: Any) -> CommandRequest:
    return CommandRequest(
        host="127.0.0.1",
        port=str(port),
        transport=definition["transport"],
        definition=definition,
        command_name="go",
        params=params,
        timeout=0.3,
    )


async def _sent(definition: dict[str, Any], port: int, **params: Any) -> str | None:
    result = await _test_via_configurable_driver(_request(definition, port, **params))
    return result["sent"]


_LEVEL = {
    "label": "Level",
    "send": "LVL{level:03d}",
    "params": {"level": {"type": "number", "min": 0, "max": 100, "scale": 2.55, "default": 100}},
}
_INPUT = {
    "label": "Input",
    "send": "INP{input}",
    "params": {"input": {"type": "enum", "values": ["HDMI 1", "HDMI 2"],
                         "map": {"HDMI 1": "0A", "HDMI 2": "0B"}}},
}


@pytest.mark.parametrize("command, params", [
    (_INPUT, {"input": "HDMI 2"}),
    (_LEVEL, {}),
    ({"label": "Raw", "send": "PING", "raw": True}, {}),
], ids=["a mapped value", "a default", "an unframed line"])
async def test_a_line_is_shown_as_the_device_got_it(command: dict, params: dict) -> None:
    definition = _driver("tcp", {"go": command}, command_prefix="#", command_suffix="\\r")
    async with _tcp_device(lambda data: b"OK\r") as device:
        sent = await _sent(definition, device.port, **params)
    assert device.got and sent == b"".join(device.got).decode()


async def test_only_the_command_is_shown() -> None:
    """Not the start-up lines before it, nor the read-back after it."""
    definition = _driver(
        "tcp", {"go": {"label": "Go", "send": "GO\\r", "read_back": "GO?\\r"}},
        on_connect=["HELLO\\r"], delimiter="\\r",
    )
    async with _tcp_device(lambda data: b"OK\r") as device:
        sent = await _sent(definition, device.port)
    assert sent == "GO\r"
    assert b"".join(device.got) == b"HELLO\rGO\rGO?\r"


async def test_a_refused_command_shows_nothing_sent() -> None:
    definition = _driver("tcp", {"go": _LEVEL})
    async with _tcp_device(lambda data: b"OK\r") as device:
        result = await _test_via_configurable_driver(
            _request(definition, device.port, level=101))
    assert "Send failed" in result["error"]
    assert result["sent"] is None
    assert device.got == []


async def test_a_binary_line_is_shown_in_hex() -> None:
    definition = _driver("tcp", {"go": {"label": "Go", "send": "\\xFF\\x01\\x80"}})
    async with _tcp_device(lambda data: b"\x06") as device:
        assert await _sent(definition, device.port) == "ff0180"


@pytest.mark.parametrize("line, sent, shown", [
    ("LOGIN {password}\\r", b"LOGIN hunter2-acme\r", "LOGIN ***\r"),
    ("\\xFF{password}\\x00", b"\xffhunter2-acme\x00", b"\xff***\x00".hex()),
], ids=["a text line", "a binary line"])
async def test_a_password_is_masked(line: str, sent: bytes, shown: str) -> None:
    definition = _driver(
        "tcp", {"go": {"label": "Go", "send": line}},
        default_config={"password": "hunter2-acme"},
        config_schema={"password": {"type": "string", "label": "Password", "secret": True}},
    )
    async with _tcp_device(lambda data: b"OK\r") as device:
        assert await _sent(definition, device.port) == shown
    assert device.got == [sent]


async def test_an_http_request_is_shown_with_its_body() -> None:
    definition = _driver("http", {"go": {
        "label": "Go", "method": "POST", "path": "/in/{input}", "body": '{"in": "{input}"}',
        "query_params": {"z": "1"}, "params": _INPUT["params"],
    }})

    def answer(data: bytes) -> bytes:
        return b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK"

    async with _tcp_device(answer) as device:
        sent = await _sent(definition, device.port, input="HDMI 2")
    head, _, body = b"".join(device.got).decode().partition("\r\n\r\n")
    assert head.startswith("POST /in/0B?z=1 HTTP/1.1")
    assert sent == f"POST /in/0B?z=1 {body}"
    assert '"0B"' in body


async def test_a_request_sent_again_with_the_sign_in_is_shown_once() -> None:
    definition = _driver(
        "http", {"go": {"label": "Go", "method": "POST", "path": "/power", "body": "on"}},
        default_config={"auth_type": "digest", "username": "admin", "password": "hunter2-acme"},
    )

    def answer(data: bytes) -> bytes:
        if b"authorization:" in data.lower():
            return b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
        return (
            b'HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Digest realm="acme", nonce="n1", '
            b'qop="auth"\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
        )

    async with _tcp_device(answer) as device:
        sent = await _sent(definition, device.port)
    assert b"".join(device.got).count(b"POST /power") == 2
    assert sent == "POST /power on"


async def test_a_side_datagram_is_shown_with_where_it_went() -> None:
    async with _udp_device() as target, _tcp_device(lambda data: b"") as device:
        definition = _driver("tcp", {"go": {
            "label": "Go", "udp": {"payload": "INP{input}", "port": target.port},
            "params": _INPUT["params"],
        }})
        sent = await _sent(definition, device.port, input="HDMI 1")
        assert target.got == [b"INP0A"]
    assert sent == f"UDP 127.0.0.1:{target.port} INP0A"


_FADER = {
    "label": "Go", "address": "/ch/{ch}/on",
    "args": [{"type": "i", "value": "{state}"}],
    "params": {"ch": {"type": "integer"},
               "state": {"type": "enum", "values": ["On", "Off"], "map": {"On": 1, "Off": 0}}},
}


async def test_an_osc_message_is_read_back_from_its_packet() -> None:
    definition = _driver("osc", {"go": _FADER})
    async with _udp_device() as device:
        sent = await _sent(definition, device.port, ch=3, state="On")
        assert osc_decode_message(device.got[-1]) == ("/ch/3/on", [("i", 1)])
    assert sent == "OSC /ch/3/on [i=1]"


async def test_an_osc_message_over_tcp_is_shown_without_its_framing() -> None:
    definition = _driver("osc", {"go": _FADER}, default_config={"transport_mode": "tcp"})
    async with _tcp_device(lambda data: b"") as device:
        sent = await _sent(definition, device.port, ch=3, state="Off")
    [packet] = SlipFrameParser().feed(b"".join(device.got))
    assert osc_decode_message(packet) == ("/ch/3/on", [("i", 0)])
    assert sent == "OSC /ch/3/on [i=0]"


async def test_the_line_agrees_with_the_preview() -> None:
    definition = _driver("tcp", {"go": _LEVEL}, command_prefix="#", command_suffix="\\r")
    async with _tcp_device(lambda data: b"OK\r") as device:
        request = _request(definition, device.port, level=40)
        previewed = await _dry_run_command(request)
        sent = (await _test_via_configurable_driver(request))["sent"]
    assert sent == previewed["wire"] == b"".join(device.got).decode()


async def test_the_test_leaves_no_reader_behind() -> None:
    definition = _driver("tcp", {"go": {"label": "Go", "send": "GO\\r"}})
    async with _tcp_device(lambda data: b"OK\r") as device:
        await _sent(definition, device.port)
    assert "test_acme_sent" not in get_traffic_recorder()._subs
