"""One value no browser can be sent does not keep the panel from opening.

A level reported as -inf has no JSON form, so sent bare it left every panel
that connected afterwards at "Loading panel...". Text cut through the middle of
an emoji has no UTF-8 one, and left them at "System Offline". Here a served
panel opens while each is held: the other label reads its value, and the one in
question reads what could be kept of it.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

TIMEOUT = 20_000


def _label(element_id: str, key: str) -> dict[str, Any]:
    return {"id": element_id, "type": "label", "text": "waiting",
            "bindings": {"show": {"value": {"key": key}}}}


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.19.0",
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {
                    "room": {"x": 5, "y": 10, "w": 40, "h": 20},
                    "level": {"x": 5, "y": 40, "w": 40, "h": 20}}}],
                "elements": [_label("room", "var.room"), _label("level", "var.level")],
            }],
        },
    }


@pytest.mark.parametrize("sent, held", [
    ("-Infinity", "-inf"),  # as Python's own JSON writes one
    ('"Song \\ud83d"', "Song \ufffd"),
])
def test_a_panel_opened_while_one_is_held_shows_every_value(
    server_factory, page: Page, sent: str, held: str,
) -> None:
    handle = server_factory(project_overrides=_project())
    state = f"{handle.base_url}/api/state"
    json_body = {"Content-Type": "application/json"}
    page.request.put(f"{state}/var.room", data='{"value": "Ready"}', headers=json_body)
    # As bytes: Playwright sends text that is not strict JSON as one quoted string.
    body = f'{{"value": {sent}}}'.encode()
    answer = page.request.put(f"{state}/var.level", data=body, headers=json_body)
    assert answer.status == 200, answer.text()
    assert answer.json()["value"] == held

    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")
    expect(page.locator('[data-element-id="room"]')).to_contain_text("Ready", timeout=TIMEOUT)
    expect(page.locator('[data-element-id="level"]')).to_contain_text(held)
    assert page.request.get(state).json()["state"]["var.level"] == held
