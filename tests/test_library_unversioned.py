"""A project with no ``openavc_version`` is refused at the Project Library,
as Save and a cloud push refuse one.

The format chain reads a missing version as the oldest format, so a
current-format file without it would run every step (placements collapsed,
sizes divided again, the connections rebuilt) and be saved stamped current.
An import is refused in words, and a starter written without one is not
seeded.
"""

from __future__ import annotations

import io
import json
import zipfile
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openavc.api.routes import project as project_routes
from openavc.core import project_library as library
from openavc.core.sent_project import ProjectVersionMissingError


@pytest.fixture
def lib(tmp_path, monkeypatch):
    folder = tmp_path / "library"
    folder.mkdir()
    monkeypatch.setattr(library.config, "SAVED_PROJECTS_DIR", folder)
    return folder


def _unversioned(pid: str) -> bytes:
    data = library.create_blank_project(pid, pid).model_dump(mode="json")
    del data["openavc_version"]
    return json.dumps(data).encode("utf-8")


def _zipped(avc: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("project.avc", avc)
    return buf.getvalue()


def _content(filename: str) -> bytes:
    avc = _unversioned("lobby")
    return _zipped(avc) if filename.endswith(".zip") else avc


@pytest.mark.parametrize("filename", ["lobby.avc", "lobby.zip"])
def test_an_import_with_no_version_is_refused_before_anything_is_written(lib, filename):
    with pytest.raises(ProjectVersionMissingError):
        library.import_project(_content(filename), filename)

    assert list(lib.iterdir()) == []


@pytest.mark.parametrize("filename", ["lobby.avc", "lobby.zip"])
def test_the_import_route_says_what_the_file_is_missing(lib, filename):
    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")

    response = TestClient(app).post("/api/library/import", files={"file": (filename, _content(filename))})

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == (
        f"'{filename}' has no openavc_version, so the format it was written in is not known. "
        "Export the project again from OpenAVC, or add the openavc_version it was written for."
    )


def test_a_starter_with_no_version_is_not_seeded(lib):
    seeds = lib.parent / "templates"
    seeds.mkdir()
    (seeds / "starter.avc").write_bytes(_unversioned("starter"))

    with patch.object(library, "_SEED_DIR", seeds):
        library.ensure_starter_projects()

    assert not (lib / "starter").exists()


def test_a_starter_bundle_with_no_version_is_not_seeded(lib):
    seeds = lib.parent / "templates"
    seeds.mkdir()
    (seeds / "starter.zip").write_bytes(_zipped(_unversioned("starter")))

    with patch.object(library, "_SEED_DIR", seeds):
        library.ensure_starter_projects()

    assert not (lib / "starter" / "project.avc").exists()
