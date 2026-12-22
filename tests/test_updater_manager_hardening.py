"""Regression tests for the update-manager hardening bug-fix batch.

Covers the maintenance-window / cloud-policy trust boundary, rollback bookkeeping,
history reconciliation, download/backup cleanup, and URL/filename sanitization
fixed in the bug-fix campaign (openavc/updater/manager.py + backup.py + rollback.py).
"""
from __future__ import annotations

import asyncio
import json
import zipfile
from datetime import time as dt_time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.updater import update_run
from openavc.updater.manager import UpdateManager
from openavc.updater.platform import DeploymentType

# An installed system that updates itself, running under its service (the
# shared fixture says what that means).
pytestmark = pytest.mark.usefixtures("under_its_service")


def _bare_manager(tmp_path, deployment=DeploymentType.LINUX_PACKAGE):
    """Build an UpdateManager without running __init__ (no disk/network at import)."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    mgr = UpdateManager.__new__(UpdateManager)
    mgr._data_dir = data_dir
    mgr._project_path = data_dir / "project.avc"
    mgr._state = MagicMock()
    mgr._checker = MagicMock()
    mgr._history = []
    mgr._maintenance_task = None
    mgr._auto_check_task = None
    mgr._deployment_type = deployment
    return mgr


# ── maintenance-window time parsing rejects malformed/out-of-range ──

@pytest.mark.parametrize("value,expected", [
    ("02:30", dt_time(2, 30)),
    ("00:00", dt_time(0, 0)),
    ("23:59", dt_time(23, 59)),
    ("25:99", None),     # out of range — must not raise out of dt_time()
    ("2:3:4", None),     # wrong shape
    ("notatime", None),
    ("", None),
    (None, None),
    (230, None),         # non-string
])
def test_parse_window_time(value, expected):
    assert UpdateManager._parse_window_time(value) == expected


# ── a bad/hostile timezone resolves to None, never raises; none named is UTC ──

@pytest.mark.parametrize("tz", ["Not/AZone", "\x00", "x" * 5000, 123])
def test_resolve_tz_bad_values(tz):
    assert UpdateManager._resolve_tz(tz) is None


@pytest.mark.parametrize("tz", ["", None])
def test_resolve_tz_none_named_is_utc(tz):
    from datetime import timezone
    assert UpdateManager._resolve_tz(tz) is timezone.utc


def test_resolve_tz_valid():
    tzinfo = UpdateManager._resolve_tz("America/New_York")
    assert tzinfo is not None
    assert getattr(tzinfo, "key", None) == "America/New_York"


# ── the maintenance window enforces its end (not just the start) ──

def test_in_window_same_day(tmp_path):
    mgr = _bare_manager(tmp_path)
    start, end = dt_time(2, 0), dt_time(3, 0)
    with patch("openavc.updater.manager.datetime") as mock_dt:
        # 02:30 UTC -> inside
        mock_dt.now.return_value = _utc(2, 30)
        assert mgr._in_window(start, end, None) is True
        # 04:00 UTC -> past the end, outside (the old code returned True here)
        mock_dt.now.return_value = _utc(4, 0)
        assert mgr._in_window(start, end, None) is False
        # 01:00 UTC -> before the start
        mock_dt.now.return_value = _utc(1, 0)
        assert mgr._in_window(start, end, None) is False


def test_in_window_overnight(tmp_path):
    mgr = _bare_manager(tmp_path)
    start, end = dt_time(23, 0), dt_time(2, 0)
    with patch("openavc.updater.manager.datetime") as mock_dt:
        mock_dt.now.return_value = _utc(23, 30)
        assert mgr._in_window(start, end, None) is True   # after start
        mock_dt.now.return_value = _utc(1, 0)
        assert mgr._in_window(start, end, None) is True   # before end, next day
        mock_dt.now.return_value = _utc(12, 0)
        assert mgr._in_window(start, end, None) is False  # midday, outside


def _utc(hour, minute):
    from datetime import datetime, timezone
    d = datetime(2026, 6, 1, hour, minute, tzinfo=timezone.utc)
    return d


# ── cloud policy is validated; reconfigure tears down cleanly ──

@pytest.mark.asyncio
async def test_apply_policy_garbage_does_not_schedule(tmp_path):
    mgr = _bare_manager(tmp_path)
    with patch("openavc.updater.platform.can_self_update", return_value=True):
        # unknown policy -> manual, no task
        await mgr.apply_update_policy({"policy": "destroy_everything"})
        assert mgr._maintenance_task is None
        # auto but malformed window -> no task, no crash
        await mgr.apply_update_policy({
            "policy": "auto",
            "maintenance_window_start": "99:99",
            "maintenance_window_end": "nope",
            "maintenance_window_tz": "Bad/Zone",
        })
        assert mgr._maintenance_task is None
        # not a dict-ish payload at all
        await mgr.apply_update_policy({})
        assert mgr._maintenance_task is None


@pytest.mark.asyncio
async def test_apply_policy_valid_schedules_one_task_and_reconfigures(tmp_path):
    mgr = _bare_manager(tmp_path)

    async def _never(*_a, **_k):
        await asyncio.sleep(3600)
    mgr._maintenance_window_loop = _never

    with patch("openavc.updater.platform.can_self_update", return_value=True):
        policy = {
            "policy": "auto",
            "maintenance_window_start": "02:00",
            "maintenance_window_end": "03:00",
        }
        await mgr.apply_update_policy(policy)
        task1 = mgr._maintenance_task
        assert task1 is not None and not task1.done()

        # The same policy, which every reconnect brings again, leaves the loop
        # and an update it is downloading alone.
        await mgr.apply_update_policy(dict(policy))
        await asyncio.sleep(0)
        assert mgr._maintenance_task is task1 and not task1.done()

        # Reconfiguring must cancel + await the old loop, leaving exactly one.
        await mgr.apply_update_policy({**policy, "maintenance_window_end": "04:00"})
        task2 = mgr._maintenance_task
        assert task1.done()          # old loop torn down
        assert task2 is not task1 and not task2.done()

        # Switching to manual cancels it entirely.
        await mgr.apply_update_policy({"policy": "manual"})
        assert mgr._maintenance_task is None
        assert task2.done()


@pytest.mark.asyncio
async def test_a_window_in_a_zone_this_system_does_not_know_schedules_nothing(tmp_path):
    """Read in UTC instead, a 02:00-04:00 window in a zone west of it would
    install in the evening. A policy naming no zone keeps UTC."""
    mgr = _bare_manager(tmp_path)

    async def _never(*_a, **_k):
        await asyncio.sleep(3600)
    mgr._maintenance_window_loop = _never

    window = {"policy": "auto", "maintenance_window_start": "02:00", "maintenance_window_end": "04:00"}
    with patch("openavc.updater.platform.can_self_update", return_value=True):
        await mgr.apply_update_policy({**window, "maintenance_window_tz": "springfield"})
        assert mgr._maintenance_task is None

        await mgr.apply_update_policy({**window, "maintenance_window_tz": "America/Chicago"})
        assert mgr._maintenance_task is not None
        await mgr.apply_update_policy({"policy": "manual"})


@pytest.mark.asyncio
async def test_the_window_keeps_checking_after_a_week_with_no_release(tmp_path, monkeypatch):
    mgr = _bare_manager(tmp_path)
    monkeypatch.setattr(UpdateManager, "update_in_progress", property(lambda _self: False))
    mgr.check_for_updates = AsyncMock(return_value={"update_available": False})
    mgr.apply_checked_update = AsyncMock()
    monkeypatch.setattr(mgr, "_in_window", lambda *_args: True)
    nights = []

    async def sleep(seconds):
        nights.append(seconds)
        if len(nights) == 10:
            raise asyncio.CancelledError  # the policy changing ends the loop here

    monkeypatch.setattr(asyncio, "sleep", sleep)

    await mgr._maintenance_window_loop(dt_time(2), dt_time(4), None)

    assert nights == [24 * 3600] * 10
    assert mgr.check_for_updates.await_count == 10
    mgr.apply_checked_update.assert_not_awaited()


# ── history reconciliation ──

def _write_history(mgr, entry):
    (mgr._data_dir / "update-history.json").write_text(json.dumps([entry]), encoding="utf-8")


def test_history_marks_success_despite_tag_pyproject_skew(tmp_path):
    mgr = _bare_manager(tmp_path)
    # Pending update FROM 0.13.0 TO release tag 0.15.0; running pyproject is 0.14.0.
    _write_history(mgr, {"from_version": "0.13.0", "to_version": "0.15.0", "status": "pending"})
    with patch("openavc.updater.manager.__version__", "0.14.0"):
        mgr._settle_at_start(None, None)
    assert mgr._history[0]["status"] == "success"  # version changed -> applied


def test_history_marks_failed_when_version_unchanged(tmp_path):
    mgr = _bare_manager(tmp_path)
    _write_history(mgr, {"from_version": "0.13.0", "to_version": "0.14.0", "status": "pending"})
    with patch("openavc.updater.manager.__version__", "0.13.0"):
        mgr._settle_at_start(None, None)
    assert mgr._history[0]["status"] == "failed"  # still on from_version -> really failed


def test_history_corrupt_file_logs_and_resets(tmp_path, caplog):
    mgr = _bare_manager(tmp_path)
    (mgr._data_dir / "update-history.json").write_text("{not json", encoding="utf-8")
    import logging
    with caplog.at_level(logging.WARNING):
        mgr._load_history()
    assert mgr._history == []
    assert any("update history" in r.message for r in caplog.records)  # not silent


# ── rollback clears the staged record and rotates backups ──

@pytest.mark.asyncio
async def test_rollback_clears_staged_update(tmp_path):
    mgr = _bare_manager(tmp_path)
    mgr.stage_update("9.9.9", "https://x/u.tar.gz", "deadbeef")
    assert mgr.get_staged_update() is not None

    cleanup = MagicMock()
    with patch("openavc.updater.rollback.can_rollback", return_value=True), \
         patch("openavc.updater.rollback.perform_rollback", return_value=True), \
         patch("openavc.updater.backup.create_backup", return_value=tmp_path / "b.zip"), \
         patch("openavc.updater.backup.cleanup_old_backups", cleanup), \
         patch("openavc.system_config.APP_DIR", tmp_path), \
         patch.object(mgr, "_end_process"), \
         patch.object(mgr, "_save_history"):
        result = await mgr.rollback()

    assert result["success"] is True
    assert mgr.get_staged_update() is None
    cleanup.assert_called_once()                # pre-rollback backup rotated


# ── rollback_version reflects the real target, not history ──

def test_get_status_rollback_version_from_real_target(tmp_path):
    mgr = _bare_manager(tmp_path)
    # A prior rollback success entry would mislead a history-based derivation.
    mgr._history = [{"from_version": "0.14.0", "to_version": "rollback", "status": "success"}]
    with patch("openavc.updater.platform.can_self_update", return_value=True), \
         patch("openavc.updater.rollback.can_rollback", return_value=True), \
         patch("openavc.updater.rollback.rollback_target_version", return_value="0.12.0") as rtv, \
         patch("openavc.system_config.APP_DIR", tmp_path):
        status = mgr.get_status()
    rtv.assert_called_once()
    assert status["rollback_version"] == "0.12.0"  # not "0.14.0" from history


# ── failed/cancelled apply cleans markers + records failure ──

def test_cleanup_failed_apply_clears_linux_instruction(tmp_path):
    mgr = _bare_manager(tmp_path)
    (mgr._data_dir / "apply-update.json").write_text("{}", encoding="utf-8")
    with patch("openavc.updater.rollback.clear_pending_marker"), \
         patch("openavc.updater.manager.__version__", "0.13.0"), \
         patch.object(mgr, "_save_history"):
        mgr._begin(update_run.UpdateRun("0.14.0", update_run.CHECKED, from_version="0.13.0"))
        mgr._cleanup_failed_apply("0.14.0", "boom")
    assert not (mgr._data_dir / "apply-update.json").exists()
    assert mgr._history[0]["status"] == "failed"


@pytest.mark.asyncio
async def test_cancelled_apply_records_failed_and_propagates(tmp_path):
    mgr = _bare_manager(tmp_path)
    mgr._checker.last_result = MagicMock(version="1.0.0")

    async def _cancel(_release):
        raise asyncio.CancelledError()
    mgr._download_update = _cancel

    with patch("openavc.updater.platform.can_self_update", return_value=True), \
         patch("openavc.updater.manager.__version__", "0.9.0"), \
         patch("openavc.updater.backup.create_backup", return_value=tmp_path / "b.zip"), \
         patch("openavc.updater.backup.cleanup_old_backups"), \
         patch("openavc.updater.rollback.clear_pending_marker"), \
         patch.object(mgr, "_save_history"):
        with pytest.raises(asyncio.CancelledError):
            await mgr.apply_update()

    assert not mgr.update_in_progress                      # the run ended failed
    assert mgr._history and mgr._history[0]["status"] == "failed"


# ── a transient cloud apply failure keeps the staged record ──

@pytest.mark.asyncio
async def test_staged_update_kept_on_apply_failure(tmp_path):
    mgr = _bare_manager(tmp_path)
    mgr.stage_update("2.0.0", "https://x/u.tar.gz", "abc123")

    async def _fail(*_a, **_k):
        return {"success": False, "error": "network blip"}
    mgr.apply_cloud_update = _fail
    with patch("openavc.updater.platform.can_self_update", return_value=True):
        result = await mgr.apply_update()
    assert result["success"] is False
    assert mgr.get_staged_update() is not None   # retained for retry


# ── a mid-stream download error removes the partial artifact ──

@pytest.mark.asyncio
async def test_download_removes_partial_on_error(tmp_path, monkeypatch):
    mgr = _bare_manager(tmp_path)

    class _FailStream:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        def raise_for_status(self):
            pass
        headers = {"content-length": "1000"}
        async def aiter_bytes(self, chunk_size=0):
            yield b"partial"
            raise OSError("connection reset")

    class _Client:
        def __init__(self, *a, **k):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False
        def stream(self, method, url):
            return _FailStream()

    monkeypatch.setattr("openavc.updater.manager.internet_client", _Client)
    with pytest.raises(OSError):
        await mgr._download_artifact("https://x/a.tar.gz", "a.tar.gz")
    assert not (mgr._data_dir / "update-cache" / "a.tar.gz").exists()


# ── a mid-write backup failure leaves no countable .zip ──

def test_backup_atomic_on_write_failure(tmp_path, monkeypatch):
    from openavc.updater import backup
    data_dir = tmp_path / "data"
    (data_dir / "projects").mkdir(parents=True)
    (data_dir / "projects" / "p.avc").write_text("{}", encoding="utf-8")

    def boom(self, *a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(zipfile.ZipFile, "write", boom)

    with pytest.raises(OSError):
        backup.create_backup(data_dir, "1.0.0")
    backups = list((data_dir / "backups").glob("pre-update-*.zip"))
    tmps = list((data_dir / "backups").glob("*.tmp"))
    assert backups == []  # no truncated archive counts as a restore slot
    assert tmps == []     # temp cleaned up


# ── a concurrent check doesn't clobber an in-flight apply's status ──

@pytest.mark.asyncio
async def test_check_does_not_touch_status_during_apply(tmp_path):
    mgr = _bare_manager(tmp_path)
    mgr.run_record.begin(update_run.UpdateRun("2.0.0", update_run.CHECKED, from_version="1.0.0"))
    mgr._checker.check = AsyncMock(return_value=None)
    mgr._checker.current_version = "1.0.0"
    mgr._checker.last_error = "some error"
    sets = []
    mgr._state.set = lambda k, v, source="system": sets.append((k, v))

    with patch("openavc.system_config.get_system_config"):
        await mgr.check_for_updates(channel="stable")

    keys = {k for k, _ in sets}
    assert "system.update_status" not in keys  # apply's status preserved
    assert "system.update_error" not in keys


# ── a string/zero auto-check interval is coerced, not fatal ──

@pytest.mark.asyncio
async def test_auto_check_interval_coerced(tmp_path):
    mgr = _bare_manager(tmp_path)
    captured = {}

    def _capture(coro, *_args, **_kwargs):
        # Don't actually run the periodic loop; just confirm scheduling happened.
        coro.close()
        captured["scheduled"] = True
        return MagicMock(done=lambda: False)

    cfg = MagicMock()
    cfg.get.side_effect = lambda section, key, default=None: {
        ("updates", "check_enabled"): True,
        ("updates", "auto_check_interval_hours"): "not-a-number",
    }.get((section, key), default)

    with patch("openavc.system_config.get_system_config", return_value=cfg), \
         patch("openavc.updater.manager.in_background", _capture):
        await mgr.start_auto_check()
    assert captured.get("scheduled") is True  # didn't raise on the bad interval


# ── a non-HTTPS cloud update URL is refused before download ──

@pytest.mark.asyncio
async def test_apply_cloud_update_rejects_non_https(tmp_path):
    mgr = _bare_manager(tmp_path)
    with patch("openavc.updater.platform.can_self_update", return_value=True):
        result = await mgr.apply_cloud_update("1.0.0", "http://evil/u.tar.gz", "abc")
    assert result["success"] is False
    assert "HTTPS" in result["error"] or "https" in result["error"]


# ── URL-derived filenames are sanitized ──

@pytest.mark.parametrize("url_path,version,deployment,expected", [
    ("/releases/openavc-1.0.0-linux-amd64.tar.gz", "1.0.0", DeploymentType.LINUX_PACKAGE,
     "openavc-1.0.0-linux-amd64.tar.gz"),
    ("/a/b/../../etc/passwd", "1.0.0", DeploymentType.LINUX_PACKAGE, "passwd"),  # basename stripped, plain token
    ("/x/..", "1.0.0", DeploymentType.LINUX_PACKAGE, "update-1.0.0.tar.gz"),    # ".." rejected
    ("/weird name;rm -rf", "1.0.0", DeploymentType.LINUX_PACKAGE, "update-1.0.0.tar.gz"),
    ("", "2.0.0-rc.1", DeploymentType.WINDOWS_INSTALLER, "update-2.0.0-rc.1.exe"),
    ("/x", "../../evil", DeploymentType.WINDOWS_INSTALLER, "x"),  # base ok; version only used in fallback
])
def test_safe_artifact_filename(tmp_path, url_path, version, deployment, expected):
    mgr = _bare_manager(tmp_path, deployment=deployment)
    assert mgr._safe_artifact_filename(url_path, version) == expected


# ── Cloud-staged update surfaced: get_status field + state re-seed on boot ──

def test_get_status_includes_staged_version(tmp_path):
    mgr = _bare_manager(tmp_path)
    with patch("openavc.updater.platform.can_self_update", return_value=True), \
         patch("openavc.updater.rollback.can_rollback", return_value=False), \
         patch("openavc.system_config.APP_DIR", tmp_path):
        assert mgr.get_status()["staged_version"] == ""

    mgr.stage_update("9.9.9", "https://x/u.tar.gz", "deadbeef")
    with patch("openavc.updater.platform.can_self_update", return_value=True), \
         patch("openavc.updater.rollback.can_rollback", return_value=False), \
         patch("openavc.system_config.APP_DIR", tmp_path):
        assert mgr.get_status()["staged_version"] == "9.9.9"


def test_init_reseeds_staged_state_key(tmp_path):
    """A staged update persists on disk; the state key must come back after
    a server restart or the IDE loses sight of the staged update."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "staged-update.json").write_text(
        json.dumps({
            "target_version": "9.9.9",
            "update_url": "https://x/u.tar.gz",
            "checksum_sha256": "deadbeef",
        }),
        encoding="utf-8",
    )
    state = MagicMock()
    UpdateManager(
        state_store=state, data_dir=data_dir, project_path=data_dir / "p.avc",
    )
    state.set.assert_any_call("system.update_staged_version", "9.9.9", source="system")


def test_init_without_staged_file_does_not_touch_key(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    state = MagicMock()
    UpdateManager(
        state_store=state, data_dir=data_dir, project_path=data_dir / "p.avc",
    )
    staged_calls = [
        c for c in state.set.call_args_list
        if c.args and c.args[0] == "system.update_staged_version"
    ]
    assert staged_calls == []


# ── Rollback history records the real target version + rollback flag ──

@pytest.mark.asyncio
async def test_rollback_history_records_target_and_flag(tmp_path):
    mgr = _bare_manager(tmp_path)
    with patch("openavc.updater.rollback.can_rollback", return_value=True), \
         patch("openavc.updater.rollback.perform_rollback", return_value=True), \
         patch("openavc.updater.rollback.rollback_target_version", return_value="0.12.0"), \
         patch("openavc.updater.backup.create_backup", return_value=tmp_path / "b.zip"), \
         patch("openavc.updater.backup.cleanup_old_backups", MagicMock()), \
         patch("openavc.system_config.APP_DIR", tmp_path), \
         patch("openavc.updater.manager.__version__", "0.13.0"), \
         patch.object(mgr, "_end_process"), \
         patch.object(mgr, "_save_history"):
        result = await mgr.rollback()

    assert result["success"] is True
    entry = mgr._history[0]
    assert entry["rollback"] is True
    assert entry["from_version"] == "0.13.0"
    assert entry["to_version"] == "0.12.0"  # the real target, not "rollback"


def test_update_history_entries_record_rollback_false(tmp_path):
    mgr = _bare_manager(tmp_path)
    with patch.object(mgr, "_save_history"):
        mgr._add_history_entry("0.13.0", "0.14.0", "pending")
    assert mgr._history[0]["rollback"] is False


# ── Notify only: the one path that installs with nobody present ──

class _Cfg:
    """Stands in for the system config with one answer that matters."""

    def __init__(self, notify_only):
        self._notify_only = notify_only

    def get(self, section, key, default=None):
        if (section, key) == ("updates", "notify_only"):
            return self._notify_only
        return default


@pytest.mark.asyncio
async def test_notify_only_refuses_the_cloud_maintenance_window(tmp_path):
    """The setting says "tell me, don't install". The maintenance-window loop
    is the only thing anywhere that installs with nobody present, so it is the
    one the setting has to reach -- and until it did, the toggle said the
    system would not update itself while the cloud went ahead and did."""
    mgr = _bare_manager(tmp_path)

    async def _never(*_a, **_k):
        await asyncio.sleep(3600)
    mgr._maintenance_window_loop = _never

    policy = {
        "policy": "auto",
        "maintenance_window_start": "02:00",
        "maintenance_window_end": "03:00",
    }
    with patch("openavc.updater.platform.can_self_update", return_value=True), \
            patch("openavc.system_config.get_system_config", return_value=_Cfg(True)):
        await mgr.apply_update_policy(policy)
        assert mgr._maintenance_task is None, (
            "notify-only asked for notifications; this schedules an install"
        )

    # And the default (off) still schedules, so the fix costs nobody their
    # cloud-managed maintenance window.
    with patch("openavc.updater.platform.can_self_update", return_value=True), \
            patch("openavc.system_config.get_system_config", return_value=_Cfg(False)):
        await mgr.apply_update_policy(policy)
        assert mgr._maintenance_task is not None
        await mgr.apply_update_policy({"policy": "manual"})


@pytest.mark.asyncio
async def test_notify_only_leaves_a_deliberate_install_alone(tmp_path):
    """"Without installing one on its own" is the whole of it: an update
    somebody presses -- the Updates view here, or the cloud portal's update
    command -- is a person deciding, and still installs.

    Asserted at the first irreversible step rather than through the whole
    flow: reaching the pre-update backup is proof it was not refused.
    """
    mgr = _bare_manager(tmp_path)
    mgr._checker.last_result = MagicMock(version="9.9.9")
    mgr.get_staged_update = lambda: None

    reached = []

    def _backup(*_a, **_k):
        reached.append("backup")
        raise RuntimeError("stop here")

    with patch("openavc.updater.platform.can_self_update", return_value=True), \
            patch("openavc.updater.backup.create_backup", _backup), \
            patch("openavc.system_config.get_system_config", return_value=_Cfg(True)):
        result = await mgr.apply_update()

    assert reached == ["backup"], (
        "notify-only stopped an update a person asked for"
    )
    assert result.get("success") is False  # it stopped at the stub, not before it


def test_the_settings_this_system_stores_are_all_read():
    """Every `updates.*` default has a reader in the server. Two did not: one
    lied harmlessly (the pre-update backup is unconditional) and one lied in
    the dangerous direction. A setting nobody reads is a promise to the person
    who set it that nothing keeps."""
    from pathlib import Path

    from openavc.system_config import DEFAULTS

    # Every module EXCEPT the one that declares them -- a default naming
    # itself is not a reader, and that is exactly how these two survived.
    source = ""
    for path in sorted((Path(__file__).resolve().parents[1] / "openavc").rglob("*.py")):
        if path.name == "system_config.py":
            continue
        source += path.read_text(encoding="utf-8")
    for key in DEFAULTS["updates"]:
        assert f'"{key}"' in source, (
            f"updates.{key} is stored, shipped and shown in Settings, and "
            "nothing reads it"
        )


@pytest.mark.parametrize("name, write", [
    ("update-history.json", lambda mgr: mgr._save_history()),
    ("staged-update.json", lambda mgr: mgr.stage_update("9.9.9", "https://example.com/u.tar.gz")),
    ("apply-update.json", lambda mgr: mgr._apply_linux(Path("/u.tar.gz"), "9.9.9")),
])
def test_a_record_the_disk_refuses_part_way_keeps_the_one_before(tmp_path, monkeypatch, name, write):
    """Written straight over the old one, a record cut off is half a file."""
    import contextlib
    import os

    mgr = _bare_manager(tmp_path)
    mgr._run_record = MagicMock()
    mgr._run_record.refusal.return_value = ""
    record = mgr._data_dir / name
    record.write_text("the one before", encoding="utf-8")

    def refused(_fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", refused)
    with contextlib.suppress(OSError):
        write(mgr)

    assert record.read_text(encoding="utf-8") == "the one before"
