"""A replace the system gets in the way of: a part of the project it will not
move, and what an earlier replace left behind.

Windows will not move a folder while another program has a file in it open,
and will not delete a file marked read-only, a mark a copy keeps. A replace
that meets the first says which part of the project could not be moved and
what to do, with the running project as it was. What a replace moved aside
is removed whatever is marked read-only, so the next one works; and a
working folder that still cannot be removed refuses the next replace in
words before anything is staged on top of it.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from openavc.core import project_swap
from openavc.core.project_loader import load_project
from openavc.utils import tree_removal

from tests.test_project_replace import (
    _hall_as_it_was,
    _library_lobby,
    _open_lobby,
    _saves_values,
    hall,  # noqa: F401  (the fixture)
)

#: What a replace answers on Windows when a folder of the project could not
#: be moved: a file in it that another program has open holds it there.
SCRIPTS_HELD = (
    "Not applied: the project's scripts folder could not be moved. Close any program that has a file in it "
    "open, such as an editor or a backup tool, and try again. The previous project is still running."
)


async def test_a_folder_the_system_will_not_move_is_named_in_the_answer(hall, tmp_path, monkeypatch):  # noqa: F811
    """The answer names the part of the project that could not be moved and
    says what to do, in Windows' words here whatever system runs the test."""
    library_id = _library_lobby(tmp_path, monkeypatch)
    monkeypatch.setattr(project_swap, "OPEN_FILES_HOLD_A_FOLDER", True)

    def refused(src: Path, dst: Path) -> None:
        raise PermissionError(13, "Access is denied", str(src), 5, str(dst))

    monkeypatch.setattr(project_swap, "_rename_on_disk", refused)

    resp = await _open_lobby(hall, library_id, monkeypatch)

    assert resp.status_code == 500, resp.text
    assert resp.json() == {"detail": SCRIPTS_HELD, "code": "not_applied"}
    _hall_as_it_was(hall)


@pytest.mark.skipif(os.name != "nt", reason="only Windows holds a folder in place while a file in it is open")
async def test_a_script_another_program_has_open_refuses_the_open_until_it_is_closed(hall, tmp_path, monkeypatch):  # noqa: F811
    library_id = _library_lobby(tmp_path, monkeypatch)

    with open(tmp_path / "scripts" / "main.py", "rb"):
        resp = await _open_lobby(hall, library_id, monkeypatch)
        assert resp.status_code == 500, resp.text
        assert resp.json() == {"detail": SCRIPTS_HELD, "code": "not_applied"}
        _hall_as_it_was(hall)

    resp = await _open_lobby(hall, library_id, monkeypatch)

    assert resp.status_code == 200, resp.text
    assert hall.project.project.name == "Lobby"
    assert not (tmp_path / project_swap.WORK_DIR).exists()


def test_what_a_swap_left_is_removed_whatever_in_it_is_marked_read_only(tmp_path):
    """Windows refuses to delete a file marked read-only; elsewhere a folder
    that is not writable keeps everything in it."""
    kept = project_swap.moved_aside(tmp_path) / "assets"
    kept.mkdir(parents=True)
    (kept / "logo.png").write_bytes(b"PNG")
    os.chmod(kept / "logo.png", stat.S_IREAD)
    os.chmod(kept, stat.S_IREAD | stat.S_IEXEC)

    project_swap.clear_leftovers(tmp_path)

    assert not (tmp_path / project_swap.WORK_DIR).exists()


async def test_a_read_only_file_a_replace_moved_aside_does_not_stop_the_next_one(hall, tmp_path, monkeypatch):  # noqa: F811
    """A copy keeps a file's read-only mark, so an opened project's logo can
    carry one; the next open moves it aside, and what it moved aside is
    removed all the same."""
    library_id = _library_lobby(tmp_path, monkeypatch)
    os.chmod(tmp_path / "library" / library_id / "assets" / "logo.png", stat.S_IREAD)

    for _ in range(3):
        resp = await _open_lobby(hall, library_id, monkeypatch)
        assert resp.status_code == 200, resp.text
        assert not (tmp_path / project_swap.WORK_DIR).exists()

    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-lobby"


async def test_what_an_earlier_replace_left_that_cannot_be_removed_refuses_the_next_in_words(hall, tmp_path, monkeypatch):  # noqa: F811
    """Nothing is staged on top of it, the answer says which folder is in
    the way, and the running project and its saved values go on."""
    library_id = _library_lobby(tmp_path, monkeypatch)
    left = project_swap.moved_aside(tmp_path) / "assets" / "held.png"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"PNG")
    monkeypatch.setattr(tree_removal, "shutil", SimpleNamespace(rmtree=lambda *args, **kwargs: None))

    resp = await _open_lobby(hall, library_id, monkeypatch)

    assert resp.status_code == 500, resp.text
    assert resp.json() == {"code": "not_applied", "detail": (
        "Not applied: a working folder an earlier project change left behind could not be removed "
        "(.replacing, in the project's folder). Close any program that has a file in it open, or "
        "delete that folder, and try again. The previous project is still running."
    )}
    assert left.is_file()
    assert not (tmp_path / project_swap.WORK_DIR / "new").exists()
    assert load_project(hall.project_path).project.name == "Hall"
    assert hall.project.project.name == "Hall"
    assert _saves_values(hall)
