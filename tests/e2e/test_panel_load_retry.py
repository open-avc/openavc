"""A panel whose code did not all arrive tries again by itself.

A wall tablet in kiosk mode has no reload button. When one of the panel's
code files fails to load (the network changes under the browser, the server
restarts at that moment), ``panel.js`` never runs, so nothing in it can say
so or try again: the page has to. These tests drop code files the way a
network change does, on a real server's panel, and watch the page come back
with nobody touching it.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, Route, expect

pytest.importorskip("playwright.sync_api")

#: The page waits two seconds before its first try and longer after that,
#: so a recovery is given room for two tries.
RECOVERED_TIMEOUT = 20_000

XDIST_SPREAD = True


def _project() -> dict:
    return {
        "openavc_version": "0.11.0",
        "ui": {
            "settings": {"theme": "dark-default"},
            "pages": [{
                "id": "main",
                "name": "Main",
                "page_type": "page",
                "layouts": [{
                    "id": "landscape",
                    "orientation": "landscape",
                    "primary": True,
                    "inherits": None,
                    "placements": {"btn": {"x": 4.0, "y": 4.0, "w": 30.0, "h": 14.0}},
                    "hidden": [],
                }],
                "elements": [{
                    "id": "btn",
                    "type": "button",
                    "label": "Laptop",
                    "parent": None,
                    "bindings": {},
                }],
                "master_elements": [],
            }],
            "master_elements": [],
            "page_groups": [],
        },
    }


def _drop_on_first_load(page: Page, pattern: str) -> list[str]:
    """Abort every request matching ``pattern`` until the page loads again,
    as a network change during the first load does; let the rest through.
    Chromium asks for a module again when its preload was refused, so
    refusing only the first ask would let the page load without trying
    again. Returns every URL that was asked."""
    asked: list[str] = []
    loads: list[str] = []
    page.on("framenavigated", lambda frame: loads.append(frame.url) if frame == page.main_frame else None)

    def handle(route: Route) -> None:
        asked.append(route.request.url)
        if len(loads) <= 1:
            route.abort("connectionreset")
        else:
            route.continue_()

    page.route(pattern, handle)
    return asked


def test_a_code_file_dropped_once_is_loaded_again_without_a_touch(server_factory, page: Page):
    handle = server_factory(project_overrides=_project())
    asked = _drop_on_first_load(page, "**/modules/clock.js")

    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")

    expect(page.locator("#loading-state")).to_contain_text("Trying again", timeout=5_000)
    expect(page.locator('[data-element-id="btn"]')).to_be_visible(timeout=RECOVERED_TIMEOUT)
    assert len(asked) >= 2


def test_a_stylesheet_dropped_once_is_loaded_again_without_a_touch(server_factory, page: Page):
    """A panel whose stylesheet did not arrive draws unstyled controls; the
    page loads again rather than leave the room with that."""
    handle = server_factory(project_overrides=_project())
    asked = _drop_on_first_load(page, "**/panel.css")

    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")

    # The stylesheet hides the offline cover; with no stylesheet it shows.
    page.wait_for_function(
        "() => getComputedStyle(document.getElementById('offline-overlay')).display === 'none'",
        timeout=RECOVERED_TIMEOUT,
    )
    expect(page.locator('[data-element-id="btn"]')).to_be_visible(timeout=RECOVERED_TIMEOUT)
    assert len(asked) >= 2, asked


def test_the_page_waits_for_the_server_to_answer_before_it_loads_again(server_factory, page: Page):
    """A reload while the server is not answering would land on the
    browser's own error page, which a kiosk cannot leave. The page asks
    first, and loads itself again only once the server answers."""
    handle = server_factory(project_overrides=_project())
    _drop_on_first_load(page, "**/modules/clock.js")
    navigations: list[str] = []
    page.on("framenavigated", lambda frame: navigations.append(frame.url) if frame == page.main_frame else None)

    asks: list[str] = []

    def server_down_once(route: Route) -> None:
        if route.request.resource_type == "document":
            route.continue_()
            return
        asks.append(route.request.url)
        if len(asks) == 1:
            route.abort("connectionrefused")
        else:
            route.continue_()

    page.route(f"{handle.base_url}/panel/", server_down_once)
    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")

    expect(page.locator('[data-element-id="btn"]')).to_be_visible(timeout=RECOVERED_TIMEOUT)
    assert len(asks) >= 2, asks
    # The first load and the one reload after the server answered: no
    # reload was spent on the ask that went unanswered.
    assert len(navigations) == 2, navigations


def test_a_panel_whose_code_loaded_does_not_load_again(server_factory, page: Page):
    handle = server_factory(project_overrides=_project())
    navigations: list[str] = []
    page.on("framenavigated", lambda frame: navigations.append(frame.url) if frame == page.main_frame else None)

    page.goto(f"{handle.base_url}/panel/", wait_until="domcontentloaded")
    expect(page.locator('[data-element-id="btn"]')).to_be_visible(timeout=RECOVERED_TIMEOUT)
    page.wait_for_timeout(3_000)

    assert len(navigations) == 1, navigations
    assert page.evaluate("sessionStorage.getItem('openavc.panelLoadTries')") is None
