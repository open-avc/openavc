"""The discovery tables the contract owns are the ones the reader reads.

``drivers/spec.py`` holds the discovery block's keys (its schema), the probe
waits, the keys that mean something only over TLS and the ``then:`` step the
Builder starts from; ``types.gen.ts`` carries each to the Driver Builder's
Discovery tab. These hold the discovery reader (``drivers/discovery_block``) to
the same tables, so the tab, the schema and the reader cannot drift apart.
"""
from __future__ import annotations

import pytest

from openavc.drivers import spec
from openavc.drivers.discovery_block import read_discovery_block


def _read(discovery: dict):
    return read_discovery_block({"id": "acme_widget", "discovery": discovery})


def _probe(read, kind: str = "tcp"):
    assert read.hint is not None, read.errors
    probe = read.hint.tcp_probe if kind == "tcp" else read.hint.udp_probe
    assert probe is not None
    return probe


def test_the_block_takes_each_key_its_schema_names_and_no_other() -> None:
    for key in spec.DEFS["discoveryBlock"]["fields"]:
        assert not any("unknown keys" in e for e in _read({key: None}).errors), key
    errors = _read({"a_newer_key": True}).errors
    assert any("discovery has unknown keys: ['a_newer_key']" in e for e in errors)


def test_a_probe_with_no_wait_written_waits_the_contract_s_default() -> None:
    tcp = _probe(_read({"tcp_probe": {"port": 5000}}))
    assert tcp.timeout_ms == spec.TCP_PROBE_TIMEOUT_MS
    udp = _probe(_read({"udp_probe": {"port": 6000, "send_ascii": "ID?", "expect": "ACME"}}), "udp")
    assert udp.timeout_ms == spec.UDP_PROBE_TIMEOUT_MS


def test_a_wait_past_the_contract_s_longest_is_refused() -> None:
    longest = {"tcp_probe": {"port": 5000, "timeout_ms": spec.MAX_PROBE_TIMEOUT_MS}}
    assert _read(longest).errors == []
    errors = _read({"tcp_probe": {"port": 5000, "timeout_ms": spec.MAX_PROBE_TIMEOUT_MS + 1}}).errors
    assert any("discovery.tcp_probe.timeout_ms" in e for e in errors)


def test_a_then_step_with_no_wait_written_waits_as_long_as_its_probe() -> None:
    step = {"send_ascii": "BIG?\r", "expect_silence": True}
    probe = _probe(_read({"tcp_probe": {"port": 5000, "timeout_ms": 1500, "then": step}}))
    assert probe.follow_up.timeout_ms == 1500
    probe = _probe(_read({"tcp_probe": {"port": 5000, "then": step}}))
    assert probe.follow_up.timeout_ms == spec.TCP_PROBE_TIMEOUT_MS


@pytest.mark.parametrize("key", spec.TLS_ONLY_PROBE_KEYS)
def test_a_key_only_tls_reads_is_refused_without_tls_and_read_with_it(key: str) -> None:
    without = _read({"tcp_probe": {"port": 5000, key: "CN=ACME-"}}).errors
    assert without == [
        f"discovery.tcp_probe.{key} requires tls: true "
        "(the certificate is only read on a TLS probe)"
    ]
    assert _read({"tcp_probe": {"port": 5000, "tls": True, key: "CN=ACME-"}}).errors == []


def test_the_then_step_the_builder_starts_asks_only_for_something_to_send() -> None:
    """The template reads clean once it sends something, and until then the
    reader names exactly that."""
    template = dict(spec.FOLLOW_UP_STEP_TEMPLATE)
    assert "send_hex" not in template and "send_ascii" not in template
    started = _read({"tcp_probe": {"port": 5000, "then": template}})
    assert started.errors == [
        "discovery.tcp_probe.then must declare send_ascii or send_hex "
        "(a follow-up step has to ask something)"
    ]
    asked = _read({"tcp_probe": {"port": 5000, "then": {**template, "send_hex": "B0 63"}}})
    assert asked.errors == []
    assert _probe(asked).follow_up.expect_silence is True
