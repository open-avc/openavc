"""A Go to Page set to the panel that was pressed moves that panel alone.

Two panels open on one system, each on the Main page. A button set to every
panel moves both to the other page; a button set to the panel that was pressed
moves only the one it was pressed on, and the other stays where it was.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

TIMEOUT = 20_000


def _project() -> dict[str, Any]:
    buttons = [
        {"id": "here", "type": "button", "label": "This panel",
         "bindings": {"do": {"press": [{"action": "ui.navigate", "page": "other", "panels": "pressed"}]}}},
        {"id": "everywhere", "type": "button", "label": "Every panel",
         "bindings": {"do": {"press": [{"action": "ui.navigate", "page": "other"}]}}},
    ]
    back = {"id": "back", "type": "button", "label": "Back to Main",
            "bindings": {"do": {"press": [{"action": "ui.navigate", "page": "main", "panels": "pressed"}]}}}
    return {
        "openavc_version": "0.19.0",
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [
                {"id": "main", "name": "Main", "page_type": "page",
                 "layouts": [{"id": "d", "placements": {
                     "here": {"x": 5, "y": 10, "w": 30, "h": 20},
                     "everywhere": {"x": 45, "y": 10, "w": 30, "h": 20}}}],
                 "elements": buttons},
                {"id": "other", "name": "Other", "page_type": "page",
                 "layouts": [{"id": "d", "placements": {"back": {"x": 5, "y": 10, "w": 30, "h": 20}}}],
                 "elements": [back]},
            ],
        },
    }


def _on(page: Page, element_id: str):
    return page.locator(f'[data-element-id="{element_id}"]')


def test_only_the_panel_pressed_moves(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project())
    other = page.context.new_page()
    for panel in (page, other):
        panel.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")
        expect(_on(panel, "here")).to_be_visible(timeout=TIMEOUT)

    _on(page, "here").click()
    expect(_on(page, "back")).to_be_visible(timeout=5_000)
    # Give a move that went to every panel the time to land on the other.
    other.wait_for_timeout(1_000)
    expect(_on(other, "here")).to_be_visible()
    expect(_on(other, "back")).to_have_count(0)

    # The same page move set to every panel still moves both.
    _on(page, "back").click()
    expect(_on(page, "everywhere")).to_be_visible(timeout=5_000)
    _on(page, "everywhere").click()
    for panel in (page, other):
        expect(_on(panel, "back")).to_be_visible(timeout=5_000)
    other.close()


def test_a_macro_step_is_set_to_panels_by_name_in_the_programmer(server_factory, page: Page) -> None:
    project = _project()
    project["macros"] = [{"id": "show", "name": "Show Other", "steps": [
        {"action": "ui.navigate", "page": "other"}]}]
    handle = server_factory(project_overrides=project)
    page.goto(f"{handle.base_url}/programmer/#macros")
    page.get_by_text("Show Other", exact=True).click(timeout=TIMEOUT)
    page.get_by_text("Go to other", exact=True).click()

    page.get_by_label("Panels", exact=True).select_option("named")
    expect(page.get_by_text("Choose at least one panel. With none, no panel moves.")).to_be_visible()
    page.get_by_label("This system's own screen").check()
    expect(page.get_by_text("Go to other (This system's own screen)", exact=True)).to_be_visible(timeout=5_000)

    def saved_step() -> dict[str, Any]:
        macros = page.request.get(f"{handle.base_url}/api/project").json()["macros"]
        return macros[0]["steps"][0]

    deadline_ms = 10_000
    while saved_step().get("panels") != "named" and deadline_ms > 0:
        page.wait_for_timeout(200)
        deadline_ms -= 200
    step = saved_step()
    assert (step["panels"], step["panel_names"]) == ("named", ["$own_screen"])


def test_a_control_is_set_to_the_panel_pressed_in_the_builder_and_moves_the_preview(
    server_factory, page: Page,
) -> None:
    handle = server_factory(project_overrides=_project())
    page.set_viewport_size({"width": 1700, "height": 1050})
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator('nav button[aria-label="UI Builder"]').click(timeout=TIMEOUT)
    page.locator('[data-canvas-element="everywhere"]').click(timeout=TIMEOUT)
    page.get_by_text("Press Action", exact=True).click()
    page.get_by_label("Panels", exact=True).select_option("pressed")
    expect(page.get_by_text("Only the panel this control is pressed on moves.")).to_be_visible()

    def saved_action() -> dict[str, Any]:
        elements = page.request.get(f"{handle.base_url}/api/project").json()["ui"]["pages"][0]["elements"]
        return next(el for el in elements if el["id"] == "everywhere")["bindings"]["do"]["press"][0]

    deadline_ms = 10_000
    while saved_action().get("panels") != "pressed" and deadline_ms > 0:
        page.wait_for_timeout(200)
        deadline_ms -= 200
    assert saved_action() == {"action": "ui.navigate", "page": "other", "panels": "pressed"}

    page.get_by_role("button", name="Preview").click()
    page.get_by_role("button", name="Stop").wait_for(state="visible", timeout=TIMEOUT)
    preview = page.frame_locator("iframe")
    preview.locator('[data-element-id="everywhere"]').click(timeout=TIMEOUT)
    expect(preview.locator('[data-element-id="back"]')).to_be_visible(timeout=5_000)
