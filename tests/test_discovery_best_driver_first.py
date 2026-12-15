"""Best-driver-first matching.

When a *generic* strong-tier probe (PJLink, unfiltered ONVIF) wins the
strong-tier race, the matcher consults enrichment soft signals for a
vendor-specific driver. If found, the vendor driver becomes the primary
identification and the generic driver demotes to a trailing alternative.

These tests pin the cross-vendor demotion contract:

- Generic + vendor soft candidate -> vendor primary, generic alternative.
- Generic + a vendor candidate whose own fingerprint the device did not
  answer -> generic primary, the vendor driver next.
- Generic + a candidate for another kind of equipment than the device
  reported -> never primary.
- Generic alone -> generic primary, no alternatives (regression guard).
- Vendor-specific strong match -> stands alone, soft signals ignored.
- Filtered ONVIF (txt_match) is vendor-specific by construction.
"""

from __future__ import annotations

from itertools import permutations

from openavc.discovery.result import DeviceState, Evidence
from openavc.discovery.tier_matcher import (
    DriverProfile,
    SignalIndex,
    SignalRule,
    TierMatcher,
    evidence_active_probe,
    evidence_broadcast,
    evidence_hostname,
    evidence_open_port,
    evidence_oui,
    evidence_snmp_pen,
    evidence_vendor_string,
)


def test_generic_pjlink_with_vendor_oui_picks_vendor() -> None:
    """PJLink Class 1 active probe + NEC OUI evidence ->
    identified=sharp_nec_projector, alternatives=[pjlink_class1].

    The regression case from the plan: NEC projector on the network
    must surface the brand-specific driver, not the generic PJLink one.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("sharp_nec_projector", "00:30:13"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe(
            "pjlink_class1",
            {"manufacturer": "NEC", "model": "PA1004UL"},
        ),
        evidence_oui("00:30:13:11:22:33"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "sharp_nec_projector"
    assert result.alternatives == ["pjlink_class1"]
    assert result.source == "oui:00:30:13"


def test_generic_pjlink_alone_identifies_pjlink() -> None:
    """PJLink Class 1 alone, no OUI -> identified=pjlink_class1,
    alternatives=[]. Regression guard for the no-OUI case.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe(
            "pjlink_class1",
            {"manufacturer": "Generic", "model": "PJLink"},
        ),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "pjlink_class1"
    assert result.alternatives == []
    assert result.source == "probe:pjlink_class1"


def test_vendor_specific_probe_ignores_soft_candidates() -> None:
    """Extron SIS active probe (vendor-specific) + Extron OUI ->
    identified=extron_dtp_cross_point, alternatives=[]. The strong
    vendor signal stands alone; soft signals are silently dropped.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "extron_dtp_cross_point", "extron_sis",
    ))
    idx.add_rule(SignalRule.for_oui("extron_dtp_cross_point", "00:05:a6"))
    # An unrelated driver also matching the OUI must not leak in.
    idx.add_rule(SignalRule.for_oui("extron_other", "00:05:a6"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe("extron_sis", {"part": "DTP CrossPoint"}),
        evidence_oui("00:05:a6:11:22:33"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "extron_dtp_cross_point"
    assert result.alternatives == []
    assert result.source == "probe:extron_sis"


def test_cross_vendor_broadcast_with_vendor_oui_picks_vendor() -> None:
    """Cross-vendor broadcast (declared ``cross_vendor: true``) + a
    vendor OUI -> identified=vendor_driver,
    alternatives=[cross_vendor_anchor].

    Pins the cross-vendor demotion path: when a generic broadcast
    fingerprint wins but enrichment evidence narrows to a vendor-
    specific driver, that vendor driver becomes primary.
    """
    idx = SignalIndex()
    # Anchor driver flags itself cross-vendor at index-build time.
    idx.add_rule(SignalRule.for_broadcast("anchor_driver", "shared_probe", generic=True))
    idx.add_rule(SignalRule.for_oui("vendor_driver", "00:1e:c0"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_broadcast(
            "shared_probe",
            {"endpoint": "http://10.0.0.5/foo"},
        ),
        evidence_oui("00:1e:c0:aa:bb:cc"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "vendor_driver"
    assert result.alternatives == ["anchor_driver"]
    assert result.source == "oui:00:1e:c0"


def test_filtered_broadcast_is_not_generic() -> None:
    """A broadcast rule with a TXT-match filter is vendor-specific —
    even when an unrelated vendor's OUI is also observed, the filtered
    rule wins the strong tier and stands alone, no alternatives.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_broadcast(
        "vendor_a_driver", "shared_probe",
        txt_match={"manufacturer": "VendorA"},
    ))
    idx.add_rule(SignalRule.for_oui("vendor_b_driver", "00:1e:c0"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_broadcast(
            "shared_probe",
            response={"endpoint": "http://10.0.0.5/foo"},
            txt={"manufacturer": "VendorA"},
        ),
        evidence_oui("00:1e:c0:aa:bb:cc"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "vendor_a_driver"
    assert result.alternatives == []
    assert result.source == "broadcast:shared_probe"


def test_vendor_string_alone_yields_possible() -> None:
    """No strong probe, only an enrichment vendor_string evidence ->
    ``possible`` with the matching driver as candidate. Same shape as
    OUI-only or hostname-only soft matches.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_vendor_string("sharp_nec_projector", "NEC"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_vendor_string("NEC", source_probe_id="pjlink_class1"),
    ])

    assert result.state == DeviceState.POSSIBLE
    assert result.candidates == ["sharp_nec_projector"]
    assert result.source == "vendor_string:nec"


def test_pjlink_plus_vendor_string_picks_vendor() -> None:
    """Regression case: PJLink active probe response carries
    ``manufacturer="NEC"``, no OUI is in the catalog for the device's
    actual MAC, but the vendor_string enrichment evidence drives the
    matcher to pick sharp_nec_projector and demote PJLink to
    alternative.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    idx.add_rule(SignalRule.for_vendor_string("sharp_nec_projector", "NEC"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe(
            "pjlink_class1",
            {"manufacturer": "NEC", "model": "PE456_Series"},
        ),
        # Engine emits this enrichment record from the probe response —
        # simulated here for unit-level isolation.
        evidence_vendor_string("NEC", source_probe_id="pjlink_class1"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "sharp_nec_projector"
    assert result.alternatives == ["pjlink_class1"]
    assert result.source == "vendor_string:nec"


def test_vendor_string_case_insensitive_match() -> None:
    """Driver declares alias ``"Sharp NEC"``; probe emits ``"sharp nec"``
    (already lowercased by ``evidence_vendor_string``) — must match.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    idx.add_rule(SignalRule.for_vendor_string(
        "sharp_nec_projector", "Sharp NEC",
    ))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe("pjlink_class1", {"manufacturer": "Sharp NEC"}),
        evidence_vendor_string("Sharp NEC", source_probe_id="pjlink_class1"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "sharp_nec_projector"
    assert result.alternatives == ["pjlink_class1"]


def test_multiple_drivers_share_vendor_alias() -> None:
    """Two drivers both claim ``"Sony"`` — generic PJLink + vendor_string
    evidence yields both as candidates with PJLink trailing. Pins that
    vendor strings behave like OUIs when more than one driver matches.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    idx.add_rule(SignalRule.for_vendor_string("sony_vpl", "Sony"))
    idx.add_rule(SignalRule.for_vendor_string("sony_bravia_display", "Sony"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe("pjlink_class1", {"manufacturer": "Sony"}),
        evidence_vendor_string("Sony", source_probe_id="pjlink_class1"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    # Primary is the first vendor candidate; the second + the generic
    # PJLink driver fill out alternatives.
    assert result.driver_id in {"sony_vpl", "sony_bravia_display"}
    assert "pjlink_class1" in result.alternatives
    assert any(
        c in result.alternatives for c in ("sony_vpl", "sony_bravia_display")
    )


def test_oui_and_vendor_string_resolve_same_driver_no_dupe() -> None:
    """OUI evidence and vendor_string evidence both point at the same
    vendor driver — the alternatives list shouldn't include the driver
    twice. De-dup is the existing _gather_soft_candidates contract.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("sharp_nec_projector", "00:30:13"))
    idx.add_rule(SignalRule.for_vendor_string("sharp_nec_projector", "NEC"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe("pjlink_class1", {"manufacturer": "NEC"}),
        evidence_oui("00:30:13:11:22:33"),
        evidence_vendor_string("NEC", source_probe_id="pjlink_class1"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "sharp_nec_projector"
    # sharp_nec_projector appears exactly once across primary + alternatives.
    full = [result.driver_id, *result.alternatives]
    assert full.count("sharp_nec_projector") == 1
    assert "pjlink_class1" in result.alternatives


def test_narrow_signal_uniquely_corroborating_anchor_keeps_anchor() -> None:
    """B2 regression: when the cross-vendor anchor's own hostname
    pattern uniquely matches but a peer driver shares the broader OUI
    and manufacturer alias, the anchor must win.

    The concrete bug: a Crestron CP3 controller (anchor =
    ``crestron_cip``, cross-vendor) with hostname ``CP3-AB12CD`` matches
    the anchor's broad ``^(MC4|CP3|...)-`` regex and ONLY the anchor's
    pattern. Both ``crestron_cip`` and ``crestron_nvx`` share the
    Crestron OUI and the ``"crestron"`` manufacturer alias. The
    pre-fix demotion logic filtered the anchor out and grabbed the
    only remaining peer (``crestron_nvx``) as primary, mislabeling the
    control system as a video endpoint.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_broadcast(
        "anchor_driver", "shared_probe", generic=True,
    ))
    idx.add_rule(SignalRule.for_hostname("anchor_driver", "^(CP3|TSW)-"))
    # Both drivers share the OUI + manufacturer alias.
    idx.add_rule(SignalRule.for_oui("anchor_driver", "00:10:7f"))
    idx.add_rule(SignalRule.for_oui("peer_driver", "00:10:7f"))
    idx.add_rule(SignalRule.for_vendor_string("anchor_driver", "vendor"))
    idx.add_rule(SignalRule.for_vendor_string("peer_driver", "vendor"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_broadcast("shared_probe", {"endpoint": "10.0.0.5"}),
        evidence_hostname("CP3-AB12CD", matched_pattern="^(CP3|TSW)-"),
        evidence_oui("00:10:7f:11:22:33"),
        evidence_vendor_string("vendor", source_probe_id="shared_probe"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "anchor_driver"
    assert result.alternatives == []
    assert result.source == "broadcast:shared_probe"


def test_narrow_signal_uniquely_pointing_to_peer_demotes_anchor() -> None:
    """Companion B2 case: when the narrowest signal points uniquely to
    a peer (not the anchor), the demotion still happens.

    A Crestron DM-NVX-AB12CD device matches both ``crestron_cip``'s
    broad hostname regex and ``crestron_nvx``'s ``^DM-NVX-`` regex
    — at the rule-evaluation level both hostname rules fire — so the
    test is really about a tighter rule belonging to the peer winning
    out. We model this by giving only the peer a hostname rule.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_broadcast(
        "anchor_driver", "shared_probe", generic=True,
    ))
    idx.add_rule(SignalRule.for_hostname("peer_driver", "^DM-NVX-"))
    idx.add_rule(SignalRule.for_oui("anchor_driver", "00:10:7f"))
    idx.add_rule(SignalRule.for_oui("peer_driver", "00:10:7f"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_broadcast("shared_probe", {"endpoint": "10.0.0.5"}),
        evidence_hostname("DM-NVX-AB12CD", matched_pattern="^DM-NVX-"),
        evidence_oui("00:10:7f:11:22:33"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "peer_driver"
    assert result.alternatives == ["anchor_driver"]
    assert result.source == "hostname:DM-NVX-AB12CD"


def test_multi_vendor_oui_orders_by_specificity() -> None:
    """Two vendor drivers share an OUI; the one that *also* matches a
    narrower soft signal (SNMP PEN) leads, the broader OUI-only driver
    follows, and the generic PJLink driver trails. Pins the narrowest-
    first ordering of ``_gather_soft_candidates``.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "pjlink_class1", "pjlink_class1", generic=True,
    ))
    # Both vendors share the OUI...
    idx.add_rule(SignalRule.for_oui("vendor_a_projector", "00:60:b9"))
    idx.add_rule(SignalRule.for_oui("vendor_b_projector", "00:60:b9"))
    # ...but only vendor_b also declares a SNMP PEN, making it the
    # narrowest soft hit when the device responds with that PEN.
    idx.add_rule(SignalRule.for_snmp_pen("vendor_b_projector", 12345))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe("pjlink_class1", {"manufacturer": "Other"}),
        evidence_oui("00:60:b9:11:22:33"),
        evidence_snmp_pen(12345, sysdescr="Vendor B Projector"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "vendor_b_projector"
    # vendor_a (broader OUI hit) follows, generic pjlink trails.
    assert result.alternatives == ["vendor_a_projector", "pjlink_class1"]
    assert result.source == "snmp_pen:12345"


def test_vendor_specific_probe_outranks_a_cross_vendor_probe_at_the_same_tier() -> None:
    """A cross-vendor probe and a vendor-specific probe both match one device.

    The vendor-specific driver is the identification and the cross-vendor
    one trails as the alternative, whichever reply came first. A soft
    signal pointing at a third driver does not get a say: two fingerprints
    already matched, and a MAC prefix is weaker evidence than either.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_open_protocol", "custom_acme_open_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_active_probe(
        "acme_projector", "custom_acme_projector_tcp",
    ))
    idx.add_rule(SignalRule.for_oui("other_projector", "00:30:13"))
    matcher = TierMatcher(idx)

    generic = evidence_active_probe(
        "custom_acme_open_protocol_tcp", {"manufacturer": "Acme"},
    )
    specific = evidence_active_probe("custom_acme_projector_tcp", {"raw": "ACME"})
    oui = evidence_oui("00:30:13:11:22:33")

    for log in ([generic, specific, oui], [specific, generic, oui], [oui, generic, specific]):
        result = matcher.match(log)
        assert result.state == DeviceState.IDENTIFIED
        assert result.driver_id == "acme_projector"
        assert result.alternatives == ["acme_open_protocol"]
        assert result.source == "probe:custom_acme_projector_tcp"


def test_two_cross_vendor_probes_both_trail_a_vendor_peer() -> None:
    """Two cross-vendor probes match and a hint names a vendor-specific
    driver: the vendor driver leads, and both cross-vendor drivers stay on
    offer behind it.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_open_protocol", "custom_acme_open_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_active_probe(
        "acme_camera_protocol", "custom_acme_camera_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("acme_camera", "00:30:13"))
    matcher = TierMatcher(idx)

    open_protocol = evidence_active_probe("custom_acme_open_protocol_tcp")
    camera_protocol = evidence_active_probe("custom_acme_camera_protocol_tcp")
    oui = evidence_oui("00:30:13:11:22:33")

    for log in ([open_protocol, camera_protocol, oui], [camera_protocol, open_protocol, oui]):
        result = matcher.match(log)
        assert result.driver_id == "acme_camera"
        assert result.alternatives == ["acme_camera_protocol", "acme_open_protocol"]
        assert result.source == "oui:00:30:13"

    # Without the hint, the first cross-vendor driver by id leads.
    result = matcher.match([open_protocol, camera_protocol])
    assert result.driver_id == "acme_camera_protocol"
    assert result.alternatives == ["acme_open_protocol"]


def test_anchor_named_twice_by_the_narrowest_hint_keeps_the_anchor() -> None:
    """The cross-vendor driver declares two hostname patterns and both match,
    so the narrowest hint names it twice and nothing else. That still
    corroborates it: a broader MAC prefix shared with a peer does not demote
    it.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_broadcast(
        "anchor_driver", "shared_probe", generic=True,
    ))
    idx.add_rule(SignalRule.for_hostname("anchor_driver", "^ACME-"))
    idx.add_rule(SignalRule.for_hostname("anchor_driver", "-CP3$"))
    idx.add_rule(SignalRule.for_oui("anchor_driver", "00:10:7f"))
    idx.add_rule(SignalRule.for_oui("peer_driver", "00:10:7f"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_broadcast("shared_probe", {"endpoint": "10.0.0.5"}),
        evidence_hostname("ACME-CP3", matched_pattern="^ACME-"),
        evidence_hostname("ACME-CP3", matched_pattern="-CP3$"),
        evidence_oui("00:10:7f:11:22:33"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "anchor_driver"
    assert result.alternatives == []
    assert result.source == "broadcast:shared_probe"


def test_vendor_specific_probe_outranks_a_cross_vendor_broadcast_above_it() -> None:
    """A cross-vendor broadcast probe and a vendor-specific per-host probe
    both match. The broadcast is the more trusted kind of signal, but it
    only names a protocol, so the vendor-specific driver leads and the
    cross-vendor one trails. A manufacturer hint naming a third driver does
    not get a say: a fingerprint already named the driver.

    The shape of a projector that answers a multi-vendor protocol's
    network search and also its own manufacturer's control-port greeting.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_broadcast(
        "acme_open_protocol", "custom_acme_open_protocol_companion_udp", generic=True,
    ))
    idx.add_rule(SignalRule.for_active_probe(
        "acme_projector", "custom_acme_projector_tcp",
    ))
    idx.add_rule(SignalRule.for_vendor_string("acme_display", "Acme"))
    matcher = TierMatcher(idx)

    search = evidence_broadcast("custom_acme_open_protocol_companion_udp")
    greeting = evidence_active_probe("custom_acme_projector_tcp", {"raw": "ACMECONTROL 1"})
    alias = evidence_vendor_string("Acme", source_probe_id="custom_acme_open_protocol_companion_udp")

    for log in ([search, greeting, alias], [alias, greeting, search]):
        result = matcher.match(log)
        assert result.state == DeviceState.IDENTIFIED
        assert result.driver_id == "acme_projector"
        assert result.alternatives == ["acme_open_protocol"]
        assert result.source == "probe:custom_acme_projector_tcp"


def test_cross_vendor_matches_of_every_kind_are_all_demoted_by_a_hint() -> None:
    """Only cross-vendor rules matched, at two different tiers. A hint
    naming a vendor-specific driver puts it first; both cross-vendor
    drivers follow, the more trusted kind of signal first. Without the
    hint, that one leads.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_camera_protocol", "custom_acme_camera_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_broadcast(
        "acme_search_protocol", "custom_acme_search_protocol_udp", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("acme_camera", "00:30:13"))
    matcher = TierMatcher(idx)

    probe = evidence_active_probe("custom_acme_camera_protocol_tcp")
    search = evidence_broadcast("custom_acme_search_protocol_udp")
    oui = evidence_oui("00:30:13:11:22:33")

    result = matcher.match([probe, search, oui])
    assert result.driver_id == "acme_camera"
    assert result.alternatives == ["acme_search_protocol", "acme_camera_protocol"]
    assert result.source == "oui:00:30:13"

    result = matcher.match([probe, search])
    assert result.driver_id == "acme_search_protocol"
    assert result.alternatives == ["acme_camera_protocol"]


def test_a_coincidental_open_port_does_not_outrank_the_anchors_own_oui() -> None:
    """Only a cross-vendor probe matched. The device's MAC prefix names the
    probe's own driver, and a port that happens to be open names one other
    driver: two hints, each naming one driver. The MAC prefix speaks to who
    made the device; an open port only to a service any maker can run. The
    probe's driver keeps the identification.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_camera", "custom_acme_camera_tls", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("acme_camera", "00:30:13"))
    idx.add_rule(SignalRule.for_open_port("widget_streamer", 4455))
    matcher = TierMatcher(idx)

    probe = evidence_active_probe("custom_acme_camera_tls")
    oui = evidence_oui("00:30:13:11:22:33")
    port = evidence_open_port(4455)

    for log in ([probe, oui, port], [port, oui, probe]):
        result = matcher.match(log)
        assert result.state == DeviceState.IDENTIFIED
        assert result.driver_id == "acme_camera"
        assert result.alternatives == []
        assert result.source == "probe:custom_acme_camera_tls"


def test_a_peers_maker_hint_outranks_a_third_drivers_open_port() -> None:
    """Only a cross-vendor probe matched, and two hints each name one other
    driver: the MAC prefix names a vendor-specific driver, a port that
    happens to be open names a third. The MAC prefix decides, whichever
    label sorts first: the vendor's driver leads, the port's driver and the
    probe's follow.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_open_protocol", "custom_acme_open_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("acme_camera", "00:30:13"))
    idx.add_rule(SignalRule.for_open_port("widget_streamer", 4455))
    matcher = TierMatcher(idx)

    probe = evidence_active_probe("custom_acme_open_protocol_tcp")
    port = evidence_open_port(4455)
    oui = evidence_oui("00:30:13:11:22:33")

    for log in ([probe, port, oui], [oui, port, probe]):
        result = matcher.match(log)
        assert result.state == DeviceState.IDENTIFIED
        assert result.driver_id == "acme_camera"
        assert result.alternatives == ["widget_streamer", "acme_open_protocol"]
        assert result.source == "oui:00:30:13"


def test_the_protocols_own_open_port_does_not_keep_the_anchor_over_a_peers_oui() -> None:
    """The cross-vendor protocol's own declared port is open (it answered
    there) and the MAC prefix names one vendor-specific driver with no
    fingerprint of its own. The port names only the protocol's driver
    because the protocol runs there, which says nothing the probe did not:
    the vendor's driver leads and the protocol's follows.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_open_protocol", "custom_acme_open_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_open_port("acme_open_protocol", 4352))
    idx.add_rule(SignalRule.for_oui("acme_projector", "00:30:13"))
    matcher = TierMatcher(idx)

    log = [
        evidence_active_probe("custom_acme_open_protocol_tcp"),
        evidence_open_port(4352),
        evidence_oui("00:30:13:11:22:33"),
    ]
    for order in permutations(log):
        result = matcher.match(list(order))
        assert result.state == DeviceState.IDENTIFIED
        assert result.driver_id == "acme_projector"
        assert result.alternatives == ["acme_open_protocol"]
        assert result.source == "oui:00:30:13"


def test_a_maker_hint_naming_only_the_anchor_still_keeps_it_beside_its_own_port() -> None:
    """The protocol's own open port no longer corroborates the anchor, but a
    hint about the maker that names only the anchor still does: the MAC
    prefix and a manufacturer string each name one driver and disagree, so
    the probe's driver keeps the identification.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_open_protocol", "custom_acme_open_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_open_port("acme_open_protocol", 4352))
    idx.add_rule(SignalRule.for_oui("acme_open_protocol", "00:30:13"))
    idx.add_rule(SignalRule.for_vendor_string("acme_projector", "Acme"))
    matcher = TierMatcher(idx)

    log = [
        evidence_active_probe("custom_acme_open_protocol_tcp", {"manufacturer": "Acme"}),
        evidence_open_port(4352),
        evidence_oui("00:30:13:11:22:33"),
        evidence_vendor_string("Acme", source_probe_id="custom_acme_open_protocol_tcp"),
    ]
    for order in permutations(log):
        result = matcher.match(list(order))
        assert result.driver_id == "acme_open_protocol"
        assert result.alternatives == []
        assert result.source == "probe:custom_acme_open_protocol_tcp"


def test_equally_narrow_maker_hints_that_disagree_keep_the_anchor() -> None:
    """Two hints of the same weight, each naming one driver: the MAC prefix
    names the probe's own driver, a hostname pattern names another. They
    contradict each other, so neither overrides the probe: its driver keeps
    the identification, whichever hint's label sorts first.
    """
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_camera", "custom_acme_camera_tls", generic=True,
    ))
    idx.add_rule(SignalRule.for_oui("acme_camera", "00:30:13"))
    idx.add_rule(SignalRule.for_hostname("widget_camera", "^CAM-"))
    matcher = TierMatcher(idx)

    result = matcher.match([
        evidence_active_probe("custom_acme_camera_tls"),
        evidence_hostname("CAM-0042", matched_pattern="^CAM-"),
        evidence_oui("00:30:13:11:22:33"),
    ])

    assert result.state == DeviceState.IDENTIFIED
    assert result.driver_id == "acme_camera"
    assert result.alternatives == []
    assert result.source == "probe:custom_acme_camera_tls"


# ---------------------------------------------------------------------------
# A shared protocol's answer and the maker's drivers a hint names
# ---------------------------------------------------------------------------
#
# Only a shared protocol's fingerprint matched, its answer reports a
# projector and names the maker, and its own port is open. Where each driver
# the maker hint names goes depends on that driver:
#
# - no fingerprint of its own, same kind (or kind unknown): ahead of the
#   protocol's driver;
# - a fingerprint of its own the device did not answer: behind it;
# - another kind of equipment than the device reported: behind it.


def _shared_protocol(**makers: DriverProfile) -> SignalIndex:
    """The protocol's cross-vendor probe and its own port, and every driver
    in ``makers`` declaring the manufacturer alias "Acme", in that order."""
    idx = SignalIndex()
    idx.add_rule(SignalRule.for_active_probe(
        "acme_open_protocol", "custom_acme_open_protocol_tcp", generic=True,
    ))
    idx.add_rule(SignalRule.for_open_port("acme_open_protocol", 4352))
    for driver_id in makers:
        idx.add_rule(SignalRule.for_vendor_string(driver_id, "Acme"))
    return idx


def _with_check(idx: SignalIndex, driver_id: str) -> SignalIndex:
    """Give ``driver_id`` a fingerprint of its own the device will not answer."""
    idx.add_rule(SignalRule.for_active_probe(driver_id, f"custom_{driver_id}_tcp"))
    return idx


def _answer(category: str | None = "projector", model: str = "AP-160") -> list[Evidence]:
    """The protocol's answer naming the maker (and the kind, when given), its
    open port, and the manufacturer string the engine lifts from it."""
    response = {"manufacturer": "Acme", "model": model}
    if category:
        response["category"] = category
    return [
        evidence_active_probe("custom_acme_open_protocol_tcp", response, port=4352),
        evidence_open_port(4352),
        evidence_vendor_string("Acme", source_probe_id="custom_acme_open_protocol_tcp"),
    ]


def _offered(matcher: TierMatcher, log: list[Evidence]) -> tuple[list[str], str]:
    """The drivers offered, first one first, and the source, the same for
    every order the evidence could arrive in."""
    results = {
        (r.driver_id, tuple(r.alternatives), r.source)
        for r in (matcher.match(list(order)) for order in permutations(log))
    }
    assert len(results) == 1, results
    driver_id, alternatives, source = results.pop()
    return [driver_id, *alternatives], source


def test_a_makers_driver_with_no_check_of_its_own_leads() -> None:
    profiles = {"acme_projector": DriverProfile(category="projector")}
    matcher = TierMatcher(_shared_protocol(**profiles), profiles=profiles)

    offered, source = _offered(matcher, _answer())

    assert offered == ["acme_projector", "acme_open_protocol"]
    assert source == "vendor_string:acme"


def test_a_makers_driver_whose_check_went_unanswered_follows_the_protocol() -> None:
    profiles = {"acme_projector": DriverProfile(category="projector")}
    idx = _with_check(_shared_protocol(**profiles), "acme_projector")
    matcher = TierMatcher(idx, profiles=profiles)

    offered, source = _offered(matcher, _answer())

    assert offered == ["acme_open_protocol", "acme_projector"]
    assert source == "probe:custom_acme_open_protocol_tcp"


def test_the_protocol_still_leads_when_its_port_is_not_in_the_evidence() -> None:
    """Without the open-port record, the unanswered check alone keeps the
    protocol first: the rule is not a side effect of the port."""
    profiles = {"acme_projector": DriverProfile(category="projector")}
    idx = _with_check(_shared_protocol(**profiles), "acme_projector")
    matcher = TierMatcher(idx, profiles=profiles)
    log = [ev for ev in _answer() if ev.data.get("kind") != "open_port"]

    offered, _source = _offered(matcher, log)

    assert offered == ["acme_open_protocol", "acme_projector"]


def test_the_alternatives_record_the_hint_that_named_them() -> None:
    profiles = {"acme_projector": DriverProfile(category="projector")}
    idx = _with_check(_shared_protocol(**profiles), "acme_projector")
    matcher = TierMatcher(idx, profiles=profiles)

    result = matcher.match(_answer())

    assert any(ev.data.get("kind") == "vendor_string" for ev in result.evidence)


def test_a_makers_driver_of_another_kind_is_never_first() -> None:
    profiles = {"acme_camera": DriverProfile(category="camera")}
    matcher = TierMatcher(_shared_protocol(**profiles), profiles=profiles)

    offered, source = _offered(matcher, _answer())

    assert offered == ["acme_open_protocol", "acme_camera"]
    assert source == "probe:custom_acme_open_protocol_tcp"


def test_a_makers_driver_of_another_kind_is_never_first_without_the_port() -> None:
    profiles = {"acme_camera": DriverProfile(category="camera")}
    matcher = TierMatcher(_shared_protocol(**profiles), profiles=profiles)
    log = [ev for ev in _answer() if ev.data.get("kind") != "open_port"]

    offered, _source = _offered(matcher, log)

    assert offered == ["acme_open_protocol", "acme_camera"]


def test_kind_is_not_judged_when_the_device_reported_none() -> None:
    profiles = {"acme_camera": DriverProfile(category="camera")}
    matcher = TierMatcher(_shared_protocol(**profiles), profiles=profiles)

    offered, _source = _offered(matcher, _answer(category=None))

    assert offered == ["acme_camera", "acme_open_protocol"]


def _protocol_of_kind(kind: str, **makers: DriverProfile) -> tuple[SignalIndex, dict[str, DriverProfile]]:
    """``_shared_protocol`` whose own driver is for ``kind`` of equipment."""
    profiles = {"acme_open_protocol": DriverProfile(category=kind), **makers}
    return _shared_protocol(**makers), profiles


def test_the_protocols_kind_stands_in_when_the_device_reported_none() -> None:
    """A protocol only projectors answer says the device is a projector even
    when its answer names no kind: a maker's camera driver follows it."""
    idx, profiles = _protocol_of_kind("projector", acme_camera=DriverProfile(category="camera"))
    matcher = TierMatcher(idx, profiles=profiles)

    offered, source = _offered(matcher, _answer(category=None))

    assert offered == ["acme_open_protocol", "acme_camera"]
    assert source == "probe:custom_acme_open_protocol_tcp"


def test_a_makers_driver_of_the_protocols_kind_still_leads() -> None:
    idx, profiles = _protocol_of_kind(
        "projector",
        acme_camera=DriverProfile(category="camera"),
        acme_projector=DriverProfile(category="projector"),
    )
    matcher = TierMatcher(idx, profiles=profiles)

    offered, source = _offered(matcher, _answer(category=None))

    assert offered == ["acme_projector", "acme_open_protocol", "acme_camera"]
    assert source == "vendor_string:acme"


def test_the_kind_the_device_reported_outranks_the_protocols() -> None:
    idx, profiles = _protocol_of_kind(
        "projector",
        acme_display=DriverProfile(category="display"),
        acme_projector=DriverProfile(category="projector"),
    )
    matcher = TierMatcher(idx, profiles=profiles)

    offered, _source = _offered(matcher, _answer(category="display"))

    assert offered == ["acme_display", "acme_open_protocol", "acme_projector"]


def test_every_answering_protocols_kind_stands_in() -> None:
    """Two shared protocols of different kinds both answered: a maker's driver
    of either kind may lead, one of a third kind follows."""
    idx, profiles = _protocol_of_kind(
        "projector",
        acme_camera=DriverProfile(category="camera"),
        acme_display=DriverProfile(category="display"),
    )
    idx.add_rule(SignalRule.for_active_probe(
        "acme_camera_protocol", "custom_acme_camera_protocol_tcp", generic=True,
    ))
    profiles["acme_camera_protocol"] = DriverProfile(category="camera")
    matcher = TierMatcher(idx, profiles=profiles)
    log = [
        *_answer(category=None),
        evidence_active_probe("custom_acme_camera_protocol_tcp", {}, port=52381),
    ]

    offered, _source = _offered(matcher, log)

    assert offered[0] == "acme_camera"
    assert offered.index("acme_display") > offered.index("acme_open_protocol")


def test_a_brand_naming_every_kind_puts_its_projector_driver_first() -> None:
    """A manufacturer string names every driver of that maker. The projector
    driver with no check leads; behind the protocol, the same kind's driver
    whose check went unanswered, then the other kinds, in the index's order."""
    profiles = {
        "acme_camera": DriverProfile(category="camera"),
        "acme_display": DriverProfile(category="display"),
        "acme_projector_pro": DriverProfile(category="projector"),
        "acme_projector": DriverProfile(category="projector"),
    }
    idx = _with_check(_shared_protocol(**profiles), "acme_projector_pro")
    _with_check(idx, "acme_display")
    matcher = TierMatcher(idx, profiles=profiles)

    offered, source = _offered(matcher, _answer())

    assert offered == [
        "acme_projector", "acme_open_protocol",
        "acme_projector_pro", "acme_camera", "acme_display",
    ]
    assert source == "vendor_string:acme"


def test_a_brand_whose_projector_driver_has_a_check_reads_the_protocol_first() -> None:
    profiles = {
        "acme_camera": DriverProfile(category="camera"),
        "acme_projector": DriverProfile(category="projector"),
    }
    idx = _with_check(_shared_protocol(**profiles), "acme_projector")
    matcher = TierMatcher(idx, profiles=profiles)

    offered, _source = _offered(matcher, _answer())

    assert offered == ["acme_open_protocol", "acme_projector", "acme_camera"]


def test_among_leading_drivers_the_one_listing_the_reported_model_is_first() -> None:
    profiles = {
        "acme_projector_a": DriverProfile(category="projector"),
        "acme_projector_b": DriverProfile(category="projector", models=frozenset({"ap160"})),
    }
    matcher = TierMatcher(_shared_protocol(**profiles), profiles=profiles)

    offered, _source = _offered(matcher, _answer(model="AP-160"))

    assert offered == ["acme_projector_b", "acme_projector_a", "acme_open_protocol"]
