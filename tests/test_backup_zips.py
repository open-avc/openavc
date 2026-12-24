"""Every zip the platform backs up into is in place whole or not at all,
readable by the server's account only, and each kind's rotation keeps its
own newest and leaves the other kinds alone.

Four writers: a project backup (``core/backup_manager.create_backup``), the
same backup written again with its logins sealed (``seal_logins_in_backup``),
the backup before an update or a rollback (``updater/backup.create_backup``)
and the Project Library's zip before its logins move
(``core/project_library``). A project kept at the data root shares one
``backups/`` folder with the update's zips, so each rotation reads its own
names only.
"""

from __future__ import annotations

import json
import os
import stat
import time
import zipfile
from pathlib import Path

import pytest

from openavc.core import backup_manager
from openavc.core import project_library as library
from openavc.core.device_logins import DeviceLogins
from openavc.updater import backup as updater_backup
from openavc.utils import backup_zip


def _project(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    project = folder / "project.avc"
    project.write_text(json.dumps({"project": {"id": "acme", "name": "Acme"}}), encoding="utf-8")
    return project


def _dated(path: Path, when: int) -> Path:
    path.write_bytes(b"zip")
    os.utime(path, (when, when))
    return path


def _left_behind(folder: Path) -> list[str]:
    """Every name in ``folder`` that is not a finished zip: a temporary file
    a write left, whatever it is called."""
    return sorted(p.name for p in folder.iterdir() if not p.name.endswith(".zip"))


def _fail_the_write(monkeypatch) -> None:
    """Every member a zip is given fails part way, as a full disk does."""

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(zipfile.ZipFile, "write", full)
    monkeypatch.setattr(zipfile.ZipFile, "writestr", full)


# --- each rotation keeps its own newest -----------------------------------


def test_a_project_backup_rotation_keeps_the_newest_fifteen_by_when_written(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    zips = [_dated(folder / f"backup_{n:02d}_x.zip", 1_700_000_000 + n) for n in range(17)]
    # A name that sorts last but was written first is still the oldest.
    os.utime(zips[0], (1_600_000_000, 1_600_000_000))
    zips[0].rename(folder / "backup_99_x.zip")

    assert backup_manager.cleanup_backups(folder) == 2

    assert sorted(p.name for p in folder.glob("backup_*.zip")) == sorted(z.name for z in zips[2:])


def _kind_zip(path: Path, when: int, kind: str = "", reason: str = "Auto-backup") -> Path:
    """A project backup of ``kind`` (none: one from before kinds, judged by
    ``reason``), written at ``when``."""
    meta = {"reason": reason, **({"kind": kind} if kind else {})}
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("backup_meta.json", json.dumps(meta))
        zf.writestr("project.avc", "{}")
    os.utime(path, (when, when))
    return path


def test_the_backups_kept_apart_outlive_the_automatic_ones(tmp_path):
    """A project another replaced has its only copy here, and a backup a
    person made is the one they come back for: a day of editing takes 15
    automatic backups, which must not push either out."""
    folder = tmp_path / "backups"
    folder.mkdir()
    closed = _kind_zip(folder / "backup_00_before_opening.zip", 1_600_000_000,
                       backup_manager.KIND_REPLACE, "Before opening 'Room B'")
    made = _kind_zip(folder / "backup_01_manual.zip", 1_600_000_001, backup_manager.KIND_MANUAL, "Manual backup")
    set_aside = _kind_zip(folder / "backup_02_set_aside.zip", 1_600_000_002, backup_manager.KIND_SET_ASIDE)
    older = _kind_zip(folder / "backup_03_before_importing.zip", 1_600_000_003, reason="Before importing 'Lobby'")
    automatic = [
        _kind_zip(folder / f"backup_{n:02d}_auto.zip", 1_700_000_000 + n,
                  backup_manager.KIND_CHANGE if n % 4 == 0 else backup_manager.KIND_AUTO)
        for n in range(10, 27)
    ]

    assert backup_manager.cleanup_backups(folder) == 2

    left = {p.name for p in folder.glob("backup_*.zip")}
    assert {closed.name, made.name, set_aside.name, older.name} <= left
    assert left == {closed.name, made.name, set_aside.name, older.name} | {z.name for z in automatic[2:]}


def test_the_backups_kept_apart_keep_their_own_newest_fifteen(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    automatic = _kind_zip(folder / "backup_00_auto.zip", 1_500_000_000, backup_manager.KIND_AUTO)
    apart = [
        _kind_zip(folder / f"backup_{n:02d}_kept.zip", 1_600_000_000 + n,
                  backup_manager.KIND_MANUAL if n % 2 else backup_manager.KIND_REPLACE)
        for n in range(1, 18)
    ]

    assert backup_manager.cleanup_backups(folder) == 2

    assert {p.name for p in folder.glob("backup_*.zip")} == {automatic.name} | {z.name for z in apart[2:]}


def test_the_backup_a_restore_is_about_to_read_is_neither_removed_nor_counted(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    oldest, *rest = [_dated(folder / f"backup_{n}_x.zip", 1_700_000_000 + n) for n in range(4)]

    assert backup_manager.cleanup_backups(folder, keep=2, spare=(oldest,)) == 1

    assert oldest.exists()
    assert sorted(p.name for p in folder.glob("backup_*.zip")) == sorted(
        [oldest.name, rest[1].name, rest[2].name]
    )


def test_the_update_rotation_keeps_the_newest_five_by_when_written(tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    zips = [_dated(folder / f"pre-update-v0.{n}.0-x.zip", 1_700_000_000 + n) for n in range(7)]

    assert updater_backup.cleanup_old_backups(tmp_path) == 2

    assert sorted(p.name for p in folder.glob("pre-update-*.zip")) == sorted(z.name for z in zips[2:])


def test_each_rotation_leaves_the_other_kinds_in_a_shared_folder_alone(tmp_path):
    """A project at the data root keeps its backups in the update's folder."""
    folder = tmp_path / "backups"
    folder.mkdir()
    project_zips = [_dated(folder / f"backup_{n}_x.zip", 1_600_000_000 + n) for n in range(3)]
    update_zips = [_dated(folder / f"pre-update-v0.{n}.0-x.zip", 1_700_000_000 + n) for n in range(3)]
    library_zip = _dated(folder / "library-before-moving-device-logins-1.zip", 1_500_000_000)

    assert updater_backup.cleanup_old_backups(tmp_path, keep=1) == 2
    assert backup_manager.cleanup_backups(folder, keep=1) == 2

    left = sorted(p.name for p in folder.iterdir())
    assert left == sorted([project_zips[2].name, update_zips[2].name, library_zip.name])


def test_a_backup_that_cannot_be_removed_is_left_and_the_rest_go(tmp_path, monkeypatch):
    folder = tmp_path / "backups"
    folder.mkdir()
    zips = [_dated(folder / f"pre-update-v0.{n}.0-x.zip", 1_700_000_000 + n) for n in range(4)]
    real_unlink = Path.unlink

    def held(self, *args, **kwargs):
        if self.name == zips[0].name:
            raise PermissionError("in use")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", held)

    assert updater_backup.cleanup_old_backups(tmp_path, keep=1) == 2
    assert zips[0].exists() and zips[3].exists()
    assert not zips[1].exists() and not zips[2].exists()


# --- a zip is in place whole or not at all ---------------------------------


def test_a_project_backup_that_fails_part_way_leaves_nothing(tmp_path, monkeypatch):
    project = _project(tmp_path / "proj")
    (tmp_path / "proj" / "scripts").mkdir()
    (tmp_path / "proj" / "scripts" / "a.py").write_text("x = 1", encoding="utf-8")
    _fail_the_write(monkeypatch)

    with pytest.raises(OSError):
        backup_manager.create_backup(project, "Before a change")

    assert list((tmp_path / "proj" / "backups").iterdir()) == []


def test_an_update_backup_that_fails_part_way_leaves_nothing(tmp_path, monkeypatch):
    _project(tmp_path / "projects" / "default")
    _fail_the_write(monkeypatch)

    with pytest.raises(OSError):
        updater_backup.create_backup(tmp_path, "0.1.0")

    assert list((tmp_path / "backups").iterdir()) == []


def test_a_library_backup_that_fails_part_way_leaves_nothing_and_rewrites_no_copy(
    tmp_path, monkeypatch,
):
    data = tmp_path / "data"
    lib = data / "saved_projects"
    copy = lib / "room_b" / "project.avc"
    copy.parent.mkdir(parents=True)
    copy.write_text(json.dumps({
        "project": {"id": "room_b", "name": "Room B"},
        "isc": {"auth_key": "mesh-key-room-b"},
    }), encoding="utf-8")
    monkeypatch.setattr(library.config, "SAVED_PROJECTS_DIR", lib)
    _fail_the_write(monkeypatch)

    library.move_library_logins(DeviceLogins(data))

    assert list((data / "backups").iterdir()) == []
    assert "mesh-key-room-b" in copy.read_text(encoding="utf-8")


def test_a_backup_written_again_with_its_logins_sealed_keeps_the_old_one_on_failure(
    tmp_path, monkeypatch,
):
    project = _project(tmp_path / "proj")
    backup = backup_manager.create_backup(project, "Before moving device logins")
    before = backup.read_bytes()
    real_write = zipfile.ZipFile.writestr

    def full(self, name, *args, **kwargs):
        if name == backup_manager.ARCHIVE_LOGINS or getattr(name, "filename", "") == backup_manager.ARCHIVE_LOGINS:
            raise OSError(28, "No space left on device")
        return real_write(self, name, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "writestr", full)
    monkeypatch.setattr(backup_manager, "_logins_copy", lambda data: "sealed")

    def moved(raw):
        return {**raw, "moved": True}

    with pytest.raises(OSError):
        backup_manager.seal_logins_in_backup(backup, moved)

    assert backup.read_bytes() == before
    assert _left_behind(backup.parent) == []


def test_a_backup_is_sealed_with_no_zip_open_on_it(tmp_path, monkeypatch):
    """Windows refuses to replace a file the process holds open, so the
    rewrite closes the backup before it takes its place."""
    project = _project(tmp_path / "proj")
    backup = backup_manager.create_backup(project, "Before moving device logins")
    open_now: set[Path] = set()
    real_init, real_close, real_replace = zipfile.ZipFile.__init__, zipfile.ZipFile.close, os.replace

    def opened(self, file, mode="r", *args, **kwargs):
        real_init(self, file, mode, *args, **kwargs)
        if isinstance(file, (str, os.PathLike)):
            self.watched = Path(file).resolve()
            open_now.add(self.watched)

    def closed(self):
        open_now.discard(getattr(self, "watched", None))
        real_close(self)

    def replace(src, dst, *args, **kwargs):
        if Path(dst).resolve() in open_now:
            raise PermissionError(13, "The file is in use by another process", str(dst))
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "__init__", opened)
    monkeypatch.setattr(zipfile.ZipFile, "close", closed)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(backup_manager, "_logins_copy", lambda data: "sealed")

    assert backup_manager.seal_logins_in_backup(backup, lambda raw: {**raw, "moved": True}) is True

    with zipfile.ZipFile(backup) as zf:
        assert zf.read(backup_manager.ARCHIVE_LOGINS) == b"sealed"


def test_no_temporary_name_matches_a_rotation(tmp_path, monkeypatch):
    """A write cut off by a power loss leaves its temporary file, which no
    list or rotation may take for a backup."""
    seen: list[str] = []
    real_init = zipfile.ZipFile.__init__

    def watch(self, file, mode="r", *args, **kwargs):
        if mode == "w" and isinstance(file, (str, os.PathLike)):
            seen.append(Path(file).name)
        return real_init(self, file, mode, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "__init__", watch)
    project = _project(tmp_path / "proj")
    backup_manager.create_backup(project, "Before a change")
    _project(tmp_path / "data" / "projects" / "default")
    updater_backup.create_backup(tmp_path / "data", "0.1.0")
    updater_backup.create_backup(tmp_path / "data", "0.1.0", before=updater_backup.ROLLBACK)

    assert len(seen) == 3
    for name in seen:
        assert name.startswith(".") and name.endswith(".tmp")
        for pattern in (
            "backup_*.zip", "pre-update-*.zip", "pre-rollback-*.zip",
            "library-before-moving-device-logins-*.zip",
        ):
            assert not Path(name).match(pattern)


# --- a write a power cut stopped ------------------------------------------


def _unfinished(folder: Path, name: str, *, minutes_old: float) -> Path:
    """The temporary file a power cut left ``minutes_old`` minutes ago."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"part of a zip")
    when = time.time() - minutes_old * 60
    os.utime(path, (when, when))
    return path


def test_the_next_project_backup_removes_what_a_power_cut_left(tmp_path):
    project = _project(tmp_path)
    folder = tmp_path / "backups"
    _unfinished(folder, ".backup.zxdl8ucx.tmp", minutes_old=90)
    _unfinished(folder, ".pre-update-v0.1.0.zip.qmf0of_l.tmp", minutes_old=60 * 24)

    made = backup_manager.create_backup(project, "Manual backup")

    assert [p.name for p in folder.iterdir()] == [made.name]


def test_a_backup_another_program_may_still_be_writing_is_left(tmp_path):
    project = _project(tmp_path)
    recent = _unfinished(tmp_path / "backups", ".backup.ydco2lbq.tmp", minutes_old=5)

    made = backup_manager.create_backup(project, "Manual backup")

    assert made.parent == recent.parent
    assert recent.exists()


def test_a_backup_being_written_is_left_however_old_the_clock_makes_it(tmp_path):
    """A computer with no clock battery sets its clock forward once it has
    network time, so a zip begun a moment ago can read as hours old."""

    def begin_another(zf):
        (writing,) = tmp_path.glob(".first.zip.*.tmp")
        os.utime(writing, (1_000_000_000, 1_000_000_000))
        backup_zip.write_zip(tmp_path, "second.zip", lambda other: other.writestr("b", "b"))
        zf.writestr("a", "a")

    backup_zip.write_zip(tmp_path, "first.zip", begin_another)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["first.zip", "second.zip"]


def test_only_a_backups_own_temporary_files_are_removed(tmp_path):
    kept = [
        _unfinished(tmp_path, name, minutes_old=600)
        for name in ("notes.tmp", ".notes.tmp", "backup_01_x.zip", ".backup.zxdl8ucx.tmp.zip")
    ]

    backup_zip.write_zip(tmp_path, "new.zip", lambda zf: zf.writestr("a", "a"))

    assert all(path.exists() for path in kept)


def test_an_unfinished_backup_that_cannot_be_removed_does_not_stop_the_next(tmp_path, monkeypatch, caplog):
    stuck = _unfinished(tmp_path, ".backup.zxdl8ucx.tmp", minutes_old=90)
    real = Path.unlink

    def refuse(self, *args, **kwargs):
        if self.name == stuck.name:
            raise PermissionError(13, "Access is denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", refuse)

    made = backup_zip.write_zip(tmp_path, "new.zip", lambda zf: zf.writestr("a", "a"))

    assert made.exists()
    assert "Could not remove the unfinished backup .backup.zxdl8ucx.tmp" in caplog.text


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_a_project_backup_is_owner_only_whatever_the_umask(tmp_path):
    previous = os.umask(0o022)
    try:
        backup = backup_manager.create_backup(_project(tmp_path / "proj"), "Before a change")
    finally:
        os.umask(previous)

    assert stat.S_IMODE(backup.stat().st_mode) == 0o600


# --- a file dated before 1980 -----------------------------------------------
#
# A zip cannot hold a date before 1980. A computer whose clock read 1970 for a
# while (no clock battery and no network time) writes files with that date,
# and every backup and update that took one of them was refused with "ZIP
# does not support timestamps before 1980". Such a file goes in dated
# 1 January 1980.

_1970 = 86400  # 2 January 1970, a date before 1980 in every time zone


def _from_1970(path: Path) -> Path:
    os.utime(path, (_1970, _1970))
    return path


def test_a_project_backup_holds_a_file_dated_before_1980(tmp_path):
    project = _from_1970(_project(tmp_path / "space"))
    scripts = tmp_path / "space" / "scripts"
    scripts.mkdir()
    (scripts / "start.py").write_text("# start", encoding="utf-8")
    _from_1970(scripts / "start.py")

    backup = backup_manager.create_backup(project, "Before a change")

    assert backup is not None
    with zipfile.ZipFile(backup) as archive:
        assert archive.getinfo("scripts/start.py").date_time == (1980, 1, 1, 0, 0, 0)
        assert archive.read("scripts/start.py") == b"# start"


def test_an_update_backup_holds_a_file_dated_before_1980(tmp_path):
    data = tmp_path / "data"
    project = _from_1970(_project(data / "projects" / "default"))
    _from_1970(data / "projects" / "default")
    (data / "system.json").write_text("{}", encoding="utf-8")
    _from_1970(data / "system.json")

    backup = updater_backup.create_backup(data, "0.40.0", project_path=project)

    with zipfile.ZipFile(backup) as archive:
        assert archive.getinfo("system.json").date_time == (1980, 1, 1, 0, 0, 0)
        assert archive.read("projects/default/project.avc") == project.read_bytes()


def test_a_backup_taken_while_the_clock_reads_1970_is_made(tmp_path, monkeypatch):
    """A computer with no clock battery that started without network time
    reads 1970 until it finds the time. A backup taken then is made, its
    members dated 1 January 1980."""
    import time as time_module

    project = _project(tmp_path / "space")
    data = tmp_path / "data"
    _project(data / "projects" / "default")
    (data / "system.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(time_module, "time", lambda: float(_1970))

    backup = backup_manager.create_backup(project, "Before a change")
    update = updater_backup.create_backup(data, "0.40.0", project_path=data / "projects" / "default" / "project.avc")

    for made in (backup, update):
        with zipfile.ZipFile(made) as archive:
            assert all(info.date_time >= (1980, 1, 1, 0, 0, 0) for info in archive.infolist())
