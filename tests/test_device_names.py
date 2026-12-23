"""A device entered by a name: the lookup, and what waits for it.

The lookup is asked off the event loop, for both kinds of address, and what it
finds is what a datagram is sent to and what a connection is bound for. The
names and the devices are invented; the sockets are this computer's loopback.
"""

from __future__ import annotations

import asyncio
import socket

import pytest

from openavc.transport import device_names
from openavc.transport.osc import OSCTransport
from openavc.transport.udp import UDPTransport
from tests.device_name_helpers import NOT_FOUND, names_answer

NAME = "acme-widget.local"


@pytest.fixture(autouse=True)
def _nothing_learned():
    device_names.forget()
    yield
    device_names.forget()


# ---------------------------------------------------------------------------
# What is found
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("held, expected", [
    (["10.20.30.80"], ("10.20.30.80",)),
    (["2001:db8:20::80"], ("2001:db8:20::80",)),
    (["2001:db8:20::80", "10.20.30.80"], ("10.20.30.80", "2001:db8:20::80")),
    # One good only on its own link after one that is not, in each kind.
    (["169.254.7.7", "10.20.30.80"], ("10.20.30.80", "169.254.7.7")),
    (["fe80::80%4", "2001:db8:20::80"], ("2001:db8:20::80", "fe80::80%4")),
    # An IPv4 address answered as an IPv6 one is not an IPv6 address.
    (["::ffff:10.20.30.80", "10.20.30.80"], ("10.20.30.80",)),
    ([], ()),
])
async def test_the_addresses_a_name_has(monkeypatch, held, expected):
    names_answer(monkeypatch, {NAME: held})
    assert device_names.known(NAME) == ()
    assert await device_names.look_up(NAME) == expected
    assert device_names.known(NAME) == expected


@pytest.mark.parametrize("host, name", [
    (NAME, True), ("acme-widget", True), ("localhost", True),
    ("10.20.30.80", False), ("2001:db8::1", False), ("[2001:db8::1]", False),
    ("fe80::1%eth0", False), ("255.255.255.255", False), ("", False), (None, False),
])
def test_what_is_a_name(host, name):
    assert device_names.is_name(host) is name


async def test_a_name_not_found_says_why_in_the_systems_words(monkeypatch):
    names_answer(monkeypatch, {})
    await device_names.look_up(NAME)
    assert NOT_FOUND in str(device_names.failure(NAME))


async def test_text_that_is_no_name_is_not_found(monkeypatch):
    await device_names.look_up("acme..widget")
    assert device_names.known("acme..widget") == ()
    assert "acme..widget" in str(device_names.failure("acme..widget"))


# ---------------------------------------------------------------------------
# How long it takes, and how often it is asked
# ---------------------------------------------------------------------------


async def test_callers_at_once_share_one_lookup_and_its_answer_is_kept(monkeypatch):
    names = names_answer(monkeypatch, {NAME: ["10.20.30.80"]})
    await asyncio.gather(*(device_names.look_up(NAME) for _ in range(5)))
    await device_names.look_up(NAME.upper())
    assert sorted(names.asked) == sorted([(NAME, socket.AF_INET), (NAME, socket.AF_INET6)])


async def test_a_name_is_asked_again_once_its_answer_is_old(monkeypatch):
    names = names_answer(monkeypatch, {NAME: ["10.20.30.80"]})
    monkeypatch.setattr(device_names, "KEPT_FOR", 0.0)
    await device_names.look_up(NAME)
    names.addresses[NAME] = ["10.20.30.81"]
    assert await device_names.look_up(NAME) == ("10.20.30.81",)


async def test_a_name_that_stops_answering_keeps_its_last_address(monkeypatch):
    names = names_answer(monkeypatch, {NAME: ["10.20.30.80"]})
    monkeypatch.setattr(device_names, "KEPT_FOR", 0.0)
    await device_names.look_up(NAME)
    names.addresses.clear()
    assert await device_names.look_up(NAME) == ("10.20.30.80",)


async def test_an_ipv4_answer_does_not_wait_for_an_ipv6_one_that_never_comes(monkeypatch):
    names = names_answer(monkeypatch, {NAME: ["10.20.30.80"]})
    monkeypatch.setattr(device_names, "_LONGEST_WAIT", 60.0)
    release = names.hold(socket.AF_INET6)
    try:
        assert await device_names.look_up(NAME) == ("10.20.30.80",)
        assert names.ended == [(NAME, socket.AF_INET)]
    finally:
        release.set()


async def test_an_answer_later_than_the_wait_is_there_for_the_next_caller(monkeypatch):
    names = names_answer(monkeypatch, {NAME: ["10.20.30.80"]})
    release = names.hold(socket.AF_INET, socket.AF_INET6)
    monkeypatch.setattr(device_names, "_LONGEST_WAIT", 0.02)
    assert await device_names.look_up(NAME) == ()
    assert "got no answer" in str(device_names.failure(NAME))
    release.set()
    monkeypatch.setattr(device_names, "_LONGEST_WAIT", 60.0)
    assert await device_names.look_up(NAME) == ("10.20.30.80",)
    assert len(names.asked) == 2


async def test_only_so_many_names_are_kept(monkeypatch):
    names_answer(monkeypatch, {})
    monkeypatch.setattr(device_names, "_MOST_KEPT", 3)
    for number in range(5):
        await device_names.look_up(f"acme-{number}.local")
    assert list(device_names._names) == ["acme-2.local", "acme-3.local", "acme-4.local"]


# ---------------------------------------------------------------------------
# A datagram device
# ---------------------------------------------------------------------------


class _Device(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.got: list[bytes] = []

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data, addr) -> None:
        self.got.append(data)
        self.transport.sendto(b"ok:" + data, addr)


async def _device_at(ip: str) -> tuple[_Device, int]:
    transport, device = await asyncio.get_running_loop().create_datagram_endpoint(
        _Device, local_addr=(ip, 0),
    )
    return device, transport.get_extra_info("sockname")[1]


def _has_ipv6() -> bool:
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


HERE = [
    "127.0.0.1",
    pytest.param("::1", marks=pytest.mark.skipif(not _has_ipv6(), reason="no IPv6 here")),
]


async def _until(condition) -> None:
    for _ in range(200):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never happened")


@pytest.mark.parametrize("ip", HERE)
async def test_a_udp_device_entered_by_name_answers(monkeypatch, ip):
    device, port = await _device_at(ip)
    names_answer(monkeypatch, {NAME: [ip]})
    udp = UDPTransport(host=NAME, port=port, name="widget")
    try:
        await udp.open()
        assert await udp.send_and_wait(b"hi", timeout=2.0) == b"ok:hi"
        await udp.send(b"again")
        await _until(lambda: device.got == [b"hi", b"again"])
    finally:
        await udp.close()
        device.transport.close()


@pytest.mark.parametrize("ip", HERE)
@pytest.mark.parametrize("listens", [False, True])
async def test_an_osc_device_entered_by_name_is_sent_to(monkeypatch, ip, listens):
    device, port = await _device_at(ip)
    names_answer(monkeypatch, {NAME: [ip]})
    listen_port = 0
    if listens:
        with socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((ip, 0))
            listen_port = s.getsockname()[1]
    osc = OSCTransport(host=NAME, port=port, listen_port=listen_port)
    try:
        await osc.open()
        await osc.send_message("/acme/level")
        await _until(lambda: device.got)
    finally:
        await osc.close()
        device.transport.close()


@pytest.mark.parametrize("ip", HERE)
async def test_a_side_datagram_reaches_a_device_entered_by_name(monkeypatch, ip):
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

    class _Driver(BaseDriver):
        DRIVER_INFO = {"id": "acme_widget", "name": "Acme Widget", "transport": "tcp"}

        async def send_command(self, command, params=None):
            return None

    device, port = await _device_at(ip)
    names_answer(monkeypatch, {NAME: [ip]})
    driver = _Driver("widget1", {"host": NAME, "port": 1}, StateStore(), EventBus())
    try:
        await driver.send_udp(b"hi", port=port)
        await _until(lambda: device.got == [b"hi"])
    finally:
        device.transport.close()


async def test_a_device_whose_name_moved_is_sent_to_where_it_is_now(monkeypatch):
    first, port = await _device_at("127.0.0.1")
    names = names_answer(monkeypatch, {NAME: ["127.0.0.9"]})
    monkeypatch.setattr(device_names, "KEPT_FOR", 0.0)
    udp = UDPTransport(host=NAME, port=port, name="widget")
    try:
        await udp.open()
        names.addresses[NAME] = ["127.0.0.1"]
        await udp.send(b"hi")
        await _until(lambda: first.got == [b"hi"])
    finally:
        await udp.close()
        first.transport.close()


async def test_sends_to_a_name_keep_their_order(monkeypatch):
    device, port = await _device_at("127.0.0.1")
    names = names_answer(monkeypatch, {NAME: ["127.0.0.1"]})
    udp = UDPTransport(host=NAME, port=port, name="widget")
    try:
        await udp.open()
        device_names.forget()
        names.slow[socket.AF_INET] = 0.05
        frames = [bytes([number]) for number in range(20)]
        await asyncio.gather(*(udp.send(frame) for frame in frames))
        await _until(lambda: len(device.got) == 20)
        assert device.got == frames
    finally:
        await udp.close()
        device.transport.close()


async def test_a_name_nothing_answers_does_not_stop_the_server(monkeypatch):
    """The lookup ends only when the rest of the server gets to run."""
    names = names_answer(monkeypatch, {})
    monkeypatch.setattr(device_names, "_LONGEST_WAIT", 60.0)
    udp = UDPTransport(host=NAME, port=9, name="widget")

    async def everything_else(release) -> None:
        await _until(lambda: len(names.asked) == 2)
        release.set()

    try:
        for step in (udp.open, lambda: udp.send(b"hi")):
            device_names.forget()
            names.asked.clear()
            release = names.hold(socket.AF_INET, socket.AF_INET6)
            await asyncio.gather(step(), everything_else(release))
        assert names.ran_out == []
    finally:
        await udp.close()
    # The device card reads the reason from here, as it did.
    assert NOT_FOUND in udp.last_error


async def test_a_socket_of_the_other_kind_says_so(monkeypatch):
    names = names_answer(monkeypatch, {NAME: ["127.0.0.1"]})
    monkeypatch.setattr(device_names, "KEPT_FOR", 0.0)
    udp = UDPTransport(host=NAME, port=9, name="widget")
    try:
        await udp.open()
        names.addresses[NAME] = ["2001:db8:20::80"]
        await udp.send(b"hi")
        assert udp.last_error == f"{NAME} has no IPv4 address"
    finally:
        await udp.close()
