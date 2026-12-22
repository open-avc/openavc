"""What the panel does on its own, turned off and replaced from the Builder.

The path a programmer takes, on the real pages: open Panel Settings >
Automatic behavior, turn one off, add its example to the stylesheet, save, and
the panel in the space draws the project's version. The sample beside the list
shows the same thing before it is saved, connected to nothing.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

RAIL_TIMEOUT = 20_000
SAMPLE = 'iframe[title="Automatic behavior sample"]'


def _project() -> dict[str, Any]:
    press = {"do": {"press": [{"action": "macro", "macro": "go"}]}}
    return {
        "openavc_version": "0.19.0", "devices": [],
        "macros": [{"id": "go", "name": "Go", "steps": [{"action": "delay", "seconds": 8, "description": "Warming up"}]}],
        "ui": {
            "settings": {"theme_id": "dark-default"}, "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {
                    "btn": {"x": 10, "y": 10, "w": 30, "h": 30}, "own": {"x": 50, "y": 10, "w": 30, "h": 30},
                }}],
                "elements": [
                    {"id": "btn", "type": "button", "label": "Start", "bindings": press},
                    {"id": "own", "type": "button", "label": "Start too", "bindings": press,
                     "automatic": {"macro_running": "wheel"}},
                ],
            }],
        },
    }


@pytest.fixture
def server(server_factory):
    return server_factory(project_overrides=_project())


def _open_tab(page: Page, base_url: str):
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate("""() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()""")
    page.get_by_title("Panel Settings").click(timeout=RAIL_TIMEOUT)
    dialog = page.get_by_role("dialog", name="Panel Settings")
    dialog.get_by_role("tab", name="Automatic behavior").click()
    page.frame_locator(SAMPLE).locator('[data-element-id="sample_start"]').wait_for(timeout=RAIL_TIMEOUT)
    return dialog


def test_a_behavior_is_replaced_from_the_builder_and_the_panel_follows(server, page: Page) -> None:
    dialog = _open_tab(page, server.base_url)
    start = page.frame_locator(SAMPLE).locator('[data-element-id="sample_start"]')

    dialog.get_by_role("button", name="Show me: While a macro runs").click()
    expect(start).to_have_class(re.compile(r"\bmacro-busy\b"))
    expect(start).not_to_have_attribute("data-macro-look", re.compile("."))

    dialog.get_by_role("combobox", name="While a macro runs").select_option("off")
    expect(start).to_have_attribute("data-macro-look", "off")
    own_way = dialog.get_by_role("group", name="While a macro runs: do it your own way")
    own_way.get_by_role("button", name="Add to stylesheet").click()
    expect(start).to_have_css("background-image", re.compile("linear-gradient"))
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_be_hidden()

    panel = page.context.new_page()
    panel.goto(f"{server.base_url}/panel", wait_until="domcontentloaded")
    button, own = (panel.locator(f'[data-element-id="{name}"]') for name in ("btn", "own"))
    expect(button).to_have_attribute("data-macro-look", "off", timeout=RAIL_TIMEOUT)
    expect(button).to_have_css("background-image", "none")
    button.click()
    expect(button).to_have_css("background-image", re.compile("linear-gradient"))
    expect(button).to_have_attribute("data-macro-step", "Warming up")
    # The control that chose for itself keeps its own look.
    expect(own).to_have_attribute("data-macro-look", "wheel")


def test_the_failure_message_comes_down_when_it_is_turned_off(server, page: Page) -> None:
    dialog = _open_tab(page, server.base_url)
    band = page.frame_locator(SAMPLE).locator("#panel-failure-message")
    dialog.get_by_role("button", name="Show me: Show a message when a control fails").click()
    expect(band).to_have_class(re.compile(r"\bvisible\b"))
    dialog.get_by_role("switch", name="Show a message when a control fails").click()
    expect(band).not_to_have_class(re.compile(r"\bvisible\b"))
