"""An import that is not a project file is refused in words, and leaves nothing
in the library: an empty file, one cut short on its way, something else
renamed to ``.zip``, and an archive whose contents are damaged or locked with
a password.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openavc.api.routes import project as project_routes
from openavc.core import project_library as library


@pytest.fixture
def lib(tmp_path, monkeypatch):
    folder = tmp_path / "library"
    folder.mkdir()
    monkeypatch.setattr(library.config, "SAVED_PROJECTS_DIR", folder)
    return folder


def _bundle() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        data = library.create_blank_project("lobby", "Lobby").model_dump(mode="json")
        zf.writestr("project.avc", json.dumps(data))
        zf.writestr("scripts/a.py", "x = 1\n" * 40)
    return buf.getvalue()


def _damaged() -> bytes:
    """One byte of the project file inside changed, so its checksum fails."""
    whole = bytearray(_bundle())
    whole[whole.index(b'"openavc_version"') + 2] ^= 0x01
    return bytes(whole)


def _locked() -> bytes:
    """Every entry marked as encrypted."""
    whole = bytearray(_bundle())
    for signature, flags in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        at = whole.find(signature)
        while at != -1:
            whole[at + flags] |= 0x01
            at = whole.find(signature, at + 1)
    return bytes(whole)


FILES = {
    "empty": b"",
    "not a zip": b"hello",
    "cut short": _bundle()[: len(_bundle()) // 2],
    "damaged": _damaged(),
    "locked": _locked(),
}


@pytest.mark.parametrize("content", FILES.values(), ids=FILES.keys())
def test_a_file_that_cannot_be_read_is_refused_in_words(lib, content):
    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")

    response = TestClient(app).post("/api/library/import", files={"file": ("lobby.zip", content)})

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == (
        "'lobby.zip' was not imported. It is not a .zip file OpenAVC can read. "
        "It may be damaged, cut short, or locked with a password. Export the project again."
    )
    assert [p.name for p in lib.iterdir() if not p.name.startswith(".")] == []


def test_an_archive_with_no_project_in_it_says_so(lib):
    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "x")

    response = TestClient(app).post("/api/library/import", files={"file": ("photos.zip", buf.getvalue())})

    assert response.status_code == 422
    assert response.json()["detail"] == "'photos.zip' was not imported. It holds no OpenAVC project file (.avc)."


def test_the_same_bundle_whole_is_imported(lib):
    assert library.import_project(_bundle(), "lobby.zip")["id"] == "lobby"
