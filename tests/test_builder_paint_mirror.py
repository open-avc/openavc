"""The UI Builder's copies of how the panel paints, held to the panel.

The panel has no build step, so the Builder cannot import the panel's modules:
where the Builder shows what a control or a colour will look like, it carries
its own copy of the panel's rule. Each copy is run here under Node beside the
panel module it copies, over the same cases, and the answers compared, so a
change to either side alone fails here.

- A colour's channels, its WCAG relative luminance, and the text colour picked
  to read on it: ``colorUtils.ts`` (the Theme Studio's contrast checks) against
  ``web/panel/modules/lit.js`` (the panel's lit look), over
  ``tests/fixtures/theme_colour_reads.json``, the corpus the server's copy
  (``core/themes.py``) is held to in ``test_theme_rule.py``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gates

OPENAVC_ROOT = Path(__file__).resolve().parents[1]
HARNESS = OPENAVC_ROOT / "tests" / "fixtures" / "builder_paint_mirror_harness.cjs"
PANEL_MODULES = OPENAVC_ROOT / "openavc" / "web" / "panel" / "modules"
PROGRAMMER = OPENAVC_ROOT / "openavc" / "web" / "programmer"
UI_BUILDER = PROGRAMMER / "src" / "components" / "ui-builder"
NODE_MODULES = PROGRAMMER / "node_modules"
COLOURS = json.loads(
    (OPENAVC_ROOT / "tests" / "fixtures" / "theme_colour_reads.json").read_text(encoding="utf-8")
)["colours"]


def _toolchain_reason() -> str | None:
    if shutil.which("node") is None:
        return "node not installed"
    if not (NODE_MODULES / "esbuild").is_dir():
        return "esbuild not installed (run `npm ci` in openavc/web/programmer)"
    return None


@pytest.fixture(scope="module")
def painted(tmp_path_factory) -> dict:
    reason = _toolchain_reason()
    if reason:
        gates.skip_or_fail(gates.NODE, reason)
    cases = tmp_path_factory.mktemp("builder-paint-mirror") / "cases.json"
    cases.write_text(json.dumps({"colours": COLOURS}), encoding="utf-8")
    proc = subprocess.run(
        ["node", str(HARNESS), str(PANEL_MODULES), str(UI_BUILDER), str(cases)],
        capture_output=True,
        text=True,
        cwd=str(OPENAVC_ROOT),
        env={**os.environ, "NODE_PATH": str(NODE_MODULES)},
        timeout=180,
    )
    assert proc.returncode == 0, f"the mirror harness crashed (rc={proc.returncode}):\n{proc.stderr}"
    return json.loads(proc.stdout)


# --- A colour, read and lit ---------------------------------------------------


@pytest.mark.parametrize("index", range(len(COLOURS)), ids=[repr(c) for c in COLOURS])
def test_a_colour_reads_the_same_in_the_builder_as_on_the_panel(painted, index):
    """Where the panel reads a colour, the Builder reads the same channels, the
    same luminance, and picks the same text colour to read on it. Where the
    panel cannot, neither can the Builder here: the Builder also reads a named
    colour or hsl() through a canvas, which exists only in the browser, so
    those two differ there, and the panel then keeps the control's own text
    colour (lit.js readableTextOn)."""
    colour = COLOURS[index]
    read = painted["colours"][index]
    panel, builder = read["panel"], read["builder"]
    if panel is None:
        assert builder is None, f"the Builder reads {colour!r}, which the panel cannot: {builder}"
        return
    assert builder is not None, f"the panel reads {colour!r} and the Builder cannot"
    assert builder["rgb"] == panel["rgb"], colour
    assert builder["luminance"] == pytest.approx(panel["luminance"], abs=1e-12), colour
    assert builder["text"] == panel["text"], (
        f"the text picked to read on {colour!r}: the panel's lit look picks {panel['text']}, "
        f"the Builder's contrast check {builder['text']}"
    )


def test_the_corpus_lights_both_ways(painted):
    """Parity over colours that all pick the same text passes for free."""
    picked = {read["panel"]["text"] for read in painted["colours"] if read["panel"]}
    assert picked == {"#111111", "#ffffff"}
