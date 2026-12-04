"""A Sub-page Container, drawn by a real browser.

The container's two fits are layout: ``fill`` stretches the sub-page to the
container's box, ``contain`` keeps the screen's shape and centres it. Both are
a few lines of CSS and a size the panel works out, and neither is something a
DOM without a layout engine can answer, so they are measured here, in
Chromium, against the boxes a person would see.

The rest is what the feature promises on a screen: a switch frame changes one
container and leaves the other alone, a sub-page's own background covers the
part of the box the sub-page is drawn in, a page move aimed at a sub-page
moves nothing, a master element is drawn on the page and never inside a
container, and the design canvas draws a sub-page flat, with no master on it.

The panel runs in an iframe the size of the reference screen, under a parent
window that posts the editor's own messages, the way the UI Builder embeds it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.e2e._panel_modules import panel_script_tag, serve_panel_scripts

# Skip-gate only: the browser comes from pytest-playwright's session fixtures.
pytest.importorskip("playwright.sync_api")

OPENAVC_ROOT = Path(__file__).resolve().parents[2]
PANEL_DIR = OPENAVC_ROOT / "openavc" / "web" / "panel"

REF_W, REF_H = 1280, 800

PARENT_URL = "http://openavc.invalid/builder"
PANEL_URL = "http://openavc.invalid/panel/"


def _landscape(placements: dict) -> list[dict]:
    return [{
        "id": "landscape", "orientation": "landscape", "primary": True,
        "placements": placements, "hidden": [],
    }]


#: A container's border and padding, in rem (14px each at the reference size).
FRAME_STYLE = {"border_width": 0.5, "border_color": "#888888", "padding": 1}
BORDER_PX = 7.0

#: One page with two containers on the same sub-page: a wide one that fills,
#: and a tall one that keeps the screen's shape. A master bar on every page.
UI_DEF = {
    "settings": {},
    "master_elements": [{
        "id": "nav_bar", "type": "label", "text": "Master bar", "pages": "*",
        "placements": {"landscape": {"x": 0, "y": 90, "w": 100, "h": 10}},
    }],
    "pages": [
        {
            "id": "main", "name": "Main", "page_type": "page",
            "elements": [
                {"id": "wide_box", "type": "subpage_container", "default_page": "sources"},
                {"id": "tall_box", "type": "subpage_container", "default_page": "sources",
                 "subpage_fit": "contain"},
            ],
            # 768 x 240 and 320 x 640 on the reference screen.
            "layouts": _landscape({
                "wide_box": {"x": 5, "y": 5, "w": 60, "h": 30},
                "tall_box": {"x": 70, "y": 5, "w": 25, "h": 80},
            }),
        },
        {
            # The same two boxes, each with a 7px border (0.5rem) and 14px of
            # padding (1rem) all round.
            "id": "framed", "name": "Framed", "page_type": "page",
            "elements": [
                {"id": "framed_fill", "type": "subpage_container", "default_page": "sources",
                 "style": FRAME_STYLE},
                {"id": "framed_contain", "type": "subpage_container", "default_page": "sources",
                 "subpage_fit": "contain", "style": FRAME_STYLE},
            ],
            "layouts": _landscape({
                "framed_fill": {"x": 5, "y": 5, "w": 60, "h": 30},
                "framed_contain": {"x": 70, "y": 5, "w": 25, "h": 80},
            }),
        },
        {
            "id": "sources", "name": "Sources", "page_type": "subpage",
            "elements": [{"id": "src_right", "type": "label", "text": "Right half"}],
            "layouts": _landscape({"src_right": {"x": 50, "y": 0, "w": 50, "h": 100}}),
        },
        {
            "id": "camera", "name": "Camera", "page_type": "subpage",
            "elements": [{"id": "cam_title", "type": "label", "text": "Camera"}],
            "layouts": _landscape({"cam_title": {"x": 0, "y": 0, "w": 100, "h": 50}}),
        },
        {
            # An opaque gradient: a control drawn under it could not be seen.
            "id": "shaded", "name": "Shaded", "page_type": "subpage",
            "background": {"gradient": {"from": "rgb(0, 0, 0)", "to": "rgb(0, 0, 0)"}},
            "elements": [{"id": "shaded_title", "type": "label", "text": "Shaded"}],
            "layouts": _landscape({"shaded_title": {"x": 0, "y": 0, "w": 50, "h": 50}}),
        },
        {
            "id": "lighting", "name": "Lighting", "page_type": "subpage",
            "background": {"color": "rgb(124, 45, 18)"},
            "elements": [{"id": "lit_title", "type": "label", "text": "Lighting"}],
            "layouts": _landscape({"lit_title": {"x": 0, "y": 50, "w": 100, "h": 50}}),
        },
    ],
}


def _panel_html() -> str:
    """The panel document, with its own two stylesheets inlined."""
    elements_css = (PANEL_DIR / "panel-elements.css").read_text(encoding="utf-8")
    panel_css = "\n".join(
        line
        for line in (PANEL_DIR / "panel.css").read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("@import")
    )
    return f"""<!DOCTYPE html>
<html><head><style>{elements_css}
{panel_css}</style>
<style>html {{ font-size: 14px; }} body {{ margin: 0; }}</style></head>
<body>
  <div id="panel-root"></div><div id="connection-status"></div>
  <div id="offline-overlay"></div><div id="loading-state"></div>
<script>
  window.fetch = async () => ({{ ok: false, json: async () => ({{}}) }});
  // The server's side of the socket: the test hands the panel a frame through
  // `window.__socket`, as a broadcast would arrive.
  class FakeWS {{
    constructor() {{ this.readyState = 1; window.__socket = this; }}
    send() {{}}
    close() {{}}
  }}
  FakeWS.OPEN = 1; window.WebSocket = FakeWS;
</script>
{panel_script_tag()}
</body></html>
"""


def _parent_html(edit_mode: bool) -> str:
    suffix = "?preview=1&page=main&edit=1" if edit_mode else "?preview=1&page=main"
    return f"""<!DOCTYPE html>
<html><head><style>html,body{{margin:0}}
  iframe{{width:{REF_W}px;height:{REF_H}px;border:0;display:block}}</style></head>
<body><iframe id="preview" src="{PANEL_URL}{suffix}"></iframe>
<script>
  window.postToPanel = (msg) =>
    document.getElementById('preview').contentWindow.postMessage(msg, '*');
</script>
</body></html>
"""


def _open(browser, edit_mode: bool):
    context = browser.new_context(viewport={"width": REF_W, "height": REF_H + 40})
    page = context.new_page()
    serve_panel_scripts(page)
    panel_html = _panel_html()
    page.route(f"{PANEL_URL}*", lambda route: route.fulfill(
        status=200, content_type="text/html", body=panel_html,
    ))
    parent_html = _parent_html(edit_mode)
    page.route(f"{PARENT_URL}*", lambda route: route.fulfill(
        status=200, content_type="text/html", body=parent_html,
    ))
    page.goto(PARENT_URL)
    page.wait_for_function(
        "() => document.getElementById('preview').contentWindow.__openavcPanel"
    )
    child = page.frames[1]
    assert child.evaluate("() => window.__openavcPanel.editMode") is edit_mode
    return context, page, child


@pytest.fixture
def glass(browser):
    """The panel as a person uses it, on the page holding the two containers."""
    context, page, child = _open(browser, edit_mode=False)
    _show(page, "main")
    child.wait_for_selector('[data-element-id="tall_box"] [data-element-id="src_right"]', timeout=5000)
    yield child
    context.close()


@pytest.fixture
def canvas(browser):
    """The panel as the UI Builder's design canvas embeds it."""
    context, page, child = _open(browser, edit_mode=True)
    yield page, child
    context.close()


def _show(page, page_id: str) -> None:
    """The message the UI Builder sends on every edit, and on first load."""
    page.evaluate(
        "([ui, pageId]) => window.postToPanel({"
        "  type: 'openavc:editor-project', project: {ui}, pageId, showGrid: false"
        "})",
        [UI_DEF, page_id],
    )


def _broadcast(child, frame: dict) -> None:
    """Hand the panel a frame, as the server's broadcast would."""
    child.evaluate("(frame) => window.__socket.onmessage({data: JSON.stringify(frame)})", frame)


def _box(child, selector: str) -> dict:
    box = child.evaluate(
        """(selector) => {
            const r = document.querySelector(selector).getBoundingClientRect();
            return {x: r.x, y: r.y, w: r.width, h: r.height};
        }""",
        selector,
    )
    return {key: round(value, 1) for key, value in box.items()}


def _inside(container: str, element: str) -> str:
    return f'[data-element-id="{container}"] [data-element-id="{element}"]'


def _painted(child, container: str) -> list[dict]:
    """Every box inside a container that has a background colour, with it."""
    boxes = child.evaluate(
        """(container) => {
            const root = document.querySelector(`[data-element-id="${container}"]`);
            return [...root.querySelectorAll('*')]
                .map((node) => [node, getComputedStyle(node).backgroundColor])
                .filter(([, colour]) => colour !== 'rgba(0, 0, 0, 0)')
                .map(([node, colour]) => {
                    const r = node.getBoundingClientRect();
                    return {colour, x: r.x, y: r.y, w: r.width, h: r.height};
                });
        }""",
        container,
    )
    return [
        {key: value if key == "colour" else round(value, 1) for key, value in box.items()}
        for box in boxes
    ]


def test_fill_stretches_the_sub_page_to_the_containers_box(glass) -> None:
    """A control on the right half of the sub-page covers the right half of the box."""
    box = _box(glass, '[data-element-id="wide_box"]')
    assert box == {"x": 64.0, "y": 40.0, "w": 768.0, "h": 240.0}
    assert _box(glass, _inside("wide_box", "src_right")) == {
        "x": box["x"] + box["w"] / 2, "y": box["y"], "w": box["w"] / 2, "h": box["h"],
    }


def test_contain_keeps_the_screens_shape_centred_in_the_box(glass) -> None:
    """In a tall box the sub-page is as wide as the box and as tall as the
    screen's shape makes it, with the same space above and below."""
    box = _box(glass, '[data-element-id="tall_box"]')
    assert box == {"x": 896.0, "y": 40.0, "w": 320.0, "h": 640.0}
    shown_h = box["w"] * REF_H / REF_W
    assert _box(glass, _inside("tall_box", "src_right")) == {
        "x": box["x"] + box["w"] / 2,
        "y": box["y"] + (box["h"] - shown_h) / 2,
        "w": box["w"] / 2,
        "h": shown_h,
    }


def test_a_containers_border_is_taken_off_the_box_and_its_padding_is_not(browser) -> None:
    """The sub-page is drawn inside the container's border, over its padding:
    the box the page review measures a sub-page in (ui/page_frame.py)."""
    context, page, child = _open(browser, edit_mode=False)
    try:
        _show(page, "framed")
        child.wait_for_selector(_inside("framed_contain", "src_right"), timeout=5000)
        outer = _box(child, '[data-element-id="framed_fill"]')
        assert outer == {"x": 64.0, "y": 40.0, "w": 768.0, "h": 240.0}
        inner = {
            "x": outer["x"] + BORDER_PX, "y": outer["y"] + BORDER_PX,
            "w": outer["w"] - 2 * BORDER_PX, "h": outer["h"] - 2 * BORDER_PX,
        }
        assert _box(child, _inside("framed_fill", "src_right")) == {
            **inner, "x": inner["x"] + inner["w"] / 2, "w": inner["w"] / 2,
        }

        outer = _box(child, '[data-element-id="framed_contain"]')
        assert outer == {"x": 896.0, "y": 40.0, "w": 320.0, "h": 640.0}
        inner_w, inner_h = outer["w"] - 2 * BORDER_PX, outer["h"] - 2 * BORDER_PX
        shown_h = round(inner_w * REF_H / REF_W, 1)
        assert _box(child, _inside("framed_contain", "src_right")) == {
            "x": outer["x"] + BORDER_PX + inner_w / 2,
            "y": round(outer["y"] + BORDER_PX + (inner_h - shown_h) / 2, 1),
            "w": inner_w / 2,
            "h": shown_h,
        }
    finally:
        context.close()


def test_a_switch_changes_the_container_it_names_and_no_other(glass) -> None:
    _broadcast(glass, {"type": "ui.subpage", "container_id": "wide_box", "page_id": "camera"})
    glass.wait_for_selector(_inside("wide_box", "cam_title"), timeout=5000)
    assert glass.locator(_inside("wide_box", "src_right")).count() == 0
    assert glass.locator(_inside("tall_box", "src_right")).count() == 1
    # The sub-page switched in is laid out in the box, as the default was.
    box = _box(glass, '[data-element-id="wide_box"]')
    assert _box(glass, _inside("wide_box", "cam_title")) == {
        "x": box["x"], "y": box["y"], "w": box["w"], "h": box["h"] / 2,
    }


def test_a_sub_pages_own_background_covers_a_box_it_fills(glass) -> None:
    """The colour is on a box the size of the container, and the sub-page's
    control is laid out in that box: the bottom half of it."""
    _broadcast(glass, {"type": "ui.subpage", "container_id": "wide_box", "page_id": "lighting"})
    glass.wait_for_selector(_inside("wide_box", "lit_title"), timeout=5000)
    box = _box(glass, '[data-element-id="wide_box"]')
    assert _painted(glass, "wide_box") == [{"colour": "rgb(124, 45, 18)", **box}]
    assert _box(glass, _inside("wide_box", "lit_title")) == {
        "x": box["x"], "y": box["y"] + box["h"] / 2, "w": box["w"], "h": box["h"] / 2,
    }


def test_a_sub_pages_own_background_covers_the_screens_shape_and_no_more(glass) -> None:
    """In a box of another shape the colour stops where the sub-page does."""
    _broadcast(glass, {"type": "ui.subpage", "container_id": "tall_box", "page_id": "lighting"})
    glass.wait_for_selector(_inside("tall_box", "lit_title"), timeout=5000)
    box = _box(glass, '[data-element-id="tall_box"]')
    shown_h = box["w"] * REF_H / REF_W
    shown = {"x": box["x"], "y": box["y"] + (box["h"] - shown_h) / 2, "w": box["w"], "h": shown_h}
    assert _painted(glass, "tall_box") == [{"colour": "rgb(124, 45, 18)", **shown}]
    assert _box(glass, _inside("tall_box", "lit_title")) == {
        "x": shown["x"], "y": shown["y"] + shown_h / 2, "w": shown["w"], "h": shown_h / 2,
    }


def test_a_sub_pages_gradient_is_drawn_behind_its_controls(glass) -> None:
    """The control is what is on top at its own centre, as on a page. The
    gradient lets touches through, so it is made to catch them here: a hit
    test then follows the order the two are painted in."""
    _broadcast(glass, {"type": "ui.subpage", "container_id": "wide_box", "page_id": "shaded"})
    glass.wait_for_selector(_inside("wide_box", "shaded_title"), timeout=5000)
    title = _box(glass, _inside("wide_box", "shaded_title"))
    on_top = glass.evaluate(
        """([x, y]) => {
            const layers = document.querySelectorAll('[data-element-id="wide_box"] .panel-page-bg-gradient');
            if (layers.length !== 1) return `${layers.length} gradient layers`;
            layers[0].style.pointerEvents = 'auto';
            const hit = document.elementFromPoint(x, y);
            return hit.closest('[data-element-id]') === hit.closest('.panel-subpage')
                ? hit.className : hit.closest('[data-element-id]').dataset.elementId;
        }""",
        [title["x"] + title["w"] / 2, title["y"] + title["h"] / 2],
    )
    assert on_top == "shaded_title"


def test_a_page_move_aimed_at_a_sub_page_moves_nothing(glass) -> None:
    _broadcast(glass, {"type": "ui.navigate", "page_id": "sources"})
    glass.wait_for_timeout(200)
    assert glass.evaluate("() => window.__openavcPanel.currentPage") == "main"
    assert glass.locator('[data-element-id="wide_box"]').count() == 1


def test_a_master_is_drawn_on_the_page_and_never_inside_a_container(glass) -> None:
    assert glass.locator('[data-element-id="nav_bar"]').count() == 1
    assert glass.locator('.panel-subpage [data-element-id="nav_bar"]').count() == 0


def test_the_canvas_draws_a_sub_page_flat_with_no_master_on_it(canvas) -> None:
    page, child = canvas
    _show(page, "sources")
    child.wait_for_selector('[data-element-id="src_right"]', timeout=5000)
    assert _box(child, '[data-element-id="src_right"]') == {
        "x": REF_W / 2, "y": 0.0, "w": REF_W / 2, "h": float(REF_H),
    }
    assert child.locator('[data-element-id="nav_bar"]').count() == 0

    _show(page, "main")
    child.wait_for_selector('[data-element-id="nav_bar"]', timeout=5000)
    assert child.locator(_inside("wide_box", "src_right")).count() == 1
