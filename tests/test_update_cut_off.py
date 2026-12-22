"""An update cut off between its swap and its last step.

The release goes in with two renames, and on Linux its Python packages are
synced after them, which can take minutes. A power cut in there, or a start
the service manager ended for taking too long, leaves the new release in place
with its steps unfinished and the version it replaced beside it. The start
after that puts the version that was running back and counts a failed attempt.
Applying the update again as it stood replaced the kept copy with the new
release, so a sync that then failed left a system with no version that runs.

Each case builds what the cut leaves behind and runs the shipped script once.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_update_system import (
    _BASH_AVAILABLE,
    _BASH_PATH,
    HELPER_TIMEOUT,
    HELPER_SCRIPT,
    _as_bash_path,
    _build_bundle_tarball,
    _build_fake_bundle,
    _build_fake_install,
    _build_update_tarball,
    _fixup_instruction_paths,
    _read_bundle_version,
    _read_deferred,
    _read_version,
    _run_helper,
    _run_mac_wrapper,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(not _BASH_AVAILABLE, reason="bash not available")


def _stage(data_dir: Path, artifact: Path, **more) -> None:
    (data_dir / "apply-update.json").write_text(json.dumps({
        "artifact": str(artifact), "from_version": "1.0.0", "to_version": "2.0.0", **more,
    }))


@pytest.fixture
def cut(tmp_path):
    """A Linux install cut off in the sync: 2.0.0 live, 1.0.0 kept, the
    instruction and the mark still there."""
    data_dir = tmp_path / "data"
    app_dir = tmp_path / "app"
    data_dir.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_install(app_dir, "2.0.0")
    _build_fake_install(tmp_path / "app.previous", "1.0.0")
    (tmp_path / "app.unfinished").write_text("")
    _stage(data_dir, _build_update_tarball(tmp_path / "release", "2.0.0"))
    return data_dir, app_dir


def test_the_next_start_puts_back_the_version_that_was_running(cut):
    data_dir, app_dir = cut

    result = _run_helper(data_dir, app_dir)

    assert result.returncode == 0
    assert _read_version(app_dir) == "1.0.0"
    assert not (data_dir / "apply-update.json").exists()
    record = _read_deferred(data_dir)
    assert (record["to_version"], record["attempts"], record["final"]) == ("2.0.0", 1, False)
    assert record["reason"] == "it was cut off before it finished"
    left = {p.name for p in app_dir.parent.iterdir()}
    assert left == {"app", "data", "release"}


def test_the_start_after_that_tries_it_again_and_keeps_the_old_version(cut):
    data_dir, app_dir = cut
    _run_helper(data_dir, app_dir)

    _run_helper(data_dir, app_dir)

    assert _read_version(app_dir) == "2.0.0"
    assert _read_version(app_dir.parent / "app.previous") == "1.0.0"
    assert not (app_dir.parent / "app.unfinished").exists()
    assert not (data_dir / "apply-update.retry").exists()


def test_an_update_cut_off_every_time_is_given_up(cut):
    """A box it can never finish on runs the version it had, and says so."""
    data_dir, app_dir = cut
    instruction = json.loads((data_dir / "apply-update.json").read_text())
    _stage(data_dir, Path(instruction["artifact"]), attempts=2)

    _run_helper(data_dir, app_dir)

    assert _read_version(app_dir) == "1.0.0"
    assert _read_deferred(data_dir)["final"] is True
    _run_helper(data_dir, app_dir)
    assert _read_version(app_dir) == "1.0.0"


def test_a_mark_left_by_an_update_that_finished_undoes_nothing(cut):
    """Cut off after the instruction went, before the mark did."""
    data_dir, app_dir = cut
    (data_dir / "apply-update.json").unlink()

    _run_helper(data_dir, app_dir)

    assert _read_version(app_dir) == "2.0.0"
    assert _read_version(app_dir.parent / "app.previous") == "1.0.0"
    assert not (app_dir.parent / "app.unfinished").exists()


def test_an_update_cut_off_before_its_swap_is_applied(cut):
    """The mark is made before anything moves; with no kept copy, nothing did."""
    data_dir, app_dir = cut
    import shutil
    shutil.rmtree(app_dir)
    os.replace(app_dir.parent / "app.previous", app_dir)

    _run_helper(data_dir, app_dir)

    assert _read_version(app_dir) == "2.0.0"
    assert _read_version(app_dir.parent / "app.previous") == "1.0.0"


def test_a_rollback_asked_for_wins(cut):
    data_dir, app_dir = cut
    (data_dir / "apply-rollback").write_text("")

    _run_helper(data_dir, app_dir)

    assert _read_version(app_dir) == "1.0.0"
    assert not (app_dir.parent / "app.unfinished").exists()
    assert not (data_dir / "apply-update.retry").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the wrapper is macOS's")
def test_the_mac_wrapper_does_the_same(tmp_path):
    data_dir = tmp_path / "data"
    app = tmp_path / "OpenAVC.app"
    data_dir.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_bundle(app, "2.0.0")
    _build_fake_bundle(tmp_path / "OpenAVC.app.previous", "1.0.0")
    (tmp_path / "OpenAVC.app.unfinished").write_text("")
    _stage(data_dir, _build_bundle_tarball(tmp_path / "release", "2.0.0"))

    _run_mac_wrapper(data_dir, app)

    assert _read_bundle_version(app) == "1.0.0"
    assert _read_deferred(data_dir)["attempts"] == 1


def _run_with_a_sync_that_looks(tmp_path: Path, data_dir: Path, app_dir: Path) -> list[str]:
    """Run the helper with a stand-in ``sync`` that writes down the version
    running, and whether the release staged and the instruction are there."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "syncs"
    app, data = _as_bash_path(app_dir), _as_bash_path(data_dir)
    (bin_dir / "sync").write_text(
        "#!/bin/sh\n"
        f"live=$(sed -n \"s/.*'\\(.*\\)'.*/\\1/p\" '{app}/openavc/version.py')\n"
        f"[ -d '{app}.new' ] && staged=staged || staged=-\n"
        f"[ -f '{data}/apply-update.json' ] && asked=asked || asked=-\n"
        f"echo \"$live $staged $asked\" >> '{_as_bash_path(log)}'\n"
    )
    (bin_dir / "sync").chmod(0o755)
    _fixup_instruction_paths(data_dir)
    subprocess.run(
        [_BASH_PATH, "-c", f"PATH='{_as_bash_path(bin_dir)}':\"$PATH\" exec bash \"$0\" \"$@\"",
         _as_bash_path(HELPER_SCRIPT), data, app],
        capture_output=True, timeout=HELPER_TIMEOUT, check=True,
        env={**os.environ, "PYTHON": sys.executable},
    )
    return log.read_text().splitlines()


def test_the_release_is_on_disk_before_the_swap_and_the_sync_before_it_is_done(tmp_path):
    """A folder's files written and then renamed into place are still empty
    after a power cut until they are written out."""
    data_dir = tmp_path / "data"
    app_dir = tmp_path / "app"
    data_dir.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_install(app_dir, "1.0.0")
    _stage(data_dir, _build_update_tarball(tmp_path / "release", "2.0.0"))

    syncs = _run_with_a_sync_that_looks(tmp_path, data_dir, app_dir)

    assert syncs[0] == "1.0.0 staged asked"
    assert syncs[1:3] == ["2.0.0 - asked", "2.0.0 - -"]


def test_the_release_brings_its_helper_into_place_before_the_swap(tmp_path):
    """The start after a cut needs the helper at the path the unit runs, so
    it is in the staged release, not copied after the swap."""
    helper = HELPER_SCRIPT.read_text(encoding="utf-8")
    after_the_swap = helper.split('apply_update "$APP_DIR"', 1)[1].split("handle_rollback()", 1)[0]
    assert "installer/update-helper.sh" not in after_the_swap
    assert 'cp "$1/installer/$name" "$1/$name"' in helper


def test_the_service_gives_an_update_longer_than_systemds_own_limit():
    """systemd ends an ExecStartPre at 90 seconds unless the unit says more,
    and an update is applied in one."""
    unit = (REPO_ROOT / "installer" / "openavc.service").read_text(encoding="utf-8")
    assert "\nTimeoutStartSec=30min\n" in unit
