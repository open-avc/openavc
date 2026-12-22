"""A screen opened while a macro runs shows the run: the button that starts it
is busy, the step it is on is read out, and both go back when it ends."""

import json
import threading
from urllib.request import Request, urlopen

from playwright.sync_api import expect

from openavc.core.project_migration import CURRENT_VERSION


def _element(id_, type_, row, **more):
    return {
        "id": id_, "type": type_,
        "grid_area": {"col": 1, "row": row, "col_span": 6, "row_span": 2}, "style": {}, **more,
    }


PROJECT = {
    "openavc_version": CURRENT_VERSION,
    "variables": [{"id": "ready", "type": "boolean", "default": False}],
    "macros": [{"id": "warm_up", "name": "Warm Up", "steps": [
        {"action": "wait_until", "condition": {"key": "var.ready", "operator": "eq", "value": True},
         "timeout": 120, "on_timeout": "fail", "description": "Waiting for the lamp"},
    ]}],
    "ui": {
        "settings": {}, "master_elements": [], "page_groups": [],
        "pages": [{
            "id": "main", "name": "Main", "page_type": "page",
            "grid": {"columns": 12, "rows": 8},
            "elements": [
                _element("btn_warm", "button", 1, label="Warm Up", bindings={
                    "do": {"press": [{"action": "macro", "macro": "warm_up"}]}}),
                _element("lbl_step", "label", 4, text="", bindings={
                    "show": {"value": {"source": "macro_progress", "macro": "warm_up", "idle_text": "Ready"}}}),
            ],
        }],
    },
}


def _send(server, method, path, body):
    with urlopen(Request(
        f"{server.base_url}{path}", data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"}, method=method,
    )) as response:
        response.read()


def test_a_panel_and_the_programmer_opened_mid_run_show_the_run(server_factory, page):
    server = server_factory(project_overrides=PROJECT)
    # The answer waits for the run, which this test ends.
    run = threading.Thread(target=_send, args=(server, "POST", "/api/macros/warm_up/execute", {}))
    run.start()

    page.goto(f"{server.base_url}/panel")
    button = page.locator('[data-element-id="btn_warm"]').first
    step = page.locator('[data-element-id="lbl_step"]').first
    expect(step).to_contain_text("Waiting for the lamp", timeout=15_000)
    expect(button).to_have_attribute("data-macro-busy", "warm_up")

    programmer = page.context.new_page()
    programmer.goto(f"{server.base_url}/programmer/#macros")
    programmer.get_by_text("Warm Up", exact=True).first.click(timeout=15_000)
    expect(programmer.get_by_role("button", name="Cancel", exact=True)).to_be_enabled()

    _send(server, "PUT", "/api/state/var.ready", {"value": True})
    run.join(timeout=10)
    expect(step).to_contain_text("Ready", timeout=10_000)
    expect(button).not_to_have_attribute("data-macro-busy", "warm_up")
    expect(programmer.get_by_text("Last run: Completed", exact=True)).to_be_visible(timeout=10_000)
    expect(programmer.get_by_role("button", name="Cancel", exact=True)).to_be_disabled()
