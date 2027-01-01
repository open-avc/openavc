"""The Builder and the AI door must reach identical verdicts about one file.

Two implementations of the same arithmetic exist on purpose: the AI writes
blind through ``openavc/ui/page_review.py``, and a human drags a box in the
Builder, which cannot call Python. They read the same measured numbers, and the
tables neither of them owns are generated rather than copied -- but the
arithmetic over those numbers is written twice, and the moment one side is
edited alone the two disagree about the same project while each looks correct
on its own. Nobody would notice: the AI would be warned about something the
canvas shows as fine, or the canvas would badge something the AI was told was
acceptable, and the number that gets believed would be whichever one was read.

So this pushes a corpus through both and compares **message for message**.
Byte-exact, not just finding-for-finding: the sentence is the deliverable. A
warning that says "too small" teaches nothing and gets guessed at; one that says
"28px wide, needs 29px, so give it at least 2.27% of its container" is checkable
and gets acted on. If the two sides ever phrase the same defect differently, one
of them has been edited and the other has not.

Every device and element here is invented. This tests a platform capability.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gates

from openavc.core.project_loader import ProjectConfig
from openavc.ui.page_frame import PageFrames
from openavc.ui.page_review import review_master_element, review_page

OPENAVC_ROOT = Path(__file__).resolve().parents[1]
HARNESS = OPENAVC_ROOT / "tests" / "fixtures" / "ui_review_parity_harness.cjs"
REVIEW = (
    OPENAVC_ROOT / "openavc" / "web" / "programmer" / "src" / "components" / "ui-builder"
    / "pageReview.ts"
)
NODE_MODULES = OPENAVC_ROOT / "openavc" / "web" / "programmer" / "node_modules"
ESBUILD_DIR = NODE_MODULES / "esbuild"

# 1280 x 800 is the reference, so a percentage states itself in pixels: 1% of
# the width is 12.8px and 1% of the height is 8px.
PX_W = 12.8
PX_H = 8.0


def _box(x, y, w_px, h_px) -> dict:
    return {"x": x, "y": y, "w": w_px / PX_W, "h": h_px / PX_H}


def _pct_box(x, y, w, h) -> dict:
    return {"x": x, "y": y, "w": w, "h": h}


def _landscape(placements, **kwargs) -> dict:
    return {
        "id": "landscape", "orientation": "landscape", "primary": True,
        "placements": placements, "hidden": [], **kwargs,
    }


def _portrait(placements, **kwargs) -> dict:
    return {
        "id": "portrait", "orientation": "portrait", "primary": True,
        "placements": placements, "hidden": [], **kwargs,
    }


# The same arithmetic turned: 1% of an 800px width is 8px, 1% of a 1280px
# height is 12.8px. Exactly the swap that was missing.
P_PX_W = 8.0
P_PX_H = 12.8


def _p_box(x, y, w_px, h_px) -> dict:
    return {"x": x, "y": y, "w": w_px / P_PX_W, "h": h_px / P_PX_H}


def _page(page_id, elements, layouts) -> dict:
    return {"id": page_id, "name": page_id.title(), "elements": elements, "layouts": layouts}


def _project(pages, masters=()) -> dict:
    return {
        "project": {"id": "parity", "name": "Parity", "description": ""},
        "ui": {
            "settings": {},
            "pages": list(pages),
            "master_elements": list(masters),
        },
    }


# --- The corpus ------------------------------------------------------------
#
# One case per behaviour rather than one big page, so a parity failure names the
# check that drifted instead of "something in the project".

CASES: dict[str, dict] = {}

# What a case's theme gives each control type, as the panel draws it: handed to
# both sides, which each read it off the theme themselves
# (``core/themes.ElementDefaults`` and the Builder's ``ownDefaults``).
THEMES: dict[str, dict[str, dict]] = {}

# Every type that has a floor, sized one pixel under it on each axis that has
# one. This is the check that did not exist on the Builder side at all.
CASES["starvation_every_type"] = _project([
    _page(
        "main",
        [
            {"id": "led_labelled", "type": "status_led", "label": "Ready"},
            {"id": "led_bare", "type": "status_led"},
            {"id": "led_bound", "type": "status_led",
             "bindings": {"show": {"value": {"key": "device.acme.name"}}}},
            {"id": "fdr", "type": "fader"},
            {"id": "sld", "type": "slider"},
            {"id": "sld_thick", "type": "slider", "thumb_size": 6},
            {"id": "lst", "type": "list"},
            {"id": "lst_tall", "type": "list", "item_height": 6},
            # A matrix's floor is a function of how many entries it resolves to,
            # so it needs entries before it has one to breach.
            {"id": "mtx", "type": "matrix", "matrix_config": {
                "sources": {"from": {"count": 4}},
                "destinations": {"from": {
                    "count": 4, "route_key": "device.acme.output.*.input"}},
            }},
            {"id": "meter", "type": "level_meter"},
            {"id": "pad", "type": "keypad"},
            {"id": "sel", "type": "select"},
            {"id": "txt", "type": "text_input"},
            # No floor at all: limited by their text, which is not a minimum box.
            {"id": "btn", "type": "button", "label": "Go"},
            {"id": "lbl", "type": "label", "text": "Hello"},
            {"id": "img", "type": "image", "src": "assets://logo.png"},
            {"id": "dial", "type": "gauge"},
        ],
        [_landscape({
            "led_labelled": _box(0, 0, 28, 44),
            "led_bare": _box(10, 0, 28, 44),
            "led_bound": _box(20, 0, 28, 44),
            "fdr": _box(30, 0, 60, 90),
            "sld": _box(40, 0, 60, 70),
            "sld_thick": _box(50, 0, 100, 110),
            "lst": _box(60, 0, 20, 70),
            "lst_tall": _box(70, 0, 40, 100),
            "mtx": _box(0, 20, 319, 242),
            "meter": _box(20, 20, 8, 60),
            "pad": _box(30, 20, 60, 180),
            "sel": _box(40, 20, 40, 44),
            "txt": _box(50, 20, 40, 44),
            # Comfortably over the finger minimum, so the silence below means
            # "this type has no contents floor" rather than "it happened to be
            # big enough to touch".
            "btn": _box(60, 20, 60, 60),
            "lbl": _box(70, 20, 60, 60),
            "img": _box(80, 20, 60, 60),
            "dial": _box(90, 20, 60, 60),
        })],
    ),
])

# The controls that can be turned, each at a size only one of its two directions
# can be drawn in, plus one that names its usual direction outright.
CASES["starvation_turned"] = _project([
    _page(
        "main",
        [
            {"id": "fdr_up", "type": "fader", "orientation": "vertical"},
            {"id": "fdr_across", "type": "fader", "orientation": "horizontal"},
            {"id": "fdr_across_low", "type": "fader", "orientation": "horizontal"},
            {"id": "sld_up", "type": "slider", "orientation": "vertical"},
            {"id": "sld_up_thick", "type": "slider", "orientation": "vertical", "thumb_size": 6},
            {"id": "sld_across", "type": "slider", "orientation": "horizontal"},
            {"id": "meter_across", "type": "level_meter", "orientation": "horizontal", "label": "L"},
        ],
        [_landscape({
            "fdr_up": _box(0, 0, 90, 170),
            "fdr_across": _box(10, 0, 90, 170),
            "fdr_across_low": _box(20, 0, 200, 80),
            "sld_up": _box(40, 0, 50, 100),
            "sld_up_thick": _box(50, 0, 50, 100),
            "sld_across": _box(60, 0, 50, 100),
            "meter_across": _box(70, 0, 70, 20),
        })],
    ),
])

# The one theme value any minimum moves with: a slider's thumb. The element
# wins, then what the theme gives every slider, then the 44px default.
CASES["slider_thumb_from_theme"] = _project(
    [_page(
        "main",
        [
            {"id": "sld_default", "type": "slider"},
            {"id": "sld_own", "type": "slider", "thumb_size": 2},
        ],
        [_landscape({
            "sld_default": _box(0, 0, 70, 80),
            "sld_own": _box(20, 0, 70, 80),
        })],
    )],
    masters=[{"id": "sld_master", "type": "slider", "pages": "*",
              "placements": {"landscape": _box(60, 0, 70, 80)}}],
)
THEMES["slider_thumb_from_theme"] = {"slider": {"thumb_size": 5}}

# A border the theme gives every Sub-page Container is taken off the box its
# sub-page is measured in, as one of the container's own is.
CASES["container_border_from_theme"] = _project([
    _page("main", [{"id": "box", "type": "subpage_container", "default_page": "sub_bordered"}],
          [_landscape({"box": _box(0, 0, 200, 100)})]),
    {**_page("sub_bordered", [{"id": "bordered_btn", "type": "button", "label": "Go"}],
             [_landscape({"bordered_btn": _pct_box(0, 0, 50, 50)})]),
     "page_type": "subpage"},
])
THEMES["container_border_from_theme"] = {"subpage_container": {"border_width": 1}}

# All four sides, at page level and inside a container, plus a box that ends
# exactly on the edge and must stay quiet.
CASES["overhangs"] = _project([
    _page(
        "main",
        [
            {"id": "off_left", "type": "button", "label": "L"},
            {"id": "off_top", "type": "button", "label": "T"},
            {"id": "off_right", "type": "button", "label": "R"},
            {"id": "off_bottom", "type": "button", "label": "B"},
            {"id": "off_both", "type": "button", "label": "X"},
            {"id": "flush", "type": "button", "label": "F"},
            {"id": "holder", "type": "group"},
            {"id": "kid_out", "type": "button", "parent": "holder", "label": "K"},
        ],
        [_landscape({
            "off_left": _pct_box(-4, 0, 10, 10),
            "off_top": _pct_box(10, -3.5, 10, 10),
            "off_right": _pct_box(95, 0, 10, 10),
            "off_bottom": _pct_box(30, 95, 10, 10),
            "off_both": _pct_box(-2, -2, 10, 10),
            "flush": _pct_box(50, 90, 50, 10),
            "holder": _pct_box(0, 40, 40, 40),
            "kid_out": _pct_box(70, 10, 50, 20),
        })],
    ),
])

# Sibling collisions, and the three things that look like one and are not: a
# container holding its own child, two boxes under different containers, and a
# pair that grazes by less than a pixel.
# Two controls under one id, the first inside a container and the second a
# type nothing draws: both sides review the id once, as its first copy, the
# one a press reaches and the panel draws.
CASES["repeated_id"] = _project([
    _page(
        "main",
        [
            {"id": "holder", "type": "group"},
            {"id": "twin", "type": "button", "parent": "holder", "label": "T"},
            {"id": "twin", "type": "unicorn", "label": "U"},
        ],
        [_landscape({"holder": _pct_box(50, 50, 50, 50), "twin": _pct_box(90, 10, 20, 20)})],
    ),
])

CASES["overlaps"] = _project([
    _page(
        "main",
        [
            {"id": "a", "type": "button", "label": "A"},
            {"id": "b", "type": "button", "label": "B"},
            {"id": "c", "type": "button", "label": "C"},
            {"id": "graze", "type": "button", "label": "G"},
            {"id": "left_box", "type": "group"},
            {"id": "right_box", "type": "group"},
            {"id": "left_kid", "type": "button", "parent": "left_box", "label": "LK"},
            {"id": "right_kid", "type": "button", "parent": "right_box", "label": "RK"},
        ],
        [_landscape({
            "a": _pct_box(0, 0, 20, 20),
            "b": _pct_box(10, 10, 20, 20),
            "c": _pct_box(15, 15, 20, 20),
            "graze": _pct_box(20, 0, 20, 20.001),
            "left_box": _pct_box(0, 50, 50, 40),
            "right_box": _pct_box(50, 50, 50, 40),
            # Both fill their own container, so in page space they sit side by
            # side. Different parents, so never compared.
            "left_kid": _pct_box(0, 0, 100, 100),
            "right_kid": _pct_box(0, 0, 100, 100),
        })],
    ),
])

# The nine types that publish no floor still cannot be drawn at 6x4px. Sized
# either side of the degenerate threshold, and once with a floor present, so the
# silence below means "this check knows to stay out of the way".
CASES["degenerate_boxes"] = _project([
    _page(
        "main",
        [
            {"id": "gauge_speck", "type": "gauge"},
            {"id": "clock_speck", "type": "clock"},
            {"id": "btn_hairline", "type": "button", "label": "H"},
            {"id": "img_flat", "type": "image"},
            # Exactly on the threshold on both axes, so it draws.
            {"id": "gauge_just", "type": "gauge"},
            # A type WITH a floor is the starvation check's business, not this
            # one's, however small it gets.
            {"id": "led_speck", "type": "status_led"},
        ],
        [_landscape({
            "gauge_speck": _pct_box(0, 0, 0.5, 0.5),
            "clock_speck": _pct_box(5, 0, 0.5, 0.5),
            "btn_hairline": _pct_box(10, 0, 20, 0.5),
            "img_flat": _pct_box(35, 0, 0.5, 20),
            "gauge_just": _box(40, 0, 10, 10),
            "led_speck": _box(50, 0, 4, 4),
        })],
    ),
])

# `style` measurements are rem (px / 14), and the number an author reaches for is
# the pixel one. Reported only where the result cannot fit the element, so the
# same value on a box big enough to hold it stays silent.
CASES["style_in_pixels"] = _project([
    _page(
        "main",
        [
            {"id": "shouty", "type": "label", "text": "Heading",
             "style": {"font_size": 24, "padding": 8, "border_radius": 12}},
            {"id": "boxed", "type": "label", "text": "Edged",
             "style": {"border_width": 3, "letter_spacing": 9}},
            {"id": "sideways", "type": "label", "text": "Wide",
             "style": {"padding_horizontal": 6, "padding_vertical": 0.5}},
            # The same numbers on a box that can hold them. Nothing to say.
            {"id": "roomy", "type": "label", "text": "Big",
             "style": {"font_size": 24, "padding": 8, "border_radius": 12}},
            # A radius past the box draws a legal pill, and a margin is outside
            # a box the layout already placed. Neither is a defect.
            {"id": "pill", "type": "label", "text": "Pill",
             "style": {"border_radius": 40, "margin": 30}},
        ],
        [_landscape({
            "shouty": _box(0, 0, 102, 32),
            "boxed": _box(20, 0, 102, 32),
            "sideways": _box(40, 0, 102, 32),
            "roomy": _pct_box(0, 20, 40, 60),
            "pill": _box(60, 0, 102, 32),
        })],
    ),
])


def _when(**cond) -> dict:
    return {"bindings": {"show": {"visible_when": cond}}}


# Overlap reporting, which is the check most able to drown out the others: it is
# the only O(n^2) one, and the only one that fires on a correct page. Everything
# here is a `group` so nothing has a floor or a finger minimum to trip, and the
# groups sit far enough apart that each scenario answers on its own.
CASES["overlap_noise"] = _project([
    _page(
        "main",
        [
            # One box over five, which used to be five findings.
            {"id": "huge", "type": "group"},
            {"id": "n1", "type": "group"},
            {"id": "n2", "type": "group"},
            {"id": "n3", "type": "group"},
            {"id": "n4", "type": "group"},
            {"id": "n5", "type": "group"},
            # Out of the page AND lying on a neighbour. Both are said: pulling
            # it back inside does not move it off `settled`, so treating the
            # collision as a consequence of the overflow would hide a real one.
            {"id": "runaway", "type": "group"},
            {"id": "settled", "type": "group"},
            # A tab strip: same key, different values, never both on screen.
            {"id": "tab_audio", "type": "group", **_when(key="var.tab", value="audio")},
            {"id": "tab_video", "type": "group", **_when(key="var.tab", value="video")},
            # Gated against ungated proves nothing, so this still warns.
            {"id": "gated", "type": "group", **_when(key="var.mode", value="x")},
            {"id": "ungated", "type": "group"},
            # Same key, and both hold at once for anything at or above zero.
            {"id": "warm", "type": "group",
             **_when(key="var.level", operator="gte", value=0)},
            {"id": "any_level", "type": "group",
             **_when(key="var.level", operator="gte", value=-10)},
            # Two bounds with no room between them.
            {"id": "cold", "type": "group",
             **_when(key="var.level", operator="lt", value=0)},
            {"id": "hot", "type": "group",
             **_when(key="var.level", operator="gte", value=0)},
            # Every branch of one contradicts every branch of the other.
            {"id": "modes_ab", "type": "group", "bindings": {"show": {"visible_when": {
                "any": [{"key": "var.mode", "value": "a"}, {"key": "var.mode", "value": "b"}],
            }}}},
            {"id": "modes_cd", "type": "group", "bindings": {"show": {"visible_when": {
                "any": [{"key": "var.mode", "value": "c"}, {"key": "var.mode", "value": "d"}],
            }}}},
            {"id": "on_when", "type": "group", **_when(key="var.on", operator="truthy")},
            {"id": "off_when", "type": "group", **_when(key="var.on", operator="falsy")},
        ],
        [_landscape({
            "huge": _pct_box(0, 0, 30, 30),
            "n1": _pct_box(2, 2, 4, 4),
            "n2": _pct_box(8, 2, 4, 4),
            "n3": _pct_box(14, 2, 4, 4),
            "n4": _pct_box(20, 2, 4, 4),
            "n5": _pct_box(2, 10, 4, 4),
            "runaway": _pct_box(90, 0, 20, 20),
            "settled": _pct_box(92, 2, 4, 4),
            "tab_audio": _pct_box(35, 40, 12, 12),
            "tab_video": _pct_box(35, 40, 12, 12),
            "gated": _pct_box(50, 40, 12, 12),
            "ungated": _pct_box(50, 40, 12, 12),
            "warm": _pct_box(65, 40, 12, 12),
            "any_level": _pct_box(65, 40, 12, 12),
            "cold": _pct_box(35, 60, 12, 12),
            "hot": _pct_box(35, 60, 12, 12),
            "modes_ab": _pct_box(50, 60, 12, 12),
            "modes_cd": _pct_box(50, 60, 12, 12),
            "on_when": _pct_box(65, 60, 12, 12),
            "off_when": _pct_box(65, 60, 12, 12),
        })],
    ),
])

# An element the primary arrangement never positions. The renderer fills the
# parent edge to edge and nothing in the file says so.
CASES["no_placement"] = _project([
    _page(
        "main",
        [
            {"id": "placed", "type": "button", "label": "P"},
            {"id": "unplaced", "type": "button", "label": "U"},
            {"id": "holder", "type": "group"},
            {"id": "unplaced_kid", "type": "label", "parent": "holder", "text": "K"},
        ],
        [_landscape({
            "placed": _pct_box(0, 0, 20, 20),
            "holder": _pct_box(50, 0, 40, 40),
        })],
    ),
])

# Bindings the renderer for that type never reads, which is the defect class
# with no visible symptom: the element draws and the state key resolves.
CASES["binding_reach"] = _project([
    _page(
        "main",
        [
            {"id": "text_with_look", "type": "label",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "states": {"true": {"label": "ONLINE"},
                                                       "false": {"label": "OFFLINE"}}}}}},
            {"id": "led_with_value", "type": "status_led", "label": "Ok",
             "bindings": {"show": {"value": {"key": "device.acme.level"}}}},
            {"id": "led_with_state_labels", "type": "status_led", "label": "Ok",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "states": {"on": {"color": "#0f0", "label": "UP"}}}}}},
            # ...and the same words written in the on/off form: one beside the
            # active half, one inside the inactive half. Neither appears either.
            {"id": "led_with_binary_labels", "type": "status_led", "label": "Ok",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "condition": {"equals": "true"},
                                            "label_active": "UP",
                                            "style_active": {"color": "#0f0"},
                                            "style_inactive": {"color": "#f00", "label": "DOWN"}}}}},
            # An on/off LED that only colours its dot. Silent.
            {"id": "led_binary_colours", "type": "status_led", "label": "Ok",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "condition": {"equals": "true"},
                                            "style_active": {"color": "#0f0"},
                                            "style_inactive": {"color": "#f00"}}}}},
            # A label with no text of its own, whose words are in its look's
            # on/off halves. The panel draws them, so it is not an empty box.
            {"id": "lbl_look_half_words", "type": "label",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "condition": {"equals": "true"},
                                            "style_active": {"label": "Live"},
                                            "style_inactive": {"label": "Idle"}}}}},
            {"id": "sel_with_state_labels", "type": "select",
             "bindings": {"show": {"look": {"key": "device.acme.mode",
                                            "states": {"a": {"label": "A"}}},
                                   "value": {"key": "device.acme.mode"}}}},
            {"id": "btn_with_state_labels", "type": "button",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "states": {"true": {"label": "ON"}}}}}},
            {"id": "pad_with_everything", "type": "keypad",
             "bindings": {"show": {"value": {"key": "device.acme.code"},
                                   "items": {"key": "device.acme.list"}}}},
            {"id": "list_ok", "type": "list",
             "bindings": {"show": {"items": {"key_pattern": "device.acme.input_*_name"},
                                   "value": {"key": "device.acme.selected"}}}},
            # The same binding spelled the way a value binding is spelled. The
            # items evaluator reads `key_pattern` and nothing else, so this one
            # resolves to the static items and the state list never appears --
            # which is how it sat in this corpus, named "ok", until the check
            # for a slot that names nothing to read went in.
            {"id": "list_key_spelling", "type": "list", "label": "Sources",
             "items": [{"label": "Laptop", "value": "1"}],
             "bindings": {"show": {"items": {"key": "device.acme.inputs"}}}},
            {"id": "visible_only", "type": "image", "src": "assets://bg.png",
             "bindings": {"show": {"visible_when": {"key": "var.admin", "equals": True}}}},
            # A type the panel cannot draw. It answers about the TYPE and says
            # nothing about the binding: a slot reaching a renderer that does
            # not exist is not a second, separate problem.
            #
            # The `plugin:<id>:<type>` spelling is deliberate but NOT a shape
            # that reaches a project: it is the Builder's palette key, and
            # createElement turns it into type: "plugin" with both ids before
            # anything is stored. It is here because it is the most plausible
            # wrong type anyone could write by hand.
            {"id": "unknown_kind", "type": "plugin:acme:widget",
             "bindings": {"show": {"look": {"key": "device.acme.online"}}}},
            # `plugin` is a real type the panel draws, and the one the Builder's
            # palette and the authoring prompt both leave out -- so it has to
            # come back clean here or the check would teach the wrong set.
            {"id": "plugin_ok", "type": "plugin",
             "plugin_id": "acme", "plugin_type": "widget"},
            # A tab: lit while its page shows, and its words and icon per state.
            # A page nav draws all of that, so it must come back clean.
            {"id": "nav_tab_ok", "type": "page_nav", "label": "Video",
             "target_page": "main", "highlight_current": True,
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "states": {"true": {"label": "VIDEO", "icon": "tv"},
                                                       "false": {"label": "Video (off)"}}}}}},
            # ...but a page nav has no artwork, so a state's picture is unseen.
            # A container whose frame changes with state: a colour and a
            # background picture, both drawn. Silent.
            {"id": "grp_look_ok", "type": "group", "label": "Divisible",
             "bindings": {"show": {"look": {"key": "var.room_mode",
                                            "states": {"combined": {"bg_color": "#1b5e20",
                                                                    "button_image": "assets://joined.png"}}}}}},
            # ...but its caption is its own, so a state's words are unseen.
            {"id": "grp_look_label", "type": "group", "label": "Zone",
             "bindings": {"show": {"look": {"key": "var.alarm",
                                            "states": {"true": {"bg_color": "#c62828", "label": "ALARM"}}}}}},
            {"id": "nav_tab_picture", "type": "page_nav", "label": "Audio",
             "target_page": "main",
             "bindings": {"show": {"look": {"key": "device.acme.online",
                                            "states": {"true": {"button_image": "assets://a.png"}}}}}},
        ],
        [_landscape({
            "text_with_look": _pct_box(0, 0, 20, 10),
            "led_with_value": _pct_box(25, 0, 8, 10),
            "led_with_state_labels": _pct_box(35, 0, 8, 10),
            "led_with_binary_labels": _pct_box(75, 0, 8, 10),
            "led_binary_colours": _pct_box(85, 0, 8, 10),
            "lbl_look_half_words": _pct_box(0, 35, 20, 10),
            "sel_with_state_labels": _pct_box(45, 0, 20, 10),
            "btn_with_state_labels": _pct_box(0, 20, 20, 10),
            "pad_with_everything": _pct_box(25, 20, 20, 40),
            "list_ok": _pct_box(50, 20, 20, 40),
            "list_key_spelling": _pct_box(28, 20, 20, 40),
            "visible_only": _pct_box(75, 20, 20, 20),
            "unknown_kind": _pct_box(75, 45, 20, 20),
            "plugin_ok": _pct_box(0, 70, 20, 20),
            "nav_tab_ok": _pct_box(75, 70, 20, 12),
            "nav_tab_picture": _pct_box(50, 70, 20, 12),
            "grp_look_ok": _pct_box(25, 65, 20, 12),
            "grp_look_label": _pct_box(25, 85, 20, 12),
        })],
    ),
])

# A live name, the name a device has for something, in the place of a control's
# own words: two with nothing wrong, one on a type that draws none, one that
# names no key, one on a label that draws a value instead, and a status LED whose
# only caption is the name to come, in a box with room for its dot alone.
_NAMED = {"label": {"source": "state", "key": "device.acme.input.1.name"}}
CASES["live_names"] = _project([
    _page(
        "main",
        [
            {"id": "named_ok", "type": "button", "label": "Source 1", "bindings": {"show": _NAMED}},
            {"id": "named_lbl_ok", "type": "label", "bindings": {"show": _NAMED}},
            {"id": "named_clock", "type": "clock", "bindings": {"show": _NAMED}},
            {"id": "named_nothing", "type": "fader", "label": "Level",
             "bindings": {"show": {"label": {"source": "state", "key": ""}}}},
            {"id": "named_covered", "type": "label", "text": "Level",
             "bindings": {"show": {**_NAMED, "value": {"key": "device.acme.level"}}}},
            {"id": "named_led", "type": "status_led", "bindings": {"show": _NAMED}},
        ],
        [_landscape({
            "named_ok": _pct_box(0, 0, 20, 12),
            "named_lbl_ok": _pct_box(25, 0, 20, 12),
            "named_clock": _pct_box(50, 0, 20, 12),
            "named_nothing": _pct_box(0, 20, 20, 60),
            "named_covered": _pct_box(25, 20, 20, 12),
            "named_led": _box(50, 20, 22, 30),
        })],
    ),
])

# A Color Picker's brightness bar runs the light's dimmer through bindings of its
# own, which do nothing while the bar is off: either half of them, both, one
# bound to nothing, and the two pickers with nothing wrong.
_DIMMER_SHOWN = {"brightness": {"source": "state", "key": "device.acme_light.level"}}
_DIMMER_SENT = {"brightness": [{"action": "device.command", "device": "acme_light", "command": "dim",
                                "params": {"level": "$value"}}]}
CASES["color_picker_dimmers"] = _project([
    _page(
        "main",
        [
            {"id": "cp_bar_off", "type": "color_picker", "label": "Wall",
             "bindings": {"show": _DIMMER_SHOWN, "do": _DIMMER_SENT}},
            {"id": "cp_bar_off_shown", "type": "color_picker", "show_brightness": False,
             "bindings": {"show": _DIMMER_SHOWN}},
            {"id": "cp_bar_off_sent", "type": "color_picker", "bindings": {"do": _DIMMER_SENT}},
            {"id": "cp_keyless", "type": "color_picker", "show_brightness": True,
             "bindings": {"show": {"brightness": {"source": "state"}}}},
            {"id": "cp_dimmed", "type": "color_picker", "show_brightness": True, "min": 0, "max": 255,
             "bindings": {"show": _DIMMER_SHOWN, "do": _DIMMER_SENT}},
            {"id": "cp_plain", "type": "color_picker",
             "bindings": {"do": {"brightness": []}}},
        ],
        [_landscape({
            "cp_bar_off": _pct_box(0, 0, 32, 48),
            "cp_bar_off_shown": _pct_box(34, 0, 32, 48),
            "cp_bar_off_sent": _pct_box(68, 0, 32, 48),
            "cp_keyless": _pct_box(0, 50, 32, 50),
            "cp_dimmed": _pct_box(34, 50, 32, 50),
            "cp_plain": _pct_box(68, 50, 32, 50),
        })],
    ),
])

# An icon the panel has no picture for: its own, the style's over its own, and
# a state's in each of the look's two forms. The rest come back clean: a sprite
# name, an old Lucide name the panel draws as its new one, an uploaded picture,
# an empty icon, none, and a good style icon over a bad own one it never draws.
CASES["icon_names"] = _project([
    _page(
        "main",
        [
            {"id": "icon_unknown", "type": "button", "label": "Power", "icon": "powr"},
            {"id": "icon_style_unknown", "type": "button", "label": "Mute",
             "icon": "volume-x", "style": {"icon": "volume-xx"}},
            {"id": "nav_state_unknown", "type": "page_nav", "label": "Video",
             "target_page": "main",
             "bindings": {"show": {"look": {"key": "device.acme.mute", "states": {
                 "true": {"icon": "volume-xx"}, "false": {"icon": "speakr"},
                 "unknown": {"icon": "house"}}}}}},
            {"id": "btn_binary_unknown", "type": "button", "label": "Mic",
             "bindings": {"show": {"look": {"key": "device.acme.mic", "condition": {"equals": True},
                                            "style_active": {"icon": "mic-of"},
                                            "style_inactive": {"icon": "mic"}}}}},
            {"id": "icon_word", "type": "button", "label": "On", "icon": "power-button"},
            {"id": "icon_spelling", "type": "button", "label": "Mute", "icon": "VolumeX"},
            {"id": "icon_nothing_close", "type": "button", "label": "HD", "icon": "matrix"},
            {"id": "icon_sprite", "type": "button", "label": "Home", "icon": "house"},
            {"id": "icon_old_name", "type": "page_nav", "label": "Home", "target_page": "main",
             "icon": "home"},
            {"id": "icon_uploaded", "type": "button", "label": "Logo", "icon": "assets://logo.png"},
            {"id": "icon_empty", "type": "button", "label": "Plain", "icon": ""},
            {"id": "icon_none", "type": "camera_preset", "label": "Wide", "preset_number": 1},
            {"id": "icon_style_wins", "type": "button", "label": "Lamp",
             "icon": "lamp-on", "style": {"icon": "lamp"}},
        ],
        [_landscape({
            "icon_unknown": _pct_box(0, 0, 20, 12),
            "icon_style_unknown": _pct_box(25, 0, 20, 12),
            "nav_state_unknown": _pct_box(50, 0, 20, 12),
            "btn_binary_unknown": _pct_box(75, 0, 20, 12),
            "icon_word": _pct_box(50, 40, 20, 12),
            "icon_spelling": _pct_box(75, 40, 20, 12),
            "icon_nothing_close": _pct_box(0, 60, 20, 12),
            "icon_sprite": _pct_box(0, 20, 20, 12),
            "icon_old_name": _pct_box(25, 20, 20, 12),
            "icon_uploaded": _pct_box(50, 20, 20, 12),
            "icon_empty": _pct_box(75, 20, 20, 12),
            "icon_none": _pct_box(0, 40, 20, 12),
            "icon_style_wins": _pct_box(25, 40, 20, 12),
        })],
    ),
])

# The other half of the binding vocabulary: the ACTION a do binding names.
#
# `navigate` is not invented for this corpus -- it is the spelling the AI prompt
# taught for a page move, which the runtime has never dispatched, and finding it
# by eye is what raised the section this check closes. The rest are the shapes
# it can hide in: nested inside a toggle's off half, routed to by a value_map,
# and overriding one row of a matrix.
CASES["do_actions"] = _project([
    _page(
        "main",
        [
            {"id": "nav_wrong", "type": "button", "label": "Main",
             "bindings": {"do": {"press": [{"action": "navigate", "page": "main"}]}}},
            # The half of a toggle that turns the room OFF, written as a macro
            # step. Nested, so it also proves the walk goes inside an action
            # rather than stopping at the list.
            {"id": "toggle_off_step", "type": "button", "label": "Power",
             "bindings": {"do": {"press": [
                 {"action": "macro", "macro": "power_on", "mode": "toggle",
                  "toggle_key": "device.acme.power",
                  "off_action": {"action": "delay", "seconds": 2}}]}}},
            # An Emit Event naming the platform's own event, which the runtime
            # refuses (`emit_ok` below names a project's own, which it sends).
            {"id": "emit_platform", "type": "button", "label": "Panic",
             "bindings": {"do": {"press": [{"action": "event.emit", "event": "system.panic"}]}}},
            # An entry that names no action at all -- as silent as a wrong one,
            # and the shape a half-finished hand edit leaves behind.
            {"id": "no_action", "type": "button", "label": "Mute",
             "bindings": {"do": {"press": [{"device": "acme", "command": "mute"}]}}},
            # A value_map keyed by integer-like strings, in descending order on
            # purpose: JavaScript hoists those to the front of an object however
            # they were written, so an unsorted walk reports these two findings
            # in a different order on each side and the parity above goes red.
            {"id": "src_map", "type": "select",
             "options": [{"label": "PC", "value": "1"},
                         {"label": "Laptop", "value": "2"}],
             "bindings": {"do": {"change": {"action": "value_map", "map": {
                 "2": {"action": "device.route", "device": "acme",
                       "command": "route"},
                 "1": {"action": "help.request"},
             }}}}},
            # One row of a matrix overriding do.route with something nothing
            # runs. The other row is correct, and both are in the same element.
            {"id": "mtx_rows", "type": "matrix", "matrix_config": {
                "sources": [{"value": 1, "label": "PC"},
                            {"value": 2, "label": "Laptop"}],
                "destinations": [
                    {"value": 1, "label": "Main LCD",
                     "route_key": "device.acme.output.1.input",
                     "route": [{"action": "route.set", "output": 1}]},
                    {"value": 2, "label": "Stream",
                     "route_key": "device.acme.output.2.input",
                     "route": [{"action": "macro", "macro": "start_stream"}]},
                ],
            }},
            # Clean, and each one is a name the chain really does dispatch.
            {"id": "nav_ok", "type": "button", "label": "Audio",
             "bindings": {"do": {"press": [{"action": "ui.navigate",
                                            "page": "main"}]}}},
            {"id": "map_ok", "type": "select",
             "options": [{"label": "PC", "value": "pc"}],
             "bindings": {"do": {"change": [{"action": "value_map", "map": {
                 "pc": {"action": "device.command", "device": "acme",
                        "command": "route"}}}]}}},
            # The three dispatched names the corpus never spelled. Without them
            # `script.call`, `event.emit` and `state.set` were the only members
            # of the set that no case pushed through either side, so whatever
            # each side does with them agreed by never being asked. They belong
            # with the clean elements: all three are dispatched, so the right
            # answer for every one is silence.
            #
            # `state.set` is nested in a toggle's off half on purpose. The walk
            # reaches `off_action` and the corpus already proves that with a
            # macro-only step, which trips a finding -- this is the other half
            # of that proof, a nested action that must NOT.
            {"id": "script_ok", "type": "button", "label": "Preset",
             "bindings": {"do": {"press": [{"action": "script.call",
                                            "function": "recall_preset",
                                            "script": "room"}]}}},
            {"id": "emit_ok", "type": "button", "label": "Ask",
             "bindings": {"do": {"press": [{"action": "event.emit",
                                            "event": "custom.help_wanted",
                                            "payload": {"seat": "3"}}]}}},
            {"id": "state_ok", "type": "button", "label": "Lights",
             "bindings": {"do": {"press": [
                 {"action": "state.set", "key": "var.lights", "value": "on",
                  "mode": "toggle", "toggle_key": "var.lights",
                  "off_action": {"action": "state.set", "key": "var.lights",
                                 "value": "off"}}]}}},
            # A button with only a long press action: the press's settings are
            # the list's one entry, which is what removing the tap action leaves.
            # It is no action, so nothing is said of it.
            {"id": "hold_only", "type": "button", "label": "Shut down",
             "bindings": {"do": {"press": [
                 {"mode": "tap_hold", "hold_action": {"action": "macro", "macro": "power_on"}}]}}},
            # The same shape with a macro step for the action it carries: the
            # carried action is said, and the entry itself is not.
            {"id": "off_only_step", "type": "button", "label": "Lamp",
             "bindings": {"do": {"press": [
                 {"mode": "toggle", "toggle_key": "var.lights",
                  "off_action": {"action": "delay", "seconds": 2}}]}}},
            # A mode with nothing of its own to run, and a settings entry that
            # is not the first: each is an entry with no action.
            {"id": "mode_only", "type": "button", "label": "Hold",
             "bindings": {"do": {"press": [{"mode": "hold_repeat", "hold_repeat_ms": 300}]}}},
            {"id": "settings_second", "type": "button", "label": "Late",
             "bindings": {"do": {"press": [
                 {"action": "macro", "macro": "power_on"},
                 {"mode": "tap_hold", "hold_action": {"action": "macro", "macro": "power_on"}}]}}},
            # Macro steps written where nothing runs them, which neither side
            # says: an Off action behind the control's own toggle_off list, an
            # Off action inside it, a second press action's Long Press, an Off
            # action on a release and inside a value_map's entry, and a do
            # list under a name no panel sends. The toggle_off list and the
            # value_map's other entry do run, and are said.
            {"id": "decoys", "type": "button", "label": "Decoys",
             "bindings": {"do": {
                 "press": [
                     {"action": "macro", "macro": "power_on", "mode": "toggle",
                      "toggle_key": "var.lights",
                      "off_action": {"action": "delay", "off_action": {"action": "delay"}},
                      "hold_action": {"action": "macro", "macro": "power_on"}},
                     {"action": "macro", "macro": "power_on", "hold_action": {"action": "delay"}},
                 ],
                 "release": [{"action": "macro", "macro": "power_on",
                              "off_action": {"action": "delay"}}],
                 "pres": [{"action": "delay"}],
                 "change": [{"action": "value_map", "map": {
                     "10": {"action": "macro", "macro": "power_on",
                            "off_action": {"action": "delay"}},
                     "2": {"action": "wait_until"},
                 }}],
                 "toggle_off": [{"action": "help.clear"}],
             }}},
            # A route to a destination reaches the first row its value
            # matches, so a later row with the same value (a number written as
            # text, a port named with its number) never runs its own route.
            {"id": "mtx_shadow", "type": "matrix", "matrix_config": {
                "sources": [{"value": 1, "label": "PC"}],
                "destinations": [
                    {"value": "1", "label": "Main"},
                    {"value": 1, "label": "Main again", "route": [{"action": "delay"}]},
                    {"value": "IN2", "label": "Two",
                     "route": [{"action": "help.request"}]},
                    {"value": 2, "label": "Two again", "route": [{"action": "delay"}]},
                ]}},
        ],
        [_landscape({
            "nav_wrong": _pct_box(0, 0, 20, 12),
            "toggle_off_step": _pct_box(25, 0, 20, 12),
            "no_action": _pct_box(50, 0, 20, 12),
            "src_map": _pct_box(75, 0, 20, 12),
            "mtx_rows": _pct_box(0, 20, 45, 45),
            "nav_ok": _pct_box(50, 20, 20, 12),
            "map_ok": _pct_box(75, 20, 20, 12),
            "script_ok": _pct_box(50, 40, 20, 12),
            "emit_ok": _pct_box(75, 40, 20, 12),
            "state_ok": _pct_box(50, 55, 20, 12),
            "emit_platform": _pct_box(75, 55, 20, 12),
            "hold_only": _pct_box(0, 72, 20, 12),
            "off_only_step": _pct_box(25, 72, 20, 12),
            "mode_only": _pct_box(50, 72, 20, 12),
            "settings_second": _pct_box(75, 72, 20, 12),
            "decoys": _pct_box(0, 86, 20, 12),
            "mtx_shadow": _pct_box(50, 86, 45, 13),
        })],
    ),
])

# The element-level vocabulary checks: properties the renderer never reads, and
# the matrix's config, which is the one property with no schema at any layer.
#
# Drawn from a real AI-authored panel. The matrix here is exactly what it wrote
# for an 8x8 switcher -- a device id, per-input and per-output objects, a
# state_key on each output -- all of which stored perfectly and drew a 4x4 grid
# whose crosspoints could never light.
CASES["vocabulary"] = _project([
    _page(
        "main",
        [
            # The asymmetry the whole property table exists for: `label` draws
            # on nearly every type, and not on the one named after it.
            {"id": "lbl_wrong", "type": "label", "label": "Room Ready"},
            {"id": "lbl_right", "type": "label", "text": "Room Ready"},
            # Bound instead of static: needs no `text`, and must stay quiet.
            {"id": "lbl_bound", "type": "label",
             "bindings": {"show": {"value": {"key": "device.acme.name"}}}},
            # A label whose words come from its look, both shapes. A label DOES
            # draw show.look's per-state text, so neither is an empty box.
            {"id": "lbl_look_states", "type": "label",
             "bindings": {"show": {"look": {
                 "key": "var.room_state", "default_state": "standby",
                 "states": {"standby": {"label": "Standby"},
                            "active": {"label": "In Use"}}}}}},
            {"id": "lbl_look_binary", "type": "label",
             "bindings": {"show": {"look": {
                 "key": "device.acme.online", "condition": {"equals": "true"},
                 "label_active": "Online", "label_inactive": "Offline"}}}},
            # A look carrying a per-state ICON. The words and the colour are
            # drawn, the icon is not: only the button's evaluator rebuilds the
            # icon layout, and the label's does colour and text and stops.
            {"id": "lbl_look_icon", "type": "label",
             "bindings": {"show": {"look": {
                 "key": "var.room_state", "default_state": "standby",
                 "states": {"standby": {"label": "Standby", "icon": "moon"},
                            "active": {"label": "In Use", "icon": "users"}}}}}},
            # ...and the binary spelling of the same mistake, on a type that
            # takes only colour from a look, so the sentence differs twice over.
            {"id": "led_look_icon", "type": "status_led", "label": "Mic",
             "bindings": {"show": {"look": {
                 "key": "device.acme.online", "condition": {"equals": "true"},
                 "style_active": {"bg_color": "#0f0", "icon": "check"},
                 "style_inactive": {"bg_color": "#f00"}}}}},
            # An image whose picture changes with a variable a script sets: a
            # picture and a background colour per state, both drawn. Silent.
            {"id": "img_look_ok", "type": "image", "src": "assets://everyday.png",
             "bindings": {"show": {"look": {
                 "key": "var.season", "default_state": "everyday",
                 "states": {"everyday": {},
                            "christmas": {"button_image": "assets://christmas.png",
                                          "bg_color": "#0b3d0b"}}}}}},
            # ...but words on an image's state are drawn nowhere: an image's
            # `label` is its alt text, so the remedy cannot point at it.
            {"id": "img_look_label", "type": "image", "src": "assets://everyday.png",
             "bindings": {"show": {"look": {
                 "key": "var.season", "default_state": "everyday",
                 "states": {"everyday": {"label": "Everyday"},
                            "christmas": {"button_image": "assets://christmas.png",
                                          "label": "Merry"}}}}}},
            # ...and a picture on a type that has nowhere to put one. A label
            # takes colour and words from a look and stores the picture unseen.
            {"id": "lbl_look_picture", "type": "label", "text": "Season",
             "bindings": {"show": {"look": {
                 "key": "var.season",
                 "states": {"christmas": {"button_image": "assets://christmas.png"}}}}}},
            # A binding the renderer reads, that names nothing to read. The
            # half-finished state the Text editor passes through, and the one
            # every other check treats as supplied and stays quiet about.
            {"id": "lbl_keyless", "type": "label", "text": "Room Ready",
             "bindings": {"show": {"value": {"source": "state", "key": ""}}}},
            # The same hole one slot over: a list whose items pattern is blank.
            {"id": "list_keyless", "type": "list", "label": "Sources",
             "items": [{"label": "Laptop", "value": "1"}],
             "bindings": {"show": {"items": {"source": "state", "key_pattern": ""}}}},
            # ...but a macro-progress label names no state key ON PURPOSE.
            {"id": "lbl_macro", "type": "label",
             "bindings": {"show": {"value": {
                 "source": "macro_progress", "macro": "start_meeting",
                 "idle_text": "Ready"}}}},
            # ...but a look carrying only COLOUR still leaves nothing to draw.
            {"id": "lbl_look_colour_only", "type": "label",
             "bindings": {"show": {"look": {
                 "key": "device.acme.online",
                 "states": {"true": {"bg_color": "#0f0"}}}}}},
            # Nothing to draw at all: the shapes that render an empty box.
            {"id": "img_srcless", "type": "image"},
            {"id": "nav_nowhere", "type": "page_nav", "label": "Go"},
            # A property that exists on no type at all. `segments` was in the
            # authoring prompt for a level_meter; the real key is a style one,
            # and its default of 20 makes the wrong write look right.
            {"id": "meter_invented", "type": "level_meter", "segments": 12},
            # The right idea one level too high.
            {"id": "mtx_flat", "type": "matrix", "show_lock": True,
             "matrix_config": {
                 "sources": {"from": {"count": 2}},
                 "destinations": {"from": {
                     "count": 2, "route_key": "device.acme.output.*.input"}},
             }},
            # The authored-by-AI shape, in full. Nothing here is a key the
            # renderer reads, so both axes resolve to nothing as well.
            {"id": "mtx_invented", "type": "matrix", "matrix_config": {
                "device": "acme",
                "inputs": [{"id": 1, "label": "IN 1"}],
                "outputs": [{"id": 1, "label": "OUT 1",
                             "state_key": "device.acme.output.1.input"}],
                "presets": [{"name": "All 1", "macro": "scene_all_1"}],
            }},
            # Configured, sized, and still blind -- and blind on ALL eight, which
            # is where the naming cap earns itself.
            {"id": "mtx_no_feedback", "type": "matrix",
             "matrix_config": {"sources": {"from": {"count": 8}},
                               "destinations": {"from": {"count": 8}}}},
            # Fully correct: this one must come back clean, or the check would
            # be firing on the spelling it is trying to teach. A 4x4 rather than
            # an 8x8 because the floor is a function of the counts now, and an
            # 8x8 does not fit the box the other three sit in -- which is what
            # the three of them are covering.
            {"id": "mtx_ok", "type": "matrix", "matrix_config": {
                "sources": {"from": {"count": 4}},
                "destinations": {"from": {
                    "count": 4, "route_key": "device.acme.output.*.input"}},
                "show_lock": False, "show_mute": False,
            }},
            # A custom control with no page chosen renders an empty box, the
            # same shape as the srcless image above.
            {"id": "custom_fileless", "type": "custom"},
            # ...and one that names its page is correct and must stay quiet,
            # config and all.
            {"id": "custom_ok", "type": "custom",
             "custom_file": "room_map/index.html", "custom_config": {"room": "204"}},
        ],
        [_landscape({
            "lbl_wrong": _pct_box(0, 0, 20, 8),
            "lbl_right": _pct_box(25, 0, 20, 8),
            "lbl_bound": _pct_box(70, 0, 20, 8),
            "lbl_look_states": _pct_box(68, 25, 20, 8),
            "lbl_look_binary": _pct_box(68, 35, 20, 8),
            # The bottom-right band, which nothing else on this page uses --
            # these cases are about what a binding says, and an incidental
            # overlap finding on top of that just makes the diff harder to read.
            "lbl_keyless": _pct_box(66, 68, 20, 8),
            "lbl_macro": _pct_box(66, 78, 20, 8),
            "list_keyless": _pct_box(66, 88, 20, 10),
            "lbl_look_icon": _pct_box(88, 68, 11, 8),
            "led_look_icon": _pct_box(88, 78, 6, 8),
            "lbl_look_colour_only": _pct_box(68, 45, 20, 8),
            "img_look_ok": _pct_box(89, 25, 10, 8),
            "img_look_label": _pct_box(89, 35, 10, 8),
            "lbl_look_picture": _pct_box(89, 45, 10, 8),
            "img_srcless": _pct_box(70, 10, 12, 12),
            "nav_nowhere": _pct_box(85, 10, 12, 12),
            "meter_invented": _pct_box(50, 0, 8, 40),
            "mtx_flat": _pct_box(0, 10, 30, 40),
            "mtx_invented": _pct_box(35, 10, 30, 40),
            "mtx_no_feedback": _pct_box(0, 55, 30, 40),
            "mtx_ok": _pct_box(35, 55, 30, 40),
            "custom_fileless": _pct_box(70, 55, 12, 12),
            "custom_ok": _pct_box(85, 55, 12, 12),
        })],
    ),
    # The other half of project format 0.10.0: entries written out one at a
    # time, where a value is opaque and a route key is per destination. Its own
    # page so the geometry above stays where it was measured.
    _page(
        "written",
        [
            # Two sources naming one port. Only reachable now that a value is
            # authored rather than a row number -- and the collision is decided
            # by the SAME comparison that lights a crosspoint, so 'IN1' and 1
            # are the same source however differently they are spelled.
            {"id": "mtx_collide", "type": "matrix", "matrix_config": {
                "sources": [
                    {"value": 1, "label": "Laptop"},
                    {"value": "IN1", "label": "Laptop HDMI"},
                    {"value": 2, "label": "Room PC"},
                ],
                "destinations": [
                    {"value": 1, "label": "Main LCD",
                     "route_key": "device.acme.output.1.input"},
                ],
                "show_lock": False, "show_mute": False,
            }},
            # Half a matrix reporting and half of it blind, which the old
            # per-element route_key_pattern could not express at all: either
            # every crosspoint lit or none did.
            {"id": "mtx_half_blind", "type": "matrix", "matrix_config": {
                "sources": [{"value": 1, "label": "Cam"}, {"value": 2, "label": "PC"}],
                "destinations": [
                    {"value": 1, "label": "Main LCD",
                     "route_key": "device.acme.output.1.input"},
                    {"value": "stream", "label": "Stream",
                     "route": [{"action": "macro", "macro": "start_stream"}]},
                ],
                "show_lock": False, "show_mute": False,
            }},
            # Written out and correct: values a device reports, a key each, a
            # per-destination action override on one of them. Must stay quiet,
            # or the check is firing on the spelling it exists to teach.
            {"id": "mtx_written_ok", "type": "matrix", "matrix_config": {
                "sources": [
                    {"value": 1, "label": "Apple TV"},
                    {"value": "HDMI_A", "label": "Laptop"},
                    {"value": 7, "label": "Room PC",
                     "label_key": "device.acme.input.7.name"},
                ],
                "destinations": [
                    {"value": 1, "label": "Main LCD",
                     "route_key": "device.acme.output.1.input"},
                    {"value": 6, "label": "Confidence",
                     "route_key": "device.acme.output.6.input",
                     "audio_route_key": "device.acme.output.6.audio"},
                    {"value": "rtsp://10.0.0.9/live", "label": "Stream",
                     "route_key": "device.enc.source",
                     "route": [{"action": "macro", "macro": "start_stream"}]},
                ],
                "show_lock": False, "show_mute": False,
            }},
            # Lock buttons backed by nothing. Drawn, pressable, and remembered
            # only by the panel that pressed them -- gone on the next redraw and
            # invisible to every other panel in the space, which is the whole of
            # F10 and is why the lock is opt-in now.
            {"id": "mtx_lock_local", "type": "matrix", "matrix_config": {
                "sources": [{"value": 1, "label": "Cam"}, {"value": 2, "label": "PC"}],
                "destinations": [
                    {"value": 1, "label": "Main LCD",
                     "route_key": "device.acme.output.1.input"},
                    {"value": 2, "label": "Confidence",
                     "route_key": "device.acme.output.2.input",
                     "lock_key": "device.acme.output.2.locked"},
                ],
                "show_lock": True, "show_mute": False,
            }},
            # A tile wall, correct: a lock per destination in a variable the
            # panel is allowed to write, and a source routed by one vocabulary
            # while the device reports another. Must stay quiet on both sides.
            {"id": "mtx_tiles_ok", "type": "matrix", "matrix_style": "tiles",
             "matrix_config": {
                 "sources": [
                     {"value": "0", "label": "Mic", "report_value": "Mic"},
                     {"value": "1", "label": "Line", "report_value": "Line"},
                 ],
                 "destinations": [
                     {"value": 1, "label": "Main LCD",
                      "route_key": "device.acme.output.1.input",
                      "lock_key": "var.mtx_tiles_ok_lock_1"},
                     {"value": 2, "label": "Confidence",
                      "route_key": "device.acme.output.2.input",
                      "lock_key": "var.mtx_tiles_ok_lock_2"},
                     {"value": 3, "label": "Lobby",
                      "route_key": "device.acme.output.3.input",
                      "lock_key": "var.mtx_tiles_ok_lock_3"},
                     {"value": 4, "label": "Stream",
                      "route_key": "device.acme.output.4.input",
                      "lock_key": "var.mtx_tiles_ok_lock_4"},
                 ],
                 "show_lock": True, "show_mute": False,
             }},
            # Rows left without a name, null and empty, for the device to name
            # under label_key. Every finding that names one calls it by its
            # value on both sides: a lock, the blind rows, a colliding source
            # and a row's own route.
            {"id": "mtx_unnamed", "type": "matrix", "matrix_config": {
                "sources": [
                    {"value": 1, "label": "Cam"},
                    {"value": "IN1", "label": None,
                     "label_key": "device.acme.input.1.name"},
                ],
                "destinations": [
                    {"value": 1, "label": None,
                     "label_key": "device.acme.output.1.name",
                     "route": [{"action": "delay"}]},
                    {"value": 2, "label": "",
                     "label_key": "device.acme.output.2.name"},
                ],
                "show_lock": True, "show_mute": False,
            }},
        ],
        [_landscape({
            "mtx_collide": _pct_box(0, 0, 30, 40),
            "mtx_half_blind": _pct_box(35, 0, 30, 40),
            "mtx_written_ok": _pct_box(0, 45, 30, 45),
            "mtx_lock_local": _pct_box(70, 0, 28, 40),
            "mtx_tiles_ok": _pct_box(35, 45, 30, 45),
            "mtx_unnamed": _pct_box(70, 45, 28, 45),
        })],
    ),
    # A page from another address, on a page of its own for the same reason.
    _page(
        "pages_from_elsewhere",
        [
            # A Web Page with no address draws an empty box, the same shape as
            # the srcless image and the fileless custom control...
            {"id": "web_addressless", "type": "web"},
            # ...and one with an address, its part of the page chosen and its
            # permissions ticked, is correct and must stay quiet. So is one
            # whose address comes from a key.
            {"id": "web_ok", "type": "web", "url": "http://192.168.1.50/",
             "sandbox_permissions": ["allow-forms", "allow-same-origin"],
             "web_page_width": 1280, "web_zoom": 200, "web_left": 40, "web_top": 120,
             "web_scroll_lock": True},
            {"id": "web_bound", "type": "web",
             "bindings": {"show": {"value": {"key": "var.camera_page"}}}},
            # A label is not a page: an address is a property a label does
            # not draw.
            {"id": "lbl_with_url", "type": "label", "text": "Camera", "url": "http://192.168.1.50/"},
        ],
        [_landscape({
            "web_addressless": _pct_box(0, 0, 30, 40),
            "web_ok": _pct_box(35, 0, 30, 40),
            "web_bound": _pct_box(70, 0, 28, 40),
            "lbl_with_url": _pct_box(0, 50, 20, 8),
        })],
    ),
])


# A portrait arrangement, measured against a portrait screen.
#
# This case is the only evidence the portrait-page fix works, and it has to be, because
# the bug failed toward ACCEPTING: a portrait page was measured against 1280x800,
# so a control too narrow to touch came back clean on every surface at once and
# nothing already in this corpus was red. Nothing here would trip a single check
# before the fix.
#
# Both halves are exercised: the reference box (a percentage resolves to fewer
# pixels across a portrait screen and more down it) and the tile wall's shape
# (eight destinations are 4x2 in landscape and 2x4 here, so the floor is a
# different rectangle -- 514x150 against 262x290).
CASES["portrait"] = _project([
    _page(
        "main",
        [
            # 5% of 800px is 40px, under the 9mm finger rule. The same 5% of a
            # landscape 1280 is 64px and passes, which is exactly what shipped.
            {"id": "p_narrow", "type": "button", "label": "Mute"},
            # Comfortable on both axes here: the check has to stay capable of
            # silence in portrait, not just of speech.
            {"id": "p_btn_ok", "type": "button", "label": "Go"},
            # A status LED whose 20px dot fits across a portrait width only
            # because the width is stated as a bigger percentage of a smaller
            # screen. Starved if the reference is not turned.
            {"id": "p_led", "type": "status_led", "label": "Ready"},
            # Eight destinations drawn 2 across and 4 down. 400x256px is over
            # the landscape floor and under the portrait one.
            {"id": "p_wall", "type": "matrix", "matrix_style": "tiles",
             "matrix_config": {
                 "sources": [
                     {"value": 1, "label": "Cam"},
                     {"value": 2, "label": "PC"},
                 ],
                 "destinations": [
                     {"value": i, "label": f"Out {i}",
                      "route_key": f"device.acme.output.{i}.input",
                      "lock_key": f"var.p_wall_lock_{i}"}
                     for i in range(1, 9)
                 ],
                 "show_lock": True, "show_mute": False,
             }},
            # The same wall, sized for the shape it is actually drawn in.
            {"id": "p_wall_ok", "type": "matrix", "matrix_style": "tiles",
             "matrix_config": {
                 "sources": [
                     {"value": 1, "label": "Cam"},
                     {"value": 2, "label": "PC"},
                 ],
                 "destinations": [
                     {"value": i, "label": f"Out {i}",
                      "route_key": f"device.acme.output.{i}.input",
                      "lock_key": f"var.p_wall_ok_lock_{i}"}
                     for i in range(1, 9)
                 ],
                 "show_lock": True, "show_mute": False,
             }},
        ],
        [_portrait({
            "p_narrow": _pct_box(0, 0, 5, 10),
            "p_btn_ok": _pct_box(60, 0, 30, 10),
            "p_led": _p_box(0, 15, 60, 44),
            "p_wall": _pct_box(0, 25, 50, 20),
            "p_wall_ok": _pct_box(0, 50, 50, 35),
        })],
    ),
])

# Geometry is per-arrangement. A variant can starve or strand a control the
# primary leaves fine, and it can hide one so neither question applies.
CASES["arrangements"] = _project([
    _page(
        "main",
        [
            {"id": "led", "type": "status_led", "label": "Ready"},
            {"id": "fine_here", "type": "button", "label": "F"},
            {"id": "hidden_in_portrait", "type": "select"},
            {"id": "starved_everywhere", "type": "select"},
        ],
        [
            _landscape({
                "led": _box(0, 0, 40, 44),
                "fine_here": _pct_box(50, 0, 20, 20),
                "hidden_in_portrait": _box(0, 30, 40, 44),
                "starved_everywhere": _box(50, 30, 40, 44),
            }),
            {
                "id": "portrait", "orientation": "portrait", "primary": False,
                "inherits": "landscape",
                "placements": {
                    # Fine in landscape, starved here.
                    "led": _box(0, 0, 24, 44),
                    "fine_here": _pct_box(95, 0, 20, 20),
                },
                "hidden": ["hidden_in_portrait"],
            },
            # A dangling inherits collapses the variant to nothing. It carries
            # no boxes, so it must report nothing rather than everything.
            {
                "id": "broken", "orientation": "portrait", "primary": False,
                "inherits": "gone", "placements": {}, "hidden": [],
            },
        ],
    ),
])

# Containers nested three deep: a percentage of a percentage of a percentage,
# which is exactly the arithmetic that has to fold the same way on both sides.
CASES["nesting"] = _project([
    _page(
        "main",
        [
            {"id": "outer", "type": "group"},
            {"id": "middle", "type": "group", "parent": "outer"},
            {"id": "inner_led", "type": "status_led", "parent": "middle", "label": "Deep"},
            {"id": "inner_sel", "type": "select", "parent": "middle"},
            # A parent that does not exist, and one that is itself: both are
            # treated as no parent, because the page still has to draw.
            {"id": "orphan", "type": "status_led", "parent": "nowhere", "label": "O"},
            {"id": "selfish", "type": "status_led", "parent": "selfish", "label": "S"},
        ],
        [_landscape({
            "outer": _pct_box(0, 0, 50, 50),
            "middle": _pct_box(0, 0, 50, 50),
            "inner_led": _pct_box(0, 0, 20, 40),
            "inner_sel": _pct_box(30, 0, 40, 40),
            "orphan": _box(60, 0, 24, 44),
            "selfish": _box(70, 0, 24, 44),
        })],
    ),
])

# A container with no height, and one with no size at all, holding controls
# with a floor: a share of a 0px box has no answer, and the container's own
# finding names the fix, so the control's remedy leaves that axis out.
CASES["container_without_size"] = _project([
    _page(
        "main",
        [
            {"id": "flat", "type": "group"},
            {"id": "flat_led", "type": "status_led", "parent": "flat", "label": "Flat"},
            {"id": "dot", "type": "group"},
            {"id": "dot_led", "type": "status_led", "parent": "dot", "label": "Dot"},
        ],
        [_landscape({
            "flat": _pct_box(10, 10, 30, 0),
            "flat_led": _pct_box(0, 0, 1, 1),
            "dot": _pct_box(50, 50, 0, 0),
            "dot_led": _pct_box(0, 0, 50, 50),
        })],
    ),
])

# A master borrows no page's layout: its box is a percentage of the viewport,
# keyed by orientation, so it has no siblings and no container.
CASES["masters"] = _project(
    [_page("main", [], [_landscape({})])],
    masters=[
        {"id": "bar_led", "type": "status_led", "label": "Sys", "pages": "*",
         "placements": {"landscape": _box(0, 0, 24, 44),
                        "portrait": _box(0, 0, 40, 44)}},
        {"id": "bar_sel", "type": "select", "pages": ["main"],
         "placements": {"landscape": _box(10, 0, 60, 40)}},
        {"id": "bar_label", "type": "label", "text": "Room",
         "bindings": {"show": {"look": {"key": "device.acme.online",
                                        "states": {"true": {"label": "UP"}}}}},
         "placements": {"landscape": _pct_box(50, 0, 20, 8)}},
    ],
)

# A master box written zero wide or zero tall is drawn that size by the panel,
# which keeps a zero and reads only a missing side as the whole screen. A zero
# is a size, so both reviews measure it as one and say it cannot hold its dot.
CASES["masters_zero_sized"] = _project(
    [_page("main", [], [_landscape({})])],
    masters=[
        {"id": "zero_wide", "type": "status_led", "label": "Sys", "pages": "*",
         "placements": {"landscape": _pct_box(0, 0, 0, 10)}},
        {"id": "zero_tall", "type": "status_led", "label": "Sys", "pages": "*",
         "placements": {"landscape": _pct_box(10, 0, 10, 0)}},
    ],
)

# ...and a control laid where a zero-sized master sits is drawn over nothing:
# the master has no area for it to hide, so neither review says it is buried.
CASES["masters_zero_sized_under_a_control"] = _project(
    [_page("main",
           [{"id": "over_zero", "type": "button", "label": "Go"}],
           [_landscape({"over_zero": _pct_box(0, 0, 30, 20)})])],
    masters=[
        {"id": "flat_wide", "type": "button", "label": "Home", "pages": "*",
         "placements": {"landscape": _pct_box(0, 0, 0, 10)}},
        {"id": "flat_tall", "type": "button", "label": "Back", "pages": "*",
         "placements": {"landscape": _pct_box(5, 5, 10, 0)}},
    ],
)

# A box written with a negative width or height is kept as written (a load
# never changes it), and the panel draws nothing there: CSS refuses a negative
# size. Both reviews measure it as written and say it draws nothing, on a page
# control and on a master alike, so Validate reports what the load leaves.
CASES["negative_sizes"] = _project(
    [_page("main",
           [{"id": "gauge_negative_w", "type": "gauge"},
            {"id": "slider_negative_h", "type": "slider"}],
           [_landscape({"gauge_negative_w": _pct_box(0, 0, -20, 30),
                        "slider_negative_h": _pct_box(40, 40, 20, -10)})])],
    masters=[
        {"id": "led_negative_w", "type": "status_led", "label": "Sys", "pages": "*",
         "placements": {"landscape": _pct_box(80, 0, -5, 10)}},
    ],
)

# A crosspoint cell size of 0 is unset: the panel draws the cell that fits the
# box, at least 44px, exactly as it does with none written. So a two-by-two
# matrix written with one needs the same box as one written without, and a box
# between the two readings (a 0px cell needs 97x86) is too small for both.
_TWO_BY_TWO = {
    "sources": {"from": {"count": 2}},
    "destinations": {"from": {"count": 2, "route_key": "device.acme.output.*.input"}},
}
# Rows whose value or name is a number or a boolean: both sides name them as the
# panel writes them (1.0 is 1, true is true).
CASES["matrix_rows_not_text"] = _project([
    _page(
        "main",
        [{"id": "mtx_plain", "type": "matrix", "matrix_config": {
            "sources": [{"value": 1, "label": "PC"}],
            "destinations": [
                {"value": 1.0, "label_key": "device.sw.n"}, {"value": 1, "label": True}, {"value": 2.5, "label": False},
            ],
        }}],
        [_landscape({"mtx_plain": _pct_box(0, 0, 60, 90)})],
    ),
])

CASES["matrix_cell_size_zero"] = _project([
    _page(
        "main",
        [
            {"id": "mtx_cell_zero", "type": "matrix", "matrix_config": _TWO_BY_TWO,
             "style": {"cell_size": 0}},
            {"id": "mtx_cell_unset", "type": "matrix", "matrix_config": _TWO_BY_TWO},
        ],
        [_landscape({
            "mtx_cell_zero": _box(0, 0, 150, 130),
            "mtx_cell_unset": _box(0, 50, 150, 130),
        })],
    ),
])

# ...and the other half of that: a master has no sibling in any layout, but the
# controls on the pages it draws under are laid over the top of it. Masters are
# appended to the page surface FIRST, so a control on top of one hides it and
# takes the finger -- and a master nav bar is how somebody gets off a page.
#
# The measurements are the bench project this was found on: `master_home` is
# 203x63px at the origin, and the page's own video element starts 51px in.
CASES["master_buried"] = _project(
    [
        {
            **_page(
                "main",
                [
                    {"id": "vid_wide", "type": "image", "src": "assets://wall.png"},
                    {"id": "nav_clear", "type": "button", "label": "Go"},
                    # Clear of the landscape bar, on top of the portrait one.
                    {"id": "port_ctl", "type": "button", "label": "P"},
                ],
                [
                    _landscape({
                        "vid_wide": _box(3.984375, 0, 624, 160),
                        "nav_clear": _pct_box(20, 25, 20, 12),
                        "port_ctl": _pct_box(70, 20, 20, 12),
                    }),
                    {
                        "id": "portrait", "orientation": "portrait", "primary": False,
                        "inherits": "landscape", "hidden": [],
                        "placements": {"port_ctl": _pct_box(0, 92, 30, 8)},
                    },
                ],
            ),
        },
        # A container over the bar, with children inside it. The container is
        # what has to move, so it answers alone -- and the child that is inside
        # it but clear of the bar says nothing either way.
        _page(
            "nested",
            [
                {"id": "grp_over", "type": "group"},
                {"id": "nav_kid", "type": "button", "label": "K", "parent": "grp_over"},
                {"id": "off_kid", "type": "label", "text": "F", "parent": "grp_over"},
            ],
            [_landscape({
                "grp_over": _pct_box(0, 0, 20, 14),
                "nav_kid": _pct_box(50, 0, 50, 50),
                "off_kid": _pct_box(85, 60, 15, 40),
            })],
        ),
        # A control and a master that can never be on screen together.
        _page(
            "modes",
            [
                {"id": "mode_b_lbl", "type": "label", "text": "B",
                 **_when(key="var.mode", value="b")},
            ],
            [_landscape({"mode_b_lbl": _pct_box(60, 0, 20, 10)})],
        ),
        # A page that draws its own markup paints the masters OVER the frame, so
        # nothing on it can bury one. It is also the page whose controls are not
        # drawn at all, which is the only thing said about it.
        {
            **_page(
                "own_markup",
                [{"id": "hidden_ctl", "type": "button", "label": "X"}],
                [_landscape({"hidden_ctl": _pct_box(0, 0, 20, 10)})],
            ),
            "render_mode": "custom",
            "custom_file": "room/index.html",
        },
        _page("quiet_page", [], [_landscape({})]),
        # A sub-page is drawn in a Sub-page Container, which draws no master,
        # so a control laid where the bar sits on a page buries nothing.
        {
            **_page(
                "media_sub",
                [{"id": "sub_ctl", "type": "button", "label": "S"}],
                [_landscape({"sub_ctl": _pct_box(0, 0, 20, 12)})],
            ),
            "page_type": "subpage",
        },
        # A dialog and a sidebar open over a page that keeps its masters and
        # draw none in their own box, so a control at the same share of that
        # box as the bar holds of the screen buries nothing.
        {
            **_page(
                "confirm_dlg",
                [{"id": "dlg_ctl", "type": "button", "label": "D"}],
                [_landscape({"dlg_ctl": _pct_box(0, 0, 60, 30)})],
            ),
            "page_type": "overlay",
        },
        {
            **_page(
                "side_menu",
                [{"id": "side_ctl", "type": "button", "label": "M"}],
                [_landscape({"side_ctl": _pct_box(0, 0, 80, 10)})],
            ),
            "page_type": "sidebar",
        },
        # Under a master of a type the panel draws nothing for: nothing is buried.
        _page(
            "under_undrawn",
            [{"id": "over_undrawn", "type": "button", "label": "U"}],
            [_landscape({"over_undrawn": _pct_box(40, 40, 20, 20)})],
        ),
    ],
    masters=[
        {"id": "nav_bar", "type": "button", "label": "Home", "pages": "*",
         "placements": {"landscape": _box(0, 0, 203, 63),
                        "portrait": _pct_box(0, 90, 100, 10)}},
        # Listed on a page that has nothing on it: a master nobody is sitting on.
        {"id": "logo", "type": "image", "src": "assets://logo.png",
         "pages": ["quiet_page"],
         "placements": {"landscape": _pct_box(0, 0, 100, 100)}},
        # Drawn nowhere at all, over everything if it were.
        {"id": "ghost", "type": "status_led", "label": "G", "pages": "*", "hidden": True,
         "placements": {"landscape": _pct_box(0, 0, 100, 100)}},
        # A type the panel has no renderer for, over the whole of one page.
        {"id": "undrawn", "type": "hologram", "pages": ["under_undrawn"],
         "placements": {"landscape": _pct_box(0, 0, 100, 100)}},
        # Only ever on screen in one mode, and `mode_b_lbl` is the other one.
        {"id": "mode_a_bar", "type": "label", "text": "A", "pages": "*",
         **_when(key="var.mode", value="a"),
         "placements": {"landscape": _pct_box(60, 0, 20, 10)}},
    ],
)


# A floor larger than the box that holds it, which has no remedy expressed as a
# percentage of that box -- 100% of it is already too small. The container is
# what has to move, and which container depends on how far up the room is.
CASES["floor_bigger_than_the_container"] = _project([
    _page(
        "main",
        [
            # Two levels up: the fader needs 72x100, the group holding it can
            # only reach 144x200 inside ITS parent, so the fix is the outer one.
            {"id": "outer", "type": "group"},
            {"id": "mid", "type": "group", "parent": "outer"},
            {"id": "deep_fader", "type": "fader", "parent": "mid"},
            # item_height is rem: 100 is 1400px of row on an 800px page, so no
            # arrangement of anything can hold it.
            {"id": "tall_list", "type": "list", "item_height": 100},
            # A container so small that growing it to the whole page still
            # leaves the matrix short.
            {"id": "pinched_box", "type": "group"},
            {"id": "pinched_matrix", "type": "matrix", "parent": "pinched_box"},
        ],
        [_landscape({
            "outer": _pct_box(0, 0, 10, 10),
            "mid": _pct_box(0, 0, 50, 50),
            "deep_fader": _pct_box(0, 0, 50, 50),
            "tall_list": _pct_box(20, 0, 10, 10),
            "pinched_box": _pct_box(40, 0, 1, 1),
            "pinched_matrix": _pct_box(0, 0, 5, 5),
        })],
    ),
])

# A page with no layouts at all, which a hand-built or half-migrated project can
# reach. Nothing has a box, so geometry says nothing and bindings still answer.
CASES["no_layouts"] = _project([
    {
        "id": "bare", "name": "Bare",
        "elements": [
            {"id": "led", "type": "status_led", "label": "R"},
            {"id": "text_with_look", "type": "label",
             "bindings": {"show": {"look": {"key": "device.acme.online"}}}},
        ],
        "layouts": [],
    },
])


# The adversarial case, and the only one here that was not written to exercise a
# check. The cloud AI built this page live after being told what the guards were
# and asked to break them: roughly forty hostile shapes on one page, including
# several nobody thought to write a fixture for -- a floor whose remedy is over
# 100% of its container, a control with no floor at all sized to 6x4px, a box
# with a zero dimension, `style` measurements written in px on a control whose
# units are rem, and an element type that does not exist. Kept verbatim apart
# from the device id, which was a real product.
CASES["stress_test"] = _project([
    _page(
        "stress_test",
        [
            {"id": "led_a1", "type": "status_led", "label": "Sig"},
            {"id": "led_a2", "type": "status_led"},
            {"id": "led_a3", "type": "status_led", "label": "OK"},
            {
                "id": "led_a4",
                "type": "status_led",
                "bindings": {
                    "show": {
                        "value": {"source": "state", "key": "device.acme_amp.channel.01.name"},
                    },
                },
            },
            {"id": "led_a5", "type": "status_led", "label": "Fault"},
            {"id": "grp_tiny", "type": "group", "label": "Tiny Box"},
            {"id": "led_b1", "type": "status_led", "label": "In", "parent": "grp_tiny"},
            {
                "id": "led_b2",
                "type": "status_led",
                "label": "In2",
                "parent": "grp_tiny",
            },
            {
                "id": "ovf_child",
                "type": "button",
                "label": "Overflow",
                "parent": "grp_tiny",
            },
            {"id": "grp_strip", "type": "group", "label": "Ch Strip"},
            {
                "id": "fader_strip",
                "type": "fader",
                "min": -80,
                "max": 0,
                "step": 0.5,
                "orientation": "vertical",
                "parent": "grp_strip",
            },
            {
                "id": "meter_strip",
                "type": "level_meter",
                "min": -60,
                "max": 0,
                "parent": "grp_strip",
            },
            {
                "id": "sel_strip",
                "type": "select",
                "options": [
                    {"label": "Analog 1", "value": "a1"},
                    {"label": "Digital 1", "value": "d1"},
                ],
                "parent": "grp_strip",
            },
            {
                "id": "btn_strip",
                "type": "button",
                "label": "Mute",
                "parent": "grp_strip",
            },
            {"id": "keypad_d", "type": "keypad", "digits": 4},
            {
                "id": "matrix_d",
                "type": "matrix",
                "matrix_config": {
                    "inputs": [{"id": "1", "label": "In 1"}, {"id": "2", "label": "In 2"}],
                    "outputs": [{"id": "1", "label": "Out 1"}, {"id": "2", "label": "Out 2"}],
                },
                "matrix_style": "crosspoint",
            },
            {"id": "list_d", "type": "list", "list_style": "selectable"},
            {
                "id": "list_d2",
                "type": "list",
                "list_style": "selectable",
                "item_height": 20,
            },
            {
                "id": "slider_d",
                "type": "slider",
                "min": 0,
                "max": 100,
                "step": 1,
                "thumb_size": 20,
            },
            {"id": "txt_d", "type": "text_input", "placeholder": "name"},
            {
                "id": "fader_ok",
                "type": "fader",
                "min": -80,
                "max": 0,
                "step": 0.5,
                "orientation": "vertical",
            },
            {"id": "btn_tiny", "type": "button", "label": "X"},
            {"id": "btn_stack_a", "type": "button", "label": "Under"},
            {"id": "btn_stack_b", "type": "button", "label": "Over"},
            {"id": "btn_offpage", "type": "button", "label": "Gone"},
            {"id": "btn_negative", "type": "button", "label": "Neg"},
            {"id": "btn_zero_h", "type": "button", "label": "Flat"},
            {
                "id": "cam_tiny",
                "type": "camera_preset",
                "label": "P1",
                "preset_number": 1,
            },
            {
                "id": "nav_tiny",
                "type": "page_nav",
                "label": "Back",
                "target_page": "main",
            },
            {"id": "gauge_tiny", "type": "gauge", "min": 0, "max": 100},
            {"id": "clock_tiny", "type": "clock", "clock_mode": "time"},
            {
                "id": "lbl_bigfont",
                "type": "label",
                "text": "Heading",
                "style": {"font_size": 24, "padding": 8, "border_radius": 12},
            },
            {
                "id": "btn_bad_macro",
                "type": "button",
                "label": "Run",
                "bindings": {
                    "do": {
                        "press": [{"action": "macro", "macro": "macro_that_does_not_exist"}],
                    },
                },
            },
            {
                "id": "nav_bad_target",
                "type": "page_nav",
                "label": "Go",
                "target_page": "no_such_page",
            },
            {
                "id": "btn_bad_device",
                "type": "button",
                "label": "Dev",
                "bindings": {
                    "do": {
                        "press": [
                            {
                                "action": "device.command",
                                "device": "no_such_amp",
                                "command": "mute_on",
                                "params": {"channel": "01"},
                            },
                        ],
                    },
                },
            },
            {
                "id": "btn_bad_command",
                "type": "button",
                "label": "Cmd",
                "bindings": {
                    "do": {
                        "press": [
                            {
                                "action": "device.command",
                                "device": "acme_amp",
                                "command": "explode",
                                "params": {},
                            },
                        ],
                    },
                },
            },
            {
                "id": "lbl_bad_state",
                "type": "label",
                "text": "?",
                "bindings": {
                    "show": {
                        "value": {
                            "source": "state",
                            "key": "device.acme_amp.channel.99.not_a_thing",
                        },
                    },
                },
            },
            {
                "id": "sel_bad_valuemap",
                "type": "select",
                "options": [{"label": "A", "value": "a"}, {"label": "B", "value": "b"}],
                "bindings": {
                    "do": {
                        "change": [
                            {
                                "action": "value_map",
                                "map": {
                                    "x": {
                                        "action": "device.command",
                                        "device": "acme_amp",
                                        "command": "mute_on",
                                        "params": {"channel": "01"},
                                    },
                                    "y": {
                                        "action": "device.command",
                                        "device": "acme_amp",
                                        "command": "mute_off",
                                        "params": {"channel": "01"},
                                    },
                                },
                            },
                        ],
                    },
                },
            },
            {
                "id": "btn_press_as_object",
                "type": "button",
                "label": "ObjPress",
                "bindings": {
                    "do": {
                        "press": [
                            {
                                "action": "device.command",
                                "device": "acme_amp",
                                "command": "mute_on",
                                "params": {"channel": "01"},
                            },
                        ],
                    },
                },
            },
            {"id": "knob_x", "type": "knob", "label": "Knob"},
            {
                "id": "btn_value_only",
                "type": "button",
                "label": "Vol",
                "bindings": {
                    "show": {
                        "value": {
                            "source": "state",
                            "key": "device.acme_amp.channel.01.fader",
                            "format": "{value} dB",
                        },
                    },
                },
            },
            {
                "id": "lbl_look_only",
                "type": "label",
                "text": "Status",
                "bindings": {
                    "show": {
                        "look": {
                            "key": "device.acme_amp.channel.01.mute",
                            "default_state": "false",
                            "states": {"true": {"label": "MUTED"}, "false": {"label": "LIVE"}},
                        },
                    },
                },
            },
            {
                "id": "grp_value",
                "type": "group",
                "label": "Box",
                "bindings": {
                    "show": {"value": {"source": "state", "key": "device.acme_amp.uptime"}},
                },
            },
            {
                "id": "img_value",
                "type": "image",
                "src": "assets://logo.png",
                "bindings": {
                    "show": {"value": {"source": "state", "key": "device.acme_amp.model_id"}},
                },
            },
            {
                "id": "keypad_value",
                "type": "keypad",
                "digits": 4,
                "bindings": {"show": {"value": {"source": "state", "key": "var.code"}}},
            },
            {
                "id": "meter_look",
                "type": "level_meter",
                "min": -60,
                "max": 0,
                "bindings": {
                    "show": {
                        "look": {
                            "source": "state",
                            "key": "device.acme_amp.channel.01.limiting",
                            "map": {"true": "#FF9800", "false": "#4CAF50"},
                        },
                    },
                },
            },
            {
                "id": "matrix_value",
                "type": "matrix",
                "matrix_config": {
                    "inputs": [{"id": "1", "label": "In 1"}],
                    "outputs": [{"id": "1", "label": "Out 1"}],
                },
                "matrix_style": "crosspoint",
                "bindings": {"show": {"value": {"source": "state", "key": "var.route"}}},
            },
            {
                "id": "led_states_label",
                "type": "status_led",
                "label": "Load",
                "bindings": {
                    "show": {
                        "look": {
                            "source": "state",
                            "key": "device.acme_amp.channel.01.load_status",
                            "states": {
                                "Ok": {"label": "LOAD OK", "bg_color": "#4CAF50"},
                                "Short": {"label": "SHORT", "bg_color": "#F44336"},
                            },
                        },
                    },
                },
            },
            {
                "id": "list_default_h",
                "type": "list",
                "list_style": "selectable",
                "item_height": 44,
            },
            {
                "id": "slider_default_thumb",
                "type": "slider",
                "min": 0,
                "max": 100,
                "step": 1,
                "thumb_size": 44,
            },
        ],
        [_landscape({
            "led_a1": _pct_box(1, 1, 1.5, 1.5),
            "led_a2": _pct_box(3, 1, 1, 1),
            "led_a3": _pct_box(5, 1, 2.27, 2.5),
            "led_a4": _pct_box(8, 1, 1.6, 2.5),
            "led_a5": _pct_box(10, 1, 0.2, 0.2),
            "grp_tiny": _pct_box(14, 1, 10, 8),
            "led_b1": _pct_box(5, 10, 15, 25),
            "led_b2": _pct_box(25, 10, 22.66, 31.25),
            "ovf_child": _pct_box(80, 60, 60, 80),
            "grp_strip": _pct_box(26, 1, 4, 70),
            "fader_strip": _pct_box(5, 2, 90, 60),
            "meter_strip": _pct_box(5, 64, 20, 10),
            "sel_strip": _pct_box(5, 76, 80, 5),
            "btn_strip": _pct_box(5, 82, 95, 5),
            "keypad_d": _pct_box(31, 1, 3, 10),
            "matrix_d": _pct_box(35, 1, 8, 8),
            "list_d": _pct_box(44, 1, 1.5, 4),
            "list_d2": _pct_box(46, 1, 2.5, 6),
            "slider_d": _pct_box(49, 1, 3, 6),
            "txt_d": _pct_box(53, 1, 3, 5),
            "fader_ok": _pct_box(57, 1, 5.625, 12.5),
            "btn_tiny": _pct_box(64, 1, 1, 1),
            "btn_stack_a": _pct_box(66, 1, 6, 8),
            "btn_stack_b": _pct_box(66, 1, 6, 8),
            "btn_offpage": _pct_box(150, 120, 10, 10),
            "btn_negative": _pct_box(-20, -15, 10, 10),
            "btn_zero_h": _pct_box(75, 1, 20, 0),
            "cam_tiny": _pct_box(80, 1, 2, 2),
            "nav_tiny": _pct_box(83, 1, 1.5, 1.5),
            "gauge_tiny": _pct_box(86, 1, 0.5, 0.5),
            "clock_tiny": _pct_box(88, 1, 0.5, 0.5),
            "lbl_bigfont": _pct_box(90, 1, 8, 4),
            "btn_bad_macro": _pct_box(1, 46, 8, 8),
            "nav_bad_target": _pct_box(10, 46, 8, 8),
            "btn_bad_device": _pct_box(19, 46, 8, 8),
            "btn_bad_command": _pct_box(32, 46, 8, 8),
            "lbl_bad_state": _pct_box(41, 46, 8, 8),
            "sel_bad_valuemap": _pct_box(50, 46, 8, 8),
            "btn_press_as_object": _pct_box(1, 60, 8, 8),
            "knob_x": _pct_box(32, 60, 8, 8),
            "btn_value_only": _pct_box(1, 20, 8, 8),
            "lbl_look_only": _pct_box(10, 20, 8, 8),
            "grp_value": _pct_box(19, 20, 8, 8),
            "img_value": _pct_box(32, 20, 8, 8),
            "keypad_value": _pct_box(41, 20, 8, 28),
            "meter_look": _pct_box(50, 20, 8, 12),
            "matrix_value": _pct_box(59, 20, 22, 30),
            "led_states_label": _pct_box(86, 20, 8, 8),
            "list_default_h": _pct_box(10, 30, 10, 14),
            "slider_default_thumb": _pct_box(21, 30, 10, 14),
        })],
    ),
])


# Keypads: when one sends. With auto_send it sends at `digits` keys and after
# the delay with no key press, so two settings break it -- a phone layout (no
# Enter key) with auto_send off, and a delay under the 1500 ms default -- and
# five neighbours must stay quiet: the default delay, exactly the default, one
# digit (the first key is the whole entry), a numeric pad sent by its Enter key
# whatever the delay says, and a phone pad that does send.
CASES["keypads"] = _project([
    _page(
        "main",
        [
            {"id": "kp_short", "type": "keypad", "digits": 4,
             "auto_send": True, "auto_send_delay_ms": 200},
            {"id": "kp_zero", "type": "keypad",
             "auto_send": True, "auto_send_delay_ms": 0},
            {"id": "kp_phone_dead", "type": "keypad", "keypad_style": "phone"},
            {"id": "kp_default", "type": "keypad", "digits": 6, "auto_send": True},
            {"id": "kp_at_default", "type": "keypad",
             "auto_send": True, "auto_send_delay_ms": 1500},
            {"id": "kp_one_digit", "type": "keypad", "digits": 1,
             "auto_send": True, "auto_send_delay_ms": 200},
            {"id": "kp_enter", "type": "keypad", "auto_send_delay_ms": 200},
            {"id": "kp_phone_sends", "type": "keypad", "keypad_style": "phone",
             "auto_send": True},
        ],
        [_landscape({
            "kp_short": _pct_box(1, 1, 20, 40),
            "kp_zero": _pct_box(26, 1, 20, 40),
            "kp_phone_dead": _pct_box(51, 1, 20, 40),
            "kp_default": _pct_box(76, 1, 20, 40),
            "kp_at_default": _pct_box(1, 51, 20, 40),
            "kp_one_digit": _pct_box(26, 51, 20, 40),
            "kp_enter": _pct_box(51, 51, 20, 40),
            "kp_phone_sends": _pct_box(76, 51, 20, 40),
        })],
    ),
])


# A page that draws its own markup. Three shapes, and only two of them say
# anything: a page carrying controls it will not draw, a page set to custom that
# names no file (so it draws them after all), and the ordinary case -- a custom
# page with nothing else on it, which must stay silent on both sides.
CASES["custom_pages"] = _project([
    {
        **_page("kept", [
            {"id": "kept_btn", "type": "button", "label": "Power"},
            {"id": "kept_lbl", "type": "label", "text": "Room"},
        ], [_landscape({
            "kept_btn": _pct_box(1, 1, 20, 12),
            "kept_lbl": _pct_box(25, 1, 20, 12),
        })]),
        "render_mode": "custom",
        "custom_file": "room_map/index.html",
        # Every other finding about those two controls has to disappear, so one
        # of them is deliberately starved: if the page said nothing, this page
        # would still be reported for a control nobody will see.
    },
    {
        **_page("fileless", [
            {"id": "orphan_btn", "type": "button", "label": "Power"},
        ], [_landscape({"orphan_btn": _pct_box(1, 1, 20, 12)})]),
        "render_mode": "custom",
    },
    {
        **_page("clean", [], [_landscape({})]),
        "render_mode": "custom",
        "custom_file": "dashboard/index.html",
        "custom_config": {"room": "204"},
    },
])


# --- A page drawn smaller than the screen ----------------------------------
#
# A dialog and a sidebar draw in a box of their own, and a sub-page in the
# Sub-page Container showing it, so a control on one is a share of that box.
# Each flagged control here passes at the size of the screen.


def _typed(page: dict, page_type: str, **more) -> dict:
    return {**page, "page_type": page_type, **more}


def _framed_button(el_id: str) -> dict:
    return {"id": el_id, "type": "button", "label": "F"}


def _shows(box_id: str, page_id: str | None = None, **more) -> dict:
    return {"id": box_id, "type": "subpage_container", "default_page": page_id, **more}


CASES["framed_pages"] = {
    **_project(
        [
            {
                **_page(
                    "host",
                    [
                        _shows("box_half", "sub_half"),
                        # Keeps the screen's shape: 320x800 of box, 320x200 of sub-page.
                        _shows("box_fit", subpage_fit="contain"),
                        _shows("box_macro"),
                        _shows("box_hidden", "sub_hidden"),
                        _shows("box_turn", "sub_turn"),
                        {**_framed_button("go_fit"), "bindings": {"do": {"press": [
                            {"action": "ui.subpage", "container": "box_fit", "page": "sub_fit"},
                        ]}}},
                    ],
                    [
                        _landscape({
                            "box_half": _pct_box(0, 0, 50, 50),
                            "box_fit": _pct_box(50, 0, 25, 100),
                            "box_macro": _pct_box(75, 0, 25, 25),
                            "box_hidden": _pct_box(75, 25, 25, 25),
                            "box_turn": _pct_box(0, 50, 50, 50),
                            "go_fit": _pct_box(75, 50, 20, 20),
                        }, hidden=["box_hidden"]),
                        # Turned, only the one container is placed: 800x320.
                        _portrait({"box_turn": _pct_box(0, 0, 100, 25)}, primary=False),
                    ],
                ),
            },
            # Shown in box_half, 640x400.
            _typed(_page(
                "sub_half",
                [
                    _framed_button("sp_btn"),
                    _framed_button("sp_btn_ok"),
                    {"id": "sp_fader", "type": "fader"},
                    {"id": "grp_thin", "type": "group"},
                    {"id": "sp_fader_in", "type": "fader", "parent": "grp_thin"},
                    _shows("box_inner", "sub_nested"),
                ],
                [_landscape({
                    "sp_btn": _pct_box(0, 0, 10, 10),
                    "sp_btn_ok": _pct_box(15, 0, 20, 20),
                    "sp_fader": _pct_box(40, 0, 5, 50),
                    "grp_thin": _pct_box(50, 0, 5, 50),
                    "sp_fader_in": _pct_box(0, 0, 100, 100),
                    "box_inner": _pct_box(60, 50, 40, 50),
                })],
            ), "subpage"),
            # Shown in box_fit by a button, 320x200.
            _typed(_page(
                "sub_fit",
                [_framed_button("sf_btn"), _framed_button("sf_btn_ok")],
                [_landscape({"sf_btn": _pct_box(0, 0, 10, 10), "sf_btn_ok": _pct_box(20, 0, 40, 40)})],
            ), "subpage"),
            # Shown in box_macro by a macro step, 320x200.
            _typed(_page(
                "sub_macro",
                [_framed_button("sm_btn")],
                [_landscape({"sm_btn": _pct_box(0, 0, 15, 20)})],
            ), "subpage"),
            # Shown in box_inner, which sits on sub_half: 40% by 50% of 640x400.
            _typed(_page(
                "sub_nested",
                [_framed_button("sn_btn"), _framed_button("sn_btn_ok")],
                [_landscape({"sn_btn": _pct_box(0, 0, 20, 20), "sn_btn_ok": _pct_box(30, 0, 25, 30)})],
            ), "subpage"),
            # Shown in a master element's container, 320x200 of the screen.
            _typed(_page(
                "sub_master",
                [_framed_button("smst_btn")],
                [_landscape({"smst_btn": _pct_box(0, 0, 10, 20)})],
            ), "subpage"),
            # Shown nowhere, and shown only in a hidden container: the screen.
            _typed(_page(
                "sub_unshown",
                [_framed_button("su_btn")],
                [_landscape({"su_btn": _pct_box(0, 0, 10, 10)})],
            ), "subpage"),
            _typed(_page(
                "sub_hidden",
                [_framed_button("sh_btn")],
                [_landscape({"sh_btn": _pct_box(0, 0, 10, 10)})],
            ), "subpage"),
            # 640x400 one way round and 800x320 the other.
            _typed(_page(
                "sub_turn",
                [_framed_button("st_btn")],
                [
                    _landscape({"st_btn": _pct_box(0, 0, 10, 15)}),
                    _portrait({"st_btn": _pct_box(0, 0, 10, 10)}, primary=False),
                ],
            ), "subpage"),
            # Each shows the other and nothing else shows either: neither is
            # measured inside itself, and the walk ends.
            _typed(_page(
                "sub_loop_a",
                [_framed_button("la_btn"), _shows("loop_box_b", "sub_loop_b")],
                [_landscape({"la_btn": _pct_box(0, 0, 20, 20), "loop_box_b": _pct_box(50, 50, 50, 50)})],
            ), "subpage"),
            _typed(_page(
                "sub_loop_b",
                [_framed_button("lb_btn"), _shows("loop_box_a", "sub_loop_a")],
                [_landscape({"lb_btn": _pct_box(0, 0, 20, 20), "loop_box_a": _pct_box(50, 50, 50, 50)})],
            ), "subpage"),
            # A dialog at its type's size, 400x300, and one that sets its own.
            _typed(_page(
                "dlg",
                [_framed_button("dlg_btn"), _framed_button("dlg_btn_ok")],
                [_landscape({"dlg_btn": _pct_box(0, 0, 10, 10), "dlg_btn_ok": _pct_box(20, 0, 20, 20)})],
            ), "overlay"),
            _typed(_page(
                "dlg_wide",
                [_framed_button("dw_btn")],
                [_landscape({"dw_btn": _pct_box(0, 0, 10, 10)})],
            ), "overlay", overlay={"width": 50, "height": 50}),
            # A sidebar: a quarter of the screen wide and all of it tall.
            _typed(_page(
                "side",
                [_framed_button("side_btn"), _framed_button("side_btn_ok")],
                [_landscape({"side_btn": _pct_box(0, 0, 20, 5), "side_btn_ok": _pct_box(0, 10, 50, 10)})],
            ), "sidebar"),
        ],
        masters=[
            {**_shows("m_box", "sub_master"), "pages": ["host"],
             "placements": {"landscape": _pct_box(75, 75, 25, 25)}},
        ],
    ),
    "macros": [
        {"id": "show_macro", "name": "Show", "steps": [
            {"action": "state.set", "key": "var.x", "value": 1, "then_steps": [
                {"action": "ui.subpage", "container": "box_macro", "page": "sub_macro"},
            ]},
        ]},
    ],
}


def _python_findings(project: ProjectConfig, theme_defaults: dict[str, dict]) -> list[dict]:
    findings: list[dict] = []
    masters = project.ui.master_elements or []
    theme = theme_defaults.get("slider")
    frames = PageFrames(project.ui, project.macros, lambda _page: theme_defaults)
    for page in project.ui.pages:
        for finding in review_page(page, theme=theme, masters=masters, frame=frames.of(page))[0]:
            findings.append({
                "element_id": finding.element_id,
                "kind": finding.kind,
                "message": finding.message,
            })
    for master in project.ui.master_elements or []:
        for finding in review_master_element(master, theme):
            findings.append({
                "element_id": finding.element_id,
                "kind": finding.kind,
                "message": finding.message,
            })
    return findings


def _toolchain_reason() -> str | None:
    if shutil.which("node") is None:
        return "node not installed"
    if not ESBUILD_DIR.is_dir():
        return "esbuild not installed (run `npm ci` in openavc/web/programmer)"
    if not HARNESS.is_file():
        return "ui review parity harness missing"
    if not REVIEW.is_file():
        return "pageReview.ts missing"
    return None


@pytest.fixture(scope="module")
def verdicts(tmp_path_factory) -> dict[str, tuple[list[dict], list[dict]]]:
    """Both sides' findings, keyed by case, from the SAME bytes.

    The projects go through the Pydantic models first and the harness is fed the
    dump rather than the literal above -- so a default the loader fills in, or a
    normalisation it applies, reaches both sides identically. Comparing a model
    against a hand-written dict would test the loader, not the reviewers.
    """
    reason = _toolchain_reason()
    if reason:
        gates.skip_or_fail(gates.NODE, reason)

    projects = {name: ProjectConfig.model_validate(raw) for name, raw in CASES.items()}
    dumps = {name: project.model_dump(mode="json") for name, project in projects.items()}

    cases_file = tmp_path_factory.mktemp("ui-review-parity") / "cases.json"
    cases_file.write_text(json.dumps({"projects": dumps, "themes": THEMES}), encoding="utf-8")

    proc = subprocess.run(
        ["node", str(HARNESS), str(REVIEW), str(cases_file)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(OPENAVC_ROOT),
        env={**os.environ, "NODE_PATH": str(NODE_MODULES)},
        timeout=180,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"ui review parity harness crashed (rc={proc.returncode}):\n{proc.stderr}"
        )
    try:
        builder = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise AssertionError(
            f"could not parse harness output:\n{proc.stdout}\n---\n{proc.stderr}"
        ) from exc

    return {
        name: (_python_findings(projects[name], THEMES.get(name, {})), builder[name])
        for name in CASES
    }


@pytest.mark.parametrize("case", sorted(CASES))
def test_both_surfaces_say_exactly_the_same_thing(case, verdicts) -> None:
    """Same findings, same order, same sentences, down to the byte."""
    python_side, builder_side = verdicts[case]
    assert builder_side == python_side


def test_the_theme_cases_measure_the_theme(verdicts) -> None:
    """Each says a number only its theme gives, so neither side can pass by
    leaving the theme out."""
    thumbs = {f["element_id"] for f in verdicts["slider_thumb_from_theme"][0] if "70px" in f["message"]}
    assert {"sld_default", "sld_master"} <= thumbs
    bordered = [f["message"] for f in verdicts["container_border_from_theme"][0]]
    assert any("Measured at 172x72px" in message for message in bordered), bordered


def test_the_corpus_actually_exercises_every_check(verdicts) -> None:
    """A parity test over a corpus that trips nothing passes for free.

    This is the assertion that keeps the one above honest: if a future edit
    stops a whole check firing on both sides at once, every case still matches
    and the suite stays green. Naming the kinds is what catches that.
    """
    kinds = {
        finding["kind"]
        for python_side, _ in verdicts.values()
        for finding in python_side
    }
    assert kinds == {
        "too_small_for_contents",
        "small_touch_target",
        "outside_its_container",
        "overlap",
        "no_placement",
        "binding_not_rendered",
        "binding_without_key",
        "binding_not_dispatched",
        "event_not_sent",
        "property_not_rendered",
        "nothing_to_draw",
        "keypad_never_sends",
        "keypad_sends_early",
        "unknown_element_type",
        "style_too_large",
        "too_small_to_draw",
        "matrix_not_configured",
        "matrix_config_unread",
        "matrix_no_route_feedback",
        "matrix_default_size",
        "matrix_duplicate_values",
        "matrix_lock_unbacked",
        "custom_page_elements_not_drawn",
        "custom_page_without_a_file",
        "covers_master",
        "unknown_icon",
        "brightness_bar_off",
    }


def test_a_live_name_is_judged_by_where_it_is_drawn(verdicts) -> None:
    python_side, _ = verdicts["live_names"]
    assert {(one["element_id"], one["kind"]) for one in python_side} == {
        ("named_clock", "binding_not_rendered"), ("named_nothing", "binding_without_key"),
        ("named_covered", "binding_not_rendered"), ("named_led", "too_small_for_contents"),
    }


def test_the_corpus_also_produces_silence(verdicts) -> None:
    """Half of a checker's value is what it does NOT say.

    Parity on a corpus where everything is flagged would be satisfied by two
    implementations that flag everything. These are the elements that must come
    back clean on both sides: a control with no floor to breach, a container
    holding its own child, boxes under different parents, an element flush with
    the edge, a pair grazing by a fraction of a pixel, and a binding the
    renderer really does read.
    """
    flagged = {
        finding["element_id"]
        for python_side, _ in verdicts.values()
        for finding in python_side
    }
    for quiet in (
        "btn", "lbl", "img", "dial",          # no fixed internals at all
        "led_bare",                            # 20px of dot fits in 28px
        "flush",                               # ends exactly on the edge
        "graze",                               # overlaps by a thousandth of a percent
        "left_kid", "right_kid",               # different containers
        "list_ok", "visible_only",             # bindings the renderer reads
        "nav_ok", "map_ok",                    # actions the runtime dispatches
        "emit_ok",                             # an event a project may send
        "hold_only",                           # a press that holds only a long press action
        "plugin_ok",                           # a real type both authoring surfaces omit
        "btn_with_state_labels",               # a button DOES draw state text
        "tab_audio", "tab_video",              # a tab strip: same key, different values
        "cold", "hot",                         # two bounds with no room between them
        "modes_ab", "modes_cd",                # every branch contradicts every branch
        "on_when", "off_when",                 # truthy against falsy
        "roomy", "pill",                       # rem measurements a big box can hold
        "gauge_just",                          # exactly on the degenerate threshold
        "lbl_right",                           # a label's static content IS `text`
        "mtx_ok",                              # a matrix spelled the way it works
        "mtx_written_ok",                      # ...and the same, written out entry by entry
        "mtx_tiles_ok",                        # a tile wall whose locks are real variables
        "lbl_bound",                           # show.value supplies the text
        "lbl_look_states", "lbl_look_binary",  # ...and so does show.look's state text
        "lbl_look_half_words", "led_binary_colours",  # on/off words a label draws; an LED's colours
        "img_look_ok",                         # an image draws a picture per state
        "nav_tab_ok",                          # a page nav lights, and draws state words and icons
        "grp_look_ok",                         # a container draws a colour and picture per state
        "lbl_macro",                           # a macro-progress label needs no state key
        "custom_ok",                           # a custom control that names its page
        "web_ok", "web_bound",                 # a Web Page with an address, written or bound
        "kp_default", "kp_at_default",         # a keypad that waits the default
        "kp_one_digit",                        # ...or has no second key to wait for
        "kp_enter", "kp_phone_sends",          # an Enter key, or auto_send on a phone pad
        "clean",                               # a custom page with nothing left on it
        "kept_btn", "kept_lbl", "orphan_btn",  # controls a custom page answers FOR
        "nav_clear",                           # beside a master, not on it
        "over_zero",                           # on a master with no area to hide
        "nav_kid", "off_kid",                  # inside a container that answers for them
        "mode_b_lbl",                          # never on screen with the master it covers
        "hidden_ctl",                          # a custom page paints its masters on top
        "sub_ctl",                             # on a sub-page, where no master draws
        "dlg_ctl", "side_ctl",                 # in a dialog and a sidebar, where none draws either
        "over_undrawn",                        # over a master the panel draws nothing for
        "p_btn_ok", "p_wall_ok",               # sized for the shape they are drawn in
        "p_led",                               # 44px of height a portrait screen has
        "icon_sprite", "icon_old_name",        # icons the panel draws, by new and old name
        "icon_uploaded", "icon_empty",         # a picture of the author's own, and no icon
        "icon_none", "icon_style_wins",        # none at all, and a good style icon over its own
        "sp_btn_ok", "sf_btn_ok", "sn_btn_ok",  # large enough in the container showing them
        "su_btn", "sh_btn",                    # a sub-page nothing draws: the screen
        "la_btn", "lb_btn",                    # two sub-pages that only show each other
        "dlg_btn_ok", "side_btn_ok",           # large enough in a dialog and a sidebar
        "go_fit",                              # a Show Sub-page action the runtime dispatches
        "named_ok", "named_lbl_ok",            # a live name on a button, and as all of a label's words
        "cp_dimmed", "cp_plain",               # a brightness bar on its dimmer, and a picker with neither
    ):
        assert quiet not in flagged, f"{quiet} should not have been flagged"


def test_a_portrait_arrangement_is_measured_against_portrait_glass(verdicts) -> None:
    """The two guards above cannot see this one go, so it says so itself.

    Neither of them would notice the portrait case being deleted: it trips no
    kind the rest of the corpus does not already trip, and an element that stops
    being flagged only ever makes the silence list longer. That matters more
    here than anywhere else in this file, because the defect this pins failed
    toward ACCEPTING -- a portrait page measured against 1280x800 came back
    clean on every surface at once, so there was nothing red to go green and
    this case is the whole of the evidence.

    Both halves are named. The reference box: 5% of an 800px width is 40px and
    under the finger rule, where the same 5% of 1280 is 64px and passes. And the
    tile wall's shape: eight destinations are 2x4 here rather than 4x2, so the
    floor is 262x398 instead of 514x203 and a 400x256px box is under it -- the
    same box that clears the landscape floor comfortably.
    """
    python_side, builder_side = verdicts["portrait"]
    assert builder_side == python_side  # said again here so a drift names portrait

    by_id = {f["element_id"]: f for f in python_side}
    assert set(by_id) == {"p_narrow", "p_wall"}

    assert by_id["p_narrow"]["kind"] == "small_touch_target"
    assert by_id["p_narrow"]["message"] == (
        "p_narrow (button) is about 40x128px, roughly 6.8x21.8mm on a 10-inch panel "
        "-- under the 9mm comfortable touch minimum on width (53px)."
    )

    assert by_id["p_wall"]["kind"] == "too_small_for_contents"
    assert by_id["p_wall"]["message"] == (
        "p_wall (matrix) is 400x256px at the 800x1280 reference, too small for what "
        "it draws: 256px tall, needs 398px (matrix-tile is 91px). Give it h at least "
        "31.09% of the page."
    )


def test_a_page_is_measured_in_the_box_it_is_drawn_in(verdicts) -> None:
    """Named here because the guards above cannot see this case go: every kind
    it trips is tripped elsewhere, and a control that stops being flagged only
    lengthens the silence. The defect it pins failed toward ACCEPTING: a
    control on a sub-page, a dialog or a sidebar was measured against the
    whole screen, so one too small to press there came back clean.

    Every flagged control here passes at 1280x800. The sub-pages are measured
    in the smallest container showing them: named by its default, by a
    control's action, by a macro step inside a branch, on another sub-page,
    and on a master element; one that keeps the screen's shape is measured at
    the shape, and one turned is measured in the turned host's box.
    """
    python_side, builder_side = verdicts["framed_pages"]
    assert builder_side == python_side

    said = {(f["element_id"], f["kind"]): f["message"] for f in python_side}
    in_half = (
        " Measured at 640x400px, as Sub-page Container 'box_half' draws this "
        "sub-page (the smallest box that shows it)."
    )
    assert said == {
        ("sp_btn", "small_touch_target"): (
            "sp_btn (button) is about 64x40px, roughly 10.9x6.8mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on height (53px)." + in_half
        ),
        ("sp_fader", "too_small_for_contents"): (
            "sp_fader (fader) is 32x200px at the 1280x800 reference, too small for what "
            "it draws: 32px wide, needs 88px (fader-handle is 44px, fader-scale is 42px). "
            "Give it w at least 13.75% of the page." + in_half
        ),
        ("sp_fader", "small_touch_target"): (
            "sp_fader (fader) is about 32x200px, roughly 5.5x34.1mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width (53px)." + in_half
        ),
        ("sp_fader_in", "too_small_for_contents"): (
            "sp_fader_in (fader) is 32x200px at the 1280x800 reference, too small for "
            "what it draws: 32px wide, needs 88px (fader-handle is 44px, fader-scale is "
            "42px). 'grp_thin' is 32px wide, too small to hold it at any width: give "
            "'grp_thin' w at least 13.75% of the page." + in_half
        ),
        ("sp_fader_in", "small_touch_target"): (
            "sp_fader_in (fader) is about 32x200px, roughly 5.5x34.1mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width (53px)." + in_half
        ),
        ("sf_btn", "small_touch_target"): (
            "sf_btn (button) is about 32x20px, roughly 5.5x3.4mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width and height (53px). "
            "Measured at 320x200px, as Sub-page Container 'box_fit' draws this "
            "sub-page (the smallest box that shows it)."
        ),
        ("sm_btn", "small_touch_target"): (
            "sm_btn (button) is about 48x40px, roughly 8.2x6.8mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width and height (53px). "
            "Measured at 320x200px, as Sub-page Container 'box_macro' draws this "
            "sub-page (the smallest box that shows it)."
        ),
        ("sn_btn", "small_touch_target"): (
            "sn_btn (button) is about 51x40px, roughly 8.7x6.8mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width and height (53px). "
            "Measured at 256x200px, as Sub-page Container 'box_inner' draws this "
            "sub-page (the smallest box that shows it)."
        ),
        ("smst_btn", "small_touch_target"): (
            "smst_btn (button) is about 32x40px, roughly 5.5x6.8mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width and height (53px). "
            "Measured at 320x200px, as Sub-page Container 'm_box' draws this "
            "sub-page (the smallest box that shows it)."
        ),
        ("st_btn", "small_touch_target"): (
            "st_btn (button) is about 80x32px, roughly 13.6x5.5mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on height (53px) in the "
            "'portrait' arrangement. Measured at 800x320px, as Sub-page Container "
            "'box_turn' draws this sub-page (the smallest box that shows it)."
        ),
        ("dlg_btn", "small_touch_target"): (
            "dlg_btn (button) is about 40x30px, roughly 6.8x5.1mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on width and height (53px). "
            "Measured at 400x300px, the box this dialog draws in."
        ),
        ("dw_btn", "small_touch_target"): (
            "dw_btn (button) is about 64x40px, roughly 10.9x6.8mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on height (53px). "
            "Measured at 640x400px, the box this dialog draws in."
        ),
        ("side_btn", "small_touch_target"): (
            "side_btn (button) is about 64x40px, roughly 10.9x6.8mm on a 10-inch panel "
            "-- under the 9mm comfortable touch minimum on height (53px). "
            "Measured at 320x800px, the box this sidebar draws in."
        ),
    }


def test_a_master_written_zero_wide_or_tall_is_measured_at_zero(verdicts) -> None:
    """Named here too, because the guards above cannot see this case go.

    Its kind is tripped elsewhere in the corpus, and a master that stops being
    flagged only lengthens the silence. The defect it pins failed toward saying
    NOTHING: one side read the zero as a missing side, measured the master as
    the whole screen, and found it roomy.
    """
    python_side, builder_side = verdicts["masters_zero_sized"]
    assert builder_side == python_side  # said again here so a drift names this case

    assert [(f["element_id"], f["kind"], f["message"]) for f in python_side] == [
        ("zero_wide", "too_small_for_contents",
         "zero_wide (status_led) is 0x80px at the 1280x800 reference, too small for "
         "what it draws: 0px wide, needs 29px (led-dot is 20px). Give it w at least "
         "2.27% of the page in the landscape arrangement."),
        ("zero_tall", "too_small_for_contents",
         "zero_tall (status_led) is 128x0px at the 1280x800 reference, too small for "
         "what it draws: 0px tall, needs 20px (led-dot is 20px). Give it h at least "
         "2.5% of the page in the landscape arrangement."),
    ]


def test_a_control_in_a_container_with_no_size_leaves_that_axis_to_the_container(verdicts) -> None:
    """A share of a 0px box has no answer: the review once divided by it, and the
    AI's write failed on the error; the Builder said no placement fits on a page
    it then said was tall enough. The container's own finding names the fix."""
    python_side, builder_side = verdicts["container_without_size"]
    assert builder_side == python_side  # said again here so a drift names this case

    said = {f["element_id"]: f["message"] for f in python_side if f["kind"] == "too_small_for_contents"}
    assert said == {
        "flat_led": (
            "flat_led (status_led) is 4x0px at the 1280x800 reference, too small for what it "
            "draws: 4px wide, needs 29px (led-dot is 20px); 0px tall, needs 20px (led-dot is "
            "20px). Give it w at least 7.55% of its container 'flat'."
        ),
        "dot_led": (
            "dot_led (status_led) is 0x0px at the 1280x800 reference, too small for what it "
            "draws: 0px wide, needs 29px (led-dot is 20px); 0px tall, needs 20px (led-dot is "
            "20px)."
        ),
    }
    drawn_nothing = {f["element_id"] for f in python_side if f["kind"] == "too_small_to_draw"}
    assert {"flat", "dot"} <= drawn_nothing


def test_a_negative_width_or_height_is_reported_not_measured_away(verdicts) -> None:
    """Named here too: a negative size is left as written at load, so the
    review is where it is said, and a review that dropped such a box would go
    quiet about a control the panel does not draw."""
    python_side, builder_side = verdicts["negative_sizes"]
    assert builder_side == python_side  # said again here so a drift names this case

    found = {(f["element_id"], f["kind"]) for f in python_side}
    assert ("gauge_negative_w", "too_small_to_draw") in found
    assert ("slider_negative_h", "too_small_for_contents") in found
    assert ("led_negative_w", "too_small_for_contents") in found


def test_a_crosspoint_cell_size_of_zero_is_measured_as_unset(verdicts) -> None:
    """Named here too: the defect failed toward saying NOTHING. One side read
    the 0 as a 0px cell, wanted a 97x86 box for a two-by-two matrix the panel
    draws at 185x174, and found 150x130 roomy."""
    python_side, builder_side = verdicts["matrix_cell_size_zero"]
    assert builder_side == python_side  # said again here so a drift names this case

    def sentence(element_id: str) -> str:
        return (
            f"{element_id} (matrix) is 150x130px at the 1280x800 reference, too small for "
            "what it draws: 150px wide, needs 185px (matrix-cell is 44px); 130px tall, "
            "needs 174px (matrix-cell is 44px). Give it w at least 14.45% and h at least "
            "21.75% of the page."
        )

    assert [(f["element_id"], f["kind"], f["message"]) for f in python_side] == [
        ("mtx_cell_zero", "too_small_for_contents", sentence("mtx_cell_zero")),
        ("mtx_cell_unset", "too_small_for_contents", sentence("mtx_cell_unset")),
    ]


def test_a_zero_dimension_is_degenerate_not_uncomfortable(verdicts) -> None:
    """A 256x0px button is not a control someone will struggle to hit.

    It used to be reported only as "roughly 43.6x0.0mm on a 10-inch panel --
    under the 9mm comfortable touch minimum on height", which invites making it
    a little bigger when the thing is not on screen at all.
    """
    python_side, _ = verdicts["stress_test"]
    kinds = [f["kind"] for f in python_side if f["element_id"] == "btn_zero_h"]
    assert kinds == ["too_small_to_draw"]


def test_one_box_over_many_is_one_finding(verdicts) -> None:
    """The check most able to drown out every other one.

    Overlap is the only O(n^2) finding here, so a single oversized box used to
    answer once per neighbour -- 23 warnings out of 56 on the page this corpus
    came from, which pushed the sizing failure that caused all of them out of
    reading range. It answers once now, names the worst offender rather than
    whichever id sorts first, and counts what it does not list.
    """
    python_side, _ = verdicts["overlap_noise"]
    overlaps = [f for f in python_side if f["kind"] == "overlap"]
    collapsed = [f for f in overlaps if f["element_id"] == "huge"]
    assert len(collapsed) == 1, "one box over five should answer once"
    assert "overlaps 5 elements" in collapsed[0]["message"]
    assert "and 2 more" in collapsed[0]["message"], "the rest are counted, not dropped"
    # And a lone collision keeps the pairwise sentence, with its arithmetic.
    lone = [f for f in overlaps if f["element_id"] == "gated"]
    assert len(lone) == 1
    assert "% of the smaller one) inside the page." in lone[0]["message"]
    # A box that is BOTH out of its container and on top of a neighbour answers
    # for both. Pulling it back inside does not move it off the neighbour, so
    # calling the collision a consequence of the overflow would hide a real one.
    assert any(f["element_id"] == "runaway" for f in overlaps)
    assert any(
        f["kind"] == "outside_its_container" and f["element_id"] == "runaway"
        for f in python_side
    )


def test_a_buried_master_is_named_on_the_control_that_buried_it(verdicts) -> None:
    """The check nobody had: a master is not in the page's element list.

    It was found on a real panel -- a nav bar under a video element, with both
    reviews silent -- and the thing that has to survive is not the number but
    which element gets told. The master has no page to be warned on, and the
    control is what moved.
    """
    python_side, _ = verdicts["master_buried"]
    buried = [f for f in python_side if f["kind"] == "covers_master"]
    assert [f["element_id"] for f in buried] == ["vid_wide", "port_ctl", "grp_over"]

    # The bench measurements, in the pixels somebody can hold a ruler to, and
    # named against the master rather than against "the smaller one".
    assert buried[0]["message"] == (
        "vid_wide (image) is drawn over the master element nav_bar (button), which "
        "draws on every page and sits behind a page's own controls. Move vid_wide off "
        "it, or stop nav_bar drawing on main. vid_wide covers 152x63px of nav_bar, "
        "75% of it."
    )
    # A master carries a box per orientation, so the portrait bar is a different
    # box in a different place -- and the arrangement it happens in is named.
    #
    # These pixels are measured against PORTRAIT glass, which is the portrait-page fix
    # visible in an assertion that predates it: the same 30% x 8% overlap read
    # 384x64px while every arrangement was measured against 1280x800, and reads
    # 240x102px now that a portrait one is measured against 800x1280. The share
    # is unchanged at 24% because that is a ratio of percentages and never
    # depended on the reference at all.
    assert buried[1]["message"].endswith(
        "port_ctl covers 240x102px of nav_bar, 24% of it in the 'portrait' arrangement."
    )
    # Nesting folded down: the container's own box is a percentage of the page,
    # and it covers the bar outright.
    assert "grp_over covers 203x63px of nav_bar, 100% of it." in buried[2]["message"]


def test_an_unknown_type_answers_once_about_the_type(verdicts) -> None:
    """And says nothing about its bindings.

    ``unknown_kind`` carries a ``show.look`` as well as a type the panel cannot
    draw. Warning that the slot is unread would be answering for a renderer that
    does not exist, and the fix for both is the same one edit.
    """
    findings = [
        finding
        for python_side, _ in verdicts.values()
        for finding in python_side
        if finding["element_id"] == "unknown_kind"
    ]
    assert [f["kind"] for f in findings] == ["unknown_element_type"]
    # The whole set is in the message, because this is where an author learns it.
    assert "plugin" in findings[0]["message"]


def test_a_repeated_id_is_reviewed_once_as_its_first_copy(verdicts) -> None:
    """Its container's overhang, said once, and nothing of the later copy's type."""
    python_side, _ = verdicts["repeated_id"]
    assert [f["kind"] for f in python_side if f["element_id"] == "twin"] == ["outside_its_container"]


def test_a_state_picture_is_warned_only_where_nothing_draws_it(verdicts) -> None:
    """The picture check shares its kind with the text and icon checks, so the
    kinds list above cannot see it go. An image draws a picture per state and
    says nothing; a label stores one unseen and is told so; an image given
    state words is told an image takes colour and a picture, not text.
    """
    by_element: dict[str, list[str]] = {}
    for python_side, _ in verdicts.values():
        for finding in python_side:
            by_element.setdefault(finding["element_id"], []).append(finding["message"])
    assert "img_look_ok" not in by_element
    assert any(
        "a page_nav takes only color, text and an icon" in m
        for m in by_element["nav_tab_picture"]
    )
    assert any(
        "a group takes only color and a picture" in m
        for m in by_element["grp_look_label"]
    )
    assert any("picture (button_image)" in m for m in by_element["lbl_look_picture"])
    assert any(
        "an image takes only color and a picture" in m and "label element" in m
        for m in by_element["img_look_label"]
    )


def test_words_in_either_form_of_a_look_are_warned_where_nothing_draws_them(verdicts) -> None:
    """A look keeps per-state words in its ``states`` map or in its on/off form,
    beside a half (``label_active``) or inside one (``style_inactive.label``).
    A status LED draws neither, and is told so for each state that sets them,
    in either form. The kinds list above cannot see this go either.
    """
    python_side, _ = verdicts["binding_reach"]
    said = {
        finding["element_id"]: finding["message"]
        for finding in python_side
        if finding["kind"] == "binding_not_rendered"
    }
    assert "show.look.states sets a label for on" in said["led_with_state_labels"]
    assert "show.look sets a label for active, inactive" in said["led_with_binary_labels"]
