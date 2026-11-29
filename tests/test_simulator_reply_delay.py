"""A simulated device waits the same time before each reply, whoever wrote it.

Platform test: invented devices (``acme_*``), no real product.

How long a simulated device waits before it answers a message is its
simulator's ``delays.command_response`` when that says, and otherwise the
simulator's one default (``reply_delay.DEFAULT_REPLY_DELAY``): for the device
a definition generates, on every server a hand-written simulator runs on, and
in the sentence the Driver Builder shows beside a blank Response Delay. A
driver's ``inter_command_delay`` is how far apart the driver sends, not how
fast the device answers, so it never sets the reply delay.
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import httpx
import pytest
import websockets

from openavc.simulator import reply_delay
from openavc.simulator.http_simulator import HTTPSimulator
from openavc.simulator.reply_delay import DEFAULT_REPLY_DELAY, seconds_before_reply
from openavc.simulator.scaffold import generate_skeleton
from openavc.simulator.tcp_simulator import TCPSimulator
from openavc.simulator.udp_simulator import UDPSimulator
from openavc.simulator.websocket_simulator import WebSocketSimulator
from openavc.simulator.yaml_auto import YAMLAutoSimulator

SIMULATOR_DIR = Path(__file__).resolve().parent.parent / "openavc" / "simulator"

#: A default long enough that a reply which waited it cannot be mistaken for
#: one that did not; only the lower bound is held, never how fast a reply is.
SLOW = 0.3


# ── The rule ────────────────────────────────────────────────────────────────


def test_the_default_is_five_milliseconds():
    """Long enough to read as a device, short enough that a driver sending a
    few hundred queries on connect is answered in about a second."""
    assert DEFAULT_REPLY_DELAY == 0.005


def test_a_simulator_that_says_nothing_waits_the_default():
    assert seconds_before_reply({}) == DEFAULT_REPLY_DELAY
    assert seconds_before_reply({"other": 1}) == DEFAULT_REPLY_DELAY


def test_a_declared_delay_is_the_wait_and_zero_is_an_instant_reply():
    assert seconds_before_reply({"command_response": 0.4}) == 0.4
    assert seconds_before_reply({"command_response": 0}) == 0


def test_a_null_or_a_value_that_is_not_a_number_reads_as_unset():
    for unset in (None, "0.4", True, float("nan")):
        assert seconds_before_reply({"command_response": unset}) == DEFAULT_REPLY_DELAY


def test_a_negative_delay_waits_nothing():
    assert seconds_before_reply({"command_response": -1}) == 0


def test_the_older_name_is_read_only_when_the_delay_is_unset():
    assert seconds_before_reply({"request_response": 0.4}) == 0.4
    assert seconds_before_reply({"command_response": 0, "request_response": 5}) == 0


# ── The device a definition generates ───────────────────────────────────────


def _definition(**extra) -> dict:
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "delimiter": "\\r",
        "default_config": {"host": "", "port": 5000, "inter_command_delay": 0.2},
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {},
        "responses": [],
        **extra,
    }


def test_a_definition_s_send_spacing_is_not_its_reply_delay():
    sim = YAMLAutoSimulator("w1", {}, driver_def=_definition())
    assert seconds_before_reply(sim._delays) == DEFAULT_REPLY_DELAY


def test_a_definition_s_simulator_section_sets_its_reply_delay():
    sim = YAMLAutoSimulator("w1", {}, driver_def=_definition(
        simulator={"delays": {"command_response": 0}},
    ))
    assert seconds_before_reply(sim._delays) == 0


# ── Every server a hand-written simulator runs on ───────────────────────────


class _AcmeTcp(TCPSimulator):
    SIMULATOR_INFO = {
        "driver_id": "acme_tcp", "name": "Acme TCP", "transport": "tcp",
        "delimiter": "\r", "initial_state": {},
    }

    def handle_command(self, data: bytes) -> bytes | None:
        return b"OK\r"


class _AcmeUdp(UDPSimulator):
    SIMULATOR_INFO = {
        "driver_id": "acme_udp", "name": "Acme UDP", "transport": "udp", "initial_state": {},
    }

    def handle_command(self, data: bytes) -> bytes | None:
        return b"OK"


class _AcmeHttp(HTTPSimulator):
    SIMULATOR_INFO = {
        "driver_id": "acme_http", "name": "Acme HTTP", "transport": "http", "initial_state": {},
    }

    def handle_request(self, method, path, headers, body):
        return 200, {"ok": True}


class _AcmeSocket(WebSocketSimulator):
    SIMULATOR_INFO = {
        "driver_id": "acme_socket", "name": "Acme Socket", "transport": "tcp",
        "default_port": 0, "initial_state": {},
    }

    async def handle_message(self, client, message: str) -> None:
        await self.send(client, "OK")


async def _tcp_reply(port: int) -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(b"PING\r")
        await writer.drain()
        assert await asyncio.wait_for(reader.readuntil(b"\r"), 5) == b"OK\r"
    finally:
        writer.close()


async def _udp_reply(port: int) -> None:
    loop = asyncio.get_running_loop()
    received: asyncio.Queue = asyncio.Queue()

    class _Client(asyncio.DatagramProtocol):
        def datagram_received(self, data, addr):
            received.put_nowait(data)

    transport, _ = await loop.create_datagram_endpoint(_Client, remote_addr=("127.0.0.1", port))
    try:
        transport.sendto(b"PING")
        assert await asyncio.wait_for(received.get(), 5) == b"OK"
    finally:
        transport.close()


async def _http_reply(port: int) -> None:
    async with httpx.AsyncClient(timeout=5) as client:
        assert (await client.get(f"http://127.0.0.1:{port}/status")).status_code == 200


async def _socket_reply(port: int) -> None:
    async with websockets.connect(f"ws://127.0.0.1:{port}", open_timeout=5) as ws:
        await ws.send("PING")
        assert await asyncio.wait_for(ws.recv(), 5) == "OK"


@pytest.mark.parametrize("simulator, ask", [
    (_AcmeTcp, _tcp_reply),
    (_AcmeUdp, _udp_reply),
    (_AcmeHttp, _http_reply),
    (_AcmeSocket, _socket_reply),
], ids=["tcp", "udp", "http", "websocket"])
async def test_a_hand_written_simulator_that_says_nothing_waits_the_default(
    simulator, ask, monkeypatch,
):
    monkeypatch.setattr(reply_delay, "DEFAULT_REPLY_DELAY", SLOW)
    sim = simulator("dev1")
    await sim.start(0)
    try:
        began = time.monotonic()
        await ask(sim.port)
        assert time.monotonic() - began >= SLOW * 0.9
    finally:
        await sim.stop()


def test_no_simulator_module_reads_the_reply_delay_itself():
    """A server or a builder that reads ``command_response`` from a delays
    map has its own default again."""
    read = re.compile(r"""\.get\(\s*["'](command_response|request_response)["']""")
    readers = sorted(
        path.name for path in SIMULATOR_DIR.glob("*.py")
        if path.name != "reply_delay.py" and read.search(path.read_text(encoding="utf-8"))
    )
    assert readers == []


# ── The skeleton a hand-written simulator starts from ───────────────────────


def _scaffolded_info(transport: str) -> dict:
    skeleton = generate_skeleton({
        "id": "acme_widget", "name": "Acme Widget", "category": "audio", "transport": transport,
        "default_config": {"port": 8000}, "state_variables": {}, "commands": {},
    }, "acme_widget")
    namespace: dict = {}
    exec(compile(skeleton, f"<scaffold-{transport}>", "exec"), namespace)
    return namespace["AcmeWidgetSimulator"].SIMULATOR_INFO


@pytest.mark.parametrize("transport", ["tcp", "serial", "udp", "http", "osc"])
def test_a_scaffolded_simulator_starts_at_the_default(transport):
    assert _scaffolded_info(transport)["delays"]["command_response"] == DEFAULT_REPLY_DELAY


@pytest.mark.parametrize("transport", ["mqtt", "snmp"])
def test_a_scaffolded_simulator_on_a_server_that_answers_at_once_names_no_delay(transport):
    assert "delays" not in _scaffolded_info(transport)


@pytest.mark.parametrize("module", ["mqtt_simulator.py", "snmp_simulator.py"])
def test_a_server_that_answers_at_once_reads_no_delay(module):
    """What the scaffold leaves out for these servers is what they do."""
    assert "seconds_before_reply" not in (SIMULATOR_DIR / module).read_text(encoding="utf-8")


def test_creating_drivers_names_the_default():
    guide = (Path(__file__).resolve().parent.parent / "docs" / "creating-drivers.md").read_text(
        encoding="utf-8")
    assert f"Left out, it waits {DEFAULT_REPLY_DELAY} seconds." in guide
