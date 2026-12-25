"""A button or a fader follows the finger that pressed it, on a real touch screen.

A touch panel is pressed by several fingers at once: a hold-to-move camera
button held while another finger lifts, two faders dragged together. Each
press and each drag follows its own finger, so lifting one finger lets go only
what that finger held.

A browser is required: Chromium sends each finger's pointer events and then
its touch events, numbered apart, and a lifting finger's pointerup reaches the
window before its touchend. Hand-made events in jsdom carry whatever the test
wrote, so only real fingers show which of them ends what. The fingers are
driven through CDP on a touch-screen page, the clock is Playwright's, and what
the panel put on the socket is read back.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from tests.e2e._panel_modules import panel_script_tag, serve_panel_scripts

# Skip-gate only: the browser itself comes from pytest-playwright's session
# fixtures, never from a second sync_playwright() of our own (see the note in
# test_control_minimums.py -- calling it here breaks every test in the file).
pytest.importorskip("playwright.sync_api")

OPENAVC_ROOT = Path(__file__).resolve().parents[2]
PANEL_DIR = OPENAVC_ROOT / "openavc" / "web" / "panel"

REF_W, REF_H = 1280, 800
LEVEL_KEY = "device.acme_amp.level"
LIVE = {"device.acme_amp.connected": True, "device.acme_amp.presence": "online", LEVEL_KEY: 50}
CLOCK_START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _page_html() -> str:
    """The panel's own CSS and JS, with every frame it sends recorded."""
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
  /* Pinned over the panel's own start-up blocks, which would otherwise push
     the controls below the viewport where no finger can reach them. */
  #stage {{ position: fixed; left: 0; top: 0; z-index: 10000; width: {REF_W}px; height: {REF_H}px; }}
</style></head>
<body>
  <div id="panel-root"></div><div id="connection-status"></div>
  <div id="offline-overlay"></div><div id="loading-state"></div>
  <div id="stage"></div>
<script>
  window.fetch = async () => ({{ ok: false, json: async () => ({{}}) }});
  window.__wire = [];
  class FakeWS {{
    constructor() {{ this.readyState = 1; }}
    send(data) {{ window.__wire.push(JSON.parse(data)); }}
    close() {{}}
  }}
  FakeWS.OPEN = 1; window.WebSocket = FakeWS;
</script>
{panel_script_tag()}
<script>
  // Each control in a box of its own on the stage: [element, left, top, width, height].
  window.__mount = (controls, state) => {{
    const app = window.__openavcPanel;
    app.editMode = false;
    app.ws = new FakeWS();
    window.__wire = [];
    const stage = document.getElementById('stage');
    stage.innerHTML = '';
    app.bindings = [];
    app.elementMap = {{}};
    app.state = Object.assign({{}}, state || {{}});
    for (const [element, left, top, w, h] of controls) {{
      const box = document.createElement('div');
      box.style.cssText = `position: absolute; left: ${{left}}px; top: ${{top}}px; width: ${{w}}px; height: ${{h}}px;`;
      const node = app.renderElement(element);
      node.classList.add('panel-element');
      node.style.position = 'absolute';
      node.style.left = '0px'; node.style.top = '0px';
      node.style.width = '100%'; node.style.height = '100%';
      box.appendChild(node);
      stage.appendChild(box);
      app.elementMap[element.id] = {{ el: node, def: element }};
    }}
    void stage.offsetWidth;
    app.evaluateAllBindings(null);
  }};
  // What the panel sent since the last look, as "<type> <control> [value]".
  window.__sent = () => window.__wire.splice(0).map((m) =>
    [m.type, m.element_id, m.value].filter((p) => p !== undefined).join(' '));
</script>
</body></html>
"""


@pytest.fixture
def fingers(browser):
    """The harness page on a touch screen and a paused clock, its fingers driven through CDP.

    `touch(kind, *points)`: a touchStart or a touchMove names every finger
    on the glass after it, a touchEnd the fingers it lifts (none: all of
    them). Each lift reaches the page as its pointerup and then its touchend.
    """
    context = browser.new_context(viewport={"width": REF_W, "height": REF_H}, has_touch=True)
    page = context.new_page()
    serve_panel_scripts(page)
    page.clock.install(time=CLOCK_START)
    page.set_content(_page_html(), wait_until="load")
    assert page.evaluate("() => !!window.__openavcPanel"), (
        "panel.js did not initialise -- the harness page is wrong, not the controls"
    )
    page.clock.pause_at(CLOCK_START + timedelta(seconds=30))
    cdp = context.new_cdp_session(page)

    def touch(kind, *points):
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": list(points)})

    yield page, touch
    context.close()


def _sent(page) -> list[str]:
    return page.evaluate("() => window.__sent()")


def _middle(page, selector: str, touch_id: int, share: float = 0.5) -> dict:
    """A finger's point on a control, `share` of the way down it, numbered `touch_id`."""
    box = page.locator(selector).bounding_box()
    assert box and box["width"] > 0, f"no {selector} on screen"
    return {"x": box["x"] + box["width"] / 2, "y": box["y"] + box["height"] * share, "id": touch_id}


def _hold_button(element_id: str) -> dict:
    return {
        "id": element_id, "type": "button", "label": element_id,
        "bindings": {"do": {"press": [{"action": "macro", "macro": "m1", "mode": "hold_repeat"}]}},
    }


def test_lifting_one_finger_lets_go_only_the_button_it_held(fingers) -> None:
    """Two hold-to-repeat buttons held at once: the second finger's lift lets
    go its own button, and the first keeps repeating until its own lift."""
    page, touch = fingers
    page.evaluate("([c, s]) => window.__mount(c, s)", [[
        [_hold_button("h1"), 40, 40, 200, 120],
        [_hold_button("h2"), 400, 40, 200, 120],
    ], {}])
    first = _middle(page, '[data-element-id="h1"]', 0)
    second = _middle(page, '[data-element-id="h2"]', 1)
    touch("touchStart", first)
    touch("touchStart", first, second)
    assert _sent(page) == ["ui.press h1", "ui.press h2"]
    touch("touchEnd", second)
    assert _sent(page) == ["ui.release h2"], "the second finger's lift let go something else"
    page.clock.run_for(450)
    assert _sent(page) == ["ui.press h1", "ui.press h1"], (
        "the button the first finger still holds stopped repeating when the other finger lifted"
    )
    touch("touchEnd")
    assert _sent(page) == ["ui.release h1"]
    page.clock.run_for(450)
    assert _sent(page) == [], "a button let go went on repeating"


def _fader(element_id: str, **extra) -> dict:
    return {
        "id": element_id, "type": "fader", "min": 0, "max": 100, "step": 1,
        "bindings": {"show": {"value": {"key": LEVEL_KEY}}}, **extra,
    }


def _shown(page, element_id: str) -> float:
    return page.evaluate(
        "(id) => Number(document.querySelector(`[data-element-id=\"${id}\"] .fader-handle`)"
        ".getAttribute('aria-valuenow'))", element_id)


def test_two_faders_dragged_at_once_each_follow_their_own_finger(fingers) -> None:
    """One finger's move moves only its own fader, and one finger's lift lets
    go only its own fader, which lands its value; the other stays held."""
    page, touch = fingers
    page.evaluate("([c, s]) => window.__mount(c, s)", [[
        [_fader("fa", send_throttle_ms=0), 40, 40, 120, 340],
        [_fader("fb", send_on_release=True), 400, 40, 120, 340],
    ], LIVE])
    track_a = '[data-element-id="fa"] .fader-track-wrap'
    track_b = '[data-element-id="fb"] .fader-track-wrap'
    a = _middle(page, track_a, 0, 0.75)
    b = _middle(page, track_b, 1, 0.75)
    touch("touchStart", a)
    grabbed = _sent(page)
    assert len(grabbed) == 1 and grabbed[0].startswith("ui.change fa "), f"the first finger's grab sent {grabbed}"
    touch("touchStart", a, b)
    b_start = _shown(page, "fb")
    a_up = _middle(page, track_a, 0, 0.25)
    touch("touchMove", a_up, b)
    moved = _sent(page)
    assert len(moved) == 1 and moved[0].startswith("ui.change fa "), f"the first finger's move sent {moved}"
    assert _shown(page, "fb") == b_start, "the second fader followed the first finger"
    b_up = _middle(page, track_b, 1, 0.5)
    touch("touchMove", a_up, b_up)
    assert _sent(page) == [], "the second finger's move sent something for the first fader"
    b_value = _shown(page, "fb")
    assert b_value != b_start, "the second fader did not follow its own finger"
    touch("touchEnd", b_up)
    lifted = _sent(page)
    assert lifted == [f"ui.change fb {b_value:g}"], f"the second finger's lift sent {lifted}"
    a_top = _middle(page, track_a, 0, 0.1)
    touch("touchMove", a_top)
    still = _sent(page)
    assert len(still) == 1 and still[0].startswith("ui.change fa "), (
        f"the first finger, still down after the other lifted, moved its fader with {still}"
    )
    touch("touchEnd")
    page.evaluate("(k) => { const app = window.__openavcPanel; app.state[k] = 12; app.evaluateAllBindings([k]); }",
                  LEVEL_KEY)
    assert _shown(page, "fa") == 12 and _shown(page, "fb") == 12, "a fader let go does not draw its reading"


def _picker_color(page) -> str:
    """The color the picker's chip shows, as "r, g, b"."""
    return page.evaluate(
        "() => document.querySelector('[data-element-id=\"cp\"] .color-chip')"
        ".style.backgroundColor.slice(4, -1)")


def _report_color(page, code: str) -> None:
    page.evaluate("([k, v]) => { const app = window.__openavcPanel; app.state[k] = v; app.evaluateAllBindings([k]); }",
                  ["device.acme_light.color", code])


def test_a_color_and_its_brightness_dragged_at_once_each_follow_their_own_finger(fingers) -> None:
    """One finger on the color area and one on the brightness bar set one
    color between them. While either is still down a reading does not move it."""
    page, touch = fingers
    picker = {"id": "cp", "type": "color_picker", "show_brightness": True, "send_throttle_ms": 0,
              "bindings": {"show": {"value": {"key": "device.acme_light.color"}}}}
    page.evaluate("([c, s]) => window.__mount(c, s)", [[[picker, 40, 40, 400, 600]], {
        "device.acme_light.presence": "online", "device.acme_light.color": "#FFFFFF"}])
    wheel = page.locator('[data-element-id="cp"] .color-area').bounding_box()
    bar = page.locator('[data-element-id="cp"] .color-brightness-track').bounding_box()
    middle = wheel["y"] + wheel["height"] / 2
    inside = {"x": wheel["x"] + wheel["width"] - 60, "y": middle, "id": 0}
    red = {**inside, "x": wheel["x"] + wheel["width"] + 20}  # past the edge, which is as far as a color goes
    cyan = {**inside, "x": wheel["x"] - 20}
    half = {"x": bar["x"] + bar["width"] / 2, "y": bar["y"] + bar["height"] / 2, "id": 1}

    touch("touchStart", inside)
    touch("touchMove", red)
    assert _sent(page)[-1] == "ui.change cp #FF0000"
    touch("touchStart", red, half)
    assert _sent(page)[-1] == "ui.change cp #800000", "the second finger did not dim the first finger's color"
    touch("touchMove", inside, half)
    touch("touchMove", cyan, half)
    # The browser may hand over a finger's last move only with the next touch.
    touch("touchEnd", half)
    assert _sent(page)[-1] == "ui.change cp #008080", "the first finger's move lost the brightness, or its color"

    _report_color(page, "#00FF00")
    assert _picker_color(page) == "0, 128, 128", "a reading moved the color under the finger still down"
    touch("touchEnd")
    assert _sent(page) == ["ui.change cp #008080"], "letting go did not send the color it was left on"
    _report_color(page, "#0000FF")
    assert _picker_color(page) == "0, 0, 255", "a picker let go does not draw its reading"
