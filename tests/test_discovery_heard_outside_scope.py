"""A device heard outside a scan's subnets is listed, and no phase contacts it.

The mDNS, SSDP and AMX DDP listeners hear devices anywhere on the attached
networks. A scan lists those from what they announced, but sends nothing to
one outside the subnets it covers: no ping, no NetBIOS query, no port scan or
banner read, no SNMP query, no UPnP description fetch, no driver probe, and
no companion is told to connect to it. Without that, a scan aimed at one
subnet would probe every device that announced itself while it listened,
and a device that serves one control connection at a time would lose its
controller's.

Each test runs a whole scan, started at the engine's door on this
computer's own subnets, with every call that puts a packet on the network
faked and recorded by what sent it. The computer is on 10.1.0.0/16, larger
than the Max subnet size limit and so skipped, and on 10.77.0.0/24. A
listener hears a device on each, plus one on a network the computer is not
on. The hosts the scan does reach (one that answers the sweep, one only the
ARP table names, the device heard inside) are each contacted, so a recorder
that saw nothing proves nothing. Invented addresses and devices only.
"""

from __future__ import annotations

from collections import defaultdict
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import urlsplit

import pytest

from openavc.discovery import icmp
from openavc.discovery.amx_ddp_scanner import AMXDDPScanner
from openavc.discovery.engine import DiscoveryEngine
from openavc.discovery.mdns_scanner import MDNSResult, MDNSScanner
from openavc.discovery.ssdp_scanner import SSDPScanner

TOO_LARGE = (
    "10.1.0.0/16 is larger than the limit (/20) and was not scanned. "
    "Enter a smaller range, or raise the limit in Discovery Settings."
)

SWEPT = "10.77.0.5"        # answers the sweep, port 4321 open
ARP_ONLY = "10.77.0.30"    # the ARP table names it; the sweep missed it
HEARD_INSIDE = "10.77.0.20"
ON_SKIPPED = "10.1.4.20"   # on the subnet too large to sweep
ELSEWHERE = "198.51.100.7"  # on a network this computer is not on
HEARD = (HEARD_INSIDE, ON_SKIPPED, ELSEWHERE)
OUTSIDE = (ON_SKIPPED, ELSEWHERE)
PROBE_PORT = 4321

ACME_WIDGET = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "audio",
    "transport": "tcp",
    "discovery": {
        "tcp_probe": {"port": PROBE_PORT, "send_ascii": "id\r\n", "expect": "Acme"},
        "udp_probe": {"port": 6000, "send_ascii": "who?", "expect": "Acme"},
    },
}


def _ssdp_notify(ip: str) -> bytes:
    return (
        "NOTIFY * HTTP/1.1\r\n"
        "HOST: 239.255.255.250:1900\r\n"
        "NT: urn:schemas-acme-com:device:Widget:1\r\n"
        "NTS: ssdp:alive\r\n"
        "USN: uuid:acme-widget::urn:schemas-acme-com:device:Widget:1\r\n"
        f"LOCATION: http://{ip}:49152/description.xml\r\n"
        "\r\n"
    ).encode()


def _amx_beacon() -> bytes:
    return b"AMXB<-UUID=000001><-SDKClass=Widget><-Make=Acme><-Model=Widget 10>"


class _Wire:
    """Every address a scan sent to, by what sent it."""

    def __init__(self) -> None:
        self.sent: dict[str, set[str]] = defaultdict(set)
        self.swept: list[list[str]] = []
        self.udp_targets: list[list[str]] = []
        self.udp_keeps: dict[str, bool] = {}

    def contacted(self) -> dict[str, set[str]]:
        return {what: ips for what, ips in self.sent.items() if ips}

    def addresses(self) -> set[str]:
        return set().union(*self.sent.values(), *self.udp_targets)

    # --- the calls that put a packet on the network ---

    async def ping_sweep(self, subnets, **kwargs):
        self.swept.append(list(subnets))
        kwargs["stats"].method = icmp.METHOD_DGRAM
        if not subnets:
            return []
        await kwargs["on_found"](SWEPT)
        return [SWEPT]

    async def harvest_arp_table(self):
        # The exchange with each device heard put it in the computer's cache.
        return {ip: "02:ac:3e:00:00:01" for ip in (SWEPT, ARP_ONLY, ON_SKIPPED, ELSEWHERE)}

    async def ping_host(self, ip, **kwargs):
        self.sent["ping"].add(ip)
        return icmp.RESULT_TIMEOUT

    async def netbios_sweep(self, ips, **kwargs):
        self.sent["netbios"].update(ips)
        return {}

    async def scan_host_ports(self, ip, ports, **kwargs):
        self.sent["port scan"].add(ip)
        return [PROBE_PORT] if ip == SWEPT else []

    async def grab_banners(self, ip, ports, **kwargs):
        self.sent["banner"].add(ip)
        return {}

    async def scan_devices(self, ips, **kwargs):
        self.sent["snmp"].update(ips)
        return {}

    async def http_get(self, url, **kwargs):
        self.sent["description"].add(urlsplit(url).hostname)
        return None

    async def observe_port_probes(self, host, port, specs, **kwargs):
        self.sent["tcp probe"].add(host)
        return []

    async def run_udp_probe(self, spec, *, targets, accept_from, **kwargs):
        self.udp_targets.append(list(targets))
        self.udp_keeps.update({ip: accept_from(ip) for ip in HEARD})
        return {}

    async def companion(self, ctx):
        for hosts in ctx.hosts_by_open_port.values():
            self.sent["companion"].update(hosts)


def _hearing(listener: str):
    """The fake receive loop for each listener: the one named hears every
    device in ``HEARD`` through its own parser; the others hear nothing."""

    async def mdns(scanner: MDNSScanner, duration: float) -> None:
        if listener == "mdns":
            for ip in HEARD:
                scanner._results[ip] = MDNSResult(
                    ip=ip, service_type="_acme._tcp.local.",
                    instance_name="Acme Widget", port=PROBE_PORT,
                )

    async def ssdp(scanner: SSDPScanner, timeout: float) -> None:
        if listener == "ssdp":
            for ip in HEARD:
                scanner._process_response(_ssdp_notify(ip), ip)

    async def amx(scanner: AMXDDPScanner, duration: float) -> None:
        if listener == "amx":
            for ip in HEARD:
                scanner._handle_datagram(_amx_beacon(), ip)

    return mdns, ssdp, amx


@pytest.fixture
def scan(monkeypatch):
    """Run one scan of this computer's ``detected`` subnets, the named
    listener hearing every device in ``HEARD``; returns the engine and what
    went on the wire."""

    async def run(listener: str, detected: list[str]) -> tuple[DiscoveryEngine, _Wire]:
        wire = _Wire()
        engine = DiscoveryEngine()
        engine.load_driver_hints_from_registry([ACME_WIDGET])
        engine._discovery_companions = {"acme_widget": wire.companion}
        monkeypatch.setattr(engine, "_get_control_interface", lambda: "")
        monkeypatch.setattr(engine.community_index, "get_drivers", AsyncMock(return_value=[]))
        monkeypatch.setattr(
            "openavc.discovery.engine.get_local_subnets",
            lambda interface_ip=None: list(detected),
        )
        _fake_the_wire(monkeypatch, wire)
        _fake_the_listeners(monkeypatch, listener)

        await engine.start_scan()
        await engine._scan_task
        return engine, wire

    return run


def _fake_the_wire(monkeypatch, wire: _Wire) -> None:
    snmp = MagicMock(results={})
    snmp.scan_devices = wire.scan_devices
    for target, fake in {
        "openavc.discovery.sweep_phase.ping_sweep": wire.ping_sweep,
        "openavc.discovery.arp_phase.harvest_arp_table": wire.harvest_arp_table,
        "openavc.discovery.icmp.ping_host": wire.ping_host,
        "openavc.discovery.arp_phase.netbios_sweep": wire.netbios_sweep,
        "openavc.discovery.arp_phase._resolve_hostnames": AsyncMock(return_value={}),
        "openavc.discovery.port_phase.scan_host_ports": wire.scan_host_ports,
        "openavc.discovery.port_phase.grab_banners": wire.grab_banners,
        "openavc.discovery.passive_phase.SNMPScanner": MagicMock(return_value=snmp),
        "openavc.discovery.ssdp_scanner._http_get": wire.http_get,
        "openavc.discovery.probe_phase.observe_port_probes": wire.observe_port_probes,
        "openavc.discovery.probe_phase.run_udp_broadcast_probe": wire.run_udp_probe,
    }.items():
        monkeypatch.setattr(target, fake)


def _fake_the_listeners(monkeypatch, listener: str) -> None:
    """Each listener runs as it does in a scan, its sockets faked, its
    multicast queries unsent, and its receive loop given what it hears."""
    mdns, ssdp, amx = _hearing(listener)
    monkeypatch.setattr(
        "openavc.discovery.mdns_scanner._create_mdns_socket",
        lambda control_ip="": (MagicMock(), []),
    )
    monkeypatch.setattr(MDNSScanner, "_send_queries", AsyncMock())
    monkeypatch.setattr(MDNSScanner, "_listen", mdns)
    monkeypatch.setattr(
        "openavc.discovery.ssdp_scanner._create_search_socket", lambda control_ip="": MagicMock(),
    )
    monkeypatch.setattr(
        "openavc.discovery.ssdp_scanner._create_ssdp_socket", lambda control_ip="": MagicMock(),
    )
    monkeypatch.setattr("openavc.discovery.ssdp_scanner.get_interface_ips", lambda: [])
    monkeypatch.setattr(SSDPScanner, "_send_searches", AsyncMock())
    monkeypatch.setattr(SSDPScanner, "_listen", ssdp)
    monkeypatch.setattr(
        "openavc.discovery.amx_ddp_scanner._create_ddp_socket", lambda control_ip="": MagicMock(),
    )
    monkeypatch.setattr(AMXDDPScanner, "_listen", amx)


LISTENERS = ["mdns", "ssdp", "amx"]


@pytest.mark.parametrize("listener", LISTENERS)
async def test_a_device_heard_outside_the_scan_is_listed_and_contacted_by_no_phase(
    scan, listener,
):
    engine, wire = await scan(listener, ["10.1.0.0/16", "10.77.0.0/24"])

    # Only mDNS gives a heard device a port (its service's), and so a TCP
    # probe and a companion to run on it.
    by_port = {SWEPT, HEARD_INSIDE} if listener == "mdns" else {SWEPT}
    assert wire.contacted() == {
        "ping": {ARP_ONLY},
        "netbios": {SWEPT, ARP_ONLY},
        "port scan": {SWEPT, ARP_ONLY, HEARD_INSIDE},
        "banner": {SWEPT},
        "snmp": {SWEPT, ARP_ONLY},
        **({"description": {HEARD_INSIDE}} if listener == "ssdp" else {}),
        "tcp probe": by_port,
        "companion": by_port,
    }
    assert wire.swept == [["10.77.0.0/24"]]
    assert wire.udp_targets == [["10.77.0.255"]]
    assert wire.udp_keeps == {HEARD_INSIDE: True, ON_SKIPPED: False, ELSEWHERE: False}

    listed = {device.ip for device in engine.outcome().devices}
    assert set(HEARD) <= listed
    assert engine.scan_status.warnings == [TOO_LARGE]


@pytest.mark.parametrize("listener", LISTENERS)
async def test_a_scan_whose_only_subnet_is_too_large_lists_what_it_hears_and_contacts_no_one(
    scan, listener,
):
    engine, wire = await scan(listener, ["10.1.0.0/16"])

    assert wire.addresses() == set()
    assert wire.swept in ([], [[]])
    assert {device.ip for device in engine.outcome().devices} == set(HEARD)
    assert engine.outcome().status == "complete"
    assert engine.scan_status.warnings == [TOO_LARGE]
