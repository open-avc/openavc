"""The network check against loopback fakes.

Real servers on 127.0.0.1 (a telnet-style banner port, a web server that asks
for a password, a TLS server with a self-signed certificate, the SNMP
simulator) and real mDNS, SSDP and AMX DDP packets fed through the real
listeners' parsers. The device is invented (Acme Widget 3000); the catalog is
a fake index.json with two invented drivers, served through the real catalog
cache.

The listeners are handed in rather than started: joining multicast groups
and binding 5353/1900/9131 is not something every test machine allows, and
what matters here is what the check does with what they heard.
"""

from __future__ import annotations

import asyncio
import json
import socket
import ssl
import struct

import pytest

from openavc.audit import footprint as fpmod
from openavc.audit.footprint import ACTIVITIES, DONE, SKIPPED, NetworkCheck
from openavc.discovery import community_index as ci
from openavc.discovery import snmp_scanner
from openavc.discovery.amx_ddp_scanner import AMXDDPScanner
from openavc.discovery.engine import DiscoveryEngine
from openavc.discovery.explain import evaluate_driver_signals
from openavc.discovery.mdns_scanner import (
    DNS_SD_META_QUERY,
    DNS_TYPE_A,
    DNS_TYPE_PTR,
    DNS_TYPE_SRV,
    DNS_TYPE_TXT,
    MDNSScanner,
    encode_dns_name,
)
from openavc.discovery.port_scanner import PORT_OPEN, PORT_REFUSED
from openavc.discovery.ssdp_scanner import SSDPScanner
from openavc.simulator.self_signed_tls import _generate_self_signed, remove_cert_files
from openavc.simulator.snmp_simulator import SNMPSimulator
from tests.helpers import refusing_tcp_port

HOST = "127.0.0.1"

# Every test brings up its own bench on free ports, and most wait out real
# timeouts: a parallel run spreads them (tests/conftest.py).
XDIST_SPREAD = True
VENDOR_TYPE = "_acmewidget._tcp.local."
URN = "urn:acme-com:device:Widget:1"
BANNER = b"\xff\xfb\x01\xff\xfb\x03ACME-WIDGET 3000 v1.2\r\nlogin: "
DESCRIPTION = (
    '<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device>'
    f"<deviceType>{URN}</deviceType><friendlyName>Lobby Widget</friendlyName>"
    "<manufacturer>Acme</manufacturer><modelName>Widget 3000</modelName>"
    "<modelNumber>WebRemote1.0</modelNumber>"
    "<serialNumber>AW3-0042</serialNumber></device></root>"
)


# ---------------------------------------------------------------------------
# Loopback servers
# ---------------------------------------------------------------------------


async def _serve(handler, ssl_ctx=None):
    server = await asyncio.start_server(handler, HOST, 0, ssl=ssl_ctx)
    return server, server.sockets[0].getsockname()[1]


async def _banner(reader, writer):
    writer.write(BANNER)
    await writer.drain()
    try:
        await reader.read(1024)
    except (ConnectionError, OSError):
        pass
    writer.close()


async def _web(reader, writer):
    try:
        request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
        writer.close()
        return
    if b"GET /desc.xml" in request:
        body = DESCRIPTION.encode()
        writer.write(b"HTTP/1.0 200 OK\r\nContent-Type: text/xml\r\n\r\n" + body)
    else:
        writer.write(
            b"HTTP/1.0 401 Unauthorized\r\nServer: AcmeHTTP/2\r\n"
            b'WWW-Authenticate: Basic realm="Widget 3000"\r\n'
            b"Content-Type: text/html; charset=utf-8\r\n\r\n"
            b"<html><head><title>Widget 3000\n Login</title></head></html>"
        )
    await writer.drain()
    writer.close()


async def _secure(reader, writer):
    try:
        await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
    except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ssl.SSLError):
        writer.close()
        return
    writer.write(
        b"HTTP/1.0 200 OK\r\nContent-Type: text/html\r\n\r\n"
        b"<title>Secure Widget</title>"
    )
    await writer.drain()
    writer.close()


class WidgetAgent(SNMPSimulator):
    SIMULATOR_INFO = {
        "driver_id": "acme_widget", "name": "Acme Widget", "category": "utility",
        "transport": "snmp",
    }
    READ_COMMUNITY = "widgets"
    OIDS = {
        "1.3.6.1.2.1.1.1.0": ("string", "Acme Widget 3000"),
        "1.3.6.1.2.1.1.2.0": ("oid", "1.3.6.1.4.1.99999.1"),
        "1.3.6.1.2.1.1.5.0": ("string", "widget-3000"),
        "1.3.6.1.2.1.1.3.0": ("timeticks", 12345),
    }


@pytest.fixture
async def bench(monkeypatch):
    """Every server up, plus a port that refuses."""
    banner, banner_port = await _serve(_banner)
    web, web_port = await _serve(_web)
    cert, key = _generate_self_signed()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=cert, keyfile=key)
    secure, secure_port = await _serve(_secure, ctx)
    agent = WidgetAgent("widget-snmp")
    await agent.start(0)
    monkeypatch.setattr(
        snmp_scanner, "SNMP_PORT", agent._udp_transport.get_extra_info("sockname")[1],
    )
    with refusing_tcp_port() as closed_port:
        try:
            yield {
                "banner": banner_port, "web": web_port, "secure": secure_port,
                "closed": closed_port,
            }
        finally:
            for server in (banner, web, secure):
                server.close()
                await server.wait_closed()
            await agent.stop()
            remove_cert_files((cert, key))


# ---------------------------------------------------------------------------
# The catalog and the listeners
# ---------------------------------------------------------------------------


def _entry(driver_id, name, discovery):
    return {
        "id": driver_id, "name": name, "manufacturer": "Acme", "category": "utility",
        "transport": "tcp", "version": "1.0.0", "discovery": discovery,
    }


def _catalog(bench) -> bytes:
    return json.dumps({"drivers": [
        _entry("acme_widget", "Acme Widget", {
            "mdns": VENDOR_TYPE,
            "tcp_probe": {"port": bench["banner"], "expect_regex": "ACME-WIDGET"},
        }),
        _entry("acme_gadget", "Acme Gadget", {
            "tcp_probe": {"port": bench["web"], "send_ascii": "HELLO\r\n", "expect_regex": "GADGET"},
            "snmp_pen": 99999,
            "manufacturer_alias": ["acmehttp"],
        }),
    ]}).encode()


def _engine_reading(monkeypatch, raw: bytes) -> DiscoveryEngine:
    """A discovery engine whose catalog is ``raw``."""
    async def fetch(_path):
        return raw, ""

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", fetch)
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([])
    return engine


@pytest.fixture
def discovery(monkeypatch, bench):
    return _engine_reading(monkeypatch, _catalog(bench))


def _rr(name, rtype, rdata):
    return encode_dns_name(name) + struct.pack("!HHIH", rtype, 1, 120, len(rdata)) + rdata


def _response(*records):
    return struct.pack("!HHHHHH", 0, 0x8400, 0, len(records), 0, 0) + b"".join(records)


def _mdns_packet(ip: str, service_type: str, instance: str, port: int, *txt: str) -> bytes:
    full = f"{instance}.{service_type}"
    txt_raw = b"".join(bytes([len(t)]) + t.encode() for t in txt)
    return _response(
        _rr(service_type, DNS_TYPE_PTR, encode_dns_name(full)),
        _rr(full, DNS_TYPE_SRV, struct.pack("!HHH", 0, 0, port) + encode_dns_name("widget.local.")),
        _rr(full, DNS_TYPE_TXT, txt_raw),
        _rr("widget.local.", DNS_TYPE_A, socket.inet_aton(ip)),
    )


def _heard_listeners(bench, *, device_heard: bool = True):
    mdns = MDNSScanner(query_enumerated_types=True, enumerated_from=[HOST])
    ssdp = SSDPScanner(capture=True)
    amx = AMXDDPScanner()
    # Someone else on the network, so the listeners provably worked.
    mdns._process_response(_mdns_packet("10.77.0.10", "_http._tcp.local.", "Printer", 80), "10.77.0.10")
    if device_heard:
        mdns._process_response(
            _mdns_packet(HOST, VENDOR_TYPE, "Widget 3000", bench["banner"], "md=Widget 3000", "fw"),
            HOST,
        )
        mdns._process_response(
            _response(_rr(DNS_SD_META_QUERY, DNS_TYPE_PTR, encode_dns_name(VENDOR_TYPE))), HOST,
        )
        ssdp._process_response((
            "HTTP/1.1 200 OK\r\n"
            f"LOCATION: http://{HOST}:{bench['web']}/desc.xml\r\n"
            "SERVER: AcmeOS/1.0 UPnP/1.0 Widget/3000\r\n"
            f"ST: {URN}\r\n"
            f"USN: uuid:aw3-0042::{URN}\r\n\r\n"
        ).encode(), HOST)
        amx._handle_datagram(
            b"AMXB<-UUID=AW3-0042><-SDKClass=Utility><-Make=Acme><-Model=Widget3000>"
            b"<-Revision=1.2>",
            HOST,
        )
    return mdns, ssdp, amx


def _check(discovery, bench, **kwargs):
    progress: list = []
    defaults = dict(
        port_list=[bench["banner"], bench["web"], bench["secure"], bench["closed"]],
        web_ports={bench["web"]: "http", bench["secure"]: "https"},
        listeners=_heard_listeners(bench),
        listen_seconds=0.2,
        greeting_seconds=0.6,
        port_pacing_ms=1.0,
        snmp_communities=["widgets"],
        on_progress=lambda act: progress.append((act.key, act.status)),
        source_ip="",
    )
    defaults.update(kwargs)
    check = NetworkCheck(discovery, HOST, HOST, **defaults)
    return check, progress


# ---------------------------------------------------------------------------
# The whole check
# ---------------------------------------------------------------------------


async def test_the_check_records_everything_the_device_says(discovery, bench):
    check, progress = _check(discovery, bench)
    fp = await check.run()

    # Ports: refused kept apart from open.
    assert fp.port_states[bench["banner"]] == PORT_OPEN
    assert fp.port_states[bench["closed"]] == PORT_REFUSED

    # What each port says, every byte (the telnet negotiation included).
    greeting = fp.greetings[bench["banner"]]
    assert greeting.data.startswith(b"\xff\xfb\x01")
    assert b"ACME-WIDGET 3000" in greeting.data
    assert fp.greetings[bench["web"]].data == b""

    # The web page: status, realm, title (whitespace collapsed).
    page = fp.web[bench["web"]]
    assert page.status == 401
    assert 'realm="Widget 3000"' in page.header("www-authenticate")
    assert page.title() == "Widget 3000 Login"
    # The TLS page and its certificate.
    secure = fp.web[bench["secure"]]
    assert secure.title() == "Secure Widget"
    cert = fp.certificates[bench["secure"]]
    assert cert["subject"] == "CN=openavc-sim"
    assert cert["self_signed"] is True
    assert len(cert["sha256"]) == 64

    # Announcements, from the listeners' own parsers.
    assert [s["service_type"] for s in fp.mdns["services"]] == [VENDOR_TYPE.rstrip(".")]
    assert fp.mdns["services"][0]["txt"] == {"md": "Widget 3000", "fw": ""}
    assert fp.mdns["enumerated_types"] == [VENDOR_TYPE]
    assert URN in fp.ssdp["device_types"]
    assert "<modelName>Widget 3000</modelName>" in fp.ssdp["description_xml"]
    assert fp.amx_ddp["make"] == "Acme"
    assert fp.listeners["mdns"] == {"running": True, "error": "", "other_devices_heard": 1}

    # SNMP answered on the second community, and the report does not name it.
    assert fp.snmp["answered"] is True
    assert fp.snmp["community"] == "community 2 of 2"
    assert fp.snmp["values"]["sysDescr"] == "Acme Widget 3000"
    assert fp.snmp["pen"] == 99999
    assert "widgets" not in json.dumps(fp.to_dict())

    # Driver probes: the match and the miss both kept.
    by_id = {o.probe_id: o for o in fp.probes}
    widget = by_id["custom_acme_widget_tcp"]
    assert widget.matched and b"ACME-WIDGET" in widget.reply
    gadget = by_id["custom_acme_gadget_tcp"]
    assert not gadget.matched and gadget.sent == b"HELLO\r\n"

    # The verdict a scan would reach, with every driver each signal names.
    verdict = fp.verdict
    assert verdict["state"] == "identified"
    assert verdict["identification"]["driver_id"] == "acme_widget"
    assert "acme_widget" in verdict["explanation"]["strong_drivers"]
    assert "acme_gadget" in verdict["explanation"]["drivers"]
    assert verdict["drivers"]["acme_widget"]["name"] == "Acme Widget"
    statuses = {c["kind"]: c["status"] for c in verdict["checks"]["acme_widget"]}
    assert statuses == {"mdns": "matched", "probe": "matched"}
    # The web server's name is read for a manufacturer, and says which driver.
    named = {c["declared"]: c for c in verdict["checks"]["acme_gadget"]}
    assert named['manufacturer name "acmehttp"']["status"] == "matched"
    assert named['manufacturer name "acmehttp"']["observed"] == ["AcmeHTTP/2"]
    vendor = {s["evidence"]["data"]["source_probe_id"]: s["drivers"]
              for s in verdict["explanation"]["signals"]
              if s["evidence"]["data"]["kind"] == "vendor_string"}
    assert vendor[f"http_server:{bench['web']}"] == ["acme_gadget"]
    assert verdict["catalog"]["used"] == "fresh"
    assert verdict["catalog"]["driver_count"] == 2

    # The device record a Discovery card would show: called by the library
    # driver it was identified as, not the model it read.
    assert fp.device.to_dict()["name"] == "Acme Widget"
    assert fp.device.manufacturer == "Acme"
    assert fp.device.serial_number == "AW3-0042"
    # The description's model name alone; its model number is reported apart.
    assert fp.device.model == "Widget 3000"
    assert fp.ssdp["model_number"] == "WebRemote1.0"

    # Limits that always hold are said.
    ids = {limit.id for limit in fp.limits}
    assert {"udp_ports", "ipv6", "ports_standard"} <= ids
    # The bench is this computer's loopback: no MAC to read, said as that.
    assert "mac_loopback" in ids and "mac_other_segment" not in ids

    # Every activity finished, and the record is JSON all the way down.
    finished = {key for key, status in progress if status in (DONE, SKIPPED)}
    assert finished == set(ACTIVITIES)
    json.dumps(fp.to_dict())


async def test_the_verdict_lists_the_drivers_in_the_order_the_scan_offers_them(
    monkeypatch, bench,
):
    """A shared protocol's driver answers the device's announcement, and the
    maker's own driver its probe, a later kind of signal: the maker's driver
    identifies the device, and the verdict lists it first."""
    engine = _engine_reading(monkeypatch, json.dumps({"drivers": [
        _entry("acme_protocol", "Acme Protocol", {
            "mdns": {"service": VENDOR_TYPE, "cross_vendor": True},
        }),
        _entry("acme_widget", "Acme Widget", {
            "tcp_probe": {"port": bench["banner"], "expect_regex": "ACME-WIDGET"},
        }),
    ]}).encode())
    check, _ = _check(engine, bench)

    verdict = (await check.run()).verdict

    identification = verdict["identification"]
    assert [identification["driver_id"], *identification["alternatives"]] == [
        "acme_widget", "acme_protocol",
    ]
    assert verdict["explanation"]["strong_drivers"] == ["acme_widget", "acme_protocol"]


async def test_a_companion_is_judged_by_whether_it_ran(monkeypatch, bench):
    """Only an installed driver's Python companion runs; a catalog driver's
    never does, and its check says so rather than "reported nothing"."""
    raw = json.loads(_catalog(bench))
    raw["drivers"][0]["discovery"]["python"] = "acme_widget_discovery.py"
    raw["drivers"][1]["discovery"]["python"] = "acme_gadget_discovery.py"

    async def fetch(_path):
        return json.dumps(raw).encode(), ""

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", fetch)
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([])
    ran: list[str] = []

    async def gadget_probe(ctx):
        ran.append(ctx.driver_id)

    engine._discovery_companions = {"acme_gadget": gadget_probe}
    check, _ = _check(engine, bench)
    fp = await check.run()

    assert ran == ["acme_gadget"] and fp.companions_run == ["acme_gadget"]
    assert fp.to_dict()["companions_run"] == ["acme_gadget"]

    def companion(driver_id):
        [found] = [c for c in fp.verdict["checks"][driver_id] if c["kind"] == "companion"]
        return found["detail"]

    assert companion("acme_widget") == (
        "The driver's Python companion did not run: a scan runs one only for an "
        "installed driver."
    )
    assert companion("acme_gadget") == (
        "The driver's Python companion reported nothing about the device."
    )


async def test_a_companion_that_reports_the_device_counts_as_matched(monkeypatch, bench):
    """The identification checks' count includes a companion that said
    something about the device, not only the driver-declared probes."""
    raw = json.loads(_catalog(bench))
    raw["drivers"][1]["discovery"]["python"] = "acme_gadget_discovery.py"

    async def fetch(_path):
        return json.dumps(raw).encode(), ""

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", fetch)
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([])

    async def gadget_probe(ctx):
        await ctx.emit_active(HOST, {"text": "ACME GADGET"}, port=bench["banner"])

    engine._discovery_companions = {"acme_gadget": gadget_probe}
    check, _ = _check(engine, bench)
    fp = await check.run()

    probes = len({o.probe_id for o in fp.probes if o.matched})
    assert fp.companion_evidence
    assert check.activities["probes"].message.startswith(f"{probes + 1} of ")
    assert check.activities["probes"].message.endswith(
        " identification checks matched this device."
    )


async def test_the_mdns_name_counts_as_the_host_name(monkeypatch, bench):
    """The check judges a host-name hint against the name the device
    announced over mDNS (``widget.local``, matched bare), as a scan does."""
    raw = json.loads(_catalog(bench))
    raw["drivers"][1]["discovery"]["hostname"] = ["^widget$"]

    async def fetch(_path):
        return json.dumps(raw).encode(), ""

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", fetch)
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([])
    check, _ = _check(engine, bench)
    fp = await check.run()

    [row] = [c for c in fp.verdict["checks"]["acme_gadget"] if c["kind"] == "hostname"]
    assert row["status"] == "matched" and row["observed"] == ["widget"]


async def test_a_silent_network_is_a_limit_not_a_finding(discovery, bench):
    """No announcement from anyone means the listeners may have been blocked;
    the report must not say the device does not announce."""
    mdns, ssdp, amx = MDNSScanner(), SSDPScanner(capture=True), AMXDDPScanner()
    check, _ = _check(discovery, bench, listeners=(mdns, ssdp, amx))
    fp = await check.run()
    ids = {limit.id for limit in fp.limits}
    assert {"mdns_silent", "ssdp_silent", "amx_ddp_silent"} <= ids
    assert fp.mdns is None
    # AMX DDP comes only from gear that sends it: no firewall guess for it.
    text = {limit.id: limit.text for limit in fp.limits}
    assert "firewall" in text["mdns_silent"] and "firewall" not in text["amx_ddp_silent"]


async def test_a_listener_that_never_ran_says_so(discovery, bench):
    mdns = MDNSScanner()
    mdns.env_error = "mDNS listener unavailable: address in use"
    check, _ = _check(discovery, bench, listeners=(mdns, SSDPScanner(), AMXDDPScanner()))
    fp = await check.run()
    text = {limit.id: limit.text for limit in fp.limits}
    assert "address in use" in text["mdns_listener"]
    assert fp.listeners["mdns"]["running"] is False


async def test_an_unreachable_catalog_is_recorded(monkeypatch, discovery, bench):
    async def offline(_path):
        return None, "network unreachable"

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", offline)
    check, _ = _check(discovery, bench)
    fp = await check.run()
    assert fp.verdict["catalog"]["used"] == "none"
    assert fp.verdict["catalog"]["error"] == "network unreachable"
    assert "catalog_unreachable" in {limit.id for limit in fp.limits}
    # With no catalog nothing identifies the device, but it still answered.
    assert fp.verdict["state"] == "unknown"


async def test_the_extended_check_walks_snmp(discovery, bench):
    check, _ = _check(discovery, bench, extended=True)
    fp = await check.run()
    oids = [row["oid"] for row in fp.snmp["walk"]]
    assert "1.3.6.1.2.1.1.1.0" in oids
    assert fp.snmp["walk_complete"] is True
    assert "ports_standard" not in {limit.id for limit in fp.limits}


async def test_nothing_at_the_address_says_so(monkeypatch, discovery):
    """No ping, no port answering even to refuse, no announcement, no SNMP:
    the verdict says nothing answered, not "unknown device". The network is
    stubbed, because an address guaranteed dead on every test machine does
    not exist (some networks answer even the documentation range)."""
    from openavc.discovery import icmp

    async def silent_ping(*_a, **_k):
        return icmp.RESULT_TIMEOUT

    async def filtered(_ip, ports, **_k):
        return {p: "filtered" for p in ports}

    async def no_netbios(*_a, **_k):
        return None

    monkeypatch.setattr(fpmod.icmp, "ping_host", silent_ping)
    monkeypatch.setattr(fpmod, "scan_host_port_states", filtered)
    monkeypatch.setattr(fpmod, "netbios_query", no_netbios)
    check = NetworkCheck(
        discovery, "192.0.2.1", "192.0.2.1",
        port_list=[9, 23], web_ports={},
        listeners=(MDNSScanner(), SSDPScanner(), AMXDDPScanner()),
        listen_seconds=0.0, port_pacing_ms=1.0, source_ip="",
    )
    fp = await check.run()
    assert fp.verdict["state"] == "nothing"
    assert not fp.answered()
    assert "ports_all_filtered" in {limit.id for limit in fp.limits}


async def test_the_listeners_live_as_long_as_the_session(monkeypatch):
    """They open when the session does and close at its teardown, whichever
    way it ends."""
    from openavc.audit.footprint import open_for_session
    from openavc.audit.session import AuditManager, AuditTarget

    opened: list[str] = []
    closed: list[str] = []

    class FakeListener:
        env_error = None
        results: dict = {}

        def __init__(self, *args, **kwargs):
            self.kind = type(self).__name__

        async def start(self, duration=0.0):
            opened.append(self.kind)
            await asyncio.sleep(3600)

        async def scan(self, timeout=0.0, fetch_descriptions=True):
            opened.append(self.kind)
            await asyncio.sleep(3600)

        async def stop(self):
            closed.append(self.kind)

    class FakeMDNS(FakeListener):
        pass

    class FakeSSDP(FakeListener):
        pass

    class FakeAMX(FakeListener):
        pass

    monkeypatch.setattr(fpmod, "MDNSScanner", FakeMDNS)
    monkeypatch.setattr(fpmod, "SSDPScanner", FakeSSDP)
    monkeypatch.setattr(fpmod, "AMXDDPScanner", FakeAMX)
    engine = DiscoveryEngine()
    manager = AuditManager(None, engine)
    session = await manager.start(AuditTarget(address=HOST, ip=HOST))
    check = await open_for_session(session, engine)
    await asyncio.sleep(0.05)
    assert session.check is check
    assert sorted(opened) == ["FakeAMX", "FakeMDNS", "FakeSSDP"]
    await manager.finish(session.id)
    assert sorted(closed) == ["FakeAMX", "FakeMDNS", "FakeSSDP"]
    assert all(t.done() for t in check._listener_tasks)


async def test_a_page_that_misses_the_first_request_is_asked_again(monkeypatch, discovery, bench):
    """A device busy with the check's other connections can let one GET go
    unanswered; the page is asked once more, and the line says what came of
    each port rather than counting pages that never answered."""
    monkeypatch.setattr(fpmod, "WEB_TIMEOUT", 0.4)
    monkeypatch.setattr(fpmod, "WEB_RETRY_PAUSE", 0.05)
    seen = {"slow": 0, "dead": 0}

    async def request(reader, writer, key):
        # The port scan and the greeting read connect too; only a GET counts.
        try:
            await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
            writer.close()
            return False
        seen[key] += 1
        return True

    async def slow(reader, writer):
        # Ignores its first request; answers the second, with no title.
        if not await request(reader, writer, "slow"):
            return
        if seen["slow"] == 1:
            await asyncio.sleep(1.0)
        else:
            writer.write(b"HTTP/1.0 200 OK\r\nServer: AcmeHTTP/2\r\n\r\n<html></html>")
            await writer.drain()
        writer.close()

    async def dead(reader, writer):
        if await request(reader, writer, "dead"):
            await asyncio.sleep(1.0)
            writer.close()

    slow_server, slow_port = await _serve(slow)
    dead_server, dead_port = await _serve(dead)
    try:
        check, _ = _check(
            discovery, bench,
            port_list=[bench["web"], slow_port, dead_port],
            web_ports={bench["web"]: "http", slow_port: "http", dead_port: "http"},
        )
        fp = await check.run()
    finally:
        for server in (slow_server, dead_server):
            server.close()
            await server.wait_closed()

    assert fp.web[slow_port].status == 200
    assert fp.web_tries == {slow_port: 2, dead_port: 2}
    assert seen == {"slow": 2, "dead": 2}
    assert fp.to_dict()["web"][str(slow_port)]["tries"] == 2
    # The line lists pages by port number, and both ports are ephemeral, so
    # the expected order is the sorted one, not the order they were made in.
    # Each page as the Report step says it: its status line, then its title.
    pages = {
        bench["web"]: 'HTTP/1.0 401 Unauthorized, "Widget 3000 Login"',
        slow_port: "HTTP/1.0 200 OK",
    }
    listed = "; ".join(f"{port}: {what}" for port, what in sorted(pages.items()))
    assert check.activities["web"].message == (
        f"Pages: {listed}. No page from {dead_port} (no answer, asked twice)."
    )


async def test_a_page_on_a_port_the_device_announced_counts_it_open(monkeypatch, discovery, bench):
    """A web page on a port the device named in an announcement (an SSDP
    location), outside the list the port check covers, is an open port: the
    report lists it with the others and says where it came from."""
    async def page(reader, writer):
        try:
            await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
            writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            await writer.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
            pass
        writer.close()

    server, port = await _serve(page)
    try:
        check, _ = _check(
            discovery, bench, port_list=[bench["web"]], web_ports={bench["web"]: "http"},
        )
        real = check._web_targets
        # As if the device's SSDP location named this port.
        monkeypatch.setattr(check, "_web_targets", lambda: ({**real()[0], port: "http"}, real()[1]))
        fp = await check.run()
    finally:
        server.close()
        await server.wait_closed()
    assert fp.web[port].status == 400
    assert port in fp.open_ports()
    ports = fp.to_dict()["ports"]
    assert port in ports["open"] and ports["from_announcements"] == [port]


def _redirecting(pages: dict[bytes, bytes], asked: list[bytes]):
    """A web server answering each path from ``pages`` (the whole response,
    ``{port}`` filled in), and noting every path it was asked for."""
    port_box: dict[str, int] = {}

    async def handler(reader, writer):
        try:
            request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
            path = request.split(b" ", 2)[1]
            asked.append(path)
            writer.write(pages.get(path, b"HTTP/1.0 404 Not Found\r\n\r\n").replace(
                b"{port}", str(port_box["port"]).encode(),
            ))
            await writer.drain()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
            pass
        writer.close()

    return handler, port_box


async def test_a_redirect_on_the_same_address_is_followed_once(discovery, bench):
    """A device whose / only redirects (a 301 to /www/index.html) said nothing
    about itself on the page the check kept. The page the redirect leads to is
    read too, on the same address and port, with the redirect kept beside it.
    A redirect elsewhere is not followed, and neither is a second one."""
    home_asked: list[bytes] = []
    home, home_box = _redirecting({
        b"/": (
            b"HTTP/1.0 301 Moved Permanently\r\n"
            b"Location: http://" + HOST.encode() + b":{port}/www/index.html\r\n\r\n"
            b"<title>301 Moved Permanently</title>"
        ),
        b"/www/index.html": (
            b"HTTP/1.0 200 OK\r\nServer: AcmeHTTP/9\r\nContent-Type: text/html\r\n\r\n"
            b"<html><head><title>Widget 3000</title></head></html>"
        ),
    }, home_asked)
    away_asked: list[bytes] = []
    away, away_box = _redirecting({
        b"/": b"HTTP/1.0 302 Found\r\nLocation: http://10.77.0.10/\r\n\r\n",
    }, away_asked)
    twice_asked: list[bytes] = []
    twice, twice_box = _redirecting({
        b"/": b"HTTP/1.0 302 Found\r\nLocation: /one\r\n\r\n",
        b"/one": b"HTTP/1.0 302 Found\r\nLocation: /two\r\n\r\n",
    }, twice_asked)
    servers = []
    try:
        for handler, box in ((home, home_box), (away, away_box), (twice, twice_box)):
            server, box["port"] = await _serve(handler)
            servers.append(server)
        ports = [home_box["port"], away_box["port"], twice_box["port"]]
        # Nothing announced, so these three are the only web pages read.
        check, _ = _check(
            discovery, bench, port_list=ports, web_ports={p: "http" for p in ports},
            listeners=_heard_listeners(bench, device_heard=False),
        )
        fp = await check.run()
    finally:
        for server in servers:
            server.close()
            await server.wait_closed()
    home_port, away_port, twice_port = ports

    assert home_asked == [b"/", b"/www/index.html"]
    assert fp.web[home_port].status == 301
    followed = fp.web_followed[home_port]
    assert followed.url == f"http://{HOST}:{home_port}/www/index.html"
    assert followed.title() == "Widget 3000"
    record = fp.to_dict()["web"]
    assert record[str(home_port)]["location"] == f"http://{HOST}:{home_port}/www/index.html"
    assert record[str(home_port)]["followed"]["title"] == "Widget 3000"
    assert record[str(home_port)]["followed"]["server"] == "AcmeHTTP/9"
    # The page's Server header is read for a manufacturer, as the redirect's would be.
    [named] = [ev for ev in fp.evidence if ev.data.get("kind") == "vendor_string"]
    assert named.data["value"] == "acmehttp"
    assert named.data["source_probe_id"] == f"http_server:{home_port}"

    assert away_asked == [b"/"]
    assert record[str(away_port)]["followed"] is None
    assert record[str(away_port)]["location"] == "http://10.77.0.10/"

    assert twice_asked == [b"/", b"/one"]
    assert fp.web_followed[twice_port].status == 302
    assert record[str(twice_port)]["followed"]["location"] == "/two"

    said = {
        home_port: 'HTTP/1.0 301 Moved Permanently, "301 Moved Permanently", '
                   'then /www/index.html: HTTP/1.0 200 OK, "Widget 3000"',
        away_port: "HTTP/1.0 302 Found",
        twice_port: "HTTP/1.0 302 Found, then /one: HTTP/1.0 302 Found",
    }
    listed = "; ".join(f"{port}: {what}" for port, what in sorted(said.items()))
    assert check.activities["web"].message == f"Pages: {listed}."


async def test_a_manufacturer_the_driver_supplies_is_not_what_the_device_reported(discovery, bench):
    """``extract_manufacturer`` is the driver's word when its probe matches:
    it still counts for matching, and the report says the driver named it,
    but it is not part of what the device reported about itself."""
    from openavc.discovery.probe_runner import ProbeObservation
    from openavc.discovery.tier_matcher import evidence_active_probe

    check, _ = _check(discovery, bench)
    obs = ProbeObservation(
        probe_id="custom_acme_widget_tcp", kind="tcp", port=bench["banner"], target=HOST,
    )
    obs.evidence = evidence_active_probe(
        "custom_acme_widget_tcp", {"text": "ACME-WIDGET 3000", "manufacturer": "Acme Corp"},
        port=bench["banner"], driver_supplied=["manufacturer"],
    )
    check.footprint.probes = [obs]
    check._build_evidence()
    assert check.footprint.device.manufacturer is None
    [named] = [ev for ev in check.footprint.evidence if ev.data.get("kind") == "vendor_string"]
    assert named.data["value"] == "acme corp" and named.data["from_driver"] is True


# ---------------------------------------------------------------------------
# A probe that only listens: the greeting already read answers it
# ---------------------------------------------------------------------------


def _greets_some_sessions(greets):
    """A telnet-style port that greets only the listening connections
    ``greets(n)`` picks, counting them from 1. A connection that closes at
    once (the port scan's) is not counted."""
    seen = {"listening": 0}

    async def handler(reader, writer):
        try:
            first = await asyncio.wait_for(reader.read(1), timeout=0.05)
        except asyncio.TimeoutError:
            first = None
        except (ConnectionError, OSError):
            first = b""
        if first == b"":
            writer.close()
            return
        seen["listening"] += 1
        if greets(seen["listening"]):
            writer.write(BANNER)
            await writer.drain()
        try:
            await reader.read(1024)
        except (ConnectionError, OSError):
            pass
        writer.close()

    return handler, seen


async def _check_listen_only_probe(monkeypatch, bench, greets):
    """The check against one such port, with one catalog driver whose probe
    sends nothing and looks for the greeting."""
    handler, seen = _greets_some_sessions(greets)
    server, port = await _serve(handler)
    engine = _engine_reading(monkeypatch, json.dumps({"drivers": [
        _entry("acme_widget", "Acme Widget", {
            "tcp_probe": {"port": port, "expect_regex": "ACME-WIDGET"},
        }),
    ]}).encode())
    check, _ = _check(
        engine, bench, port_list=[port], web_ports={},
        listeners=_heard_listeners(bench, device_heard=False),
    )
    try:
        fp = await check.run()
    finally:
        server.close()
        await server.wait_closed()
    return fp, seen, port


async def test_a_probe_that_only_listens_is_answered_by_the_greeting_already_read(
    monkeypatch, bench,
):
    """A device that greets one session and stays silent on the next: the
    probe is judged on the greeting the check read and opens no connection of
    its own, so the device is identified however it treats a second session."""
    fp, seen, port = await _check_listen_only_probe(monkeypatch, bench, lambda n: n == 1)
    [probe] = [o for o in fp.probes if o.probe_id == "custom_acme_widget_tcp"]
    assert probe.matched and probe.from_greeting
    assert probe.sent == b"" and probe.reply == fp.greetings[port].data
    assert seen["listening"] == 1
    assert fp.verdict["state"] == "identified"
    assert fp.verdict["identification"]["driver_id"] == "acme_widget"
    [recorded] = fp.to_dict()["probes"]
    assert recorded["from_greeting"] is True


async def test_a_port_that_said_nothing_is_listened_to_once_more(
    monkeypatch, bench,
):
    """No greeting to judge it on, so the port is listened to once more and
    the probe is judged on what it said then."""
    fp, seen, port = await _check_listen_only_probe(monkeypatch, bench, lambda n: n > 1)
    assert fp.greetings[port].data == b""
    [probe] = [o for o in fp.probes if o.probe_id == "custom_acme_widget_tcp"]
    assert probe.matched and probe.from_greeting
    assert b"ACME-WIDGET" in probe.reply
    assert seen["listening"] == 2
    assert fp.verdict["identification"]["driver_id"] == "acme_widget"


async def test_a_query_is_not_typed_into_a_login_prompt(monkeypatch, bench):
    """The port asks for a login. acme_widget's check only listens, so it is
    judged on the prompt; acme_gadget's query is never sent, and the report and
    the explanation both say why."""
    from openavc.audit.report import render_timeline

    received: list[bytes] = []

    async def handler(reader, writer):
        writer.write(BANNER)
        await writer.drain()
        try:
            received.append(await asyncio.wait_for(reader.read(1024), timeout=1.0))
        except (asyncio.TimeoutError, ConnectionError, OSError):
            received.append(b"")
        writer.close()

    server, port = await _serve(handler)

    def entry(driver_id, name, probe):
        return {
            "id": driver_id, "name": name, "manufacturer": "Acme", "category": "utility",
            "transport": "tcp", "version": "1.0.0", "discovery": {"tcp_probe": probe},
        }

    raw = json.dumps({"drivers": [
        entry("acme_widget", "Acme Widget", {"port": port, "expect_regex": "ACME-WIDGET"}),
        entry("acme_gadget", "Acme Gadget", {
            "port": port, "send_ascii": "STATUS?\r\n", "expect_regex": "GADGET",
        }),
    ]}).encode()

    async def fetch(_path):
        return raw, ""

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", fetch)
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([])
    check, _ = _check(
        engine, bench, port_list=[port], web_ports={},
        listeners=_heard_listeners(bench, device_heard=False),
    )
    try:
        fp = await check.run()
    finally:
        server.close()
        await server.wait_closed()

    assert not any(b"STATUS?" in r for r in received)
    [widget] = [o for o in fp.probes if o.probe_id == "custom_acme_widget_tcp"]
    [gadget] = [o for o in fp.probes if o.probe_id == "custom_acme_gadget_tcp"]
    assert widget.matched and widget.from_greeting
    assert gadget.miss == "login_prompt" and gadget.sent == b""
    [line] = [
        line for line in render_timeline({"footprint": fp.to_dict()}).splitlines()
        if "acme_gadget" in line
    ]
    assert "not sent, the port asked for a login" in line
    # Asked about acme_gadget, the explanation says the check never ran.
    [hint] = [h for h in engine.discovery_hints if h.driver_id == "acme_gadget"]
    [checked] = [c for c in evaluate_driver_signals(hint, fp.observations())
                 if c.kind == "probe"]
    assert checked.status == "not_observed"
    assert checked.detail.startswith(f"Not sent: TCP port {port} asked for a login")


async def test_a_manufacturer_one_drivers_probe_supplies_is_named_as_its_under_another(
    monkeypatch, bench,
):
    """Two drivers share a manufacturer alias and only acme_widget's probe
    matched (and named the manufacturer): acme_gadget's check says whose probe
    it was, not "the driver's"."""
    def entry(driver_id, name, discovery):
        return {
            "id": driver_id, "name": name, "manufacturer": "Acme", "category": "utility",
            "transport": "tcp", "version": "1.0.0", "discovery": discovery,
        }

    raw = json.dumps({"drivers": [
        entry("acme_widget", "Acme Widget", {"tcp_probe": {
            "port": bench["banner"], "expect_regex": "ACME-WIDGET",
            "extract_manufacturer": "Acme Corp",
        }}),
        entry("acme_gadget", "Acme Gadget", {"manufacturer_alias": ["acme corp"]}),
    ]}).encode()

    async def fetch(_path):
        return raw, ""

    monkeypatch.setattr(ci, "_fetch_raw_with_retry", fetch)
    engine = DiscoveryEngine()
    engine.load_driver_hints_from_registry([])
    check, _ = _check(engine, bench)
    fp = await check.run()
    [named] = [ev for ev in fp.evidence if ev.data.get("kind") == "vendor_string"
               and ev.data.get("from_driver")]
    assert named.data["supplied_by"] == "acme_widget"
    # The line the network check draws names the driver whose probe it was,
    # in the evidence and in the verdict's signals the driver list reads.
    line = 'Manufacturer "acme corp" named by the Acme Widget driver when its probe matched'
    assert named.to_dict()["text"] == line
    assert line in [sig["evidence"]["text"] for sig in fp.verdict["explanation"]["signals"]]
    [gadget] = [c for c in fp.verdict["checks"]["acme_gadget"] if c["kind"] == "vendor_string"]
    assert gadget["status"] == "matched"
    assert gadget["detail"].startswith("The Acme Widget driver's probe names the manufacturer")


# ---------------------------------------------------------------------------
# The WS-Discovery question
# ---------------------------------------------------------------------------

ACME_NS = "http://example.com/acme/discovery"


def _probe_match() -> bytes:
    return (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        f'xmlns:acme="{ACME_NS}"><s:Body><d:ProbeMatches><d:ProbeMatch>'
        "<a:EndpointReference><a:Address>urn:uuid:aw3-0042</a:Address></a:EndpointReference>"
        "<d:Types>acme:AcmeCamera</d:Types>"
        "<d:Scopes>onvif://www.onvif.org/hardware/Widget3000 "
        "onvif://www.onvif.org/name/Lobby%20Widget</d:Scopes>"
        f"<d:XAddrs>http://{HOST}/acme/device_service</d:XAddrs>"
        "</d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>"
    ).encode()


@pytest.fixture
async def camera():
    """A stand-in camera on 127.0.0.1 that answers each question it hears;
    yields its port and what it heard."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((HOST, 0))
    sock.setblocking(False)
    heard: list[bytes] = []
    loop = asyncio.get_running_loop()

    async def answer() -> None:
        while True:
            data, addr = await loop.sock_recvfrom(sock, 65535)
            heard.append(data)
            await loop.sock_sendto(sock, _probe_match(), addr)

    task = asyncio.create_task(answer())
    yield sock.getsockname()[1], heard
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    sock.close()


def _camera_catalog() -> bytes:
    return json.dumps({"drivers": [
        _entry("acme_camera", "Acme Camera", {
            "ws_discovery": {"type": "AcmeCamera", "namespace": ACME_NS},
        }),
    ]}).encode()


async def test_the_device_is_asked_the_ws_discovery_question(monkeypatch, bench, camera):
    port, heard = camera
    monkeypatch.setattr(fpmod, "WS_DISCOVERY_PORT", port)
    check, progress = _check(
        _engine_reading(monkeypatch, _camera_catalog()), bench,
        listeners=_heard_listeners(bench, device_heard=False),
    )
    fp = await check.run()

    assert len(heard) == 1 and b"t:AcmeCamera" in heard[0]
    assert fp.ws_discovery == {
        "types": ["AcmeCamera"],
        "fields": {"hardware": "Widget3000", "name": "Lobby Widget"},
        "serial_number": None,
        "scopes": [
            "onvif://www.onvif.org/hardware/Widget3000",
            "onvif://www.onvif.org/name/Lobby%20Widget",
        ],
        "xaddrs": [f"http://{HOST}/acme/device_service"],
        "endpoint_reference": "urn:uuid:aw3-0042",
    }
    assert "ws_discovery:AcmeCamera" in [ev.source for ev in fp.evidence]
    assert fp.verdict["identification"]["driver_id"] == "acme_camera"
    assert fp.device.model == "Widget3000"
    assert fp.to_dict()["ws_discovery"] == fp.ws_discovery
    assert check.activities["announcements"].message == "Heard: WS-Discovery."
    assert "ws_discovery_direct_only" not in {limit.id for limit in fp.limits}


async def test_a_device_on_another_network_that_does_not_answer_is_a_limit(
    monkeypatch, bench,
):
    silent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    silent.bind((HOST, 0))
    monkeypatch.setattr(fpmod, "WS_DISCOVERY_PORT", silent.getsockname()[1])
    try:
        check, _ = _check(
            _engine_reading(monkeypatch, _camera_catalog()), bench,
            listeners=_heard_listeners(bench, device_heard=False),
        )
        fp = await check.run()
    finally:
        silent.close()

    assert fp.ws_discovery is None
    assert "ws_discovery_direct_only" in {limit.id for limit in fp.limits}


async def test_nothing_is_asked_when_no_driver_names_a_type(
    monkeypatch, discovery, bench, camera,
):
    port, heard = camera
    monkeypatch.setattr(fpmod, "WS_DISCOVERY_PORT", port)
    check, _ = _check(discovery, bench)
    fp = await check.run()

    assert heard == []
    assert fp.ws_discovery is None
    assert not {"ws_discovery_direct_only", "ws_discovery_unavailable"} & {
        limit.id for limit in fp.limits
    }
