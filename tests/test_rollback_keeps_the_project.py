"""A rollback keeps the projects as they are, and keeps the running project
under its own Backups before it changes anything, so the earlier release it
goes back to always has the project as it was in the Backups list.

An earlier release may not open a project a later one saved. Its start then
opens the newest backup it can, and the releases up to v0.41.0 write each
backup they try over the project file with no copy first, so without this
backup the project as the later release left it is gone from the Backups
list. An update to an earlier release sent from OpenAVC Cloud goes back the
same way and keeps it too; an update to a later release does not.
"""

from __future__ import annotations

import errno
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from openavc.core import backup_manager
from openavc.core.backup_manager import (
    KIND_AUTO,
    KIND_CHANGE,
    archived_project,
    backups_since_replaced,
    create_backup,
    list_backups,
)
from openavc.core.project_loader import ProjectConfig, ProjectMeta, save_project
from tests.test_update_exit import LINUX, _manager

pytestmark = pytest.mark.usefixtures("under_its_service")


def _project(data: Path) -> Path:
    """The running project, with a script beside it, at the manager's path."""
    project = data / "project.avc"
    save_project(project, ProjectConfig(project=ProjectMeta(id="hall", name="Main Hall", uuid="hall-1")))
    (data / "scripts").mkdir()
    (data / "scripts" / "hall.py").write_text("# hall\n", encoding="utf-8")
    return project


class _Rollback:
    """A person's rollback from 0.40.0 to ``target``, whose swap is
    recorded and never run."""

    def __init__(self, target: str = "0.39.0") -> None:
        self.target = target
        self.swapped = False

    def _swap(self, *_args, **_kwargs) -> bool:
        self.swapped = True
        return True

    async def __call__(self, mgr) -> dict:
        with patch("openavc.updater.manager.__version__", "0.40.0"), \
                patch("openavc.updater.rollback.can_rollback", return_value=True), \
                patch("openavc.updater.rollback.rollback_target_version", return_value=self.target), \
                patch("openavc.updater.rollback.perform_rollback", self._swap), \
                patch.object(mgr, "_end_process"):
            return await mgr.rollback()


@pytest.mark.asyncio
async def test_a_rollback_keeps_the_running_project_under_its_backups(tmp_path):
    project = _project(tmp_path)
    before = project.read_bytes()
    mgr = _manager(tmp_path, LINUX)

    assert (await _Rollback()(mgr))["success"] is True

    (kept,) = list_backups(project)
    assert (kept.reason, kept.kind, kept.project_uuid) == ("Before rolling back to v0.39.0", KIND_CHANGE, "hall-1")
    assert archived_project(tmp_path / kept.filename) == before
    assert project.read_bytes() == before, "a rollback changed the project"


@pytest.mark.asyncio
async def test_a_rollback_to_a_version_it_cannot_read_names_none(tmp_path):
    project = _project(tmp_path)
    mgr = _manager(tmp_path, LINUX)

    assert (await _Rollback(target="")(mgr))["success"] is True

    assert [b.reason for b in list_backups(project)] == ["Before rolling back to an earlier version"]


@pytest.mark.asyncio
async def test_a_rollback_whose_project_cannot_be_kept_stops_before_anything_changes(tmp_path):
    _project(tmp_path)
    mgr = _manager(tmp_path, LINUX)
    rollback = _Rollback()

    def full_disk(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device", "/data/projects/default/backups/x.zip")

    with patch("openavc.core.backup_manager.create_backup", full_disk):
        answer = await rollback(mgr)

    error = ("Rollback failed: the projects and settings could not be backed up first. "
             "The disk is full. Free up disk space and try again.")
    assert answer == {"success": False, "error": error}
    assert not rollback.swapped


@pytest.mark.asyncio
async def test_a_rollback_with_no_project_file_goes_ahead(tmp_path):
    mgr = _manager(tmp_path, LINUX)

    assert (await _Rollback()(mgr))["success"] is True
    assert not (tmp_path / "backups").exists() or not list(Path(tmp_path, "backups").glob("backup_*.zip"))


@pytest.mark.asyncio
@pytest.mark.parametrize("to_version, kept", [
    ("0.39.0", ["Before rolling back to v0.39.0"]),
    ("0.41.0", []),
    ("0.40.0", []),
])
async def test_an_update_keeps_the_project_only_when_it_goes_back(tmp_path, to_version, kept):
    """The cloud sends an update to an earlier release as a rollback; one to
    the same or a later release changes no project in Backups."""
    project = _project(tmp_path)
    mgr = _manager(tmp_path, LINUX)

    with patch("openavc.updater.manager.__version__", "0.40.0"):
        await mgr._back_up(to_version)

    assert [b.reason for b in list_backups(project)] == kept


def test_the_kept_project_is_no_replace_so_a_start_reads_past_it(tmp_path):
    """A start that cannot open the project walks its backups newest first,
    and stops at one taken before another project replaced it. The backup a
    rollback keeps holds the same project, so the walk goes on past it to the
    older ones, with its kind read and with its reason alone (an earlier
    release reads no kind)."""
    project = _project(tmp_path)
    older = create_backup(project, "Automatic backup", kind=KIND_AUTO)
    newest = create_backup(project, "Before rolling back to v0.39.0", kind=KIND_CHANGE)
    assert older is not None and newest is not None

    assert len(backups_since_replaced(project)) == 2
    meta = backup_manager._read_zip_meta(newest)
    assert not backup_manager._before_a_replace("", meta["reason"])
    assert json.loads(archived_project(newest))["project"]["uuid"] == "hall-1"
