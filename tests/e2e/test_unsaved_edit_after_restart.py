"""An edit left unsaved when the server stopped is restored after it starts again.

The Programmer keeps an unsaved edit across a page reload and offers it back.
Before a restart kept the project's revision, every such edit came back as
"Unsaved changes from before the reload" with Open them, which can only be
looked at, even with nothing changed on the server. The run goes through the
real thing: an edit in the UI Builder whose save is held, the server stopped
and started again over the same files, the page loaded again, Restore, and
the edit on the server.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

from tests.e2e._held_saves import HeldSaves  # noqa: E402
from tests.e2e.conftest import OPENAVC_ROOT  # noqa: E402

RAIL_TIMEOUT = 20_000
START_TIMEOUT = 60.0


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.13.0", "devices": [],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "d", "placements": {"btn": {"x": 40, "y": 40, "w": 20, "h": 20}}}],
                "elements": [{"id": "btn", "type": "button", "label": "Ours"}],
            }],
        },
    }


def _stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _ready(base_url: str) -> bool:
    try:
        with urlopen(f"{base_url}/api/startup-status", timeout=2) as answer:
            return bool(json.loads(answer.read()).get("ready"))
    except (URLError, OSError, ValueError):
        return False


def _start_again(handle, log_path: Path) -> subprocess.Popen:
    """The same server started again over the same files, at the same address
    (the tab's kept edit is per address), as the harness first started it."""
    env = {
        **os.environ,
        "OPENAVC_PORT": str(urlparse(handle.base_url).port),
        "OPENAVC_BIND": "127.0.0.1",
        "OPENAVC_PROJECT": str(handle.project_path),
        "OPENAVC_DATA_DIR": str(handle.data_dir),
        "OPENAVC_E2E_CONTROL_FILE": str(handle.control_file),
        "OPENAVC_CLOUD_ENABLED": "false",
        "OPENAVC_RATE_LIMIT_ENABLED": "false",
        "PYTHONUNBUFFERED": "1",
    }
    with open(log_path, "wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "openavc.main"], cwd=str(OPENAVC_ROOT), env=env,
            stdout=log, stderr=subprocess.STDOUT,
        )
    deadline = time.monotonic() + START_TIMEOUT
    while not _ready(handle.base_url):
        if process.poll() is not None or time.monotonic() > deadline:
            _stop(process)
            raise RuntimeError(f"The server did not start again:\n{log_path.read_text(errors='replace')[-3000:]}")
        time.sleep(0.25)
    return process


def _elements(page: Page, base_url: str) -> list[str]:
    project = page.request.get(f"{base_url}/api/project").json()
    return [element["id"] for element in project["ui"]["pages"][0]["elements"]]


def test_an_edit_left_unsaved_by_a_restart_is_restored_and_saved(server_factory, page: Page, tmp_path) -> None:
    handle = server_factory(project_overrides=_project())
    page.set_viewport_size({"width": 1600, "height": 1000})
    saves = HeldSaves(page)
    page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
    page.locator("nav button").first.wait_for(state="visible", timeout=RAIL_TIMEOUT)
    page.evaluate("""() => document.querySelector('nav button[aria-label="UI Builder"]')?.click()""")
    control = page.locator('[data-canvas-element="btn"]')
    control.wait_for(state="visible", timeout=RAIL_TIMEOUT)

    # The edit, its save held, so it is still unsaved when the server stops.
    control.click()
    page.keyboard.press("Delete")
    control.wait_for(state="detached", timeout=5_000)
    saves.wait_for()
    page.goto("about:blank")
    page.unroute("**/api/project")
    _stop(handle.process)

    process = _start_again(handle, tmp_path / "second-start.log")
    try:
        page.goto(f"{handle.base_url}/programmer/", wait_until="domcontentloaded")
        offer = page.get_by_role("alertdialog")
        expect(offer.get_by_text("Restore unsaved changes?")).to_be_visible(timeout=RAIL_TIMEOUT)
        offer.get_by_role("button", name="Restore").click()
        deadline = time.monotonic() + 10
        while "btn" in _elements(page, handle.base_url) and time.monotonic() < deadline:
            page.wait_for_timeout(200)
        assert _elements(page, handle.base_url) == []
    finally:
        _stop(process)
