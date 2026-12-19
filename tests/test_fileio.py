"""Tests for the shared atomic-write helper (openavc/utils/fileio.py)."""

import stat

import pytest

from openavc.utils.fileio import atomic_write_text


def test_writes_new_file(tmp_path):
    target = tmp_path / "theme.json"
    atomic_write_text(target, '{"id": "night"}')
    assert target.read_text(encoding="utf-8") == '{"id": "night"}'


def test_replaces_existing_file(tmp_path):
    target = tmp_path / "script.py"
    target.write_text("# old", encoding="utf-8")
    atomic_write_text(target, "# new")
    assert target.read_text(encoding="utf-8") == "# new"


def test_failed_write_leaves_original_and_no_temp(tmp_path, monkeypatch):
    target = tmp_path / "script.py"
    target.write_text("# old", encoding="utf-8")

    import os as _os
    real_replace = _os.replace

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("openavc.utils.fileio.os.replace", boom)
    with pytest.raises(OSError):
        atomic_write_text(target, "# new")
    monkeypatch.setattr("openavc.utils.fileio.os.replace", real_replace)

    # Original intact, no stray temp files.
    assert target.read_text(encoding="utf-8") == "# old"
    assert list(tmp_path.glob("*.tmp")) == []


# --- On disk before it counts as saved ---------------------------------------
#
# A rename alone does not survive a power cut everywhere: appliance hardware
# mounts its storage so that nothing writes a renamed file's contents out
# first, and a file renamed over another a few seconds before the cut comes
# back empty. So the new contents go to disk before the rename, and the
# folder's names after it.


def _watch_disk(monkeypatch, events):
    import os as _os

    real_fsync, real_replace = _os.fsync, _os.replace

    def fsync(fd):
        kind = "folder" if stat.S_ISDIR(_os.fstat(fd).st_mode) else "file"
        events.append(("fsync", kind))
        real_fsync(fd)

    def replace(src, dst):
        events.append(("replace", None))
        real_replace(src, dst)

    monkeypatch.setattr("openavc.utils.fileio.os.fsync", fsync)
    monkeypatch.setattr("openavc.utils.fileio.os.replace", replace)


@pytest.mark.skipif(__import__("os").name != "posix", reason="a folder is flushed only where one can be opened")
@pytest.mark.parametrize("write", ["bytes", "text"])
def test_the_new_contents_reach_the_disk_before_the_rename_and_the_rename_after(
    tmp_path, monkeypatch, write,
):
    from openavc.utils.fileio import atomic_write_bytes

    target = tmp_path / "system.json"
    target.write_text("old", encoding="utf-8")
    events: list[tuple[str, str | None]] = []
    _watch_disk(monkeypatch, events)

    if write == "bytes":
        atomic_write_bytes(target, b"new")
    else:
        atomic_write_text(target, "new")

    assert events[0] == ("fsync", "file")
    assert events.index(("replace", None)) > events.index(("fsync", "file"))
    assert events[-1] == ("fsync", "folder")
    assert target.read_text(encoding="utf-8") == "new"


@pytest.mark.skipif(__import__("os").name != "posix", reason="a folder is flushed only where one can be opened")
def test_a_temp_file_its_writer_built_is_put_in_place_the_same_way(tmp_path, monkeypatch):
    from openavc.utils.fileio import replace_durably

    target = tmp_path / "backup.zip"
    tmp = tmp_path / ".backup.zip.tmp"
    tmp.write_bytes(b"zip")
    events: list[tuple[str, str | None]] = []
    _watch_disk(monkeypatch, events)

    replace_durably(tmp, target)

    assert events == [("fsync", "file"), ("replace", None), ("fsync", "folder")]
    assert target.read_bytes() == b"zip"
    assert not tmp.exists()


def test_a_flush_that_fails_leaves_the_original_and_no_temp(tmp_path, monkeypatch):
    from openavc.utils.fileio import TempName, atomic_write_bytes

    target = tmp_path / "state.json"
    target.write_bytes(b"old")

    def full(fd):
        raise OSError("disk full")

    monkeypatch.setattr("openavc.utils.fileio.os.fsync", full)
    with pytest.raises(OSError):
        atomic_write_bytes(target, b"new", temp=TempName(".state_"))

    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_a_mode_is_on_the_file_before_it_is_in_place(tmp_path):
    from openavc.utils.fileio import atomic_write_bytes

    target = tmp_path / "theme.json"
    atomic_write_bytes(target, b"{}", 0o644)
    assert target.stat().st_mode & 0o777 == 0o644

    secret = tmp_path / "cloud.json"
    atomic_write_bytes(secret, b"{}")
    assert secret.stat().st_mode & 0o777 == 0o600


def test_text_keeps_the_platforms_line_endings(tmp_path):
    import os as _os

    target = tmp_path / "script.py"
    atomic_write_text(target, "a\nb\n")
    assert target.read_bytes() == f"a{_os.linesep}b{_os.linesep}".encode()
