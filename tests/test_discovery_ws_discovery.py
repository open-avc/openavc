"""The WS-Discovery scanner: what it asks, where, and what it keeps.

A scan asks for each WS-Discovery type a driver names, one Probe per type
with its own MessageID, and keeps each device's ProbeMatches: the types it
answered for (matched on the local name, whatever prefix the device writes),
its scopes, its service addresses and its endpoint id. Invented devices and
addresses only; the reply below has the shape a camera sends (a prefixed
type, a percent-encoded name, no manufacturer scope).
"""

from __future__ import annotations

import asyncio
import socket

import pytest
from defusedxml.ElementTree import fromstring

from openavc.discovery.result import DiscoveredDevice, merge_device_info
from openavc.discovery.scan_scope import ScanScope
from openavc.discovery.tier_matcher import (
    KIND_WS_DISCOVERY,
    SignalIndex,
    SignalRule,
    TierMatcher,
)
from openavc.discovery.ws_discovery_scanner import (
    MAX_SCOPES_PER_DEVICE,
    MAX_WSD_SOURCES,
    ProbeTargets,
    ProbeType,
    WSDiscoveryResult,
    WSDiscoveryScanner,
    parse_probe_matches,
    probe_envelope,
)

ACME_NS = "http://example.com/acme/discovery"
TRANSMITTER = ProbeType(ACME_NS, "AcmeTransmitter")


def probe_match_reply(
    *,
    types: str = "acme:AcmeTransmitter dev:Device",
    scopes: str = (
        "onvif://www.onvif.org/Profile/Streaming "
        "onvif://www.onvif.org/hardware/W-100 "
        "onvif://www.onvif.org/name/Acme%20W-100 "
        "onvif://www.onvif.org/location/"
    ),
    endpoint: str = "urn:uuid:00000000-0000-4000-8000-000000000001",
    xaddrs: str = "http://10.77.0.20/acme/device_service",
    matches: int = 1,
) -> bytes:
    one = (
        "<d:ProbeMatch>"
        f"<a:EndpointReference><a:Address>{endpoint}</a:Address></a:EndpointReference>"
        f"<d:Types>{types}</d:Types>"
        f"<d:Scopes>{scopes}</d:Scopes>"
        f"<d:XAddrs>{xaddrs}</d:XAddrs>"
        "<d:MetadataVersion>1</d:MetadataVersion>"
        "</d:ProbeMatch>"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
        'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
        f'xmlns:acme="{ACME_NS}">'
        "<s:Header/><s:Body><d:ProbeMatches>"
        + one * matches
        + "</d:ProbeMatches></s:Body></s:Envelope>"
    ).encode()


# -- the question -----------------------------------------------------------


def test_a_probe_names_one_type_in_its_namespace() -> None:
    root = fromstring(probe_envelope(TRANSMITTER))
    ns = {
        "e": "http://www.w3.org/2003/05/soap-envelope",
        "w": "http://schemas.xmlsoap.org/ws/2004/08/addressing",
        "d": "http://schemas.xmlsoap.org/ws/2005/04/discovery",
    }
    assert root.find("e:Header/w:Action", ns).text == (
        "http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe"
    )
    assert root.find("e:Body/d:Probe/d:Types", ns).text == "t:AcmeTransmitter"
    assert f'xmlns:t="{ACME_NS}"' in probe_envelope(TRANSMITTER).decode()


def test_every_probe_has_its_own_message_id() -> None:
    def message_id(envelope: bytes) -> str:
        return fromstring(envelope).find(
            "{http://www.w3.org/2003/05/soap-envelope}Header/"
            "{http://schemas.xmlsoap.org/ws/2004/08/addressing}MessageID"
        ).text

    ids = {message_id(probe_envelope(TRANSMITTER)) for _ in range(5)}
    assert len(ids) == 5
    assert all(i.startswith("urn:uuid:") for i in ids)


def test_a_namespace_cannot_break_out_of_its_attribute() -> None:
    envelope = probe_envelope(ProbeType('http://example.com/"><x/>', "A<B"))
    root = fromstring(envelope)
    assert root is not None
    assert b"<x/>" not in envelope


# -- the answer -------------------------------------------------------------


def test_a_probe_match_is_read_by_local_name() -> None:
    [match] = parse_probe_matches(probe_match_reply())
    assert match.types == ["AcmeTransmitter", "Device"]
    assert "onvif://www.onvif.org/hardware/W-100" in match.scopes
    assert match.xaddrs == ["http://10.77.0.20/acme/device_service"]
    assert match.endpoint_reference == "urn:uuid:00000000-0000-4000-8000-000000000001"


def test_every_probe_match_in_one_reply_is_read() -> None:
    assert len(parse_probe_matches(probe_match_reply(matches=3))) == 3


@pytest.mark.parametrize("data", [
    b"",
    b"not xml at all",
    b"<s:Envelope xmlns:s='http://www.w3.org/2003/05/soap-envelope'><s:Body/></s:Envelope>",
    # Someone else's Probe, heard on the port.
    probe_envelope(TRANSMITTER),
    # A ProbeMatch that says nothing.
    probe_match_reply(types="", scopes=""),
], ids=["empty", "not_xml", "empty_body", "a_probe", "says_nothing"])
def test_anything_but_a_probe_match_is_left_out(data: bytes) -> None:
    assert parse_probe_matches(data) == []


def test_an_entity_expanding_reply_is_refused() -> None:
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">'
        b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><x>&b;</x>'
    )
    assert parse_probe_matches(bomb) == []


def _heard(*replies: bytes, ip: str = "10.77.0.20") -> WSDiscoveryResult:
    scanner = WSDiscoveryScanner([TRANSMITTER], ProbeTargets(unicast=(ip,)))
    for reply in replies:
        scanner.process_reply(reply, ip)
    return scanner.results[ip]


def test_a_device_record_reads_its_scopes() -> None:
    result = _heard(probe_match_reply())
    assert result.scope_fields() == {"hardware": "W-100", "name": "Acme W-100"}
    assert result.to_device_info() == {"device_name": "Acme W-100", "model": "W-100"}


def test_a_device_that_names_its_maker_and_serial_number() -> None:
    result = _heard(probe_match_reply(scopes=(
        "onvif://www.onvif.org/manufacturer/AcmeCorp "
        "onvif://www.onvif.org/hardware/W-100 "
        "onvif://www.onvif.org/SerialNumber/AC0001"
    )))
    assert result.to_device_info() == {
        "model": "W-100", "manufacturer": "AcmeCorp", "serial_number": "AC0001",
    }


def test_answers_for_two_types_add_up_once() -> None:
    result = _heard(
        probe_match_reply(types="acme:AcmeTransmitter"),
        probe_match_reply(types="dev:Device acme:AcmeTransmitter"),
    )
    assert result.types == ["AcmeTransmitter", "Device"]
    assert result.scopes.count("onvif://www.onvif.org/hardware/W-100") == 1


def test_one_device_cannot_grow_its_record_without_bound() -> None:
    many = " ".join(f"urn:acme:scope:{i}" for i in range(MAX_SCOPES_PER_DEVICE + 40))
    result = _heard(probe_match_reply(scopes=many))
    assert len(result.scopes) == MAX_SCOPES_PER_DEVICE


def test_distinct_senders_are_capped() -> None:
    scanner = WSDiscoveryScanner([TRANSMITTER], ProbeTargets(multicast_via=("10.77.0.5",)))
    for i in range(MAX_WSD_SOURCES + 10):
        scanner.process_reply(probe_match_reply(), f"10.{i // 250}.{i % 250}.1")
    assert len(scanner.results) == MAX_WSD_SOURCES


def test_a_failing_callback_does_not_lose_the_answer() -> None:
    def broken(ip: str, message: dict) -> None:
        raise RuntimeError("caller's bug")

    scanner = WSDiscoveryScanner(
        [TRANSMITTER], ProbeTargets(unicast=("10.77.0.20",)), on_message=broken,
    )
    scanner.process_reply(probe_match_reply(), "10.77.0.20")
    assert "10.77.0.20" in scanner.results


# -- what a match reads -------------------------------------------------------


def test_one_record_per_type_answered_for() -> None:
    records = _heard(probe_match_reply()).to_evidence_records()
    assert [(r.source, r.data["kind"], r.data["source_id"]) for r in records] == [
        ("ws_discovery:AcmeTransmitter", KIND_WS_DISCOVERY, "AcmeTransmitter"),
        ("ws_discovery:Device", KIND_WS_DISCOVERY, "Device"),
    ]
    assert records[0].data["txt"] == {"hardware": "W-100", "name": "Acme W-100"}
    assert records[0].data["model"] == "W-100"
    assert "manufacturer" not in records[0].data
    assert "onvif://www.onvif.org/hardware/W-100" in records[0].data["scopes"]
    # The type asked for carries the namespace it was asked in; one the
    # device also answered for, never asked, carries none.
    assert records[0].data["namespace"] == ACME_NS
    shared = {k: v for k, v in records[0].data.items() if k != "namespace"}
    assert records[1].data == {**shared, "source_id": "Device"}


def test_the_serial_and_mac_the_device_names_are_kept_as_heard() -> None:
    scopes = (
        "onvif://www.onvif.org/hardware/W-100 "
        "onvif://www.onvif.org/SerialNumber/ACME0042 "
        "onvif://www.onvif.org/MacAddress/00:11:22:33:44:55"
    )
    record = _heard(probe_match_reply(scopes=scopes)).to_evidence_records()[0]
    assert record.data["serial_number"] == "ACME0042"
    assert record.data["mac_address"] == "00:11:22:33:44:55"


def _matcher(*rules: SignalRule) -> TierMatcher:
    index = SignalIndex()
    index.add_rules(rules)
    return TierMatcher(index)


def test_a_driver_naming_the_type_identifies_the_device() -> None:
    device = DiscoveredDevice(ip="10.77.0.20")
    device.evidence_log.extend(_heard(probe_match_reply()).to_evidence_records())
    match = _matcher(SignalRule.for_ws_discovery("acme_widget", "AcmeTransmitter")).match(device.evidence_log)
    assert match.state == "identified"
    assert match.driver_id == "acme_widget"


def test_a_hardware_filter_picks_its_model() -> None:
    device = DiscoveredDevice(ip="10.77.0.20")
    device.evidence_log.extend(_heard(probe_match_reply()).to_evidence_records())
    match = _matcher(
        SignalRule.for_ws_discovery("acme_w100", "AcmeTransmitter", {"hardware": "w-100"}),
        SignalRule.for_ws_discovery("acme_w200", "AcmeTransmitter", {"hardware": "W-200"}),
    ).match(device.evidence_log)
    assert match.driver_id == "acme_w100"


def test_the_maker_a_device_names_feeds_the_vendor_aliases() -> None:
    from openavc.discovery.tier_matcher import extract_vendor_strings

    result = _heard(probe_match_reply(scopes="onvif://www.onvif.org/manufacturer/AcmeCorp"))
    strings = extract_vendor_strings(result.to_evidence_records())
    assert [ev.data["value"] for ev in strings] == ["acmecorp"]


def test_what_the_answer_says_fills_the_device_record() -> None:
    device = DiscoveredDevice(ip="10.77.0.20")
    merge_device_info(device, _heard(probe_match_reply()).to_device_info(), "ws_discovery")
    assert (device.model, device.device_name) == ("W-100", "Acme W-100")


# -- where the question goes --------------------------------------------------


def test_an_interface_on_a_scanned_subnet_asks_the_group() -> None:
    scope = ScanScope(("10.77.0.0/24",))
    assert scope.ws_discovery_targets(["10.77.0.5", "192.0.2.9"]) == (("10.77.0.5",), ())


def test_one_address_elsewhere_is_asked_directly() -> None:
    scope = ScanScope(("10.88.0.20/32",))
    assert scope.ws_discovery_targets(["10.77.0.5"]) == ((), ("10.88.0.20",))


def test_a_small_subnet_elsewhere_is_asked_host_by_host() -> None:
    scope = ScanScope(("10.77.0.0/24", "10.88.0.0/30"))
    assert scope.ws_discovery_targets(["10.77.0.5"]) == (
        ("10.77.0.5",), ("10.88.0.1", "10.88.0.2"),
    )


def test_a_wide_range_elsewhere_is_not_asked() -> None:
    scope = ScanScope(("10.88.0.0/23",))
    assert scope.ws_discovery_targets(["10.77.0.5"]) == ((), ())


def test_with_no_interface_to_judge_by_the_group_is_asked() -> None:
    from openavc.discovery.multicast import ANY_INTERFACE

    scope = ScanScope(("10.77.0.0/24",))
    assert scope.ws_discovery_targets([ANY_INTERFACE]) == ((ANY_INTERFACE,), ())


def test_targets_name_every_send() -> None:
    targets = ProbeTargets(multicast_via=("10.77.0.5",), unicast=("10.88.0.20",))
    assert targets.destinations() == [
        ("10.77.0.5", ("239.255.255.250", 3702)),
        (None, ("10.88.0.20", 3702)),
    ]


# -- the whole exchange, on this computer --------------------------------------


@pytest.fixture
def responder():
    """A stand-in camera on 127.0.0.1 that answers each Probe it hears with
    a ProbeMatch, and records what it heard."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.setblocking(False)
    heard: list[bytes] = []
    yield sock, heard
    sock.close()


async def _answer(sock: socket.socket, heard: list[bytes], count: int) -> None:
    loop = asyncio.get_running_loop()
    for _ in range(count):
        data, addr = await loop.sock_recvfrom(sock, 65535)
        heard.append(data)
        await loop.sock_sendto(sock, probe_match_reply(), addr)


async def test_a_scan_asks_once_per_type_and_keeps_the_answers(responder) -> None:
    sock, heard = responder
    port = sock.getsockname()[1]
    receiver = ProbeType("http://example.com/acme/other", "AcmeReceiver")
    scanner = WSDiscoveryScanner(
        [TRANSMITTER, receiver, TRANSMITTER],
        ProbeTargets(unicast=("127.0.0.1",), port=port),
        control_ip="127.0.0.1",
    )
    answering = asyncio.create_task(_answer(sock, heard, 2))
    results = await scanner.scan(timeout=1.0)
    await asyncio.wait_for(answering, 1.0)
    assert len(heard) == 2
    assert {b"t:AcmeTransmitter" in h for h in heard} == {True, False}
    assert results["127.0.0.1"].types == ["AcmeTransmitter", "Device"]
    assert scanner.env_error is None


async def test_with_no_type_named_nothing_is_sent(responder) -> None:
    sock, heard = responder
    scanner = WSDiscoveryScanner(
        [], ProbeTargets(unicast=("127.0.0.1",), port=sock.getsockname()[1]),
    )
    assert await scanner.scan(timeout=0.3) == {}
    await asyncio.sleep(0.1)
    with pytest.raises(BlockingIOError):
        sock.recvfrom(65535)
    assert scanner.env_error is None


async def test_the_probes_leave_from_the_chosen_adapter(responder, monkeypatch) -> None:
    from openavc.discovery import ws_discovery_scanner

    bound: list[str] = []
    real = ws_discovery_scanner._create_probe_socket

    def recording(bind_ip: str) -> socket.socket:
        sock = real(bind_ip)
        bound.append(sock.getsockname()[0])
        return sock

    monkeypatch.setattr(ws_discovery_scanner, "_create_probe_socket", recording)
    sock, heard = responder
    scanner = WSDiscoveryScanner(
        [TRANSMITTER], ProbeTargets(unicast=("127.0.0.1",), port=sock.getsockname()[1]),
        control_ip="127.0.0.1",
    )
    answering = asyncio.create_task(_answer(sock, heard, 1))
    await scanner.scan(timeout=0.5)
    await asyncio.wait_for(answering, 1.0)
    assert bound == ["127.0.0.1"]


async def test_a_stop_ends_the_listen(responder) -> None:
    sock, _ = responder
    scanner = WSDiscoveryScanner(
        [TRANSMITTER], ProbeTargets(unicast=("127.0.0.1",), port=sock.getsockname()[1]),
        control_ip="127.0.0.1",
    )
    task = asyncio.create_task(scanner.scan(timeout=30.0))
    await asyncio.sleep(0.2)
    await scanner.stop()
    await asyncio.wait_for(task, 2.0)


async def test_a_socket_that_cannot_open_is_a_warning(monkeypatch) -> None:
    from openavc.discovery import ws_discovery_scanner

    def no_socket(bind_ip: str):
        raise OSError("address not available")

    monkeypatch.setattr(ws_discovery_scanner, "_create_probe_socket", no_socket)
    scanner = WSDiscoveryScanner([TRANSMITTER], ProbeTargets(unicast=("127.0.0.1",)))
    assert await scanner.scan(timeout=0.1) == {}
    assert scanner.env_error == "WS-Discovery scanner unavailable: address not available"
