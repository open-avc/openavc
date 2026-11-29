"""The Updates page's list of files a start kept because they were changed on
this system (openavc/updater/host_files.py), read from the helper's note."""

from __future__ import annotations

from pathlib import Path

from openavc.updater.host_files import kept_host_files


def test_no_note_is_nothing_kept(tmp_path: Path) -> None:
    assert kept_host_files(tmp_path / "kept") == []


def test_each_line_of_the_note_is_a_path_kept(tmp_path: Path) -> None:
    note = tmp_path / "kept"
    note.write_text("/etc/motd\n/home/openavc/.config/labwc/rc.xml\n", encoding="utf-8")

    assert kept_host_files(note) == ["/etc/motd", "/home/openavc/.config/labwc/rc.xml"]


def test_a_line_that_is_no_path_is_left_out(tmp_path: Path) -> None:
    note = tmp_path / "kept"
    note.write_text("\n/etc/motd\nnot a path\n", encoding="utf-8")

    assert kept_host_files(note) == ["/etc/motd"]


def test_an_unreadable_note_is_nothing_kept(tmp_path: Path) -> None:
    note = tmp_path / "kept"
    note.write_bytes(b"\xff\xfe/etc/motd")

    assert kept_host_files(note) == []


def test_the_update_status_carries_the_list(monkeypatch, tmp_path: Path) -> None:
    from openavc.updater import manager

    monkeypatch.setattr(manager, "kept_host_files", lambda: ["/etc/motd"])
    status = manager.UpdateManager(data_dir=tmp_path).get_status()

    assert status["kept_host_files"] == ["/etc/motd"]
