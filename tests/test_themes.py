"""Tests for Theme API endpoints."""

import json
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openavc.core.engine import Engine
from openavc.main import app
from openavc.api import rest, themes as themes_api


TEST_PROJECT = {
    "project": {"id": "theme_test", "name": "Theme Test Room"},
    "devices": [],
    "variables": [],
    "macros": [],
    "ui": {"pages": [], "settings": {"theme_id": "dark-default"}},
}


@pytest.fixture
async def client():
    """Start engine with a test project, yield TestClient."""
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", delete=False
    ) as f:
        json.dump(TEST_PROJECT, f)
        tmp_path = f.name

    engine = Engine(tmp_path)

    from openavc.core.project_loader import load_project
    engine.project = load_project(tmp_path)
    engine._running = True

    rest.set_engine(engine)
    themes_api.set_engine(engine)

    yield TestClient(app)

    rest.set_engine(None)
    themes_api.set_engine(None)
    Path(tmp_path).unlink(missing_ok=True)


async def test_list_themes(client):
    resp = client.get("/api/themes")
    assert resp.status_code == 200
    data = resp.json()["themes"]
    assert isinstance(data, list)
    assert len(data) >= 6  # At least 6 built-in themes
    # Each theme has required fields
    for t in data:
        assert "id" in t
        assert "name" in t


async def test_get_builtin_theme(client):
    resp = client.get("/api/themes/dark-default")
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "dark-default"
    assert "variables" in data
    assert "panel_bg" in data["variables"]


async def test_a_theme_is_answered_with_its_colours_for_a_panel_that_cannot_read_a_variable(client):
    """A panel open since before a theme's control defaults could name a
    variable draws `var(accent)` as no colour: what it asks for (no
    `written`) carries the colour itself, the theme's own accent."""
    slate = client.get("/api/themes/slate").json()
    accent = slate["variables"]["accent"]
    assert slate["element_defaults"]["gauge"]["gauge_color"] == accent
    assert slate["element_defaults"]["list"]["item_active_bg"] == accent
    assert slate["element_defaults"]["matrix"]["crosspoint_active_color"] == accent
    # Every other value is the theme's as it is written.
    assert slate["element_defaults"]["gauge"]["gauge_bg_color"] == "#253748"


async def test_a_theme_asked_for_as_written_keeps_its_variables(client):
    slate = client.get("/api/themes/slate", params={"written": "true"}).json()
    assert slate["element_defaults"]["gauge"]["gauge_color"] == "var(accent)"
    assert slate["element_defaults"]["matrix"]["crosspoint_active_color"] == "var(accent)"


async def test_a_custom_theme_naming_no_variable_leaves_that_default_out_for_an_older_panel(client):
    import uuid
    theme_id = f"refs-{uuid.uuid4().hex[:8]}"
    theme = {
        "name": "Refs", "id": theme_id, "version": "1.0.0",
        "variables": {"accent": "#e91e63"},
        "element_defaults": {"gauge": {
            "gauge_color": "var(accent)", "gauge_bg_color": "var(surface)",
            "border_color": "var(--brand)", "text_color": "var(nothing)",
        }},
    }
    assert client.post("/api/themes", json=theme).status_code == 200
    try:
        gauge = client.get(f"/api/themes/{theme_id}").json()["element_defaults"]["gauge"]
        # The theme's own, the stylesheet's own for one it leaves out, a CSS
        # custom property as written, and no default for a name that is no variable.
        assert gauge == {"gauge_color": "#e91e63", "gauge_bg_color": "#2a2a4a", "border_color": "var(--brand)"}
        written = client.get(f"/api/themes/{theme_id}", params={"written": "true"}).json()
        assert written["element_defaults"]["gauge"] == theme["element_defaults"]["gauge"]
    finally:
        client.delete(f"/api/themes/{theme_id}")


async def test_get_theme_not_found(client):
    resp = client.get("/api/themes/nonexistent-theme-xyz")
    assert resp.status_code == 404


async def test_create_custom_theme(client):
    import uuid
    theme_id = f"test-custom-{uuid.uuid4().hex[:8]}"
    theme = {
        "name": "Test Custom",
        "id": theme_id,
        "version": "1.0.0",
        "variables": {
            "panel_bg": "#000000",
            "panel_text": "#ffffff",
            "accent": "#ff0000",
        },
    }
    resp = client.post("/api/themes", json=theme)
    assert resp.status_code == 200

    # Verify it appears in list
    resp = client.get("/api/themes")
    ids = [t["id"] for t in resp.json()["themes"]]
    assert theme_id in ids

    # Cleanup
    client.delete(f"/api/themes/{theme_id}")


async def test_create_theme_invalid_id(client):
    theme = {
        "name": "Bad ID",
        "id": "BAD ID WITH SPACES!",
        "version": "1.0.0",
        "variables": {},
    }
    resp = client.post("/api/themes", json=theme)
    assert resp.status_code == 400


async def test_create_theme_missing_fields(client):
    theme = {"name": "Missing Fields"}  # Missing id, version, variables
    resp = client.post("/api/themes", json=theme)
    assert resp.status_code == 400


async def test_update_custom_theme(client):
    import uuid
    theme_id = f"updatable-{uuid.uuid4().hex[:8]}"
    theme = {
        "name": "Updatable",
        "id": theme_id,
        "version": "1.0.0",
        "variables": {"panel_bg": "#111111"},
    }
    client.post("/api/themes", json=theme)

    # Update
    theme["variables"]["panel_bg"] = "#222222"
    resp = client.put(f"/api/themes/{theme_id}", json=theme)
    assert resp.status_code == 200

    # Verify
    resp = client.get(f"/api/themes/{theme_id}")
    assert resp.json()["variables"]["panel_bg"] == "#222222"

    # Cleanup
    client.delete(f"/api/themes/{theme_id}")


async def test_delete_custom_theme(client):
    import uuid
    theme_id = f"deletable-{uuid.uuid4().hex[:8]}"
    theme = {
        "name": "Deletable",
        "id": theme_id,
        "version": "1.0.0",
        "variables": {},
    }
    client.post("/api/themes", json=theme)

    # Delete
    resp = client.delete(f"/api/themes/{theme_id}")
    assert resp.status_code == 200

    # Verify gone
    resp = client.get(f"/api/themes/{theme_id}")
    assert resp.status_code == 404


async def test_delete_builtin_theme(client):
    resp = client.delete("/api/themes/dark-default")
    assert resp.status_code == 403


async def test_export_theme(client):
    resp = client.get("/api/themes/dark-default/export")
    assert resp.status_code == 200
    data = resp.json()
    # Export returns the theme JSON (may be wrapped or direct)
    theme = data.get("theme", data)
    assert "id" in theme
    assert "variables" in theme


# --- Import collision handling ---


def _import(client, theme, overwrite=False):
    url = "/api/themes/import" + ("?overwrite=true" if overwrite else "")
    return client.post(
        url,
        files={"file": (f"{theme['id']}.avctheme", json.dumps(theme), "application/json")},
    )


async def test_import_new_theme(client):
    import uuid
    theme_id = f"imported-{uuid.uuid4().hex[:8]}"
    theme = {
        "name": "Imported",
        "id": theme_id,
        "version": "1.0.0",
        "variables": {"panel_bg": "#010101"},
    }
    resp = _import(client, theme)
    assert resp.status_code == 200
    assert resp.json()["theme_id"] == theme_id
    assert theme_id in [t["id"] for t in client.get("/api/themes").json()["themes"]]
    client.delete(f"/api/themes/{theme_id}")


async def test_import_custom_collision_returns_409_and_preserves_existing(client):
    """A colliding custom id must NOT be silently overwritten."""
    import uuid
    theme_id = f"collide-{uuid.uuid4().hex[:8]}"
    original = {
        "name": "Original",
        "id": theme_id,
        "version": "1.0.0",
        "variables": {"panel_bg": "#111111"},
    }
    assert client.post("/api/themes", json=original).status_code == 200

    incoming = dict(original, name="Incoming", variables={"panel_bg": "#999999"})
    resp = _import(client, incoming)
    assert resp.status_code == 409
    body = resp.json()
    # detail stays a readable string; the ids the overwrite prompt needs ride beside it.
    assert isinstance(body["detail"], str) and theme_id in body["detail"]
    assert body["code"] == "theme_exists"
    assert body["theme_id"] == theme_id
    assert body["name"] == "Incoming"

    # The edited theme the user already had is untouched.
    kept = client.get(f"/api/themes/{theme_id}").json()
    assert kept["variables"]["panel_bg"] == "#111111"
    client.delete(f"/api/themes/{theme_id}")


async def test_import_overwrite_replaces(client):
    import uuid
    theme_id = f"replace-{uuid.uuid4().hex[:8]}"
    original = {
        "name": "Original",
        "id": theme_id,
        "version": "1.0.0",
        "variables": {"panel_bg": "#111111"},
    }
    assert client.post("/api/themes", json=original).status_code == 200

    incoming = dict(original, variables={"panel_bg": "#999999"})
    resp = _import(client, incoming, overwrite=True)
    assert resp.status_code == 200
    replaced = client.get(f"/api/themes/{theme_id}").json()
    assert replaced["variables"]["panel_bg"] == "#999999"
    client.delete(f"/api/themes/{theme_id}")


async def test_import_builtin_collision_still_refused(client):
    """A built-in id is refused outright — overwrite doesn't apply."""
    builtin = {
        "name": "Fake Dark",
        "id": "dark-default",
        "version": "1.0.0",
        "variables": {"panel_bg": "#000000"},
    }
    assert _import(client, builtin).status_code == 409
    # Even with overwrite=true, built-ins can't be replaced.
    assert _import(client, builtin, overwrite=True).status_code == 409
