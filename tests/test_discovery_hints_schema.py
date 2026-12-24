"""Tests for the new-schema ``discovery:`` parser + signal-index builder.

Validates that ``parse_driver_discovery`` accepts well-formed blocks
in the new fingerprints + hints shape, rejects malformed ones, honors
the ``requires:`` platform gate, and that ``build_signal_index``
isolates fingerprint collisions (drops the colliding rule, keeps the
rest of the index).

"""

import pytest

from openavc.drivers.discovery_block import read_discovery_block
from openavc.discovery.hints import (
    DiscoveryHintError,
    build_signal_index,
    load_discovery_hints,
    parse_driver_discovery,
)
from openavc.discovery.tier_matcher import (
    KIND_ACTIVE_PROBE,
    KIND_AMX_DDP,
    KIND_BROADCAST,
    KIND_MDNS,
    KIND_SSDP,
    KIND_WS_DISCOVERY,
)


def _drv(driver_id: str, **discovery) -> dict:
    return {
        "id": driver_id,
        "name": driver_id.replace("_", " ").title(),
        "manufacturer": "Acme",
        "category": "audio",
        "transport": "tcp",
        "discovery": discovery,
    }


# ---------------------------------------------------------------------------
# Fingerprints
# ---------------------------------------------------------------------------


class TestMdnsFingerprint:
    def test_string_form(self):
        h = parse_driver_discovery(_drv("widget", mdns="_widget._tcp.local."))
        assert h is not None
        assert len(h.mdns) == 1
        assert h.mdns[0].service == "_widget._tcp.local."
        assert h.mdns[0].txt == ()
        assert h.mdns[0].cross_vendor is False

    def test_normalizes_to_trailing_dot_and_lowercase(self):
        h = parse_driver_discovery(_drv("widget", mdns="_Widget._TCP.Local"))
        assert h is not None
        assert h.mdns[0].service == "_widget._tcp.local."

    def test_mapping_form(self):
        h = parse_driver_discovery(_drv("widget", mdns={
            "service": "_http._tcp.local.",
            "txt": {"manufacturer": "AcmeCorp"},
            "cross_vendor": True,
        }))
        assert h is not None
        assert h.mdns[0].service == "_http._tcp.local."
        assert dict(h.mdns[0].txt) == {"manufacturer": "AcmeCorp"}
        assert h.mdns[0].cross_vendor is True

    def test_list_of_mixed_entries(self):
        h = parse_driver_discovery(_drv("widget", mdns=[
            "_widget._tcp.local.",
            {"service": "_http._tcp.local.", "txt": {"manufacturer": "AcmeCorp"}},
        ]))
        assert h is not None
        assert len(h.mdns) == 2
        assert h.mdns[0].service == "_widget._tcp.local."
        assert h.mdns[1].txt == (("manufacturer", "AcmeCorp"),)

    def test_mapping_requires_service(self):
        with pytest.raises(DiscoveryHintError, match="mdns.service"):
            parse_driver_discovery(_drv("bad", mdns={"txt": {"manufacturer": "X"}}))

    def test_txt_must_be_mapping(self):
        with pytest.raises(DiscoveryHintError, match="mdns.txt"):
            parse_driver_discovery(_drv("bad", mdns={
                "service": "_x._tcp.local.", "txt": "manufacturer=AcmeCorp",
            }))

    def test_instance_pattern(self):
        h = parse_driver_discovery(_drv("widget", mdns={
            "service": "_acme-ctl._tcp.local.", "instance_pattern": "^AcmeHub",
        }))
        assert h is not None
        assert h.mdns[0].instance_pattern == "^AcmeHub"

    def test_no_instance_pattern_by_default(self):
        h = parse_driver_discovery(_drv("widget", mdns="_widget._tcp.local."))
        assert h is not None
        assert h.mdns[0].instance_pattern is None

    @pytest.mark.parametrize("pattern", ["", "^Acme(Hub", 7])
    def test_instance_pattern_must_be_a_regex(self, pattern):
        with pytest.raises(DiscoveryHintError, match="mdns.instance_pattern"):
            parse_driver_discovery(_drv("bad", mdns={
                "service": "_acme-ctl._tcp.local.", "instance_pattern": pattern,
            }))


class TestSsdpFingerprint:
    def test_string_form(self):
        h = parse_driver_discovery(_drv(
            "widget",
            ssdp="urn:schemas-upnp-org:device:MediaRenderer:1",
        ))
        assert h is not None
        assert len(h.ssdp) == 1
        assert h.ssdp[0].device_type == "urn:schemas-upnp-org:device:MediaRenderer:1"
        assert h.ssdp[0].cross_vendor is False

    def test_mapping_form(self):
        h = parse_driver_discovery(_drv("widget", ssdp={
            "device_type": "urn:schemas-upnp-org:device:Basic:1",
            "cross_vendor": True,
        }))
        assert h is not None
        assert h.ssdp[0].cross_vendor is True

    def test_list_of_strings(self):
        h = parse_driver_discovery(_drv("widget", ssdp=[
            "urn:foo:device:Bar:1",
            "urn:foo:device:Baz:1",
        ]))
        assert h is not None
        assert len(h.ssdp) == 2

    def test_mapping_requires_device_type(self):
        with pytest.raises(DiscoveryHintError, match="ssdp.device_type"):
            parse_driver_discovery(_drv("bad", ssdp={"cross_vendor": True}))

    def test_device_description_filters_parsed(self):
        h = parse_driver_discovery(_drv("widget", ssdp={
            "device_type": "urn:foo:device:AcmeFamily:1",
            "model": "Widget-6a",
            "manufacturer": "AcmeCorp",
        }))
        assert h is not None
        assert h.ssdp[0].fields == (
            ("manufacturer", "AcmeCorp"), ("model", "Widget-6a"),
        )

    def test_filter_value_must_be_string(self):
        with pytest.raises(DiscoveryHintError, match="ssdp.model"):
            parse_driver_discovery(_drv("bad", ssdp={
                "device_type": "urn:foo:device:AcmeFamily:1",
                "model": 604,
            }))


class TestAmxDdpFingerprint:
    def test_basic_mapping(self):
        h = parse_driver_discovery(_drv(
            "widget",
            amx_ddp={"make": "AcmeCorp", "model_pattern": "Widget*"},
        ))
        assert h is not None
        assert len(h.amx_ddp) == 1
        assert h.amx_ddp[0].make == "AcmeCorp"
        assert h.amx_ddp[0].model_pattern == "Widget*"

    def test_default_model_pattern_star(self):
        h = parse_driver_discovery(_drv("widget", amx_ddp={"make": "AcmeCorp"}))
        assert h is not None
        assert h.amx_ddp[0].model_pattern == "*"

    def test_make_required(self):
        with pytest.raises(DiscoveryHintError, match="amx_ddp.make"):
            parse_driver_discovery(_drv("bad", amx_ddp={"model_pattern": "X*"}))

    def test_list_form(self):
        h = parse_driver_discovery(_drv("widget", amx_ddp=[
            {"make": "AcmeCorp", "model_pattern": "Widget*"},
            {"make": "OtherCorp"},
        ]))
        assert h is not None
        assert len(h.amx_ddp) == 2


ACME_NS = "http://example.com/acme/discovery"


class TestWsDiscoveryFingerprint:
    def test_basic_mapping(self):
        h = parse_driver_discovery(_drv("widget", ws_discovery={
            "type": "AcmeTransmitter", "namespace": ACME_NS,
        }))
        assert h is not None
        assert len(h.ws_discovery) == 1
        fp = h.ws_discovery[0]
        assert (fp.type, fp.namespace, fp.fields, fp.cross_vendor) == (
            "AcmeTransmitter", ACME_NS, (), False,
        )

    def test_scope_filters_and_cross_vendor(self):
        h = parse_driver_discovery(_drv("widget", ws_discovery={
            "type": "AcmeTransmitter", "namespace": ACME_NS,
            "hardware": "W-100", "manufacturer": "AcmeCorp", "name": "Lobby",
            "cross_vendor": True,
        }))
        assert h is not None
        fp = h.ws_discovery[0]
        assert fp.fields == (
            ("hardware", "W-100"), ("manufacturer", "AcmeCorp"), ("name", "Lobby"),
        )
        assert fp.cross_vendor is True

    def test_list_form(self):
        h = parse_driver_discovery(_drv("widget", ws_discovery=[
            {"type": "AcmeTransmitter", "namespace": ACME_NS},
            {"type": "AcmeReceiver", "namespace": ACME_NS},
        ]))
        assert h is not None
        assert [fp.type for fp in h.ws_discovery] == ["AcmeTransmitter", "AcmeReceiver"]

    @pytest.mark.parametrize("missing", ["type", "namespace"])
    def test_type_and_namespace_required(self, missing):
        entry = {"type": "AcmeTransmitter", "namespace": ACME_NS}
        del entry[missing]
        with pytest.raises(DiscoveryHintError, match=f"ws_discovery.{missing}"):
            parse_driver_discovery(_drv("bad", ws_discovery=entry))

    def test_type_is_a_local_name_not_a_prefixed_name(self):
        # The prefix in front of a type is the device's own choice, so a
        # driver names the type by its local name and its namespace. The
        # author's doors refuse a prefixed name; a loading door leaves that
        # entry out, since it could never match.
        drv = _drv("bad", ws_discovery=[
            {"type": "acme:AcmeTransmitter", "namespace": ACME_NS},
            {"type": "AcmeReceiver", "namespace": ACME_NS},
        ])
        read = read_discovery_block(drv)
        assert read.errors == []
        assert read.authored == [
            "discovery.ws_discovery.type must be the type's local name, without a "
            "prefix: write AcmeTransmitter (got 'acme:AcmeTransmitter')"
        ]
        h = parse_driver_discovery(drv)
        assert h is not None
        assert [fp.type for fp in h.ws_discovery] == ["AcmeReceiver"]

    def test_bare_string_rejected(self):
        with pytest.raises(DiscoveryHintError, match="ws_discovery"):
            parse_driver_discovery(_drv("bad", ws_discovery="AcmeTransmitter"))

    def test_unknown_key_refused_where_written(self):
        read = read_discovery_block(_drv("bad", ws_discovery={
            "type": "AcmeTransmitter", "namespace": ACME_NS, "model": "W-100",
        }))
        assert read.authored == ["discovery.ws_discovery entry has unknown keys: ['model']"]

    def test_filter_value_must_be_string(self):
        with pytest.raises(DiscoveryHintError, match="ws_discovery.hardware"):
            parse_driver_discovery(_drv("bad", ws_discovery={
                "type": "AcmeTransmitter", "namespace": ACME_NS, "hardware": 100,
            }))

    def test_a_fingerprint_alone_is_a_signal(self):
        h = parse_driver_discovery(_drv("widget", ws_discovery={
            "type": "AcmeTransmitter", "namespace": ACME_NS,
        }))
        assert h is not None and h.has_any_signal()


class TestTcpProbe:
    def _basic(self, **overrides):
        block = {
            "port": 12345,
            "send_ascii": "QUERY\r",
            "expect": "RESPONSE_PREFIX",
        }
        block.update(overrides)
        return _drv("widget", tcp_probe=block)

    def test_basic(self):
        h = parse_driver_discovery(self._basic())
        assert h is not None
        spec = h.tcp_probe
        assert spec is not None
        assert spec.kind == "tcp"
        assert spec.port == 12345
        assert spec.send == b"QUERY\r"
        assert spec.response_match.contains == "RESPONSE_PREFIX"
        assert spec.timeout_ms == 3000  # default
        assert spec.cross_vendor is False
        assert spec.probe_id == "custom_widget_tcp"

    def test_send_hex(self):
        h = parse_driver_discovery(self._basic(send_ascii=None, send_hex="AA55BB"))
        assert h is not None
        assert h.tcp_probe.send == bytes.fromhex("AA55BB")

    def test_expect_regex(self):
        h = parse_driver_discovery(self._basic(expect=None, expect_regex=r"^Hello (\w+)$"))
        assert h is not None
        assert h.tcp_probe.response_match.regex.pattern == r"^Hello (\w+)$"

    def test_expect_hex_prefix(self):
        h = parse_driver_discovery(self._basic(expect=None, expect_hex="AA55"))
        assert h is not None
        assert h.tcp_probe.response_match.starts_with == bytes.fromhex("AA55")

    def test_cross_vendor_flag(self):
        h = parse_driver_discovery(self._basic(cross_vendor=True))
        assert h is not None
        assert h.tcp_probe.cross_vendor is True

    def test_extract_manufacturer_sugar(self):
        h = parse_driver_discovery(self._basic(extract_manufacturer="AcmeCorp"))
        assert h is not None
        rules = {r.field_name: r for r in h.tcp_probe.extract}
        assert rules["manufacturer"].value == "AcmeCorp"

    def test_extract_dynamic_capture(self):
        h = parse_driver_discovery(self._basic(extract={
            "model": {"regex": r"model=(\S+)", "group": 1},
        }))
        assert h is not None
        rules = {r.field_name: r for r in h.tcp_probe.extract}
        assert rules["model"].regex.pattern == r"model=(\S+)"

    def test_extract_manufacturer_collision_with_extract(self):
        with pytest.raises(DiscoveryHintError, match="collides with extract.manufacturer"):
            parse_driver_discovery(self._basic(
                extract_manufacturer="AcmeCorp",
                extract={"manufacturer": "OtherCorp"},
            ))

    def test_connect_only_probe(self):
        # No send + no expect = connect-only TCP probe (matches every
        # responding port). Useful for "the box answers on this port"
        # signal — narrower than just open_ports.
        h = parse_driver_discovery(_drv(
            "widget", tcp_probe={"port": 12345},
        ))
        assert h is not None
        assert h.tcp_probe is not None
        assert h.tcp_probe.send == b""

    def test_send_without_match_rejected(self):
        # A TCP probe that sends bytes but no matcher would emit
        # evidence for any responding host. Useless, so rejected.
        with pytest.raises(DiscoveryHintError, match="declares no matcher"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_ascii": "x",
            }))

    def test_port_required(self):
        with pytest.raises(DiscoveryHintError, match="tcp_probe.port"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "send_ascii": "x", "expect": "y",
            }))

    @pytest.mark.parametrize("port", [0, -1, 70000])
    def test_port_out_of_range(self, port):
        with pytest.raises(DiscoveryHintError, match="tcp_probe.port"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": port, "send_ascii": "x", "expect": "y",
            }))

    def test_send_hex_and_ascii_both_rejected(self):
        with pytest.raises(DiscoveryHintError, match="send_hex and send_ascii"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_hex": "aa", "send_ascii": "x",
                "expect": "y",
            }))

    def test_invalid_hex_send(self):
        with pytest.raises(DiscoveryHintError, match="send_hex.*not valid hex"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_hex": "zz", "expect": "y",
            }))

    def test_invalid_regex(self):
        with pytest.raises(DiscoveryHintError, match="expect_regex failed to compile"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_ascii": "x", "expect_regex": "[",
            }))

    def test_invalid_expect_hex(self):
        with pytest.raises(DiscoveryHintError, match="expect_hex.*not valid hex"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_ascii": "x", "expect_hex": "zz",
            }))

    def test_timeout_capped(self):
        with pytest.raises(DiscoveryHintError, match="timeout_ms"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_ascii": "x", "expect": "y",
                "timeout_ms": 99999,
            }))

    def test_unknown_keys_rejected(self):
        with pytest.raises(DiscoveryHintError, match="unknown keys"):
            parse_driver_discovery(_drv("bad", tcp_probe={
                "port": 12345, "send_ascii": "x", "expect": "y",
                "weird_field": 42,
            }))


class TestUdpProbe:
    def test_basic(self):
        h = parse_driver_discovery(_drv("widget", udp_probe={
            "port": 6454, "send_hex": "417274", "expect_regex": "AcmeCorp",
        }))
        assert h is not None
        spec = h.udp_probe
        assert spec is not None
        assert spec.kind == "udp"
        assert spec.port == 6454
        assert spec.send == bytes.fromhex("417274")
        assert spec.timeout_ms == 2000  # default
        assert spec.probe_id == "custom_widget_udp"

    def test_udp_requires_send(self):
        # UDP probes need a query payload; without one there's nothing to
        # broadcast. Reject at parse time.
        with pytest.raises(DiscoveryHintError, match="must declare send_ascii or send_hex"):
            parse_driver_discovery(_drv("bad", udp_probe={
                "port": 6454, "expect": "y",
            }))

    def test_udp_requires_matcher(self):
        # UDP without an expect would emit evidence for any reply at all,
        # which is too noisy.
        with pytest.raises(DiscoveryHintError, match="needs exactly one"):
            parse_driver_discovery(_drv("bad", udp_probe={
                "port": 6454, "send_ascii": "x",
            }))

    def test_udp_rejects_multiple_matchers(self):
        # B9: declaring more than one expect_* silently AND-matches at
        # runtime; reject at parse time so the author has to pick.
        with pytest.raises(DiscoveryHintError, match="declares multiple matchers"):
            parse_driver_discovery(_drv("bad", udp_probe={
                "port": 6454, "send_ascii": "x",
                "expect_hex": "AB CD", "expect_regex": "Sony",
            }))

    def test_cross_vendor_flag_default_false(self):
        h = parse_driver_discovery(_drv("widget", udp_probe={
            "port": 6454, "send_ascii": "x", "expect": "y",
        }))
        assert h.udp_probe.cross_vendor is False

    def test_cross_vendor_must_be_bool(self):
        with pytest.raises(DiscoveryHintError, match="cross_vendor"):
            parse_driver_discovery(_drv("bad", udp_probe={
                "port": 6454, "send_ascii": "x", "expect": "y",
                "cross_vendor": "yes",
            }))


class TestPythonProbe:
    def test_string_path(self):
        h = parse_driver_discovery(_drv(
            "widget", python="./widget_discovery.py",
        ))
        assert h is not None
        assert h.python_probe is not None
        assert h.python_probe.file_path == "./widget_discovery.py"
        assert h.python_probe.cross_vendor is False
        assert h.python_probe.broadcast_probe_id == "custom_widget_companion_udp"
        assert h.python_probe.active_probe_id == "custom_widget_companion_tcp"

    def test_mapping_form(self):
        h = parse_driver_discovery(_drv("widget", python={
            "file": "./widget_discovery.py",
            "cross_vendor": True,
        }))
        assert h is not None
        assert h.python_probe.cross_vendor is True

    @pytest.mark.parametrize("written", [
        "./acme_probe.py", {"file": "acme_probe.py"}, {"file": "../other/discovery.py"},
    ])
    def test_a_name_the_scan_never_runs_is_refused_where_a_driver_is_written(self, written):
        """The scan runs ``*_discovery.py`` alone. The block still reads, so an
        installed driver naming such a file keeps loading."""
        read = read_discovery_block(_drv("widget", python=written))
        assert read.errors == []
        [said] = read.authored
        assert "never run" in said
        assert "write './widget_discovery.py' here" in said
        assert read.hint.python_probe is not None

    def test_a_discovery_file_named_as_one_draws_nothing(self):
        for named in ("./widget_discovery.py", "shared_discovery.py"):
            read = read_discovery_block(_drv("widget", python=named))
            assert (read.errors, read.authored) == ([], [])

    def test_empty_path_rejected(self):
        with pytest.raises(DiscoveryHintError, match="non-empty"):
            parse_driver_discovery(_drv("bad", python=""))

    def test_mapping_requires_file(self):
        with pytest.raises(DiscoveryHintError, match="python.file"):
            parse_driver_discovery(_drv("bad", python={"cross_vendor": True}))

    def test_mapping_unknown_keys_rejected(self):
        with pytest.raises(DiscoveryHintError, match="unknown keys"):
            parse_driver_discovery(_drv("bad", python={
                "file": "./x.py", "extra_field": "junk",
            }))


# ---------------------------------------------------------------------------
# Hints
# ---------------------------------------------------------------------------


class TestOuiHint:
    def test_list_of_prefixes(self):
        h = parse_driver_discovery(_drv("widget", oui=["00:0e:dd", "d8:34:ee"]))
        assert h is not None
        assert h.oui == ["00:0e:dd", "d8:34:ee"]

    def test_must_be_list(self):
        with pytest.raises(DiscoveryHintError, match="oui must be a list"):
            parse_driver_discovery(_drv("bad", oui="00:0e:dd"))

    def test_rejects_empty_string(self):
        with pytest.raises(DiscoveryHintError, match="oui entries"):
            parse_driver_discovery(_drv("bad", oui=[""]))


class TestHostnameHint:
    def test_list_of_patterns(self):
        h = parse_driver_discovery(_drv("widget", hostname=["^MXA", "^ANI"]))
        assert h is not None
        assert h.hostname == ["^MXA", "^ANI"]

    def test_must_be_list(self):
        with pytest.raises(DiscoveryHintError, match="hostname must be a list"):
            parse_driver_discovery(_drv("bad", hostname="^MXA"))


class TestPortOpenHint:
    def test_list_of_ports(self):
        h = parse_driver_discovery(_drv("widget", port_open=[1710, 4352]))
        assert h is not None
        assert h.port_open == [1710, 4352]

    def test_must_be_list(self):
        with pytest.raises(DiscoveryHintError, match="port_open must be a list"):
            parse_driver_discovery(_drv("bad", port_open="1710"))

    def test_rejects_non_int(self):
        with pytest.raises(DiscoveryHintError, match="must be integers"):
            parse_driver_discovery(_drv("bad", port_open=["1710"]))

    def test_rejects_bool(self):
        # Bool is an int subclass — explicitly rejected.
        with pytest.raises(DiscoveryHintError, match="must be integers"):
            parse_driver_discovery(_drv("bad", port_open=[True]))

    def test_rejects_out_of_range(self):
        with pytest.raises(DiscoveryHintError, match="out of range"):
            parse_driver_discovery(_drv("bad", port_open=[0]))
        with pytest.raises(DiscoveryHintError, match="out of range"):
            parse_driver_discovery(_drv("bad", port_open=[70000]))

    @pytest.mark.parametrize("port", [22, 80, 443, 8000, 8080, 8443, 8888])
    def test_rejects_too_generic(self, port):
        with pytest.raises(DiscoveryHintError, match="too generic"):
            parse_driver_discovery(_drv("bad", port_open=[port]))


class TestManufacturerAliasHint:
    def test_list_of_aliases(self):
        h = parse_driver_discovery(_drv(
            "widget",
            manufacturer_alias=["AcmeCorp", "Acme Corporation", "Acme"],
        ))
        assert h is not None
        # Aliases normalize to lowercase + stripped.
        assert h.manufacturer_alias == ["acmecorp", "acme corporation", "acme"]

    def test_strips_whitespace(self):
        h = parse_driver_discovery(_drv(
            "widget", manufacturer_alias=["  AcmeCorp  "],
        ))
        assert h is not None
        assert h.manufacturer_alias == ["acmecorp"]

    def test_dedup_case_insensitive(self):
        h = parse_driver_discovery(_drv(
            "widget", manufacturer_alias=["AcmeCorp", "acmecorp", " ACMECORP "],
        ))
        assert h is not None
        assert h.manufacturer_alias == ["acmecorp"]

    def test_must_be_list(self):
        with pytest.raises(DiscoveryHintError, match="manufacturer_alias must be a list"):
            parse_driver_discovery(_drv("bad", manufacturer_alias="AcmeCorp"))

    def test_rejects_non_string(self):
        with pytest.raises(DiscoveryHintError, match="must be strings"):
            parse_driver_discovery(_drv("bad", manufacturer_alias=[123]))

    def test_rejects_empty_string(self):
        with pytest.raises(DiscoveryHintError, match="non-empty"):
            parse_driver_discovery(_drv("bad", manufacturer_alias=[""]))


class TestSnmpPenHint:
    def test_positive_int(self):
        h = parse_driver_discovery(_drv("widget", snmp_pen=17049))
        assert h is not None
        assert h.snmp_pen == 17049

    def test_must_be_positive_int(self):
        with pytest.raises(DiscoveryHintError, match="snmp_pen"):
            parse_driver_discovery(_drv("bad", snmp_pen="17049"))


# ---------------------------------------------------------------------------
# Top-level parser behavior
# ---------------------------------------------------------------------------


class TestTopLevelParser:
    def test_template_drivers_skipped(self):
        h = parse_driver_discovery({"id": "generic_tcp", "discovery": {}})
        assert h is None

    def test_missing_id_rejected(self):
        with pytest.raises(DiscoveryHintError, match="missing required 'id'"):
            parse_driver_discovery({"discovery": {}})

    def test_discovery_must_be_mapping(self):
        with pytest.raises(DiscoveryHintError, match="must be a mapping"):
            parse_driver_discovery({"id": "x", "discovery": "garbage"})

    def test_unknown_top_level_keys_rejected(self):
        with pytest.raises(DiscoveryHintError, match="unknown keys"):
            parse_driver_discovery(_drv("bad", typo_field=["x"]))

    def test_no_signals_warns_but_loads(self, caplog):
        # A driver that DECLARED a discovery block and put no signals in it
        # is almost certainly a mistake — log a warning, but don't reject.
        import logging
        with caplog.at_level(logging.WARNING, logger="discovery.hints"):
            h = parse_driver_discovery(_drv("ghost"))
        assert h is not None
        assert "ghost" in caplog.text
        assert "never participate in matching" in caplog.text

    def test_no_discovery_block_at_all_is_silent(self, caplog):
        """Declaring no block is the normal state, not a mistake.

        A serial projector, a software endpoint, or any driver built in the
        Driver Builder without hints simply isn't discoverable. Warning about
        it puts an orange badge in the IDE's activity feed next to a correct
        driver — and the message ("discovery block declares no fingerprints")
        isn't even true when there is no block.
        """
        import logging
        driver = {
            "id": "serial_only",
            "name": "Serial Only",
            "manufacturer": "Acme",
            "category": "audio",
            "transport": "serial",
        }
        assert "discovery" not in driver
        with caplog.at_level(logging.WARNING, logger="discovery.hints"):
            h = parse_driver_discovery(driver)
        assert h is not None  # still parses, still loads
        assert "never participate in matching" not in caplog.text

    def test_fingerprint_alone_silences_warning(self, caplog):
        import logging
        with caplog.at_level(logging.WARNING, logger="discovery.hints"):
            parse_driver_discovery(_drv("widget", mdns="_widget._tcp.local."))
        assert "never participate in matching" not in caplog.text

    def test_hint_alone_silences_warning(self, caplog):
        import logging
        with caplog.at_level(logging.WARNING, logger="discovery.hints"):
            parse_driver_discovery(_drv("widget", oui=["00:0e:dd"]))
        assert "never participate in matching" not in caplog.text


# ---------------------------------------------------------------------------
# The ``requires:`` platform gate
# ---------------------------------------------------------------------------


class TestRequiresGate:
    """``discovery.requires`` — the catalog's schema-compatibility gate.

    The catalog build stamps it onto blocks whose features an older
    parser would silently mis-read. A platform at or above the named
    version parses normally; an older one skips the driver's hints
    cleanly (and a parser that predates the gate rejects the unknown
    key — same per-driver skip either way).
    """

    def test_requires_at_platform_version_parses(self, monkeypatch):
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.23.0",
        )
        h = parse_driver_discovery(_drv(
            "widget", requires="0.23.0", ssdp={
                "device_type": "urn:foo:device:Fam:1", "model": "W-6",
            },
        ))
        assert h is not None
        assert dict(h.ssdp[0].fields) == {"model": "W-6"}

    def test_requires_older_than_platform_parses(self, monkeypatch):
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.24.1",
        )
        h = parse_driver_discovery(_drv("widget", requires="0.23.0", oui=["00:0a:45"]))
        assert h is not None
        assert h.oui == ["00:0a:45"]

    def test_requires_newer_than_platform_skips_cleanly(self, monkeypatch, caplog):
        import logging
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.22.0",
        )
        with caplog.at_level(logging.INFO, logger="discovery.hints"):
            h = parse_driver_discovery(_drv(
                "widget", requires="0.23.0", ssdp={
                    "device_type": "urn:foo:device:Fam:1", "model": "W-6",
                },
            ))
        assert h is None
        assert "requires platform 0.23.0" in caplog.text

    def test_requires_gates_before_unknown_key_check(self, monkeypatch):
        # A future catalog gates a feature this platform doesn't know.
        # The gate must win: skip cleanly, not raise about the unknown key.
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.23.0",
        )
        h = parse_driver_discovery(_drv(
            "widget", requires="0.99.0", future_fingerprint={"port": 1},
        ))
        assert h is None

    def test_requires_skip_keeps_rest_of_registry_alive(self, monkeypatch):
        # The per-driver skip is the whole point: one gated driver must
        # not take the other drivers' hints down with it.
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.22.0",
        )
        registry = [
            _drv("gated", requires="0.23.0", ssdp={
                "device_type": "urn:foo:device:Fam:1", "model": "W-6",
            }),
            _drv("plain", mdns="_widget._tcp.local."),
        ]
        hints = load_discovery_hints(registry)
        assert [h.driver_id for h in hints] == ["plain"]
        idx = build_signal_index(hints)
        assert idx.find_strong(KIND_MDNS, "_widget._tcp.local.") is not None

    def test_unparseable_requires_skips_conservatively(self, monkeypatch):
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.23.0",
        )
        assert parse_driver_discovery(_drv("widget", requires="latest")) is None

    def test_non_string_requires_rejected(self):
        with pytest.raises(DiscoveryHintError, match="requires"):
            parse_driver_discovery(_drv("widget", requires=23))

    def test_a_release_candidate_skips_a_block_its_release_gates(self, monkeypatch):
        # A release candidate is older than its release (the version rule).
        for running in ("0.23.0-rc1", "0.23.0rc1"):
            monkeypatch.setattr(
                "openavc.discovery.hints._platform_version", lambda running=running: running,
            )
            assert parse_driver_discovery(
                _drv("widget", requires="0.23.0", oui=["00:0a:45"])
            ) is None, running

    def test_a_frozen_build_reads_a_block_an_older_release_gates(self, monkeypatch):
        # A frozen build reports its release candidate in Python's spelling.
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.24.0rc2",
        )
        h = parse_driver_discovery(_drv("widget", requires="0.23.0", oui=["00:0a:45"]))
        assert h is not None

    def test_a_block_gated_on_a_release_candidate_reads_from_it(self, monkeypatch):
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.23.0rc1",
        )
        h = parse_driver_discovery(_drv("widget", requires="0.23.0-rc1", oui=["00:0a:45"]))
        assert h is not None

    def test_two_part_requires_compares_correctly(self, monkeypatch):
        monkeypatch.setattr(
            "openavc.discovery.hints._platform_version", lambda: "0.23.0",
        )
        h = parse_driver_discovery(_drv("widget", requires="0.23", oui=["00:0a:45"]))
        assert h is not None


# ---------------------------------------------------------------------------
# Signal-index builder
# ---------------------------------------------------------------------------


class TestSignalIndexBuilder:
    def test_mdns_collision_drops_later_rule(self, caplog):
        # Collisions are authoring errors (CI rejects them), but at
        # runtime the index must degrade by one rule, not abort — the
        # first claim wins and the collider is dropped with a log line.
        import logging
        registry = [
            _drv("a", mdns="_widget._tcp.local."),
            _drv("b", mdns="_widget._tcp.local."),
        ]
        hints = load_discovery_hints(registry)
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(hints)
        rule = idx.find_strong(KIND_MDNS, "_widget._tcp.local.")
        assert rule is not None and rule.driver_id == "a"
        assert "Dropping colliding discovery rule" in caplog.text
        assert "Signal collision" in caplog.text

    def test_mdns_txt_filter_disambiguates(self):
        registry = [
            _drv("a", mdns={
                "service": "_http._tcp.local.",
                "txt": {"manufacturer": "AcmeCorp"},
            }),
            _drv("b", mdns={
                "service": "_http._tcp.local.",
                "txt": {"manufacturer": "OtherCorp"},
            }),
        ]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(
            KIND_MDNS, "_http._tcp.local.", txt={"manufacturer": "OtherCorp"},
        )
        assert rule is not None and rule.driver_id == "b"

    def test_mdns_instance_patterns_share_a_service(self, caplog):
        import logging
        registry = [
            _drv("acme_hub", mdns={"service": "_acme-ctl._tcp.local.", "instance_pattern": "^AcmeHub"}),
            _drv("acme_relay", mdns={"service": "_acme-ctl._tcp.local.", "instance_pattern": "^AcmeRelay"}),
        ]
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(load_discovery_hints(registry))
        assert "Dropping colliding discovery rule" not in caplog.text
        rule = idx.find_strong(KIND_MDNS, "_acme-ctl._tcp.local.", instance="AcmeRelay12")
        assert rule is not None and rule.driver_id == "acme_relay"

    def test_ssdp_collision_drops_later_rule(self, caplog):
        import logging
        registry = [
            _drv("a", ssdp="urn:foo:device:Bar:1"),
            _drv("b", ssdp="urn:foo:device:Bar:1"),
        ]
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_SSDP, "urn:foo:device:Bar:1")
        assert rule is not None and rule.driver_id == "a"
        assert "Dropping colliding discovery rule" in caplog.text

    def test_ssdp_shared_urn_split_by_model_filter(self):
        # A vendor family advertising one URN: each driver filters on the
        # modelName from the UPnP device description.
        registry = [
            _drv("widget_a", ssdp={
                "device_type": "urn:foo:device:AcmeFamily:1",
                "model": "Widget-6",
            }),
            _drv("widget_b", ssdp={
                "device_type": "urn:foo:device:AcmeFamily:1",
                "model": "Widget-6a",
            }),
        ]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(
            KIND_SSDP, "urn:foo:device:AcmeFamily:1", txt={"model": "Widget-6a"},
        )
        assert rule is not None and rule.driver_id == "widget_b"
        # Exact match — "Widget-6" must not claim a "Widget-6a" observation.
        rule = idx.find_strong(
            KIND_SSDP, "urn:foo:device:AcmeFamily:1", txt={"model": "Widget-6"},
        )
        assert rule is not None and rule.driver_id == "widget_a"
        # No description fields observed -> no filtered rule can match.
        assert idx.find_strong(KIND_SSDP, "urn:foo:device:AcmeFamily:1") is None

    def test_ssdp_identical_model_filters_drop_later_rule(self, caplog):
        import logging
        registry = [
            _drv("a", ssdp={
                "device_type": "urn:foo:device:AcmeFamily:1",
                "model": "Widget-6",
            }),
            _drv("b", ssdp={
                "device_type": "urn:foo:device:AcmeFamily:1",
                "model": "Widget-6",
            }),
        ]
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(
            KIND_SSDP, "urn:foo:device:AcmeFamily:1", txt={"model": "Widget-6"},
        )
        assert rule is not None and rule.driver_id == "a"
        assert "Dropping colliding discovery rule" in caplog.text

    def test_ssdp_unfiltered_claim_dropped_not_shadowing_filtered(self, caplog):
        # An unfiltered claim arriving after a filtered one would shadow
        # it — the collider is dropped and the filtered claim survives.
        import logging
        registry = [
            _drv("a", ssdp={
                "device_type": "urn:foo:device:AcmeFamily:1",
                "model": "Widget-6",
            }),
            _drv("b", ssdp="urn:foo:device:AcmeFamily:1"),
        ]
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(
            KIND_SSDP, "urn:foo:device:AcmeFamily:1", txt={"model": "Widget-6"},
        )
        assert rule is not None and rule.driver_id == "a"
        assert idx.find_strong(KIND_SSDP, "urn:foo:device:AcmeFamily:1") is None
        assert "Dropping colliding discovery rule" in caplog.text

    def test_collision_drops_one_rule_not_the_driver(self, caplog):
        # The collider's OTHER rules stay live — isolation is per-rule.
        import logging
        registry = [
            _drv("a", ssdp="urn:foo:device:Bar:1"),
            _drv("b", ssdp="urn:foo:device:Bar:1", tcp_probe={
                "port": 12345, "send_ascii": "x", "expect": "y",
            }),
        ]
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(load_discovery_hints(registry))
        probe = idx.find_strong(KIND_ACTIVE_PROBE, "custom_b_tcp")
        assert probe is not None and probe.driver_id == "b"

    def test_ws_discovery_indexed_by_local_name(self):
        registry = [_drv("widget", ws_discovery={
            "type": "AcmeTransmitter", "namespace": ACME_NS, "cross_vendor": True,
        })]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_WS_DISCOVERY, "AcmeTransmitter")
        assert rule is not None and rule.driver_id == "widget"
        assert rule.generic is True

    def test_ws_discovery_shared_type_split_by_scope_filter(self):
        registry = [
            _drv("widget_a", ws_discovery={
                "type": "AcmeTransmitter", "namespace": ACME_NS, "hardware": "W-100",
            }),
            _drv("widget_b", ws_discovery={
                "type": "AcmeTransmitter", "namespace": ACME_NS, "hardware": "W-200",
            }),
        ]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_WS_DISCOVERY, "AcmeTransmitter", txt={"hardware": "w-200"})
        assert rule is not None and rule.driver_id == "widget_b"
        assert idx.find_strong(KIND_WS_DISCOVERY, "AcmeTransmitter") is None

    def test_ws_discovery_collision_drops_later_rule(self, caplog):
        import logging
        registry = [
            _drv("a", ws_discovery={"type": "AcmeTransmitter", "namespace": ACME_NS}),
            _drv("b", ws_discovery={"type": "AcmeTransmitter", "namespace": ACME_NS}),
        ]
        with caplog.at_level(logging.ERROR, logger="discovery.hints"):
            idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_WS_DISCOVERY, "AcmeTransmitter")
        assert rule is not None and rule.driver_id == "a"
        assert "Dropping colliding discovery rule" in caplog.text

    def test_amx_ddp_indexed(self):
        registry = [_drv("widget", amx_ddp={"make": "AcmeCorp"})]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_AMX_DDP, "AcmeCorp/*")
        assert rule is not None and rule.driver_id == "widget"

    def test_tcp_probe_registered_as_active_probe(self):
        registry = [_drv("widget", tcp_probe={
            "port": 12345, "send_ascii": "x", "expect": "y",
        })]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_ACTIVE_PROBE, "custom_widget_tcp")
        assert rule is not None and rule.driver_id == "widget"
        assert rule.generic is False

    def test_udp_probe_registered_as_broadcast(self):
        registry = [_drv("widget", udp_probe={
            "port": 6454, "send_ascii": "x", "expect": "y",
        })]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_BROADCAST, "custom_widget_udp")
        assert rule is not None and rule.driver_id == "widget"

    def test_cross_vendor_flag_flows_to_signal_rule(self):
        registry = [_drv("widget", tcp_probe={
            "port": 12345, "send_ascii": "x", "expect": "y",
            "cross_vendor": True,
        })]
        idx = build_signal_index(load_discovery_hints(registry))
        rule = idx.find_strong(KIND_ACTIVE_PROBE, "custom_widget_tcp")
        assert rule is not None
        assert rule.generic is True

    def test_python_probe_registers_two_synthetic_ids(self):
        registry = [_drv("widget", python={
            "file": "./widget_discovery.py", "cross_vendor": True,
        })]
        idx = build_signal_index(load_discovery_hints(registry))
        bcast = idx.find_strong(KIND_BROADCAST, "custom_widget_companion_udp")
        assert bcast is not None
        assert bcast.generic is True
        active = idx.find_strong(KIND_ACTIVE_PROBE, "custom_widget_companion_tcp")
        assert active is not None
        assert active.generic is True

    def test_oui_collision_allowed(self):
        # Hints (soft signals) are allowed to overlap — produces possible state.
        registry = [
            _drv("dsp_a", tcp_probe={
                "port": 1234, "send_ascii": "x", "expect": "y",
            }, oui=["78:45:01"]),
            _drv("dsp_b", tcp_probe={
                "port": 5678, "send_ascii": "x", "expect": "y",
            }, oui=["78:45:01"]),
        ]
        idx = build_signal_index(load_discovery_hints(registry))
        assert sorted(idx.find_soft_oui("78:45:01:11:22:33")) == ["dsp_a", "dsp_b"]

    def test_indexing_covers_all_fingerprints_and_hints(self):
        registry = [
            _drv(
                "kitchen_sink",
                mdns="_widget._tcp.local.",
                ssdp="urn:foo:device:Bar:1",
                amx_ddp={"make": "AcmeCorp", "model_pattern": "Widget*"},
                tcp_probe={
                    "port": 12345, "send_ascii": "x", "expect": "y",
                },
                udp_probe={
                    "port": 6454, "send_ascii": "x", "expect": "y",
                },
                python={"file": "./kitchen_sink_discovery.py"},
                snmp_pen=17049,
                oui=["00:05:a6"],
                hostname=["^kitchen-"],
                port_open=[1710],
                manufacturer_alias=["AcmeCorp", "AcmeWidgets"],
            ),
        ]
        idx = build_signal_index(load_discovery_hints(registry))
        assert idx.find_strong(KIND_MDNS, "_widget._tcp.local.") is not None
        assert idx.find_strong(KIND_SSDP, "urn:foo:device:Bar:1") is not None
        assert idx.find_strong(KIND_AMX_DDP, "AcmeCorp/Widget*") is not None
        assert idx.find_strong(KIND_ACTIVE_PROBE, "custom_kitchen_sink_tcp") is not None
        assert idx.find_strong(KIND_BROADCAST, "custom_kitchen_sink_udp") is not None
        assert idx.find_strong(KIND_BROADCAST, "custom_kitchen_sink_companion_udp") is not None
        assert idx.find_strong(KIND_ACTIVE_PROBE, "custom_kitchen_sink_companion_tcp") is not None
        assert idx.find_soft_pen(17049) == ["kitchen_sink"]
        assert idx.find_soft_oui("00:05:a6:aa:bb:cc") == ["kitchen_sink"]
        assert idx.find_soft_hostname("kitchen-widget-1") == ["kitchen_sink"]
        assert idx.find_soft_open_port(1710) == ["kitchen_sink"]
        assert idx.find_soft_vendor_string("AcmeCorp") == ["kitchen_sink"]
        assert idx.find_soft_vendor_string("acmewidgets") == ["kitchen_sink"]

    def test_port_open_collision_allowed(self):
        # Hints are soft — multiple drivers can claim the same port.
        registry = [
            _drv("a", tcp_probe={
                "port": 1234, "send_ascii": "x", "expect": "y",
            }, port_open=[1710]),
            _drv("b", oui=["00:11:22"], port_open=[1710]),
        ]
        idx = build_signal_index(load_discovery_hints(registry))
        assert sorted(idx.find_soft_open_port(1710)) == ["a", "b"]

    def test_no_signals_loads_but_registers_nothing(self, caplog):
        # The warning path runs and the index doesn't register the driver.
        import logging
        registry = [_drv("ghost")]
        with caplog.at_level(logging.WARNING, logger="discovery.hints"):
            hints = load_discovery_hints(registry)
        idx = build_signal_index(hints)
        assert idx.driver_count() == 0
