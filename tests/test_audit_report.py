"""The device audit report: the zip, what is in it, what is not, and where it is kept.

The redaction test builds a report whose observations carry a typed secret in
every form a report can hold it (plain text, raw bytes shown as hex, a web
page, a timeline line) and reads every file of the zip back. The server's own
credentials are set too, and must appear nowhere: a report never reads them.
"""

from __future__ import annotations

import io
import json
import logging
import os
import stat
import sys
import zipfile

import pytest

from openavc.audit.footprint import Footprint, Limit
from openavc.audit.redaction import REDACTED, SERIAL_REMOVED
from openavc.audit.report import (
    REPORT_KIND,
    REPORT_VERSION,
    ReportStore,
    build_report,
    render_summary,
    report_filename,
    report_zip,
    save_session_report,
)
from openavc.audit.session import AuditManager, AuditOptions, AuditTarget
from openavc.discovery.http_fetch import HttpExchange, parse_head
from openavc.discovery.port_scanner import PortGreeting
from openavc.discovery.result import DiscoveredDevice
from openavc.discovery.tier_matcher import evidence_active_probe

SECRET = "widget-community-7"
SERIAL = "AW3-0042"
SERVER_SECRETS = ("server-api-key-9f8e", "programmer-pass-5d4c", "cloud-system-key-3b2a")


def _footprint(ip: str = "10.0.0.50") -> Footprint:
    fp = Footprint(address="widget.local", ip=ip)
    fp.ping = {"method": "exec", "result": "alive", "attempts": []}
    fp.port_states = {23: "open", 80: "open", 9999: "refused"}
    fp.port_list = [23, 80, 9999]
    fp.greetings[23] = PortGreeting(port=23, data=f"login as {SECRET}\r\n".encode())
    head = "HTTP/1.0 401 Unauthorized\r\nWWW-Authenticate: Basic realm=\"Widget\""
    fp.web[80] = HttpExchange(
        url=f"http://{ip}:80/", head=head, headers=parse_head(head),
        body=f"<title>Widget {SERIAL}</title><!-- {SECRET} -->".encode(),
    )
    fp.ssdp = {
        "device_types": ["urn:acme-com:device:Widget:1"],
        "description_xml": f"<serialNumber>{SERIAL}</serialNumber>",
    }
    fp.snmp = {"answered": True, "community": "community 2 of 2",
               "values": {"sysDescr": "Acme Widget", "sysContact": SECRET.upper()}}
    fp.device = DiscoveredDevice(ip=ip, manufacturer="Acme", model="Widget 3000",
                                 serial_number=SERIAL)
    fp.verdict = {
        "state": "identified",
        "sentence": "OpenAVC recognizes this device: Acme Widget.",
        "identification": {"state": "identified", "driver_id": "acme_widget"},
        "explanation": {"signals": [{"source": "probe:custom_acme_widget_tcp", "strong": True,
                                     "drivers": ["acme_widget"]}]},
        "drivers": {"acme_widget": {"name": "Acme Widget", "installed": False}},
        "checks": {"acme_widget": [{"kind": "probe", "declared": "TCP port 23", "status": "matched",
                                    "detail": "Connected; the device replied."}]},
        "catalog": {"used": "fresh", "driver_count": 2, "sha256": "ab" * 32},
    }
    fp.evidence = [evidence_active_probe(
        "custom_acme_widget_tcp", response={"text": f"login as {SECRET}"}, port=23,
    )]
    fp.limits = [Limit("ipv6", "IPv6 was not checked.")]
    fp.finished_at = fp.started_at + 60
    return fp


async def _session(manager=None, **tester):
    manager = manager or AuditManager(None)
    session = await manager.start(
        AuditTarget(address="widget.local", ip="10.0.0.50"),
        AuditOptions(snmp_communities=[SECRET]),
    )
    session.footprint = _footprint()
    session.tester = dict(tester)
    session.add_timeline("check.ports", f"Heard {SECRET} on port 23.")
    return manager, session


def _files(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {name: zf.read(name).decode("utf-8") for name in zf.namelist()}


def _forms(value: str) -> list[str]:
    return [
        value, value.encode().hex(), value.encode().hex().upper(),
        value.encode().hex(" "), value.encode().hex(" ").upper(),
        json.dumps(value)[1:-1],
    ]


# ---------------------------------------------------------------------------
# Redaction
# ---------------------------------------------------------------------------


def _evidence_records(value):
    """Every evidence record anywhere in a report's tree."""
    is_dict = isinstance(value, dict)
    if is_dict and {"tier", "source", "data", "text"} <= set(value):
        yield value
    children = value.values() if is_dict else value if isinstance(value, list) else ()
    for v in children:
        yield from _evidence_records(v)


async def test_every_record_s_line_in_the_report_is_said_from_its_redacted_reply():
    """The line cuts a reply at 80 characters: a secret across the cut is
    still gone from it, in the evidence and the verdict alike."""
    from openavc.audit.signal_text import evidence_text

    manager, session = await _session()
    probe = evidence_active_probe(
        "custom_acme_widget_tcp", response={"text": "x" * 76 + " " + SECRET}, port=23,
    )
    fp = session.footprint
    fp.evidence = [probe]
    fp.verdict["identification"]["evidence"] = [probe.to_dict()]
    fp.verdict["explanation"]["signals"][0]["evidence"] = probe.to_dict()
    try:
        report = build_report(session)
    finally:
        await manager.shutdown()
    records = list(_evidence_records(report))
    assert len(records) == 3  # the evidence, the identification's, the explanation's
    for record in records:
        assert record["text"] == evidence_text(record["source"], record["data"])
        assert SECRET[:3] not in record["text"]


async def test_a_typed_secret_is_in_no_file_in_any_form(monkeypatch):
    from openavc import config

    monkeypatch.setattr(config, "API_KEY", SERVER_SECRETS[0], raising=False)
    monkeypatch.setattr(config, "PROGRAMMER_PASSWORD", SERVER_SECRETS[1], raising=False)
    monkeypatch.setenv("OPENAVC_CLOUD_SYSTEM_KEY", SERVER_SECRETS[2])

    manager, session = await _session(name="Pat", email="pat@example.com")
    try:
        # A line OpenAVC logs about the audit lands in log.txt, redacted too.
        logging.getLogger("openavc.audit.test").warning("The device said %s", SECRET)
        name, data = report_zip(session)
    finally:
        await manager.shutdown()
    files = _files(data)
    assert set(files) == {"summary.html", "report.json", "timeline.txt", "log.txt", "README.txt"}
    assert REDACTED in files["log.txt"]
    for fname, text in files.items():
        for form in _forms(SECRET):
            assert form not in text, f"{fname} holds the secret as {form!r}"
        for secret in SERVER_SECRETS:
            assert secret not in text, f"{fname} holds a server secret"
    report = json.loads(files["report.json"])
    # The line the evidence record carries quotes the reply: redacted with it.
    assert report["evidence"][0]["text"] == f'TCP probe on port 23 returned "login as {REDACTED}"'
    assert REDACTED in files["timeline.txt"]
    assert REDACTED in report["footprint"]["greetings"]["23"]["text"]
    # Hex of the replacement, so the hex view stays hex.
    assert REDACTED.encode().hex() in report["footprint"]["greetings"]["23"]["hex"]
    # The device's own upper-case echo is not the typed value; it stays.
    assert SECRET.upper() in files["report.json"]


def test_a_numeric_secret_is_masked_without_cutting_into_numbers():
    """A PIN is hex digits: masked where it stands alone, never inside a
    timestamp (which would break the JSON), a hash or a hex dump; its own
    bytes in a hex dump are masked by their hex form."""
    from openavc.audit.redaction import Redaction, Redactor

    redactor = Redactor([Redaction("7391")])
    record = {
        "t": "1790643142.167391", "sha256": "ab7391cd", "hex": "20" + "7391".encode().hex(),
        "text": "CODE 7391\r", "note": "PIN=7391, then 17391",
    }
    out = redactor.tree(record)
    assert out["t"] == "1790643142.167391" and out["sha256"] == "ab7391cd"
    assert out["hex"] == "20" + "[redacted]".encode().hex()
    assert out["text"] == "CODE [redacted]\r"
    assert out["note"] == "PIN=[redacted], then 17391"
    # In a JSON text a number keeps its digits, so the file still parses.
    text = redactor.text(json.dumps({"t": 1790643142.167391, "pin": "7391"}))
    assert json.loads(text) == {"t": 1790643142.167391, "pin": "[redacted]"}


def test_a_secret_run_into_other_characters_is_masked_in_the_traffic():
    """The audit's traffic masks a secret wherever it appears: glued to a
    command, in Latin-1, and percent-encoded in a URL or a form body. The
    server log keeps its word boundaries."""
    from openavc.audit.observe import audit_traffic_redactor
    from openavc.utils.log_redaction import compile_secret_bytes_pattern

    redactor = audit_traffic_redactor({"1234", "café", "p@ss w0rd"})
    assert redactor.data(b"CODE1234\r") == b"CODE***\r"
    assert redactor.data(b"PASS caf\xe9\r") == b"PASS ***\r"
    assert redactor.data("PASS café\r".encode()) == b"PASS ***\r"
    assert redactor.data(b"GET /x?pw=p%40ss%20w0rd") == b"GET /x?pw=***"
    assert redactor.data(b"pw=p%40ss+w0rd&x=1") == b"pw=***&x=1"
    assert redactor.data(b"pw=p%40ss%20w0rd".lower()) == b"pw=***"
    assert redactor.value({"target": "/x?pw=p%40ss%20w0rd"}) == {"target": "/x?pw=***"}
    assert compile_secret_bytes_pattern(["1234"]).search(b"CODE1234") is None


def test_the_record_masks_a_glued_or_encoded_secret_and_leaves_numbers_whole():
    from openavc.audit.redaction import Redaction, Redactor

    redactor = Redactor([Redaction("1234"), Redaction("p@ss w0rd"), Redaction("café")])
    out = redactor.tree({
        "note": "CODE1234 then 12345 and 1.1234",
        "url": "/x?pw=p%40ss%20w0rd",
        "text": "PASS caf\u00c3\u00a9",  # UTF-8 bytes shown as Latin-1
        "hex": "ab1234cd" + "1234".encode().hex(),
        "sha256": "001234ff",
    })
    assert out["note"] == "CODE[redacted] then 12345 and 1.1234"
    assert out["url"] == "/x?pw=[redacted]"
    assert out["text"] == "PASS [redacted]"
    assert out["hex"] == "ab1234cd" + "[redacted]".encode().hex()
    assert out["sha256"] == "001234ff"


async def test_the_serial_number_can_be_left_out_everywhere():
    manager, session = await _session(leave_out_serial=True)
    try:
        _, data = report_zip(session)
    finally:
        await manager.shutdown()
    for fname, text in _files(data).items():
        assert SERIAL not in text, fname
    report = json.loads(_files(data)["report.json"])
    assert report["device"]["reported"]["serial_number"] == SERIAL_REMOVED
    assert "leave_out_serial" not in report["session"]["tester"]


async def test_every_serial_number_heard_is_left_out():
    """A driver's own serial value and a second one from SNMP go too, not
    only the one the network check put on the device."""
    from types import SimpleNamespace

    from openavc.audit.redaction import redactions_for, serial_numbers

    manager, session = await _session(leave_out_serial=True)
    try:
        session.footprint.snmp = {
            "answered": True, "values": {"entPhysicalSerialNum": "SNMP-55501"},
            "walk": [{"oid": "1.3.6.1.2.1.47.1.1.1.1.11.1", "value": "WALK-60001"}],
        }
        attempt = SimpleNamespace(
            to_dict=lambda: {
                "status_table": {"variables": [
                    {"name": "serial_number", "label": "Serial", "value": "DRV-77102"},
                    {"name": "power", "label": "Power", "value": True},
                ]},
                "traffic": {"entries": [{"text": "not walked"}]},
            },
            changes=[{"key": "display.1.serial", "old": None, "new": "CHD-30004"}],
            sandbox=SimpleNamespace(observer=SimpleNamespace(secrets=set())),
        )
        session.runs.append(SimpleNamespace(listens=[attempt], commands=None, settings=None))
        found = serial_numbers(session)
        assert {SERIAL, "DRV-77102", "CHD-30004"} <= found
        assert {"SNMP-55501", "WALK-60001"} <= found
        assert {r.value for r in redactions_for(session)} >= {SERIAL, "DRV-77102", "CHD-30004"}
        session.tester = {}
        assert not {SERIAL, "DRV-77102"} & {r.value for r in redactions_for(session)}
    finally:
        session.runs.clear()
        await manager.shutdown()


async def test_a_serial_number_the_ws_discovery_answer_names_is_left_out():
    """One that differs from the device's, written in the raw scopes
    percent-encoded, goes from the report and the summary too."""
    manager, session = await _session(leave_out_serial=True)
    try:
        session.footprint.ws_discovery = {
            "types": ["AcmeCamera"], "fields": {"hardware": "Widget3000"},
            "serial_number": "WSD 9001",
            "scopes": ["onvif://www.onvif.org/SerialNumber/WSD%209001"],
            "xaddrs": [], "endpoint_reference": "",
        }
        _, data = report_zip(session)
    finally:
        await manager.shutdown()
    files = _files(data)
    for fname, text in files.items():
        assert "WSD 9001" not in text and "WSD%209001" not in text, fname
    answer = json.loads(files["report.json"])["footprint"]["ws_discovery"]
    assert answer["serial_number"] == SERIAL_REMOVED


async def test_the_serial_number_stays_unless_asked():
    manager, session = await _session()
    try:
        report = build_report(session)
    finally:
        await manager.shutdown()
    assert report["device"]["reported"]["serial_number"] == SERIAL


# ---------------------------------------------------------------------------
# The record and its files
# ---------------------------------------------------------------------------


async def test_the_record_has_every_section():
    manager, session = await _session(name="Pat")
    try:
        report = build_report(session)
    finally:
        await manager.shutdown()
    assert report["report_version"] == REPORT_VERSION == 2
    assert report["report_kind"] == REPORT_KIND == "device_audit"
    assert set(report) >= {
        "generator", "session", "target", "device", "catalog", "footprint", "evidence",
        "verdict", "drivers", "timeline", "limits", "complete",
    }
    assert report["generator"]["openavc_version"]
    assert report["catalog"]["driver_count"] == 2
    assert "catalog" not in report["verdict"]
    assert report["complete"] is True
    assert report["session"]["tester"] == {"name": "Pat"}
    assert {limit["id"] for limit in report["limits"]} >= {"ipv6", "no_driver_tested"}
    json.dumps(report)


async def test_the_model_name_and_model_number_are_reported_apart():
    """An SSDP description's modelName and modelNumber stay two fields: a
    driver's SSDP ``model:`` filter reads modelName alone, so a joined
    "Widget 3000 WebRemote1.0" in the title would be copied into one."""
    manager, session = await _session()
    session.footprint.ssdp = {
        "device_types": ["urn:acme-com:device:Widget:1"],
        "model_name": "Widget 3000", "model_number": "WebRemote1.0",
    }
    try:
        report = build_report(session)
    finally:
        await manager.shutdown()
    reported = report["device"]["reported"]
    assert reported["model"] == "Widget 3000"
    assert reported["model_number"] == "WebRemote1.0"
    assert report_filename(report).startswith("openavc-device-audit-acme-widget-3000-")
    html = render_summary(report)
    assert "<title>Device audit: Acme Widget 3000</title>" in html
    identity = html.split("<h2>What the device reported</h2>")[1].split("</table>")[0]
    assert "<th>Model</th><td>Widget 3000 (from the UPnP description)</td>" in identity
    assert "<th>Model number</th><td>WebRemote1.0 (from the UPnP description)</td>" in identity
    assert report["device"]["reported_sources"]["model"] == "the UPnP description"

    # A number the model already holds is not said twice.
    session.footprint.ssdp["model_number"] = "3000"
    assert build_report(session)["device"]["reported"]["model_number"] is None


def test_every_sentence_writes_bytes_one_way():
    """A sentence writes bytes as hex pairs, ``hex aa 0b 01``; a ``hex`` field
    holds them unspaced. A long run is cut at the same number of bytes."""
    from openavc.audit.report_text import hex_pairs, quote_bytes as _quote

    assert hex_pairs("aa0b01000c") == "aa 0b 01 00 0c"
    assert _quote({"hex": "aa0b01000c", "text": "\xaa\x0b\x01\x00\x0c"}) == "hex aa 0b 01 00 0c"
    long = {"hex": "00" * 100, "text": "\x00" * 100}
    assert _quote(long, limit=8) == "hex 00 00 00 00..."
    assert _quote({"hex": "414243", "text": "ABC"}) == '"ABC"'


def test_the_name_row_is_the_devices_own_name_when_the_driver_read_one():
    """An mDNS instance name can be an id (acmeAW3_0042) where the device's own
    name, as the driver read it, is what a person calls it: the Name row leads
    with that, and says where the other one came from."""
    import html

    from openavc.audit.report import identity_sources

    fp = {"mdns": {"hostname": "widget.local", "address_name": None, "services": [
        {"service_type": "_acmewidget._tcp.local.", "instance_name": "acmeAW3_0042",
         "port": 1400, "target": "widget.local.", "txt": {}},
    ], "enumerated_types": []}}
    reported = {"device_name": "acmeAW3_0042"}
    assert identity_sources(fp, reported).get("device_name") == "mDNS"

    attempt = {"connected_at": 1_700_000_001.0, "status_table": {"variables": [
        {"name": "device_name", "label": "Device Name", "value": "Lobby", "reported": True},
    ]}}
    report = {
        "generator": {}, "session": {"started_at": 1_700_000_000.0, "tester": {}},
        "target": {"address": "widget.local"}, "catalog": {"used": "none"},
        "complete": True, "limits": [], "footprint": fp,
        "device": {"reported": reported, "reported_sources": {"device_name": "mDNS"}},
        "verdict": {"sentence": "OpenAVC recognizes this device: Acme Widget."},
        "drivers": [{"driver": {"name": "Acme Widget"}, "attempts": [attempt]}],
    }
    page = html.unescape(render_summary(report))
    assert "<th>Name</th><td>Lobby (as the driver read it; acmeAW3_0042 from mDNS)</td>" in page
    assert "<th>Name, as the driver read it</th><td>Lobby</td>" in page
    # The same name both ways is said once.
    attempt["status_table"]["variables"][0]["value"] = "acmeAW3_0042"
    page = html.unescape(render_summary(report))
    assert "<th>Name</th><td>acmeAW3_0042 (as the driver read it)</td>" in page


def test_a_manufacturer_one_drivers_probe_supplies_names_that_driver():
    """The line lists every driver the manufacturer points at, so "the driver"
    would read as all of them: it names the one whose probe supplied it."""
    import html

    report = {
        "generator": {}, "session": {"started_at": 1_700_000_000.0, "tester": {}},
        "target": {"address": "widget.local"}, "device": {"reported": {}},
        "catalog": {"used": "none"}, "complete": True, "limits": [],
        "footprint": {},
        "verdict": {
            "sentence": "OpenAVC recognizes this device: Acme Widget.",
            "drivers": {"acme_widget": {"name": "Acme Widget"},
                        "acme_gadget": {"name": "Acme Gadget"}},
            "explanation": {"signals": [
                {"source": "vendor_string:acme corp", "strong": False,
                 "drivers": ["acme_gadget", "acme_widget"],
                 "evidence": {"data": {"kind": "vendor_string", "value": "acme corp",
                                       "from_kind": "probe", "from_driver": True,
                                       "supplied_by": "acme_widget",
                                       "supplied_by_name": "Acme Widget"}}},
            ]},
        },
    }
    page = html.unescape(render_summary(report))
    assert 'Manufacturer "acme corp" named by the Acme Widget driver when its probe matched' in page
    assert "named by the driver when" not in page


async def test_a_report_taken_mid_check_says_so():
    manager = AuditManager(None)
    session = await manager.start(AuditTarget(address="10.0.0.50", ip="10.0.0.50"))

    class Running:
        status = "running"
        footprint = _footprint()

    session.check = Running()
    try:
        report = build_report(session)
    finally:
        await manager.shutdown()
    assert report["complete"] is False
    assert report["limits"][0]["id"] == "check_unfinished"


def test_the_summary_is_self_contained_and_says_the_verdict():
    report = {
        "generator": {"openavc_version": "0.0.0", "os": "TestOS"},
        "session": {"started_at": 1_700_000_000.0, "tester": {}},
        "target": {"address": "widget.local", "ip": "10.0.0.50"},
        "device": {"reported": {"manufacturer": "Acme", "model": "<Widget>"}},
        "catalog": {"used": "none"},
        "footprint": _footprint().to_dict(),
        "verdict": {"sentence": "OpenAVC can see this device but does not recognize it."},
        "limits": [{"id": "ipv6", "text": "IPv6 was not checked."}],
        "complete": True,
    }
    page = render_summary(report)
    assert "<script" not in page.lower()
    assert "OpenAVC can see this device but does not recognize it." in page
    assert "&lt;Widget&gt;" in page and "<Widget>" not in page
    assert "IPv6 was not checked." in page
    # It answered over SSDP, so the missing mDNS is said.
    assert "mDNS: none heard." in page


def test_the_summary_says_why_only_with_the_signals_that_point_somewhere():
    """A signal no driver uses is not listed as a reason; the leftover ones are
    one line, so an SSDP device's dozen service types do not read as
    invitations to claim them."""
    report = {
        "generator": {}, "session": {"started_at": 1_700_000_000.0, "tester": {}},
        "target": {"address": "widget.local"}, "device": {"reported": {}},
        "catalog": {"used": "none"}, "complete": True, "limits": [],
        "footprint": {"ssdp": {
            "device_types": ["urn:acme-com:device:Widget:1"],
            "location": "http://10.0.0.50:1400/b.xml",
            "raw_headers": [{"location": "http://10.0.0.50:1400/a.xml"},
                            {"location": "http://10.0.0.50:1400/b.xml"}],
        }},
        "verdict": {
            "sentence": "OpenAVC recognizes this device: Acme Widget.",
            "drivers": {"acme_widget": {"name": "Acme Widget"}},
            "explanation": {"signals": [
                {"source": "ssdp:urn:acme-com:device:Widget:1", "strong": True,
                 "drivers": ["acme_widget"]},
                {"source": "ssdp:upnp:rootdevice", "strong": True, "drivers": []},
                {"source": "oui:aa:bb:cc", "strong": False, "drivers": []},
                {"source": "vendor_string:acme", "strong": False, "drivers": ["acme_widget"],
                 "evidence": {"data": {"kind": "vendor_string", "value": "acme",
                                       "source_probe_id": "greeting:23"}}},
                # The driver's own probe named it: not something the device was seen to say.
                {"source": "vendor_string:acme corp", "strong": False, "drivers": [],
                 "evidence": {"data": {"kind": "vendor_string", "value": "acme corp",
                                       "from_kind": "probe", "from_driver": True}}},
            ]},
        },
    }
    page = render_summary(report)
    # Each signal in words: what was seen, never its id.
    assert "SSDP announcement for urn:acme-com:device:Widget:1 identifies Acme Widget" in page
    assert ("Also seen, and no catalog driver uses them: SSDP announcement for "
            "upnp:rootdevice; MAC address prefix aa:bb:cc seen.") in page
    assert "<code>ssdp:" not in page
    assert ("Manufacturer &quot;acme&quot; named in the greeting on port 23 suggests "
            "Acme Widget") in page
    assert "no driver claims it" not in page
    assert ("http://10.0.0.50:1400/a.xml; http://10.0.0.50:1400/b.xml (the one read)") in page


def test_the_file_name_is_manufacturer_model_and_time():
    report = {
        "session": {"started_at": 1_700_000_000.0},
        "device": {"entered": {}, "reported": {"manufacturer": "Acme Co.", "model": "Widget/3000"}},
        "target": {"address": "widget.local", "ip": "10.0.0.50"},
    }
    name = report_filename(report)
    assert name.startswith("openavc-device-audit-acme-co-widget-3000-")
    assert name.endswith(".zip")
    report["device"]["reported"] = {}
    assert report_filename(report).startswith("openavc-device-audit-10-0-0-50-unidentified-")


def test_a_recognized_device_is_named_for_the_driver_that_recognized_it():
    """A report taken before "Which driver?" of a device that said nothing
    about itself is named for what the network check recognized it as, in the
    file name and summary.html's title alike, never "unidentified"."""
    report = {
        "generator": {}, "session": {"started_at": 1_700_000_000.0, "tester": {}},
        "target": {"address": "10.0.0.50", "ip": "10.0.0.50"},
        "device": {"entered": {}, "reported": {}},
        "catalog": {"used": "none"}, "complete": True, "limits": [], "footprint": {},
        "verdict": {
            "state": "identified",
            "sentence": "OpenAVC recognizes this device: Acme Widget Controller.",
            "identification": {"state": "identified", "driver_id": "acme_widget"},
            "drivers": {"acme_widget": {"name": "Acme Widget Controller",
                                        "manufacturer": "Acme Corp"}},
        },
    }
    # The driver's name already starts with its maker, so it is not said twice.
    assert report_filename(report).startswith("openavc-device-audit-acme-widget-controller-2")
    assert "<title>Device audit: Acme Widget Controller</title>" in render_summary(report)

    # A driver name that does not start with its maker is led by it.
    report["verdict"]["drivers"]["acme_widget"] = {"name": "Glow Bridge", "manufacturer": "Lumen"}
    assert report_filename(report).startswith("openavc-device-audit-lumen-glow-bridge-2")
    assert "<title>Device audit: Lumen Glow Bridge</title>" in render_summary(report)

    # What the device said comes first; the driver fills only what it left out.
    report["device"]["reported"] = {"model": "GB-3000"}
    assert report_filename(report).startswith("openavc-device-audit-lumen-gb-3000-")
    report["device"]["reported"] = {"manufacturer": "Lumen Lighting Ltd"}
    assert report_filename(report).startswith("openavc-device-audit-lumen-lighting-ltd-glow-bridge-")
    report["device"]["reported"] = {"manufacturer": "Lumen", "model": "GB-3000"}
    report["device"]["entered"] = {"manufacturer": "Lumen", "model": "GB-3100"}
    assert report_filename(report).startswith("openavc-device-audit-lumen-gb-3100-")

    # A driver that only might fit names nothing.
    report["device"] = {"entered": {}, "reported": {}}
    report["verdict"]["state"] = "possible"
    report["verdict"]["identification"] = {"state": "possible", "driver_id": None,
                                           "candidates": ["acme_widget"]}
    assert report_filename(report).startswith("openavc-device-audit-10-0-0-50-unidentified-")
    assert "<title>Device audit: 10.0.0.50</title>" in render_summary(report)


# ---------------------------------------------------------------------------
# Recent reports
# ---------------------------------------------------------------------------


def test_the_store_keeps_the_newest_and_refuses_odd_names(tmp_path):
    import os
    import time

    store = ReportStore(tmp_path / "audit_reports", keep=3)
    names = []
    past = time.time() - 100
    for i in range(5):
        saved = store.save("openavc-device-audit-acme-widget-20260925-1200.zip", b"zip%d" % i)
        # Oldest first, each still older than the next save.
        os.utime(store.path(saved), (past + i, past + i))
        names.append(saved)
    assert names[1] == "openavc-device-audit-acme-widget-20260925-1200-2.zip"
    listed = [r["name"] for r in store.list()]
    assert listed == list(reversed(names))[:3]
    assert store.path("../secrets.zip") is None
    assert store.path("report.json") is None
    with pytest.raises(ValueError):
        store.save("../x.zip", b"")
    assert store.delete(listed[0]) is True
    assert store.delete(listed[0]) is False


def test_a_store_given_its_own_name_pattern_keeps_only_those_files(tmp_path):
    import re

    store = ReportStore(tmp_path, name_pattern=re.compile(r"^acme-widget-report-[a-z0-9-]+\.zip$"))
    saved = store.save("acme-widget-report-20260925-1200.zip", b"zip")
    (tmp_path / "openavc-device-audit-acme-widget-20260925-1200.zip").write_bytes(b"audit")
    assert [r["name"] for r in store.list()] == [saved]
    assert store.path("openavc-device-audit-acme-widget-20260925-1200.zip") is None
    with pytest.raises(ValueError):
        store.save("openavc-device-audit-acme-widget-20260925-1200.zip", b"")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_a_saved_report_and_its_folder_are_owner_only_whatever_the_umask(tmp_path):
    folder = tmp_path / "audit_reports"
    folder.mkdir(mode=0o755)
    (folder / "openavc-device-audit-acme-widget-20260925-1100.zip").write_bytes(b"older")
    store = ReportStore(folder)
    previous = os.umask(0o022)
    try:
        saved = store.save("openavc-device-audit-acme-widget-20260925-1200.zip", b"zip")
        replaced = store.replace(saved, b"zip again")
    finally:
        os.umask(previous)

    # The folder too, so a report saved before this held is hidden with it.
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(store.path(saved).stat().st_mode) == 0o600
    assert replaced == saved
    assert stat.S_IMODE(store.path(replaced).stat().st_mode) == 0o600


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_a_start_makes_the_reports_an_earlier_version_left_owner_only():
    from openavc.core import engine_lifecycle
    from openavc.support import problem_report
    from openavc.system_config import get_data_dir

    left = [
        get_data_dir() / "audit_reports" / "openavc-device-audit-acme-widget-20261101-1200.zip",
        get_data_dir() / "problem_reports" / "openavc-problem-report-acme-widget-20261101-1200.zip",
    ]
    for path in left:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o755)
        path.write_bytes(b"zip")
        path.chmod(0o644)
    try:
        steps = [fn for fn, _ in engine_lifecycle._AFTER_SYSTEM_JSON]
        assert engine_lifecycle._make_reports_owner_only in steps
        engine_lifecycle._make_reports_owner_only(None, None)

        for path in left:
            assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
        # Nothing was saved or removed: the reports are as they were.
        assert [r["name"] for r in problem_report.default_store().list()] == [left[1].name]
    finally:
        for path in left:
            path.unlink()


async def test_a_session_saves_its_report_when_it_ends(tmp_path):
    store = ReportStore(tmp_path)
    manager = AuditManager(None)

    async def save(session):
        await save_session_report(session, store)

    manager.add_end_hook(save)
    _, session = await _session(manager)
    first = await save_session_report(session, store)
    await manager.finish(session.id)
    # One file: the save at the end replaced the earlier one.
    assert [r["name"] for r in store.list()] == [first]
    report = json.loads(_files(store.path(first).read_bytes())["report.json"])
    assert report["session"]["status"] == "finished"
    assert report["timeline"][-1]["kind"] == "session.ended"


async def test_a_session_that_never_checked_saves_nothing(tmp_path):
    store = ReportStore(tmp_path)
    manager = AuditManager(None)
    session = await manager.start(AuditTarget(address="10.0.0.50", ip="10.0.0.50"))
    assert await save_session_report(session, store) is None
    await manager.shutdown()
    assert store.list() == []
