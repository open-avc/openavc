"""The backup a person's rollback takes before it changes anything has its
own name and keep count, apart from the backup an update takes
(updater/backup.py). The automatic rollback restores an update's backup,
found by its name; a rollback's is never restored by anything, and is the
only copy of the projects as the newer version left them. So rolling back
never trims away the backups taken before the updates, an update never trims
away a rollback's, and the automatic rollback never takes a rollback's
backup for an update's.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from openavc.updater import backup
from openavc.updater.rollback import _find_pre_update_backup
from tests.test_update_exit import LINUX, _manager

pytestmark = pytest.mark.usefixtures("under_its_service")


def _data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "projects" / "default").mkdir(parents=True)
    (data / "projects" / "default" / "project.avc").write_text("{}", encoding="utf-8")
    return data


def _old(folder: Path, name: str, age: int) -> Path:
    """A backup written ``age`` seconds after the epoch's first million:
    older than any made now."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"")
    os.utime(path, (1_000_000 + age, 1_000_000 + age))
    return path


async def _rollback(mgr) -> dict:
    with patch("openavc.updater.manager.__version__", "0.40.0"), \
            patch("openavc.updater.rollback.can_rollback", return_value=True), \
            patch("openavc.updater.rollback.rollback_target_version", return_value="0.39.0"), \
            patch("openavc.updater.rollback.perform_rollback", return_value=True), \
            patch.object(mgr, "_end_process"):
        return await mgr.rollback()


@pytest.mark.asyncio
async def test_a_rollback_s_backup_is_named_for_the_rollback(tmp_path):
    data = _data(tmp_path)
    mgr = _manager(data, LINUX)

    assert (await _rollback(mgr))["success"] is True

    backups = data / "backups"
    assert [p.name for p in backups.glob("pre-update-*.zip")] == []
    (made,) = backups.glob("pre-rollback-*.zip")
    assert made.name.startswith("pre-rollback-v0.40.0-")


@pytest.mark.asyncio
async def test_the_automatic_rollback_never_takes_a_rollback_s_backup_for_an_update_s(tmp_path):
    """A pending marker an older version wrote names no backup, so the
    automatic rollback looks for the newest backup taken before an update
    from the version it goes back to. A person's rollback from that version
    is not one."""
    data = _data(tmp_path)
    mgr = _manager(data, LINUX)
    assert (await _rollback(mgr))["success"] is True

    assert _find_pre_update_backup(data, {"from_version": "0.40.0", "to_version": "0.41.0"}) is None


@pytest.mark.parametrize("before, other", [
    (backup.ROLLBACK, backup.UPDATE),
    (backup.UPDATE, backup.ROLLBACK),
])
def test_a_backup_trims_only_its_own_kind(tmp_path, before, other):
    """Rolling back never trims away the backups taken before the updates,
    and an update never trims away a rollback's."""
    data = _data(tmp_path)
    folder = data / "backups"
    others = [_old(folder, f"{other}-v0.3{n}.0-old.zip", n) for n in range(6)]
    own = [_old(folder, f"{before}-v0.3{n}.0-old.zip", n) for n in range(6)]

    made = backup.back_up_first(data, "0.40.0", before=before)

    assert all(path.is_file() for path in others)
    kept = sorted(folder.glob(f"{before}-*.zip"))
    assert len(kept) == backup.KEEP == 5
    assert made in kept and own[-1] in kept and own[1] not in kept


def test_each_kind_keeps_its_own_newest_five(tmp_path):
    folder = tmp_path / "backups"
    for n in range(7):
        _old(folder, f"pre-update-v0.{n}.0-x.zip", n)
        _old(folder, f"pre-rollback-v0.{n}.0-x.zip", n)

    backup.cleanup_old_backups(tmp_path, before=backup.ROLLBACK)

    assert len(list(folder.glob("pre-rollback-*.zip"))) == 5
    assert len(list(folder.glob("pre-update-*.zip"))) == 7
    assert not (folder / "pre-rollback-v0.0.0-x.zip").exists()
