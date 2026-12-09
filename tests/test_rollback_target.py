"""Which release a rollback restores, asked of one rule.

``rollback.rollback_target`` names it for every reader: the Updates card and
whether Rollback is offered at all, the Rollback a person starts, the
automatic rollback after a failed start, and the trim of the Windows
installer cache once an update is confirmed. A rollback goes back to an
earlier release than the one it leaves: the release the update came from
when it is kept, else the newest earlier one (on Linux and macOS a kept copy
of the running version is offered too: it is a separate installation). A release the update came from
that is later than the one running (a downgrade the cloud sent) is the one
exception, so a failed start after it goes back up.

These run on every platform: each platform's branch is reached by patching
the platform the module reads.
"""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from openavc.updater import rollback
from openavc.updater.rollback import (
    can_rollback,
    perform_rollback,
    prune_installer_cache,
    rollback_target_version,
    write_pending_marker,
)
from openavc.updater.rollback_target import rollback_target
from openavc.utils.version_rule import read_version

pytestmark = pytest.mark.usefixtures("kept_installers_signed")

# (what it shows, installers cached, running, the release the update came
# from, the installer's version a rollback restores)
ROWS = [
    ("the release it came from", ["0.38.0", "0.39.0", "0.40.0"], "0.40.0", "0.38.0", "0.38.0"),
    ("the newest earlier one when none is named", ["0.9.0", "0.10.0", "0.11.0"], "0.11.0", None, "0.10.0"),
    ("a release candidate before its release", ["0.40.0-rc1", "0.40.0", "0.41.0"], "0.41.0", None, "0.40.0"),
    ("after a rollback, never the release it left", ["0.39.0", "0.40.0"], "0.39.0", None, None),
    ("never an installer that was not applied", ["0.39.0", "0.40.0", "0.42.0"], "0.40.0", None, "0.39.0"),
    ("the newest earlier one when the release it came from is gone",
     ["0.39.0", "0.40.0", "0.42.0"], "0.40.0", "0.38.0", "0.39.0"),
    ("back up after a downgrade the cloud sent", ["0.39.0", "0.40.0", "0.41.0"], "0.40.0", "0.41.0", "0.41.0"),
    ("never the release it leaves, in another spelling", ["0.41.0-rc1"], "0.41.0rc1", "0.40.0", None),
    ("the newest of them when the running version does not read",
     ["0.39.0", "0.40.0", "0.41.0"], "unknown", None, "0.41.0"),
]
IDS = [row[0] for row in ROWS]
UNNAMED = [row for row in ROWS if row[3] is None]


def _installer(version: str) -> str:
    return f"OpenAVC-Setup-{version}.exe"


def _cache(data_dir: Path, versions: list[str]) -> Path:
    cache = data_dir / "update-cache"
    cache.mkdir(parents=True, exist_ok=True)
    for version in versions:
        (cache / _installer(version)).write_bytes(version.encode())
    return cache


def _cached(data_dir: Path) -> list[str]:
    return sorted(p.name for p in (data_dir / "update-cache").iterdir())


def _on_windows(data_dir: Path, running: str) -> ExitStack:
    stack = ExitStack()
    stack.enter_context(patch("openavc.updater.rollback.sys.platform", "win32"))
    stack.enter_context(patch("openavc.version.__version__", running))
    stack.enter_context(patch(
        "openavc.system_config.get_system_config",
        return_value=SimpleNamespace(data_dir=data_dir),
    ))
    return stack


def _scheduled(run) -> str | None:
    """The installer a rollback hands the scheduler, or None."""
    scheduled: list[Path] = []

    def _schedule(installer: Path, label: str) -> bool:
        scheduled.append(installer)
        return True

    with patch.object(rollback, "_launch_installer_via_scheduler", _schedule):
        run()
    return scheduled[0].name if scheduled else None


# ── the rule ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("_what,cached,running,from_version,target", ROWS, ids=IDS)
def test_the_rule_names_one_installer(tmp_path, _what, cached, running, from_version, target):
    cache = _cache(tmp_path, cached)
    found = rollback_target("win32", cache, from_version, leaving=running)
    if target is None:
        assert found is None
    else:
        assert found is not None
        assert found.path.name == _installer(target)
        assert found.version == target


def test_no_cache_is_no_target(tmp_path):
    assert rollback_target("win32", tmp_path / "update-cache", None, leaving="0.40.0") is None


# ── every reader asks it ────────────────────────────────────────────────


@pytest.mark.parametrize("_what,cached,running,from_version,target", UNNAMED,
                         ids=[row[0] for row in UNNAMED])
def test_the_card_offers_what_a_rollback_installs(tmp_path, _what, cached, running, from_version, target):
    _cache(tmp_path, cached)
    with _on_windows(tmp_path, running):
        assert rollback_target_version(tmp_path) == (target or "")
        assert can_rollback(tmp_path) is (target is not None)


@pytest.mark.parametrize("_what,cached,running,from_version,target", UNNAMED,
                         ids=[row[0] for row in UNNAMED])
def test_a_rollback_a_person_starts_installs_what_the_card_offers(
    tmp_path, _what, cached, running, from_version, target,
):
    """The manual run is handed the card's version, as the update manager
    hands it ("unknown" when the card names none)."""
    _cache(tmp_path, cached)
    with _on_windows(tmp_path, running):
        offered = rollback_target_version(tmp_path) or "unknown"
        installed = _scheduled(lambda: perform_rollback(
            tmp_path, from_version=offered, to_version=running,
        ))
    assert installed == (_installer(target) if target else None)


@pytest.mark.parametrize("_what,cached,running,from_version,target", ROWS, ids=IDS)
def test_the_automatic_rollback_installs_the_rules_target(
    tmp_path, _what, cached, running, from_version, target,
):
    _cache(tmp_path, cached)
    write_pending_marker(tmp_path, from_version or "unknown", running)
    with _on_windows(tmp_path, running):
        installed = _scheduled(lambda: perform_rollback(tmp_path, automatic=True))
    assert installed == (_installer(target) if target else None)


@pytest.mark.parametrize("_what,cached,running,from_version,target", ROWS, ids=IDS)
def test_the_trim_keeps_the_running_installer_and_the_rules_target(
    tmp_path, _what, cached, running, from_version, target,
):
    _cache(tmp_path, cached)
    with _on_windows(tmp_path, running):
        prune_installer_cache(tmp_path, from_version or "unknown")
    running_own = [v for v in cached if read_version(v) == read_version(running)]
    kept = {*running_own, *([target] if target else [])}
    assert _cached(tmp_path) == sorted(_installer(v) for v in kept)


def test_after_the_trim_the_card_offers_the_release_the_update_came_from(tmp_path):
    _cache(tmp_path, ["0.38.0", "0.39.0", "0.40.0"])
    with _on_windows(tmp_path, "0.40.0"):
        prune_installer_cache(tmp_path, "0.38.0")
        assert rollback_target_version(tmp_path) == "0.38.0"


def test_after_a_rollback_rollback_is_not_offered_again_to_the_release_it_left(tmp_path):
    """Rolled back by hand from 0.40.0 to 0.39.0: the cache still holds
    0.40.0's installer, and Rollback offering it would install the release
    just left. With no earlier installer kept, there is nothing to roll back to."""
    _cache(tmp_path, ["0.39.0", "0.40.0"])
    with _on_windows(tmp_path, "0.39.0"):
        assert can_rollback(tmp_path) is False
        assert rollback_target_version(tmp_path) == ""
        assert _scheduled(lambda: perform_rollback(
            tmp_path, from_version="unknown", to_version="0.39.0",
        )) is None


def test_after_a_downgrade_the_cloud_sent_is_confirmed_rollback_offers_no_later_release(tmp_path):
    """The cloud moved 0.41.0 back to 0.40.0. The trim keeps 0.41.0's
    installer, the one a failed start would have gone back to, and Rollback
    never offers it: going forward again is an update."""
    _cache(tmp_path, ["0.39.0", "0.40.0", "0.41.0"])
    with _on_windows(tmp_path, "0.40.0"):
        prune_installer_cache(tmp_path, "0.41.0")
        assert _cached(tmp_path) == [_installer("0.40.0"), _installer("0.41.0")]
        assert can_rollback(tmp_path) is False


# ── Linux and macOS: the copy kept beside the installation ──────────────

PYPROJECT = '[project]\nname = "openavc"\nversion = "{}"\n'
NO_VERSION = '[project]\nname = "openavc"\n'


def _linux_previous(tmp_path: Path, version: str | None) -> Path:
    """A kept copy the root helper takes (its pyproject, its package and its
    venv interpreter; whether that runs is ``_on``'s to answer), saying
    ``version``, or saying none."""
    app_dir = tmp_path / "openavc"
    app_dir.mkdir()
    previous = tmp_path / "openavc.previous"
    (previous / "openavc").mkdir(parents=True)
    (previous / "venv" / "bin").mkdir(parents=True)
    (previous / "venv" / "bin" / "python3").write_text("", encoding="utf-8")
    text = NO_VERSION if version is None else PYPROJECT.format(version)
    (previous / "pyproject.toml").write_text(text, encoding="utf-8")
    return app_dir


def _macos_previous(tmp_path: Path, version: str) -> Path:
    """A kept bundle the launchd wrapper takes (its server program can run)."""
    app_dir = tmp_path / "OpenAVC.app" / "Contents" / "Resources" / "server" / "_internal"
    app_dir.mkdir(parents=True)
    kept = tmp_path / "OpenAVC.app.previous" / "Contents" / "Resources" / "server" / "_internal"
    kept.mkdir(parents=True)
    (kept / "pyproject.toml").write_text(PYPROJECT.format(version), encoding="utf-8")
    server = kept.parent / "openavc-server"
    server.write_text("", encoding="utf-8")
    server.chmod(0o755)
    return app_dir


def _on(platform: str, running: str) -> ExitStack:
    """On ``platform``, running ``running``, where a kept copy's interpreter
    runs (tests/test_rollback_judges_as_the_helper_does.py runs the real
    one against the helper's own test)."""
    stack = ExitStack()
    stack.enter_context(patch("openavc.updater.rollback.sys.platform", platform))
    stack.enter_context(patch("openavc.version.__version__", running))
    stack.enter_context(patch("openavc.updater.rollback_target.interpreter_runs", return_value=True))
    return stack


def test_linux_offers_the_earlier_copy_kept_beside_it(tmp_path):
    app_dir = _linux_previous(tmp_path, "0.39.0")
    with _on("linux", "0.40.0"):
        assert can_rollback(app_dir) is True
        assert rollback_target_version(app_dir) == "0.39.0"


def test_linux_never_offers_a_later_copy(tmp_path):
    """The copy a downgrade the cloud sent kept is the release it moved off."""
    app_dir = _linux_previous(tmp_path, "0.41.0")
    with _on("linux", "0.40.0"):
        assert can_rollback(app_dir) is False
        assert rollback_target_version(app_dir) == ""


def test_linux_offers_a_copy_of_the_running_version(tmp_path):
    """A reinstall over itself, or a build that shares the release's number,
    keeps a separate installation; rolling back to it is still offered."""
    app_dir = _linux_previous(tmp_path, "0.40.0")
    with _on("linux", "0.40.0"):
        assert can_rollback(app_dir) is True
        assert rollback_target_version(app_dir) == "0.40.0"


def test_linux_offers_a_copy_whose_version_cannot_be_read(tmp_path):
    """A copy the helper takes that does not say its version is still
    offered; the card leaves the version out."""
    app_dir = _linux_previous(tmp_path, None)
    with _on("linux", "0.40.0"):
        assert can_rollback(app_dir) is True
        assert rollback_target_version(app_dir) == ""


def test_linux_with_no_copy_offers_nothing(tmp_path):
    app_dir = tmp_path / "openavc"
    app_dir.mkdir()
    with _on("linux", "0.40.0"):
        assert can_rollback(app_dir) is False


def test_macos_never_offers_a_later_bundle(tmp_path):
    app_dir = _macos_previous(tmp_path, "0.41.0")
    with _on("darwin", "0.40.0"):
        assert can_rollback(app_dir) is False
        assert rollback_target_version(app_dir) == ""


def test_macos_offers_the_earlier_bundle(tmp_path):
    app_dir = _macos_previous(tmp_path, "0.39.0")
    with _on("darwin", "0.40.0"):
        assert can_rollback(app_dir) is True
        assert rollback_target_version(app_dir) == "0.39.0"
