"""Import takes any Export the platform can make.

An Export carries the project's images and sounds, so it is as large as they
are: up to 5 GB of them (``core/asset_tree``). Import used to refuse a file
over 10 MB and read the whole file into memory, so the Export of a room with
real media could not come back in on another system. It now reads the bundle
from disk, refuses only what is larger than a whole project can be, and says
so first when the disk has no room for it.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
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
    assert "doesn't have room" in answer.json()["detail"]


# --- the upload, as the Import door receives it ------------------------------


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openavc.api.routes import project as project_routes

    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")
    return TestClient(app)


def test_the_upload_lands_in_the_library_s_own_folder_and_is_gone_after(library, tmp_path, monkeypatch):
    """Not the system's temporary folder, which some Linux systems hold in
    memory: the library's incoming folder, on the disk the copy goes to."""
    seen = []
    write_copy = plib._write_zip_copy

    def spy(source, override_id):
        seen.append((Path(source), Path(source).exists(), threading.current_thread() is threading.main_thread()))
        return write_copy(source, override_id)

    monkeypatch.setattr(plib, "_write_zip_copy", spy)
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 12 * MB})

    answer = _client().post("/api/library/import", files={"file": ("lobby.zip", bundle.read_bytes())})

    assert answer.status_code == 200, answer.text
    (landed, existed, on_main_thread), = seen
    assert landed.parent == library / ".incoming"
    assert existed
    assert not landed.exists()
    assert (library / "lobby" / "assets" / "walkthrough.wav").stat().st_size == 12 * MB


def test_the_copy_is_written_off_the_event_loop(library, tmp_path, monkeypatch):
    threads = []
    write_copy = plib._write_zip_copy

    def spy(source, override_id):
        threads.append(threading.current_thread().name)
        return write_copy(source, override_id)

    monkeypatch.setattr(plib, "_write_zip_copy", spy)
    loop_thread = []

    async def loop_name():
        loop_thread.append(threading.current_thread().name)

    from openavc.api.routes import project as project_routes
    real = project_routes._received_import

    async def received(request):
        await loop_name()
        return await real(request)

    monkeypatch.setattr(project_routes, "_received_import", received)
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 1 * MB})

    assert _client().post("/api/library/import", files={"file": ("lobby.zip", bundle.read_bytes())}).status_code == 200
    assert threads and loop_thread and threads[0] != loop_thread[0]


def test_an_upload_larger_than_a_project_can_be_is_refused_before_it_is_read(library, tmp_path, monkeypatch):
    monkeypatch.setattr(plib, "_MAX_DECOMPRESSED_SIZE", 1 * MB)
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 2 * MB})

    answer = _client().post("/api/library/import", files={"file": ("lobby.zip", bundle.read_bytes())})

    assert answer.status_code == 413, answer.text
    assert "larger than a project can be" in answer.json()["detail"]
    assert list((library / ".incoming").glob("*")) == []


def test_an_upload_the_disk_has_no_room_for_is_refused_before_it_is_read(library, tmp_path, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(plib.shutil, "disk_usage", lambda _path: usage(100 * MB, 99 * MB, 1 * MB))
    copies = []
    monkeypatch.setattr(plib, "_write_zip_copy", lambda *args: copies.append(args))
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 2 * MB})

    answer = _client().post("/api/library/import", files={"file": ("lobby.zip", bundle.read_bytes())})

    assert answer.status_code == 507, answer.text
    assert "doesn't have room" in answer.json()["detail"]
    assert copies == []
    assert list((library / ".incoming").glob("*")) == []


def test_the_id_field_still_names_the_copy(library, tmp_path):
    bundle = _bundle(tmp_path / "lobby.zip", "lobby", {})

    answer = _client().post(
        "/api/library/import", files={"file": ("lobby.zip", bundle.read_bytes())}, data={"id": "east_lobby"},
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["project_id"] == "east_lobby"


def test_an_upload_with_no_file_says_how_to_send_one(library):
    answer = _client().post("/api/library/import", data={"id": "east_lobby"})

    assert answer.status_code == 422, answer.text
    assert "'file'" in answer.json()["detail"]


def test_a_project_file_on_its_own_still_imports_through_the_door(library, tmp_path):
    data = create_blank_project("lobby", "Lobby").model_dump(mode="json")

    answer = _client().post("/api/library/import", files={"file": ("lobby.avc", json.dumps(data).encode())})

    assert answer.status_code == 200, answer.text
    assert (library / "lobby" / "project.avc").is_file()


# --- the Export it came from -------------------------------------------------


def test_a_library_export_is_built_in_a_file_without_holding_it(library, tmp_path):
    import_project(_bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 24 * MB}), "lobby.zip")
    outgoing = tmp_path / "outgoing"
    outgoing.mkdir()

    tracemalloc.start()
    try:
        built, filename = plib.export_project_to(outgoing, "lobby")
        _now, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert filename == "lobby.zip"
    assert built.parent == outgoing
    with zipfile.ZipFile(built) as zf:
        assert zf.getinfo("assets/walkthrough.wav").file_size == 24 * MB
    assert peak < 8 * MB


def test_a_library_export_is_sent_from_its_file_and_the_file_removed(library, tmp_path):
    import_project(_bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 2 * MB}), "lobby.zip")

    answer = _client().get("/api/library/lobby/export")

    assert answer.status_code == 200, answer.text
    assert answer.headers["content-disposition"] == 'attachment; filename="lobby.zip"'
    assert not (library / ".outgoing").exists()
    received = tmp_path / "received.zip"
    received.write_bytes(answer.content)
    import_project(received, "received.zip", override_id="lobby_again")
    assert (library / "lobby_again" / "assets" / "walkthrough.wav").stat().st_size == 2 * MB


def test_an_export_builds_its_file_off_the_event_loop(library, tmp_path, monkeypatch):
    import_project(_bundle(tmp_path / "lobby.zip", "lobby", {}), "lobby.zip")
    threads = []
    write = plib._write_bundle

    def spy(*args, **kwargs):
        threads.append(threading.current_thread() is threading.main_thread())
        return write(*args, **kwargs)

    monkeypatch.setattr(plib, "_write_bundle", spy)

    assert _client().get("/api/library/lobby/export").status_code == 200
    assert threads == [False]


# --- what is still read whole, a copy in progress, files passing through ------


def _deflated(path: Path, files: dict[str, bytes], pid: str = "lobby") -> Path:
    data = create_blank_project(pid, pid).model_dump(mode="json")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project.avc", json.dumps(data))
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def test_a_script_that_unpacks_past_what_is_read_whole_is_refused(library, tmp_path, monkeypatch):
    """Only images and sound are copied in blocks: a script, theme, driver or
    plugin file is read whole, so those together stay bounded however large
    the images and sound may be. A few kilobytes of zeros can unpack to that."""
    monkeypatch.setattr(whole_project, "REST_BYTES", 1 * MB)
    bundle = _deflated(tmp_path / "lobby.zip", {"scripts/main.py": b"0" * (3 * MB)})
    assert bundle.stat().st_size < 64 * 1024

    with pytest.raises(ValueError, match="scripts, custom controls, themes, drivers and plugins"):
        import_project(bundle, "lobby.zip")

    assert not (library / "lobby").exists()


def test_images_and_sound_are_held_to_what_a_project_may_hold(library, tmp_path, monkeypatch):
    monkeypatch.setattr(asset_tree, "MAX_TOTAL_SIZE", 1 * MB)
    bundle = _deflated(tmp_path / "lobby.zip", {"assets/walkthrough.wav": b"0" * (2 * MB)})

    with pytest.raises(ValueError, match="images and sound"):
        import_project(bundle, "lobby.zip")


def test_the_library_lists_no_copy_while_its_files_are_written(library, tmp_path, monkeypatch):
    listed_meanwhile = []
    extract = plib._extract_beside

    def watching(zf, member, project_dir):
        extract(zf, member, project_dir)
        listed_meanwhile.extend(p["id"] for p in plib.list_projects())

    monkeypatch.setattr(plib, "_extract_beside", watching)

    import_project(_bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 1 * MB}), "lobby.zip")

    assert "lobby" not in listed_meanwhile
    assert [p["id"] for p in plib.list_projects()] == ["lobby"]
    assert sorted(p.name for p in library.iterdir()) == ["lobby"]


def test_a_copy_that_another_import_finished_first_is_a_collision(library, tmp_path, monkeypatch):
    extract = plib._extract_beside

    def racing(zf, member, project_dir):
        extract(zf, member, project_dir)
        (library / "lobby").mkdir()
        (library / "lobby" / "project.avc").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(plib, "_extract_beside", racing)

    with pytest.raises(plib.ProjectExistsError):
        import_project(_bundle(tmp_path / "lobby.zip", "lobby", {}), "lobby.zip")

    assert sorted(p.name for p in library.iterdir()) == ["lobby"]


async def test_a_cancelled_download_leaves_no_export_file(library, tmp_path):
    from openavc.api.routes import project as project_routes

    import_project(_bundle(tmp_path / "lobby.zip", "lobby", {"walkthrough.wav": 2 * MB}), "lobby.zip")
    answer = await project_routes.export_library_project("lobby")
    sent = Path(answer.path)
    assert sent.parent == library / ".outgoing" and sent.exists()

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        if message["type"] == "http.response.body":
            raise OSError("the browser went away")

    scope = {"type": "http", "method": "GET", "headers": [], "path": "/"}
    with pytest.raises(OSError):
        await answer(scope, receive, send)

    assert not sent.exists()
    assert not (library / ".outgoing").exists()


def test_a_start_clears_what_uploads_exports_and_copies_left(library):
    (library / "lobby").mkdir()
    (library / "lobby" / "project.avc").write_text("{}", encoding="utf-8")
    for leftover in (".incoming/upload.tmp", ".outgoing/export-1.zip", ".lobby.1a2b.importing/project.avc"):
        (library / leftover).parent.mkdir(parents=True, exist_ok=True)
        (library / leftover).write_bytes(b"left")

    plib.clear_passing_folders()

    assert sorted(p.name for p in library.iterdir()) == ["lobby"]


def test_a_file_that_cannot_be_removed_does_not_fail_what_it_passed_through(tmp_path, monkeypatch):
    from openavc.api import upload_to_disk

    passed = tmp_path / "incoming" / "upload.tmp"
    passed.parent.mkdir()
    passed.write_bytes(b"x")

    def refuse(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "unlink", refuse)

    upload_to_disk.remove_sent(passed)
