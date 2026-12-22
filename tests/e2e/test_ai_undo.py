"""The assistant's Undo puts back the project's files too, and does nothing
while the tab holds an edit not saved yet.

Undo puts back the copy of the project the system kept before a reply, then
reloads the tab's copy from the server. It used to put back the project file
alone, so a script the reply rewrote kept the reply's code. An edit still on
its way to the server is in neither copy, so the reload used to drop it with
nothing said.

The cloud is not there, so its routes are answered in the browser, and what
the assistant's tools change is changed on disk as they change it.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Locator, Page, Route, expect  # noqa: E402

from tests.e2e._held_saves import HeldSaves  # noqa: E402

RAIL_TIMEOUT = 20_000
EXPECT_TIMEOUT = 10_000
NOW = "2026-11-17T12:00:00Z"
REPLY = "Added the projector."
STOPPED = "Nothing was undone: the project has a change that is not saved yet."

ANSWERS = {
    "/api/ai/status": {"available": True, "state": "available"},
    "/api/ai/conversations": [],
    "/api/ai/usage": {
        "requests_used": 1, "requests_limit": None, "requests_remaining": None,
        "current_period_start": NOW, "current_period_end": NOW,
    },
}
STREAM = (
    f"event: text_delta\ndata: {json.dumps({'text': REPLY})}\n\n"
    f"event: done\ndata: {json.dumps({'conversation_id': 'conv-1'})}\n\n"
)


def _answer(route: Route) -> None:
    path = "/" + route.request.url.split("/", 3)[3].split("?")[0]
    if path == "/api/ai/chat":
        route.fulfill(status=200, content_type="text/event-stream", body=STREAM)
    elif path in ANSWERS:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(ANSWERS[path]))
    else:
        route.continue_()


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.13.0", "devices": [],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {"btn": {"x": 40, "y": 40, "w": 20, "h": 20}}}],
                "elements": [{"id": "btn", "type": "button", "label": "Kept"}],
            }],
        },
    }


def _open(page: Page, view: str) -> None:
    page.locator(f'nav button[aria-label="{view}"]').click()


def _programmer(page: Page, base_url: str) -> None:
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.route("**/api/ai/**", _answer)
    page.goto(f"{base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)


def _ask(page: Page, replies: int = 1) -> Locator:
    """A message sent, and the Undo of the reply it got."""
    _open(page, "AI Assistant")
    page.locator("textarea").last.fill("Add a projector")
    page.locator("textarea").last.press("Enter")
    expect(page.get_by_text(REPLY)).to_have_count(replies, timeout=EXPECT_TIMEOUT)
    undo = page.get_by_role("button", name="Undo", exact=True)
    expect(undo).to_have_count(replies)
    return undo.last


def test_undo_and_revert_all_put_back_a_scripts_code(server_factory, page: Page) -> None:
    project = {**_project(), "scripts": [{"id": "main", "file": "main.py"}]}
    handle = server_factory(project_overrides=project)
    folder = handle.project_path.parent
    script, control = folder / "scripts" / "main.py", folder / "ui" / "dial" / "index.html"
    for path in (script, control):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# version 1\n", encoding="utf-8")
    _programmer(page, handle.base_url)

    _ask(page)
    script.write_text("# version 2\n", encoding="utf-8")
    undo = _ask(page, replies=2)
    script.write_text("# version 3\n", encoding="utf-8")
    control.unlink()

    undo.click()
    expect(page.get_by_text(REPLY)).to_have_count(1, timeout=EXPECT_TIMEOUT)
    assert script.read_text(encoding="utf-8") == "# version 2\n"
    assert control.read_text(encoding="utf-8") == "# version 1\n"

    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Revert all").click()
    expect(page.get_by_text(REPLY)).to_have_count(0, timeout=EXPECT_TIMEOUT)
    assert script.read_text(encoding="utf-8") == "# version 1\n"

    _open(page, "Program")
    expect(page.get_by_text("Before undoing AI changes")).to_have_count(2, timeout=EXPECT_TIMEOUT)


def test_undo_on_a_reply_stops_at_an_edit_still_saving(server_factory, page: Page) -> None:
    handle = server_factory(project_overrides=_project())
    saves = HeldSaves(page)
    restores: list[str] = []
    page.on("request", lambda sent: restores.append(sent.url) if "/undo-points/" in sent.url else None)
    _programmer(page, handle.base_url)
    undo = _ask(page)

    _open(page, "UI Builder")
    control = page.locator('[data-canvas-element="btn"]')
    control.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    control.click()
    page.keyboard.press("Delete")
    control.wait_for(state="detached", timeout=5_000)
    saves.wait_for()

    _open(page, "AI Assistant")
    undo.click()

    expect(page.get_by_text(STOPPED)).to_be_visible(timeout=EXPECT_TIMEOUT)
    expect(page.get_by_text(REPLY)).to_be_visible()
    expect(undo).to_be_visible()
    # Undo asked nothing of the system: the one save is the Builder's.
    page.wait_for_timeout(500)
    assert restores == []
    assert len(saves.routes) == 1

    saves.release()
