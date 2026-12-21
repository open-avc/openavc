"""A rollback is offered, and an automatic one goes ahead, only when what it
restores is something the program that puts it back will take.

On Linux and the Raspberry Pi the root helper (update-helper.sh) puts the
kept copy back only when it holds its pyproject.toml, its package and a
venv interpreter that runs; on macOS the launchd wrapper
(openavc-macos-run.sh) only when the kept bundle's server program can run
and, when the bundle is signed, its seal still holds.
``rollback_target`` judges a kept copy the same way, so the Updates card
never offers a rollback the helper refuses. These hold the two to one table
by running both on the same copies.

The automatic rollback after a failed start asks that first, and puts the
projects back only when there is something to go back to. With nothing, the
projects are left alone and the start stops saying so; the next start runs
the new version again. A rollback that could not be started once the
projects were back stops the start too, and the next start tries again.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openavc import main
from openavc.updater import rollback
from openavc.updater.backup import create_backup
from openavc.updater.rollback import (
    ROLLBACK_MARKER,
    RollbackStopped,
    read_pending_marker,
    record_startup_attempt,
    write_pending_marker,
)
from openavc.updater.rollback_target import rollback_target
from tests import gates
from tests.test_update_system import (
    _BASH_MISSING,
    _build_fake_bundle,
    _build_fake_install,
    _read_bundle_version,
    _run_helper,
    _run_mac_wrapper,
)

# The kept copy's interpreter, and the bundle's server program, are shell
# scripts: Windows runs neither, so only the Linux and macOS readers compare.
_POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="the kept copies run shell scripts")


# ── Linux: the copy kept beside the installation ──────────────────────────


def _without(name: str):
    def remove(copy: Path) -> None:
        target = copy / name
        shutil.rmtree(target) if target.is_dir() else target.unlink()
    return remove


# (what the kept copy is, how it is built, what is taken out of it, whether the helper puts it back)
LINUX_COPIES = [
    ("a whole copy", {}, None, True),
    ("one whose package has its earlier name", {"legacy_layout": True}, None, True),
    ("one with no interpreter", {"with_venv": False}, None, False),
    ("one whose interpreter cannot run", {"runnable_venv": False}, None, False),
    ("one with no pyproject", {}, _without("pyproject.toml"), False),
    ("one with no package", {}, _without("openavc"), False),
]


def _linux_kept_copy(tmp_path: Path, shape: dict, take_out) -> tuple[Path, Path, Path]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    app_dir = tmp_path / "app"
    _build_fake_install(app_dir, "2.0.0")
    previous = Path(f"{app_dir}.previous")
    _build_fake_install(previous, "1.0.0", **shape)
    if take_out:
        take_out(previous)
    return data_dir, app_dir, previous


@_POSIX_ONLY
@gates.skipif_missing(gates.BASH, _BASH_MISSING)
@pytest.mark.parametrize(
    "_what, shape, take_out, put_back", LINUX_COPIES, ids=[row[0] for row in LINUX_COPIES],
)
def test_linux_offers_a_kept_copy_exactly_when_the_helper_puts_it_back(
    tmp_path, _what, shape, take_out, put_back,
):
    data_dir, app_dir, previous = _linux_kept_copy(tmp_path, shape, take_out)

    offered = rollback_target("linux", previous, leaving="2.0.0") is not None
    (data_dir / ROLLBACK_MARKER).write_text("")
    result = _run_helper(data_dir, app_dir)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (not previous.exists()) is put_back, result.stdout
    assert offered is put_back


# ── macOS: the bundle kept beside the app ─────────────────────────────────


def _server_program(bundle: Path) -> Path:
    return bundle / "Contents" / "Resources" / "server" / "openavc-server"


# A stand-in for codesign, so the rows below run on any POSIX host: a bundle
# is signed when it holds a seal, and its seal holds until a file is added.
_CODESIGN = """#!/bin/sh
for bundle; do :; done
case "$1" in
    --display) [ -d "$bundle/Contents/_CodeSignature" ] ;;
    --verify) [ ! -e "$bundle/Contents/Resources/added-after-signing" ] ;;
    *) exit 2 ;;
esac
"""


def _signed(bundle: Path) -> None:
    (bundle / "Contents" / "_CodeSignature").mkdir(parents=True)


def _changed_after_signing(bundle: Path) -> None:
    _signed(bundle)
    (bundle / "Contents" / "Resources" / "added-after-signing").write_text("a key added by hand")


MAC_BUNDLES = [
    ("a whole bundle", None, True),
    ("one with no server program", lambda b: _server_program(b).unlink(), False),
    ("one whose server program cannot run", lambda b: _server_program(b).chmod(0o644), False),
    ("a signed bundle whose seal holds", _signed, True),
    ("a signed bundle changed after it was signed", _changed_after_signing, False),
]


@pytest.fixture
def codesign(tmp_path, monkeypatch):
    """Both judges check a bundle's signature with the same stand-in."""
    program = tmp_path / "codesign"
    program.write_text(_CODESIGN)
    program.chmod(0o755)
    monkeypatch.setenv("CODESIGN", str(program))
    monkeypatch.setattr("openavc.updater.rollback_target.CODESIGN", program)


@_POSIX_ONLY
@gates.skipif_missing(gates.BASH, _BASH_MISSING)
@pytest.mark.parametrize("_what, damage, put_back", MAC_BUNDLES, ids=[row[0] for row in MAC_BUNDLES])
def test_macos_offers_a_kept_bundle_exactly_when_the_wrapper_puts_it_back(
    tmp_path, codesign, _what, damage, put_back,
):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    app = tmp_path / "Applications" / "OpenAVC.app"
    _build_fake_bundle(app, "1.0.0")
    previous = Path(f"{app}.previous")
    _build_fake_bundle(previous, "0.9.0")
    if damage:
        damage(previous)

    offered = rollback_target("darwin", previous, leaving="1.0.0") is not None
    (data_dir / ROLLBACK_MARKER).write_text("")
    result = _run_mac_wrapper(data_dir, app)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (_read_bundle_version(app) == "0.9.0") is put_back, result.stdout
    assert offered is put_back


_INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>openavc-stub</string>
<key>CFBundleIdentifier</key><string>com.example.rollback-test</string>
</dict></plist>
"""


def _really_signed(bundle: Path) -> None:
    """``bundle`` made a real app and signed (ad hoc, which seals it the same way)."""
    (bundle / "Contents" / "Info.plist").write_text(_INFO_PLIST)
    (bundle / "Contents" / "MacOS").mkdir()
    shutil.copy2(_server_program(bundle), bundle / "Contents" / "MacOS" / "openavc-stub")
    signed = subprocess.run(["/usr/bin/codesign", "-s", "-", "--force", "--deep", str(bundle)],
                            capture_output=True, text=True)
    assert signed.returncode == 0, signed.stderr


@pytest.mark.skipif(sys.platform != "darwin" or not Path("/usr/bin/codesign").exists(),
                    reason="macOS's own codesign judges the seal")
@gates.skipif_missing(gates.BASH, _BASH_MISSING)
@pytest.mark.parametrize("changed, put_back", [(False, True), (True, False)], ids=["intact", "a file added"])
def test_macos_puts_back_a_signed_bundle_only_while_its_seal_holds(tmp_path, changed, put_back):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    app = tmp_path / "Applications" / "OpenAVC.app"
    _build_fake_bundle(app, "1.0.0")
    previous = Path(f"{app}.previous")
    _build_fake_bundle(previous, "0.9.0")
    _really_signed(previous)
    if changed:
        (previous / "Contents" / "Resources" / "trusted-keys").mkdir()
        (previous / "Contents" / "Resources" / "trusted-keys" / "test.pem").write_text("a key added by hand")

    offered = rollback_target("darwin", previous, leaving="1.0.0") is not None
    (data_dir / ROLLBACK_MARKER).write_text("")
    result = _run_mac_wrapper(data_dir, app)

    assert result.returncode == 0, result.stdout + result.stderr
    assert (_read_bundle_version(app) == "0.9.0") is put_back, result.stdout
    assert offered is put_back


# ── The automatic rollback after a failed start ───────────────────────────

OLD = '{"openavc_version": "1.0.0"}'
NEW = '{"openavc_version": "2.0.0"}'


class _Exited(BaseException):
    pass


def _failed_twice(data_dir: Path, project: Path, came_from: str = "1.0.0", went_to: str = "2.0.0") -> None:
    """An update from ``came_from`` to ``went_to`` whose first start failed,
    with the backup taken before it, and the project the new version
    rewrote since."""
    project.parent.mkdir(parents=True)
    project.write_text(OLD, encoding="utf-8")
    backup = create_backup(data_dir, came_from)
    write_pending_marker(data_dir, came_from, went_to, backup_path=backup)
    record_startup_attempt(data_dir)
    project.write_text(NEW, encoding="utf-8")


def _the_start(
    data_dir: Path, app_dir: Path, project: Path, platform: str, scheduled=True, running="2.0.0",
):
    """The start's rollback, on ``platform``, running ``running`` from
    ``app_dir``; the Windows task scheduler answers ``scheduled``."""
    with patch.object(rollback.sys, "platform", platform), \
         patch("openavc.version.__version__", running), \
         patch("openavc.system_config.APP_DIR", app_dir), \
         patch.object(main.config, "PROJECT_PATH", str(project)), \
         patch("openavc.updater.rollback.settle_before_rollback"), \
         patch("openavc.core.device_logins.put_back_for_rollback"), \
         patch("openavc.updater.rollback._launch_installer_via_scheduler", return_value=scheduled), \
         patch.object(main.os, "_exit", side_effect=_Exited):
        main._roll_back_a_failed_update(data_dir)


def _windows_cache(data_dir: Path, *versions: str) -> None:
    cache = data_dir / "update-cache"
    cache.mkdir(parents=True, exist_ok=True)
    for version in versions:
        (cache / f"OpenAVC-Setup-{version}.exe").write_bytes(version.encode())


NOTHING_TO_GO_BACK_TO = (
    "v2.0.0 did not start, and this system has no earlier version it can go back to. "
    "Its projects were left as they are, and the next start tries v2.0.0 again. "
    "To go back to v1.0.0, install it again."
)


def test_on_windows_with_no_earlier_installer_the_start_says_so_and_touches_nothing(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project)
    _windows_cache(data_dir, "2.0.0")

    with pytest.raises(RollbackStopped) as stopped:
        _the_start(data_dir, tmp_path / "app", project, "win32")

    assert str(stopped.value) == NOTHING_TO_GO_BACK_TO
    assert project.read_text(encoding="utf-8") == NEW
    assert read_pending_marker(data_dir) is None


@_POSIX_ONLY
def test_on_linux_a_kept_copy_the_helper_refuses_is_never_restored_onto(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project)
    app_dir = tmp_path / "app"
    _build_fake_install(app_dir, "2.0.0")
    _build_fake_install(Path(f"{app_dir}.previous"), "1.0.0", runnable_venv=False)

    with pytest.raises(RollbackStopped) as stopped:
        _the_start(data_dir, app_dir, project, "linux")

    assert str(stopped.value) == NOTHING_TO_GO_BACK_TO
    assert project.read_text(encoding="utf-8") == NEW
    assert not (data_dir / ROLLBACK_MARKER).exists()
    assert read_pending_marker(data_dir) is None


def test_after_saying_so_the_next_start_runs_the_new_version(tmp_path):
    """With nothing to go back to, a start that may only have met two power
    cuts (Windows and macOS cannot tell those from a crash) is not stopped
    again: the next start is an ordinary one."""
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project)

    with pytest.raises(RollbackStopped):
        _the_start(data_dir, tmp_path / "app", project, "win32")

    assert rollback.check_rollback_needed(data_dir) is False


@_POSIX_ONLY
def test_on_linux_the_projects_go_back_and_then_the_helper_is_asked(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project)
    app_dir = tmp_path / "app"
    _build_fake_install(app_dir, "2.0.0")
    _build_fake_install(Path(f"{app_dir}.previous"), "1.0.0")

    with pytest.raises(_Exited):
        _the_start(data_dir, app_dir, project, "linux")

    assert project.read_text(encoding="utf-8") == OLD
    assert (data_dir / ROLLBACK_MARKER).exists()
    assert read_pending_marker(data_dir) is None


@_POSIX_ONLY
def test_on_linux_a_failed_start_after_a_downgrade_the_cloud_sent_goes_back_up(tmp_path):
    """The cloud moved 2.0.0 back to 1.0.0, which then failed to start: the
    copy kept beside it is 2.0.0, later than the release running, and the
    rollback still goes back to it."""
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project, came_from="2.0.0", went_to="1.0.0")
    app_dir = tmp_path / "app"
    _build_fake_install(app_dir, "1.0.0")
    _build_fake_install(Path(f"{app_dir}.previous"), "2.0.0")

    with pytest.raises(_Exited):
        _the_start(data_dir, app_dir, project, "linux", running="1.0.0")

    assert project.read_text(encoding="utf-8") == OLD
    assert (data_dir / ROLLBACK_MARKER).exists()


@pytest.mark.usefixtures("kept_installers_signed")
def test_on_windows_the_projects_go_back_and_the_earlier_installer_is_scheduled(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project)
    _windows_cache(data_dir, "1.0.0", "2.0.0")

    with pytest.raises(_Exited):
        _the_start(data_dir, tmp_path / "app", project, "win32")

    assert project.read_text(encoding="utf-8") == OLD
    assert read_pending_marker(data_dir) is None


@pytest.mark.usefixtures("kept_installers_signed")
def test_a_rollback_that_could_not_be_scheduled_stops_and_the_next_start_tries_again(tmp_path):
    data_dir = tmp_path / "data"
    project = data_dir / "projects" / "default" / "project.avc"
    _failed_twice(data_dir, project)
    _windows_cache(data_dir, "1.0.0", "2.0.0")

    with pytest.raises(RollbackStopped) as stopped:
        _the_start(data_dir, tmp_path / "app", project, "win32", scheduled=False)

    assert str(stopped.value) == (
        "v2.0.0 did not start, and going back to v1.0.0 could not be started. "
        "The next start tries again. Check the server log for the reason."
    )
    assert read_pending_marker(data_dir) is not None
    assert rollback.check_rollback_needed(data_dir) is True
