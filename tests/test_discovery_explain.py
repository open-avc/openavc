"""Which drivers a device's signals point at, and one driver's declared
signals judged against what a device showed.

``explain_matches`` lists every driver each signal points at and picks no
winner. ``evaluate_driver_signals`` says of each declared signal whether the
device matched it, did not (and what it said instead), or was never seen
doing that kind of thing. Both ask the matcher's own lookups, so they agree
with a scan.
"""

from __future__ import annotations

import asyncio

from openavc.discovery.explain import (
    MATCHED,
    NOT_MATCHED,
    NOT_OBSERVED,
    DeviceObservations,
    evaluate_driver_signals,
    explain_matches,
)
from openavc.discovery.hints import build_signal_index, parse_driver_discovery
from openavc.discovery.port_scanner import PORT_FILTERED, PORT_OPEN, PORT_REFUSED
from openavc.discovery.probe_runner import (
    MISS_FOLLOW_UP,
    ProbeObservation,
    RateLimiter,
    observe_tcp_active_probe,
    observe_udp_probe,
)
from openavc.discovery.result import DeviceState
from openavc.discovery.tier_matcher import (
    DriverProfile,
    SignalIndex,
    SignalRule,
    TierMatcher,
    evidence_active_probe,
    evidence_amx_ddp,
    evidence_hostname,
    evidence_mdns,
    evidence_open_port,
    evidence_oui,
    evidence_snmp_pen,
)


def _hint(driver_id: str, **discovery):
    return parse_driver_discovery({
        "id": driver_id,
        "name": driver_id.replace("_", " ").title(),
        "manufacturer": "Acme",
        "category": "audio",
        "transport": "tcp",
        "discovery": discovery,
    })


def _by_kind(checks, kind):
    found = [c for c in checks if c.kind == kind]
    assert len(found) == 1, [c.kind for c in checks]
    return found[0]


async def _tcp_server(replies: list[bytes]):
    """Loopback TCP server: after each read, send the next reply."""
    async def handle(reader, writer):
        for reply in replies:
            try:
                await asyncio.wait_for(reader.read(1024), timeout=1.0)
            except asyncio.TimeoutError:
                pass
            writer.write(reply)
            await writer.drain()
        await asyncio.sleep(0.3)
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


# ---------------------------------------------------------------------------
# explain_matches
# ---------------------------------------------------------------------------


class TestExplainMatches:
    def test_two_drivers_fingerprinting_one_device_are_both_listed(self):
        # Two drivers whose TCP probes both matched the same device: explain
        # lists both in the order the matcher offers them, the same way in
        # either log order.
        index = build_signal_index([
            _hint("acme_widget", tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME"}),
            _hint("bolt_panel", tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME"}),
        ])
        a = evidence_active_probe("custom_acme_widget_tcp", {"text": "ACME 3000"}, port=5000)
        b = evidence_active_probe("custom_bolt_panel_tcp", {"text": "ACME 3000"}, port=5000)
        matcher = TierMatcher(index=index)
        for log in ([a, b], [b, a]):
            verdict = matcher.match(log)
            explained = explain_matches(log, matcher)
            assert explained.strong_drivers() == ["acme_widget", "bolt_panel"]
            assert [verdict.driver_id, *verdict.alternatives] == explained.strong_drivers()
            assert list(explained.drivers()) == ["acme_widget", "bolt_panel"]

    def test_a_shared_service_two_filters_both_satisfied(self):
        index = SignalIndex()
        index.add_rule(SignalRule.for_mdns("acme_widget", "_http._tcp", {"model": "W3000"}))
        index.add_rule(SignalRule.for_mdns(
            "acme_widget_pro", "_http._tcp", {"model": "W3000", "vendor": "acme"},
        ))
        ev = evidence_mdns("_http._tcp", {"model": "W3000", "vendor": "acme"})
        rules = index.find_strong_all("mdns", "_http._tcp.", ev.data["txt"])
        assert [r.driver_id for r in rules] == ["acme_widget_pro", "acme_widget"]
        # find_strong keeps returning the most specific, which the matcher puts first.
        assert index.find_strong("mdns", "_http._tcp.", ev.data["txt"]).driver_id == "acme_widget_pro"
        explained = explain_matches([ev], TierMatcher(index))
        assert explained.signals[0].drivers == ["acme_widget_pro", "acme_widget"]

    def test_two_amx_globs_both_match(self):
        index = SignalIndex()
        index.add_rule(SignalRule.for_amx_ddp("acme_widget", "Acme", "Widget*"))
        index.add_rule(SignalRule.for_amx_ddp("acme_widget_3k", "Acme", "Widget3*"))
        ev = evidence_amx_ddp("Acme", "Widget3000")
        explained = explain_matches([ev], TierMatcher(index))
        assert explained.signals[0].drivers == ["acme_widget_3k", "acme_widget"]

    def test_strong_first_then_soft_and_unclaimed_signals_kept(self):
        index = build_signal_index([
            _hint("acme_widget", mdns=["_acme-ctl._tcp"], oui=["00:11:22"]),
            _hint("acme_panel", oui=["00:11:22"], port_open=[4352]),
        ])
        log = [
            evidence_oui("00:11:22:33:44:55"),
            evidence_mdns("_http._tcp"),        # nobody claims it
            evidence_mdns("_acme-ctl._tcp"),
            evidence_open_port(4352),
        ]
        explained = explain_matches(log, TierMatcher(index))
        drivers = explained.drivers()
        assert list(drivers) == ["acme_widget", "acme_panel"]
        assert drivers["acme_widget"] == ["mdns:_acme-ctl._tcp.", "oui:00:11:22"]
        assert drivers["acme_panel"] == ["oui:00:11:22", "open_port:4352"]
        assert explained.strong_drivers() == ["acme_widget"]
        assert [s.source for s in explained.unclaimed()] == ["mdns:_http._tcp."]

    def test_a_repeated_host_name_is_listed_once(self):
        # A scan records one host-name record per matching pattern.
        index = build_signal_index([
            _hint("acme_widget", hostname=["^widget-"]),
            _hint("acme_panel", hostname=["-3000$"]),
        ])
        log = [
            evidence_hostname("widget-3000", matched_pattern="^widget-"),
            evidence_hostname("widget-3000", matched_pattern="-3000$"),
        ]
        explained = explain_matches(log, TierMatcher(index))
        assert len(explained.signals) == 1
        assert explained.signals[0].source == "hostname:widget-3000"
        assert explained.signals[0].drivers == ["acme_widget", "acme_panel"]

    def test_soft_only_device_agrees_with_the_possible_verdict(self):
        index = build_signal_index([
            _hint("acme_widget", snmp_pen=99999),
            _hint("acme_panel", snmp_pen=99999),
        ])
        log = [evidence_snmp_pen(99999)]
        matcher = TierMatcher(index=index)
        verdict = matcher.match(log)
        assert verdict.state == DeviceState.POSSIBLE
        explained = explain_matches(log, matcher)
        assert explained.strong_drivers() == []
        assert set(explained.drivers()) == set(verdict.candidates)

    def test_to_dict_is_plain_data(self):
        index = build_signal_index([_hint("acme_widget", mdns=["_acme-ctl._tcp"])])
        view = explain_matches([evidence_mdns("_acme-ctl._tcp")], TierMatcher(index)).to_dict()
        assert view["strong_drivers"] == ["acme_widget"]
        assert view["signals"][0]["tier"] == "passive_listener"
        assert view["drivers"] == {"acme_widget": ["mdns:_acme-ctl._tcp."]}


class TestStrongDriversInTheMatchersOrder:
    """The drivers a strong signal identifies are listed in the order the
    matcher offers them: the identification first, then its alternatives."""

    def test_the_identified_driver_leads_a_shared_protocol_heard_earlier(self):
        # The shared protocol answered an announcement, an earlier kind of
        # signal than the maker's own probe; the maker's driver identifies it.
        index = SignalIndex()
        index.add_rule(SignalRule.for_mdns("acme_protocol", "_acme-proto._tcp", generic=True))
        index.add_rule(SignalRule.for_active_probe("acme_widget", "custom_acme_widget_tcp"))
        log = [
            evidence_mdns("_acme-proto._tcp"),
            evidence_active_probe("custom_acme_widget_tcp", {"text": "ACME"}, port=5000),
        ]
        matcher = TierMatcher(index)
        verdict = matcher.match(log)

        explained = explain_matches(log, matcher)

        assert [verdict.driver_id, *verdict.alternatives] == ["acme_widget", "acme_protocol"]
        assert explained.strong_drivers() == ["acme_widget", "acme_protocol"]
        assert list(explained.drivers()) == ["acme_widget", "acme_protocol"]

    def test_a_tie_goes_to_the_driver_of_the_kind_the_device_reported(self):
        # Two makers' probes answered alike; the device's own report names a
        # projector, so the projector driver leads, as the matcher has it.
        index = SignalIndex()
        index.add_rule(SignalRule.for_active_probe("acme_projector", "custom_acme_projector_tcp"))
        index.add_rule(SignalRule.for_active_probe("acme_display", "custom_acme_display_tcp"))
        log = [
            evidence_active_probe("custom_acme_display_tcp", {"raw": "ACMECONTROL 1"}, port=1024),
            evidence_active_probe("custom_acme_projector_tcp", {"raw": "ACMECONTROL 1"}, port=1024),
            evidence_active_probe("custom_report_tcp", {"category": "projector"}, port=4352),
        ]
        matcher = TierMatcher(index, profiles={
            "acme_projector": DriverProfile(category="projector"),
            "acme_display": DriverProfile(category="display"),
        })

        explained = explain_matches(log, matcher)

        assert matcher.match(log).driver_id == "acme_projector"
        assert explained.strong_drivers() == ["acme_projector", "acme_display"]

    def test_a_peer_a_hint_named_leads_the_identification_and_is_no_strong_driver(self):
        # Only shared protocols answered and a host name points at a maker's
        # driver with no fingerprint: that driver leads the identification,
        # and the strong drivers keep the order it offers them in after it.
        index = SignalIndex()
        index.add_rule(SignalRule.for_active_probe(
            "acme_protocol", "custom_acme_protocol_tcp", generic=True,
        ))
        index.add_rule(SignalRule.for_active_probe(
            "bolt_protocol", "custom_bolt_protocol_tcp", generic=True,
        ))
        index.add_rule(SignalRule.for_hostname("acme_peer", "^peer-"))
        log = [
            evidence_active_probe("custom_bolt_protocol_tcp", {"text": "OK"}, port=5000),
            evidence_active_probe("custom_acme_protocol_tcp", {"text": "OK"}, port=5000),
            evidence_hostname("peer-1", matched_pattern="^peer-"),
        ]
        matcher = TierMatcher(index)
        verdict = matcher.match(log)

        explained = explain_matches(log, matcher)

        assert [verdict.driver_id, *verdict.alternatives] == [
            "acme_peer", "acme_protocol", "bolt_protocol",
        ]
        assert explained.strong_drivers() == ["acme_protocol", "bolt_protocol"]
        assert list(explained.drivers()) == ["acme_protocol", "bolt_protocol", "acme_peer"]


# ---------------------------------------------------------------------------
# evaluate_driver_signals
# ---------------------------------------------------------------------------


class TestPassiveFingerprints:
    HINT = _hint("acme_widget", mdns=[{"service": "_http._tcp", "txt": {"model": "W3000"}}])

    def test_matched(self):
        seen = DeviceObservations(evidence=[evidence_mdns("_http._tcp", {"model": "W3000"})])
        check = _by_kind(evaluate_driver_signals(self.HINT, seen), "mdns")
        assert check.status == MATCHED and check.strong

    def test_the_right_service_with_the_wrong_txt_says_what_it_carried(self):
        seen = DeviceObservations(evidence=[
            evidence_mdns("_http._tcp", {"model": "W2000"}),
            evidence_mdns("_printer._tcp"),
        ])
        check = _by_kind(evaluate_driver_signals(self.HINT, seen), "mdns")
        assert check.status == NOT_MATCHED
        assert check.observed == ["_http._tcp. (model=W2000)", "_printer._tcp. (no model)"]
        assert "model=W3000" in check.detail

    def test_an_instance_pattern_is_judged_on_the_announced_name(self):
        hint = _hint("acme_hub", mdns=[{"service": "_acme-ctl._tcp", "instance_pattern": "^AcmeHub"}])
        hit = _by_kind(evaluate_driver_signals(hint, DeviceObservations(
            evidence=[evidence_mdns("_acme-ctl._tcp", instance_name="AcmeHub0311")])), "mdns")
        miss = _by_kind(evaluate_driver_signals(hint, DeviceObservations(
            evidence=[evidence_mdns("_acme-ctl._tcp", instance_name="AcmeMic7")])), "mdns")
        assert hit.status == MATCHED
        assert hit.declared == "_acme-ctl._tcp. named like ^AcmeHub"
        assert miss.status == NOT_MATCHED
        assert miss.observed == ["_acme-ctl._tcp. (named AcmeMic7)"]

    def test_no_mdns_at_all_is_not_observed(self):
        seen = DeviceObservations(evidence=[evidence_oui("00:11:22:33:44:55")])
        check = _by_kind(evaluate_driver_signals(self.HINT, seen), "mdns")
        assert check.status == NOT_OBSERVED and check.observed == []

    def test_amx_beacon(self):
        hint = _hint("acme_widget", amx_ddp=[{"make": "Acme", "model_pattern": "Widget*"}])
        hit = evaluate_driver_signals(hint, DeviceObservations(evidence=[evidence_amx_ddp("Acme", "Widget3000")]))
        miss = evaluate_driver_signals(hint, DeviceObservations(evidence=[evidence_amx_ddp("Acme", "Panel10")]))
        assert hit[0].status == MATCHED
        assert miss[0].status == NOT_MATCHED and miss[0].observed == ["Acme/Panel10"]

    def test_ws_discovery_type(self):
        from openavc.discovery.ws_discovery_scanner import ProbeMatch, WSDiscoveryResult

        def answered(*types: str, hardware: str) -> list:
            result = WSDiscoveryResult(ip="10.77.0.20")
            result.add(ProbeMatch(
                types=list(types), scopes=[f"onvif://www.onvif.org/hardware/{hardware}"],
            ))
            return result.to_evidence_records()

        hint = _hint("acme_widget", ws_discovery=[{
            "type": "AcmeTransmitter", "namespace": "http://example.com/acme",
            "hardware": "W-100",
        }])
        hit = evaluate_driver_signals(
            hint, DeviceObservations(evidence=answered("AcmeTransmitter", hardware="W-100")),
        )
        miss = evaluate_driver_signals(
            hint, DeviceObservations(evidence=answered("AcmeTransmitter", "Device", hardware="W-200")),
        )
        silent = evaluate_driver_signals(hint, DeviceObservations(evidence=[]))
        assert hit[0].status == MATCHED and hit[0].strong
        assert hit[0].declared == "AcmeTransmitter with hardware=W-100"
        assert miss[0].status == NOT_MATCHED
        assert miss[0].observed == [
            "AcmeTransmitter (hardware=W-200)", "Device (hardware=W-200)",
        ]
        assert silent[0].status == NOT_OBSERVED
        assert silent[0].detail == "No WS-Discovery answer was heard from the device."


class TestProbes:
    async def test_a_miss_says_what_was_sent_expected_and_replied(self):
        hint_block = {"port": 0, "send_ascii": "ID?\r", "expect_regex": "^ACME", "timeout_ms": 1500}
        server, port = await _tcp_server([b"HELLO FROM SOMETHING ELSE\r\n"])
        hint = _hint("acme_widget", tcp_probe={**hint_block, "port": port})
        async with server:
            obs = await observe_tcp_active_probe(hint.tcp_probe, target="127.0.0.1", source_ip="")
        check = _by_kind(
            evaluate_driver_signals(hint, DeviceObservations(probes=[obs], port_states={port: PORT_OPEN})),
            "probe",
        )
        assert check.status == NOT_MATCHED
        assert check.detail == (
            f'Sent "ID?\\r" to TCP port {port}, expected regex:^ACME; '
            'the device replied "HELLO FROM SOMETHING ELSE\\r\\n".'
        )
        assert check.probes == [obs]
        assert check.to_dict()["probes"][0]["reply"]["text"].startswith("HELLO")

    async def test_a_match(self):
        server, port = await _tcp_server([b"ACME WIDGET 3000\r\n"])
        hint = _hint("acme_widget", tcp_probe={
            "port": port, "send_ascii": "ID?\r", "expect_regex": "^ACME", "timeout_ms": 1500,
        })
        async with server:
            obs = await observe_tcp_active_probe(hint.tcp_probe, target="127.0.0.1", source_ip="")
        check = evaluate_driver_signals(hint, DeviceObservations(probes=[obs]))[0]
        assert check.status == MATCHED
        assert check.observed == ['"ACME WIDGET 3000\\r\\n"']

    async def test_udp_silence_is_a_miss_not_a_blind_spot(self):
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol, local_addr=("127.0.0.1", 0),
        )
        port = transport.get_extra_info("sockname")[1]
        hint = _hint("acme_widget", udp_probe={
            "port": port, "send_hex": "0001", "expect_regex": "^ACME", "timeout_ms": 300,
        })
        try:
            observations = await observe_udp_probe(
                hint.udp_probe, targets=["127.0.0.1"], source_ip="127.0.0.1",
                rate_limiter=RateLimiter(100.0),
            )
        finally:
            transport.close()
        check = evaluate_driver_signals(hint, DeviceObservations(probes=observations))[0]
        assert check.kind == "broadcast"
        assert check.status == NOT_MATCHED
        assert check.detail == f"Sent hex 00 01 to UDP port {port}; the device did not reply."

    def test_a_closed_port_is_a_miss_and_an_unscanned_one_is_not_observed(self):
        hint = _hint("acme_widget", tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME"})
        refused = evaluate_driver_signals(hint, DeviceObservations(port_states={5000: PORT_REFUSED}))[0]
        assert refused.status == NOT_MATCHED
        assert refused.detail == "TCP port 5000 was refused, so the probe was not sent."
        unscanned = evaluate_driver_signals(hint, DeviceObservations())[0]
        assert unscanned.status == NOT_OBSERVED
        assert unscanned.detail == "The TCP probe on port 5000 was not sent."

    def test_a_failed_then_step_names_both_halves(self):
        hint = _hint("acme_widget", tcp_probe={
            "port": 5000, "send_ascii": "ID?\r", "expect": "ACME",
            "then": {"send_ascii": "BIG?\r", "expect_silence": True, "timeout_ms": 500},
        })
        obs = ProbeObservation(
            probe_id="custom_acme_widget_tcp", kind="tcp", port=5000, target="192.0.2.10",
            sent=b"ID?\r", reply=b"ACME\r\n", follow_up_sent=b"BIG?\r",
            follow_up_reply=b"OK\r\n", follow_up_ok=False, miss=MISS_FOLLOW_UP,
        )
        check = evaluate_driver_signals(hint, DeviceObservations(probes=[obs]))[0]
        assert check.status == NOT_MATCHED
        assert check.declared.endswith('then send "BIG?\\r", expect silence')
        assert check.detail == (
            'Sent "ID?\\r" to TCP port 5000 and the first reply matched; then sent '
            '"BIG?\\r", expected silence, and the device replied "OK\\r\\n".'
        )

    def test_a_scan_match_without_an_exchange_still_counts(self):
        hint = _hint("acme_widget", tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME"})
        ev = evidence_active_probe("custom_acme_widget_tcp", {"text": "ACME 3000"}, port=5000)
        check = evaluate_driver_signals(hint, DeviceObservations(evidence=[ev]))[0]
        assert check.status == MATCHED

    def test_a_manufacturer_the_driver_supplies_is_not_called_the_devices(self):
        hint = _hint(
            "acme_widget",
            tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME",
                       "extract_manufacturer": "Acme Corp"},
            manufacturer_alias=["Acme Corp"],
        )
        ev = evidence_active_probe(
            "custom_acme_widget_tcp", {"text": "ACME 3000", "manufacturer": "Acme Corp"},
            port=5000, driver_supplied=["manufacturer"],
        )
        check = _by_kind(evaluate_driver_signals(hint, DeviceObservations(evidence=[ev])),
                         "vendor_string")
        assert check.status == MATCHED
        assert check.detail == (
            "The driver's probe names the manufacturer Acme Corp when it matches; "
            "it is not read from the device's reply."
        )
        # Said by the device itself, it is the device's.
        ev = evidence_active_probe(
            "custom_acme_widget_tcp", {"text": "ACME 3000", "manufacturer": "Acme Corp"}, port=5000,
        )
        check = _by_kind(evaluate_driver_signals(hint, DeviceObservations(evidence=[ev])),
                         "vendor_string")
        assert check.detail == "The device's manufacturer name is Acme Corp."

    def test_a_manufacturer_another_drivers_probe_supplies_names_that_driver(self):
        """Two drivers share a manufacturer alias and only acme_widget's probe
        matched: under acme_gadget the line says whose probe named it."""
        gadget = _hint("acme_gadget", manufacturer_alias=["Acme Corp"])
        ev = evidence_active_probe(
            "custom_acme_widget_tcp", {"text": "ACME 3000", "manufacturer": "Acme Corp"},
            port=5000, driver_supplied=["manufacturer"],
        )
        ev.data["supplied_by"] = "acme_widget"
        observed = DeviceObservations(evidence=[ev])
        check = _by_kind(evaluate_driver_signals(gadget, observed), "vendor_string")
        assert check.status == MATCHED
        assert check.detail == (
            "Another driver's probe names the manufacturer Acme Corp when it matches; "
            "it is not read from the device's reply."
        )
        check = _by_kind(
            evaluate_driver_signals(gadget, observed, driver_names={"acme_widget": "Acme Widget"}),
            "vendor_string",
        )
        assert check.detail == (
            "The Acme Widget driver's probe names the manufacturer Acme Corp when it matches; "
            "it is not read from the device's reply."
        )
        # Under the driver whose probe it was, it is that driver's own.
        widget = _hint(
            "acme_widget",
            tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME",
                       "extract_manufacturer": "Acme Corp"},
            manufacturer_alias=["Acme Corp"],
        )
        check = _by_kind(
            evaluate_driver_signals(widget, observed, driver_names={"acme_widget": "Acme Widget"}),
            "vendor_string",
        )
        assert check.detail.startswith("The driver's probe names the manufacturer Acme Corp")

    def test_a_probe_writes_its_bytes_as_hex_pairs(self):
        hint = _hint("acme_widget", tcp_probe={
            "port": 5000, "send_hex": "AA0B01000C", "expect_hex": "AAFF",
        })
        [check] = evaluate_driver_signals(hint, DeviceObservations())
        assert check.declared == "TCP port 5000, send hex aa 0b 01 00 0c, expect hex aa ff"

    def test_the_companion_is_one_check(self):
        hint = _hint("acme_widget", python="acme_widget_discovery.py")
        [check] = evaluate_driver_signals(hint, DeviceObservations())
        assert check.kind == "companion" and check.status == NOT_OBSERVED
        ev = evidence_active_probe("custom_acme_widget_companion_tcp", {"model": "W3000"})
        [check] = evaluate_driver_signals(hint, DeviceObservations(evidence=[ev]))
        assert check.status == MATCHED

    def test_a_companion_that_never_ran_is_not_a_negative(self):
        hint = _hint("acme_widget", python="acme_widget_discovery.py")

        def detail(ran):
            [check] = evaluate_driver_signals(hint, DeviceObservations(companions_run=ran))
            assert check.status == NOT_OBSERVED
            return check.detail

        assert detail(None) == "The driver's Python companion was not run."
        # Not installed: its companion is not loaded, so it never ran.
        assert detail(frozenset({"acme_panel"})) == (
            "The driver's Python companion did not run: a scan runs one only for an "
            "installed driver."
        )
        assert detail(frozenset({"acme_widget"})) == (
            "The driver's Python companion reported nothing about the device."
        )


class TestHints:
    def test_open_port_three_ways(self):
        hint = _hint("acme_widget", port_open=[4352])
        opened = evaluate_driver_signals(hint, DeviceObservations(port_states={4352: PORT_OPEN}))[0]
        filtered = evaluate_driver_signals(hint, DeviceObservations(port_states={4352: PORT_FILTERED}))[0]
        unscanned = evaluate_driver_signals(hint, DeviceObservations(port_states={23: PORT_OPEN}))[0]
        assert opened.status == MATCHED
        assert filtered.status == NOT_MATCHED and filtered.detail == "TCP port 4352 was filtered."
        assert unscanned.status == NOT_OBSERVED

    def test_manufacturer_name_is_lifted_from_a_probe_reply(self):
        # A scan derives manufacturer strings in its last phase; the check
        # derives them the same way from the evidence it is handed.
        hint = _hint("acme_widget", manufacturer_alias=["Acme Corp"])
        ev = evidence_active_probe("custom_other_tcp", {"text": "x", "manufacturer": "ACME CORP"})
        check = evaluate_driver_signals(hint, DeviceObservations(evidence=[ev]))[0]
        assert check.status == MATCHED and check.observed == ["ACME CORP"]
        none = evaluate_driver_signals(hint, DeviceObservations())[0]
        assert none.status == NOT_OBSERVED

    def test_oui_pen_and_hostname(self):
        hint = _hint("acme_widget", oui=["00:11:22"], snmp_pen=99999, hostname=["^widget-"])
        seen = DeviceObservations(evidence=[
            evidence_oui("AA:BB:CC:00:00:01", vendor="Other Co"),
            evidence_snmp_pen(99999),
            evidence_hostname("widget-3000"),
        ])
        checks = evaluate_driver_signals(hint, seen)
        oui = _by_kind(checks, "oui")
        assert oui.status == NOT_MATCHED and oui.observed == ["aa:bb:cc (Other Co)"]
        assert _by_kind(checks, "snmp_pen").status == MATCHED
        assert _by_kind(checks, "hostname").status == MATCHED
        assert not any(c.strong for c in checks)

    def test_a_medium_block_is_judged_on_the_macs_prefix_of_its_length(self):
        hint = _hint("acme_widget", oui=["00:11:22:4"])
        [inside] = evaluate_driver_signals(hint, DeviceObservations(evidence=[
            evidence_oui("00:11:22:4a:bb:cc"),
        ]))
        assert inside.status == MATCHED and inside.declared == "MAC address prefix 00:11:22:4"
        [outside] = evaluate_driver_signals(hint, DeviceObservations(evidence=[
            evidence_oui("00:11:22:5a:bb:cc"),
        ]))
        assert outside.status == NOT_MATCHED
        assert outside.detail == "The device's MAC address prefix is 00:11:22:5."

    def test_an_unseen_host_name_says_which_names_count(self):
        hint = _hint("acme_widget", hostname=["^widget-"])
        [check] = evaluate_driver_signals(hint, DeviceObservations())
        assert check.status == NOT_OBSERVED
        assert check.detail == (
            "No reverse-DNS, NetBIOS or mDNS host name was found for the device."
        )

    def test_every_declaration_gets_one_check_in_rule_order(self):
        hint = _hint(
            "acme_widget",
            mdns=["_acme-ctl._tcp"],
            tcp_probe={"port": 5000, "send_ascii": "ID?\r", "expect": "ACME", "cross_vendor": True},
            snmp_pen=99999, oui=["00:11:22"], port_open=[4352],
        )
        checks = evaluate_driver_signals(hint, DeviceObservations())
        assert [c.kind for c in checks] == ["mdns", "probe", "snmp_pen", "oui", "open_port"]
        assert _by_kind(checks, "probe").cross_vendor is True
        assert all(c.status == NOT_OBSERVED for c in checks)
