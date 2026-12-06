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
from openavc.drivers.discovery_release import discovery_releases, discovery_requires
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
