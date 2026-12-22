"""A page at another address changes nothing here with a sign-in it did not
have to know.

A page can send a form or a plain request to any address the browser showing
it can reach. It cannot read the answer, but a change needs no answer: it set
the password of a system nobody had set up yet, and on an instance open to
everyone, or in a browser that remembered the name and password typed into its
own dialog, it could install a driver. Through the real app, from a peer on
the network, at the system's own address, so the page is all that differs.
"""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from openavc.api import rest, ws
from openavc.system_config import get_system_config
from tests.panel_access_helpers import PASSWORD, make_engine, peer_app

ADDRESS = "192.0.2.10:8080"
ANOTHER = {"origin": "http://site.example"}
SANDBOXED = {"origin": "null"}
OWN = {"origin": f"http://{ADDRESS}"}
BASIC = {"authorization": "Basic " + base64.b64encode(f"admin:{PASSWORD}".encode()).decode()}


def _browser() -> TestClient:
    return TestClient(peer_app("192.0.2.30", addressed=ADDRESS))


@pytest.fixture
def new_system(tmp_path, isolated_auth_config):
    """Nobody has set it up."""
    engine = make_engine(tmp_path)
    rest.set_engine(engine)
    ws.set_engine(engine)
    for key in ("programmer_password", "api_key"):
        isolated_auth_config.set("auth", key, "")
    isolated_auth_config.set("auth", "allow_anonymous", False)
    yield engine
    rest.set_engine(None)
    ws.set_engine(None)


@pytest.fixture
def open_system(new_system, isolated_auth_config):
    isolated_auth_config.set("auth", "allow_anonymous", True)
    return new_system


def _set_up(page: dict[str, str]):
    # What an HTML form can send without the browser asking first.
    return _browser().post(
        "/api/auth/setup", content='{"password":"the attackers own","ignored":"="}',
        headers={"content-type": "text/plain", **page},
    )


@pytest.mark.parametrize("page", [ANOTHER, SANDBOXED], ids=["another site", "a sandboxed frame"])
def test_another_page_cannot_set_up_a_new_system(new_system, page):
    answer = _set_up(page)
    assert answer.status_code == 403
    assert "a page at another address" in answer.json()["detail"]
    assert get_system_config().get("auth", "programmer_password") == ""


@pytest.mark.parametrize("page", [OWN, {}], ids=["its own page", "a program"])
def test_its_own_page_and_a_program_still_set_it_up(new_system, page):
    assert _set_up(page).status_code == 200


@pytest.mark.parametrize("path", ["/api/drivers/upload", "/api/project/reload", "/api/system/restart"])
def test_another_page_changes_nothing_on_an_open_system(open_system, path):
    assert _browser().post(path, headers=ANOTHER).status_code == 403


def test_the_open_systems_own_page_and_a_program_still_do(open_system):
    for page in (OWN, {}):
        answer = _browser().patch("/api/system/config", json={}, headers=page)
        assert answer.status_code not in (401, 403)


def test_a_link_from_another_page_still_opens(open_system):
    assert _browser().get("/api/system/config", headers={"sec-fetch-site": "cross-site"}).status_code == 200


def test_a_sign_in_the_browser_remembers_is_not_the_other_pages(claimed_engine):
    answer = _browser().post("/api/project/reload", headers={**BASIC, **ANOTHER})
    assert answer.status_code == 403
    assert _browser().post("/api/project/reload", headers={**BASIC, **OWN}).status_code != 403
    assert _browser().post("/api/project/reload", headers=BASIC).status_code not in (401, 403)


def test_a_page_the_operator_listed_is_let_in(open_system, monkeypatch):
    monkeypatch.setattr("openavc.config.CORS_ORIGINS", (ANOTHER["origin"],))
    assert _browser().patch("/api/system/config", json={}, headers=ANOTHER).status_code not in (401, 403)


def test_an_expired_session_still_says_to_sign_in(claimed_engine):
    """A proxy that hides the address the browser opened makes the Programmer
    itself look like another page; its own token was a sign-in it knew."""
    answer = _browser().post("/api/project/reload", headers={"authorization": "Bearer gone", **ANOTHER})
    assert answer.status_code == 401


@pytest.mark.parametrize("path", ["/simulator/ws", "/api/devices/bridge/ir-learn"])
def test_another_page_opens_no_programmer_socket(open_system, path):
    with pytest.raises(WebSocketDisconnect) as refused:
        with _browser().websocket_connect(path, headers=ANOTHER):
            pass
    assert refused.value.code in (4001, 4401)
