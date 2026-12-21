"""THE answer to which release a rollback restores: ``rollback_target``.

A rollback goes back to an earlier release than the one it leaves, put in
order by the version rule (``utils/version_rule.py``: a release candidate
before its release, ``0.40.0-rc2`` and ``0.40.0rc2`` one version). On Windows
it runs a cached installer, ``OpenAVC-Setup-<version>.exe`` in the data
folder's ``update-cache``: the installer for the release the pending update
came from when it is kept, else the newest earlier one. Elsewhere it restores
the copy of the earlier installation an update keeps beside this one, which
the root helper swaps back in, and a kept copy is one only when that helper
will take it (``helper_accepts``: its own test, made the same way), so a
rollback is never offered, nor started, that the helper would refuse.

Never the running release's own installer, and never a later one: that is
the release a rollback just left, or one downloaded and never applied, and
going forward is an update. A kept copy of the running version (a reinstall
over itself, or a build that shares the release's number) is a separate
installation and is still offered. The release the pending update came from is the one exception: the
automatic rollback after a failed start passes it from the pending-update
marker, and a downgrade the cloud sent came from a later release, which a
failed start goes back up to. A version that does not read cannot be put in
order and holds nothing back: when the release left does not read, every
other installer qualifies, and a kept copy whose version does not read is
offered with the version "".

Asked by ``updater/rollback.py`` for every reader: the Updates card
(``rollback_target_version``), whether Rollback is offered
(``can_rollback``), the Rollback a person starts and the automatic one on
Windows (``perform_rollback``), the automatic rollback's check before it
puts any project back (``refuse_with_nothing_to_go_back_to``), and the
Windows cache trim (``prune_installer_cache``). Reads only the paths it is
given, and runs a kept copy's interpreter to see that it runs: which
platform, and where its copies are kept, are the caller's.
"""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from openavc.utils.spawn import CREATE_NO_WINDOW
from openavc.utils.version_rule import Version, read_version

log = logging.getLogger(__name__)

INSTALLER_PREFIX = "OpenAVC-Setup-"

#: How long a kept copy's interpreter may take to run before it counts as one
#: that cannot.
INTERPRETER_TIMEOUT_SECONDS = 10

#: The program that checks a macOS bundle's signature, as the launchd wrapper
#: runs it, and how long a check may take before the seal counts as broken.
CODESIGN = Path("/usr/bin/codesign")
CODESIGN_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class RollbackTarget:
    """What a rollback restores. ``path`` is the cached installer it runs
    (Windows) or the copy of the earlier installation kept beside this one
    (Linux, macOS); ``version`` is the release it is, as the installer's name
    or the copy's pyproject spells it, "" when the copy does not say."""

    path: Path
    version: str


def rollback_target(
    platform: str, kept: Path | None, from_version: str | None = None, *, leaving: str,
) -> RollbackTarget | None:
    """The release a rollback leaving ``leaving`` restores; None when there is none.

    ``kept`` is where ``platform`` keeps what a rollback can restore: the
    installer cache on Windows, else the kept copy of the earlier
    installation (None when there is no place to look). ``from_version`` is
    the release the pending update came from, when one is.
    """
    came_from = read_version(from_version) if from_version else None
    left = read_version(leaving)
    if platform == "win32":
        return _installer_target(kept, came_from, left)
    return _kept_copy_target(platform, kept, came_from, left)


def _installer_target(
    cache: Path | None, came_from: Version | None, left: Version | None,
) -> RollbackTarget | None:
    if cache is None:
        return None
    candidates = [
        inst for inst in cached_installers(cache)
        if _may_restore(installer_version(inst), came_from, left)
    ]
    named = [inst for inst in candidates if is_installer_of(inst, came_from)]
    chosen = (named or candidates)[-1:]
    if not chosen:
        return None
    return RollbackTarget(chosen[0], chosen[0].stem.removeprefix(INSTALLER_PREFIX))


def _kept_copy_target(
    platform: str, kept: Path | None, came_from: Version | None, left: Version | None,
) -> RollbackTarget | None:
    if kept is None or not helper_accepts(platform, kept):
        return None
    version = version_from_pyproject(_kept_pyproject(platform, kept))
    found = read_version(version)
    if found != left and not _may_restore(found, came_from, left):
        return None
    return RollbackTarget(kept, version)


def helper_accepts(platform: str, kept: Path) -> bool:
    """Whether the program that puts ``kept`` back will take it, by its own
    test: on macOS the launchd wrapper's (openavc-macos-run.sh
    ``is_app_valid`` and ``is_seal_broken``), the bundle's server program can
    run and its seal holds (``seal_broken``); elsewhere the
    root helper's (update-helper.sh ``is_app_dir_valid``), the copy holds its
    pyproject.toml, its package under either name (``openavc/``, or
    ``server/`` from before the rename) and a venv interpreter that runs. A
    copy an update left half made, or whose interpreter an operating system
    upgrade took away, is refused there and so is no rollback here."""
    if not kept.is_dir():
        return False
    if platform == "darwin":
        server = kept / "Contents" / "Resources" / "server" / "openavc-server"
        return os.access(server, os.X_OK) and not seal_broken(kept)
    python = kept / "venv" / "bin" / "python3"
    return (
        (kept / "pyproject.toml").is_file()
        and ((kept / "openavc").is_dir() or (kept / "server").is_dir())
        and python.is_file()
        and interpreter_runs(python)
    )


def seal_broken(bundle: Path) -> bool:
    """Whether macOS bundle ``bundle`` is signed and its seal no longer
    verifies (a file added or changed after it was signed), as the launchd
    wrapper judges it (``is_seal_broken``). macOS stops such a bundle as
    damaged the first time it runs, and the server stays down until somebody
    at the Mac answers. One that is not signed has no seal to break, and with
    no codesign nothing is checked."""
    if not os.access(CODESIGN, os.X_OK):
        return False
    if _codesign("--display", bundle) != 0:
        return False
    return _codesign("--verify", "--deep", "--strict", bundle) != 0


def _codesign(*args: str | Path) -> int:
    try:
        return subprocess.run(
            [str(CODESIGN), *map(str, args)], capture_output=True, timeout=CODESIGN_TIMEOUT_SECONDS,
            creationflags=CREATE_NO_WINDOW,
        ).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 1


def interpreter_runs(python: Path) -> bool:
    """Whether ``python -c 'import sys'`` exits 0, as the helper runs it."""
    try:
        done = subprocess.run(
            [str(python), "-c", "import sys"],
            capture_output=True, timeout=INTERPRETER_TIMEOUT_SECONDS,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _may_restore(version: Version | None, came_from: Version | None, left: Version | None) -> bool:
    """Whether a rollback leaving ``left`` may restore ``version``: an earlier
    release, or the one the pending update came from. Either not reading
    holds nothing back."""
    if version is None or left is None:
        return True
    if version == left:
        return False
    return version == came_from or version < left


def _kept_pyproject(platform: str, kept: Path) -> Path:
    """The pyproject.toml that names the kept copy's version. The macOS
    bundle carries the frozen payload under Contents/Resources/server/_internal/."""
    if platform == "darwin":
        return kept / "Contents" / "Resources" / "server" / "_internal" / "pyproject.toml"
    return kept / "pyproject.toml"


def cached_installers(cache_dir: Path) -> list[Path]:
    """The installers in the cache whose names carry a version, oldest first
    by the version rule (a release candidate before its release). A file
    whose name carries no version is not one of ours and is not listed."""
    readable = (
        inst for inst in cache_dir.glob(f"{INSTALLER_PREFIX}*.exe")
        if installer_version(inst) is not None
    )
    return sorted(readable, key=installer_version)


def installer_version(installer: Path) -> Version | None:
    """The version an ``OpenAVC-Setup-<version>.exe`` file name carries, by
    the version rule; None when it carries none.

    Compare these rather than file names: ``0.10.3-rc.1``, ``0.10.3-rc1`` and
    ``0.10.3rc1`` name one release, and a release candidate is older than
    its release.
    """
    return read_version(installer.stem.removeprefix(INSTALLER_PREFIX))


def is_installer_of(installer: Path, version: Version | None) -> bool:
    """Whether ``installer`` is ``version``'s, in either spelling
    (``0.41.0-rc1`` and ``0.41.0rc1`` are one release). A version that does
    not read names no installer."""
    return version is not None and installer_version(installer) == version


def version_from_pyproject(pyproject: Path) -> str:
    """The ``project.version`` recorded in a bundled pyproject.toml, or "".

    Both the Linux and the macOS copy of the earlier installation carry the
    pyproject that names its version. "" for a missing or unreadable file: a
    copy the helper takes (``helper_accepts``; on Linux it needs the file
    there, not readable) is still offered, its version left out.
    """
    if not pyproject.is_file():
        return ""
    try:
        import tomllib
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        return str(data.get("project", {}).get("version", "") or "")
    except (OSError, ValueError) as e:
        log.debug("Could not read rollback target version: %s", e)
        return ""
