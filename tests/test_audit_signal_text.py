"""Each discovery signal as an evidence line says it, held to the IDE's words.

The device audit's report says each signal with ``audit/signal_text.py``; the
IDE's network check step and Discovery card say the same signals with
``describeEvidence`` (``discoveryEvidence.tsx``) and a reply's readable part
with ``cleanBannerText`` (``discoveryViewHelpers.ts``). Both run every case in
``tests/fixtures/signal_text_cases.json``: this file the server's side,
``discoveryEvidence.test.ts`` the IDE's. A sentence changed on one side alone
fails one of them.

An invented device (Acme) throughout.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.audit import signal_text as signal_text_module
from openavc.audit.signal_text import clean_banner, signal_text
from openavc.discovery import tier_matcher

_FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "signal_text_cases.json").read_text(encoding="utf-8")
)
NAMES = _FIXTURE["names"]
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
    assert signal_text(_signal(case), NAMES) == case["line"]


def test_a_signal_without_the_verdict_s_names_names_no_driver():
    sig = {"evidence": {"data": {"kind": "vendor_string", "value": "Acme",
                                 "from_driver": True, "supplied_by": "acme_x"}}}
    assert signal_text(sig) == 'Manufacturer "Acme" named by the driver when its probe matched'


def test_every_kind_of_evidence_has_a_case():
    """A kind the matcher builds, or one this module words, with no case
    here would be said by the two sides with nothing comparing them."""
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
