"""The forms a picked color is handed to an action and a macro in."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from openavc.core.picked_color import COLOR_FIELDS, color_fields
from openavc.core.value_resolver import FIRING_CONTEXTS

ROOT = Path(__file__).resolve().parents[1]
EVENT_TOKENS_TS = ROOT / "openavc/web/programmer/src/components/ui-builder/BindingEditor/eventTokens.ts"


def test_a_color_in_every_form():
    assert color_fields("#FF8000") == {
        "red": 255, "green": 128, "blue": 0,
        "red_fraction": 1.0, "green_fraction": 0.502, "blue_fraction": 0.0,
        "rgb": "255,128,0",
    }


def test_a_code_is_read_in_either_case():
    assert color_fields("#c0ffee") == color_fields("#C0FFEE")


@pytest.mark.parametrize("value", [
    None, "", 55, 0.5, True, "red", "#FFF", "FF8000", "#FF80001", "#GG0000", "#FF8000\n", ["#FF8000"],
])
def test_any_other_value_has_no_color(value):
    """A slider's level or a keypad's digits must never read as a color."""
    assert color_fields(value) == dict.fromkeys(COLOR_FIELDS)


def test_a_macro_reads_every_form():
    offered = {field.name for field in FIRING_CONTEXTS["press"].fields}
    assert set(COLOR_FIELDS) <= offered


def test_the_builder_offers_every_form():
    source = EVENT_TOKENS_TS.read_text(encoding="utf-8")
    listed = re.search(r"COLOR_FIELDS: readonly PressField\[\] = \[(.*?)\];", source, re.S)
    assert listed, "COLOR_FIELDS in eventTokens.ts was not found: the pattern is stale"
    assert tuple(re.findall(r'"([a-z_]+)"', listed.group(1))) == COLOR_FIELDS
