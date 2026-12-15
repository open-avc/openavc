"""The room panel must never trigger authentication.

The panel (/panel) holds no programmer credential — end users open it on a wall
tablet or phone and never see a login (the panel gate decides whether it may
connect; that is approval, not a credential). It is a static page that, on load,
fetches a small set of read-only endpoints (its theme, plugin panel-element
metadata, assets). If any of those sit behind programmer auth, a *claimed*
instance answers a standalone panel with 401 ``WWW-Authenticate: Basic``, and
the browser pops its native HTTP Basic dialog — an unfillable username/password
prompt (setup only ever collected a password, so there is no username to type).

These tests pin the invariant: with a password configured, every endpoint the
panel loads on its render path resolves WITHOUT credentials, while sibling
management endpoints on the same prefix stay protected. Regression guard for the
panel-asks-for-a-password bug.
"""

import json
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import openavc.api.auth as auth_mod
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.main import app
from openavc.api import rest, themes as themes_api, plugins as plugins_api


TEST_PROJECT = {
    "project": {"id": "panel_auth_test", "name": "Panel Auth Test Room"},
    "devices": [],
    "variables": [],
    "macros": [],
    "ui": {"pages": [], "settings": {"theme_id": "dark-default"}},
}

_PASSWORD = "panel-secret-123"


@pytest.fixture
async def claimed_client(monkeypatch):
    """Real app + engine with a password configured (the instance is claimed)."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False
    ) as f:
        json.dump(TEST_PROJECT, f)
        tmp_path = f.name

    engine = Engine(tmp_path)
    engine.project = load_project(tmp_path)
    engine._running = True

    rest.set_engine(engine)
    themes_api.set_engine(engine)
    plugins_api.set_engine(engine)

    # Claim the instance: a password is set, so protected routes require auth.
    monkeypatch.setattr(auth_mod, "_get_password", lambda: _PASSWORD)
    monkeypatch.setattr(auth_mod, "_get_username", lambda: "")
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: "")

    yield TestClient(app)

    rest.set_engine(None)
    themes_api.set_engine(None)
    plugins_api.set_engine(None)
    Path(tmp_path).unlink(missing_ok=True)


# --- The panel's load-path endpoints are open even on a claimed instance ---


async def test_single_theme_is_open_without_auth(claimed_client):
    """GET /api/themes/{id} — the panel fetches this to apply the project theme."""
    resp = claimed_client.get("/api/themes/dark-default")
    assert resp.status_code == 200, (
        "panel theme fetch must not require auth (would pop the browser's "
        "native Basic dialog on a standalone panel)"
    )
    assert resp.json()["id"] == "dark-default"


async def test_plugin_extensions_is_open_without_auth(claimed_client):
    """GET /api/plugins/extensions — fetched on every panel load before render."""
    resp = claimed_client.get("/api/plugins/extensions")
    assert resp.status_code == 200, (
        "panel plugin-extensions fetch must not require auth"
    )
    # Shape check: always returns the panel_elements bucket (empty here).
    assert "panel_elements" in resp.json()["extensions"]


async def test_no_www_authenticate_on_panel_paths(claimed_client):
    """A panel-path 200 must not carry a Basic challenge that primes the dialog."""
    for path in ("/api/themes/dark-default", "/api/plugins/extensions"):
        resp = claimed_client.get(path)
        assert resp.status_code == 200
        assert "www-authenticate" not in {k.lower() for k in resp.headers}


async def test_ext_token_does_not_401_an_unauthenticated_panel(claimed_client):
    """A standalone panel fetching a plugin ext-token must get 200 (empty token),
    not 401 — a 401 here is the same browser-dialog trap."""
    resp = claimed_client.get("/api/plugins/audio_player/ext-token")
    assert resp.status_code == 200
    body = resp.json()
    # No privileged token for an unauthenticated caller (this plugin declared
    # no panel-reachable paths), but the request itself succeeds so the
    # browser never prompts.
    assert body["token"] == ""
    assert body["auth_required"] is True
    assert body["scope"] == ""
    assert "www-authenticate" not in {k.lower() for k in resp.headers}


async def test_ext_token_minted_for_authenticated_caller(claimed_client):
    """The Programmer (or a panel embedded in it) still gets a real token."""
    resp = claimed_client.get(
        "/api/plugins/audio_player/ext-token", auth=("admin", _PASSWORD)
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["token"]  # non-empty
    assert body["auth_required"] is True
    assert body["scope"] == "full"


async def test_ext_token_panel_scope_when_plugin_declares_panel_paths(claimed_client, access_mode):
    """A standalone panel gets a PANEL-scoped token (not a full plugin token)
    when the running plugin declared panel-reachable ext paths — that token
    opens only the declared routes, so plugin CRUD stays programmer-only.
    On an instance whose Panel access is open, that is any panel."""
    from fastapi import APIRouter

    from openavc.api.plugin_ext import (
        mount_plugin_router,
        unmount_plugin_router,
        verify_plugin_token,
    )
    from openavc.main import app as main_app

    access_mode("open")
    router = APIRouter()

    @router.get("/media")
    async def media():
        return {}

    mount_plugin_router(main_app, "audio_player", router, ["GET /media"])
    # A panel opened at the system's address, which the open mode covers.
    panel = TestClient(main_app, base_url="http://192.0.2.10:8080")
    try:
        resp = panel.get("/api/plugins/audio_player/ext-token")
        assert resp.status_code == 200
        body = resp.json()
        assert body["token"]
        assert body["auth_required"] is True
        assert body["scope"] == "panel"
        # Never a full plugin token for an unauthenticated caller.
        assert not verify_plugin_token(body["token"], "audio_player")
        # And the token actually opens the declared route on the live app.
        media_resp = panel.get(
            "/api/plugins/audio_player/ext/media",
            headers={"x-openavc-plugin-token": body["token"]},
        )
        assert media_resp.status_code == 200
    finally:
        unmount_plugin_router(main_app, "audio_player")


async def test_ext_token_panel_scope_needs_an_admitted_panel(claimed_client, access_mode, tmp_path):
    """With Panel access on approved-only, the panel-scoped token (what
    reaches a camera feed) goes to an approved panel and to nobody else. An
    unapproved caller still gets a 200 with an empty token: never a 401."""
    from fastapi import APIRouter

    from openavc.api._engine import _get_engine
    from openavc.api.panel_access import cookie_name
    from openavc.api.plugin_ext import mount_plugin_router, unmount_plugin_router
    from openavc.core.panel_devices import PanelDeviceStore
    from openavc.main import app as main_app
    from tests.panel_access_helpers import approve_a_device

    access_mode("approved")
    engine = _get_engine()
    engine.panel_devices = PanelDeviceStore(tmp_path / "panel_devices.json")
    router = APIRouter()

    @router.get("/media")
    async def media():
        return {}

    mount_plugin_router(main_app, "audio_player", router, ["GET /media"])
    try:
        refused = claimed_client.get("/api/plugins/audio_player/ext-token")
        assert refused.status_code == 200
        assert refused.json() == {"token": "", "expires_at": 0, "auth_required": True, "scope": ""}
        assert "www-authenticate" not in {k.lower() for k in refused.headers}

        value = approve_a_device(claimed_client, engine)
        admitted = claimed_client.get(
            "/api/plugins/audio_player/ext-token",
            headers={"cookie": f"{cookie_name(engine.instance_id)}={value}"},
        )
        assert admitted.json()["scope"] == "panel"
        # The token alone opens the declared route, as a plugin's frame uses it...
        token = {"x-openavc-plugin-token": admitted.json()["token"]}
        assert claimed_client.get("/api/plugins/audio_player/ext/media", headers=token).status_code == 200
        # ...until the panel's approval is taken back: then its next request is
        # refused, though the token has hours left.
        device_id = value.split(".", 1)[0]
        engine.panel_devices.revoke(device_id)
        assert claimed_client.get("/api/plugins/audio_player/ext/media", headers=token).status_code == 401
    finally:
        unmount_plugin_router(main_app, "audio_player")


# --- Control: management endpoints on the same prefix stay protected ---


async def test_theme_list_still_requires_auth(claimed_client):
    """The theme *list* is a programmer surface, not a panel one — stays closed."""
    resp = claimed_client.get("/api/themes")
    assert resp.status_code == 401


async def test_theme_mutations_still_require_auth(claimed_client):
    resp = claimed_client.put("/api/themes/dark-default", json={"id": "x"})
    assert resp.status_code == 401


async def test_plugin_management_still_requires_auth(claimed_client):
    """GET /api/plugins (management list) must still demand a credential."""
    resp = claimed_client.get("/api/plugins")
    assert resp.status_code == 401


async def test_protected_route_still_serves_with_auth(claimed_client):
    """Sanity: the protected routes do serve when the password is supplied."""
    auth = ("admin", _PASSWORD)
    assert claimed_client.get("/api/themes", auth=auth).status_code == 200
    assert claimed_client.get("/api/plugins", auth=auth).status_code == 200
