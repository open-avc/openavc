"""A number typed key by key into the UI Builder's Properties panel.

A number box hands a page nothing while it holds only a minus sign, and a field
that writes at every keystroke acts on numbers nobody meant: 1 on the way to 12.
jsdom has no keyboard and no half-typed number, so this is typed in a browser.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Locator, Page, expect  # noqa: E402

READY_TIMEOUT = 20_000
NAMES = ["Laptop", "PC", "Doc Cam", "Blu-ray", "Signage", "Codec", "Tuner", "Guest"]


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.19.0", "devices": [],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {
                    "routes": {"x": 5, "y": 5, "w": 50, "h": 60},
                    "level": {"x": 60, "y": 5, "w": 30, "h": 40},
                }}],
                "elements": [
                    {"id": "routes", "type": "matrix", "matrix_config": {
                        "sources": {"from": {"count": len(NAMES), "labels": NAMES}},
                        "destinations": {"from": {"count": 1, "labels": ["Main"]}},
                    }},
                    {"id": "level", "type": "gauge", "min": -80, "max": 0,
                     "zones": [{"from": -20, "to": 0, "color": "#F44336"}]},
                ],
            }],
        },
    }


@pytest.fixture
def builder(server_factory, page: Page) -> Page:
    handle = server_factory(project_overrides=_project())
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=READY_TIMEOUT)
    page.evaluate(
        """() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()"""
    )
    page.locator('[data-canvas-element="routes"]').wait_for(state="visible", timeout=READY_TIMEOUT)
    return page


def _retype(box: Locator, keys: str) -> None:
    box.click()
    box.press("ControlOrMeta+a")
    box.press("Backspace")
    box.press_sequentially(keys)


def test_a_number_is_typed_through_without_acting_on_its_first_key(builder: Page) -> None:
    builder.locator('[data-canvas-element="routes"]').click()
    count = builder.locator("label", has_text="Sources").locator("xpath=..").locator("input[type=number]").first
    _retype(count, "12")
    count.press("Tab")
    expect(count).to_have_value("12")
    labels = builder.locator("div", has_text="Source Labels").last.locator("xpath=..").locator("input")
    expect(labels).to_have_count(12)
    assert [labels.nth(i).input_value() for i in range(12)] == [
        *NAMES, "Input 9", "Input 10", "Input 11", "Input 12",
    ]

    lock = builder.locator("label", has_text="Lock buttons per destination").locator("input[type=checkbox]")
    builder.get_by_text("Lock buttons per destination").click()
    expect(lock).to_be_checked()

    builder.locator('[data-canvas-element="level"]').click()
    start = builder.get_by_title("Zone start")
    _retype(start, "-60")
    start.press("Tab")
    expect(start).to_have_value("-60")
