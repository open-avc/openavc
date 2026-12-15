"""A Navigate Panel step set to panels by name moves the panels approved
under those names, and no other.

Two tablets on the network, each waiting for approval until the Programmer
approves it under a name. The step editor lists those names; a step set to
one of them moves that tablet when the macro runs, and the other stays on its
page.
"""

from __future__ import annotations

import base64
import json
import socket
import time
from typing import Any, Callable
from urllib.request import Request, urlopen

import pytest

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Page, expect  # noqa: E402

from tests import gates  # noqa: E402

PASSWORD = "e2e-panels-by-name"
TIMEOUT = 20_000

# Every test boots its own server on a free port and opens its own page.
XDIST_SPREAD = True


def _lan_address() -> str | None:
    """The address a device on the network reaches this host at. A UDP
    connect picks the interface the default route uses and sends nothing."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        address = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    return None if address.startswith("127.") else address


def _project() -> dict[str, Any]:
    def page(page_id: str, element_id: str, label: str) -> dict[str, Any]:
        return {
            "id": page_id, "name": page_id.title(), "page_type": "page",
            "layouts": [{"id": "d", "placements": {element_id: {"x": 5, "y": 10, "w": 30, "h": 20}}}],
            "elements": [{"id": element_id, "type": "button", "label": label}],
        }

    return {
        "openavc_version": "0.19.0",
        "macros": [{"id": "show", "name": "Show Other", "steps": [
            {"action": "ui.navigate", "page": "other"}]}],
        "ui": {
            "settings": {"theme_id": "dark-default"},
            "master_elements": [], "page_groups": [],
            "pages": [page("main", "on_main", "Main"), page("other", "on_other", "Other")],
        },
    }


def _api(base_url: str, method: str, path: str, body: dict | None = None) -> Any:
    """The Programmer's side of the API, with the admin credential."""
    token = base64.b64encode(f"admin:{PASSWORD}".encode()).decode()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(
        f"{base_url}{path}", data=data, method=method,
        headers={"Authorization": f"Basic {token}", "Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    with urlopen(req, timeout=5.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _eventually(condition: Callable[[], bool], message: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.1)
    raise AssertionError(message)


def _approved_tablet(browser, base_url: str, name: str) -> Page:
    """A tablet of its own (its own cookie), approved under ``name``, showing
    the Main page."""
    tablet = browser.new_context().new_page()
    tablet.goto(f"{base_url}/panel/", wait_until="domcontentloaded")
    code = tablet.locator("#panel-access-overlay .panel-access-code")
    expect(code).to_be_visible(timeout=TIMEOUT)
    waiting = code.inner_text()
    pending = _api(base_url, "GET", "/api/panel/devices")["pending"]
    device_id = next(d["id"] for d in pending if d["code"] == waiting)
    _api(base_url, "POST", f"/api/panel/devices/{device_id}/approve", {"name": name})
    expect(tablet.locator('[data-element-id="on_main"]')).to_be_visible(timeout=TIMEOUT)
    return tablet


def test_a_step_moves_the_tablet_approved_under_the_name_it_holds(server_factory, browser, page: Page) -> None:
    address = _lan_address()
    if address is None:
        gates.skip_or_fail(gates.E2E, "this host has no network address to bind")
    handle = server_factory(
        project_overrides=_project(), bind=address,
        env={"OPENAVC_PROGRAMMER_PASSWORD": PASSWORD, "OPENAVC_ALLOW_ANONYMOUS": "false"},
    )
    lobby = _approved_tablet(browser, handle.base_url, "Lobby Wall")
    stage = _approved_tablet(browser, handle.base_url, "Stage")

    page.goto(f"{handle.base_url}/programmer/#macros", wait_until="domcontentloaded")
    page.get_by_label("Username").fill("admin")
    page.get_by_label("Password").fill(PASSWORD)
    page.get_by_role("button", name="Sign In", exact=True).click()
    page.get_by_text("Show Other", exact=True).click(timeout=TIMEOUT)
    page.get_by_text("Go to other", exact=True).click()

    # The names the tablets were approved under, beside the system's own screen.
    page.get_by_label("Panels", exact=True).select_option("named")
    names = page.get_by_role("group", name="Panel names")
    for offered in ("Lobby Wall", "Stage", "This system's own screen"):
        expect(names.get_by_label(offered, exact=True)).to_be_visible(timeout=TIMEOUT)
    expect(names).not_to_contain_text("Panel Access lets in any panel")
    names.get_by_label("Lobby Wall", exact=True).check()
    expect(page.get_by_text("Go to other (Lobby Wall)", exact=True)).to_be_visible()
    page.keyboard.press("Control+s")

    def saved_step() -> dict[str, Any]:
        return _api(handle.base_url, "GET", "/api/project")["macros"][0]["steps"][0]

    _eventually(lambda: saved_step().get("panel_names") == ["Lobby Wall"], "the step was never saved")
    assert saved_step()["panels"] == "named"

    page.get_by_role("button", name="Test", exact=True).click()
    expect(lobby.locator('[data-element-id="on_other"]')).to_be_visible(timeout=5_000)
    # Give a move that went to every panel the time to land on the other.
    stage.wait_for_timeout(1_000)
    expect(stage.locator('[data-element-id="on_main"]')).to_be_visible()
    expect(stage.locator('[data-element-id="on_other"]')).to_have_count(0)

    for tablet in (lobby, stage):
        tablet.context.close()
