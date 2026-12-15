"""Which release first reads each part of a driver's discovery block.

The contract's registry (``drivers/spec.py``) records it once:
``discovery_since`` on the block, the release whose reader first read it, and on
each key a later release added. ``drivers/discovery_release`` reads that into
the releases a block needs (``discovery_releases``) and the ``requires:`` the
driver catalog writes the block with (``discovery_requires``), so a release
that would misread or refuse a newer key skips the block instead.
"""
from __future__ import annotations

from typing import Any

import pytest

from openavc.drivers import spec
from openavc.drivers.discovery_release import (
    FORMS,
    discovery_releases,
    discovery_requires,
    discovery_stamp_errors,
)
from openavc.drivers.spec import platform_requirements

# What the first reader of the block (0.11.0) read, read off that release's
# parser: its key sets for the block, a probe and each entry. Every key added
# since names the release that first read it, so a new key cannot go in
# without saying which releases can read a block that uses it.
_FIRST_READER_KEYS: dict[str, frozenset[str]] = {
    "discoveryBlock": frozenset({
        "mdns", "ssdp", "amx_ddp", "tcp_probe", "udp_probe", "python",
        "oui", "hostname", "port_open", "manufacturer_alias", "snmp_pen",
    }),
    "tcpProbe": frozenset({
        "port", "send_hex", "send_ascii", "expect", "expect_regex", "expect_hex",
        "cross_vendor", "timeout_ms", "extract", "extract_manufacturer",
    }),
    "udpProbe": frozenset({
        "port", "send_hex", "send_ascii", "expect", "expect_regex", "expect_hex",
        "cross_vendor", "timeout_ms", "extract", "extract_manufacturer",
    }),
    "mdnsItem": frozenset({"service", "txt", "cross_vendor"}),
    "ssdpItem": frozenset({"device_type", "cross_vendor"}),
    "amxDdpItem": frozenset({"make", "model_pattern", "cross_vendor"}),
    "pythonProbe": frozenset({"file", "cross_vendor"}),
    "extractField": frozenset({"regex", "group"}),
}


def _object_nodes(node: Any, owner: str, marked: bool = False):
    """Each (definition, key, field node, marked) under ``node``: ``marked`` when
    the field or a node holding it names its own first release."""
    if not isinstance(node, dict):
        return
    if "ref" in node:
        yield from _object_nodes(spec.DEFS[node["ref"]], node["ref"], marked)
        return
    for key, sub in (node.get("fields") or {}).items():
        own = marked or bool(sub.get("discovery_since"))
        yield owner, key, sub, own
        yield from _object_nodes(sub, owner, own)
    for part in ("items", "extra"):
        yield from _object_nodes(node.get(part), owner, marked)
    for combinator in ("one_of", "any_of", "all_of"):
        for branch in node.get(combinator, ()):
            yield from _object_nodes(branch, owner, marked)


def _discovery_fields():
    return list(_object_nodes(spec.DEFS["discoveryBlock"], "discoveryBlock"))


def test_the_block_names_the_release_that_first_read_it() -> None:
    assert spec.DEFS["discoveryBlock"]["discovery_since"] == "0.11.0"


def test_every_key_a_later_release_added_names_that_release() -> None:
    unmarked = sorted(
        f"{owner}.{key}"
        for owner, key, _, marked in _discovery_fields()
        if not marked and key not in _FIRST_READER_KEYS.get(owner, frozenset())
    )
    assert unmarked == []


def test_every_release_named_is_a_version() -> None:
    named = [sub["discovery_since"] for _, _, sub, _ in _discovery_fields() if sub.get("discovery_since")]
    assert named
    assert [v for v in named if spec.parse_version(v) is None] == []


_BLOCK = [("discovery", "0.11.0")]


@pytest.mark.parametrize(("block", "releases"), [
    ({"mdns": "_acme._tcp"}, _BLOCK),
    ({}, _BLOCK),
    ({"tcp_probe": {"port": 443, "tls": True}},
     [("discovery.tcp_probe.tls", "0.15.0"), *_BLOCK]),
    ({"ssdp": ["urn:a", {"device_type": "urn:b", "model": "Widget"}]},
     [("discovery.ssdp[1].model", "0.23.0"), *_BLOCK]),
    ({"ssdp": {"device_type": "urn:b", "friendly_name": "Widget"}},
     [("discovery.ssdp.friendly_name", "0.23.0"), *_BLOCK]),
    ({"tcp_probe": {"port": 443, "tls": True, "cert_subject": "CN=ACME-"}},
     [("discovery.tcp_probe.cert_subject", "0.24.0"),
      ("discovery.tcp_probe.tls", "0.15.0"), *_BLOCK]),
    ({"tcp_probe": {"port": 23, "send_ascii": "ID?", "expect": "ACME",
                    "then": {"send_ascii": "BIG?", "expect_silence": True}}},
     [("discovery.tcp_probe.then", "0.32.0"), *_BLOCK]),
    ({"udp_probe": {"port": 40001, "send_hex": "AC", "expect_hex": "AD", "reply_port": 40002}},
     [("discovery.udp_probe.reply_port", "0.37.2"), *_BLOCK]),
    ({"ws_discovery": {"type": "AcmeTransmitter", "namespace": "http://example.com/acme"}},
     [("discovery.ws_discovery", "0.42.1"), *_BLOCK]),
    ({"ws_discovery": [{"type": "AcmeTransmitter", "namespace": "http://example.com/acme",
                        "hardware": "W-100"}]},
     [("discovery.ws_discovery", "0.42.1"), *_BLOCK]),
    ({"requires": "0.30.0", "mdns": "_acme._tcp"},
     [("discovery.requires", "0.23.0"), *_BLOCK]),
])
def test_a_block_needs_the_release_of_each_field_it_uses(block: dict, releases: list) -> None:
    assert discovery_releases(block) == releases


@pytest.mark.parametrize("block", [
    {"tcp_probe": {"port": 23, "then": None}},
    {"udp_probe": {"port": 40001, "reply_port": None}},
    {"ssdp": [{"device_type": "urn:b", "model": None}]},
    {"tcp_probe": {"port": 443, "tls": None, "cert_subject": None}},
])
def test_a_key_written_with_no_value_needs_no_release(block: dict) -> None:
    """The reader reads a null as not declared, so it asks no newer reader."""
    assert discovery_releases(block) == _BLOCK


@pytest.mark.parametrize("block", [
    # A key one kind of probe does not take is the reader's to refuse; it asks
    # no release of its own.
    {"tcp_probe": {"port": 23, "reply_port": 40002}},
    {"udp_probe": {"port": 40001, "then": {"send_ascii": "x"}}},
    # A probe that is not a mapping has no keys to read.
    {"tcp_probe": "acme"},
])
def test_a_key_its_place_does_not_take_needs_no_release(block: dict) -> None:
    assert discovery_releases(block) == _BLOCK


@pytest.mark.parametrize(("block", "stamp"), [
    ({"mdns": "_acme._tcp"}, None),
    ({}, None),
    # Read from 0.15.0, before any release read `requires:`: a stamp would make
    # 0.15.0 to 0.22 refuse a block they read in full.
    ({"tcp_probe": {"port": 443, "tls": True}}, None),
    ({"ssdp": [{"device_type": "urn:b", "model": "Widget"}]}, "0.23.0"),
    ({"tcp_probe": {"port": 443, "tls": True, "cert_subject": "CN=ACME-"}}, "0.24.0"),
    ({"tcp_probe": {"port": 23, "then": {}}, "udp_probe": {"port": 1, "reply_port": 2}}, "0.37.2"),
    ({"mdns": "_acme._tcp",
      "ws_discovery": {"type": "AcmeTransmitter", "namespace": "http://example.com/acme"}},
     "0.42.1"),
    # A written `requires:` is the stamp, not a field it is stamped for.
    ({"requires": "0.1.0", "mdns": "_acme._tcp"}, None),
    ({"requires": "0.1.0", "tcp_probe": {"port": 23, "then": {}}}, "0.32.0"),
])
def test_the_requires_a_block_is_written_with(block: dict, stamp: str | None) -> None:
    assert discovery_requires(block) == stamp


def test_a_discovery_field_raises_no_driver_floor() -> None:
    """An older release skips the block; it still installs and runs the driver."""
    block = {
        "ssdp": [{"device_type": "urn:b", "model": "Widget"}],
        "tcp_probe": {"port": 443, "tls": True, "cert_subject": "CN=ACME-",
                      "then": {"send_ascii": "BIG?", "expect_silence": True}},
        "udp_probe": {"port": 40001, "send_hex": "AC", "expect_hex": "AD", "reply_port": 40002},
    }
    assert platform_requirements({"discovery": block}) == []
    assert platform_requirements({"discovery": block}, "python") == []


def test_the_release_reaches_the_published_documentation() -> None:
    cert_subject = spec.DEFS["tcpProbe"]["fields"]["cert_subject"]
    assert spec.node_doc(cert_subject).endswith(
        "Discovery reads it from platform 0.24.0; it does not raise min_platform_version."
    )
    assert "0.24.0" not in cert_subject["doc"]


# --- a form a later release reads ----------------------------------------------
#
# An OUI hint of 7 or 9 hex digits names a maker's IEEE MA-M or MA-S block. A
# release before 0.36.0 cuts it to its first three octets and credits that maker
# with every device in the whole shared block.


@pytest.mark.parametrize(("oui", "releases"), [
    (["18:66:96:1"], [("discovery.oui[0]", "0.36.0"), *_BLOCK]),
    (["00:11:22", "70-B3-D5-75-D"], [("discovery.oui[1]", "0.36.0"), *_BLOCK]),
    (["001122"], _BLOCK),
    (["00:11:22:33:44:55"], _BLOCK),
    (["00:11"], _BLOCK),
    ([5], _BLOCK),
])
def test_an_oui_block_needs_the_release_that_reads_it_as_one(oui: list, releases: list) -> None:
    assert discovery_releases({"oui": oui}) == releases


def test_an_oui_block_is_stamped_and_a_three_octet_prefix_is_not() -> None:
    assert discovery_requires({"oui": ["18:66:96:1"]}) == "0.36.0"
    assert discovery_requires({"oui": ["00:11:22"]}) is None


def test_the_form_s_release_reaches_the_published_documentation() -> None:
    item = spec.DEFS["discoveryBlock"]["fields"]["oui"]["items"]
    assert "0.36.0" in spec.node_doc(item)


def _every_node(node: Any):
    if not isinstance(node, dict):
        return
    yield node
    if "ref" in node:
        yield from _every_node(spec.DEFS[node["ref"]])
    for sub in (node.get("fields") or {}).values():
        yield from _every_node(sub)
    for part in ("items", "extra"):
        yield from _every_node(node.get(part))
    for combinator in ("one_of", "any_of", "all_of"):
        for branch in node.get(combinator, ()):
            yield from _every_node(branch)


def test_every_form_the_contract_names_has_its_test() -> None:
    forms = [
        form["form"]
        for node in _every_node(spec.DEFS["discoveryBlock"])
        for form in node.get("discovery_since_forms") or ()
    ]
    assert forms
    assert [form for form in forms if form not in FORMS] == []


# --- the stamp a published driver file carries ---------------------------------
#
# A release from 0.23.0 skips a block whose ``requires:`` names a newer one, but
# only the copy that carries it: the installed file is the driver file itself,
# so a block newer than the driver's floor is stamped there. A YAML loader
# before 0.23.0 refuses the whole driver over the key, so a YAML file that
# carries one declares at least 0.23.0; a Python driver's hints are skipped there.

_THEN = {"tcp_probe": {"port": 23, "send_ascii": "ID?", "expect": "ACME",
                       "then": {"send_ascii": "BIG?", "expect_silence": True}}}


def _driver(discovery: Any, floor: Any = "0.25.0") -> dict[str, Any]:
    driver: dict[str, Any] = {"id": "acme_widget", "discovery": discovery}
    if floor is not ...:
        driver["min_platform_version"] = floor
    return driver


def test_a_block_newer_than_the_floor_is_stamped_in_the_file() -> None:
    assert discovery_stamp_errors(_driver(_THEN)) == [
        'discovery uses discovery.tcp_probe.then, which needs platform 0.32.0, but '
        'min_platform_version is "0.25.0". Add requires: "0.32.0" to the discovery '
        "block, so a release before 0.32.0 still installs the driver and skips only "
        'its discovery hints, or raise min_platform_version to "0.32.0".'
    ]


@pytest.mark.parametrize("tier", ["yaml", "python"])
@pytest.mark.parametrize("stamp", ["0.32.0", "0.40.0", "0.32"])
def test_a_stamp_at_or_past_the_block_s_release_is_enough(stamp: str, tier: str) -> None:
    assert discovery_stamp_errors(_driver({"requires": stamp, **_THEN}), tier) == []


def test_a_stamp_older_than_the_block_s_release_is_raised() -> None:
    assert discovery_stamp_errors(_driver({"requires": "0.30.0", **_THEN})) == [
        'discovery.requires is "0.30.0", but the block uses discovery.tcp_probe.then, '
        'which needs platform 0.32.0. Raise it to "0.32.0".'
    ]


def test_a_release_candidate_stamp_is_older_than_its_release() -> None:
    assert discovery_stamp_errors(_driver({"requires": "0.32.0-rc1", **_THEN})) == [
        'discovery.requires is "0.32.0-rc1", but the block uses discovery.tcp_probe.then, '
        'which needs platform 0.32.0. Raise it to "0.32.0".'
    ]


@pytest.mark.parametrize("floor", ["0.32.0", "0.40.0"])
def test_a_floor_that_reads_the_block_needs_no_stamp(floor: str) -> None:
    assert discovery_stamp_errors(_driver(_THEN, floor)) == []


def test_a_release_candidate_floor_is_older_than_its_release() -> None:
    assert len(discovery_stamp_errors(_driver(_THEN, "0.32.0-rc1"))) == 1


def test_a_block_every_release_it_reaches_reads_needs_no_stamp() -> None:
    assert discovery_stamp_errors(_driver({"oui": ["00:11:22"]}, ...)) == []
    assert discovery_stamp_errors(_driver({"oui": ["00:11:22"]}, "0.6.0")) == []


# --- a key read before any release reads requires: ------------------------------
#
# ``tls`` is read from 0.15.0. From 0.11.0, the first release whose reader read a
# block, a YAML loader refuses the whole driver over a key its reader does not
# know, and none of them reads ``requires:``, so only the floor keeps those
# releases out. A Python driver's hints are skipped there and the driver runs.

_TLS = {"tcp_probe": {"port": 443, "tls": True, "send_ascii": "ID?", "expect": "ACME"}}


def test_a_yaml_floor_covers_a_key_read_before_the_stamp_s_reader() -> None:
    assert discovery_stamp_errors(_driver(_TLS, "0.9.0")) == [
        'discovery uses discovery.tcp_probe.tls, which needs platform 0.15.0, but '
        'min_platform_version is "0.9.0". A release before 0.15.0 that reads '
        "discovery blocks refuses the whole driver over it and reads no requires:, "
        'so raise min_platform_version to "0.15.0".'
    ]


def test_an_undeclared_yaml_floor_covers_a_key_read_before_the_stamp_s_reader() -> None:
    assert discovery_stamp_errors(_driver(_TLS, ...)) == [
        "discovery uses discovery.tcp_probe.tls, which needs platform 0.15.0, but "
        "min_platform_version is not declared. A release before 0.15.0 that reads "
        "discovery blocks refuses the whole driver over it and reads no requires:, "
        'so add min_platform_version: "0.15.0".'
    ]


@pytest.mark.parametrize("floor", ["0.15.0", "0.15", "0.23.0"])
def test_a_yaml_floor_at_the_key_s_release_is_enough(floor: str) -> None:
    assert discovery_stamp_errors(_driver(_TLS, floor)) == []


def test_a_python_driver_s_floor_does_not_cover_a_key_read_before_the_stamp_s_reader() -> None:
    assert discovery_stamp_errors(_driver(_TLS, "0.9.0"), "python") == []


def test_a_key_the_block_s_first_reader_read_asks_no_floor() -> None:
    """A release before the block's first reader reads none of it, and refuses none."""
    first = {"tcp_probe": {"port": 23, "send_ascii": "ID?", "expect": "ACME"}}
    assert discovery_stamp_errors(_driver(first, "0.6.0")) == []


def test_a_stamped_yaml_block_is_asked_only_the_stamp_s_floor() -> None:
    """The stamp's own floor (its reader, 0.23.0) already covers the key."""
    probe = {**_THEN["tcp_probe"], "tls": True}
    assert discovery_stamp_errors(_driver({"requires": "0.32.0", "tcp_probe": probe}, "0.9.0")) == [
        'discovery.requires is read from platform 0.23.0, and a release before it '
        'refuses the whole driver over it, but min_platform_version is "0.9.0". '
        'Raise min_platform_version to "0.23.0".'
    ]


def test_a_block_with_no_floor_is_offered_to_every_release() -> None:
    assert discovery_stamp_errors(_driver(_THEN, ...), "python") == [
        "discovery uses discovery.tcp_probe.then, which needs platform 0.32.0, but "
        'min_platform_version is not declared. Add requires: "0.32.0" to the discovery '
        "block, so a release before 0.32.0 still installs the driver and skips only "
        'its discovery hints, or raise min_platform_version to "0.32.0".'
    ]


def test_each_part_at_the_block_s_release_is_named() -> None:
    block = {"oui": ["00:11:22", "18:66:96:1", "70-B3-D5-75-D"], "tcp_probe": {"port": 23, "then": {}}}
    assert discovery_stamp_errors(_driver(block))[0].startswith(
        "discovery uses discovery.oui[1] and discovery.oui[2], which need platform 0.36.0,"
    )


@pytest.mark.parametrize("floor", ["0.22.0", "0.22.9", "0.23.0-rc1"])
def test_a_yaml_file_that_carries_a_stamp_declares_the_release_that_reads_it(floor: str) -> None:
    assert discovery_stamp_errors(_driver({"requires": "0.32.0", **_THEN}, floor)) == [
        f'discovery.requires is read from platform 0.23.0, and a release before it '
        f'refuses the whole driver over it, but min_platform_version is "{floor}". '
        f'Raise min_platform_version to "0.23.0".'
    ]


def test_a_yaml_file_that_carries_a_stamp_declares_a_floor() -> None:
    assert discovery_stamp_errors(_driver({"requires": "0.23.0", "mdns": "_acme._tcp"}, ...)) == [
        "discovery.requires is read from platform 0.23.0, and a release before it "
        "refuses the whole driver over it, but min_platform_version is not declared. "
        'Add min_platform_version: "0.23.0".'
    ]


def test_a_python_driver_s_stamp_asks_no_floor() -> None:
    """A release before 0.23.0 skips a Python driver's hints over the key and
    still runs the driver."""
    assert discovery_stamp_errors(_driver({"requires": "0.32.0", **_THEN}, "0.20.0"), "python") == []


@pytest.mark.parametrize("driver", [
    "acme",
    {"id": "acme_widget"},
    _driver(None),
    _driver([_THEN]),
    # A floor or a stamp that is no version is its own check's to refuse.
    _driver(_THEN, "latest"),
    _driver({"requires": "latest", **_THEN}),
    _driver({"requires": 32, **_THEN}),
])
def test_what_is_not_a_block_or_a_version_is_left_to_its_own_check(driver: Any) -> None:
    assert discovery_stamp_errors(driver) == []


def test_a_stamp_written_with_no_value_is_no_stamp() -> None:
    assert len(discovery_stamp_errors(_driver({"requires": None, **_THEN}))) == 1


def test_the_yaml_floor_reaches_the_published_documentation() -> None:
    tls = spec.DEFS["tcpProbe"]["fields"]["tls"]
    assert spec.node_doc(tls).endswith(
        "Discovery reads it from platform 0.15.0; an older release refuses a YAML "
        "driver that uses it, so it raises the driver's min_platform_version."
    )
    assert spec.node_doc(tls, tier="python").endswith(
        "Discovery reads it from platform 0.15.0; it does not raise min_platform_version."
    )


@pytest.mark.parametrize(("version", "floors"), [
    ("0.11.0", False), ("0.15.0", True), ("0.22.9", True), ("0.23.0", False),
    ("0.32.0", False), (None, False), ("soon", False),
])
def test_which_discovery_release_floors_a_yaml_driver(version: Any, floors: bool) -> None:
    assert spec.yaml_discovery_floor(version) is floors
