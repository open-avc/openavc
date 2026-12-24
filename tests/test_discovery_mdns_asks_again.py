"""A listener asks for its service types more than once: a multicast question,
or its answer, is lost now and then with nothing to say so."""

from __future__ import annotations

import asyncio
import socket
import struct

import pytest

from openavc.discovery import mdns_scanner
from openavc.discovery.mdns_scanner import (
    DNS_SD_META_QUERY, DNS_TYPE_PTR, MDNSScanner, decode_dns_name, encode_dns_name,
)

WIDGET = "_acmewidget._tcp.local."
CONFIG = "_acmecfg._tcp.local."
LISTED = "_acmeother._udp.local."


def _answer(service_type: str, target: str) -> bytes:
    rdata = encode_dns_name(target)
    return (struct.pack("!HHHHHH", 0, 0x8400, 0, 1, 0, 0) + encode_dns_name(service_type)
            + struct.pack("!HHIH", DNS_TYPE_PTR, 1, 120, len(rdata)) + rdata)


class Network:
    """The scanner's socket on loopback, and a device that hears each
    question the scanner sends unless ``lost`` says it did not."""

    def __init__(self, monkeypatch, lost=lambda service_type, nth: False, answers=None):
        self.asked: list[str] = []
        self.sending = 0
        self.overlapped = False
        self.answers = answers or {}
        self._lost = lost
        self._device = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        monkeypatch.setattr(mdns_scanner, "_create_mdns_socket", self._open)
        monkeypatch.setattr(mdns_scanner, "send_per_interface", self._hear)
        monkeypatch.setattr(mdns_scanner, "REASK_GAPS", (0.1, 0.1))
        monkeypatch.setattr(mdns_scanner, "QUESTION_SPACING", 0.005)
        monkeypatch.setattr(mdns_scanner, "QUEUE_CHECK_SECONDS", 0.02)

    def _open(self, control_ip=""):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        self._to = sock.getsockname()
        return sock, ["127.0.0.1"]

    def _hear(self, _sock, packet, _dest, _interfaces):
        self.sending += 1
        self.overlapped |= self.sending > 1
        service_type = decode_dns_name(packet, 12)[0] + "."
        self.asked.append(service_type)
        if not self._lost(service_type, self.asked.count(service_type)):
            target = self.answers.get(service_type, f"Acme Widget.{service_type}")
            if target:
                self._device.sendto(_answer(service_type, target), self._to)
        self.sending -= 1
        return 1

    def close(self):
        self._device.close()


@pytest.fixture
def network(monkeypatch):
    made: list[Network] = []

    def make(**kwargs) -> Network:
        made.append(Network(monkeypatch, **kwargs))
        return made[-1]

    yield make
    for one in made:
        one.close()


async def _heard(scanner: MDNSScanner, duration: float = 0.5) -> list[str]:
    results = await scanner.start(duration=duration)
    return sorted(svc.service_type + "." for r in results.values() for svc in r.service_list())


async def test_a_service_whose_first_question_was_lost_is_found(network):
    net = network(lost=lambda service_type, nth: service_type == CONFIG and nth == 1)
    assert await _heard(MDNSScanner(service_types=[WIDGET, CONFIG])) == sorted([WIDGET, CONFIG])
    assert net.asked.count(CONFIG) == 3


async def test_a_type_a_device_lists_is_asked_for_again_too(network):
    net = network(
        answers={DNS_SD_META_QUERY: LISTED},
        lost=lambda service_type, nth: service_type == LISTED and nth == 1,
    )
    found = await _heard(MDNSScanner(service_types=[WIDGET], query_enumerated_types=True))
    assert found == sorted([WIDGET, LISTED])
    # One sender: the socket is pinned to one interface at a time.
    assert not net.overlapped


async def test_an_answer_is_read_while_the_questions_are_still_going_out(network, monkeypatch):
    network()
    monkeypatch.setattr(mdns_scanner, "QUESTION_SPACING", 0.15)
    scanner = MDNSScanner(service_types=[WIDGET, CONFIG])
    task = asyncio.create_task(scanner.start(duration=5.0))
    try:
        await asyncio.sleep(0.1)
        assert [svc.service_type for r in scanner.results.values() for svc in r.service_list()] == [WIDGET[:-1]]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def test_the_asking_stops_with_the_listening(network):
    net = network()
    await MDNSScanner(service_types=[WIDGET]).start(duration=0.05)
    asked = len(net.asked)
    await asyncio.sleep(0.3)
    assert len(net.asked) == asked


def test_no_repeat_falls_within_the_second_a_device_stays_quiet():
    first, *rest = mdns_scanner.REASK_GAPS
    assert first > 1.2
    assert all(later >= 2 * before for before, later in zip(mdns_scanner.REASK_GAPS, rest))
