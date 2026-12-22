"""A project file a rollback or a replace writes is readable by this system's
account only, as a save writes it: one from an earlier version can hold a
login. The scripts and files beside it keep the usual mode.
"""

from __future__ import annotations

import json
import os
import stat

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")

PASSWORD = "Lobby-7731"



def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def usual_umask():
    before = os.umask(0o022)
    yield
    os.umask(before)


def test_a_rollback_writes_the_project_readable_by_this_account_only(tmp_path, usual_umask):
    from openavc.updater.backup import create_backup, restore_user_data

    data = tmp_path / "data"
    room = data / "projects" / "default"
    (room / "scripts").mkdir(parents=True)
    (room / "project.avc").write_text(json.dumps({"password": PASSWORD}))
    (room / "project.avc.bak").write_text("{}")
    (room / "cloud.json").write_text("{}")
    (room / "scripts" / "on_start.py").write_text("pass\n")
    backup = create_backup(data, "0.7.0")
    (room / "project.avc").write_text("{}")
    (room / "cloud.json").unlink()

    assert restore_user_data(data, backup)

    assert json.loads((room / "project.avc").read_text()) == {"password": PASSWORD}
    assert {name: _mode(room / name) for name in ("project.avc", "project.avc.bak", "cloud.json")} == {
        "project.avc": 0o600, "project.avc.bak": 0o600, "cloud.json": 0o600,
    }
    assert _mode(room / "scripts" / "on_start.py") == 0o644


def test_a_project_kept_elsewhere_is_restored_the_same(tmp_path, usual_umask):
    from openavc.updater.backup import create_backup, restore_user_data

    data, room = tmp_path / "data", tmp_path / "elsewhere"
    data.mkdir()
    room.mkdir()
    project = room / "hall.avc"
    project.write_text(json.dumps({"password": PASSWORD}))
    backup = create_backup(data, "0.7.0", project_path=project)
    project.write_text("{}")

    assert restore_user_data(data, backup, project)

    assert json.loads(project.read_text()) == {"password": PASSWORD}
    assert _mode(project) == 0o600


def test_a_replaced_project_is_readable_by_this_account_only(tmp_path, usual_umask):
    from openavc.core.project_swap import replace_on_disk

    project = tmp_path / "project.avc"
    project.write_text("{}")
    replace_on_disk(project, b'{"new": true}', None, beside=False)
    assert project.read_bytes() == b'{"new": true}'
    assert _mode(project) == 0o600
