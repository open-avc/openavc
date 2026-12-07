"""Deleting a control in the UI Builder says what still names it, and ends its overrides.

A script or a macro hid the control with ``ui.power_btn.visible``; another
control shows its label and a macro writes to it. The delete in the Builder
lists both in a message that stays, and once the delete is saved the running
system has no ``ui.power_btn.`` key left, while a key an outside client keeps
for itself stays.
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
        "openavc_version": "0.13.0", "devices": [],
        "macros": [{
            "id": "show", "name": "Show Laptop",
            "steps": [{"action": "state.set", "key": "ui.power_btn.visible", "value": True}],
        }],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {
                    "power_btn": {"x": 10, "y": 40, "w": 20, "h": 20},
                    "status": {"x": 60, "y": 40, "w": 20, "h": 20},
                }}],
                "elements": [
                    {"id": "power_btn", "type": "button", "label": "Power"},
                    {"id": "status", "type": "label", "text": "Status",
                     "bindings": {"show": {"text": {"key": "ui.power_btn.label"}}}},
                ],
            }],
        },
    }


def _state(page: Page, base_url: str, key: str) -> Any:
    return page.request.get(f"{base_url}/api/state/{key}").json()["value"]


def _set_state(page: Page, base_url: str, key: str, value: Any) -> None:
    answer = page.request.put(
        f"{base_url}/api/state/{key}",
        headers={"Content-Type": "application/json"}, data=json.dumps({"value": value}),
    )
    assert answer.ok, answer.text()


def test_a_delete_lists_what_still_names_the_control_and_ends_its_keys(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project())
    base = handle.base_url
    _set_state(page, base, "ui.power_btn.visible", False)
    _set_state(page, base, "ui.flow_status.text", "kept")
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate("""() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()""")
    control = page.locator('[data-canvas-element="power_btn"]')
    control.wait_for(state="visible", timeout=RAIL_TIMEOUT)

    control.click()
    page.keyboard.press("Delete")
    control.wait_for(state="detached", timeout=5_000)

    message = page.get_by_role("alert").filter(has_text='"power_btn" is still named by').locator("span")
    expect(message).to_have_text(
        '"power_btn" is still named by control "status" on page "Main" and macro "Show Laptop". '
        "Update or remove them, or undo the delete.",
        timeout=5_000,
    )
    # Once the delete is saved, the control's keys are gone and the rest stay.
    for _ in range(50):
        if _state(page, base, "ui.power_btn.visible") is None:
            break
        page.wait_for_timeout(100)
    assert _state(page, base, "ui.power_btn.visible") is None
    assert _state(page, base, "ui.flow_status.text") == "kept"
