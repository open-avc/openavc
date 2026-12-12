"""The stamp of the panel code a server serves (``core/panel_code.py``).

A panel that reconnects to a server naming other panel code than the page
runs loads its page again, so the stamp has to move when a served file does
and hold still when none did.
"""

from __future__ import annotations

from pathlib import Path

from openavc.core import panel_code
from openavc.core.panel_code import stamp_of
from openavc.system_config import WEB_PANEL_DIR


def _folder(root: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


FILES = {"index.html": b"<html>", "panel.js": b"draw()", "modules/web.js": b"export {}"}


def test_the_same_files_have_the_same_stamp_wherever_they_are(tmp_path):
    here = _folder(tmp_path / "here", FILES)
    there = _folder(tmp_path / "there" / "deeper", dict(reversed(FILES.items())))
    assert stamp_of(here) == stamp_of(there) != ""


def test_a_changed_file_moves_the_stamp(tmp_path):
    before = stamp_of(_folder(tmp_path / "a", FILES))
    changed = stamp_of(_folder(tmp_path / "b", {**FILES, "modules/web.js": b"export {};"}))
    assert changed != before


def test_a_file_added_or_renamed_moves_the_stamp(tmp_path):
    before = stamp_of(_folder(tmp_path / "a", FILES))
    added = stamp_of(_folder(tmp_path / "b", {**FILES, "modules/new.js": b""}))
    renamed = {("modules/page.js" if name == "modules/web.js" else name): data for name, data in FILES.items()}
    assert len({before, added, stamp_of(_folder(tmp_path / "c", renamed))}) == 3


def test_bytes_moved_from_one_file_to_the_next_move_the_stamp(tmp_path):
    one = stamp_of(_folder(tmp_path / "a", {"a.js": b"ab", "b.js": b"c"}))
    other = stamp_of(_folder(tmp_path / "b", {"a.js": b"a", "b.js": b"bc"}))
    assert one != other


def test_a_folder_with_nothing_to_serve_has_no_stamp(tmp_path):
    (tmp_path / "empty" / "modules").mkdir(parents=True)
    assert stamp_of(tmp_path / "empty") == ""
    assert stamp_of(tmp_path / "not-there") == ""


def test_this_server_s_stamp_is_of_the_panel_it_serves():
    assert panel_code.panel_code() == stamp_of(WEB_PANEL_DIR) != ""


def test_a_stamp_just_worked_out_answers_a_burst_without_walking_again(monkeypatch):
    """A panel's first load asks for every code file at once; a walk of the
    folder for each held the server. A caller that may reuse a stamp walks
    once in its window, and the page's own read always walks."""
    walks = []
    real_listing = panel_code._listing
    monkeypatch.setattr(panel_code, "_listing", lambda folder: walks.append(1) or real_listing(folder))
    clock = [1000.0]
    monkeypatch.setattr(panel_code.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(panel_code, "_last", None)

    first = panel_code.panel_code(reuse_for=1.0)
    for _ in range(55):
        assert panel_code.panel_code(reuse_for=1.0) == first
    assert len(walks) == 1

    clock[0] += 1.5
    panel_code.panel_code(reuse_for=1.0)
    assert len(walks) == 2

    panel_code.panel_code()
    panel_code.panel_code()
    assert len(walks) == 4


def test_a_stamp_is_reused_only_for_the_folder_it_is_of(tmp_path, monkeypatch):
    import openavc.system_config as system_config

    monkeypatch.setattr(panel_code, "_last", None)
    served = panel_code.panel_code(reuse_for=60.0)
    folder = _folder(tmp_path / "other", FILES)
    monkeypatch.setattr(system_config, "WEB_PANEL_DIR", folder)

    assert panel_code.panel_code(reuse_for=60.0) == stamp_of(folder) != served
