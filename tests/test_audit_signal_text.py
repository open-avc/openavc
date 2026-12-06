"""Each discovery signal as an evidence line says it, and the line each
evidence record carries.

``audit/signal_text.py`` words every signal. Every evidence record carries
its line (``Evidence.to_dict``'s ``text``), which the Discovery card and the
device audit's network check draw and the audit's report says, so the IDE
words none itself. Every case in ``tests/fixtures/signal_text_cases.json`` is
run both ways here: as a verdict's signal the report reads, and as the record
the IDE is sent. Its banner cases hold ``clean_banner`` to the IDE's
``cleanBannerText`` (``discoveryViewHelpers.test.ts`` runs them there), which
the Discovery card's replies are drawn with.

An invented device (Acme) throughout.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.audit import signal_text as signal_text_module
from openavc.audit.signal_text import clean_banner, evidence_text, signal_text
from openavc.discovery import tier_matcher
from openavc.discovery.result import Evidence, SignalTier

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "signal_text_cases.json").read_text(encoding="utf-8")
)
SIGNALS = _FIXTURE["signals"]
BANNERS = _FIXTURE["banners"]


def _signal(case: dict) -> dict:
    """A verdict's signal the way the report reads one: the evidence record's
    source, and its data under ``evidence``."""
    sig: dict = {}
    if "source" in case:
        sig["source"] = case["source"]
    if "data" in case:
        sig["evidence"] = {"data": case["data"]}
    return sig


@pytest.mark.parametrize("case", SIGNALS, ids=lambda c: c["line"][:60])
def test_each_signal_reads_as_the_evidence_lines_say_it(case):
    assert signal_text(_signal(case)) == case["line"]


@pytest.mark.parametrize("case", SIGNALS, ids=lambda c: c["line"][:60])
def test_each_record_carries_its_line(case):
    record = Evidence(SignalTier.ENRICHMENT, case.get("source", ""), dict(case.get("data") or {}))
    assert record.to_dict()["text"] == case["line"]


def test_a_manufacturer_from_a_driver_without_a_name_names_no_driver():
    sig = {"evidence": {"data": {"kind": "vendor_string", "value": "Acme",
                                 "from_driver": True, "supplied_by": "acme_x"}}}
    assert signal_text(sig) == 'Manufacturer "Acme" named by the driver when its probe matched'


def test_a_record_whose_data_is_not_a_mapping_is_said_from_its_source():
    """A record's line is worded every time the record is sent: one built
    from what a driver's discovery companion passed, whatever it is, still
    reads."""
    assert evidence_text("probe:custom_acme_widget_tcp", None) == "A TCP identification check answered"
    record = Evidence(SignalTier.ACTIVE_PROBE, "probe:custom_acme_widget_tcp", ["not", "a", "record"])
    assert record.to_dict()["text"] == "A TCP identification check answered"


def test_every_kind_of_evidence_has_a_case():
    """A kind the matcher builds, or one this module words, with no case
    here would be shown with nothing pinning its words."""
    built = {v for k, v in vars(tier_matcher).items() if k.startswith("KIND_")}
    worded = set(signal_text_module._BY_KIND)
    covered = {
        case["data"]["kind"] for case in SIGNALS
        if isinstance(case.get("data", {}).get("kind"), str)
    }
    assert built <= worded
    assert worded <= covered


@pytest.mark.parametrize("case", BANNERS, ids=lambda c: repr(c["raw"]))
def test_a_reply_s_readable_part_follows_the_ide_s_rule(case):
    assert clean_banner(case["raw"]) == (case["text"], case["noise"])
