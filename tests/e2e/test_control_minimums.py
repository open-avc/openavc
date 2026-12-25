"""The recorded per-control minimums must still be true, and still be tight.

``openavc/ui/control_minimums.py`` says how small each control can be drawn.
Those numbers were measured rather than derived, which means nothing about the
source code keeps them honest -- edit a padding value in ``panel-elements.css``
and they are quietly wrong, with no test anywhere going red. That is exactly
how the table this replaced came to contain numbers that were never true.

So this renders every control at its recorded minimum, in a real browser, with
the real ``panel.js`` and the real stylesheets, and checks two things:

  fits    at the recorded size, every fixed internal still holds its size and
          stays inside the box. If this fails the minimum is too small and the
          control is being drawn broken.
  tight   at one pixel less, on each axis, something fails. If this fails the
          minimum is too big -- which sounds harmless and is not: an inflated
          floor makes the Builder and the AI reject layouts that would have
          rendered perfectly well, and there is no signal anywhere that the
          number drifted.

A real browser is required. jsdom cannot answer this at all: it has no layout
engine, so every box measures zero and every assertion below passes vacuously.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from openavc.ui.control_minimums import TYPES_WITH_MINIMUMS, minimum_box
from tests.e2e._panel_modules import panel_script_tag, serve_panel_scripts

# Skip-gate only: the browser itself comes from pytest-playwright's session
# fixtures, never from a second sync_playwright() of our own.
pytest.importorskip("playwright.sync_api")

OPENAVC_ROOT = Path(__file__).resolve().parents[2]
PANEL_DIR = OPENAVC_ROOT / "openavc" / "web" / "panel"

REF_W, REF_H = 1280, 800

# A representative element per type. Deliberately minimal: this measures the
# control's own fixed parts, not how long a caption someone typed.
def _grid(sources: int, destinations: int, **config) -> dict:
    """A matrix of a given size, in the form the panel is handed.

    The panel reads two resolved lists -- the server expands them (matrix plan
    D6) -- so a fixture that hands it a count draws an empty box, and a floor
    measured against an empty box is a floor for nothing.
    """
    return {"matrix_config": {
        "sources": [{"value": i, "label": f"In {i}"} for i in range(1, sources + 1)],
        "destinations": [{"value": i, "label": f"Out {i}"}
                         for i in range(1, destinations + 1)],
        **config,
    }}


SPECIMENS: dict[str, dict] = {
    "status_led": {"label": "On"},
    "fader": {"label": "Ch", "min": -80, "max": 10},
    "slider": {"label": "Vol", "min": 0, "max": 100},
    "keypad": {"label": "PIN"},
    # A matrix is two lists, and its floor is a function of how long they are
    # (project format 0.10.0). The counts that used to be here were the pair
    # renderMatrix reads; the pair before THOSE were ignored, so the "2x2"
    # specimen was silently a 4x4 and the floor it recorded belonged to a grid
    # nobody meant to measure. _grid() is now the only place that shape is
    # spelled, so it cannot go wrong in one table and not the other.
    "matrix": {"label": "Route", **_grid(4, 4)},
    "list": {"label": "Presets", "options": [{"value": "a", "label": "A"}]},
    "select": {"label": "Src", "options": [{"value": "a", "label": "A"}]},
    "text_input": {"label": "Name"},
    "color_picker": {"label": "Color"},
    "level_meter": {"label": "L", "min": -60, "max": 0},
}

# Per-type assertions. Each names the parts that must keep their size.
#
# There is no generic version of this and two were tried. Asking the root
# whether it overflowed cannot work: the flex items carry `min-height: 0`
# (panel-elements.css:676, :849), so a starved control COLLAPSES rather than
# overflowing and reports scrollHeight == clientHeight while being unusable.
# Checking every child against its own parent cannot work either: a zero-width
# slider fill at value 0, an <option> with no box, and SVG internals are all
# legitimately zero, and a 44px thumb on a 6px track legitimately overhangs.
ASSERT_JS = r"""
([type, extra, w, h]) => {
  const TOL = 0.01;
  const app = window.__openavcPanel;
  const box = document.getElementById('box');
  box.innerHTML = '';
  box.style.width = w + 'px';
  box.style.height = h + 'px';
  let node;
  try { node = app.renderElement(Object.assign({ id: 'probe', type }, extra)); }
  catch (e) { return { ok: false, reason: 'render threw: ' + e }; }
  if (!node) return { ok: false, reason: 'renderElement returned null' };
  node.classList.add('panel-element');
  node.style.position = 'absolute';
  node.style.left = '0px'; node.style.top = '0px';
  node.style.width = '100%'; node.style.height = '100%';
  box.appendChild(node);
  void node.offsetWidth;

  const R = (el) => el.getBoundingClientRect();
  const q = (s) => node.querySelector(s);
  const qa = (s) => Array.from(node.querySelectorAll(s));
  const outer = R(node);
  const inside = (el) => {
    const r = R(el);
    return r.left >= outer.left - TOL && r.top >= outer.top - TOL &&
           r.right <= outer.right + TOL && r.bottom <= outer.bottom + TOL;
  };
  const bad = (reason) => ({ ok: false, reason });

  switch (type) {
    case 'status_led': {
      const dot = q('.led-dot');
      if (!dot) return bad('no dot');
      const r = R(dot);
      if (r.width < 20 - TOL || r.height < 20 - TOL)
        return bad(`dot shrank to ${r.width.toFixed(1)}x${r.height.toFixed(1)}`);
      if (!inside(dot)) return bad('dot pushed outside the box');
      // The caption having NO room is the original defect: the dot is
      // flex-shrink:0, so it survives and the text is squeezed to nothing
      // while the control still looks structurally fine.
      const lab = q('.led-label');
      if (lab && (lab.textContent || '').trim() && R(lab).width < 1)
        return bad('caption crushed to zero width');
      break;
    }
    case 'fader': {
      const handle = q('.fader-handle'), wrap = q('.fader-track-wrap'), scale = q('.fader-scale');
      if (!handle || !wrap) return bad('missing handle/track');
      const hr = R(handle), wr = R(wrap);
      if (hr.width < 44 - TOL || hr.height < 44 - TOL)
        return bad(`handle shrank to ${hr.width.toFixed(1)}x${hr.height.toFixed(1)}`);
      if (wr.height < hr.height - TOL) return bad('track shorter than the handle');
      if (extra.orientation === 'horizontal') {
        // Lying down, the scale is a row over the track, and the handle rides
        // along it: 1.25em of the fader's text, 35px at the default text size.
        if (wr.width < hr.width - TOL) return bad('track narrower than the handle');
        if (scale && R(scale).height < 35 - TOL) return bad(`scale row shrank to ${R(scale).height.toFixed(1)}`);
        for (const words of [q('.fader-label'), scale, q('.fader-value')]) {
          if (words && R(words).bottom > hr.top + TOL && R(words).top < hr.bottom - TOL)
            return bad(`the handle lies over .${words.className}`);
        }
        if (!inside(q('.fader-value') || wrap)) return bad('readout outside the box');
      } else if (scale) {
        const sr = R(scale);
        // 1.5em of the fader's text: 42px at the default text size.
        if (sr.width < 42 - TOL) return bad(`scale column shrank to ${sr.width.toFixed(1)}`);
        if (sr.height < 1) return bad('scale column crushed to zero height');
      }
      if (!inside(handle)) return bad('handle outside the box');
      break;
    }
    case 'slider': {
      const input = q('input[type="range"]');
      if (!input) return bad('no range input');
      // The thumb is a ::-webkit-slider-thumb pseudo-element: there is no node
      // to measure, so it is read from the custom property panel.js sets.
      const thumb = parseFloat(getComputedStyle(input).getPropertyValue('--thumb-size')) * 14;
      const wrap = q('.slider-track-wrapper') || input;
      const wr = R(wrap);
      if (wr.width < thumb - TOL) return bad('track narrower than the thumb');
      if (wr.height < thumb - TOL) return bad('track shorter than the thumb');
      if (!inside(input)) return bad('range input outside the box');
      break;
    }
    case 'keypad': {
      const keys = qa('.keypad-key');
      if (!keys.length) return bad('no keys');
      for (const k of keys) {
        const r = R(k);
        if (r.height < 20 - TOL) return bad(`keys crushed to ${r.height.toFixed(1)}px tall`);
        if (r.width < 20 - TOL) return bad(`keys crushed to ${r.width.toFixed(1)}px wide`);
        if (!inside(k)) return bad('a key sits outside the box');
      }
      break;
    }
    case 'matrix': {
      // VISIBLE, not merely laid out. .matrix-scroll clips, so a cell can sit
      // inside the element's own rect and still be behind a scrollbar -- which
      // is how a 16x16 in a 278px box counted as "holding" under the constant
      // floor this replaced, while showing a corner of itself.
      const scroll = q('.matrix-scroll');
      // The lock and mute buttons are .matrix-cell too, and they are NOT
      // crosspoints: they keep the touch floor whatever cell_size authors.
      const cells = qa('.matrix-cell:not(.matrix-toggle)');
      const toggles = qa('.matrix-cell.matrix-toggle');
      const rows = qa('.matrix-list-row');
      const tiles = qa('.matrix-tile');
      const cellFloor = extra.style && extra.style.cell_size
        ? extra.style.cell_size * 14 : 44;
      if (cells.length) {
        for (const c of cells) {
          const r = R(c);
          if (r.width < cellFloor - TOL || r.height < cellFloor - TOL)
            return bad(`cell shrank to ${r.width.toFixed(1)}x${r.height.toFixed(1)}`);
        }
        for (const t of toggles) {
          const r = R(t);
          if (r.width < 44 - TOL)
            return bad(`a lock/mute button crushed to ${r.width.toFixed(1)}px wide`);
        }
        // The column numbers are the only thing saying which source a column
        // is. .matrix-header sets overflow:hidden, which lets a grid track
        // compress below its own line box, so this row halved the digits
        // silently before it had a declared minimum.
        for (const h of qa('.matrix-input-header')) {
          if (R(h).height < 24.9)
            return bad(`the column numbers are cut to ${R(h).height.toFixed(1)}px tall`);
        }
      } else if (rows.length) {
        for (const r0 of rows) {
          if (R(r0).height < 28 - TOL)
            return bad(`a list row crushed to ${R(r0).height.toFixed(1)}px`);
          const sel = r0.querySelector('.matrix-list-select');
          if (!sel) return bad('a row lost its dropdown');
          if (R(sel).width < 44 - TOL)
            return bad(`a dropdown crushed to ${R(sel).width.toFixed(1)}px wide`);
        }
      } else if (tiles.length) {
        for (const t of tiles) {
          const r = R(t);
          // 4.2857em by 3.25em of the matrix's text: 120x91 at the default.
          if (r.width < 120 - TOL || r.height < 91 - TOL)
            return bad(`a tile shrank to ${r.width.toFixed(1)}x${r.height.toFixed(1)}`);
        }
      } else return bad('no cells, rows or tiles');
      if (scroll.scrollWidth > scroll.clientWidth + 1)
        return bad(`${scroll.scrollWidth - scroll.clientWidth}px of it is off to the side`);
      if (scroll.scrollHeight > scroll.clientHeight + 1)
        return bad(`${scroll.scrollHeight - scroll.clientHeight}px of it is below the fold`);
      const legend = q('.matrix-legend');
      if (legend && !inside(legend)) return bad('the source legend is clipped');
      break;
    }
    case 'list': {
      const items = qa('.list-item');
      if (!items.length) return bad('no rows');
      for (const it of items) {
        if (R(it).height < 44 - TOL) return bad(`row shrank to ${R(it).height.toFixed(1)}`);
        if (!inside(it)) return bad('a row sits outside the box');
      }
      break;
    }
    case 'select':
    case 'text_input': {
      const ctl = q('select, input');
      if (!ctl) return bad('no control');
      const r = R(ctl);
      if (r.height < 20 - TOL) return bad(`control ${r.height.toFixed(1)}px tall`);
      if (r.width < 20 - TOL) return bad(`control ${r.width.toFixed(1)}px wide`);
      if (!inside(ctl)) return bad('control outside the box');
      break;
    }
    case 'color_picker': {
      const short = (el, w, h) => R(el).width < w - TOL || R(el).height < h - TOL;
      const size = (el) => `${R(el).width.toFixed(1)}x${R(el).height.toFixed(1)}`;
      const area = q('.color-area'), bar = q('.color-brightness'), chip = q('.color-chip');
      if (area && short(area, 160, 160)) return bad(`the color area shrank to ${size(area)}`);
      if (bar && short(bar, 44, 44)) return bad(`the brightness bar shrank to ${size(bar)}`);
      // Within the control's own padding: a part pushed into it touches the edge.
      const room = R(q('.color-picker-box'));
      const within = (el) => {
        const r = R(el);
        return r.left >= room.left - TOL && r.top >= room.top - TOL &&
               r.right <= room.right + TOL && r.bottom <= room.bottom + TOL;
      };
      if (!within(chip)) return bad('the chip is outside the box');
      const percent = q('.color-percent');
      if (percent && !within(percent)) return bad('the percentage is outside the box');
      const parts = [area, bar, ...qa('.color-swatch')].filter(Boolean);
      for (const s of qa('.color-swatch')) {
        if (short(s, 44, 44)) return bad(`a swatch shrank to ${size(s)}`);
      }
      for (const p of parts) {
        if (!within(p)) return bad(`.${p.className} is outside the box`);
        const over = parts.find((o) => o !== p && R(o).left < R(p).right - TOL && R(o).right > R(p).left + TOL
          && R(o).top < R(p).bottom - TOL && R(o).bottom > R(p).top + TOL);
        if (over) return bad(`.${p.className} lies over .${over.className}`);
      }
      break;
    }
    case 'level_meter': {
      const bar = q('.meter-bar');
      if (!bar) return bad('no meter bar');
      const br = R(bar);
      if (br.width < 1 || br.height < 1)
        return bad(`meter bar collapsed to ${br.width.toFixed(1)}x${br.height.toFixed(1)}`);
      for (const s of qa('.meter-segment')) {
        if (R(s).height < 2 - TOL || R(s).width < 2 - TOL)
          return bad(`segments crushed to ${R(s).width.toFixed(2)}x${R(s).height.toFixed(2)}px`);
      }
      if (!inside(bar)) return bad('meter bar outside the box');
      break;
    }
    default:
      return bad('no assertion defined for ' + type);
  }
  return { ok: true };
}
"""


def _page_html() -> str:
    """The panel's own CSS and JS, in a page with one absolutely-sized box.

    The @import in panel.css is resolved by hand so the two stylesheets can be
    inlined, matching what tests/fixtures/panel_harness.cjs does for jsdom.
    """
    elements_css = (PANEL_DIR / "panel-elements.css").read_text(encoding="utf-8")
    panel_css = "\n".join(
        line
        for line in (PANEL_DIR / "panel.css").read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("@import")
    )
    return f"""<!DOCTYPE html>
<html><head><style>{elements_css}
{panel_css}</style>
<style>
  html {{ font-size: 14px; }}
  #stage {{ position: relative; width: {REF_W}px; height: {REF_H}px; }}
  #box {{ position: absolute; left: 0; top: 0; }}
</style></head>
<body>
  <div id="panel-root"></div><div id="connection-status"></div>
  <div id="offline-overlay"></div><div id="loading-state"></div>
  <div id="stage"><div id="box"></div></div>
<script>
  window.fetch = async () => ({{ ok: false, json: async () => ({{}}) }});
  class FakeWS {{ constructor() {{ this.readyState = 1; }} send() {{}} close() {{}} }}
  FakeWS.OPEN = 1; window.WebSocket = FakeWS;
</script>
{panel_script_tag()}
</body></html>
"""


@pytest.fixture(scope="module")
def panel_page(browser):
    """A page on the plugin's browser -- never a second Playwright of our own.

    pytest-playwright keeps ONE Playwright open for the whole session, started
    the first time any test asks for `page` or `browser`. Calling
    `sync_playwright()` here as well raises "Sync API inside the asyncio loop"
    for every test in this file, because that first one is still running. It
    only looked fine in isolation: alone, nothing had started the plugin's
    instance yet, so the whole file passed and `pytest tests/e2e` errored.
    """
    context = browser.new_context(viewport={"width": REF_W, "height": REF_H})
    page = context.new_page()
    serve_panel_scripts(page)
    page.set_content(_page_html(), wait_until="load")
    assert page.evaluate("() => !!window.__openavcPanel"), (
        "panel.js did not initialise -- the harness page is wrong, not the minimums"
    )
    yield page
    context.close()


def _holds(
    page, type_: str, w: float, h: float, extra: dict | None = None,
) -> tuple[bool, str]:
    result = page.evaluate(ASSERT_JS, [type_, extra or SPECIMENS[type_], w, h])
    return result.get("ok", False), result.get("reason", "")


def _smallest_holding(page, type_: str, w: float, h: float, *, limit: int = 40) -> str:
    """The nearest size at or above (w, h) that renders whole, as a sentence.

    A floor that is too small is reported by the machine that noticed, and the
    machine that noticed is usually not the one that can be asked interactively
    -- the widths differ per font (see WIDTH_TIGHTNESS_SLACK_PX), so the CI
    log is frequently the only place the real answer exists. Saying "needs 237"
    instead of "is too small" is the difference between a one-line edit and
    another round trip.

    Each axis is searched with the other given ``limit`` px of room, then the
    two answers are checked together. Growing one axis at a time cannot find a
    box that is short on both: it reported "nothing within +40px holds" for a
    keypad that needed +8 wide and +4 tall.
    """
    need_w = next((g for g in range(limit + 1) if _holds(page, type_, w + g, h + limit)[0]), None)
    need_h = next((g for g in range(limit + 1) if _holds(page, type_, w + limit, h + g)[0]), None)
    if need_w is None or need_h is None:
        return f"nothing within +{limit}px on both axes holds here"
    size = f"{w + need_w:.0f}x{h + need_h:.0f}"
    if not _holds(page, type_, w + need_w, h + need_h)[0]:
        return f"each axis holds alone at {size}, but not the two together"
    grown = ", ".join(f"+{g}px {axis}" for g, axis in ((need_w, "wide"), (need_h, "tall")) if g)
    return f"{size} holds here" + (f" ({grown})" if grown else "")


@pytest.mark.parametrize("type_", TYPES_WITH_MINIMUMS)
def test_control_is_whole_at_its_recorded_minimum(panel_page, type_: str) -> None:
    box = minimum_box({"type": type_, **SPECIMENS[type_]})
    assert box is not None, f"{type_} is in TYPES_WITH_MINIMUMS but has no minimum_box"
    ok, reason = _holds(panel_page, type_, box.width_px, box.height_px)
    assert ok, (
        f"{type_} is drawn broken at its recorded minimum "
        f"{box.width_px:.0f}x{box.height_px:.0f}: {reason}. "
        f"The recorded minimum is too small -- "
        f"{_smallest_holding(panel_page, type_, box.width_px, box.height_px)}."
    )


#: How much bigger than strictly necessary a recorded floor may be, per axis.
#:
#: Widths are text-driven -- a keypad column is as wide as the glyph on its key
#: -- so the true answer moves with the font, and the font moves with the
#: machine. The same specimens measured in Chromium on different machines give
#: different widths: the matrix's spans 274..278, and the keypad's C key needs
#: 101 on Windows, 99.25 in DejaVu Sans and macOS's default face, and 95 in
#: WenQuanYi Zen Hei. A test demanding the width be exact to the pixel is
#: therefore asserting which machine ran it. Six is the widest disagreement
#: actually measured, the keypad's 95 to 101, not a round number. Each floor is
#: recorded at the TOP of its range (control_minimums, "When two machines
#: disagree"), so what this tolerates is one-directional -- a machine that needs
#: LESS than the recorded number, never one that needs more.
#:
#: Heights used to need four of their own: a line was `line-height: normal`, whose
#: height is the font's own, and the fader measured 99..102 across three
#: machines. The panel's line height is a number now, and every height floor
#: measures the same to the pixel on macOS (its default face and two CJK faces)
#: and in the Playwright Linux image (DejaVu Sans, which matches the CI runner,
#: and its bare CJK default). So no machine is tolerated on height. The one
#: pixel is the matrix check's own: it compares scroll sizes, which are whole
#: pixels, and allows one, so a tile wall whose last row is cut by half a pixel
#: still passes. Its floor is rounded up past that cut, and so it passes a
#: pixel under too.
#:
#: Either way the check still does its real job, which is catching a floor
#: inflated far enough to make the Builder and the AI reject layouts that would
#: render fine.
WIDTH_TIGHTNESS_SLACK_PX = 6
HEIGHT_TIGHTNESS_SLACK_PX = 1


@pytest.mark.parametrize("type_", TYPES_WITH_MINIMUMS)
def test_recorded_minimum_is_tight_not_merely_safe(panel_page, type_: str) -> None:
    """Comfortably under the floor, on either axis, must fail.

    An inflated floor is not a harmless safety margin: it makes the Builder and
    the AI reject layouts that render perfectly well, and nothing signals it.
    See WIDTH_TIGHTNESS_SLACK_PX for why this is not the exact one-pixel check
    it reads like it should be.
    """
    box = minimum_box({"type": type_, **SPECIMENS[type_]})
    assert box is not None

    narrow = box.width_px - 1 - WIDTH_TIGHTNESS_SLACK_PX
    short = box.height_px - 1 - HEIGHT_TIGHTNESS_SLACK_PX
    narrow_ok, _ = _holds(panel_page, type_, narrow, box.height_px)
    short_ok, _ = _holds(panel_page, type_, box.width_px, short)
    assert not narrow_ok, (
        f"{type_} still renders whole at {narrow:.0f}px wide, more than "
        f"{WIDTH_TIGHTNESS_SLACK_PX}px under its recorded minimum width "
        f"{box.width_px:.0f}, so that floor is too big -- re-measure it."
    )
    assert not short_ok, (
        f"{type_} still renders whole at {short:.0f}px tall, more than "
        f"{HEIGHT_TIGHTNESS_SLACK_PX}px under its recorded minimum height "
        f"{box.height_px:.0f}, so that floor is too big -- re-measure it."
    )


#: Each control that can be turned, the other way round from its SPECIMENS entry.
TURNED = {
    "a horizontal level meter": ("level_meter", {"label": "L", "orientation": "horizontal"}),
    "a horizontal level meter, no label": ("level_meter", {"label": "", "orientation": "horizontal"}),
    "a horizontal fader": ("fader", {"orientation": "horizontal"}),
    "a vertical slider": ("slider", {"orientation": "vertical"}),
    "a vertical slider with a thin thumb": ("slider", {"orientation": "vertical", "thumb_size": 1}),
    "a vertical slider with a thick thumb": ("slider", {"orientation": "vertical", "thumb_size": 88 / 14}),
}


@pytest.mark.parametrize("name", TURNED)
def test_a_turned_control_is_measured_the_way_it_lies(panel_page, name: str) -> None:
    """What a control needs changes with its direction: a level meter along the
    bottom of a page was reported as too small for a standing one, and a fader
    on its side passed at a width its handle could not travel in."""
    type_, turned = TURNED[name]
    specimen = {**SPECIMENS[type_], **turned}
    box = minimum_box({"type": type_, **specimen})
    assert box is not None
    ok, reason = _holds(panel_page, type_, box.width_px, box.height_px, specimen)
    assert ok, f"{box.width_px:.0f}x{box.height_px:.0f}: {reason}"
    narrow = box.width_px - 1 - WIDTH_TIGHTNESS_SLACK_PX
    short = box.height_px - 1 - HEIGHT_TIGHTNESS_SLACK_PX
    assert not _holds(panel_page, type_, narrow, box.height_px, specimen)[0], f"holds at {narrow:.0f}px wide"
    assert not _holds(panel_page, type_, box.width_px, short, specimen)[0], f"holds at {short:.0f}px tall"


#: Every way a Color Picker is laid out: which parts it draws, in a tall box and a wide one.
PICKERS = {
    "every part": {"show_brightness": True},
    "sixteen swatches": {"swatches": ["#ff0000"] * 16},
    "one line of swatches": {"swatches": ["#ff0000"] * 3},
    "the color area alone": {"show_swatches": False},
    "swatches alone": {"show_color_area": False},
    "swatches and brightness": {"show_color_area": False, "show_brightness": True},
    "a rectangle": {"picker_shape": "rectangle"},
}


@pytest.mark.parametrize("shape", [(100, 400), (900, 400)], ids=["tall", "wide"])
@pytest.mark.parametrize("name", PICKERS)
def test_a_color_picker_holds_whatever_parts_it_draws(panel_page, name: str, shape: tuple[int, int]) -> None:
    """Its floor is a sum over the parts and the box's shape (ui/color_picker.py),
    so one specimen proves one sum. A wide floor's width can be the shape's own
    (it has to stay wide), so only its height is held to be tight."""
    specimen = {**SPECIMENS["color_picker"], **PICKERS[name]}
    box = minimum_box({"type": "color_picker", **specimen}, box_px=shape)
    assert box is not None
    ok, reason = _holds(panel_page, "color_picker", box.width_px, box.height_px, specimen)
    assert ok, f"{box.width_px:.0f}x{box.height_px:.0f}: {reason}"
    short = box.height_px - 1 - HEIGHT_TIGHTNESS_SLACK_PX
    assert not _holds(panel_page, "color_picker", box.width_px, short, specimen)[0], f"holds at {short:.0f}px tall"
    if shape[0] < shape[1]:
        narrow = box.width_px - 1 - WIDTH_TIGHTNESS_SLACK_PX
        assert not _holds(panel_page, "color_picker", narrow, box.height_px, specimen)[0], f"holds at {narrow:.0f}px wide"


def test_an_unlabelled_status_led_is_just_the_dot(panel_page) -> None:
    """The caption changes the floor, so both cases have to be pinned.

    A labelled LED needs the dot plus a gap plus a sliver of text; an
    unlabelled one needs only the dot. Recording one number for both would
    either starve the labelled case or inflate the unlabelled one -- and the
    unlabelled case is the one a dense status column is built from.
    """
    bare = minimum_box({"type": "status_led"})
    assert bare is not None
    assert (bare.width_px, bare.height_px) == (20, 20)

    SPECIMENS["status_led"] = {}
    try:
        ok, reason = _holds(panel_page, "status_led", bare.width_px, bare.height_px)
        assert ok, f"an unlabelled LED is broken at 20x20: {reason}"
        narrow_ok, _ = _holds(panel_page, "status_led", bare.width_px - 1, bare.height_px)
        assert not narrow_ok, "an unlabelled LED still fits at 19px -- 20 is too big"
    finally:
        SPECIMENS["status_led"] = {"label": "On"}


#: Matrices whose floor the model has to predict, not just the default one.
#:
#: The counts are the point: an 8x8 and a 16x16 are the sizes that were being
#: silently accepted in a box that showed a third of them, and the off-diagonal
#: pairs are what prove the two axes are independent rather than one number
#: fitted to the square cases. The list style is here because it is the case a
#: single recorded constant got most wrong -- sixteen sources are sixteen
#: options in one dropdown, not sixteen columns, so its width does not move at
#: all.
MATRIX_GRIDS: list[tuple[str, dict]] = [
    ("2x2", _grid(2, 2)),
    ("8x8", _grid(8, 8)),
    ("12x12", _grid(12, 12)),
    ("16x4", _grid(16, 4)),
    ("4x16", _grid(4, 16)),
    ("8x8 no lock", _grid(8, 8, show_lock=False)),
    ("4x4 with presets", _grid(4, 4, presets=[{"name": "All to 1", "macro": "m"}])),
    ("8x8 cell 60", {"style": {"cell_size": 60 / 14}, **_grid(8, 8)}),
    ("list 8 out", {"matrix_style": "list", **_grid(4, 8)}),
    ("list 16 in", {"matrix_style": "list", **_grid(16, 4)}),
    ("list 16 out", {"matrix_style": "list", **_grid(4, 16)}),
    # A tile wall counts ONE list across both axes, so the source count in
    # these is deliberately varied and deliberately irrelevant: 16 sources cost
    # a wall nothing, where they cost a crosspoint grid sixteen columns.
    ("tiles 2 out", {"matrix_style": "tiles", **_grid(4, 2)}),
    ("tiles 4 out", {"matrix_style": "tiles", **_grid(4, 4)}),
    ("tiles 7 out", {"matrix_style": "tiles", **_grid(4, 7)}),
    ("tiles 8 out", {"matrix_style": "tiles", **_grid(16, 8)}),
    ("tiles 16 out", {"matrix_style": "tiles", **_grid(4, 16)}),
    ("tiles with presets",
     {"matrix_style": "tiles", **_grid(4, 8),
      "matrix_config": {**_grid(4, 8)["matrix_config"],
                        "presets": [{"name": "All to 1", "macro": "m"}]}}),
]


@pytest.mark.parametrize(("name", "extra"), MATRIX_GRIDS, ids=[n for n, _ in MATRIX_GRIDS])
def test_the_matrix_floor_predicts_every_grid_not_just_the_default(
    panel_page, name: str, extra: dict,
) -> None:
    """The floor is a line now, and a line is only as good as its other points.

    A constant that happened to be right for a 4x4 is what this replaced, and
    nothing could tell -- the recorded number was checked against one grid and
    asserted to hold for all of them. So each of these is measured both ways:
    it must draw whole at the computed floor, and must not still draw whole
    comfortably under it, or the model is inventing room the control does not
    need and the Builder will reject layouts that would have rendered.
    """
    element = {"type": "matrix", "label": "Route", **extra}
    box = minimum_box(element)
    assert box is not None
    ok, reason = _holds(panel_page, "matrix", box.width_px, box.height_px, element)
    assert ok, (
        f"a {name} matrix is drawn broken at its computed floor "
        f"{box.width_px:.0f}x{box.height_px:.0f}: {reason}"
    )
    narrow = box.width_px - 1 - WIDTH_TIGHTNESS_SLACK_PX
    short = box.height_px - 1 - HEIGHT_TIGHTNESS_SLACK_PX
    narrow_ok, _ = _holds(panel_page, "matrix", narrow, box.height_px, element)
    short_ok, _ = _holds(panel_page, "matrix", box.width_px, short, element)
    assert not narrow_ok, (
        f"a {name} matrix still draws whole at {narrow:.0f}px wide, more than "
        f"{WIDTH_TIGHTNESS_SLACK_PX}px under its computed {box.width_px:.0f} -- the "
        f"model overstates the width"
    )
    assert not short_ok, (
        f"a {name} matrix still draws whole at {short:.0f}px tall, more than "
        f"{HEIGHT_TIGHTNESS_SLACK_PX}px under its computed {box.height_px:.0f} -- the "
        f"model overstates the height"
    )


def test_a_tile_wall_at_its_floor_shows_every_tile(panel_page) -> None:
    """A wall's floor is a rectangle, and the shape it names has to be the one drawn.

    The column and row counts come from the destination count rather than from
    the box (matrixTileGridShape in the panel's modules/matrix.js, mirrored as tile_grid_shape), which is
    the whole reason a floor can be stated for a layout that wraps. If those two
    ever disagree the floor is for a shape nothing renders, and the way that
    shows up is tiles below the fold at the size the review calls the minimum.
    """
    element = {"type": "matrix", "label": "Route", "matrix_style": "tiles",
               **_grid(4, 16)}
    box = minimum_box(element)
    assert box is not None
    seen = panel_page.evaluate(
        """([e, w, h]) => {
            const app = window.__openavcPanel;
            const box = document.getElementById('box');
            box.innerHTML = ''; box.style.width = w+'px'; box.style.height = h+'px';
            const node = app.renderElement(e);
            node.classList.add('panel-element');
            node.style.position = 'absolute';
            node.style.left = '0px'; node.style.top = '0px';
            node.style.width = '100%'; node.style.height = '100%';
            box.appendChild(node); void node.offsetWidth;
            const s = node.querySelector('.matrix-scroll').getBoundingClientRect();
            return Array.from(node.querySelectorAll('.matrix-tile')).filter(t => {
                const r = t.getBoundingClientRect();
                return r.left >= s.left - 0.01 && r.right <= s.right + 0.01 &&
                       r.top >= s.top - 0.01 && r.bottom <= s.bottom + 0.01;
            }).length;
        }""",
        [{"id": "probe", **element}, box.width_px, box.height_px],
    )
    assert seen == 16, (
        f"a 16-destination tile wall at its own floor {box.width_px:.0f}x"
        f"{box.height_px:.0f} shows {seen} of its 16 tiles"
    )


def test_a_turned_tile_wall_at_its_floor_shows_every_tile(panel_page) -> None:
    """The same claim for the other shape, which is a different rectangle.

    A tile wall's grid follows the screen, so eight destinations are four across
    and two down landscape and two across and four down portrait -- and the floor
    is 514x150 one way and 262x290 the other. The test above proves the landscape
    pair, and cannot see the portrait one at all: it is a rectangle no assertion
    reached until the wall started turning.

    Eight rather than sixteen on purpose. Sixteen is four by four either way
    round, so it would pass this test without the renderer ever transposing.
    """
    element = {"type": "matrix", "label": "Route", "matrix_style": "tiles",
               **_grid(4, 8)}
    box = minimum_box(element, None, "portrait")
    assert box is not None
    landscape = minimum_box(element)
    assert landscape is not None
    assert (box.width_px, box.height_px) != (landscape.width_px, landscape.height_px), (
        "eight tiles must floor differently in the two orientations, or this "
        "test is not measuring the transpose"
    )
    seen = panel_page.evaluate(
        """([e, w, h]) => {
            const app = window.__openavcPanel;
            // What _renderPageElements sets from the arrangement it is drawing.
            app._drawnOrientation = 'portrait';
            const box = document.getElementById('box');
            box.innerHTML = ''; box.style.width = w+'px'; box.style.height = h+'px';
            const node = app.renderElement(e);
            node.classList.add('panel-element');
            node.style.position = 'absolute';
            node.style.left = '0px'; node.style.top = '0px';
            node.style.width = '100%'; node.style.height = '100%';
            box.appendChild(node); void node.offsetWidth;
            const s = node.querySelector('.matrix-scroll').getBoundingClientRect();
            const inside = Array.from(node.querySelectorAll('.matrix-tile')).filter(t => {
                const r = t.getBoundingClientRect();
                return r.left >= s.left - 0.01 && r.right <= s.right + 0.01 &&
                       r.top >= s.top - 0.01 && r.bottom <= s.bottom + 0.01;
            });
            // The count alone would pass on a wall that never turned, so the
            // shape is measured too: how many distinct left edges there are.
            const columns = new Set(inside.map(
                t => Math.round(t.getBoundingClientRect().left))).size;
            app._drawnOrientation = 'landscape';
            return [inside.length, columns];
        }""",
        [{"id": "probe", **element}, box.width_px, box.height_px],
    )
    assert seen[0] == 8, (
        f"an 8-destination tile wall at its own portrait floor {box.width_px:.0f}x"
        f"{box.height_px:.0f} shows {seen[0]} of its 8 tiles"
    )
    assert seen[1] == 2, (
        f"an 8-destination tile wall drawn portrait should be 2 tiles across, "
        f"and is {seen[1]} -- the renderer is not transposing, so the floor "
        f"{box.width_px:.0f}x{box.height_px:.0f} is for a shape it never draws"
    )


def test_a_matrix_at_its_floor_shows_every_crosspoint(panel_page) -> None:
    """The floor has to mean the whole grid, not a scrollable corner of it.

    This is the defect the constant hid, and it is not the same assertion as
    the one above: a cell can keep its 44px, sit inside the element's own
    rectangle, and still be behind .matrix-scroll's scrollbar. Under the old
    reading a 16x16 "held" at 278x236 -- 22 of its 256 crosspoints on screen.
    """
    element = {"type": "matrix", "label": "Route", **_grid(16, 16)}
    box = minimum_box(element)
    assert box is not None
    seen = panel_page.evaluate(
        """([e, w, h]) => {
            const app = window.__openavcPanel;
            const box = document.getElementById('box');
            box.innerHTML = ''; box.style.width = w+'px'; box.style.height = h+'px';
            const node = app.renderElement(e);
            node.classList.add('panel-element');
            node.style.position = 'absolute';
            node.style.left = '0px'; node.style.top = '0px';
            node.style.width = '100%'; node.style.height = '100%';
            box.appendChild(node); void node.offsetWidth;
            const s = node.querySelector('.matrix-scroll').getBoundingClientRect();
            return Array.from(node.querySelectorAll('.matrix-crosspoint')).filter(d => {
                const r = d.getBoundingClientRect();
                return r.left >= s.left - 0.01 && r.right <= s.right + 0.01 &&
                       r.top >= s.top - 0.01 && r.bottom <= s.bottom + 0.01;
            }).length;
        }""",
        [{"id": "probe", **element}, box.width_px, box.height_px],
    )
    assert seen == 256, (
        f"a 16x16 at its own floor {box.width_px:.0f}x{box.height_px:.0f} shows "
        f"{seen} of its 256 crosspoints"
    )


def test_the_overridable_internals_move_the_floor(panel_page) -> None:
    """A bigger thumb or row means a bigger minimum, and the model says by how much.

    slider and list are the two types whose internals are authored rather than
    fixed, so their floors are functions. Measured linear with slope exactly 1
    across thumb/row 44, 66 and 88 -- this pins that the model still predicts
    the real rendering rather than only the default case.
    """
    for type_, key, px in (("slider", "thumb_size", 88.0), ("list", "item_height", 88.0)):
        box = minimum_box({"type": type_, **SPECIMENS[type_], key: px / 14.0})
        assert box is not None
        # The specimen dict is what drives the render, so the override has to
        # go through it as well as through minimum_box.
        SPECIMENS[type_][key] = px / 14.0
        try:
            ok, reason = _holds(panel_page, type_, box.width_px, box.height_px)
            assert ok, (
                f"{type_} with {key}={px:.0f}px is broken at its computed minimum "
                f"{box.width_px:.0f}x{box.height_px:.0f}: {reason}. "
                f"{_smallest_holding(panel_page, type_, box.width_px, box.height_px)}"
            )
            # The same height tolerance as the recorded floors.
            short = box.height_px - 1 - HEIGHT_TIGHTNESS_SLACK_PX
            short_ok, _ = _holds(panel_page, type_, box.width_px, short)
            assert not short_ok, (
                f"{type_} with {key}={px:.0f}px still fits at {short:.0f}px tall, more "
                f"than {HEIGHT_TIGHTNESS_SLACK_PX}px under its computed floor "
                f"{box.height_px:.0f} -- the scaling model overstates it"
            )
        finally:
            del SPECIMENS[type_][key]
