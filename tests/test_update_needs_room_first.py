"""An update the disk has no room for is refused before it makes its backup.

The backup used to come first: a refused update left one behind, counted it
against the free space it named, and the next try left another on a disk that
was already short.
"""

from __future__ import annotations

import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.updater import backup as backup_module
from openavc.updater import manager as manager_module
from openavc.updater.checker import ReleaseInfo
from openavc.updater.manager import UpdateManager
from openavc.updater.platform import DeploymentType

pytestmark = pytest.mark.usefixtures("under_its_service")

MB = 1000 * 1000
URL = "https://github.com/open-avc/openavc/releases/download/v99.0.0/openavc-99.0.0-linux-x86_64.tar.gz"


@pytest.fixture
def manager(tmp_path):
    (tmp_path / "project.avc").write_text("{}", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "plan.png").write_bytes(b"x" * 40 * MB)
    mgr = UpdateManager(state_store=MagicMock(), data_dir=tmp_path, project_path=tmp_path / "project.avc")
    mgr._deployment_type = DeploymentType.LINUX_PACKAGE
    mgr.download_to = AsyncMock(side_effect=RuntimeError("the download was reached"))
    return mgr


def _free(monkeypatch, *megabytes: int) -> None:
    """The free space each look at the disk finds, the last one repeated."""
    left = list(megabytes)
    monkeypatch.setattr(
        manager_module.shutil, "disk_usage",
        lambda _path: SimpleNamespace(free=(left.pop(0) if len(left) > 1 else left[0]) * MB),
    )


async def _install_checked(mgr: UpdateManager) -> dict:
    mgr._find_asset_url = MagicMock(return_value=URL)
    return await mgr._install_checked(ReleaseInfo(
        version="99.0.0", tag="v99.0.0", prerelease=False, changelog="", published_at="",
    ))


async def _install_from_the_cloud(mgr: UpdateManager) -> dict:
    return await mgr.apply_cloud_update("99.0.0", URL, "0" * 64)


@pytest.mark.parametrize("install", [_install_checked, _install_from_the_cloud])
async def test_a_disk_too_full_is_refused_with_no_backup_made(manager, tmp_path, monkeypatch, install):
    _free(monkeypatch, 250)
    for _press in range(2):
        answer = await install(manager)
        assert answer == {"success": False, "error": (
            "Update failed: the disk does not have room for this update: it needs 540 MB free "
            "and has 250 MB. Free up at least 291 MB, then try again."
        )}
    assert list(tmp_path.glob("backups/*")) == []
    manager.download_to.assert_not_awaited()


async def test_room_for_the_download_but_not_the_backup_with_it_is_refused_too(manager, tmp_path, monkeypatch):
    _free(monkeypatch, 510)
    answer = await _install_from_the_cloud(manager)
    assert "it needs 540 MB free and has 510 MB" in answer["error"]
    assert list(tmp_path.glob("backups/*")) == []


async def test_a_disk_with_room_makes_its_backup_then_downloads(manager, tmp_path, monkeypatch):
    _free(monkeypatch, 600)
    answer = await _install_from_the_cloud(manager)
    assert answer["error"] == "Update failed: the download was reached"
    assert len(list(tmp_path.glob("backups/pre-update-*.zip"))) == 1


async def test_a_disk_that_filled_meanwhile_is_refused_before_the_download(manager, monkeypatch):
    _free(monkeypatch, 600, 100)
    answer = await _install_from_the_cloud(manager)
    assert "it needs 500 MB free and has 100 MB" in answer["error"]
    manager.download_to.assert_not_awaited()


def test_the_most_a_backup_takes_is_every_file_the_backup_holds(tmp_path):
    """One list for both, so a tree added to the backup is counted too."""
    data, project = tmp_path / "data", tmp_path / "elsewhere"
    for path in (
        data / "projects" / "room" / "project.avc", data / "projects" / "room" / "backups" / "old.zip",
        data / "driver_repo" / "acme.avcdriver", data / "plugin_repo" / "acme" / "acme.py",
        data / "system.json", data / "saved_projects" / "x" / "project.avc",
        project / "project.avc", project / "assets" / "plan.png",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * 1000)

    most = backup_module.most_a_backup_takes(data, project / "project.avc")

    made = backup_module.create_backup(data, "1.0.0", project_path=project / "project.avc")
    with zipfile.ZipFile(made) as zf:
        held = [i for i in zf.infolist() if i.filename != backup_module.LINKS_MEMBER]
    assert len(held) == 6
    assert most == sum(i.file_size for i in held)
