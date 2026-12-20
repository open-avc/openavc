"""Import takes any Export the platform can make.

An Export carries the project's images and sounds, so it is as large as they
are: up to 5 GB of them (``core/asset_tree``). Import used to refuse a file
over 10 MB and read the whole file into memory, so the Export of a room with
real media could not come back in on another system. It now reads the bundle
from disk, refuses only what is larger than a whole project can be, and says
so first when the disk has no room for it.
"""

from __future__ import annotations

import json
import os
import tracemalloc
import zipfile
from collections import namedtuple
from pathlib import Path

import pytest

import openavc.core.project_library as plib
from openavc.core import asset_tree, custom_ui, whole_project
from openavc.core.project_library import create_blank_project, import_project

MB = 1024 * 1024


@pytest.fixture
def library(tmp_path, monkeypatch):
    lib = tmp_path / "saved_projects"
    lib.mkdir()
    monkeypatch.setattr(plib.config, "SAVED_PROJECTS_DIR", lib)
    return lib


def _bundle(path: Path, pid: str, assets: dict[str, int]) -> Path:
    """An Export-shaped zip at ``path``: a project file and assets of these sizes."""
    data = create_blank_project(pid, pid).model_dump(mode="json")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("project.avc", json.dumps(data))
        for name, size in assets.items():
            with zf.open(f"assets/{name}", "w") as member:
                for _ in range(size // MB):
                    member.write(os.urandom(MB))
    return path


def test_a_bundle_over_ten_megabytes_imports(library, tmp_path):
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 12 * MB})

    result = import_project(bundle, "lobby.zip")

    assert result["id"] == "lobby"
    assert (library / "lobby" / "assets" / "walkthrough.wav").stat().st_size == 12 * MB


def test_the_same_bundle_imports_from_its_bytes(library, tmp_path):
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 12 * MB})

    import_project(bundle.read_bytes(), "lobby.zip")

    assert (library / "lobby" / "assets" / "walkthrough.wav").stat().st_size == 12 * MB


def test_a_bundle_on_disk_is_imported_without_holding_it(library, tmp_path):
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 24 * MB, "plan.png": 8 * MB})

    tracemalloc.start()
    try:
        import_project(bundle, "lobby.zip")
        _now, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert (library / "lobby" / "assets" / "walkthrough.wav").stat().st_size == 24 * MB
    assert peak < 8 * MB


def test_the_largest_bundle_is_what_a_whole_project_can_hold():
    """The guard is the platform's own limits added up, not a fixed figure:
    every image and sound a project may hold, every custom control, and room
    for the project file, scripts, themes, drivers and plugins."""
    assert whole_project.MOST_BYTES >= asset_tree.MAX_TOTAL_SIZE + custom_ui.MAX_TOTAL_SIZE
    assert plib._MAX_DECOMPRESSED_SIZE == whole_project.MOST_BYTES


def test_a_bundle_larger_than_a_project_can_be_is_refused(library, tmp_path, monkeypatch):
    monkeypatch.setattr(plib, "_MAX_DECOMPRESSED_SIZE", 2 * MB)
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 3 * MB})

    with pytest.raises(ValueError, match="larger than a project can be"):
        import_project(bundle, "lobby.zip")

    assert not (library / "lobby").exists()


def test_no_room_on_the_disk_is_said_before_anything_is_written(library, tmp_path, monkeypatch):
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 4 * MB})
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(plib.shutil, "disk_usage", lambda _path: usage(100 * MB, 99 * MB, 1 * MB))

    with pytest.raises(plib.NoRoomForImport) as refused:
        import_project(bundle, "lobby.zip")

    assert "doesn't have room" in str(refused.value)
    assert "Free up disk space" in str(refused.value)
    assert not (library / "lobby").exists()


def test_a_project_file_on_its_own_keeps_the_size_a_save_takes(library, tmp_path):
    """A ``.avc`` is a project file, which no save makes over 10 MB."""
    big = tmp_path / "huge.avc"
    big.write_bytes(b" " * (10 * MB + 1))

    with pytest.raises(ValueError, match="10 MB"):
        import_project(big, "huge.avc")


def test_the_import_route_answers_no_room_in_words(library, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openavc.api.routes import project as project_routes

    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(plib.shutil, "disk_usage", lambda _path: usage(100 * MB, 99 * MB, 1 * MB))
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 4 * MB})

    answer = TestClient(app).post(
        "/api/library/import", files={"file": ("lobby.zip", bundle.read_bytes())},
    )

    assert answer.status_code == 507, answer.text
    assert "doesn't have room for this project" in answer.json()["detail"]
