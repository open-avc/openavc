"""A project saved in an earlier format is saved back in this release's
format on its first load. A save that fails there (a full disk, a file another
program holds) never fails the load: the project runs as updated, its file is
left as it was, and the next load updates it again. A start never puts a
backup in its place for it, which would bring the room up without the edits
made since that backup.

Every project here is invented (Acme).
"""

from __future__ import annotations

import errno
import json
import logging
import os
import sys
from pathlib import Path

import pytest

from openavc.core import backup_manager, project_loader, project_recovery
from openavc.core.project_loader import ProjectSaveError, load_project
from openavc.core.project_migration import CURRENT_VERSION

EARLIER_FORMAT = "0.18.0"


def _project(folder: Path, name: str) -> Path:
    path = folder / "project.avc"
    path.write_text(json.dumps({
        "openavc_version": EARLIER_FORMAT,
        "project": {"id": "acme_room", "name": name, "uuid": "5c1e-acme-room"},
    }), encoding="utf-8")
    return path


def _full_disk(monkeypatch) -> None:
    def save(path, project, *args, **kwargs):
        raise ProjectSaveError(OSError(errno.ENOSPC, "No space left on device", str(path)))

    monkeypatch.setattr(project_loader, "save_project", save)


def test_a_failed_save_of_the_updated_format_leaves_the_project_loaded(tmp_path, monkeypatch, caplog):
    path = _project(tmp_path, "Acme Room")
    before = path.read_bytes()
    _full_disk(monkeypatch)

    with caplog.at_level(logging.WARNING):
        project = load_project(path)

    assert project.project.name == "Acme Room"
    assert project.openavc_version == CURRENT_VERSION
    assert path.read_bytes() == before
    assert "could not be written to its file" in caplog.text


def test_the_start_runs_the_project_itself_not_an_older_backup(tmp_path, monkeypatch):
    """The edit made since the last backup is in what runs."""
    _project(tmp_path, "Acme Room")
    backup_manager.create_backup(tmp_path / "project.avc", "Auto-backup")
    path = _project(tmp_path, "Acme Room (edited)")
    _full_disk(monkeypatch)

    project = project_recovery.load_or_recover(path)

    assert project.project.name == "Acme Room (edited)"
    assert project_recovery.read(tmp_path) is None


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="a folder's write permission does not stop this user writing",
)
def test_a_project_folder_that_cannot_be_written_still_starts_its_own_project(tmp_path):
    folder = tmp_path / "default"
    folder.mkdir()
    path = _project(folder, "Acme Room (edited)")
    before = path.read_bytes()
    folder.chmod(0o555)
    try:
        project = project_recovery.load_or_recover(path)
    finally:
        folder.chmod(0o755)

    assert project.project.name == "Acme Room (edited)"
    assert path.read_bytes() == before
