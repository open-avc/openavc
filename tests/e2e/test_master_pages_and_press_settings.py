"""Where a master element is drawn, and what a page delete leaves a button, in the real IDE.

A real server, the Programmer loaded from it, a real mouse, and a panel.

Two walks:

- A dialog's canvas shows what the panel draws in a dialog: its own controls
  and no master element. The control at the top of the dialog is not badged
  for covering the header every page has, the master's page list offers the
  regular pages alone, and a panel that opens the dialog draws the header once,
  on the page under it.
- Deleting the page a button's only tap action opened leaves the button its
  long press action: Validate finds nothing wrong with it, a tap in Preview
  does nothing, and a long press runs the action.
"""

from __future__ import annotations

import re
import time
from typing import Any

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


def _project(pages: list[dict], masters: list[dict] | None = None) -> dict[str, Any]:
    return {
        "openavc_version": "0.19.0", "devices": [], "macros": [],
        "variables": [{"id": "held", "type": "string", "default": "no", "label": "Held"}],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": masters or [], "page_groups": [],
            "pages": pages,
        },
    }


def _page(page_id: str, name: str, elements: list[dict], placements: dict, **more: Any) -> dict[str, Any]:
    return {
        "id": page_id, "name": name, "page_type": "page",
        "layouts": _landscape(placements), "elements": elements, **more,
    }


def _open_builder(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1700, "height": 1050})
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.locator('nav button[aria-label="UI Builder"]').click()


def _panel_frame_showing(page: Page, selector: str) -> Frame:
    """The panel the Builder embeds, once it draws `selector`: the canvas of
    the page on screen, or Preview. Another page's canvas is another frame,
    and a new frame has no address until its document arrives."""
    deadline = time.monotonic() + EXPECT_TIMEOUT / 1000
    while time.monotonic() < deadline:
        for frame in page.frames:
            if re.search(r"/panel/", frame.url) and not frame.is_detached() and frame.locator(selector).count():
                return frame
        page.wait_for_timeout(50)
    raise AssertionError(f"The Builder never showed a panel drawing {selector}.")


def _state(page: Page, base_url: str, key: str) -> Any:
    return page.request.get(f"{base_url}/api/state").json()["state"].get(key)


HEADER = {
    "id": "header", "type": "label", "text": "Room 101", "pages": "*",
    "placements": {"landscape": {"x": 0, "y": 0, "w": 100, "h": 10}},
}
CLOSE = {
    "id": "close", "type": "button", "label": "Close",
    "bindings": {"do": {"press": [{"action": "ui.navigate", "page": "$back"}]}},
}


def test_a_dialog_draws_no_master_element_on_the_canvas_or_the_panel(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project(
        [
            _page("main", "Main", [{"id": "open", "type": "page_nav", "label": "Ask", "target_page": "confirm"}],
                  {"open": {"x": 40, "y": 40, "w": 20, "h": 14}}),
            # A Close button at the top of the dialog: the same share of the
            # dialog's box as the header holds of the screen.
            _page("confirm", "Confirm", [CLOSE], {"close": {"x": 60, "y": 2, "w": 38, "h": 24}},
                  page_type="overlay", overlay={"width": 50, "height": 40}),
        ],
        masters=[HEADER],
    ))
    _open_builder(page, handle.base_url)

    # On a regular page the header is on the canvas, and in the panel under it.
    master = page.locator('[data-canvas-master="header"]')
    master.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    _panel_frame_showing(page, '[data-element-id="open"]').wait_for_selector(
        '[data-element-id="header"]', timeout=EXPECT_TIMEOUT,
    )

    # The dialog's canvas: its own control, no master, and no badge on the control.
    page.locator('div[title^="Confirm (overlay)"]').click()
    close = page.locator('[data-canvas-element="close"]')
    close.wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    canvas = _panel_frame_showing(page, '[data-element-id="close"]')
    assert canvas.locator('[data-element-id="header"]').count() == 0
    assert page.locator('[data-canvas-master="header"]').count() == 0
    assert close.locator("[title]").count() == 0

    # Validate has nothing to say about the header either.
    page.get_by_role("button", name="Validate").click()
    report = page.get_by_role("dialog")
    report.wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    expect(report).not_to_contain_text("master element", timeout=2_000)
    page.keyboard.press("Escape")

    # The header's page list offers the regular page and not the dialog. Asked
    # last: choosing Specific pages takes the header off every other page.
    page.locator('div[title^="Main:"]').click()
    master.wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    master.click()
    page.locator("select").filter(has=page.locator("option", has_text="Specific pages")).select_option(
        label="Specific pages",
    )
    expect(page.get_by_role("checkbox", name="Main")).to_be_checked(timeout=EXPECT_TIMEOUT)
    assert page.get_by_role("checkbox", name="Confirm").count() == 0
    page.locator("select").filter(has=page.locator("option", has_text="Specific pages")).select_option(
        label="All pages",
    )

    # A panel that opens the dialog draws the header once, on the page under it.
    panel = page.context.new_page()
    panel.set_viewport_size({"width": 1280, "height": 800})
    panel.goto(f"{handle.base_url}/panel?page=confirm", wait_until="domcontentloaded")
    panel.wait_for_selector('.panel-overlay [data-element-id="close"]', timeout=RAIL_TIMEOUT)
    assert panel.locator('[data-element-id="header"]').count() == 1
    assert panel.locator('.panel-overlay [data-element-id="header"]').count() == 0
    panel.close()


HOLD_ACTION = {"action": "state.set", "key": "var.held", "value": "yes"}


def test_deleting_the_page_a_buttons_only_tap_opened_leaves_its_long_press_action(server_factory, page: Page) -> None:
    hold = {
        "id": "hold_btn", "type": "button", "label": "Hold",
        "bindings": {"do": {"press": [{
            "action": "ui.navigate", "page": "extra",
            "mode": "tap_hold", "hold_threshold_ms": 400, "hold_action": HOLD_ACTION,
        }]}},
    }
    handle = server_factory(project_overrides=_project([
        _page("main", "Main", [hold], {"hold_btn": {"x": 40, "y": 40, "w": 20, "h": 14}}),
        _page("extra", "Extra", [{"id": "extra_lbl", "type": "label", "text": "Extra"}],
              {"extra_lbl": {"x": 10, "y": 10, "w": 30, "h": 10}}),
    ]))
    _open_builder(page, handle.base_url)
    page.locator('[data-canvas-element="hold_btn"]').wait_for(state="visible", timeout=RAIL_TIMEOUT)

    page.locator('div[title^="Extra:"]').click(button="right")
    page.get_by_role("button", name="Delete", exact=True).click()
    page.get_by_role("alertdialog", name="Delete Page").get_by_role("button", name="Delete").click()

    # The server holds the button with its long press action and no tap action.
    want = [{"mode": "tap_hold", "hold_threshold_ms": 400, "hold_action": HOLD_ACTION}]
    got = None
    for _ in range(80):
        project = page.request.get(f"{handle.base_url}/api/project").json()
        elements = project["ui"]["pages"][0]["elements"] if len(project["ui"]["pages"]) == 1 else []
        got = next((el["bindings"]["do"].get("press") for el in elements if el["id"] == "hold_btn"), None)
        if got == want:
            break
        page.wait_for_timeout(100)
    assert got == want

    # Nothing is wrong with a button that only does something when held.
    assert page.locator('[data-canvas-element="hold_btn"] [title]').count() == 0
    page.get_by_role("button", name="Validate").click()
    expect(page.get_by_role("dialog")).to_contain_text("No Issues", timeout=EXPECT_TIMEOUT)
    page.keyboard.press("Escape")

    # In Preview a tap does nothing, and a long press runs the action.
    page.get_by_role("button", name="Preview").click()
    page.get_by_role("button", name="Stop").wait_for(state="visible", timeout=EXPECT_TIMEOUT)
    panel = _panel_frame_showing(page, '[data-element-id="hold_btn"]')
    button = panel.locator('[data-element-id="hold_btn"]')
    button.click()
    page.wait_for_timeout(600)
    assert _state(page, handle.base_url, "var.held") == "no"
    button.click(delay=900)
    for _ in range(50):
        if _state(page, handle.base_url, "var.held") == "yes":
            break
        page.wait_for_timeout(100)
    assert _state(page, handle.base_url, "var.held") == "yes"
    page.get_by_role("button", name="Stop").click()
