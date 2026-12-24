"""Tests for script CRUD REST API endpoints."""

import base64
import json
from unittest.mock import MagicMock, AsyncMock

import pytest
from fastapi.testclient import TestClient

from openavc.api.rest import router, set_engine
from openavc.core.project_loader import ProjectConfig, ScriptConfig, ProjectMeta


@pytest.fixture
def mock_engine(tmp_path):
    """Create a mock engine with a temporary project directory."""
    project_dir = tmp_path / "project"
    project_dir.mkdir()
    scripts_dir = project_dir / "scripts"
    scripts_dir.mkdir()

    # Write a test script
    (scripts_dir / "test_script.py").write_text('print("hello")', encoding="utf-8")

    # Write project.avc
    project_json = project_dir / "project.avc"
    project_data = {
        "openavc_version": "0.1.0",
        "project": {
            "id": "test",
            "name": "Test Project",
        },
        "scripts": [
            {
                "id": "test_script",
                "file": "test_script.py",
                "enabled": True,
                "description": "A test script",
            }
        ],
    }
    project_json.write_text(json.dumps(project_data), encoding="utf-8")

    engine = MagicMock()
    engine.project_path = project_json
    engine.project = ProjectConfig(
        project=ProjectMeta(id="test", name="Test Project"),
        scripts=[
            ScriptConfig(
                id="test_script",
                file="test_script.py",
                enabled=True,
                description="A test script",
            )
        ],
    )
    engine.scripts = MagicMock()
    engine.scripts.reload_scripts = MagicMock(return_value=2)
    engine.reload_project = AsyncMock()
    engine._project_revision = 0

    # Script create/delete hand a mutate callback to apply_project_edit;
    # mirror the copy-mutate-swap-and-bump contract, with the files the
    # mutate writes or removes put back or settled.
    async def _fake_apply_edit(mutate, files=None):
        new_project = engine.project.model_copy(deep=True)
        try:
            mutate(new_project)
        except Exception:
            if files is not None:
                files.put_back()
            raise
        engine.project = new_project
        if files is not None:
            files.settle()
        engine._project_revision += 1
        return engine._project_revision

    engine.apply_project_edit = AsyncMock(side_effect=_fake_apply_edit)

    return engine


@pytest.fixture
def client(mock_engine, isolated_auth_config):
    """Create a test client with the mock engine."""
    from fastapi import FastAPI

    isolated_auth_config.set("auth", "programmer_username", "engineer")
    isolated_auth_config.set("auth", "programmer_password", "disposable-script-password")
    app = FastAPI()
    app.include_router(router)
    set_engine(mock_engine)
    credential = base64.b64encode(b"engineer:disposable-script-password").decode()
    yield TestClient(app, headers={"Authorization": "Basic " + credential})
    set_engine(None)


def test_get_script_source(client):
    resp = client.get("/api/scripts/test_script/source")
    assert resp.status_code == 200
    data = resp.json()
    assert data["script_id"] == "test_script"
    assert data["file"] == "test_script.py"
    assert 'print("hello")' in data["source"]


def test_get_script_source_not_found(client):
    resp = client.get("/api/scripts/nonexistent/source")
    assert resp.status_code == 404


def test_save_script_source(client, mock_engine):
    resp = client.put(
        "/api/scripts/test_script/source",
        json={"source": "# updated\nprint('world')"},
    )
    assert resp.status_code == 200
    # Verify file was written
    scripts_dir = mock_engine.project_path.parent / "scripts"
    content = (scripts_dir / "test_script.py").read_text(encoding="utf-8")
    assert "# updated" in content


def test_create_script(client, mock_engine):
    resp = client.post(
        "/api/scripts",
        json={
            "id": "new_script",
            "file": "new_script.py",
            "description": "New script",
            "source": "# new script\n",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "created"
    assert data["script_id"] == "new_script"
    # Verify file was created
    scripts_dir = mock_engine.project_path.parent / "scripts"
    assert (scripts_dir / "new_script.py").exists()


def test_create_script_duplicate(client):
    resp = client.post(
        "/api/scripts",
        json={
            "id": "test_script",
            "file": "test_script2.py",
            "source": "",
        },
    )
    assert resp.status_code == 409


def test_create_script_refuses_a_file_another_script_uses(client, mock_engine):
    """A new id on a file another script runs from would overwrite its source."""
    resp = client.post(
        "/api/scripts",
        json={"id": "other", "file": "test_script.py", "source": "x = 1\n"},
    )

    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "Script 'test_script' already uses the file test_script.py. Choose a different script ID or file name."
    )
    scripts_dir = mock_engine.project_path.parent / "scripts"
    assert (scripts_dir / "test_script.py").read_text(encoding="utf-8") == 'print("hello")'
    assert [s.id for s in mock_engine.project.scripts] == ["test_script"]


def test_create_script_rejects_nested_subpath(client, mock_engine):
    """`file` may not carry a subdir — no writing into scripts/<nested>/."""
    resp = client.post(
        "/api/scripts",
        json={"id": "nested", "file": "sub/evil.py", "source": "x = 1\n"},
    )
    assert resp.status_code == 422
    scripts_dir = mock_engine.project_path.parent / "scripts"
    assert not (scripts_dir / "sub").exists()
    assert [s.id for s in mock_engine.project.scripts] == ["test_script"]


def test_create_script_rejects_non_py_extension(client, mock_engine):
    """`file` must end in .py — no dropping a .sh (or any non-Python) file."""
    resp = client.post(
        "/api/scripts",
        json={"id": "shellish", "file": "evil.sh", "source": "x = 1\n"},
    )
    assert resp.status_code == 422
    scripts_dir = mock_engine.project_path.parent / "scripts"
    assert not (scripts_dir / "evil.sh").exists()
    assert [s.id for s in mock_engine.project.scripts] == ["test_script"]


def test_references_skips_invalid_stored_file(client, mock_engine):
    """A poisoned stored `file` must not fail the whole reference scan."""
    mock_engine.project.scripts.append(
        ScriptConfig(id="bad", file="../../etc/passwd.py")
    )
    resp = client.get("/api/scripts/references")
    assert resp.status_code == 200


def test_references_name_every_key_a_script_watches(client, mock_engine):
    """A plugin's keys, a key with a hyphen and every wildcard."""
    watched = ["plugin.acme.level", "device.dsp-1.*", "device.p?.power", "var.zone[12]"]
    source = "".join(f'@on_state_change("{key}")\nasync def f(*_): pass\n' for key in watched)
    source += 'state.get("plugin.acme.level")\nstate.get_namespace("device.dsp-1")\n'
    (mock_engine.project_path.parent / "scripts" / "test_script.py").write_text(source, encoding="utf-8")

    found = client.get("/api/scripts/references").json()["references"]

    assert [r["key"] for r in found if r["usage_type"] == "subscribe"] == watched
    assert [r["key"] for r in found if r["usage_type"] == "read"] == ["plugin.acme.level", "device.dsp-1"]


def test_delete_script(client, mock_engine):
    resp = client.delete("/api/scripts/test_script")
    assert resp.status_code == 200
    # Verify file was deleted
    scripts_dir = mock_engine.project_path.parent / "scripts"
    assert not (scripts_dir / "test_script.py").exists()


def test_delete_script_keeps_a_file_another_script_runs_from(client, mock_engine):
    mock_engine.project.scripts.append(ScriptConfig(id="twin", file="test_script.py"))

    resp = client.delete("/api/scripts/test_script")

    assert resp.status_code == 200
    scripts_dir = mock_engine.project_path.parent / "scripts"
    assert (scripts_dir / "test_script.py").read_text(encoding="utf-8") == 'print("hello")'
    assert [s.id for s in mock_engine.project.scripts] == ["twin"]


def test_delete_script_not_found(client):
    resp = client.delete("/api/scripts/nonexistent")
    assert resp.status_code == 404


def test_reload_scripts(client, mock_engine):
    resp = client.post("/api/scripts/reload")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "reloaded"
    assert data["handlers"] == 2


def test_get_recent_logs(client):
    resp = client.get("/api/logs/recent?count=10")
    assert resp.status_code == 200
    assert isinstance(resp.json()["logs"], list)


# ── the errors endpoint also reports a load that was abandoned ───────


def test_script_errors_endpoint_reports_abandoned_loads(client, mock_engine):
    """A load error and an abandoned load are different facts and both belong
    here: the first says the script is not running, the second says a thread of
    it may still be, which is the one that needs a restart."""
    mock_engine.scripts.get_load_errors = MagicMock(
        return_value={"test_script": "timed out during loading (>10s)"}
    )
    mock_engine.scripts.get_abandoned_loads = MagicMock(
        return_value={"test_script": {"attempts": 2, "running": True, "since": 1.0}}
    )
    mock_engine.scripts.get_runtime_errors = MagicMock(return_value={})

    body = client.get("/api/scripts/errors").json()

    assert body["errors"]["test_script"].startswith("timed out")
    assert body["abandoned"]["test_script"]["running"] is True
    assert body["abandoned"]["test_script"]["attempts"] == 2


def test_script_errors_endpoint_reports_runtime_failures(client, mock_engine):
    """The third fact on the same door: the script loaded, and then threw while
    doing its job. Nothing above the raw log used to say so, so the integrator
    saw a dead button and a scripts view with nothing wrong on it."""
    mock_engine.scripts.get_load_errors = MagicMock(return_value={})
    mock_engine.scripts.get_abandoned_loads = MagicMock(return_value={})
    mock_engine.scripts.get_runtime_errors = MagicMock(
        return_value={
            "test_script": {
                "count": 4,
                "handler": "on_press",
                "event": "ui.press.btn1",
                "error": "division by zero",
                "traceback": 'File "test_script.py", line 12\nZeroDivisionError',
                "at": 1.0,
            }
        }
    )

    body = client.get("/api/scripts/errors").json()

    entry = body["runtime"]["test_script"]
    assert entry["count"] == 4
    assert entry["error"] == "division by zero"
    assert entry["handler"] == "on_press"
    assert entry["event"] == "ui.press.btn1"
    assert "line 12" in entry["traceback"]


def test_script_errors_endpoint_says_nothing_when_all_is_well(client, mock_engine):
    mock_engine.scripts.get_load_errors = MagicMock(return_value={})
    mock_engine.scripts.get_abandoned_loads = MagicMock(return_value={})
    mock_engine.scripts.get_runtime_errors = MagicMock(return_value={})

    body = client.get("/api/scripts/errors").json()

    assert body == {"errors": {}, "abandoned": {}, "runtime": {}}
