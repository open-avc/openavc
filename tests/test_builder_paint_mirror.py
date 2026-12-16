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
- The Style section's Shadow picker and the swatch under it:
  ``shadowSwatch.ts`` against ``paint.js``'s ``SHADOW_PRESETS`` and its glow,
  over the style the panel paints a control with (``theme.js`` ``styleFor``:
  the theme's own defaults for its type, the control's style over them). The
  panel writes rem and the swatch px, at the panel's reference rem.
- A theme default that names a variable, ``var(name)``: ``themeReferences.ts``
  against ``theme.js``'s ``styleFor`` (its ``drawnDefaults``), the variable as
  the page draws it, the stylesheet's own for one the theme leaves out, a CSS
  custom property left as written, a name that is no variable no default.
- The warning that a stylesheet class takes over what a control's look draws:
  ``customCssHelpers.ts``'s ``FEEDBACK_STYLE_KEYS`` against the CSS property
  ``paint.js``'s ``applyStyle`` writes each key to, found by painting every
  key it reads, and against what the panel says a look writes
  (``clearStateColours``).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from openavc.ui.control_minimums import REM_BASE_PX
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


#: A key the Builder holds as undefined: the saved project leaves it out.
UNDEFINED = {"$undefined": True}

#: Shadows beyond one per name, which the harness adds for every name either
#: side knows. Each is the theme's own defaults for the control's type, and the
#: control's style.
SHADOW_CASES = [
    # A glow in the control's own text colour, at full strength.
    {"theme": {}, "own": {"box_shadow": "glow", "text_color": "#ff8800"}},
    # A glow in the theme's text colour for the type, which the control's covers.
    {"theme": {"text_color": "#e0e0e0"}, "own": {"box_shadow": "glow"}},
    {"theme": {"text_color": "#e0e0e0"}, "own": {"box_shadow": "glow", "text_color": "#ff8800"}},
    # A text colour cleared in the Builder leaves the theme's.
    {"theme": {"text_color": "#e0e0e0"}, "own": {"box_shadow": "glow", "text_color": UNDEFINED}},
    # The theme names the glow and the control a colour.
    {"theme": {"box_shadow": "glow"}, "own": {"text_color": "#ff8800"}},
    # An empty text colour is none.
    {"theme": {}, "own": {"box_shadow": "glow", "text_color": ""}},
    # Any other value is CSS, written as it is.
    {"theme": {}, "own": {"box_shadow": "0 0 3px #ff0000"}},
    # None drawn.
    {"theme": {}, "own": {"box_shadow": "none"}},
    {"theme": {}, "own": {"box_shadow": ""}},
    {"theme": {}, "own": {}},
]

#: A theme's defaults for a control's type that name variables, the variables
#: the panel draws with (the theme's, the project's settings over them), and
#: the control's own style.
REFERENCE_CASES = [
    # The accent the project draws, a variable the theme leaves out, a CSS
    # custom property, a name that is no variable, and values that name none.
    {
        "defaults": {
            "gauge_color": "var(accent)", "gauge_bg_color": "var( surface )", "border_color": "var(--brand)",
            "text_color": "var(nothing)", "bg_color": "transparent", "border_width": 0, "icon": None,
        },
        "variables": {"accent": "#e91e63"},
        "own": {},
    },
    # A variable left blank is the stylesheet's own; the control's colour wins.
    {"defaults": {"item_active_bg": "var(accent)"}, "variables": {"accent": ""}, "own": {}},
    {"defaults": {"item_active_bg": "var(accent)"}, "variables": {"accent": "#00bcd4"}, "own": {"item_active_bg": "#123123"}},
    # A variable that is no theme variable but the theme sets (a picture's name).
    {"defaults": {"bg_color": "var(brand_colour)"}, "variables": {"brand_colour": "#336699"}, "own": {}},
    # No variables at all: every reference is the stylesheet's own.
    {"defaults": {"crosspoint_active_color": "var(accent)"}, "variables": None, "own": {}},
    # The glow takes a text colour that follows a variable.
    {"defaults": {"text_color": "var(panel_text)", "box_shadow": "glow"}, "variables": {"panel_text": "#fafafa"}, "own": {}},
]

_LENGTH = re.compile(r"(-?\d*\.?\d+)(rem|px)")


def _in_px(css: str | None) -> str | None:
    """A shadow with every length in px, to a tenth: the panel's rem at the reference rem."""
    if css is None:
        return None
    return _LENGTH.sub(
        lambda m: f"{float(m[1]) * (REM_BASE_PX if m[2] == 'rem' else 1):.1f}px", css
    )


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
    cases.write_text(
        json.dumps({"colours": COLOURS, "shadows": SHADOW_CASES, "references": REFERENCE_CASES}), encoding="utf-8"
    )
    proc = subprocess.run(
        ["node", str(HARNESS), str(PANEL_MODULES), str(UI_BUILDER), str(cases)],
        capture_output=True,
        text=True,
        encoding="utf-8",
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


# --- The shadow picker and its swatch -----------------------------------------


def test_the_shadow_picker_offers_the_panels_shadows(painted):
    shadow = painted["shadow"]
    assert set(shadow["choices"]) == set(shadow["presets"]) | {"glow"}, (
        "the Builder's Shadow picker and the panel's named shadows have drifted: "
        f"picker {sorted(shadow['choices'])}, panel {sorted(shadow['presets'])} and its glow"
    )


def test_the_shadow_swatch_draws_what_the_panel_draws(painted):
    differ = [
        (case["theme"], case["own"], case["panel"], case["builder"])
        for case in painted["shadow"]["cases"]
        if _in_px(case["panel"]) != _in_px(case["builder"])
    ]
    assert not differ, "the swatch and the panel draw a shadow differently " \
        "(theme defaults, control's style, panel, swatch):\n" + "\n".join(map(repr, differ))


def test_the_shadow_cases_draw_each_kind(painted):
    """The cases reach every branch: a named shadow, the glow in a colour and
    in the fallback, CSS as it is, and none."""
    drawn = [case["panel"] for case in painted["shadow"]["cases"]]
    assert None in drawn
    assert any(d and d.startswith("0 0 0.8571rem #") for d in drawn)
    assert any(d and "rgba(33,150,243,0.5)" in d for d in drawn)
    assert "0 0 3px #ff0000" in drawn


# --- A theme default that names a variable ---------------------------------------


def test_a_default_naming_a_variable_is_drawn_the_same_in_the_builder_as_on_the_panel(painted):
    differ = [case for case in painted["references"] if case["panel"] != case["builder"]]
    assert not differ, "the Builder and the panel draw a theme default that names a variable differently:\n" + "\n".join(
        map(repr, differ)
    )


def test_a_default_naming_a_variable_is_drawn_the_same_by_the_server_as_on_the_panel(painted):
    """The server's copy (``core/themes.py`` ``drawn_defaults``), which writes a
    theme's colours in for a panel from before a default could name a variable."""
    from openavc.core.themes import drawn_defaults

    differ = [
        (case, painted_case["panel"])
        for case, painted_case in zip(REFERENCE_CASES, painted["references"])
        if {**drawn_defaults(case["defaults"], case["variables"]), **case["own"]} != painted_case["panel"]
    ]
    assert len(painted["references"]) == len(REFERENCE_CASES)
    assert not differ, "the server and the panel draw a theme default that names a variable differently:\n" + "\n".join(
        map(repr, differ)
    )


def test_the_reference_cases_reach_each_kind(painted):
    """Parity over references that all resolve the same way passes for free."""
    first = painted["references"][0]["panel"]
    assert first["gauge_color"] == "#e91e63" and first["gauge_bg_color"] == "#2a2a4a"
    assert first["border_color"] == "var(--brand)" and "text_color" not in first
    assert painted["references"][1]["panel"]["item_active_bg"] == "#2196F3"


# --- What a class takes over from a look ---------------------------------------


def test_each_key_the_warning_names_lands_where_the_panel_paints_it(painted):
    panel = painted["feedback"]["panel"]
    wrong = {
        key: {"warning": entry["prop"], "panel": panel.get(key, "never read")}
        for key, entry in painted["feedback"]["builder"].items()
        if entry["prop"] not in panel.get(key, [])
    }
    assert not wrong, (
        "the stylesheet-class warning names a style key's CSS property where the "
        f"panel does not paint it: {wrong}"
    )


def test_the_warning_names_everything_the_panel_says_a_look_writes(painted):
    clears = painted["feedback"]["clears"]
    named = {entry["prop"] for entry in painted["feedback"]["builder"].values()}
    assert clears, "clearStateColours cleared nothing: the harness is stale"
    missing = sorted(set(clears) - named)
    assert not missing, (
        f"the panel clears {missing} before a look paints, so a look writes it, and "
        "the stylesheet-class warning (FEEDBACK_STYLE_KEYS) does not name it"
    )


def test_every_key_the_panel_paints_was_found(painted):
    """The harness found the keys by painting: a key read only behind another
    (a border's colour, behind its width) is found too."""
    panel = painted["feedback"]["panel"]
    assert len(panel) >= 25, sorted(panel)
    assert panel["border_color"] == ["border-color"]
    assert panel["bg_color"] == ["background-color"]
