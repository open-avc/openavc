"""A project's files deleted for someone who asked: all of them, or none.

Windows will not delete a file marked read-only, a mark a copy keeps, and
will not move a folder while another program has a file in it open; elsewhere
a folder that is not writable keeps what is in it. A delete clears the mark
and goes on, and one the system refuses says so with everything still there.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openavc.core import project_library as plib
from openavc.updater import backup as update_backup
from openavc.utils import tree_removal

from tests.test_ai_custom_ui_tools import (  # noqa: F401  (the fixtures)
    _run,
    handler,
    mock_agent,
    mock_engine,
)
from tests.test_ai_custom_ui_tools import _error, _result
from tests.test_custom_ui_files import client as ui_client, project_dir  # noqa: F401  (the fixtures)
from tests.test_project_library import (  # noqa: F401  (the fixtures)
    TestReplaceInLibrary as _Replace,
    _seed_project,
    sample_project_data,
    tmp_lib,
)

HELD_OPEN = "Close any program that has a file in it open, such as an editor or a backup tool, and try again."


def _read_only(folder: Path, name: str = "logo.png") -> Path:
    """A file in ``folder`` that this system will not delete as it stands."""
    folder.mkdir(parents=True, exist_ok=True)
    kept = folder / name
    kept.write_bytes(b"PNG")
    os.chmod(kept, stat.S_IREAD)
    os.chmod(folder, stat.S_IREAD | stat.S_IEXEC)
    return kept


def _refuse_moves(monkeypatch, *, held_open: bool) -> None:
    """The system refusing to move what is deleted, as Windows does while a
    program has a file in it open, whatever system runs the test."""
    def refused(src, dst):
        raise PermissionError(13, "Access is denied", str(src))

    monkeypatch.setattr(tree_removal, "_move", refused)
    monkeypatch.setattr(tree_removal, "OPEN_FILES_HOLD_A_FOLDER", held_open)


@pytest.fixture
def library_client(tmp_lib):  # noqa: F811
    from openavc.api.routes import project as project_routes

    app = FastAPI()
    app.include_router(project_routes.router, prefix="/api")
    return TestClient(app, raise_server_exceptions=False)


# --- The Project Library ---


def test_a_library_copy_holding_a_read_only_file_is_deleted(library_client, tmp_lib, sample_project_data):  # noqa: F811
    _seed_project(tmp_lib, "hall", sample_project_data)
    _read_only(tmp_lib / "hall" / "assets")

    answer = library_client.delete("/api/library/hall")

    assert answer.status_code == 200, answer.text
    assert list(tmp_lib.iterdir()) == []


def test_saving_over_a_library_copy_holding_a_read_only_file_works_every_time(tmp_lib, sample_project_data):  # noqa: F811
    _seed_project(tmp_lib, "huddle_101", sample_project_data)
    project, scripts, assets, ui = _Replace()._running(tmp_lib)
    os.chmod(assets / "logo.png", stat.S_IREAD)

    for name in ("First", "Second", "Third"):
        plib.replace_in_library("huddle_101", project, scripts, name, "", assets_dir=assets, ui_dir=ui)

        assert [p["name"] for p in plib.list_projects()] == [name]
        assert not [p.name for p in tmp_lib.iterdir() if p.name.startswith(".")]


@pytest.mark.parametrize("held_open, why", [
    (True, HELD_OPEN),
    (False, "Permission denied. Ensure the project directory has write permissions."),
])
def test_a_library_delete_the_system_refuses_says_so_and_keeps_the_copy_whole(
    library_client, tmp_lib, sample_project_data, monkeypatch, held_open, why,  # noqa: F811
):
    _seed_project(tmp_lib, "hall", sample_project_data, {"main.py": "# hall"})
    _refuse_moves(monkeypatch, held_open=held_open)

    answer = library_client.delete("/api/library/hall")

    assert answer.status_code == 500, answer.text
    assert answer.json() == {"detail": f"The project was not deleted from the library. {why}"}
    assert [p["id"] for p in plib.list_projects()] == ["hall"]
    assert (tmp_lib / "hall" / "scripts" / "main.py").read_text(encoding="utf-8") == "# hall"


@pytest.mark.skipif(os.name != "nt", reason="only Windows holds a folder in place while a file in it is open")
def test_a_library_copy_with_a_file_open_elsewhere_is_kept_whole_until_it_is_closed(
    library_client, tmp_lib, sample_project_data,  # noqa: F811
):
    _seed_project(tmp_lib, "hall", sample_project_data, {"a.py": "# a", "main.py": "# hall"})
    before = sorted(p.name for p in (tmp_lib / "hall").rglob("*"))

    with open(tmp_lib / "hall" / "scripts" / "main.py", "rb"):
        answer = library_client.delete("/api/library/hall")
        assert answer.status_code == 500, answer.text
        assert answer.json() == {"detail": f"The project was not deleted from the library. {HELD_OPEN}"}
        assert sorted(p.name for p in (tmp_lib / "hall").rglob("*")) == before

    assert library_client.delete("/api/library/hall").status_code == 200
    assert list(tmp_lib.iterdir()) == []


def test_a_start_removes_what_a_delete_cut_short_left(tmp_lib, sample_project_data):  # noqa: F811
    _seed_project(tmp_lib, "hall", sample_project_data)
    _seed_project(tmp_lib, f".0a1b2c3d{tree_removal.DELETING}", sample_project_data)

    plib.clear_passing_folders()

    assert [p.name for p in tmp_lib.iterdir()] == ["hall"]


# --- A custom control's folder, in the Programmer and by the AI Assistant ---


@pytest.mark.parametrize("path", ["dial", "dial/logo.png"])
def test_a_custom_control_holding_a_read_only_file_is_deleted(ui_client, project_dir, path):  # noqa: F811
    kept = _read_only(project_dir / "ui" / "dial")
    if path != "dial":
        os.chmod(kept.parent, stat.S_IRWXU)

    answer = ui_client.delete(f"/api/projects/default/ui/{path}")

    assert answer.status_code == 200, answer.text
    assert not (project_dir / "ui" / path).exists()
    assert not list((project_dir / "ui").rglob(f"*{tree_removal.DELETING}"))


def test_a_custom_control_the_system_will_not_delete_is_kept_whole_in_words(ui_client, project_dir, monkeypatch):  # noqa: F811
    kept = project_dir / "ui" / "dial" / "index.html"
    kept.parent.mkdir(parents=True)
    kept.write_text("<b>dial</b>", encoding="utf-8")
    _refuse_moves(monkeypatch, held_open=True)

    answer = ui_client.delete("/api/projects/default/ui/dial")

    assert answer.status_code == 500, answer.text
    assert answer.json() == {"detail": f"'dial' was not deleted. {HELD_OPEN}"}
    assert kept.is_file()


@pytest.mark.asyncio
async def test_the_assistant_deletes_a_custom_control_holding_a_read_only_file(
    handler, mock_engine, mock_agent, project_dir,  # noqa: F811
):
    _read_only(project_dir / "ui" / "dial")

    result = _result(await _run(handler, mock_engine, mock_agent, "delete_ui_file", {"path": "dial"}))

    assert result["status"] == "deleted"
    assert not (project_dir / "ui" / "dial").exists()


@pytest.mark.asyncio
async def test_the_assistant_is_told_why_a_custom_control_was_not_deleted(
    handler, mock_engine, mock_agent, project_dir, monkeypatch,  # noqa: F811
):
    kept = project_dir / "ui" / "dial" / "index.html"
    kept.parent.mkdir(parents=True)
    kept.write_text("<b>dial</b>", encoding="utf-8")
    _refuse_moves(monkeypatch, held_open=True)

    payload = await _run(handler, mock_engine, mock_agent, "delete_ui_file", {"path": "dial"})

    assert _error(payload) == f"'dial' was not deleted. {HELD_OPEN}"
    assert kept.is_file()


# --- What an update's rollback set aside, and the rule itself ---


def test_what_an_earlier_rollback_set_aside_is_cleared_whatever_is_marked_read_only(tmp_path):
    aside = tmp_path / "projects.before-restore"
    _read_only(aside / "hall" / "assets")

    update_backup._clear_aside_for(tmp_path, aside, "pre-update.zip")

    assert not aside.exists()


def test_a_link_is_removed_as_itself(tmp_path):
    kept = tmp_path / "elsewhere" / "logo.png"
    kept.parent.mkdir()
    kept.write_bytes(b"PNG")
    link = tmp_path / "linked"
    try:
        link.symlink_to(kept.parent, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not make links")

    assert tree_removal.clear_tree(link)

    assert not os.path.lexists(link)
    assert kept.read_bytes() == b"PNG"


def test_a_folder_that_cannot_be_removed_is_reported(tmp_path, monkeypatch, caplog):
    kept = tmp_path / "held" / "logo.png"
    kept.parent.mkdir()
    kept.write_bytes(b"PNG")

    def refused(*_args, ignore_errors=False, **_kwargs):
        if not ignore_errors:
            raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(tree_removal.shutil, "rmtree", refused)

    assert tree_removal.clear_tree(kept.parent) is False
    with pytest.raises(PermissionError):
        tree_removal.remove_tree(kept.parent)
    assert kept.is_file()
