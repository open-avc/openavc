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
        "hex": "FF8000",
        "red": 255, "green": 128, "blue": 0,
        "red_fraction": 1.0, "green_fraction": 0.502, "blue_fraction": 0.0,
        "rgb": "255,128,0",
        "cie_x": 0.543, "cie_y": 0.407,
    }


def test_a_code_is_read_in_either_case():
    assert {**color_fields("#c0ffee"), "hex": "C0FFEE"} == color_fields("#C0FFEE")


@pytest.mark.parametrize(("code", "place"), [
    # The corners and the white that define the sRGB color space.
    ("#FF0000", (0.64, 0.33)),
    ("#00FF00", (0.30, 0.60)),
    ("#0000FF", (0.15, 0.06)),
    ("#FFFFFF", (0.3127, 0.3290)),
])
def test_a_color_has_its_place_on_the_chart(code, place):
    fields = color_fields(code)
    assert (fields["cie_x"], fields["cie_y"]) == pytest.approx(place, abs=0.0002)


def test_how_bright_a_color_is_does_not_move_it_on_the_chart():
    place = [color_fields(gray)["cie_x"] for gray in ("#000000", "#010101", "#808080", "#FFFFFF")]
    assert place == [0.3127] * 4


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
