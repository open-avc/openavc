"""A full disk while the Project Library writes a copy is answered in words.

Each library door that writes files says what did not happen and that the
disk is full, as Create Backup and Open do on the same disk, and leaves no
half-written copy behind for the library to list.
"""

import asyncio
import errno
import io
import json
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openavc.api.routes import project as project_routes
from openavc.core import project_library as library
from openavc.core.project_loader import save_project

FULL = "The disk is full. Free up disk space and try again."


def _disk_full(*_args, **_kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


@pytest.fixture
def client(tmp_path, monkeypatch):
    active = tmp_path / "active"
    active.mkdir()
    project = library.create_blank_project("studio", "Studio")
    files_hold = asyncio.Lock()
    engine = SimpleNamespace(
        project=project, project_path=active / "project.avc", holding_project_files=lambda: files_hold,
    )
    save_project(engine.project_path, project)
    monkeypatch.setattr(library.config, "SAVED_PROJECTS_DIR", tmp_path / "library")
    monkeypatch.setattr(project_routes, "_get_engine", lambda: engine)
    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")
    return TestClient(app)


def _avc(pid: str) -> bytes:
    return json.dumps(library.create_blank_project(pid, pid).model_dump(mode="json")).encode("utf-8")


def _zipped(pid: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("project.avc", _avc(pid))
    return buf.getvalue()


def _library_ids() -> list[str]:
    return sorted(p.name for p in library._lib_dir().iterdir())


@pytest.mark.parametrize("filename", ["lobby.avc", "lobby.zip"])
def test_an_import_on_a_full_disk_says_the_disk_is_full(client, monkeypatch, filename):
    content = _zipped("lobby") if filename.endswith(".zip") else _avc("lobby")
    before = _library_ids()
    monkeypatch.setattr(library, "_atomic_write_text", _disk_full)

    response = client.post("/api/library/import", files={"file": (filename, content)})

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == f"The project was not imported. {FULL}"
    assert _library_ids() == before


def test_saving_to_the_library_on_a_full_disk_says_so_and_leaves_no_copy(client, monkeypatch):
    monkeypatch.setattr(library, "_atomic_write_text", _disk_full)

    response = client.post("/api/library", json={"id": "saved", "name": "Saved"})

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == f"The project was not saved to the library. {FULL}"
    assert "saved" not in _library_ids()


def test_saving_over_a_library_copy_on_a_full_disk_says_so_and_keeps_the_copy(client, monkeypatch):
    assert client.post("/api/library", json={"id": "saved", "name": "Saved"}).status_code == 200
    copy = library._lib_dir() / "saved" / "project.avc"
    before = copy.read_bytes()
    monkeypatch.setattr(library, "_atomic_write_text", _disk_full)

    response = client.put("/api/library/saved", json={"name": "Saved again"})

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == f"The library copy was not replaced. {FULL}"
    assert copy.read_bytes() == before
    assert _library_ids() == ["saved"]


def test_renaming_a_library_copy_on_a_full_disk_says_so(client, monkeypatch):
    assert client.post("/api/library", json={"id": "saved", "name": "Saved"}).status_code == 200
    monkeypatch.setattr(library, "_atomic_write_text", _disk_full)

    response = client.patch("/api/library/saved", json={"name": "Renamed"})

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == f"The name and description were not saved. {FULL}"


def test_duplicating_on_a_full_disk_says_so_and_leaves_no_copy(client, monkeypatch):
    assert client.post("/api/library", json={"id": "saved", "name": "Saved"}).status_code == 200
    monkeypatch.setattr(library, "_atomic_write_text", _disk_full)

    response = client.post("/api/library/saved/duplicate", json={"new_id": "copy", "new_name": "Copy"})

    assert response.status_code == 500, response.text
    assert response.json()["detail"] == f"The project was not duplicated. {FULL}"
    assert "copy" not in _library_ids()


def test_a_copy_that_is_not_there_is_still_not_found(client):
    response = client.patch("/api/library/nosuch", json={"name": "Renamed"})

    assert response.status_code == 404, response.text
