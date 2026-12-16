"""The backup an update or a rollback takes first holds one project.

It zips the data folder while the room is live. A whole-project replace (a
restore, an open from the library, a blank project, an import) swapping the
project's files meanwhile would leave it holding part of each project, and a
rollback would restore that mix. So it is taken through the engine's
``read_project_files``, which starts between project changes. A change still
running past a bound never stops the update, a way out for a system in
trouble: the backup is then taken anyway, and the log says a change was
running.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.core.project_replace import ProjectChangeStillRunning, ProjectReplaceMixin
from openavc.updater import backup as backup_module
from openavc.updater.manager import UpdateManager


class _Room(ProjectReplaceMixin):
    """The engine's project lock and its file reader, nothing more."""

    def __init__(self) -> None:
        self._reload_lock = asyncio.Lock()
        self._init_project_replace()


@pytest.fixture
def made(tmp_path):
    """What the backup did, in order with what the test notes."""
    seen: list[str] = []

    def create_backup(*_args, **_kwargs) -> Path:
        seen.append("backed up")
        return tmp_path / "pre-update.zip"

    with patch("openavc.updater.backup.create_backup", create_backup), \
            patch("openavc.updater.backup.cleanup_old_backups", return_value=0):
        yield seen


def _manager(tmp_path, room: _Room) -> UpdateManager:
    mgr = UpdateManager(state_store=MagicMock(), data_dir=tmp_path, project_path=tmp_path / "project.avc")
    mgr.back_up_between_project_changes(room.read_project_files)
    return mgr


async def test_the_backup_waits_for_a_project_change_to_finish(tmp_path, made):
    room = _Room()
    mgr = _manager(tmp_path, room)

    async with room._reload_lock:  # a restore swapping the project's files
        backing_up = asyncio.create_task(mgr._back_up("9.9.9"))
        await asyncio.sleep(0.05)
        made.append("change finished")
    await asyncio.wait_for(backing_up, 5)

    assert made == ["change finished", "backed up"]


async def test_a_replace_begun_while_the_backup_zips_waits_for_it(tmp_path):
    """The other order: the backup is reading the files when a restore
    begins. The restore takes the lock, then waits for every reader before
    its swap (project_replace's _no_file_readers), so the zip holds the
    project as it was, whole."""
    room = _Room()
    mgr = _manager(tmp_path, room)
    zipping, finish = threading.Event(), threading.Event()
    order: list[str] = []

    def create_backup(*_args, **_kwargs) -> Path:
        zipping.set()
        finish.wait(5)
        order.append("zip finished")
        return tmp_path / "pre-update.zip"

    async def restore() -> None:
        async with room._reload_lock:
            await room._no_file_readers.wait()
            order.append("files swapped")

    with patch("openavc.updater.backup.create_backup", create_backup), \
            patch("openavc.updater.backup.cleanup_old_backups", return_value=0):
        backing_up = asyncio.create_task(mgr._back_up("9.9.9"))
        await asyncio.to_thread(zipping.wait, 5)
        restoring = asyncio.create_task(restore())
        await asyncio.sleep(0.05)
        assert order == []
        finish.set()
        await asyncio.wait_for(asyncio.gather(backing_up, restoring), 5)

    assert order == ["zip finished", "files swapped"]


async def test_a_change_running_past_the_bound_does_not_stop_the_update(tmp_path, made, monkeypatch, caplog):
    monkeypatch.setattr(backup_module, "PROJECT_CHANGE_WAIT_SECONDS", 0.05)
    room = _Room()
    mgr = _manager(tmp_path, room)

    with caplog.at_level(logging.WARNING, logger=backup_module.log.name):
        async with room._reload_lock:  # a change that never finishes
            backup = await asyncio.wait_for(mgr._back_up("9.9.9"), 5)

    assert backup == tmp_path / "pre-update.zip"
    assert made == ["backed up"]
    assert "A project change was still running after 0.05 seconds" in caplog.text


async def test_a_rollback_waits_the_same_way(tmp_path, made):
    room = _Room()
    mgr = _manager(tmp_path, room)

    async with room._reload_lock:
        backing_up = asyncio.create_task(mgr._back_up("9.8.0", rollback=True))
        await asyncio.sleep(0.05)
        made.append("change finished")
    await asyncio.wait_for(backing_up, 5)

    assert made[:2] == ["change finished", "backed up"]


async def test_a_reader_past_its_bound_starts_nothing_and_holds_up_no_replace():
    room = _Room()
    started: list[str] = []

    async def read() -> None:
        started.append("read")

    async with room._reload_lock:
        with pytest.raises(ProjectChangeStillRunning):
            await room.read_project_files(read, wait_at_most=0.05)

    assert started == []
    assert room._no_file_readers.is_set()
    assert not room._reload_lock.locked()


async def test_the_engine_hands_its_reader_to_the_update_manager(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    monkeypatch.setenv("OPENAVC_DATA_DIR", str(tmp_path / "data"))
    engine = Engine(str(tmp_path / "project" / "project.avc"))
    with patch.object(UpdateManager, "start_auto_check", AsyncMock()):
        assert await engine._try_update_manager()

    assert engine.update_manager._read_project_files == engine.read_project_files
