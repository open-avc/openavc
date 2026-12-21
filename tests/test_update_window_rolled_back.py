"""The maintenance window does not install again a release this system rolled back.

On the cloud's Auto policy, a release that installs but fails to start is
rolled back, and the system runs the version it left. The next night's check
finds the same release: installed again, it would restart the space and roll
back in the window every night until a newer release came out. The window
skips it; a newer release installs, and so does a person's Install.
"""

from __future__ import annotations

import asyncio
import json
from datetime import time as dt_time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from openavc.updater.checker import ReleaseInfo
from openavc.updater.manager import UpdateManager
from openavc.updater.platform import DeploymentType

pytestmark = pytest.mark.usefixtures("under_its_service")

RUNNING = "0.41.0"


def _release(version: str) -> ReleaseInfo:
    return ReleaseInfo(version=version, tag=f"v{version}", prerelease=False, changelog="", published_at="")


def _row(to_version: str, status: str, error: str = "") -> dict:
    return {"from_version": RUNNING, "to_version": to_version, "status": status, "error": error,
            "rollback": False, "timestamp": "2026-12-19T02:10:00+00:00"}


def _start(tmp_path: Path, history: list[dict]) -> UpdateManager:
    (tmp_path / "update-history.json").write_text(json.dumps(history), encoding="utf-8")
    with patch("openavc.updater.manager.__version__", RUNNING):
        mgr = UpdateManager(data_dir=tmp_path)
    mgr._deployment_type = DeploymentType.LINUX_PACKAGE
    return mgr


async def _one_night(mgr: UpdateManager, finds: ReleaseInfo) -> AsyncMock:
    """One night in the window, the check finding ``finds``; what was installed."""
    async def check(channel="stable"):
        mgr._checker._last_check_result = finds
        return finds
    mgr._checker.check = check
    install = AsyncMock()

    async def next_day(_seconds):
        raise asyncio.CancelledError

    with patch("openavc.updater.manager.__version__", RUNNING), \
         patch.object(mgr, "_in_window", return_value=True), \
         patch.object(mgr, "apply_checked_update", install), \
         patch("openavc.updater.manager.asyncio.sleep", next_day):
        await mgr._maintenance_window_loop(dt_time(2), dt_time(4), None)
    return install


REVERTED = _row("0.42.0", "rolled_back", "Update was reverted; running v0.41.0")


@pytest.mark.asyncio
async def test_the_window_does_not_install_a_release_this_system_rolled_back(tmp_path):
    mgr = _start(tmp_path, [REVERTED])

    install = await _one_night(mgr, _release("0.42.0"))

    install.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_window_installs_a_newer_release_than_the_one_rolled_back(tmp_path):
    mgr = _start(tmp_path, [REVERTED])

    install = await _one_night(mgr, _release("0.42.1"))

    install.assert_awaited_once_with("0.42.1")


@pytest.mark.asyncio
async def test_a_release_whose_last_try_here_was_not_rolled_back_installs(tmp_path):
    """An older rollback of it does not hold it back once a later try ended otherwise."""
    failed = _row("0.42.0", "failed", "Update stopped while downloading: OpenAVC restarted before it was applied")
    mgr = _start(tmp_path, [failed, REVERTED])

    install = await _one_night(mgr, _release("0.42.0"))

    install.assert_awaited_once_with("0.42.0")
