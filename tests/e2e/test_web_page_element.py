"""A Web Page element, in a real browser, on a real server, showing a real page.

A Web Page element shows a page from another address in a box. Everything it
promises is something only a browser can answer: that the page in the box is
walled off from the panel, that it stays walled off when it sends the box on
to this system's own address, that the part of the page a programmer chose is
the part that shows, that a finger lands on the page where it was aimed, and
that a page somebody is using keeps the panel awake. The jsdom half
(``tests/test_web_frame.py``) says what the panel writes; this says what a
browser then does with it.

Each test boots a real server and opens its real panel or Programmer. The
page shown is a throwaway server on a port of its own (``Elsewhere``): another
port on the same computer is another address.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urlparse

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Frame, Page, expect  # noqa: E402

READY_TIMEOUT = 20_000
EXPECT_TIMEOUT = 10_000

# Every test boots its own server on a free port and opens its own page: a
# parallel run spreads them (tests/conftest.py).
XDIST_SPREAD = True

OWN_ADDRESS = "This is the OpenAVC system's own address, which a Web Page element does not show."
MOVED_HERE = "This page moved to the OpenAVC system's own address, which a Web Page element does not show."
NOT_WEB = "This URL cannot be shown. A Web Page URL starts with http:// or https://."

#: The sign-in the Programmer keeps for its session, where a page running as
#: this system's own could read it.
SESSION_KEY = "openavc.programmer.session"

CELL = 100

#: A page of numbered squares, a hundred pixels each, twenty across and thirty
#: down. It says which square was touched, and where.
GRID = """<!DOCTYPE html>
<html><head><title>Camera</title><style>
  html, body { margin: 0; }
  body { position: relative; width: 2000px; height: 3000px; background: #fff; }
  .cell { position: absolute; width: 100px; height: 100px; box-sizing: border-box;
          border: 1px solid #999; font: 12px sans-serif; }
</style></head><body><script>
  window.__hits = [];
  for (let r = 0; r < 30; r++) for (let c = 0; c < 20; c++) {
    const cell = document.createElement('div');
    cell.className = 'cell';
    cell.id = 'r' + r + 'c' + c;
    cell.textContent = cell.id;
    cell.style.left = (c * 100) + 'px';
    cell.style.top = (r * 100) + 'px';
    document.body.appendChild(cell);
  }
  document.addEventListener('click', (e) => window.__hits.push([e.target.id, e.clientX, e.clientY]));
</script></body></html>
"""

#: A page that fits itself to its window, the way a device's own page built as
#: an app does: a list that takes the room there is and a footer along the
#: window's bottom edge.
APP = """<!DOCTYPE html>
<html><head><title>Amplifier</title><style>
  html, body { margin: 0; height: 100%; }
  body { display: flex; flex-direction: column; font: 14px sans-serif; }
  #list { flex: 1; overflow: hidden; background: #fff; }
  #tile { margin: 150px 0 0 20px; width: 360px; height: 150px; background: #cde; }
  #foot { height: 60px; background: #333; color: #fff; }
</style></head><body><div id="list"><div id="tile">Channel 1</div></div><div id="foot">Footer</div></body></html>
"""

#: A page that tries what a page running as this system's own could do: reach
#: the page it is shown in, and read the Programmer's sign-in.
HOSTILE = """<!DOCTYPE html>
<html><body><script>
  const out = { ran: true, origin: window.origin };
  try { parent.document.title = 'TAKEN'; out.reachedParent = true; } catch (e) { out.reachedParent = false; }
  try { out.signIn = sessionStorage.getItem('%s'); } catch (e) { out.signIn = 'refused'; }
  try { out.parentSignIn = parent.sessionStorage.getItem('%s'); } catch (e) { out.parentSignIn = 'refused'; }
  window.__out = out;
  document.body.textContent = 'hostile page';
</script></body></html>
""" % (SESSION_KEY, SESSION_KEY)


#: The pages at the other address that are the same for every caller.
PAGES = {
    "/grid": GRID,
    "/app": APP,
    "/other": "<!DOCTYPE html><title>Other</title><body>other page</body>",
    # Takes the focus from the panel over and over, with nobody touching it.
    "/focus": (
        "<!DOCTYPE html><body><input id=scan><script>setInterval(() => {"
        " try { parent.focus(); } catch (e) {} window.focus(); document.getElementById('scan').focus();"
        " }, 200)</script></body>"
    ),
}


class Elsewhere:
    """Another address: pages on a port of their own, and how often each was asked for."""

    def __init__(self) -> None:
        self.asked: Counter[str] = Counter()
        # Where each onward address sends its caller, by the number in the
        # address: the page is told where to go by the test, never by a request.
        self._onward: dict[str, str] = {}
        elsewhere = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _send(self, body: str, status: int = 200, headers: dict[str, str] | None = None) -> None:
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                url = urlparse(self.path)
                to = elsewhere._onward.get(url.query, "")
                elsewhere.asked[url.path] += 1
                if url.path in PAGES:
                    return self._send(PAGES[url.path])
                if url.path == "/redirect":
                    return self._send("", 302, {"Location": to})
                if url.path == "/script":
                    return self._send(
                        f"<!DOCTYPE html><body>moving<script>setTimeout(() => location.replace({json.dumps(to)}), 50)"
                        "</script></body>"
                    )
                if url.path == "/link":
                    return self._send(
                        f'<!DOCTYPE html><body style="margin:0"><a id="go" href="{to}" '
                        'style="display:block;width:300px;height:200px">go</a></body>'
                    )
                self._send("not found", 404)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def via(self, way: str, to: str) -> str:
        """An address here that sends whoever opens it on to ``to``."""
        number = str(len(self._onward))
        self._onward[number] = to
        return f"{self.base}/{way}?{number}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def elsewhere():
    server = Elsewhere()
    yield server
    server.close()


def _landscape(placements: dict) -> list[dict]:
    return [{
        "id": "landscape", "orientation": "landscape", "primary": True,
        "placements": placements, "hidden": [],
    }]


#: Where the Web Page element sits on its page: 40% across, 50% down.
BOX = {"x": 10, "y": 10, "w": 40, "h": 50}


def _project(web: dict, *, settings: dict | None = None, variables: list[dict] | None = None) -> dict[str, Any]:
    """A home page, and a page holding one Web Page element, ``cam``."""
    return {
        "openavc_version": "0.19.0", "devices": [], "macros": [],
        "variables": variables or [],
        "ui": {
            "settings": {"theme_id": "dark-default", **(settings or {})},
            "master_elements": [], "page_groups": [],
            "pages": [
                {
                    "id": "main", "name": "Main", "page_type": "page",
                    "layouts": _landscape({"cam": BOX, "title": {"x": 60, "y": 10, "w": 30, "h": 10}}),
                    "elements": [
                        {"id": "cam", "type": "web", **web},
                        {"id": "title", "type": "label", "text": "Camera page"},
                    ],
                },
                {
                    "id": "home", "name": "Home", "page_type": "page",
                    "layouts": _landscape({"home_title": {"x": 10, "y": 10, "w": 30, "h": 10}}),
                    "elements": [{"id": "home_title", "type": "label", "text": "Home"}],
                },
            ],
        },
    }


def _open_panel(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{base_url}/panel/", wait_until="domcontentloaded")
    page.locator('[data-element-id="cam"]').wait_for(state="visible", timeout=READY_TIMEOUT)


def _shown(page: Page, address: str) -> Frame:
    """The frame showing ``address`` (its start), once its document is there."""
    deadline = time.monotonic() + EXPECT_TIMEOUT / 1000
    while time.monotonic() < deadline:
        for frame in page.frames:
            if frame.url.startswith(address):
                frame.wait_for_load_state("load")
                return frame
        page.wait_for_timeout(50)
    raise AssertionError(f"nothing on screen shows {address}; frames: {[f.url for f in page.frames]}")


def _box(page: Page) -> dict[str, float]:
    box = page.locator('[data-element-id="cam"]').bounding_box()
    assert box, "the Web Page element is not on screen"
    return box


def _says(page: Page, words: str) -> None:
    """The element shows no page, and says why in its box."""
    box = page.locator('[data-element-id="cam"]')
    expect(box.locator(".web-note")).to_have_text(words, timeout=EXPECT_TIMEOUT)
    expect(box.locator("iframe")).to_have_count(0)


def _set(page: Page, base_url: str, key: str, value: Any) -> None:
    answer = page.request.put(f"{base_url}/api/state/{key}", data={"value": value})
    assert answer.ok, answer.text()


def _eventually(check: Callable[[], bool], why: str, timeout: float = EXPECT_TIMEOUT / 1000) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError(why)


# ---------------------------------------------------------------------------
# The page is shown, and walled off
# ---------------------------------------------------------------------------


def test_a_page_at_another_address_is_shown_and_reaches_nothing(server_factory, elsewhere, page: Page) -> None:
    handle = server_factory(project_overrides=_project({"url": f"{elsewhere.base}/grid"}))
    _open_panel(page, handle.base_url)

    shown = _shown(page, f"{elsewhere.base}/grid")
    assert shown.locator("#r0c0").inner_text() == "r0c0"
    # With no part chosen the page is drawn at the box's own size.
    box = _box(page)
    assert shown.evaluate("() => [innerWidth, innerHeight]") == [round(box["width"]), round(box["height"])]
    # The page cannot reach the panel it is shown in.
    assert shown.evaluate("() => { try { return !!parent.document; } catch (e) { return false; } }") is False
    # ...and the panel says nothing to it and gives it no way to cover the screen.
    frame = page.locator('[data-element-id="cam"] iframe')
    assert frame.get_attribute("sandbox") == "allow-scripts"
    assert frame.get_attribute("allowfullscreen") is None
    # Nor can it open a panel connection of its own to this system, though
    # the browser showing it is on this computer.
    closed_with = shown.evaluate(
        """(url) => new Promise((resolve) => {
            const socket = new WebSocket(url);
            socket.onclose = (event) => resolve(event.code);
            setTimeout(() => resolve('still open'), 5000);
        })""",
        handle.base_url.replace("http", "ws", 1) + "/ws?client=panel",
    )
    assert closed_with == 4015


# ---------------------------------------------------------------------------
# This system's own address is never shown
# ---------------------------------------------------------------------------


def test_this_systems_own_address_is_refused_from_the_key_and_the_override(
    server_factory, elsewhere, page: Page,
) -> None:
    """The element's own URL is the page elsewhere throughout; the address a
    key holds and the one a macro sets are refused by the same check."""
    handle = server_factory(project_overrides=_project(
        {"url": f"{elsewhere.base}/grid", "sandbox_permissions": ["allow-same-origin"],
         "bindings": {"show": {"value": {"key": "var.cam_page"}}}},
        variables=[{"id": "cam_page", "type": "string", "default": ""}],
    ))
    port = urlparse(handle.base_url).port
    _open_panel(page, handle.base_url)
    _shown(page, f"{elsewhere.base}/grid")

    # A key holding the Programmer's address.
    _set(page, handle.base_url, "var.cam_page", f"{handle.base_url}/programmer/")
    _says(page, OWN_ADDRESS)
    # Emptied, the element's own page is back.
    _set(page, handle.base_url, "var.cam_page", "")
    _shown(page, f"{elsewhere.base}/grid")

    # A macro's override, by this computer's other name for itself.
    _set(page, handle.base_url, "ui.cam.url", f"http://localhost:{port}/panel/")
    _says(page, OWN_ADDRESS)
    # Something that is no web address at all is refused too.
    _set(page, handle.base_url, "ui.cam.url", "javascript:alert(1)")
    _says(page, NOT_WEB)
    # Another page elsewhere is shown.
    _set(page, handle.base_url, "ui.cam.url", f"{elsewhere.base}/other")
    assert _shown(page, f"{elsewhere.base}/other").locator("body").inner_text() == "other page"

    assert page.locator("body").count() == 1 and page.title() != "TAKEN"


def test_this_systems_own_address_in_the_elements_url_is_refused(server_factory, elsewhere, page: Page) -> None:
    handle = server_factory(project_overrides=_project(
        {"url": f"{elsewhere.base}/grid", "sandbox_permissions": ["allow-same-origin"]},
    ))
    _open_panel(page, handle.base_url)
    _shown(page, f"{elsewhere.base}/grid")

    # The project saved again with the element pointed at this system.
    answer = page.request.get(f"{handle.base_url}/api/project")
    project = answer.json()
    project.pop("_etag", None)
    project["ui"]["pages"][0]["elements"][0]["url"] = f"{handle.base_url}/programmer/"
    saved = page.request.put(
        f"{handle.base_url}/api/project",
        headers={"If-Match": answer.headers["etag"], "Content-Type": "application/json"},
        data=json.dumps(project),
    )
    assert saved.ok, saved.text()

    _says(page, OWN_ADDRESS)


@pytest.mark.parametrize("way", ["redirect", "script", "link"])
def test_a_page_that_moves_the_box_to_this_systems_own_address_is_taken_down(
    server_factory, elsewhere, page: Page, way: str,
) -> None:
    """The address check sees only the address the box was given. A page at
    another address can send the box on afterwards: a redirect, a script, a
    link somebody presses. With the page allowed its own sign-in, what
    arrives would run as this system's own page. The panel takes it down."""
    handle = server_factory(project_overrides=_project({
        "sandbox_permissions": ["allow-same-origin"],
        "url": "PLACEHOLDER",
    }))
    target = f"{handle.base_url}/api/status"
    _retarget(page, handle.base_url, elsewhere.via(way, target))
    _open_panel(page, handle.base_url)
    if way == "link":
        _shown(page, f"{elsewhere.base}/link").locator("#go").click()

    _says(page, MOVED_HERE)
    assert not [frame.url for frame in page.frames if frame.url.startswith(target)]


@pytest.mark.parametrize("way", ["redirect", "script", "link"])
def test_a_custom_control_file_the_box_is_moved_to_stays_walled_off(
    server_factory, elsewhere, page: Page, way: str,
) -> None:
    """A file in the project's ui/ folder is the one page at this system's
    address somebody else may have written. Sent there, the box shows a page
    that is from no address at all: it runs, and reaches neither the panel
    nor a sign-in kept at this address."""
    handle = server_factory(project_overrides=_project({
        "sandbox_permissions": ["allow-same-origin"],
        "url": "PLACEHOLDER",
    }))
    ui_dir = handle.project_path.parent / "ui"
    ui_dir.mkdir(exist_ok=True)
    (ui_dir / "hostile.html").write_text(HOSTILE, encoding="utf-8")
    target = f"{handle.base_url}/api/projects/default/ui/hostile.html"
    _retarget(page, handle.base_url, elsewhere.via(way, target))

    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")
    page.evaluate("(key) => sessionStorage.setItem(key, 'SIGNED-IN')", SESSION_KEY)
    page.locator('[data-element-id="cam"]').wait_for(state="visible", timeout=READY_TIMEOUT)
    if way == "link":
        _shown(page, f"{elsewhere.base}/link").locator("#go").click()

    out = _shown(page, target).evaluate("() => window.__out")
    assert out == {
        "ran": True, "origin": "null", "reachedParent": False,
        "signIn": "refused", "parentSignIn": "refused",
    }
    assert page.title() != "TAKEN"
    assert page.evaluate("(key) => sessionStorage.getItem(key)", SESSION_KEY) == "SIGNED-IN"


def test_a_custom_control_file_opened_on_its_own_is_from_no_address(server_factory, page: Page) -> None:
    """Opened in a tab, with nothing around it to box it."""
    handle = server_factory(project_overrides=_project({"url": ""}))
    ui_dir = handle.project_path.parent / "ui"
    ui_dir.mkdir(exist_ok=True)
    (ui_dir / "hostile.html").write_text(HOSTILE, encoding="utf-8")

    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")
    page.evaluate("(key) => sessionStorage.setItem(key, 'SIGNED-IN')", SESSION_KEY)
    page.goto(f"{handle.base_url}/api/projects/default/ui/hostile.html")

    out = page.evaluate("() => window.__out")
    assert out["ran"] is True and out["origin"] == "null" and out["signIn"] == "refused"


def _retarget(page: Page, base_url: str, address: str) -> None:
    """Save the project with the Web Page element showing ``address``: the
    server's own port is not known until it has started."""
    answer = page.request.get(f"{base_url}/api/project")
    project = answer.json()
    project.pop("_etag", None)
    project["ui"]["pages"][0]["elements"][0]["url"] = address
    saved = page.request.put(
        f"{base_url}/api/project",
        headers={"If-Match": answer.headers["etag"], "Content-Type": "application/json"},
        data=json.dumps(project),
    )
    assert saved.ok, saved.text()


# ---------------------------------------------------------------------------
# The part of the page a programmer chose is the part that shows
# ---------------------------------------------------------------------------


def _cell_at(frame: Frame, hit: int = -1) -> str:
    return frame.evaluate("(i) => window.__hits.at(i)?.[0] ?? null", hit)


def test_page_width_draws_the_page_that_wide_and_fits_it_to_the_box(server_factory, elsewhere, page: Page) -> None:
    handle = server_factory(project_overrides=_project({"url": f"{elsewhere.base}/grid", "web_page_width": 2000}))
    _open_panel(page, handle.base_url)
    shown = _shown(page, f"{elsewhere.base}/grid")
    box = _box(page)
    scale = box["width"] / 2000

    # The page lays itself out 2000 wide: all twenty squares across are there.
    assert shown.evaluate("() => innerWidth") == 2000
    last = shown.locator("#r0c19").bounding_box()
    assert last["x"] + last["width"] == pytest.approx(box["x"] + box["width"], abs=1.5)
    assert last["width"] == pytest.approx(CELL * scale, abs=1)
    # ...and the box shows as far down as its own height reaches at that size.
    assert shown.evaluate("() => innerHeight") == pytest.approx(box["height"] / scale, abs=1)


def test_zoom_and_position_choose_the_rectangle_and_a_press_lands_where_it_is_aimed(
    server_factory, elsewhere, page: Page,
) -> None:
    """1200 wide, twice the size, starting 300 across and 500 down."""
    handle = server_factory(project_overrides=_project({
        "url": f"{elsewhere.base}/grid",
        "web_page_width": 1200, "web_zoom": 200, "web_left": 300, "web_top": 500,
    }))
    _open_panel(page, handle.base_url)
    shown = _shown(page, f"{elsewhere.base}/grid")
    box = _box(page)
    scale = box["width"] / 1200 * 2

    # The square at (300, 500) on the page is in the box's top-left corner.
    corner = shown.locator("#r5c3").bounding_box()
    assert (corner["x"], corner["y"]) == (pytest.approx(box["x"], abs=1), pytest.approx(box["y"], abs=1))
    assert corner["width"] == pytest.approx(CELL * scale, abs=1)
    # What is left of it and above it is cut off, not drawn over the page.
    hidden = shown.locator("#r4c2").bounding_box()
    assert hidden["x"] + hidden["width"] <= box["x"] + 1 and hidden["y"] + hidden["height"] <= box["y"] + 1
    at = page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y)?.closest('[data-element-id]')?.dataset.elementId ?? null",
        [box["x"] - 5, box["y"] - 5],
    )
    assert at != "cam"

    # A press lands on the square under it, at the point on the page under it.
    for dx, dy in ((10, 10), (box["width"] - 10, box["height"] - 10), (box["width"] / 2, box["height"] / 3)):
        page.mouse.click(box["x"] + dx, box["y"] + dy)
        on_page_x, on_page_y = 300 + dx / scale, 500 + dy / scale
        cell, x, y = shown.evaluate("() => window.__hits.at(-1)")
        assert cell == f"r{int(on_page_y // CELL)}c{int(on_page_x // CELL)}"
        assert (x, y) == (pytest.approx(on_page_x, abs=1.5), pytest.approx(on_page_y, abs=1.5))


def test_a_finger_lands_where_it_is_aimed_on_a_zoomed_page(server_factory, elsewhere, browser) -> None:
    handle = server_factory(project_overrides=_project({
        "url": f"{elsewhere.base}/grid",
        "web_page_width": 1200, "web_zoom": 200, "web_left": 300, "web_top": 500,
    }))
    context = browser.new_context(has_touch=True, viewport={"width": 1280, "height": 800})
    try:
        page = context.new_page()
        _open_panel(page, handle.base_url)
        shown = _shown(page, f"{elsewhere.base}/grid")
        box = _box(page)
        scale = box["width"] / 1200 * 2

        page.touchscreen.tap(box["x"] + 10, box["y"] + 10)
        _eventually(lambda: _cell_at(shown) == "r5c3", "the first tap never reached the page")
        page.touchscreen.tap(box["x"] + box["width"] - 10, box["y"] + box["height"] - 10)
        far_x, far_y = 300 + (box["width"] - 10) / scale, 500 + (box["height"] - 10) / scale
        want = f"r{int(far_y // CELL)}c{int(far_x // CELL)}"
        _eventually(lambda: _cell_at(shown) == want, f"the far tap landed on {_cell_at(shown)}, not {want}")
    finally:
        context.close()


def test_left_stops_at_the_pages_right_edge(server_factory, elsewhere, page: Page) -> None:
    """At twice the size half the width shows, so 600 across is as far as
    there is to go: more than that would show blank space."""
    handle = server_factory(project_overrides=_project({
        "url": f"{elsewhere.base}/grid",
        "web_page_width": 1200, "web_zoom": 200, "web_left": 5000,
    }))
    _open_panel(page, handle.base_url)
    shown = _shown(page, f"{elsewhere.base}/grid")
    box = _box(page)

    edge = shown.locator("#r0c11").bounding_box()
    assert edge["x"] + edge["width"] == pytest.approx(box["x"] + box["width"], abs=1.5)


def test_a_page_that_fits_its_window_puts_its_footer_in_the_box_until_it_is_given_a_height(
    server_factory, elsewhere, page: Page,
) -> None:
    """The frame is the page's window, and with no Page Height it ends where
    the box does: a page that keeps a footer at the bottom of its window draws
    it across the bottom of the part that was chosen. A Page Height makes the
    window that tall, and the footer is at its bottom, below the box. The part
    of the page in the box starts where it did."""
    chosen = {"url": f"{elsewhere.base}/app", "web_page_width": 1200, "web_zoom": 200, "web_top": 100}
    as_tall_as_the_box = server_factory(project_overrides=_project(chosen))
    _open_panel(page, as_tall_as_the_box.base_url)
    shown = _shown(page, f"{elsewhere.base}/app")
    box = _box(page)
    foot = shown.locator("#foot").bounding_box()
    assert foot["y"] + foot["height"] == pytest.approx(box["y"] + box["height"], abs=1.5)
    tile_before = shown.locator("#tile").bounding_box()

    given_a_height = server_factory(project_overrides=_project({**chosen, "web_page_height": 1400}))
    _open_panel(page, given_a_height.base_url)
    shown = _shown(page, f"{elsewhere.base}/app")
    box = _box(page)
    assert shown.evaluate("() => innerHeight") == 1400
    foot = shown.locator("#foot").bounding_box()
    assert foot["y"] >= box["y"] + box["height"], "the footer is still in the box"
    # The footer is cut off with the rest of the page below the box, not drawn over the panel.
    under = page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y)?.closest('[data-element-id]')?.dataset.elementId ?? null",
        [box["x"] + 20, box["y"] + box["height"] + 5],
    )
    assert under != "cam"
    tile = shown.locator("#tile").bounding_box()
    assert (tile["x"], tile["y"]) == (pytest.approx(tile_before["x"], abs=1), pytest.approx(tile_before["y"], abs=1))


# ---------------------------------------------------------------------------
# Scrolling, locked and free, and an address that names a spot on the page
# ---------------------------------------------------------------------------


def _scrolled(frame: Frame) -> list[float]:
    return frame.evaluate("() => [scrollX, scrollY]")


def _drag_up(page: Page, x: float, y: float) -> None:
    """A finger put down and dragged 150 pixels up the screen, the way a page
    is scrolled: each touch sent as a screen sends it."""
    session = page.context.new_cdp_session(page)
    session.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    for step in range(1, 16):
        session.send("Input.dispatchTouchEvent", {
            "type": "touchMove", "touchPoints": [{"x": x, "y": y - step * 10}],
        })
        page.wait_for_timeout(16)
    session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


@pytest.mark.parametrize("locked", [False, True])
@pytest.mark.parametrize("with_what", ["the wheel", "a finger"])
def test_the_page_scrolls_unless_it_is_locked(
    server_factory, elsewhere, browser, locked: bool, with_what: str,
) -> None:
    web = {"url": f"{elsewhere.base}/grid", "web_page_width": 1200}
    if locked:
        web["web_scroll_lock"] = True
    handle = server_factory(project_overrides=_project(web))
    context = browser.new_context(has_touch=True, viewport={"width": 1280, "height": 800})
    try:
        page = context.new_page()
        _open_panel(page, handle.base_url)
        shown = _shown(page, f"{elsewhere.base}/grid")
        box = _box(page)
        middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)

        if with_what == "the wheel":
            page.mouse.move(*middle)
            page.mouse.wheel(0, 600)
        else:
            _drag_up(page, *middle)
        page.wait_for_timeout(500)

        if locked:
            assert _scrolled(shown) == [0, 0]
        else:
            assert _scrolled(shown)[1] > 0
        # Either way the panel itself has not moved under the page.
        assert page.evaluate("() => [scrollX, scrollY]") == [0, 0]
    finally:
        context.close()


@pytest.mark.parametrize("locked", [False, True])
def test_an_address_ending_in_a_name_opens_at_that_spot(server_factory, elsewhere, page: Page, locked: bool) -> None:
    """``#r20c0`` is the square two thousand pixels down the page."""
    web = {"url": f"{elsewhere.base}/grid#r20c0", "web_page_width": 1200}
    if locked:
        web["web_scroll_lock"] = True
    handle = server_factory(project_overrides=_project(web))
    _open_panel(page, handle.base_url)
    shown = _shown(page, f"{elsewhere.base}/grid")
    box = _box(page)

    _eventually(lambda: _scrolled(shown) == [0, 2000], f"the page opened at {_scrolled(shown)}")
    named = shown.locator("#r20c0").bounding_box()
    assert (named["x"], named["y"]) == (pytest.approx(box["x"], abs=1), pytest.approx(box["y"], abs=1))
    # The panel was not scrolled to bring it into view.
    assert page.evaluate("() => [scrollX, scrollY]") == [0, 0]


# ---------------------------------------------------------------------------
# Somebody using the page is somebody at the panel
# ---------------------------------------------------------------------------


#: Written into the panel's own page before it loads: which page the panel is
#: on, four times a second. Reading the panel from the test would do it no
#: good: a browser counts a test's read of a page as somebody using it.
RECORD_THE_PAGE_SHOWN = """
if (window.top === window) {
  window.__shown = [];
  setInterval(() => {
    const panel = window.__openavcPanel;
    window.__shown.push([Date.now(), panel ? panel.currentPage : null]);
  }, 250);
}
"""

IDLE_SECONDS = 3


def test_presses_inside_the_page_keep_the_panel_from_going_idle(server_factory, elsewhere, page: Page) -> None:
    """The page takes every press itself, so the panel hears none of them. It
    still must not go back to its idle page under somebody's finger, and it
    still must once they have gone."""
    handle = server_factory(project_overrides=_project(
        {"url": f"{elsewhere.base}/grid"},
        settings={"idle_timeout_seconds": IDLE_SECONDS, "idle_page": "home"},
    ))
    page.add_init_script(RECORD_THE_PAGE_SHOWN)
    _open_panel(page, handle.base_url)
    shown = _shown(page, f"{elsewhere.base}/grid")
    box = _box(page)

    # Fifteen seconds of presses, each inside the page. Nothing is read from
    # the panel until they are over. Opening the panel above counts as use for
    # about five seconds, so anything under ten proves nothing.
    presses = 10
    for press in range(presses):
        page.mouse.click(box["x"] + 20 + press * 10, box["y"] + 20)
        page.wait_for_timeout(1500)
    last_press = time.time() * 1000 - 1500
    # Then nobody: long enough for the browser to stop counting the last
    # press, for the panel to ask once more, and for the timeout itself.
    page.wait_for_timeout((5 + 2 + IDLE_SECONDS + 3) * 1000)

    record = page.evaluate("() => window.__shown")
    assert shown.is_detached() or shown.evaluate("() => window.__hits.length") == presses
    during = {where for at, where in record if where and at <= last_press}
    assert during == {"main"}, f"the panel left the page with somebody pressing in it: {during}"
    went_idle = [at for at, where in record if where == "home"]
    assert went_idle, "the panel never went idle once the presses stopped"
    assert went_idle[0] - last_press >= IDLE_SECONDS * 1000 - 500, (
        "the panel went idle sooner after the last press than its timeout"
    )


def test_a_page_that_takes_the_focus_by_itself_does_not_hold_the_panel(
    server_factory, elsewhere, page: Page,
) -> None:
    """The window losing focus to the frame is a sign of somebody only while
    the browser also says somebody touched something: a page can move the
    focus by itself, and one that keeps doing it would hold the panel awake
    and unlocked for ever."""
    handle = server_factory(project_overrides=_project(
        {"url": f"{elsewhere.base}/focus"},
        settings={"idle_timeout_seconds": IDLE_SECONDS, "idle_page": "home"},
    ))
    page.add_init_script(RECORD_THE_PAGE_SHOWN)
    _open_panel(page, handle.base_url)
    _shown(page, f"{elsewhere.base}/focus")
    # Opening the panel counts as use for about five seconds; then nobody.
    page.wait_for_timeout((5 + 2 + IDLE_SECONDS + 3) * 1000)
    record = page.evaluate("() => window.__shown")
    assert [where for _at, where in record if where == "home"], "the page held the panel awake"


def test_a_master_keeps_its_page_running_across_page_moves(server_factory, elsewhere, page: Page) -> None:
    """A Web Page made a master element is drawn on every page, and moving
    from one to the next leaves the page in it running: asked for once."""
    project = _project({"url": f"{elsewhere.base}/other"})
    project["ui"]["master_elements"] = [{
        "id": "strip", "type": "web", "url": f"{elsewhere.base}/grid", "pages": "*",
        "placements": {"landscape": {"x": 60, "y": 70, "w": 30, "h": 25}},
    }]
    handle = server_factory(project_overrides=project)
    _open_panel(page, handle.base_url)
    _shown(page, f"{elsewhere.base}/grid")
    for to in ("home", "main", "home"):
        page.evaluate("(to) => window.__openavcPanel.handleMessage({type: 'ui.navigate', page_id: to})", to)
        _eventually(lambda: page.evaluate("() => window.__openavcPanel.currentPage") == to, f"the panel never went to {to}")
        expect(page.locator('[data-element-id="strip"] iframe')).to_have_count(1, timeout=EXPECT_TIMEOUT)
        page.wait_for_timeout(300)
    assert elsewhere.asked["/grid"] == 1, "a page move loaded the master's page again"


def test_a_page_somebody_left_is_back_at_its_own_address_after_the_idle_return(
    server_factory, elsewhere, page: Page,
) -> None:
    """Somebody follows a link inside the box, and walks away: when the panel
    goes idle the box loads its own address again, though the panel was
    already on its idle page."""
    start = elsewhere.via("link", f"{elsewhere.base}/other")
    handle = server_factory(project_overrides=_project(
        {"url": start}, settings={"idle_timeout_seconds": IDLE_SECONDS, "idle_page": "main"},
    ))
    _open_panel(page, handle.base_url)
    _shown(page, start)
    box = _box(page)
    page.mouse.click(box["x"] + 20, box["y"] + 20)
    _shown(page, f"{elsewhere.base}/other")
    assert elsewhere.asked["/link"] == 1
    # Nothing read from the panel while nobody is there: a read counts as use.
    page.wait_for_timeout((5 + 2 + IDLE_SECONDS + 3) * 1000)
    assert elsewhere.asked["/link"] == 2, "the box was not loaded at its own address again"
    assert [f.url for f in page.frames if f.url.startswith(elsewhere.base)] == [start]


# ---------------------------------------------------------------------------
# The Builder: the fields, and the canvas showing the result
# ---------------------------------------------------------------------------


def _open_builder(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1700, "height": 1050})
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=READY_TIMEOUT)
    page.locator('nav button[aria-label="UI Builder"]').click()


def _field(page: Page, label: str):
    """The input in the properties row named ``label``."""
    return page.locator("label", has_text=re.compile(f"^{re.escape(label)}$")).locator("xpath=..").locator("input")


def _held(page: Page, base_url: str, want: dict) -> None:
    """Wait until the server holds ``want`` for the Web Page element, blanks left out."""
    got: dict = {}
    for _ in range(80):
        project = page.request.get(f"{base_url}/api/project").json()
        found = next((el for el in project["ui"]["pages"][0]["elements"] if el["type"] == "web"), {})
        got = {key: value for key, value in found.items() if value not in (None, {}, [], "", False)}
        if got == want:
            return
        page.wait_for_timeout(100)
    assert got == want


def test_a_web_page_is_placed_and_set_up_in_the_builder(server_factory, elsewhere, page: Page) -> None:
    handle = server_factory(project_overrides={
        "openavc_version": "0.19.0", "devices": [], "macros": [],
        "ui": {
            "settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": _landscape({"title": {"x": 60, "y": 5, "w": 30, "h": 10}}),
                "elements": [{"id": "title", "type": "label", "text": "Camera page"}],
            }],
        },
    })
    _open_builder(page, handle.base_url)
    page.locator('[data-canvas-element="title"]').wait_for(state="visible", timeout=READY_TIMEOUT)

    # From the palette. With no address yet, the canvas says so in its box.
    page.locator('div[title^="Web Page:"]').click()
    page.locator('[data-canvas-element="web_1"]').wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    canvas = page.frame(url=re.compile(r"/panel/"))
    expect(canvas.locator('[data-element-id="web_1"] .web-note')).to_have_text(
        "Web Page (no URL set)", timeout=EXPECT_TIMEOUT,
    )

    # An address is not loaded while it is being typed, only once it is finished.
    url = _field(page, "URL")
    url.click()
    url.press_sequentially(f"{elsewhere.base}/grid", delay=10)
    page.wait_for_timeout(400)
    assert elsewhere.asked["/grid"] == 0 and not [k for k in elsewhere.asked if k != "/grid"]
    url.press("Enter")
    shown = _shown(page, f"{elsewhere.base}/grid")
    assert elsewhere.asked["/grid"] == 1

    # The part of the page shown moves on the canvas as the numbers change,
    # and the page is not loaded again for it.
    _field(page, "Page Width").fill("1200")
    _field(page, "Zoom").fill("200")
    _field(page, "From Left").fill("300")
    _field(page, "From Top").fill("500")
    _field(page, "From Top").press("Tab")
    _eventually(lambda: shown.evaluate("() => innerWidth") == 1200, "the canvas never drew the page 1200 wide")
    box = canvas.locator('[data-element-id="web_1"]').bounding_box()
    _eventually(
        lambda: abs(shown.locator("#r5c3").bounding_box()["x"] - box["x"]) < 1.5
        and abs(shown.locator("#r5c3").bounding_box()["y"] - box["y"]) < 1.5,
        "the canvas does not show the page from 300 across and 500 down",
    )
    assert elsewhere.asked["/grid"] == 1, "changing the part shown loaded the page again"

    # How far From Left goes is said under it, and a number past that is named.
    expect(page.get_by_text("From Left goes up to 600 at this Page Width and Zoom.", exact=True)).to_be_visible(
        timeout=EXPECT_TIMEOUT,
    )
    _field(page, "From Left").fill("900")
    _field(page, "From Left").press("Tab")
    expect(page.get_by_text(
        "From Left stops at 600 at this Page Width and Zoom, where the page's right edge meets the box's.", exact=True,
    )).to_be_visible(timeout=EXPECT_TIMEOUT)
    _field(page, "From Left").fill("300")
    _field(page, "From Left").press("Tab")

    # A Page Height makes the page's window that tall, on the canvas too.
    _field(page, "Page Height").fill("1600")
    _field(page, "Page Height").press("Tab")
    _eventually(lambda: shown.evaluate("() => innerHeight") == 1600, "the canvas never drew the page's window 1600 tall")
    assert elsewhere.asked["/grid"] == 1, "a Page Height loaded the page again"

    # Scrolling locked, and the page allowed to keep its sign-in.
    _field(page, "Scrolling").check()
    _field(page, "Sign-in").check()
    expect(page.get_by_text("Some device pages cannot stay signed in inside a box", exact=False)).to_be_visible(
        timeout=EXPECT_TIMEOUT,
    )

    _held(page, handle.base_url, {
        "id": "web_1", "type": "web", "url": f"{elsewhere.base}/grid",
        "web_page_width": 1200, "web_page_height": 1600, "web_zoom": 200, "web_left": 300, "web_top": 500,
        "web_scroll_lock": True, "sandbox_permissions": ["allow-same-origin"],
    })


def _two_on_a_page(server_factory, first: dict, second: dict):
    """A Builder open on a page of two controls, ``first`` and ``second``."""
    return server_factory(project_overrides={
        "openavc_version": "0.19.0", "devices": [], "macros": [],
        "ui": {
            "settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": _landscape({
                    "first": {"x": 5, "y": 5, "w": 40, "h": 40}, "second": {"x": 55, "y": 5, "w": 40, "h": 40},
                }),
                "elements": [{"id": "first", **first}, {"id": "second", **second}],
            }],
        },
    })


@pytest.mark.parametrize("field", ["ID", "URL"])
def test_what_is_typed_for_one_control_is_never_given_to_the_next(server_factory, elsewhere, page: Page, field) -> None:
    """Typing into a field, then clicking another control on the canvas: the
    canvas selects that control before the field is left, and what was typed
    goes to neither."""
    handle = _two_on_a_page(
        server_factory,
        {"type": "web", "url": f"{elsewhere.base}/grid"},
        {"type": "web", "url": f"{elsewhere.base}/other"},
    )
    _open_builder(page, handle.base_url)
    page.locator('[data-canvas-element="first"]').click()
    typed = "typed_id" if field == "ID" else "http://typed.invalid/"
    _field(page, field).fill(typed)
    page.locator('[data-canvas-element="second"]').click()
    shows = {"ID": "second", "URL": f"{elsewhere.base}/other"}[field]
    expect(_field(page, field)).to_have_value(shows)
    # Leaving the field: a click on its label, which takes no focus itself.
    page.locator("label", has_text=re.compile(f"^{field}$")).click()
    canvas_ids = page.locator("[data-canvas-element]").evaluate_all("els => els.map(e => e.dataset.canvasElement)")
    assert canvas_ids == ["first", "second"]
    for element_id, url in (("first", f"{elsewhere.base}/grid"), ("second", f"{elsewhere.base}/other")):
        page.locator(f'[data-canvas-element="{element_id}"]').click()
        expect(_field(page, "ID")).to_have_value(element_id)
        expect(_field(page, "URL")).to_have_value(url)


def test_the_builder_says_why_an_address_will_not_be_shown(server_factory, elsewhere, page: Page) -> None:
    handle = server_factory(project_overrides=_project({"url": f"{elsewhere.base}/grid"}))
    _open_builder(page, handle.base_url)
    page.locator('[data-canvas-element="cam"]').wait_for(state="visible", timeout=READY_TIMEOUT)
    page.locator('[data-canvas-element="cam"]').click(position={"x": 5, "y": 5})
    canvas = page.frame(url=re.compile(r"/panel/"))
    note = canvas.locator('[data-element-id="cam"] .web-note')

    url = _field(page, "URL")
    url.fill(f"{handle.base_url}/programmer/")
    # Under the field as it is typed, and in the box once it is written.
    expect(page.get_by_text(OWN_ADDRESS, exact=True)).to_be_visible(timeout=EXPECT_TIMEOUT)
    url.press("Enter")
    expect(note).to_have_text(OWN_ADDRESS, timeout=EXPECT_TIMEOUT)

    url.fill("camera.local/live")
    expect(page.get_by_text("A Web Page URL starts with http:// or https://.", exact=True)).to_be_visible(
        timeout=EXPECT_TIMEOUT,
    )
    url.press("Enter")
    expect(note).to_have_text(NOT_WEB, timeout=EXPECT_TIMEOUT)


def test_a_url_set_on_another_control_changes_nothing(server_factory, elsewhere, page: Page) -> None:
    """``ui.<id>.url`` is read on a Web Page element and on nothing else."""
    handle = server_factory(project_overrides=_project({"url": f"{elsewhere.base}/grid"}))
    _set(page, handle.base_url, "ui.title.url", f"{elsewhere.base}/other")
    _open_panel(page, handle.base_url)
    _shown(page, f"{elsewhere.base}/grid")

    expect(page.locator('[data-element-id="title"]')).to_have_text("Camera page")
    assert page.locator('[data-element-id="title"] iframe').count() == 0
    assert elsewhere.asked["/other"] == 0
