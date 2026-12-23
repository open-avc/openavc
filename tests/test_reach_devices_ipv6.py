"""Reach devices through and a device at an IPv6 address.

With an adapter chosen, a connection to a device at an IPv6 address leaves
from one of that adapter's own IPv6 addresses: a socket for IPv6 cannot leave
from an IPv4 address. An adapter that holds none refuses the connection,
naming the adapter, and never leaves it to the operating system, which would
send it through another one. A device entered by a name that has only an IPv6
address is one of these, once the name is looked up.

The adapters, the devices and their addresses are invented. The tests that
open a socket use this computer's loopback addresses.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import sys
import types

import httpx
import pytest

from openavc import listen, reach_devices
from openavc.core.connection_fault import UNREACHABLE, ConnectionFaultError
from openavc.listen import Adapter
from openavc.system_config import SystemConfig
from openavc.transport import device_names
from openavc.transport.endpoint import (
    control_bind_address,
    http_endpoint,
    learn_name,
    local_address_for,
)
from openavc.transport.udp import UDPTransport
from tests.device_name_helpers import names_answer
from tests.listen_helpers import ETHERNET, WIFI

GLOBAL = "2001:db8:20::5"
SITE = "fd00:20::5"
OWN_LINK = "fe80::a5%eth0"
WIFI_GLOBAL = "2001:db8:99::7"

DUAL = Adapter(
    "Ethernet", ETHERNET.mac, ETHERNET.addresses, True, ipv6=(OWN_LINK, SITE, GLOBAL),
)
LINK_ONLY = Adapter("Ethernet", ETHERNET.mac, ETHERNET.addresses, True, ipv6=(OWN_LINK,))
IPV6_ONLY = Adapter("Ethernet", ETHERNET.mac, (), True, ipv6=(OWN_LINK, GLOBAL))
UNPLUGGED = Adapter("Ethernet", ETHERNET.mac, ETHERNET.addresses, False)
WIFI_DUAL = Adapter("Wi-Fi", WIFI.mac, WIFI.addresses, True, ipv6=(WIFI_GLOBAL,))

CHOSEN = "Ethernet, chosen in Settings > Network > Reach devices through, "
OTHERWISE = "or choose another adapter (or Every connected adapter) there."


def _loopback_ipv6() -> bool:
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as s:
            s.bind(("::1", 0))
        return True
    except OSError:
        return False


needs_ipv6 = pytest.mark.skipif(not _loopback_ipv6(), reason="this computer has no IPv6")


@pytest.fixture
def choose(tmp_path, monkeypatch):
    """Choose ``identity`` in Reach devices through, on a computer with
    ``adapters``. Returns the list each enumeration is noted in."""

    def set_to(identity: dict, adapters: list[Adapter]) -> list[int]:
        path = tmp_path / "system.json"
        path.write_text(json.dumps({"network": {"reach_devices_through": identity}}))
        cfg = SystemConfig()
        cfg._data_dir = tmp_path
        cfg._file_path = path
        cfg.load()
        read: list[int] = []
        monkeypatch.setattr("openavc.system_config.get_system_config", lambda: cfg)
        monkeypatch.setattr(listen, "list_adapters", lambda: read.append(1) or list(adapters))
        reach_devices.forget()
        return read

    return set_to


# ---------------------------------------------------------------------------
# Which address
# ---------------------------------------------------------------------------


class TestTheRule:
    @pytest.mark.parametrize("host, expected", [
        ("2001:db8:20::80", GLOBAL),
        ("[2001:db8:20::80]", GLOBAL),
        ("https://[2001:db8:20::80]:8443/api", GLOBAL),
        ("2001:db8:77::80", GLOBAL),  # another network: the nearest prefix
        ("fd00:20::80", SITE),
        ("fd00:77::80", SITE),
        ("fe80::80%eth0", OWN_LINK),
        ("fe80::80", OWN_LINK),
        ("10.20.30.80", "10.20.30.5"),
        ("acme-widget.local", "10.20.30.5"),  # a name nobody has looked up
        ("::1", None),
        ("[::1]", None),
    ])
    def test_the_adapters_own_address(self, choose, host, expected):
        choose(DUAL.identity(), [WIFI_DUAL, DUAL])
        assert control_bind_address(host) == expected

    def test_every_adapter_binds_nothing(self, choose):
        choose({}, [DUAL, WIFI_DUAL])
        assert control_bind_address("2001:db8:20::80") is None

    def test_an_adapter_with_no_ipv4_address_still_reaches_an_ipv6_device(self, choose):
        choose(IPV6_ONLY.identity(), [IPV6_ONLY, WIFI_DUAL])
        assert control_bind_address("2001:db8:20::80") == GLOBAL
        with pytest.raises(ConnectionFaultError):
            control_bind_address("10.20.30.80")

    def test_one_enumeration_serves_both_kinds_of_address(self, choose):
        read = choose(DUAL.identity(), [DUAL])
        for _ in range(3):
            control_bind_address("2001:db8:20::80")
            control_bind_address("10.20.30.80")
        assert len(read) == 1


class TestAnAddressHeldByTheEnvironment:
    """``OPENAVC_CONTROL_INTERFACE`` names an address, not an adapter."""

    def test_an_ipv4_address_stands_for_the_adapter_that_holds_it(self, choose):
        read = choose({"address": "10.20.30.5"}, [WIFI_DUAL, DUAL])
        for _ in range(3):
            assert control_bind_address("2001:db8:20::80") == GLOBAL
            assert control_bind_address("10.20.30.80") == "10.20.30.5"
        assert len(read) == 1

    def test_an_ipv6_address_is_bound_as_it_is(self, choose):
        choose({"address": "2001:db8:5::5"}, [DUAL])
        assert control_bind_address("2001:db8:20::80") == "2001:db8:5::5"

    def test_an_address_no_adapter_holds_is_refused(self, choose):
        choose({"address": "10.9.9.9"}, [DUAL])
        with pytest.raises(ConnectionFaultError) as refused:
            control_bind_address("2001:db8:20::80")
        assert str(refused.value) == (
            "Can't reach 2001:db8:20::80. The adapter chosen in Settings > Network > Reach "
            f"devices through isn't connected. Connect it, {OTHERWISE}"
        )


# ---------------------------------------------------------------------------
# Refused, never sent through another adapter
# ---------------------------------------------------------------------------


class TestRefused:
    @pytest.mark.parametrize("adapter, why", [
        (ETHERNET, "has no IPv6 address to reach it from. "
                   f"Use the device's IPv4 address if it has one, {OTHERWISE}"),
        (LINK_ONLY, "has only a self-assigned IPv6 address, fe80::a5, so the only IPv6 devices "
                    "it can reach are at fe80:: addresses. "
                    f"Use the device's IPv4 address if it has one, {OTHERWISE}"),
        (UNPLUGGED, f"isn't connected. Connect it, {OTHERWISE}"),
    ])
    def test_the_sentence_names_the_adapter_and_what_to_do(self, choose, adapter, why):
        choose(adapter.identity(), [WIFI_DUAL, adapter])
        with pytest.raises(ConnectionFaultError) as refused:
            control_bind_address("2001:db8:20::80")
        assert refused.value.fault_code == UNREACHABLE
        assert str(refused.value) == f"Can't reach 2001:db8:20::80. {CHOSEN}{why}"

    def test_an_adapter_with_only_an_fe80_address_reaches_an_fe80_device(self, choose):
        choose(LINK_ONLY.identity(), [LINK_ONLY])
        assert control_bind_address("fe80::80%eth0") == OWN_LINK

    async def test_the_connection_test_says_so(self, choose):
        from openavc.core.device_reachability import _open_tcp

        choose(ETHERNET.identity(), [WIFI_DUAL, ETHERNET])
        said = await _open_tcp("2001:db8:20::80", 4352, {})
        assert said.startswith(f"Can't reach 2001:db8:20::80. {CHOSEN}has no IPv6 address")


# ---------------------------------------------------------------------------
# The adapter inventory
# ---------------------------------------------------------------------------


def _enumeration(monkeypatch, by_name: dict[str, list[tuple[int, str]]], zones: dict[str, int]):
    """psutil's addresses by adapter, and the zone numbers ifaddr has."""
    monkeypatch.setattr("openavc.discovery.network_scanner._IS_MACOS", False)
    psutil = types.ModuleType("psutil")
    psutil.AF_LINK = -1
    psutil.net_if_addrs = lambda: {
        name: [types.SimpleNamespace(family=f, address=a, netmask=None) for f, a in rows]
        for name, rows in by_name.items()
    }
    psutil.net_if_stats = lambda: {n: types.SimpleNamespace(isup=True) for n in by_name}
    monkeypatch.setitem(sys.modules, "psutil", psutil)
    ifaddr = types.ModuleType("ifaddr")
    ifaddr.get_adapters = lambda: [types.SimpleNamespace(
        nice_name="Acme Controller",
        ips=[types.SimpleNamespace(ip=(a, 0, z), network_prefix=64) for a, z in zones.items()]
        + [types.SimpleNamespace(ip=a, network_prefix=24)
           for rows in by_name.values() for f, a in rows if f == socket.AF_INET],
    )]
    monkeypatch.setitem(sys.modules, "ifaddr", ifaddr)


class TestTheInventory:
    def test_linux_and_macos_name_the_zone_themselves(self, monkeypatch):
        _enumeration(monkeypatch, {"eth0": [
            (-1, "aa:00:00:00:00:01"), (socket.AF_INET, "10.20.30.5"),
            (socket.AF_INET6, "fe80::a5%eth0"), (socket.AF_INET6, GLOBAL),
        ]}, {"fe80::a5": 2, GLOBAL: 0})
        (eth0,) = listen.list_adapters()
        assert eth0.ipv6 == ("fe80::a5%eth0", GLOBAL)
        assert eth0.ips == ("10.20.30.5",)

    def test_windows_leaves_the_zone_out_and_ifaddr_has_its_number(self, monkeypatch):
        _enumeration(monkeypatch, {"Ethernet": [
            (-1, "AA-00-00-00-00-01"), (socket.AF_INET, "10.20.30.5"),
            (socket.AF_INET6, "FE80::A5"), (socket.AF_INET6, GLOBAL),
        ]}, {"fe80::a5": 12, GLOBAL: 0})
        (ethernet,) = listen.list_adapters()
        assert ethernet.ipv6 == ("fe80::a5%12", GLOBAL)

    def test_an_adapter_with_only_ipv6_addresses_still_lists_as_having_none(self, monkeypatch):
        from openavc.discovery.network_scanner import get_adapter_inventory

        _enumeration(monkeypatch, {"eth0": [
            (-1, "aa:00:00:00:00:01"), (socket.AF_INET6, GLOBAL),
        ]}, {GLOBAL: 0})
        (eth0,) = get_adapter_inventory()
        assert (eth0["has_address"], eth0["addresses"], eth0["ipv6"]) == (False, [], [GLOBAL])

    def test_settings_is_told_nothing_new(self):
        told = reach_devices.resolve(ETHERNET.identity(), [DUAL]).to_dict()
        assert set(told) == {"mode", "adapter", "adapter_name", "address", "connected", "label"}


# ---------------------------------------------------------------------------
# A device entered by a name
# ---------------------------------------------------------------------------

NAME = "acme-widget.local"
SIX = "2001:db8:20::80"
LINK_LOCAL = Adapter(
    "Ethernet", ETHERNET.mac, ETHERNET.addresses, True,
    link_local=(("169.254.7.7", "169.254.0.0/16"),), ipv6=(OWN_LINK, GLOBAL),
)


@pytest.fixture
def _names_forgotten():
    device_names.forget()
    yield
    device_names.forget()


@pytest.mark.usefixtures("_names_forgotten")
class TestADeviceEnteredByAName:
    @pytest.mark.parametrize("adapter, held, expected", [
        (DUAL, [SIX], GLOBAL),
        (DUAL, ["fe80::80%4"], OWN_LINK),
        (DUAL, [SIX, "10.20.30.80"], "10.20.30.5"),  # both kinds: IPv4, as ever
        (IPV6_ONLY, [SIX, "10.20.30.80"], GLOBAL),  # the kind the adapter reaches
        (LINK_LOCAL, ["169.254.20.1"], "169.254.7.7"),
        (DUAL, ["127.0.0.1"], None),  # a name for this computer
        (DUAL, [], "10.20.30.5"),  # not found: as an IPv4 device is
    ])
    async def test_is_bound_for_an_address_its_name_has(
        self, choose, monkeypatch, adapter, held, expected,
    ):
        choose(adapter.identity(), [WIFI_DUAL, adapter])
        names_answer(monkeypatch, {NAME: held})
        for host in (NAME, f"https://{NAME}:8443/api"):
            await learn_name(host)
            assert control_bind_address(host) == expected

    async def test_is_refused_by_the_name_it_was_entered_by(self, choose, monkeypatch):
        choose(ETHERNET.identity(), [ETHERNET, WIFI_DUAL])
        names_answer(monkeypatch, {NAME: [SIX]})
        await learn_name(NAME)
        with pytest.raises(ConnectionFaultError) as refused:
            control_bind_address(NAME)
        assert refused.value.fault_code == UNREACHABLE
        assert str(refused.value).startswith(f"Can't reach {NAME}. ")
        assert "has no IPv6 address to reach it from" in str(refused.value)

    async def test_with_every_adapter_no_name_is_looked_up_for_a_connection(
        self, choose, monkeypatch,
    ):
        choose({}, [DUAL])
        names = names_answer(monkeypatch, {NAME: [SIX]})
        await learn_name(NAME)
        assert names.asked == []
        assert control_bind_address(NAME) is None

    async def test_an_address_or_this_computer_is_never_looked_up(self, choose, monkeypatch):
        choose(DUAL.identity(), [DUAL])
        names = names_answer(monkeypatch, {})
        for host in ("10.20.30.80", SIX, "localhost", "127.0.0.1", "", None):
            await learn_name(host)
        assert names.asked == []


@pytest.fixture
def dialed(monkeypatch, choose, _names_forgotten) -> list:
    """An adapter chosen, and a device whose name has only an IPv6 address.
    Returns where each connection to it was bound; none of them is made."""
    choose(DUAL.identity(), [DUAL, WIFI_DUAL])
    names_answer(monkeypatch, {NAME: [SIX]})
    bound: list = []

    async def open_connection(host, port, *, local_addr=None, **_):
        bound.append((host, local_addr))
        raise ConnectionRefusedError(61, "Connection refused")

    class _Wire(httpx.AsyncBaseTransport):
        def __init__(self, *, local_address=None, **_) -> None:
            self.local_address = local_address

        async def handle_async_request(self, request):
            bound.append((request.url.host, (self.local_address, 0)))
            raise httpx.ConnectError("Connection refused", request=request)

    async def udp_open(_self, allow_broadcast=True, local_addr=None):
        bound.append((NAME, (local_addr, 0)))
        raise OSError("not opened")

    monkeypatch.setattr(asyncio, "open_connection", open_connection)
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", _Wire)
    monkeypatch.setattr(UDPTransport, "open", udp_open)
    return bound


BOUND = [(NAME, (GLOBAL, 0))]


def _driver(transport: str = "tcp"):
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

    class _Driver(BaseDriver):
        DRIVER_INFO = {"id": "acme_widget", "name": "Acme Widget", "transport": transport}

        async def send_command(self, command, params=None):
            return None

    config = {"host": NAME, "port": 9000, "transport": transport}
    return _Driver("widget1", config, StateStore(), EventBus())


@pytest.mark.parametrize("transport", ["tcp", "http", "udp", "osc"])
async def test_a_device_connects_from_an_address_that_reaches_its_name(dialed, transport):
    with contextlib.suppress(Exception):
        await _driver(transport).connect()
    assert set(dialed) == set(BOUND)


async def test_a_side_datagram_leaves_from_an_address_that_reaches_the_name(dialed):
    with contextlib.suppress(OSError):
        await _driver().send_udp(b"hi", port=9001)
    assert dialed == BOUND


async def test_a_drivers_own_check_of_the_port_leaves_from_there_too(dialed):
    assert await _driver()._verify_reachable(NAME, 9000) is False
    assert dialed == BOUND


async def test_the_check_before_a_reconnect_leaves_from_there_too(dialed):
    from openavc.core.device_manager import DeviceManager
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore

    manager = DeviceManager(StateStore(), EventBus())
    assert await manager._probe_failure("widget1", _driver("http")) is not None
    assert dialed == BOUND


async def test_the_search_for_a_web_page_leaves_from_there_too(dialed):
    from openavc.core.web_ui_probe import probe_web_ui

    assert await probe_web_ui(NAME, ((9000, "http"),)) is None
    assert dialed == BOUND


@pytest.mark.parametrize("transport", ["tcp", "http"])
async def test_test_connection_leaves_from_there_too(dialed, transport):
    from openavc.core import device_reachability

    resolved = {"driver": "acme_widget", "config": {
        "host": NAME, "port": 9000, "transport": transport,
    }}
    result = await device_reachability.check_reachability(resolved)
    assert result["success"] is False
    assert dialed == BOUND


@pytest.mark.parametrize("transport", ["tcp", "http", "udp", "osc"])
async def test_the_builders_raw_probe_leaves_from_there_too(dialed, transport):
    from openavc.api.routes import driver_test

    body = driver_test.TestCommandRequest(
        host=NAME, port=9000, transport=transport, command_string="/level", timeout=1.0,
    )
    with contextlib.suppress(Exception):
        await driver_test._test_raw(body)
    assert dialed == BOUND


async def test_a_drivers_own_client_leaves_from_there_too(dialed):
    from openavc.transport.http_client import ReachDevicesTransport

    async with httpx.AsyncClient(transport=ReachDevicesTransport()) as client:
        with pytest.raises(httpx.ConnectError):
            await client.get(f"http://{NAME}:9000/")
    assert dialed == BOUND


@pytest.mark.parametrize("bind, held, expected", [
    ("10.20.30.5", [SIX, "10.20.30.80"], "10.20.30.80"),
    (GLOBAL, [SIX, "10.20.30.80"], SIX),
    (None, [SIX, "10.20.30.80"], "10.20.30.80"),
    (None, [SIX], SIX),
])
async def test_a_datagram_check_is_of_the_address_the_device_is_sent_to(
    monkeypatch, _names_forgotten, bind, held, expected,
):
    """Not whichever of the name's addresses the system lists first."""
    from openavc.core import device_reachability

    names_answer(monkeypatch, {NAME: held})
    monkeypatch.setattr(device_reachability, "control_bind_address", lambda _host: bind)
    pointed: list = []

    class _Socket:
        def __init__(self, family, *_):
            self.family = family

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def bind(self, address):
            assert (":" in address[0]) == (self.family == socket.AF_INET6)

        def connect(self, address):
            pointed.append(address[0])

    monkeypatch.setattr(device_reachability.socket, "socket", _Socket)
    assert await device_reachability._point_datagram_socket(NAME, 9000, {}) is None
    assert pointed == [expected]


# ---------------------------------------------------------------------------
# A plugin's tests
# ---------------------------------------------------------------------------


def test_a_plugins_test_harness_answers_by_the_same_rule():
    assert local_address_for("2001:db8:20::80", "10.20.30.5", "", [GLOBAL]) == GLOBAL
    assert local_address_for("2001:db8:20::80", "") is None
    with pytest.raises(ConnectionFaultError, match="has no IPv6 address to reach it from"):
        local_address_for("2001:db8:20::80", "10.20.30.5")


# ---------------------------------------------------------------------------
# Real sockets
# ---------------------------------------------------------------------------


class _Udp6(asyncio.DatagramProtocol):
    """A UDP device at an IPv6 address that answers what it is sent."""

    def __init__(self) -> None:
        self.peers: list[str] = []

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data, addr) -> None:
        self.peers.append(addr[0])
        self.transport.sendto(b"ok:" + data, addr)


def _zoned_loopback() -> str:
    """This computer's own fe80:: loopback address with its zone (macOS has
    one), or "" where loopback has none."""
    import psutil

    for name, rows in psutil.net_if_addrs().items():
        for row in rows:
            if row.family == socket.AF_INET6 and row.address.startswith("fe80::1%lo"):
                return row.address
    return ""


@needs_ipv6
@pytest.mark.parametrize("local", [None, "::1"])
async def test_a_udp_device_at_an_ipv6_address_answers(local):
    """With and without an adapter chosen."""
    loop = asyncio.get_running_loop()
    transport, device = await loop.create_datagram_endpoint(_Udp6, local_addr=("::1", 0))
    udp = UDPTransport(host="::1", port=transport.get_extra_info("sockname")[1], name="widget")
    try:
        await udp.open(local_addr=local)
        assert await udp.send_and_wait(b"hi", timeout=2.0) == b"ok:hi"
        assert device.peers == ["::1"]
    finally:
        await udp.close()
        transport.close()


@pytest.mark.skipif(not _zoned_loopback(), reason="loopback has no fe80:: address here")
async def test_a_udp_device_at_an_fe80_address_answers():
    """The zone is kept for the bind and the send, and the answer, which
    comes without one, is still known to be the device's."""
    host = _zoned_loopback()
    loop = asyncio.get_running_loop()
    transport, _device = await loop.create_datagram_endpoint(_Udp6, local_addr=(host, 0))
    udp = UDPTransport(host=host, port=transport.get_extra_info("sockname")[1], name="widget")
    try:
        await udp.open(local_addr=host)
        assert await udp.send_and_wait(b"hi", timeout=2.0) == b"ok:hi"
    finally:
        await udp.close()
        transport.close()


@needs_ipv6
@pytest.mark.parametrize("listen_port", [0, 1])
async def test_an_osc_device_at_an_ipv6_address_answers(listen_port):
    from openavc.transport.osc import OSCTransport

    if listen_port:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.bind(("::1", 0))
            listen_port = s.getsockname()[1]
    loop = asyncio.get_running_loop()
    transport, device = await loop.create_datagram_endpoint(_Udp6, local_addr=("::1", 0))
    osc = OSCTransport(
        host="::1", port=transport.get_extra_info("sockname")[1], listen_port=listen_port,
    )
    try:
        await osc.open()
        await osc.send_message("/acme/level")
        for _ in range(100):
            if device.peers:
                break
            await asyncio.sleep(0.01)
        assert device.peers == ["::1"]
    finally:
        await osc.close()
        transport.close()


@needs_ipv6
async def test_a_side_datagram_reaches_an_ipv6_address():
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

    class _Driver(BaseDriver):
        DRIVER_INFO = {"id": "acme_widget", "name": "Acme Widget", "transport": "tcp"}

        async def send_command(self, command, params=None):
            return None

    loop = asyncio.get_running_loop()
    transport, device = await loop.create_datagram_endpoint(_Udp6, local_addr=("::1", 0))
    driver = _Driver("widget1", {"host": "::1", "port": 1}, StateStore(), EventBus())
    try:
        await driver.send_udp(b"hi", port=transport.get_extra_info("sockname")[1])
        for _ in range(100):
            if device.peers:
                break
            await asyncio.sleep(0.01)
        assert device.peers == ["::1"]
    finally:
        transport.close()


@pytest.mark.skipif(not _zoned_loopback(), reason="loopback has no fe80:: address here")
async def test_the_connection_test_points_a_datagram_socket_at_an_fe80_device(monkeypatch):
    from openavc.core import device_reachability

    host = _zoned_loopback()
    monkeypatch.setattr(device_reachability, "control_bind_address", lambda _host: host)
    assert await device_reachability._point_datagram_socket(host, 9000, {}) is None


@pytest.mark.skipif(not _zoned_loopback(), reason="loopback has no fe80:: address here")
async def test_an_http_device_at_an_fe80_address_answers():
    """The address the HTTP transport is built with is one its client can
    dial: the zone's percent sign as it is, not as a browser's URL has it."""
    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    host = _zoned_loopback()
    server = await asyncio.start_server(answer, "::", 0, family=socket.AF_INET6)
    try:
        port = server.sockets[0].getsockname()[1]
        base_url = http_endpoint(host, {"port": port}).base_url
        for local in (None, host):
            wire = httpx.AsyncHTTPTransport(local_address=local)
            async with httpx.AsyncClient(base_url=base_url, transport=wire, timeout=3) as client:
                assert (await client.get("/")).text == "ok"
    finally:
        server.close()
