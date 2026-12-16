"""The setup screen after an update, in a real browser.

A device's own display shows ``/setup`` for months, and the page keeps polling
``/api/setup/status`` through a restart. After an update it has to load the
updated page rather than go on running the one it loaded before against the
new server, and load it once, not on every poll.

The update is the status answer naming another version: the route is the one
the page polls, so everything from the poll to the reload is the real page.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, Route, expect

pytest.importorskip("playwright.sync_api")

EXPECT_TIMEOUT = 15_000
# The page polls every 3 s; two more polls after the reload.
TWO_POLLS_MS = 7_000


def _answer_as_version(version: str):
    def handle(route: Route) -> None:
        response = route.fetch()
        body = response.json()
        body["version"] = version
        route.fulfill(response=response, json=body)

    return handle


def test_the_setup_screen_loads_the_updated_page_once(openavc_server, page: Page):
    loads: list[str] = []
    page.on("load", lambda p: loads.append(p.url))
    # stay=1: the test project has panel content, which would send the
    # screen on to /panel.
    page.goto(f"{openavc_server.base_url}/setup?stay=1")
    expect(page.locator("#version")).to_contain_text("v", timeout=EXPECT_TIMEOUT)
    assert len(loads) == 1

    page.route("**/api/setup/status", _answer_as_version("99.0.0"))

    expect(page.locator("#version")).to_contain_text("v99.0.0", timeout=EXPECT_TIMEOUT)
    assert len(loads) == 2, f"the page was not loaded again after the update: {loads}"
    assert loads[-1].endswith("/setup?stay=1")

    page.wait_for_timeout(TWO_POLLS_MS)
    assert len(loads) == 2, f"the page kept loading itself after the update: {loads}"
