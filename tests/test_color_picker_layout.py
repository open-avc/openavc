"""The Color Picker's layout, held across the server, the panel and the Builder.

``openavc/ui/color_picker.py`` decides which parts a picker draws, how its
swatches are laid out and the smallest box that holds them. The panel draws by
its own copy (``pickerParts`` and ``swatchGrid`` in ``modules/color_picker.js``)
and the Builder warns by another (``ui-builder/colorPickerLayout.ts``). Where
they disagree, the Builder passes a box the panel cuts the swatches off in.

One corpus, ``tests/fixtures/color_picker_layout_cases.json``, runs all three:
the server's and the panel's here, the Builder's in ``colorPickerLayout.test.ts``.
What a browser then draws at those sizes is ``tests/e2e/test_control_minimums.py``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from openavc.ui.color_picker import is_wide, picker_floor, picker_parts, swatch_grid
from openavc.ui.control_minimums import minimum_box
from tests import gates

ROOT = Path(__file__).resolve().parents[1]
PANEL_COPY = ROOT / "openavc" / "web" / "panel" / "modules" / "color_picker.js"
CASES = json.loads((ROOT / "tests" / "fixtures" / "color_picker_layout_cases.json").read_text(encoding="utf-8"))["cases"]
NAMES = [case["name"] for case in CASES]

_ASK_THE_PANEL = """
const { pickerParts, swatchGrid } = await import(process.argv[1]);
const { readFileSync } = await import('node:fs');
const cases = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(({ element, wide }) => {
    const { area, brightness, swatches } = pickerParts(element);
    return { parts: [area, brightness, swatches.length], grid: swatchGrid(swatches.length, area, wide) };
})));
"""


@pytest.mark.parametrize("case", CASES, ids=NAMES)
def test_the_server_lays_it_out(case):
    parts = picker_parts(case["element"])
    box = tuple(case["box"]) if case["box"] else None
    assert list(parts) == case["parts"]
    assert is_wide(box) is case["wide"]
    assert list(swatch_grid(parts, case["wide"])) == case["grid"]
    assert list(picker_floor(parts, case["wide"])) == case["floor"]


@pytest.mark.parametrize("case", CASES, ids=NAMES)
def test_the_size_warning_asks_the_layout(case):
    box = tuple(case["box"]) if case["box"] else None
    floor = minimum_box({"type": "color_picker", **case["element"]}, box_px=box)
    assert [floor.width_px, floor.height_px] == case["floor"]


@pytest.mark.parametrize("case", CASES, ids=NAMES)
def test_a_picker_given_its_smallest_box_keeps_its_layout(case):
    """A wide picker grown to its floor stays wide, or the warning would name
    one size after another and never be satisfied."""
    assert is_wide(tuple(case["floor"])) is case["wide"]


def test_the_panel_lays_it_out_the_same():
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _ASK_THE_PANEL, PANEL_COPY.as_uri()],
        input=json.dumps(CASES), capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    answers = json.loads(proc.stdout)
    assert {n: a for n, a in zip(NAMES, answers, strict=True)} == {
        case["name"]: {"parts": case["parts"], "grid": case["grid"]} for case in CASES
    }


def test_the_corpus_covers_both_shapes_and_every_part():
    """Without one of each, a copy could drop a branch and still agree."""
    assert {case["wide"] for case in CASES} == {True, False}
    assert {tuple(case["parts"][:2]) for case in CASES} == {(True, False), (True, True), (False, False), (False, True)}
    assert {case["grid"][0] < case["grid"][1] for case in CASES} == {True, False}
