"""Sub-pages, built and changed the way an author does it, in the real IDE.

A real server, the Programmer loaded from it, a real mouse. Each test acts
through the screen and then asks two things: what the server now holds, and
what a panel draws. The panel half matters most for the switch itself, which
crosses every layer there is: a press in the panel, the WebSocket, the action
run on the server, the broadcast back, and the container redrawn.

Three walks:

- Build it: add a sub-page from the Add menu, place a Sub-page Container, pick
  its Default Sub-page and Fit, give a button a Show Sub-page action, then
  press that button in Preview.
- Change it: Validate names a Page Nav aimed at a sub-page; renaming a
  container carries into the action that switches it; deleting a sub-page
  takes the action that showed it, and deleting the one a container opens on
  leaves the container empty.
- A macro: add a Show Sub-page step in the macro editor, run the macro, and a
  panel open on the page switches.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Frame, Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000
EXPECT_TIMEOUT = 10_000

# Every test boots its own server on a free port and opens its own page: a
# parallel run spreads them (tests/conftest.py).
XDIST_SPREAD = True


def _landscape(placements: dict) -> list[dict]:
    return [{
        "id": "landscape", "orientation": "landscape", "primary": True,
        "placements": placements, "hidden": [],
    }]


def _subpage(page_id: str, name: str, label_id: str) -> dict[str, Any]:
    return {
        "id": page_id, "name": name, "page_type": "subpage",
        "layouts": _landscape({label_id: {"x": 0, "y": 0, "w": 100, "h": 30}}),
        "elements": [{"id": label_id, "type": "label", "text": f"{name} controls"}],
    }


def _project(main_elements: list[dict], placements: dict, macros: list[dict] | None = None) -> dict[str, Any]:
    """A page, and the two sub-pages a container on it can show."""
    return {
        "openavc_version": "0.19.0", "devices": [], "macros": macros or [],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [
                {
                    "id": "main", "name": "Main", "page_type": "page",
                    "layouts": _landscape(placements), "elements": main_elements,
                },
                _subpage("camera", "Camera", "cam_title"),
                _subpage("lighting", "Lighting", "lit_title"),
            ],
        },
    }


#: A page that already holds a container on Camera, a button that shows
#: Lighting in it, and a Page Nav aimed at a sub-page.
BUILT_ELEMENTS = [
    {"id": "show_lit", "type": "button", "label": "Lighting",
     "bindings": {"do": {"press": [{"action": "ui.subpage", "container": "media_box", "page": "lighting"}]}}},
    {"id": "go_cam", "type": "page_nav", "label": "Go", "target_page": "camera"},
    {"id": "media_box", "type": "subpage_container", "default_page": "camera"},
]
BUILT_PLACEMENTS = {
    "show_lit": {"x": 5, "y": 5, "w": 20, "h": 12},
    "go_cam": {"x": 5, "y": 25, "w": 20, "h": 12},
    "media_box": {"x": 30, "y": 5, "w": 60, "h": 60},
}


def _open_ide(page: Page, base_url: str, view: str) -> None:
    page.set_viewport_size({"width": 1700, "height": 1050})
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.locator(f'nav button[aria-label="{view}"]').click()


def _panel_frame(page: Page) -> Frame:
    """The panel the Builder embeds: its design canvas, or its Preview.

    Waited for. Preview puts a new frame in the canvas's place, and a new frame
    has no address until its document arrives.
    """
    deadline = time.monotonic() + EXPECT_TIMEOUT / 1000
    while time.monotonic() < deadline:
        frame = page.frame(url=re.compile(r"/panel/"))
        if frame is not None:
            return frame
        page.wait_for_timeout(50)
    raise AssertionError("The Builder never showed a panel.")


def _inside(container: str, element: str) -> str:
    return f'[data-element-id="{container}"] [data-element-id="{element}"]'


def _pick(page: Page, placeholder: str, option: str) -> None:
    """Choose a row of a searchable list, opened by the words it shows now."""
    page.get_by_text(placeholder, exact=True).click()
    page.get_by_role("option", name=option).click()


def _choose(page: Page, label: str) -> None:
    """Choose `label` in the plain list that offers it."""
    page.locator("select").filter(
        has=page.locator("option", has_text=label)
    ).select_option(label=label)


def _held(page: Page, base_url: str, read: Callable[[dict], Any], want: Any) -> None:
    """Wait until the project the server holds reads as `want`. The Builder
    saves an edit two seconds after it."""
    got = None
    for _ in range(80):
        got = read(page.request.get(f"{base_url}/api/project").json())
        if got == want:
            return
        page.wait_for_timeout(100)
    assert got == want


def _main_element(element_id: str) -> Callable[[dict], dict]:
    """What the server holds for a control on the main page, blanks left out."""
    def read(project: dict) -> dict:
        elements = project["ui"]["pages"][0]["elements"]
        found = next((el for el in elements if el["id"] == element_id), {})
        return {key: value for key, value in found.items() if value not in (None, {}, [], "", False)}
    return read


def test_a_container_is_built_and_a_button_switches_it(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project(
        [{"id": "show_lit", "type": "button", "label": "Lighting"}],
        {"show_lit": {"x": 5, "y": 5, "w": 20, "h": 12}},
    ))
    _open_ide(page, handle.base_url, "UI Builder")
    page.locator('[data-canvas-element="show_lit"]').wait_for(state="visible", timeout=RAIL_TIMEOUT)

    # The Add menu makes a sub-page, and its tab says what it is.
    page.locator('button[title="Add page, overlay, sidebar, or sub-page"]').click()
    page.get_by_role("button", name="Sub-page", exact=True).click()
    expect(page.locator('div[title^="Sub-page 1 (sub-page)"]')).to_be_visible(timeout=EXPECT_TIMEOUT)

    # A container from the palette, on the main page. The canvas marks its box.
    page.locator('div[title^="Main:"]').click()
    page.locator('div[title^="Sub-page Container:"]').click()
    box = page.locator('[data-canvas-element="subpage_container_1"]')
    expect(box).to_have_text("sub-page container", timeout=EXPECT_TIMEOUT)

    # Its Default Sub-page is drawn in it on the canvas at once.
    _pick(page, "None (starts empty)", "Camera")
    canvas = _panel_frame(page)
    canvas.wait_for_selector(_inside("subpage_container_1", "cam_title"), timeout=EXPECT_TIMEOUT)
    _choose(page, "Keep the screen's shape")

    # The button shows the other sub-page in it.
    page.locator('[data-canvas-element="show_lit"]').click()
    page.get_by_text("Press Action", exact=True).click()
    _choose(page, "Show Sub-page")
    _pick(page, "Select container...", "subpage_container_1")
    _pick(page, "Select sub-page...", "Lighting")

    _held(page, handle.base_url, _main_element("subpage_container_1"), {
        "id": "subpage_container_1", "type": "subpage_container",
        "default_page": "camera", "subpage_fit": "contain",
    })
    _held(page, handle.base_url, _main_element("show_lit"), {
        "id": "show_lit", "type": "button", "label": "Lighting",
        "bindings": {"do": {"press": [
            {"action": "ui.subpage", "container": "subpage_container_1", "page": "lighting"},
        ]}},
    })

    # In Preview the press goes to the server and the switch comes back.
    page.get_by_role("button", name="Preview").click()
    page.get_by_role("button", name="Stop").wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    panel = _panel_frame(page)
    panel.wait_for_selector(_inside("subpage_container_1", "cam_title"), timeout=EXPECT_TIMEOUT)
    panel.click('[data-element-id="show_lit"]')
    panel.wait_for_selector(_inside("subpage_container_1", "lit_title"), timeout=EXPECT_TIMEOUT)
    assert panel.locator('[data-element-id="cam_title"]').count() == 0
    assert panel.evaluate("() => window.__openavcPanel.currentPage") == "main"


def _panel_showing(page: Page, selector: str) -> Frame:
    """The Builder's panel once it shows `selector`: a tab change in Preview
    puts a new frame in the old one's place."""
    deadline = time.monotonic() + EXPECT_TIMEOUT / 1000
    while time.monotonic() < deadline:
        for frame in page.frames:
            if "/panel/" in frame.url and not frame.is_detached() and frame.locator(selector).count():
                return frame
        page.wait_for_timeout(100)
    raise AssertionError(f"The Builder's panel never showed {selector}.")


def test_preview_shows_a_sub_page_in_the_container_that_shows_it(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project(BUILT_ELEMENTS, BUILT_PLACEMENTS))
    _open_ide(page, handle.base_url, "UI Builder")
    page.locator('[data-canvas-element="media_box"]').wait_for(state="visible", timeout=RAIL_TIMEOUT)

    # On Lighting's tab, Preview opens the page holding the container, which
    # a button switches to Lighting, and shows Lighting in it.
    page.locator('div[title^="Lighting (sub-page)"]').click()
    page.get_by_role("button", name="Preview").click()
    page.get_by_role("button", name="Stop").wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    panel = _panel_showing(page, _inside("media_box", "lit_title"))
    assert panel.evaluate("() => window.__openavcPanel.currentPage") == "main"

    # On the page's own tab the container is on its Default Sub-page again.
    page.locator('div[title^="Main:"]').click()
    _panel_showing(page, _inside("media_box", "cam_title"))


def test_a_rename_and_a_delete_carry_into_what_names_them(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project(BUILT_ELEMENTS, BUILT_PLACEMENTS))
    _open_ide(page, handle.base_url, "UI Builder")
    page.locator('[data-canvas-element="media_box"]').wait_for(state="visible", timeout=RAIL_TIMEOUT)

    # Validate names the Page Nav aimed at a sub-page, and what to do instead.
    page.get_by_role("button", name="Validate").click()
    expect(page.get_by_role("dialog")).to_contain_text(
        'Target page "camera" is a sub-page. '
        "Show it in a Sub-page Container with a Show Sub-page action",
        timeout=EXPECT_TIMEOUT,
    )
    page.keyboard.press("Escape")

    # A page move aimed at a sub-page moves nothing in Preview either.
    page.get_by_role("button", name="Preview").click()
    page.get_by_role("button", name="Stop").wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    panel = _panel_frame(page)
    panel.wait_for_selector(_inside("media_box", "cam_title"), timeout=EXPECT_TIMEOUT)
    panel.click('[data-element-id="go_cam"]')
    page.wait_for_timeout(400)
    assert panel.evaluate("() => window.__openavcPanel.currentPage") == "main"
    page.get_by_role("button", name="Stop").click()

    # Renaming the container renames it in the action that switches it.
    box = page.locator('[data-canvas-element="media_box"]')
    box.wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    box.click(position={"x": 5, "y": 5})
    ident = page.locator('input[value="media_box"]')
    ident.click(click_count=3)
    ident.press_sequentially("av_box", delay=20)
    page.keyboard.press("Enter")
    _held(page, handle.base_url, _main_element("show_lit"), {
        "id": "show_lit", "type": "button", "label": "Lighting",
        "bindings": {"do": {"press": [{"action": "ui.subpage", "container": "av_box", "page": "lighting"}]}},
    })
    _held(page, handle.base_url, _main_element("av_box"), {
        "id": "av_box", "type": "subpage_container", "default_page": "camera",
    })

    def delete_tab(name: str) -> None:
        page.locator(f'div[title^="{name} (sub-page)"]').click(button="right")
        page.get_by_role("button", name="Delete", exact=True).click()
        page.get_by_role("alertdialog", name="Delete Page").get_by_role("button", name="Delete").click()

    # Deleting a sub-page takes the action that showed it.
    delete_tab("Lighting")
    _held(
        page, handle.base_url,
        lambda project: _main_element("show_lit")(project)["bindings"]["do"].get("press", []),
        [],
    )
    # Deleting the one the container opens on leaves the container empty.
    delete_tab("Camera")
    _held(page, handle.base_url, _main_element("av_box"), {"id": "av_box", "type": "subpage_container"})
    _held(page, handle.base_url, lambda project: [p["id"] for p in project["ui"]["pages"]], ["main"])


def test_a_macro_step_switches_a_panel_that_is_on_the_page(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project(
        BUILT_ELEMENTS, BUILT_PLACEMENTS,
        macros=[{"id": "call_start", "name": "Call Start", "steps": []}],
    ))
    glass = page.context.new_page()
    glass.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")
    glass.wait_for_selector(_inside("media_box", "cam_title"), timeout=RAIL_TIMEOUT)

    _open_ide(page, handle.base_url, "Macros")
    page.get_by_text("Call Start").first.click()
    page.get_by_role("button", name="Add Step").click()
    page.get_by_text("Show Sub-page", exact=True).first.click()
    _pick(page, "Select container...", "media_box")
    _pick(page, "Select sub-page...", "Lighting")
    expect(page.get_by_text("Show Lighting in media_box")).to_be_visible(timeout=EXPECT_TIMEOUT)
    page.keyboard.press("Control+s")
    _held(
        page, handle.base_url,
        lambda project: [
            {key: step.get(key) for key in ("action", "container", "page")}
            for step in project["macros"][0]["steps"]
        ],
        [{"action": "ui.subpage", "container": "media_box", "page": "lighting"}],
    )

    page.get_by_role("button", name="Test", exact=True).click()
    glass.wait_for_selector(_inside("media_box", "lit_title"), timeout=EXPECT_TIMEOUT)
    assert glass.locator('[data-element-id="cam_title"]').count() == 0
    assert glass.evaluate("() => window.__openavcPanel.currentPage") == "main"
