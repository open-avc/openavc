"""The AI Assistant's Undo puts back the whole project, its files included.

The Programmer asks for a copy of the project before each message
(``POST /api/project/undo-points``) and Undo or Revert all puts one back
(``POST /api/project/undo-points/{id}/restore``). It used to keep the project
document alone, in the browser, so a script the assistant had rewritten kept
the assistant's code after an Undo, and one it had deleted came back in the
list with no file behind it.

An Undo goes back within one running project, so it is not a Restore: the
variables keep the values the room has now, what somebody else added beside
the project since stays, and the backup it takes is one of the same project.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest
from openavc.core import ai_undo, backup_manager, project_recovery
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.project_migration import CURRENT_VERSION
from openavc.main import app

SCRIPT = "# version one\n"
CONTROL = "<p>version one</p>"
LEVEL = {"id": "level", "type": "number", "default": 0, "persist": True}
SCENE = {"id": "scene", "type": "string", "default": "off"}


def _document(name: str = "Hall", stamp: str = "stamp-hall", variables: tuple = (LEVEL, SCENE)) -> dict:
    return {
        "openavc_version": CURRENT_VERSION,
        "project": {"id": name.lower(), "name": name, "uuid": stamp},
        "variables": list(variables),
        "scripts": [{"id": "main", "file": "main.py"}],
    }


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A project with a file in each of its trees and a saved value."""
    room = tmp_path / "room"
    for path, text in {
        "scripts/main.py": SCRIPT,
        "ui/dial/index.html": CONTROL,
        "assets/logos/hall.png": "PNG-hall",
        "themes/hall.json": '{"id": "hall", "name": "Hall"}',
        "state.json": '{"var.level": 7}',
        "project.avc": json.dumps(_document()),
    }.items():
        (room / path).parent.mkdir(parents=True, exist_ok=True)
        (room / path).write_bytes(text.encode("utf-8"))
    return room


@pytest.fixture
def engine(folder: Path):
    """A real engine on that project, its variables seeded and saved as a
    start leaves them; nothing else started."""
    running = Engine(str(folder / "project.avc"))
    running.project = load_project(running.project_path)
    running._start_variables()
    rest.set_engine(running)
    yield running
    rest.set_engine(None)
    running.persister.stop()


@pytest.fixture
def client(engine: Engine) -> TestClient:
    return TestClient(app)


def _point(client: TestClient) -> str:
    answer = client.post("/api/project/undo-points")
    assert answer.status_code == 200, answer.json()
    return answer.json()["id"]


def _undo(client: TestClient, point: str, **headers: str):
    return client.post(f"/api/project/undo-points/{point}/restore", headers=headers)


def _undone(client: TestClient, point: str) -> dict:
    answer = _undo(client, point)
    assert answer.status_code == 200, answer.json()
    return answer.json()


def _save(client: TestClient, document: dict) -> None:
    answer = client.put("/api/project", json=document)
    assert answer.status_code == 200, answer.json()


def _ids(engine: Engine, section: str) -> list[str]:
    return [entry.id for entry in getattr(engine.project, section)]


# --- What comes back -------------------------------------------------------------


def test_a_script_the_assistant_rewrote_has_its_code_back(client, folder):
    point = _point(client)
    (folder / "scripts" / "main.py").write_text("# version two\n", encoding="utf-8")

    _undone(client, point)

    assert (folder / "scripts" / "main.py").read_text(encoding="utf-8") == SCRIPT


def test_a_script_the_assistant_deleted_comes_back_with_its_file(client, engine, folder):
    point = _point(client)
    assert client.delete("/api/scripts/main").status_code == 200
    assert not (folder / "scripts" / "main.py").exists()

    _undone(client, point)

    assert _ids(engine, "scripts") == ["main"]
    assert (folder / "scripts" / "main.py").read_text(encoding="utf-8") == SCRIPT


def test_a_script_the_assistant_added_goes_with_its_file(client, engine, folder):
    point = _point(client)
    (folder / "scripts" / "extra.py").write_text("# new\n", encoding="utf-8")
    document = _document()
    document["scripts"].append({"id": "extra", "file": "extra.py"})
    _save(client, document)
    assert _ids(engine, "scripts") == ["main", "extra"]

    _undone(client, point)

    assert _ids(engine, "scripts") == ["main"]
    assert not (folder / "scripts" / "extra.py").exists()


def test_a_custom_controls_files_are_as_they_were(client, folder):
    point = _point(client)
    (folder / "ui" / "dial" / "index.html").write_text("<p>version two</p>", encoding="utf-8")
    (folder / "ui" / "dial" / "extra.js").write_text("let x;", encoding="utf-8")

    _undone(client, point)

    assert (folder / "ui" / "dial" / "index.html").read_text(encoding="utf-8") == CONTROL
    assert not (folder / "ui" / "dial" / "extra.js").exists()


def test_an_image_the_assistant_deleted_comes_back(client, folder):
    point = _point(client)
    (folder / "assets" / "logos" / "hall.png").unlink()

    _undone(client, point)

    assert (folder / "assets" / "logos" / "hall.png").read_bytes() == b"PNG-hall"


def test_a_reply_can_be_undone_after_a_later_one_was(client, folder):
    """Undo on the last reply, then Revert all: each has its own copy, and
    putting one back uses up neither."""
    script = folder / "scripts" / "main.py"
    first = _point(client)
    script.write_text("# version two\n", encoding="utf-8")
    second = _point(client)
    script.write_text("# version three\n", encoding="utf-8")

    _undone(client, second)
    assert script.read_text(encoding="utf-8") == "# version two\n"
    _undone(client, first)
    assert script.read_text(encoding="utf-8") == SCRIPT


def test_a_deleted_devices_login_comes_back_with_it(client, engine, folder):
    """The assistant deletes a device; long after, its login is swept from
    this system. The copy holds it sealed, so the device returns with it."""
    from openavc.core.device_logins import SAVED_LOGIN

    device = {"id": "projector", "driver": "acme_widget", "name": "Projector",
              "config": {"password": "Pw-Projector"}}
    _save(client, {**_document(), "devices": [device]})
    assert engine.project.devices[0].config["password"] == SAVED_LOGIN
    point = _point(client)
    _save(client, _document())
    engine.device_logins._commit({})

    _undone(client, point)

    assert _ids(engine, "devices") == ["projector"]
    assert engine.device_logins.login("projector", "acme_widget", "password") == "Pw-Projector"


# --- What stays as it is now -----------------------------------------------------


def test_the_variables_keep_the_values_the_room_has_now(client, engine, folder):
    """A Restore starts every variable from its saved value or its default.
    An Undo in a room that is running must not: nothing the assistant wrote
    to the project moved them."""
    point = _point(client)
    engine.state.set("var.level", 42, source="ui")
    engine.state.set("var.scene", "movie", source="ui")

    _undone(client, point)

    assert engine.state.get("var.level") == 42
    assert engine.state.get("var.scene") == "movie"
    assert json.loads((folder / "state.json").read_text(encoding="utf-8")) == {"var.level": 42}
    engine.state.set("var.level", 43, source="ui")
    engine.persister.flush()
    assert json.loads((folder / "state.json").read_text(encoding="utf-8")) == {"var.level": 43}


def test_a_variable_the_assistant_deleted_comes_back_on_its_saved_value(client, engine):
    point = _point(client)
    _save(client, _document(variables=(SCENE,)))
    assert engine.state.get("var.level") is None

    _undone(client, point)

    assert engine.state.get("var.level") == 7


def test_a_value_set_just_before_the_message_is_the_one_that_comes_back(client, engine):
    """The saved values are written a moment after they change; the copy
    holds the one the room had, not the one last written."""
    engine.state.set("var.level", 11, source="ui")
    point = _point(client)
    _save(client, _document(variables=(SCENE,)))

    _undone(client, point)

    assert engine.state.get("var.level") == 11


def test_an_image_and_a_theme_added_since_stay(client, folder):
    """The assistant can neither upload an image nor write a theme, so one
    that is new or changed since the message is somebody else's work."""
    point = _point(client)
    (folder / "assets" / "new.png").write_bytes(b"PNG-new")
    (folder / "assets" / "logos" / "hall.png").unlink()
    (folder / "assets" / "logos" / "hall.png").write_bytes(b"PNG-replaced")
    (folder / "themes" / "hall.json").write_text('{"id": "hall", "name": "Edited"}', encoding="utf-8")
    (folder / "themes" / "new.json").write_text('{"id": "new", "name": "New"}', encoding="utf-8")

    _undone(client, point)

    assert (folder / "assets" / "new.png").read_bytes() == b"PNG-new"
    assert (folder / "assets" / "logos" / "hall.png").read_bytes() == b"PNG-replaced"
    assert json.loads((folder / "themes" / "hall.json").read_text(encoding="utf-8"))["name"] == "Edited"
    assert (folder / "themes" / "new.json").is_file()


def test_a_file_beside_the_scripts_that_no_backup_holds_stays(client, folder):
    data = folder / "scripts" / "data" / "rooms.csv"
    data.parent.mkdir()
    data.write_text("hall,1\n", encoding="utf-8")
    point = _point(client)

    _undone(client, point)

    assert data.read_text(encoding="utf-8") == "hall,1\n"


def test_the_notice_a_start_left_stays_until_it_is_dismissed(client, folder):
    project_recovery.record(
        folder, outcome=project_recovery.RESTORED, reason=project_recovery.UNREADABLE,
        backup="backups/older.zip", cutoff="2026-01-01T00:00:00+00:00",
    )
    point = _point(client)

    _undone(client, point)

    assert project_recovery.read(folder) is not None


def test_the_project_as_it_was_before_the_undo_is_in_backups(client, folder):
    """Listed as a change to this project, so it neither pushes out the
    backups of replaced projects nor stops a start from reading older ones."""
    point = _point(client)
    (folder / "scripts" / "main.py").write_text("# version two\n", encoding="utf-8")

    _undone(client, point)

    (taken,) = backup_manager.list_backups(folder / "project.avc")
    assert taken.reason == "Before undoing AI changes"
    assert taken.kind == backup_manager.KIND_CHANGE
    assert client.post(f"/api/backups/{taken.filename}/restore").status_code == 200
    assert (folder / "scripts" / "main.py").read_text(encoding="utf-8") == "# version two\n"


# --- When it cannot be undone ----------------------------------------------------


def test_a_project_changed_since_the_tab_read_it_is_not_written_over(client, engine, folder):
    point = _point(client)
    read = client.get("/api/project").headers["etag"]
    _save(client, {**_document(), "devices": []})
    (folder / "scripts" / "main.py").write_text("# version two\n", encoding="utf-8")

    refused = _undo(client, point, **{"If-Match": read})

    assert refused.status_code == 409
    assert refused.json()["code"] == "conflict"
    assert (folder / "scripts" / "main.py").read_text(encoding="utf-8") == "# version two\n"
    assert backup_manager.list_backups(folder / "project.avc") == []


def test_the_answer_carries_the_projects_new_revision(client):
    point = _point(client)
    answer = _undo(client, point, **{"If-Match": client.get("/api/project").headers["etag"]})

    assert answer.status_code == 200
    assert answer.headers["etag"] == client.get("/api/project").headers["etag"]


def test_another_project_opened_since_is_left_alone(client, engine, folder):
    point = _point(client)
    opened = client.post("/api/project/create-blank", json={"project_name": "Lobby"})
    assert opened.status_code == 200

    refused = _undo(client, point)

    assert refused.status_code == 409
    assert "Another project has been opened" in refused.json()["detail"]
    assert engine.project.project.name == "Lobby"
    assert load_project(folder / "project.avc").project.name == "Lobby"


@pytest.mark.parametrize("point", ["0" * 32, "..", "%2e%2e%2fbackups", "not-an-id"])
def test_a_copy_that_is_not_kept_is_answered_so(client, folder, point):
    _point(client)

    assert _undo(client, point).status_code == 404
    assert load_project(folder / "project.avc").project.name == "Hall"


def _damaged_zip(archive: Path) -> None:
    archive.write_bytes(b"not a zip")


def _damaged_project(archive: Path) -> None:
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("project.avc", "{ not a project")


@pytest.mark.parametrize("damage", [_damaged_zip, _damaged_project])
def test_a_copy_that_cannot_be_read_changes_nothing(client, folder, damage):
    point = _point(client)
    damage(folder / "backups" / "ai_undo" / point / "project.zip")

    refused = _undo(client, point)

    assert refused.status_code == 422
    assert load_project(folder / "project.avc").project.name == "Hall"


def test_a_copy_that_could_not_be_saved_leaves_nothing_behind(client, folder, monkeypatch):
    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(ai_undo, "write_project_zip", full)

    refused = client.post("/api/project/undo-points")

    assert refused.status_code == 500
    assert "full" in refused.json()["detail"]
    assert list((folder / "backups" / "ai_undo").iterdir()) == []


def test_a_copy_is_on_disk_before_it_can_be_found(client, folder, monkeypatch):
    real, seen = ai_undo.flush_tree, []

    def flushed(building: Path) -> None:
        seen.append((sorted(p.name for p in building.iterdir()), len(ai_undo._POINT.findall(building.name))))
        assert not (building.parent / building.name.removeprefix(".")).exists()
        real(building)

    monkeypatch.setattr(ai_undo, "flush_tree", flushed)

    point = _point(client)

    assert seen == [(["assets", "project.zip"], 1)]
    assert (folder / "backups" / "ai_undo" / point / "project.zip").is_file()


def test_an_undo_the_system_cannot_take_leaves_everything_as_it_was(client, engine, folder, monkeypatch):
    point = _point(client)
    (folder / "scripts" / "main.py").write_text("# version two\n", encoding="utf-8")
    _save(client, _document(variables=(SCENE,)))
    engine.state.set("var.scene", "movie", source="ui")
    real, runs = engine._reconcile, []

    async def fails_once(run):
        runs.append(run)
        if len(runs) == 1:
            raise RuntimeError("a part would not start")
        await real(run)

    monkeypatch.setattr(engine, "_reconcile", fails_once)

    refused = _undo(client, point)

    assert refused.status_code == 500
    assert refused.json()["code"] == "not_applied"
    assert (folder / "scripts" / "main.py").read_text(encoding="utf-8") == "# version two\n"
    assert engine.state.get("var.scene") == "movie"
    assert engine.state.get("var.level") is None
    monkeypatch.undo()
    _undone(client, point)
    assert engine.state.get("var.level") == 7


# --- What it costs ---------------------------------------------------------------


def test_the_images_are_linked_and_not_copied(client, folder):
    """A project can hold gigabytes of sound and pictures; a copy of them
    before every message would fill the disk."""
    point = _point(client)

    held = folder / "backups" / "ai_undo" / point / "assets" / "logos" / "hall.png"
    assert os.path.samefile(held, folder / "assets" / "logos" / "hall.png")


@pytest.mark.parametrize("room_for_copies", [True, False])
def test_a_disk_that_takes_no_links_gets_copies_up_to_a_limit(client, folder, monkeypatch, room_for_copies):
    def no_links(*_args, **_kwargs):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(ai_undo.os, "link", no_links)
    monkeypatch.setattr(ai_undo, "COPIED_AT_MOST", 100 if room_for_copies else 1)

    answer = client.post("/api/project/undo-points")

    if not room_for_copies:
        assert answer.status_code == 500
        assert list((folder / "backups" / "ai_undo").iterdir()) == []
        return
    (folder / "assets" / "logos" / "hall.png").unlink()
    _undone(client, answer.json()["id"])
    assert (folder / "assets" / "logos" / "hall.png").read_bytes() == b"PNG-hall"


def test_only_the_newest_copies_are_kept(client, folder, monkeypatch):
    monkeypatch.setattr(ai_undo, "KEPT", 2)
    points = [_point(client) for _ in range(3)]

    kept = {path.name for path in (folder / "backups" / "ai_undo").iterdir()}

    assert kept == set(points[1:])
    assert _undo(client, points[0]).status_code == 404
    _undone(client, points[1])


def test_the_copies_are_not_listed_as_backups(client):
    _point(client)

    assert client.get("/api/backups").json()["backups"] == []


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_a_copy_is_readable_by_its_owner_only(client, folder):
    """It holds the project file, which can carry a PIN or a key."""
    point = _point(client)

    kept = folder / "backups" / "ai_undo"
    assert stat.S_IMODE(kept.stat().st_mode) == 0o700
    assert stat.S_IMODE((kept / point / "project.zip").stat().st_mode) == 0o600
