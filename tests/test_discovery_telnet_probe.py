"""A ``tcp_probe`` with ``telnet: true`` answers the device's Telnet option
negotiation, refusing every offer, so a device that holds its banner until
each offer is answered sends it.

The stand-in device here does what such a server does: it offers options in
rounds, waits for each round's refusals, and closes without a word if they do
not come; once every round is answered it sends its banner. The probe is
matched on what the device said, the negotiation left out, and records the
refusals it sent.
"""

from __future__ import annotations

import asyncio

import pytest

from openavc.discovery import probe_runner
from openavc.discovery.hints import parse_driver_discovery
from openavc.discovery.port_guard import PortGuard
from openavc.discovery.probe_runner import (
    MISS_REPLY,
    answered_by_greeting,
    observe_port_probes,
    observe_tcp_active_probe,
)
from openavc.drivers.discovery_block import read_discovery_block

HOST = "127.0.0.1"
BANNER = b"\r\nWelcome to the Acme Widget Control Server\r\n"
# Each round of offers, and the refusals a raw client owes it.
ROUNDS = [
    (b"\xff\xfd\x18\xff\xfd\x20", b"\xff\xfc\x18\xff\xfc\x20"),
    (b"\xff\xfb\x03\xff\xfd\x01", b"\xff\xfe\x03\xff\xfc\x01"),
    (b"\xff\xfd\x0a", b"\xff\xfc\x0a"),
]
ALL_REFUSALS = b"".join(owed for _, owed in ROUNDS)


def _discovery(**probe) -> dict:
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "audio",
        "transport": "tcp",
        "discovery": {"tcp_probe": probe},
    }


def _spec(port: int, **probe):
    return parse_driver_discovery(_discovery(port=port, timeout_ms=3000, **probe)).tcp_probe


class _TelnetDevice:
    """A loopback Telnet server that sends its banner only once every round
    of offers has been refused, after ``pause`` seconds."""

    def __init__(self, *, pause: float = 0.0, split: bool = False, after_banner=None):
        self.pause = pause
        self.split = split
        self.after_banner = after_banner
        self.connections = 0
        self.heard: list[bytes] = []
        self._server = None
        self.port = 0

    async def __aenter__(self):
        self._server = await asyncio.start_server(self._handle, HOST, 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self._server.close()
        await self._server.wait_closed()

    async def _offer(self, writer, offer: bytes) -> None:
        if self.split:
            writer.write(offer[:1])
            await writer.drain()
            await asyncio.sleep(0.05)
            offer = offer[1:]
        writer.write(offer)
        await writer.drain()

    async def _handle(self, reader, writer):
        self.connections += 1
        heard = bytearray()
        try:
            for offer, owed in ROUNDS:
                await self._offer(writer, offer)
                answer = await asyncio.wait_for(reader.readexactly(len(owed)), 0.5)
                heard += answer
                if answer != owed:
                    return
            await asyncio.sleep(self.pause)
            writer.write(BANNER)
            await writer.drain()
            if self.after_banner is not None:
                await self.after_banner(reader, writer, heard)
            await asyncio.sleep(0.2)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            return
        finally:
            self.heard.append(bytes(heard))
            writer.close()


class TestTheDeclaration:
    def test_a_tcp_probe_reads_telnet(self):
        assert _spec(23, telnet=True, expect="Acme Widget").telnet is True
        assert _spec(23, expect="Acme Widget").telnet is False

    def test_a_udp_probe_cannot_answer_telnet(self):
        block = read_discovery_block({
            "id": "acme_widget",
            "discovery": {"udp_probe": {
                "port": 9000, "send_ascii": "ID?", "expect": "ACME", "telnet": True,
            }},
        })
        assert any("telnet is only valid on a tcp_probe" in e for e in block.errors)

    def test_telnet_must_be_true_or_false(self):
        block = read_discovery_block({
            "id": "acme_widget",
            "discovery": {"tcp_probe": {"port": 23, "expect": "ACME", "telnet": "yes"}},
        })
        assert any("tcp_probe.telnet" in e for e in block.errors)

    def test_a_telnet_probe_needs_a_connection_of_its_own(self):
        assert answered_by_greeting(_spec(23, expect="Acme Widget"))
        assert not answered_by_greeting(_spec(23, telnet=True, expect="Acme Widget"))


class TestTheExchange:
    async def test_a_probe_that_does_not_answer_never_hears_the_banner(self):
        async with _TelnetDevice() as device:
            obs = await observe_tcp_active_probe(
                _spec(device.port, expect="Welcome to the Acme Widget"),
                target=HOST, source_ip="",
            )
        assert not obs.matched and obs.miss == MISS_REPLY
        assert obs.sent == b""
        assert obs.reply == ROUNDS[0][0]

    async def test_refusing_every_offer_brings_the_banner(self):
        async with _TelnetDevice() as device:
            obs = await observe_tcp_active_probe(
                _spec(device.port, telnet=True, expect="Welcome to the Acme Widget"),
                target=HOST, source_ip="",
            )
        assert obs.matched and obs.evidence is not None
        assert obs.sent == ALL_REFUSALS
        assert device.heard == [ALL_REFUSALS]
        # The reply as it arrived; the match and the evidence read what was said.
        assert obs.reply.startswith(ROUNDS[0][0]) and obs.reply.endswith(BANNER)
        assert obs.evidence.data["response"]["text"] == BANNER.decode("latin-1")

    async def test_the_match_reads_what_was_said_without_the_negotiation(self):
        async with _TelnetDevice() as device:
            obs = await observe_tcp_active_probe(
                _spec(device.port, telnet=True, expect_regex=r"^\s*Welcome to the Acme"),
                target=HOST, source_ip="",
            )
        assert obs.matched

    async def test_an_offer_split_across_reads_is_answered(self):
        async with _TelnetDevice(split=True) as device:
            obs = await observe_tcp_active_probe(
                _spec(device.port, telnet=True, expect="Welcome to the Acme Widget"),
                target=HOST, source_ip="",
            )
        assert obs.matched and obs.sent == ALL_REFUSALS

    async def test_negotiation_alone_does_not_start_the_quiet_wait(self, monkeypatch):
        # The banner comes longer after the last refusal than the read waits
        # for a device that has started talking and gone quiet.
        monkeypatch.setattr(probe_runner, "_PROBE_READ_QUIET_SECONDS", 0.2)
        async with _TelnetDevice(pause=0.6) as device:
            obs = await observe_tcp_active_probe(
                _spec(device.port, telnet=True, expect="Welcome to the Acme Widget"),
                target=HOST, source_ip="",
            )
        assert obs.matched

    async def test_the_second_question_is_asked_after_the_banner(self):
        async def answer_the_question(reader, writer, heard):
            question = await asyncio.wait_for(reader.readuntil(b"\n"), 1.0)
            heard += question
            # The device offers once more mid-session before it answers.
            writer.write(b"\xff\xfd\x06")
            await writer.drain()
            heard += await asyncio.wait_for(reader.readexactly(3), 0.5)
            writer.write(b'+OK "value":"0123456"\r\n')
            await writer.drain()

        async with _TelnetDevice(after_banner=answer_the_question) as device:
            obs = await observe_tcp_active_probe(
                _spec(
                    device.port, telnet=True, expect="Welcome to the Acme Widget",
                    then={"send_ascii": "SERIAL?\n", "expect_regex": r'^\+OK "value"'},
                    extract={"serial": {"regex": r'"value":"(\d+)"', "group": 1}},
                ),
                target=HOST, source_ip="",
            )
        assert obs.matched and obs.follow_up_ok is True
        assert device.heard == [ALL_REFUSALS + b"SERIAL?\n" + b"\xff\xfc\x06"]
        assert obs.evidence.data["response"]["extracted"] == {"serial": "0123456"}


class TestOnePortsChecks:
    async def test_the_scan_answers_on_a_connection_of_its_own(self):
        async with _TelnetDevice() as device:
            [obs] = await observe_port_probes(
                HOST, device.port,
                [_spec(device.port, telnet=True, expect="Welcome to the Acme Widget")],
                source_ip="", guard=PortGuard(),
            )
        assert obs.matched and not obs.from_greeting
        # The greeting read answered nothing; the probe's own connection did.
        assert device.heard == [b"", ALL_REFUSALS]


@pytest.mark.parametrize("probe", [
    {"telnet": True, "expect": "Welcome"},
    {"telnet": True},
])
def test_the_scan_describes_a_telnet_probe(probe):
    from openavc.discovery.explain import _declared_probe

    assert "answering Telnet" in _declared_probe(_spec(23, **probe))
