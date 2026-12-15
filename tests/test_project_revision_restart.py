"""A project's revision outlasts a restart while its file is unchanged.

The Programmer keeps an unsaved edit across a page reload with the revision
it was made on, and offers it back to restore only while the system still
has that revision. A restart used to start a new run of revisions, so every
edit left unsaved by an update, a crash or a restart came back as a
conflict, even with nothing changed. What is pinned here, through a real
start:

- A restart, with or without a save before it, keeps the revision the last
  run ended on, and a change sent with it is saved.
- The revision moves whenever the file does not hold the bytes it was
  recorded with: a file changed while the system was stopped, a save whose
  record was not written, another project file, a format version the file
  was not recorded at.
- A revision from before the last change stays refused after a restart, with
  the restart's sentence.

An invented project throughout.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core import project_revision_record
from openavc.core.engine import Engine
from openavc.core.project_diff import ProjectOrigin
from openavc.core.project_loader import ProjectConfig
from openavc.core.project_revision import ProjectRevisionConflictError


async def _nothing(*_a, **_k):
    return None


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """No network services and no update checks: a start of the project alone."""
    from openavc.updater.manager import UpdateManager

    monkeypatch.setattr(UpdateManager, "start_auto_check", _nothing)
    monkeypatch.setattr(UpdateManager, "stop_auto_check", _nothing)
    for name in ("_start_isc", "_start_mdns_advertiser", "_start_cloud_agent"):
        monkeypatch.setattr(Engine, name, _nothing)


def _project_file(folder: Path, name: str = "Hall") -> str:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "project.avc"
    path.write_text(json.dumps({
        "openavc_version": "0.19.0",
        "project": {"id": "hall", "name": name},
        "variables": [{"id": "mode", "type": "string", "default": ""}],
    }), encoding="utf-8")
    return str(path)


async def _started(path: str) -> Engine:
    engine = Engine(path)
    await engine.start()
    return engine


async def _renamed(engine: Engine, name: str, expected: str | None = None) -> str:
    proposed = engine.project.model_copy(deep=True)
    proposed.project.name = name
    outcome = await engine.apply_project(
        ProjectConfig.model_validate(proposed.model_dump()), expected_revision=expected,
        origin=ProjectOrigin.EDIT,
    )
    return outcome.revision


@pytest.mark.asyncio
async def test_an_edit_made_before_a_restart_is_saved_after_it(tmp_path):
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    try:
        saved = await _renamed(first, "Hall A")
        assert first._project_revision == saved
    finally:
        await first.stop()

    second = await _started(path)
    try:
        assert second._project_revision == saved
        # The page's draft, made on that revision, saves.
        await _renamed(second, "Hall B", expected=saved)
        assert second.project.project.name == "Hall B"
    finally:
        await second.stop()


@pytest.mark.asyncio
async def test_a_restart_with_nothing_saved_keeps_the_revision_too(tmp_path):
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    loaded = first._project_revision
    await first.stop()
    second = await _started(path)
    try:
        assert second._project_revision == loaded
    finally:
        await second.stop()


@pytest.mark.asyncio
async def test_a_file_changed_while_the_system_was_stopped_moves_the_revision(tmp_path):
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    try:
        saved = await _renamed(first, "Hall A")
    finally:
        await first.stop()
    edited = Path(path).read_text(encoding="utf-8").replace('"Hall A"', '"Hall C"')
    Path(path).write_text(edited, encoding="utf-8")

    second = await _started(path)
    try:
        assert second._project_revision != saved
        with pytest.raises(ProjectRevisionConflictError, match="The system restarted"):
            await _renamed(second, "Hall B", expected=saved)
        assert second.project.project.name == "Hall C"
    finally:
        await second.stop()


@pytest.mark.asyncio
async def test_a_revision_from_before_the_last_change_stays_refused(tmp_path):
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    try:
        older = await _renamed(first, "Hall A")
        newer = await _renamed(first, "Hall B")
        assert older != newer
    finally:
        await first.stop()

    second = await _started(path)
    try:
        assert second._project_revision == newer
        with pytest.raises(ProjectRevisionConflictError, match="The system restarted"):
            await _renamed(second, "Hall C", expected=older)
    finally:
        await second.stop()


@pytest.mark.asyncio
async def test_a_save_whose_record_was_not_written_moves_the_revision(tmp_path, monkeypatch):
    """A save that landed without its record (a crash between the two, a full
    disk) leaves a record of the file before it, so neither revision is
    taken back: the restart answers as it did before records."""
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    try:
        recorded = await _renamed(first, "Hall A")

        def refused(*_a, **_k):
            raise OSError("disk full")

        monkeypatch.setattr(project_revision_record, "write", refused)
        unrecorded = await _renamed(first, "Hall B")
        monkeypatch.undo()
    finally:
        await first.stop()

    second = await _started(path)
    try:
        assert second._project_revision not in (recorded, unrecorded)
    finally:
        await second.stop()


@pytest.mark.asyncio
async def test_another_project_file_with_the_same_bytes_gets_its_own_revision(tmp_path):
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    loaded = first._project_revision
    await first.stop()
    other = tmp_path / "elsewhere" / "project.avc"
    other.parent.mkdir()
    other.write_bytes(Path(path).read_bytes())

    second = await _started(str(other))
    try:
        assert second._project_revision != loaded
    finally:
        await second.stop()


@pytest.mark.asyncio
async def test_a_record_made_at_another_format_version_is_not_taken(tmp_path, monkeypatch):
    path = _project_file(tmp_path / "project")
    first = await _started(path)
    loaded = first._project_revision
    await first.stop()
    monkeypatch.setattr(project_revision_record, "FORMAT_VERSION", "99.0.0")

    second = await _started(path)
    try:
        assert second._project_revision != loaded
    finally:
        await second.stop()


def test_the_record_is_kept_in_the_data_folder_where_no_backup_carries_it(tmp_path):
    """A project backup, an export and an update's backup carry the files
    they name; the record is none of them."""
    from openavc.core import project_unit
    from openavc.updater import backup

    name = project_revision_record.RECORD_FILENAME
    assert name not in backup._DATA_ROOT_FILES
    assert name not in project_unit.SYSTEM_BESIDE_PROJECT
    assert project_revision_record.record_path().parent == Path(
        __import__("os").environ["OPENAVC_DATA_DIR"]
    )
