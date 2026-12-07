"""A mouse wheel over a number box that has the cursor leaves the number alone.

Chromium steps the value of a focused ``<input type="number">`` by one for
each wheel event that lands on it, whether or not the panel under it scrolls
as well: every notch while the panel is at its top or bottom, every small
step of a trackpad. In the Programmer that was a size, a port or a delay
changed by scrolling the panel with the pointer resting on the box just typed
into, with nothing to say so. The Programmer now takes the cursor from the box
first, so the number stays and the panel scrolls. The unit tests' DOM never
steps a number on a wheel, so only a real browser can show it.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page  # noqa: E402

RAIL_TIMEOUT = 20_000

# Every test boots its own server on a free port and opens its own page: a
# parallel run spreads them (tests/conftest.py).
XDIST_SPREAD = True


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.13.0", "devices": [],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {"btn": {"x": 40, "y": 40, "w": 20, "h": 20}}}],
                "elements": [{"id": "btn", "type": "button", "label": "Fine"}],
            }],
        },
    }


@pytest.fixture
def builder(server_factory, page: Page) -> Page:
    handle = server_factory(project_overrides=_project())
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate(
        """() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()"""
    )
    page.locator('[data-canvas-element="btn"]').wait_for(state="visible", timeout=RAIL_TIMEOUT)
    return page


def _x_box(page: Page):
    """The control's X, near the top of the properties panel."""
    return page.locator('div:has(> label:text-is("X (%)")) > input[type=number]')


def _panel_scroll_top(box) -> int:
    """How far the panel holding ``box`` is scrolled."""
    return box.evaluate(
        """box => {
            for (let el = box.parentElement; el; el = el.parentElement) {
                const overflow = getComputedStyle(el).overflowY;
                if (/(auto|scroll)/.test(overflow) && el.scrollHeight > el.clientHeight) {
                    return el.scrollTop;
                }
            }
            return -1;
        }"""
    )


def _typed_into(page: Page, value: str):
    page.click('[data-canvas-element="btn"]')
    box = _x_box(page)
    box.click()
    box.fill(value)
    box.hover()
    return box


def test_a_wheel_at_the_top_of_the_panel_leaves_the_number(builder: Page) -> None:
    page = builder
    # The properties panel opens at its top, so a wheel turned up has nothing
    # to scroll: every notch lands on the box.
    x_box = _typed_into(page, "37")
    for _ in range(3):
        page.mouse.wheel(0, -120)
    page.wait_for_timeout(300)

    assert x_box.input_value() == "37", "the wheel stepped the number in the box"
    assert not x_box.evaluate("box => box === document.activeElement"), (
        "the box kept the cursor, so the next notch would step it"
    )


def test_small_wheel_steps_scroll_the_panel_and_leave_the_number(builder: Page) -> None:
    page = builder
    # A trackpad's small steps keep the box under the pointer while the
    # panel scrolls, so each one lands on the box.
    x_box = _typed_into(page, "37")
    assert _panel_scroll_top(x_box) == 0
    for _ in range(5):
        page.mouse.wheel(0, 4)
        page.wait_for_timeout(50)
    page.wait_for_timeout(300)

    assert x_box.input_value() == "37", "the wheel stepped the number in the box"
    assert _panel_scroll_top(x_box) > 0, "the panel did not scroll"
