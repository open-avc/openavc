"""A save elsewhere that moves nothing the UI Builder would undo leaves its undo.

A plugin saving its settings, a setting a device reported, a key saved on
another page: the Builder hears of each save and fetches the project again.
Its own copy of a page it changed is written the way the Builder writes it,
which is never quite the way the server writes the same page, so comparing
the two read as a change made somewhere else. The history was dropped,
"Project modified externally" was shown, and Ctrl+Z had nothing left to undo.
The server now names the sections a save moved, and the Builder goes by that.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.19.0", "devices": [],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {"btn": {"x": 10, "y": 10, "w": 20, "h": 20}}}],
                "elements": [{"id": "btn", "type": "button", "label": "Ours"}],
            }],
        },
    }


def _element_count(page: Page, base_url: str) -> int:
    return len(page.request.get(f"{base_url}/api/project").json()["ui"]["pages"][0]["elements"])


def _wait_for_count(page: Page, base_url: str, count: int) -> None:
    for _ in range(50):
        if _element_count(page, base_url) == count:
            return
        page.wait_for_timeout(200)
    assert _element_count(page, base_url) == count


def test_a_save_that_moves_another_section_keeps_the_builders_undo(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project())
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate("""() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()""")
    control = page.locator('[data-canvas-element="btn"]')
    control.wait_for(state="visible", timeout=RAIL_TIMEOUT)

    # The Builder's own edit: a fader from the palette, saved.
    page.locator('[title*="Click to add"]', has_text="Fader").first.click()
    _wait_for_count(page, handle.base_url, 2)

    # A save that moves only another section.
    saved = page.request.put(
        f"{handle.base_url}/api/isc/auth-key",
        headers={"Content-Type": "application/json"},
        data=json.dumps({"auth_key": "Acme-Mesh-7731"}),
    )
    assert saved.ok, saved.text()
    # The refetch waits 300 ms for the notices to settle, then loads.
    page.wait_for_timeout(1_500)
    expect(page.get_by_text("Project modified externally")).to_have_count(0)

    page.locator("body").click(position={"x": 5, "y": 5})
    page.keyboard.press("Control+KeyZ")
    _wait_for_count(page, handle.base_url, 1)
