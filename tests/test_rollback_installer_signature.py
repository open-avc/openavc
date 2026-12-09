"""A Windows rollback runs its kept installer only after the signature check
an update makes (updater/installer_signature.py).

A rollback on Windows hands an installer kept in the data folder's
``update-cache`` to Task Scheduler, which runs it as SYSTEM, the same way an
update hands over the one it downloaded. Both doors are held here: the
Rollback a person starts from the Updates view (``UpdateManager.rollback``)
and the automatic rollback after a failed start
(``main._roll_back_a_failed_update``). Nothing reaches the scheduler unless
the installer carries OpenAVC LLC's valid signature.

An installer refused for what the file is (not signed, changed since it was
signed, signed by someone else) is deleted, as a refused download is, so the
Updates card stops offering it. One whose signature this machine could not
confirm is kept for another try: it is the only copy. The automatic rollback
asks before it puts any project back, so a refusal leaves the projects as
they are and the next start runs the new version again.

Windows' answer is stubbed (``read_signature`` returns a report) everywhere
but the last test, which runs the real check on a signed program with one
byte changed.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from openavc import main
from openavc.updater import installer_signature as sig
from openavc.updater import rollback
from openavc.updater.backup import create_backup
from openavc.updater.installer_signature import InstallerSignatureError, SignatureUnreadable
from openavc.updater.manager import UpdateManager
from openavc.updater.platform import DeploymentType
from openavc.updater.rollback import (
    RollbackStopped,
    read_pending_marker,
    record_startup_attempt,
    write_pending_marker,
)
from tests.test_updater_installer_signature import (
    GOOD,
    TAMPERED,
    UNSIGNED,
    WRONG_SIGNER,
    _security_directory,
    _signed_program,
)

pytestmark = pytest.mark.usefixtures("under_its_service")

RELEASES = "https://github.com/open-avc/openavc/releases"
NOT_TRUSTED = {**GOOD, "status": "NotTrusted",
               "message": "A certificate chain could not be built to a trusted root authority."}

#: Refused for what the file is: deleted.
THE_FILE = {
    "not signed": (UNSIGNED, "is not signed"),
    "changed since it was signed": (TAMPERED, "was changed after it was signed"),
    "signed by someone else": (WRONG_SIGNER, "not by OpenAVC LLC"),
}


def _installer(version: str) -> str:
    return f"OpenAVC-Setup-{version}.exe"


def _cache(data_dir: Path, *versions: str) -> Path:
    cache = data_dir / "update-cache"
    cache.mkdir(parents=True, exist_ok=True)
    for version in versions:
        (cache / _installer(version)).write_bytes(version.encode())
    return cache


def _answers(*reports):
    """Windows' answers to the checks, in order; an exception is raised."""
    return patch.object(sig, "read_signature", side_effect=list(reports))


# ── The Rollback a person starts ─────────────────────────────────────────


class _State:
    def __init__(self):
        self.values: dict = {}

    def set(self, key, value, source=None):
        self.values[key] = value

    def get(self, key, default=None):
        return self.values.get(key, default)


async def _rollback_from_the_card(data_dir: Path, answers):
    """A person's Rollback on a Windows install running 0.42.0 that keeps
    0.41.0's installer. Returns the answer, what the scheduler was handed,
    the paths Windows was asked about, the state, the process end and the
    history row."""
    _cache(data_dir, "0.41.0", "0.42.0")
    state = _State()
    with patch("openavc.updater.manager.__version__", "0.42.0"):
        mgr = UpdateManager(state_store=state, data_dir=data_dir)
    mgr._deployment_type = DeploymentType.WINDOWS_INSTALLER
    with patch.object(rollback.sys, "platform", "win32"), \
         patch("openavc.version.__version__", "0.42.0"), \
         patch("openavc.updater.manager.__version__", "0.42.0"), \
         patch("openavc.system_config.get_system_config",
               return_value=SimpleNamespace(data_dir=data_dir)), \
         patch("openavc.system_config.APP_DIR", data_dir / "app"), \
         patch("openavc.updater.backup.create_backup", return_value=data_dir / "b.zip"), \
         patch("openavc.updater.backup.cleanup_old_backups"), \
         patch.object(rollback, "_launch_installer_via_scheduler", return_value=True) as scheduler, \
         answers as reader, \
         patch.object(mgr, "_end_process") as ended:
        result = await mgr.rollback()
    asked = [call.args[0] for call in reader.call_args_list]
    return result, scheduler, asked, state.values, ended, mgr.get_history()[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("report, reason", THE_FILE.values(), ids=THE_FILE.keys())
async def test_an_installer_refused_for_what_it_is_is_never_scheduled_and_is_deleted(
    tmp_path, report, reason,
):
    kept = tmp_path / "update-cache" / _installer("0.41.0")
    result, scheduler, asked, state, ended, row = await _rollback_from_the_card(
        tmp_path, _answers(report),
    )

    assert result["success"] is False
    assert reason in result["error"]
    assert asked == [kept]
    scheduler.assert_not_called()
    ended.assert_not_called()
    assert not kept.exists()
    assert state["system.update_status"] == "error"
    assert state["system.update_error"] == result["error"]
    assert (row["status"], row["error"]) == ("failed", result["error"])


@pytest.mark.asyncio
async def test_the_refusal_names_the_kept_installer_and_how_to_go_back_by_hand(tmp_path):
    result, *_ = await _rollback_from_the_card(tmp_path, _answers(UNSIGNED))

    assert result["error"] == (
        "The kept v0.41.0 installer is not signed. Nothing was installed. "
        f"To go back to v0.41.0, download OpenAVC-Setup-0.41.0.exe from {RELEASES} "
        "and run it on this computer."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("answer, said", [
    (SignatureUnreadable("Windows PowerShell was not found"),
     "The kept v0.41.0 installer's signature could not be checked "
     "(Windows PowerShell was not found). Nothing was installed. Try the rollback again, "
     f"or download OpenAVC-Setup-0.41.0.exe from {RELEASES} and run it on this computer."),
    (NOT_TRUSTED, "Windows does not trust the kept v0.41.0 installer's signature"),
], ids=["the check could not run", "this machine does not trust it"])
async def test_an_installer_this_machine_could_not_confirm_is_kept_for_another_try(
    tmp_path, answer, said,
):
    kept = tmp_path / "update-cache" / _installer("0.41.0")
    result, scheduler, asked, state, ended, row = await _rollback_from_the_card(
        tmp_path, _answers(answer),
    )

    assert result["success"] is False
    assert result["error"].startswith(said)
    scheduler.assert_not_called()
    ended.assert_not_called()
    assert kept.exists()
    assert (row["status"], row["error"]) == ("failed", result["error"])


@pytest.mark.asyncio
async def test_a_good_signature_is_scheduled(tmp_path):
    kept = tmp_path / "update-cache" / _installer("0.41.0")
    result, scheduler, asked, state, ended, row = await _rollback_from_the_card(
        tmp_path, _answers(GOOD),
    )

    assert result["success"] is True
    assert asked == [kept]
    assert scheduler.call_args.args[0] == kept
    ended.assert_called_once()
    assert kept.exists()
    assert state.get("system.update_error", "") == ""


# ── The automatic rollback after a failed start ──────────────────────────

OLD = '{"openavc_version": "1.0.0"}'
NEW = '{"openavc_version": "2.0.0"}'


class _Exited(BaseException):
    pass


def _failed_twice(data_dir: Path) -> Path:
    """An update from 1.0.0 to 2.0.0 whose first start failed, the backup
    taken before it, the project the new version rewrote since, and both
    installers kept. Returns the project."""
    project = data_dir / "projects" / "default" / "project.avc"
    project.parent.mkdir(parents=True)
    project.write_text(OLD, encoding="utf-8")
    backup = create_backup(data_dir, "1.0.0")
    write_pending_marker(data_dir, "1.0.0", "2.0.0", backup_path=backup)
    record_startup_attempt(data_dir)
    project.write_text(NEW, encoding="utf-8")
    _cache(data_dir, "1.0.0", "2.0.0")
    return project


def _the_start(data_dir: Path, project: Path, *answers) -> tuple[MagicMock, MagicMock]:
    """The second failed start, on Windows: its automatic rollback, Windows
    giving ``answers`` in order. Returns the scheduler and the reader; a start
    that stops raises ``RollbackStopped``, one that hands over ``_Exited``."""
    scheduler = MagicMock(return_value=True)
    reader = MagicMock(side_effect=list(answers))
    _the_start.seen = (scheduler, reader)
    with patch.object(rollback.sys, "platform", "win32"),          patch("openavc.version.__version__", "2.0.0"),          patch("openavc.system_config.APP_DIR", data_dir / "app"),          patch.object(main.config, "PROJECT_PATH", str(project)),          patch("openavc.updater.rollback.settle_before_rollback"),          patch("openavc.core.device_logins.put_back_for_rollback"),          patch.object(rollback, "_launch_installer_via_scheduler", scheduler),          patch.object(sig, "read_signature", reader),          patch.object(main.os, "_exit", side_effect=_Exited):
        main._roll_back_a_failed_update(data_dir)
    return scheduler, reader


def _stopped(data_dir: Path, project: Path, *answers) -> str:
    with pytest.raises(RollbackStopped) as stopped:
        _the_start(data_dir, project, *answers)
    return str(stopped.value)


@pytest.mark.parametrize("report, reason", THE_FILE.values(), ids=THE_FILE.keys())
def test_at_start_a_refused_installer_stops_the_rollback_before_any_project_is_put_back(
    tmp_path, report, reason,
):
    project = _failed_twice(tmp_path)
    kept = tmp_path / "update-cache" / _installer("1.0.0")

    sentence = _stopped(tmp_path, project, report)

    scheduler, reader = _the_start.seen
    assert reason in sentence
    assert [call.args[0] for call in reader.call_args_list] == [kept]
    scheduler.assert_not_called()
    assert project.read_text(encoding="utf-8") == NEW
    assert not kept.exists()
    # The next start is an ordinary start of the new version.
    assert read_pending_marker(tmp_path) is None


def test_the_start_says_what_was_refused_and_what_happens_next(tmp_path):
    project = _failed_twice(tmp_path)

    assert _stopped(tmp_path, project, UNSIGNED) == (
        "v2.0.0 did not start, and going back to v1.0.0 stopped before anything changed. "
        "The kept v1.0.0 installer is not signed. The projects were left as they are, "
        "and the next start tries v2.0.0 again. To go back to v1.0.0, install it again."
    )


def test_at_start_an_installer_whose_signature_could_not_be_checked_is_kept(tmp_path):
    project = _failed_twice(tmp_path)
    kept = tmp_path / "update-cache" / _installer("1.0.0")

    sentence = _stopped(tmp_path, project, SignatureUnreadable("Windows PowerShell was not found"))

    assert "could not be checked (Windows PowerShell was not found)" in sentence
    _the_start.seen[0].assert_not_called()
    assert project.read_text(encoding="utf-8") == NEW
    assert kept.exists()
    assert read_pending_marker(tmp_path) is None


def test_at_start_a_good_signature_puts_the_projects_back_and_schedules_the_installer(tmp_path):
    project = _failed_twice(tmp_path)
    kept = tmp_path / "update-cache" / _installer("1.0.0")

    with pytest.raises(_Exited):
        _the_start(tmp_path, project, GOOD, GOOD)

    scheduler, reader = _the_start.seen
    assert project.read_text(encoding="utf-8") == OLD
    assert [call.args[0] for call in reader.call_args_list] == [kept, kept]
    assert scheduler.call_args.args[0] == kept
    assert read_pending_marker(tmp_path) is None


def test_at_start_an_installer_refused_as_it_is_scheduled_stops_and_the_next_start_tries_again(tmp_path):
    """Accepted before the projects went back, refused as it is handed to
    the scheduler: the start stops saying why, with the marker kept."""
    project = _failed_twice(tmp_path)

    sentence = _stopped(tmp_path, project, GOOD, TAMPERED)

    assert sentence == (
        "v2.0.0 did not start, and going back to v1.0.0 could not be started. "
        "The next start tries again. The kept v1.0.0 installer was changed after it was signed."
    )
    _the_start.seen[0].assert_not_called()
    assert read_pending_marker(tmp_path) is not None


# ── The real check, on Windows ───────────────────────────────────────────


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows' own signature check")
def test_on_windows_a_kept_installer_with_one_byte_changed_is_refused_and_deleted(tmp_path):
    data = bytearray(_signed_program().read_bytes())
    _, table, _ = _security_directory(data)
    data[table // 2] ^= 0xFF
    cache = tmp_path / "update-cache"
    cache.mkdir()
    kept = cache / _installer("0.41.0")
    kept.write_bytes(bytes(data))

    with patch.object(rollback, "_launch_installer_via_scheduler") as scheduler,          pytest.raises(InstallerSignatureError, match="kept v0.41.0 installer was changed after it was signed"):
        rollback.perform_rollback(tmp_path, from_version="0.41.0", to_version="0.42.0")

    scheduler.assert_not_called()
    assert not kept.exists()
