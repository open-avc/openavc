"""
OpenAVC Project Library — saved project file management.

All saved projects live in saved_projects/<id>/project.avc with optional
scripts/, assets/, themes/ and ui/ (custom controls) trees beside it.
Starter projects are seeded from openavc/templates/ on first run.
No distinction between bundled and user projects — all are equal.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import secrets
import shutil
import tempfile
import zipfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from openavc import config
from openavc.core import asset_tree, project_unit, theme_tree, whole_project
from openavc.core.custom_ui import extract_from_zip
from openavc.core import bundled_plugins, import_left_out, login_bundle, plugin_outcome, project_drivers, project_identity, project_update
from openavc.core.bundled_plugins import Brought
from openavc.core.device_logins import (
    FoundView,
    StoreView,
    device_logins,
    held_as_saved,
    in_project,
    move_logins,
    saved_logins_of,
)
from openavc.core.project_replace import PreparedProject, replace_files
from openavc.core.project_update import MigrationNotes
from openavc.core.sent_project import migrated_sent_project
from openavc.core.project_loader import (
    ISCConfig,
    ProjectConfig,
    ProjectMeta,
    UIConfig,
    UIPage,
    UISettings,
)
from openavc.system_config import (
    DRIVER_REPO_DIR as _DRIVER_REPO_DIR,
    PLUGIN_REPO_DIR as _PLUGIN_REPO_DIR,
    SEED_TEMPLATES_DIR,
)
from openavc.utils.backup_zip import new_zip, write_zip
from openavc.utils.fileio import atomic_write_text as _atomic_write_text
from openavc.utils.fileio import flush_tree, private_dir
from openavc.utils.logger import get_logger
from openavc.utils.paths import files_below, plain_file_in, sanitize_id
from openavc.utils.tree_removal import clear_deleted, clear_tree, delete_whole
from openavc.drivers.command_files import describe_size
from openavc.drivers.registry import is_driver_registered

log = get_logger(__name__)

_SEED_DIR = SEED_TEMPLATES_DIR
# A project file on its own (.avc, .json): the size a project save takes.
_MAX_IMPORT_SIZE = 10 * 1024 * 1024
# A bundle: what it unpacks to may be no more than a whole project can be
# (core/whole_project.MOST_BYTES, the platform's own limits added up), and the
# file itself no larger. zipfile gives no more of a member than the archive
# declares for it, so the declared sizes bound what an import writes.
_MAX_DECOMPRESSED_SIZE = whole_project.MOST_BYTES
_MAX_ZIP_MEMBERS = 10_000
# Free space an import leaves on the disk.
_FREE_SPACE_MARGIN = 64 * 1024 * 1024


class UnusableImport(ValueError):
    """A file that cannot be imported whatever project is in it: not an
    archive, no project inside, more than a project can be. Its text says
    which, for the person importing it."""


class NoRoomForImport(ValueError):
    """The disk has no room for what a bundle unpacks to, said before any of
    it is written. Its own type: the file is fine, the disk is full."""

    def __init__(self, needed: int, free: int) -> None:
        super().__init__(
            f"The OpenAVC server doesn't have room for this project: it needs "
            f"{describe_size(needed)} and {describe_size(free)} is free. "
            f"Free up disk space and import again."
        )
        self.needed = needed
        self.free = free


class ProjectExistsError(ValueError):
    """The library already holds a project under this id.

    Its own type, and not a bare ``ValueError``, because it is the one import
    failure that is not a bad file: the bundle is fine and the machine simply
    has that room already. A caller that cannot tell the two apart has to
    answer both the same way, which is how importing a room onto a machine
    that already had it came back as *"Invalid project file"* -- sending
    somebody to inspect a file with nothing wrong with it.
    """

    def __init__(self, project_id: str) -> None:
        super().__init__(f"Project '{project_id}' already exists in library")
        self.project_id = project_id


# --- Helpers ---


def _check_zip_safety(zf: zipfile.ZipFile) -> None:
    """Reject archives whose member count or total uncompressed size is more
    than a whole project can be (a zip bomb among them). Uses the
    central-directory declared sizes, which bound what zipfile reads."""
    infos = zf.infolist()
    if len(infos) > _MAX_ZIP_MEMBERS:
        raise UnusableImport(f"It holds more files than a project can (at most {_MAX_ZIP_MEMBERS}).")
    prefix = _assets_prefix(zf)
    total = sum(info.file_size for info in infos)
    media = sum(info.file_size for info in infos if info.filename.startswith(prefix))
    refusal = _size_refusal(total, media)
    if refusal:
        raise UnusableImport(refusal)


def _size_refusal(total: int, media: int) -> str | None:
    """Why a bundle that unpacks to ``total`` bytes, ``media`` of them its
    images and sound, is more than a project can be; None when it is not."""
    if total > _MAX_DECOMPRESSED_SIZE:
        return _larger_than_a_project(total)
    if media > asset_tree.MAX_TOTAL_SIZE:
        return (
            f"This file holds more images and sound than a project can: {describe_size(media)}, "
            f"and a project holds at most {describe_size(asset_tree.MAX_TOTAL_SIZE)}."
        )
    if total - media > whole_project.REST_BYTES:
        return (
            f"This file holds more than a project's scripts, custom controls, themes, drivers and plugins "
            f"can come to: {describe_size(total - media)}, and they come to at most "
            f"{describe_size(whole_project.REST_BYTES)}."
        )
    return None


def _assets_prefix(zf: zipfile.ZipFile) -> str:
    """Where the images and sound an import copies in blocks sit in the zip:
    the assets/ beside the project file it takes (``import_left_out``)."""
    member = import_left_out.project_member(zf.namelist())
    folder = import_left_out.folder_of(member) if member else ""
    return f"{folder}{project_unit.ASSETS_DIR}/"


def _larger_than_a_project(size: int) -> str:
    return (
        f"This file is larger than a project can be: it holds {describe_size(size)}, "
        f"and a project holds at most {describe_size(_MAX_DECOMPRESSED_SIZE)}."
    )


def _check_room(zf: zipfile.ZipFile, folder: Path) -> None:
    """Refuse, before anything is written, a bundle whose files the disk
    holding ``folder`` has no room for (``NoRoomForImport``)."""
    needed = sum(info.file_size for info in zf.infolist())
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if needed + _FREE_SPACE_MARGIN > free:
        raise NoRoomForImport(needed, free)


def _copy_tree(src: Path, dest: Path) -> None:
    """Copy one of a project's file trees to a destination, preserving subdirs.

    No-op when the source doesn't exist. Used so saving, duplicating, and
    opening library projects carry uploaded images/backgrounds (``assets/``)
    and hand-written custom controls (``ui/``) along, instead of leaving dead
    asset:// references or a control that renders nothing. A link is not
    followed: the copy holds what is in the tree, the same files an export
    carries, and nothing a link points to elsewhere.
    """
    for f in files_below(src):
        target = dest / f.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)


def copy_project_trees(source_dir: Path, dest_dir: Path) -> None:
    """A saved project's file trees (``project_unit.FILE_TREES``) copied from
    ``source_dir`` into ``dest_dir``, each into its own folder there: what a
    library copy brings beside its project file when it is opened
    (``prepare_open``). A tree the copy has none of is left out."""
    for tree in project_unit.FILE_TREES:
        if tree == project_unit.THEMES_DIR:
            theme_tree.copy_tree(source_dir / tree, dest_dir / tree)
        else:
            _copy_tree(source_dir / tree, dest_dir / tree)


def _lib_dir() -> Path:
    """Get the saved projects directory, creating it if needed."""
    d = config.SAVED_PROJECTS_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_avc(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_scripts_dir(scripts_dir: Path) -> dict[str, str]:
    """Read all .py files from a scripts directory (``whole_project.read_scripts``)."""
    return whole_project.read_scripts(scripts_dir)


# --- Device logins ---
#
# A library copy keeps no login in its file: each is filed under the copy's
# library id in this system's login file (core/device_logins), with the marker
# left in the copy. Saving the running project to the library files the
# running project's logins under the copy; opening a copy brings its logins
# back for every device the running project has none saved for.


def _file_library_logins(sid: str, data: dict[str, Any]) -> dict[str, Any]:
    """``data`` (a project about to be written as library copy ``sid``) with
    the running project's saved logins filed under ``sid``, and any login it
    still holds in the clear moved there too. On a failure the copy is
    written as it is, and opening it finds the running project's logins."""
    logins = device_logins()
    try:
        logins.file_library(sid, in_project(data))
    except Exception:
        log.exception("Could not file the saved device logins under library project '%s'", sid)
        return data
    return move_logins(data, logins, typed=False, library=sid)


@contextmanager
def _library_logins_filed(sid: str, data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """``data`` with the running project's saved logins filed under library
    copy ``sid`` (``_file_library_logins``). A write of the copy that then
    fails puts the login file back as it was (``DeviceLogins.take_back``), so
    a copy left as it was keeps the logins saved for it."""
    logins = device_logins()
    filed, change = logins.recorded(lambda: _file_library_logins(sid, data))
    try:
        yield filed
    except BaseException:
        try:
            logins.take_back(change)
        except Exception:  # the write's own failure is what the caller answers
            log.exception("Could not put back the saved device logins of library project '%s'", sid)
        raise


def _copy_logins_moved(avc: Path, sid: str, logins) -> tuple[bytes, dict[str, Any]] | None:
    """The library copy at ``avc`` as it is on disk and as it is with its
    logins moved under ``sid``; None when it holds none (or cannot be read)."""
    try:
        original = avc.read_bytes()
        raw = json.loads(original.decode("utf-8"))
    except (OSError, ValueError):
        log.warning("Could not read library project '%s' to move its device logins", sid)
        return None
    if not isinstance(raw, dict):
        return None
    moved = move_logins(raw, logins, typed=False, library=sid)
    return None if moved is raw else (original, moved)


def _move_copy_logins(sid: str) -> None:
    """Move the logins a just-imported library copy holds under its id."""
    try:
        result = _copy_logins_moved(_lib_dir() / sid / "project.avc", sid, device_logins())
        if result is not None:
            _atomic_write_text(
                _lib_dir() / sid / "project.avc",
                json.dumps(result[1], indent=4, ensure_ascii=False),
            )
    except Exception:  # the next start tries again
        log.exception("Could not move the device logins of imported library project '%s'", sid)


def _library_login(sid: str) -> StoreView:
    """The saved logins library copy ``sid`` would get if it were opened
    here: the running project's first, then the copy's own (as
    ``device_logins.adopt_library`` and the rollback put-back give them)."""
    return StoreView(device_logins(), None, sid)


class NoLoginsToInclude(ValueError):
    """An export asked for device logins and the project has none saved here."""


def _sealed_logins(data: dict[str, Any], view, passphrase: str) -> bytes:
    """The bundle of ``data``'s saved logins sealed with ``passphrase``
    (``core.login_bundle``). Raises NoLoginsToInclude when there are none."""
    login_bundle.check_passphrase(passphrase)
    found = saved_logins_of(data, view)
    if not found:
        raise NoLoginsToInclude(
            "No logins are saved on this system for this project. Export it without them."
        )
    return login_bundle.seal(found, passphrase)


def has_saved_logins(data: dict[str, Any], view) -> bool:
    """Whether ``data`` marks a login that ``lookup`` has saved, so an export
    could include it."""
    try:
        return bool(saved_logins_of(data, view))
    except Exception:
        log.exception("Could not read the saved device logins")
        return False


def add_imported_logins(project_id: str, passphrase: str) -> int:
    """Open the sealed logins an import of library copy ``project_id`` brought
    and file them as that copy's own, for each device the copy has with the
    same driver and a setting it marks. Opening the copy then gives each
    device this system's login where it has one, and these for the rest.
    Returns how many devices got one.

    Raises FileNotFoundError when nothing is waiting for that copy (it was
    skipped, expired or the server restarted), login_bundle.WrongPassphrase
    when the passphrase does not open it."""
    sid = sanitize_id(project_id)
    raw = login_bundle.held(sid)
    if raw is None:
        raise FileNotFoundError(sid)
    found = login_bundle.open_bundle(raw, passphrase)
    data = _load_avc(_lib_dir() / sid / "project.avc")
    wanted = saved_logins_of(data, FoundView(found))
    logins = device_logins()
    if wanted:
        logins.store(wanted, library=sid, typed=False)
        logins.verify()
    login_bundle.release(sid)
    log.info("Added the sealed device logins of %d device(s) to library project '%s'", len(wanted), sid)
    return len(wanted)


def skip_imported_logins(project_id: str) -> None:
    """Forget the sealed logins an import of ``project_id`` brought."""
    login_bundle.release(sanitize_id(project_id))


def move_library_logins(logins=None) -> None:
    """Every library copy that still holds a login in the clear: its logins
    are filed under its library id and the copy keeps the marker. Run at
    start, once the drivers that say which settings are logins are loaded.

    Every copy this rewrites is backed up first, together, in one zip in the
    data folder's ``backups/``, readable by the server's account only (the
    folder too: ``updater/backup.py``); if that backup cannot be written, no
    copy is rewritten. The zip holds those logins in the clear, so it lasts
    only as long as the move: once every copy is rewritten it is deleted, and
    so is any an earlier move left (``_end_library_backups``). Copies are left
    in whatever format version they were saved in. The logins of a copy no
    longer in the library are deleted.
    """
    logins = logins if logins is not None else device_logins()
    lib = _lib_dir()
    present, pending = _library_copies_to_move(lib, logins)
    for gone in sorted(logins.libraries() - present):
        logins.drop_library(gone)
    backups = lib.parent / "backups"
    if not pending or _rewrite_library_copies(backups, pending):
        _end_library_backups(backups, logins, present)


#: A library copy whose logins move: its id, its file, the file as it is on
#: disk, and the copy with its logins moved.
_PendingCopy = tuple[str, Path, bytes, dict[str, Any]]


def _library_copies_to_move(lib: Path, logins) -> tuple[set[str], list[_PendingCopy]]:
    """The id of every library copy, and each copy that holds a login in the
    clear with its logins filed under its id (``_copy_logins_moved``)."""
    present: set[str] = set()
    pending: list[_PendingCopy] = []
    for avc in sorted(lib.glob("*/project.avc")):
        sid = avc.parent.name
        if sid.startswith("."):
            continue
        present.add(sid)
        result = _copy_logins_moved(avc, sid, logins)
        if result is not None:
            pending.append((sid, avc, *result))
    return present, pending


def _rewrite_library_copies(backups: Path, pending: list[_PendingCopy]) -> bool:
    """Back ``pending`` up together in one owner-only zip in ``backups``,
    then rewrite each with its logins moved. True when every copy was
    rewritten; a backup that cannot be written rewrites none."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        backup = _write_private_zip(
            private_dir(backups),
            f"{_LIBRARY_BACKUP_PREFIX}{stamp}.zip",
            {f"{sid}/project.avc": original for sid, _, original, _ in pending},
        )
    except OSError:
        log.exception("Could not back up the library, so its device logins stay in its copies for now")
        return False
    rewritten = 0
    for sid, avc, _, moved in pending:
        try:
            _atomic_write_text(avc, json.dumps(moved, indent=4, ensure_ascii=False))
            rewritten += 1
        except OSError:
            log.exception("Could not rewrite library project '%s' without its device logins", sid)
    if rewritten < len(pending):
        log.info("Moved the device logins out of %d of %d library project(s); the copies as they were "
                 "stay in %s until every one is rewritten", rewritten, len(pending), backup)
        return False
    log.info("Moved the device logins out of %d library project(s)", len(pending))
    return True


#: The name of the zip a move of the library's logins backs the copies up in.
_LIBRARY_BACKUP_PREFIX = "library-before-moving-device-logins-"


def _end_library_backups(backups: Path, logins, present: set[str]) -> None:
    """Delete every zip a move of the library's logins left in ``backups``
    whose logins are all saved on this system. Each holds copies as they
    were, logins in the clear; once no copy is left to rewrite, each of those
    logins is in the login file or still in its copy, unless it is not the
    one saved for that copy (the move kept the saved one), and then the zip
    is kept (``held_as_saved``). A copy no longer in the library is not
    asked: its logins went with it. Every zip is kept while the login file is
    missing or will not open, when one may be the only place a moved login
    can still be read."""
    if not logins.path.exists() or logins.unreadable is not None:
        return
    for leftover in sorted(backups.glob(f"{_LIBRARY_BACKUP_PREFIX}*.zip")):
        if not _saved_here(leftover, logins, present):
            log.info("Kept %s: a library login in it is not the one saved on this system", leftover.name)
            continue
        try:
            leftover.unlink()
        except OSError:
            log.warning("Could not delete %s, which holds library logins in the clear", leftover)
            continue
        log.info("Deleted %s: the library logins it held are saved on this system", leftover.name)


def _saved_here(backup: Path, logins, present: set[str]) -> bool:
    """Whether every copy in a library zip that is still in the library
    holds only logins saved on this system for it. False for a zip that
    cannot be read, which is kept."""
    try:
        with zipfile.ZipFile(backup) as zf:
            for member in zf.namelist():
                sid, _, name = member.partition("/")
                if name != "project.avc" or sid not in present:
                    continue
                raw = json.loads(zf.read(member).decode("utf-8"))
                if isinstance(raw, dict) and not held_as_saved(raw, logins, library=sid):
                    return False
    except (OSError, ValueError, zipfile.BadZipFile):
        return False
    return True


def _write_private_zip(folder: Path, name: str, members: dict[str, bytes]) -> Path:
    """``members`` zipped into ``folder / name``, owner-only from the first
    byte and in place only once complete (``utils/backup_zip``)."""

    def fill(zf: zipfile.ZipFile) -> None:
        for member, content in members.items():
            zf.writestr(member, content)

    return write_zip(folder, name, fill)


def _project_meta(project_id: str, data: dict[str, Any],
                  scripts_dir: Path | None = None) -> dict[str, Any]:
    """Build a library listing entry from project data."""
    project = data.get("project", {})
    ui = data.get("ui", {})
    script_count = len(data.get("scripts", []))
    if scripts_dir and scripts_dir.exists():
        script_count = max(script_count, len(list(scripts_dir.glob("*.py"))))
    # Extract driver requirements
    driver_deps = data.get("driver_dependencies", [])
    required_drivers = [d.get("driver_id", "") for d in driver_deps if d.get("driver_id")]

    return {
        "id": project_id,
        "name": project.get("name", project_id),
        "description": project.get("description", ""),
        "device_count": len(data.get("devices", [])),
        "page_count": len(ui.get("pages", [])),
        "macro_count": len(data.get("macros", [])),
        "script_count": script_count,
        "required_drivers": required_drivers,
        "created": project.get("created", ""),
        "modified": project.get("modified", ""),
    }


# --- Startup Seeding ---


def _seed_zip_to_library(zip_path: Path, project_id: str, lib: Path) -> None:
    """Extract a .zip template into the library WITHOUT installing drivers.

    Only extracts project.avc and what sits beside it (its scripts, assets,
    custom controls and themes). The .zip file itself
    is preserved alongside the project so drivers can be installed later
    when the user opens the project.
    """
    project_dir = lib / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        _check_zip_safety(zf)
        # Extract and migrate the project file
        member = import_left_out.project_member(zf.namelist())
        if member is None:
            raise ValueError(f"No .avc file found in {zip_path.name}")

        data = migrated_sent_project(json.loads(zf.read(member).decode("utf-8")))
        # A starter template may ship scripts, images, a control or a theme.
        _extract_beside(zf, member, project_dir)

    # Copy the original .zip alongside the project so bundled drivers
    # can be installed when the user opens it
    shutil.copy2(zip_path, project_dir / "bundle.zip")
    flush_tree(project_dir)
    # Last, once the rest is on disk: a starter with a project.avc is never
    # seeded again, so a start cut short before this seeds it whole next time.
    _atomic_write_text(
        project_dir / "project.avc",
        json.dumps(data, indent=4, ensure_ascii=False),
    )


def _refresh_starter_bundles(lib: Path) -> None:
    """Re-copy a seeded starter's bundle.zip when the shipped one has changed.

    Seeding is one-shot behind the `.seeded` marker, so an upgraded box keeps
    the bundles its ORIGINAL version wrote. That went wrong across the
    `server` -> `openavc` package rename in 0.25.0: every box upgrading from
    0.24.x kept 0.24.x's bundles, whose drivers still `import server`, so
    opening any of the four built-in starters produced an orphaned device and
    a discovery-companion traceback — while the correct drivers sat unused in
    the installed package the whole time.

    Only `bundle.zip`, and only for ids this release actually ships a template
    for. The library's `project.avc` is never touched, so a starter the user
    has edited keeps their edits: the bundle supplies drivers, not content
    (`prepare_open` reads content from `project.avc` and calls
    `_install_bundled_from_library` for the drivers).
    """
    for zip_file in sorted(_SEED_DIR.glob("*.zip")):
        project_id = sanitize_id(zip_file.stem)
        dest = lib / project_id / "bundle.zip"
        if not dest.is_file():
            continue  # never seeded, or the user deleted it — not ours to add back
        try:
            if dest.read_bytes() == zip_file.read_bytes():
                continue
            if not project_drivers.refresh_starter(dest, zip_file, _DRIVER_REPO_DIR):
                continue  # the old bundle stays, so the next start tries again
            shutil.copy2(zip_file, dest)
            log.info("Refreshed bundled drivers for starter project: %s", project_id)
        except OSError as e:
            log.warning("Could not refresh starter bundle %s: %s", project_id, e)


def ensure_starter_projects() -> None:
    """Seed starter projects from openavc/templates/ on first run.

    Supports two formats:
    - .zip bundles (preferred): self-contained projects with drivers,
      plugins, scripts, and assets included. Uses the import path so
      bundled drivers are auto-installed to driver_repo/.
    - .avc files (legacy): plain project files. If a matching
      <stem>.scripts/ directory exists, scripts are copied too.

    The bundle refresh below runs on EVERY start, not just the first: seeding
    is one-shot, so without it an upgraded box serves its old version's
    starters forever.
    """
    lib = _lib_dir()
    marker = lib / ".seeded"

    if not _SEED_DIR.exists():
        return

    _refresh_starter_bundles(lib)

    if marker.exists():
        return

    # Seed .zip bundles (just extract project.avc, scripts, and assets
    # into the library — drivers are NOT installed here. They get
    # installed when the user actually opens the project, because the
    # prepare_open flow handles bundled driver installation.)
    for zip_file in sorted(_SEED_DIR.glob("*.zip")):
        project_id = sanitize_id(zip_file.stem)
        if (lib / project_id / "project.avc").exists():
            continue
        try:
            _seed_zip_to_library(zip_file, project_id, lib)
            log.info("Seeded starter project: %s", project_id)
        except Exception as e:
            log.warning("Failed to seed starter project %s: %s", project_id, e)

    # Seed plain .avc files (skip if a .zip with the same stem was already
    # seeded). Migrate + validate before writing, parity with the .zip path, so
    # a starter authored against an older schema lands already-migrated instead
    # of relying on a later open to fix it. The dir is only created once the
    # project validates, so a bad starter is retried on the next start.
    for avc_file in sorted(_SEED_DIR.glob("*.avc")):
        project_dir = lib / sanitize_id(avc_file.stem)
        if project_dir.exists():
            continue
        try:
            data = migrated_sent_project(json.loads(avc_file.read_text(encoding="utf-8")))
        except Exception as e:
            log.warning("Failed to seed starter project %s: %s", avc_file.stem, e)
            continue
        project_dir.mkdir()
        _atomic_write_text(
            project_dir / "project.avc",
            json.dumps(data, indent=4, ensure_ascii=False),
        )
        scripts_seed = _SEED_DIR / f"{avc_file.stem}.scripts"
        if scripts_seed.is_dir():
            dest_scripts = project_dir / "scripts"
            dest_scripts.mkdir(exist_ok=True)
            for py_file in scripts_seed.glob("*.py"):
                shutil.copy2(py_file, dest_scripts / py_file.name)
        flush_tree(project_dir)
        log.info("Seeded starter project: %s", avc_file.stem)

    marker.touch()
    log.info("Starter projects seeded")


# --- Public API ---


def list_projects() -> list[dict[str, Any]]:
    """List all saved projects."""
    projects: list[dict[str, Any]] = []
    lib = _lib_dir()

    for d in sorted(lib.iterdir()):
        # A dot-prefixed directory is a replace in flight, not a project;
        # sanitize_id never produces one.
        if not d.is_dir() or d.name.startswith("."):
            continue
        avc_path = d / "project.avc"
        if not avc_path.exists():
            continue
        try:
            data = _load_avc(avc_path)
            meta = _project_meta(d.name, data, d / "scripts")
            meta["has_saved_logins"] = has_saved_logins(data, _library_login(d.name))
            projects.append(meta)
        except (OSError, ValueError, KeyError):  # File read, JSON parse, or data shape errors
            projects.append({
                "id": d.name, "name": d.name, "description": "",
                "device_count": 0, "page_count": 0, "macro_count": 0,
                "script_count": 0, "created": "", "modified": "",
            })

    return projects


def get_project(project_id: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Get a saved project's data and scripts.

    Returns (project_config_dict, {filename: source_code}).
    Raises FileNotFoundError if not found.
    """
    sid = sanitize_id(project_id)
    avc_path = _lib_dir() / sid / "project.avc"
    if not avc_path.exists():
        raise FileNotFoundError(f"Project '{project_id}' not found in library")
    data = _load_avc(avc_path)
    scripts = _read_scripts_dir(_lib_dir() / sid / "scripts")
    return data, scripts


@contextmanager
def _new_copy(project_dir: Path) -> Iterator[None]:
    """Writing a new library copy into ``project_dir``: a write that fails
    part-way (a full disk) removes the folder, so the library never lists
    half a copy. Its saved logins go at the next start, with any other copy's
    that is no longer in the library (``move_library_logins``)."""
    try:
        yield
    except BaseException:
        clear_tree(project_dir)
        raise


def _write_project_tree(
    project_dir: Path,
    sid: str,
    project: ProjectConfig,
    scripts_dir: Path,
    name: str,
    description: str,
    assets_dir: Path | None,
    ui_dir: Path | None,
    themes_dir: Path | None,
    created: str,
) -> None:
    """Write one saved project (the .avc, its scripts, assets and ui/) into
    ``project_dir``, which need not exist yet."""
    project_dir.mkdir(parents=True, exist_ok=True)

    data = project.model_dump(mode="json")
    data["project"]["id"] = sid
    data["project"]["name"] = name
    data["project"]["description"] = description
    data["project"]["created"] = created
    data["project"]["modified"] = datetime.now().isoformat()

    # The running project's saved logins become this copy's, before the copy
    # is written with the markers that point at them; put back if it is not.
    with _library_logins_filed(sid, data) as data:
        _atomic_write_text(project_dir / "project.avc", json.dumps(data, indent=4, ensure_ascii=False))
        _copy_scripts(scripts_dir, project_dir / "scripts")
        # Carry uploaded assets so the saved project's image/background
        # references still resolve.
        if assets_dir is not None:
            _copy_tree(assets_dir, project_dir / "assets")
        # Same for hand-written custom controls: a saved project whose ui/
        # tree stayed behind opens with empty boxes where its controls were.
        if ui_dir is not None:
            _copy_tree(ui_dir, project_dir / "ui")
        if themes_dir is not None:
            theme_tree.copy_tree(themes_dir, project_dir / "themes")


def _copy_scripts(scripts_dir: Path, dest_scripts: Path) -> None:
    """The project's scripts, copied into a library copy's ``scripts/``."""
    if not scripts_dir.exists():
        return
    dest_scripts.mkdir(exist_ok=True)
    for f in scripts_dir.glob("*.py"):
        shutil.copy2(f, dest_scripts / f.name)


def save_to_library(
    project_id: str,
    project: ProjectConfig,
    scripts_dir: Path,
    name: str,
    description: str,
    assets_dir: Path | None = None,
    ui_dir: Path | None = None,
    themes_dir: Path | None = None,
) -> None:
    """Save the current project to the library."""
    sid = sanitize_id(project_id)
    project_dir = _lib_dir() / sid
    if project_dir.exists() and (project_dir / "project.avc").exists():
        raise ProjectExistsError(sid)

    with _new_copy(project_dir):
        _write_project_tree(
            project_dir, sid, project, scripts_dir, name, description,
            assets_dir, ui_dir, themes_dir, created=datetime.now().isoformat(),
        )
        flush_tree(project_dir)
    log.info(f"Saved project '{sid}' to library")


def replace_in_library(
    project_id: str,
    project: ProjectConfig,
    scripts_dir: Path,
    name: str,
    description: str,
    assets_dir: Path | None = None,
    ui_dir: Path | None = None,
    themes_dir: Path | None = None,
) -> None:
    """Replace a saved project with the running one, keeping its id.

    Saving a room you saved before is the ordinary use of Save As, and a
    library entry is a whole tree (scripts, assets, a ui/ directory) rather
    than one file: the new tree is built beside the old one and swapped in, so
    a failure part-way through leaves the saved copy exactly as it was rather
    than half-overwritten. ``created`` is carried over -- a room saved in
    January and saved again today was not created today.

    Raises FileNotFoundError if there is nothing there to replace.
    """
    sid = sanitize_id(project_id)
    project_dir = _lib_dir() / sid
    avc_path = project_dir / "project.avc"
    if not avc_path.exists():
        raise FileNotFoundError(f"Project '{sid}' not found in library")

    try:
        created = str(_load_avc(avc_path).get("project", {}).get("created") or "")
    except (OSError, ValueError, KeyError):
        created = ""
    if not created:
        created = datetime.now().isoformat()

    # Dot-prefixed, so list_projects skips them if anyone looks mid-swap;
    # sanitize_id can never produce a name starting with a dot.
    staging = _lib_dir() / f".{sid}.replacing"
    previous = _lib_dir() / f".{sid}.previous"
    clear_tree(staging)
    clear_tree(previous)

    with _new_copy(staging):
        _write_project_tree(
            staging, sid, project, scripts_dir, name, description,
            assets_dir, ui_dir, themes_dir, created=created,
        )
        flush_tree(staging)
    project_dir.rename(previous)
    try:
        staging.rename(project_dir)
    except OSError:
        _put_back_replaced(previous, project_dir)
        clear_tree(staging)
        raise
    clear_tree(previous)

    log.info(f"Replaced project '{sid}' in library")


def _put_back_replaced(previous: Path, project_dir: Path) -> None:
    """The saved copy a replace moved aside, put back in its place after the
    new copy could not be. When the system refuses that too, it stays where
    it is, never removed, and the next start puts it back
    (``clear_passing_folders``)."""
    try:
        previous.rename(project_dir)
    except OSError as error:
        log.error(
            "The saved copy of '%s' could not be put back after a failed replace (%s); "
            "it is kept and put back at the next start", project_dir.name, error,
        )


def delete_project(project_id: str) -> bool:
    """Delete a project from the library. Returns True if deleted, False
    when there is none. One the system refuses to delete raises with the copy
    whole (``utils/tree_removal.delete_whole``)."""
    sid = sanitize_id(project_id)
    project_dir = _lib_dir() / sid
    if not project_dir.exists():
        return False
    delete_whole(project_dir)
    login_bundle.release(sid)
    try:
        device_logins().drop_library(sid)
    except Exception:  # the next start deletes them instead
        log.exception("Could not delete the saved device logins of library project '%s'", sid)
    log.info(f"Deleted project '{sid}' from library")
    return True


def update_project_meta(project_id: str, name: str | None, description: str | None) -> None:
    """Update a saved project's name and/or description."""
    sid = sanitize_id(project_id)
    avc_path = _lib_dir() / sid / "project.avc"
    if not avc_path.exists():
        raise FileNotFoundError(f"Project '{project_id}' not found in library")

    data = _load_avc(avc_path)
    if name is not None:
        data["project"]["name"] = name
    if description is not None:
        data["project"]["description"] = description
    data["project"]["modified"] = datetime.now().isoformat()

    _atomic_write_text(avc_path, json.dumps(data, indent=4, ensure_ascii=False))
    log.info(f"Updated project '{sid}' metadata")


def duplicate_project(source_id: str, new_id: str, new_name: str) -> None:
    """Duplicate a saved project."""
    new_sid = sanitize_id(new_id)
    if (_lib_dir() / new_sid / "project.avc").exists():
        raise ProjectExistsError(new_sid)

    data, scripts = get_project(source_id)

    now = datetime.now().isoformat()
    data["project"]["id"] = new_sid
    data["project"]["name"] = new_name
    data["project"]["created"] = now
    data["project"]["modified"] = now
    data["project"]["uuid"] = project_identity.new_stamp()

    with _new_copy(_lib_dir() / new_sid):
        _write_duplicate(sanitize_id(source_id), new_sid, data, scripts)
        flush_tree(_lib_dir() / new_sid)

    log.info(f"Duplicated project '{source_id}' -> '{new_sid}'")


def _write_duplicate(source_sid: str, new_sid: str, data: dict[str, Any], scripts: dict[str, str]) -> None:
    """Write library copy ``source_sid``'s duplicate as ``new_sid``:
    ``data`` and ``scripts`` (``get_project``'s), its saved logins, and its
    uploaded assets, custom UI files and themes, so the duplicate's
    references resolve."""
    project_dir = _lib_dir() / new_sid
    project_dir.mkdir(parents=True, exist_ok=True)

    # The copy's saved logins go with it.
    try:
        device_logins().copy_library(source_sid, new_sid)
    except Exception:  # opening it then finds the running project's
        log.exception("Could not copy the saved device logins of library project '%s'", source_sid)

    _atomic_write_text(project_dir / "project.avc", json.dumps(data, indent=4, ensure_ascii=False))

    if scripts:
        dest_scripts = project_dir / "scripts"
        dest_scripts.mkdir(exist_ok=True)
        for fname, source_code in scripts.items():
            (dest_scripts / fname).write_text(source_code, encoding="utf-8")

    src_dir = _lib_dir() / source_sid
    _copy_tree(src_dir / "assets", project_dir / "assets")
    _copy_tree(src_dir / "ui", project_dir / "ui")
    theme_tree.copy_tree(src_dir / "themes", project_dir / "themes")


def create_blank_project(project_id: str, project_name: str) -> ProjectConfig:
    """Create a minimal empty project."""
    from openavc.core.project_migration import CURRENT_VERSION

    now = datetime.now().isoformat()
    return ProjectConfig(
        openavc_version=CURRENT_VERSION,
        project=ProjectMeta(
            id=project_id,
            name=project_name,
            description="",
            created=now,
            modified=now,
            uuid=project_identity.new_stamp(),
        ),
        devices=[],
        variables=[],
        macros=[],
        ui=UIConfig(
            settings=UISettings(),
            pages=[
                UIPage(id="main", name="Main", elements=[]),
            ],
        ),
        scripts=[],
        isc=ISCConfig(),
    )


def prepare_open(
    project_id: str,
    new_project_id: str,
    new_project_name: str,
    *,
    opened: Opened | None = None,
) -> PreparedProject:
    """A saved project prepared to replace the running one, named
    ``new_project_name`` (``core/project_replace``; the running system's
    door is ``Engine.replace_with``).

    Migrated and checked against this server's installed equipment before
    anything is written. If the project has a bundle.zip, its drivers are
    installed; the caller holds their ids (``bundled_driver_ids``), and
    awaits ``bring_library_plugins`` for its plugins before the project
    runs. It brings its scripts and file trees and no
    saved values, and its own saved logins fill in, once its files are in
    place, for each device this system has none saved for (this system's
    current login always wins). ``opened`` gets what its import into the
    library and this open's migration changed in it, and what each of its
    bundle's drivers and plugins came to. The library entry's record of
    what its import changed becomes the running project's once it runs.
    """
    data, scripts = get_project(project_id)
    sid = sanitize_id(project_id)
    folder = _lib_dir() / sid

    # Library copies keep whatever format they were saved with (open/duplicate
    # never rewrite them) — migrate before validating so an older saved project
    # opens cleanly instead of leaning on the current validators happening to
    # accept old shapes (parity with the _import_avc door).
    from openavc.core.project_migration import migrate_project
    migrated = MigrationNotes()
    data, _ = migrate_project(data, migrated)

    from openavc.core.installed_equipment import InstalledEquipment
    policy = InstalledEquipment.from_environment()
    policy.compose(ProjectConfig(**data), for_load=True)
    notes = MigrationNotes(project_update.held(folder).notes + migrated.notes)
    if opened is not None:
        opened.update_notes.notes += notes.notes

    # Install bundled drivers from the original zip if present (its plugins
    # are the door's: bring_library_plugins)
    _install_bundled_from_library(
        project_id, opened.installs if opened is not None else None, data.get("devices", [])
    )

    # Opened, it is a project of its own: two rooms opened from one copy
    # are two projects (core/project_identity).
    now = datetime.now().isoformat()
    data["project"]["id"] = new_project_id
    data["project"]["name"] = new_project_name
    data["project"]["created"] = now
    data["project"]["modified"] = now
    data["project"]["uuid"] = project_identity.new_stamp()
    project = policy.compose(ProjectConfig(**data), for_load=True)

    def fill(dest: Path) -> None:
        for fname, source in scripts.items():
            (dest / project_unit.SCRIPTS_DIR / fname).write_text(source, encoding="utf-8")
        copy_project_trees(folder, dest)

    def adopt_logins(_project_file: Path) -> None:
        try:
            device_logins().adopt_library(sid, in_project(project))
        except Exception:  # those devices then ask for their login
            log.exception("Could not bring in the saved device logins of library project '%s'", project_id)

    def opened_notes() -> None:
        project_update.clear(folder)
        log.info(f"Opened project '{project_id}' as '{new_project_name}'")

    return PreparedProject(
        project, notes, f"Before opening '{new_project_name}'",
        fill=fill, after_swap=adopt_logins, on_replaced=opened_notes,
    )


def open_from_library(
    project_id: str,
    project_path: Path,
    new_project_id: str,
    new_project_name: str,
    *,
    opened: Opened | None = None,
) -> ProjectConfig:
    """A saved project's files put in place of the project at
    ``project_path`` where no project is running (``prepare_open``, then the
    swap with nothing to reload: ``project_replace.replace_files``). Returns
    the project as written. Its bundle's plugins are not brought in: that
    waits on pip, so it is the running server's door's
    (``bring_library_plugins``)."""
    prepared = prepare_open(project_id, new_project_id, new_project_name, opened=opened)
    replace_files(prepared, project_path)
    return prepared.project


def _install_bundled_from_library(
    project_id: str, installs: BundleInstalls | None = None, devices: Sequence[dict] = ()
) -> BundleInstalls:
    """Install the drivers from a project's bundle.zip if it exists: what
    each came to, added to ``installs``, a driver left out named with the
    ``devices`` that use it. Its plugins come in after
    (``bring_library_plugins``)."""
    installs = installs if installs is not None else BundleInstalls()
    bundle_path = library_bundle(project_id)
    if bundle_path is None:
        return installs

    from openavc.core.installed_equipment import InstalledEquipmentError

    try:
        zf = zipfile.ZipFile(bundle_path, "r")
        _check_zip_safety(zf)
    except (zipfile.BadZipFile, ValueError, OSError) as e:
        log.warning("Could not read the bundle saved with '%s': %s", project_id, e)
        installs.warnings.append(
            f"The drivers and plugins saved with this project could not be installed: {e}"
        )
        return installs
    try:
        with zf:
            installs.add_drivers(_install_bundled_drivers(zf), devices)
    except InstalledEquipmentError:
        raise
    except Exception as e:
        log.warning("Failed to install bundled drivers for '%s': %s", project_id, e)
        installs.warnings.append(f"The drivers saved with this project could not be installed: {e}")
    return installs


def _write_bundle(
    target: Path | io.BytesIO,
    data: dict[str, Any], scripts: dict[str, str], project_dir: Path, sealed_logins: bytes | None = None,
) -> None:
    """Write the project bundle into ``target``: every file of the whole
    project (``core/whole_project``), the drivers and plugins it uses read
    from this library's repos, each copied from disk in blocks.

    One builder for both export doors -- the library's and the current
    project's. They used to be different code producing different things: the
    toolbar's wrote the project JSON on its own and nothing else, so the most
    obvious way to move a room to another machine was the one that left the
    custom controls, drivers and plugins behind.
    """
    found = whole_project.members(
        data, scripts, project_dir,
        driver_repo=_DRIVER_REPO_DIR, plugin_repo=_PLUGIN_REPO_DIR, sealed_logins=sealed_logins,
    )
    with new_zip(target) as zf:
        for member in found:
            member.write_into(zf)


def _bundle_bytes(
    data: dict[str, Any], scripts: dict[str, str], project_dir: Path, sealed_logins: bytes | None = None,
) -> bytes:
    """The project bundle in memory (``_write_bundle``)."""
    buf = io.BytesIO()
    _write_bundle(buf, data, scripts, project_dir, sealed_logins)
    return buf.getvalue()


def _bundle_file(
    folder: Path,
    data: dict[str, Any], scripts: dict[str, str], project_dir: Path, sealed_logins: bytes | None = None,
) -> Path:
    """The project bundle written to a new file in ``folder``, which the
    caller removes once it is sent; nothing is left of one that fails."""
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=folder, prefix="export-", suffix=".zip")
    os.close(fd)
    path = Path(name)
    try:
        _write_bundle(path, data, scripts, project_dir, sealed_logins)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def _library_export(project_id: str, logins_passphrase: str | None) -> tuple[dict, dict, Path, bytes | None, str]:
    """What a saved project's export holds: its project, scripts, folder,
    sealed logins (with ``logins_passphrase``) and the bundle's file name."""
    data, scripts = get_project(project_id)
    sid = sanitize_id(project_id)
    sealed = None
    if logins_passphrase is not None:
        sealed = _sealed_logins(data, _library_login(sid), logins_passphrase)
    return data, scripts, _lib_dir() / sid, sealed, f"{sid}.zip"


def _active_export(project_path: Path, logins_passphrase: str | None) -> tuple[dict, dict, Path, bytes | None, str]:
    """What the running project's export holds, read from disk."""
    data = _load_avc(project_path)
    scripts = _read_scripts_dir(project_path.parent / "scripts")
    sid = sanitize_id(data.get("project", {}).get("id") or "project")
    sealed = None
    if logins_passphrase is not None:
        sealed = _sealed_logins(data, StoreView(device_logins()), logins_passphrase)
    return data, scripts, project_path.parent, sealed, f"{sid}.zip"


def export_project(project_id: str, logins_passphrase: str | None = None) -> tuple[bytes, str, str]:
    """Export a saved project as a .zip bundle.

    With ``logins_passphrase``, the bundle also holds the device logins the
    copy would get if opened here, sealed with it (``core.login_bundle``).
    Returns (content_bytes, filename, content_type).
    """
    *parts, filename = _library_export(project_id, logins_passphrase)
    return _bundle_bytes(*parts), filename, "application/zip"


def export_project_to(
    folder: Path, project_id: str, logins_passphrase: str | None = None,
) -> tuple[Path, str]:
    """``export_project`` written to a new file in ``folder`` rather than
    held in memory: (the file, the name to send it as)."""
    *parts, filename = _library_export(project_id, logins_passphrase)
    return _bundle_file(folder, *parts), filename


def export_active_project(
    project_path: Path, logins_passphrase: str | None = None,
) -> tuple[bytes, str, str]:
    """Export the project the room is running as the same .zip bundle.

    Reads what is on disk rather than what an editor is holding, so the caller
    saves first -- see the export route. With ``logins_passphrase``, the
    bundle also holds the project's saved device logins, sealed with it.
    """
    *parts, filename = _active_export(project_path, logins_passphrase)
    return _bundle_bytes(*parts), filename, "application/zip"


def export_active_project_to(
    folder: Path, project_path: Path, logins_passphrase: str | None = None,
) -> tuple[Path, str]:
    """``export_active_project`` written to a new file in ``folder``."""
    *parts, filename = _active_export(project_path, logins_passphrase)
    return _bundle_file(folder, *parts), filename


def outgoing_folder() -> Path:
    """Where an export waits while it is sent: beside the library's copies,
    on the data disk, dot-named, so no listing takes it for a project."""
    return _lib_dir() / ".outgoing"


def import_project(
    source: Path | bytes, filename: str, override_id: str | None = None
) -> dict[str, Any]:
    """Import a .avc or .zip file into the library: the file on disk at
    ``source``, which a .zip is read from as it is unpacked, or its bytes.

    Returns dict with: id, installed_drivers, missing_drivers,
    missing_plugins, warnings, and a .zip's sealed_logins. A .zip's plugins
    are not installed here: its door awaits ``bring_imported_plugins`` next.
    """
    if filename.endswith(".zip"):
        return _import_zip(source, override_id)
    elif filename.endswith((".avc", ".json")):
        return _import_avc(_project_file_bytes(source), override_id)
    else:
        raise ValueError("File must be .avc, .json, or .zip")


def _project_file_bytes(source: Path | bytes) -> bytes:
    """A project file's bytes, refused past the size a project save takes."""
    size = source.stat().st_size if isinstance(source, Path) else len(source)
    if size > _MAX_IMPORT_SIZE:
        raise UnusableImport("It is larger than a project file can be (10 MB).")
    return source.read_bytes() if isinstance(source, Path) else source


def _check_missing_drivers(data: dict) -> list[dict[str, Any]]:
    """Check which drivers are missing for a project's devices."""

    missing: list[dict[str, Any]] = []
    seen: set[str] = set()
    for device in data.get("devices", []):
        driver_id = device.get("driver", "")
        if driver_id in seen or is_driver_registered(driver_id):
            continue
        seen.add(driver_id)
        affected = [d.get("id", "") for d in data.get("devices", []) if d.get("driver") == driver_id]
        # Try to find the name from driver_dependencies
        dep_name = ""
        for dep in data.get("driver_dependencies", []):
            if dep.get("driver_id") == driver_id:
                dep_name = dep.get("driver_name", "")
                break
        missing.append({
            "driver_id": driver_id,
            "driver_name": dep_name,
            "affected_devices": affected,
        })
    return missing


def _missing_driver_warnings(
    missing: list[dict[str, Any]], refused: dict[str, str] | None = None
) -> list[str]:
    """An import's warning for each driver its devices need that did not
    register: why (the bundle's refusal of it, from ``refused``; or
    ``missing_driver_reason``: not installed, or installed but did not
    load), and the devices that use it; then each driver the bundle refused
    that no device uses."""
    from openavc.core.installed_equipment import missing_driver_reason

    unused = dict(refused or {})
    used = [
        _with_devices(
            unused.pop(m["driver_id"], None) or missing_driver_reason(m["driver_id"]),
            m["affected_devices"],
        )
        for m in missing
    ]
    return used + list(unused.values())


def _with_devices(sentence: str, device_ids: list[str]) -> str:
    """A warning about a driver, with the devices that use it after it."""
    return f"{sentence} (used by: {', '.join(device_ids)})" if device_ids else sentence


def _import_avc(content: bytes, override_id: str | None) -> dict[str, Any]:
    notes = MigrationNotes()
    data = migrated_sent_project(json.loads(content.decode("utf-8")), notes)

    project = data.get("project", {})
    pid = sanitize_id(override_id or project.get("id", "imported"))

    if (_lib_dir() / pid / "project.avc").exists():
        raise ProjectExistsError(pid)

    project_dir = _lib_dir() / pid
    with _new_copy(project_dir):
        project_dir.mkdir(parents=True, exist_ok=True)
        data["project"]["modified"] = datetime.now().isoformat()
        _atomic_write_text(
            project_dir / "project.avc",
            json.dumps(data, indent=4, ensure_ascii=False),
        )
    # What the migration changed waits beside the copy until it is opened.
    project_update.record(project_dir, notes)

    _move_copy_logins(pid)

    missing = _check_missing_drivers(data)
    warnings = _missing_driver_warnings(missing)

    # Parity with the .zip import path: a plain .avc bundles no plugins, so
    # surface any plugins the project references but that aren't installed.
    missing_plugins = _check_missing_plugins(data)
    for mp in missing_plugins:
        name = mp["plugin_name"] or mp["plugin_id"]
        warnings.append(
            f"Plugin '{name}' is not installed. Install it from the community repository."
        )
    warnings += _not_loaded_plugin_warnings(data)

    log.info(f"Imported project '{pid}' from .avc file")
    return {
        "id": pid,
        "installed_drivers": [],
        "missing_drivers": missing,
        "missing_plugins": missing_plugins,
        "warnings": warnings,
    }


def _check_bundled_driver_identity(zf: zipfile.ZipFile) -> None:
    """Refuse protected driver files before importing any part of the bundle."""
    from openavc.drivers.driver_loader import require_mutable_driver_file

    for member in zf.infolist():
        if member.is_dir() or not member.filename.startswith("drivers/"):
            continue
        name = Path(member.filename).name
        if name and not name.startswith("_"):
            require_mutable_driver_file(name, zf.read(member))


# --- A project's own drivers (core/project_drivers.py) ---


@dataclass
class BundleInstalls:
    """What a project's bundle installed as it came in (a library copy
    opened, a whole backup restored, an import), each noted as it goes in:
    for the door's answer, and so ``follow_bundle`` follows what is in
    whatever came of the steps after."""

    installed_drivers: list[str] = field(default_factory=list)
    installed_plugins: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def add_drivers(self, drivers: project_drivers.BundledDrivers, devices: Sequence[dict]) -> None:
        """The bundle's drivers: those installed, and why each left out was,
        with the ``devices`` that use it."""
        self.installed_drivers += drivers.installed
        self.warnings += [
            _with_devices(why, [d.get("id", "") for d in devices if d.get("driver") == driver_id])
            for driver_id, why in drivers.refused.items()
        ]

    def add_plugins(self, brought: Brought) -> None:
        """The bundle's plugins (``bring_library_plugins``): those
        installed, and what is said of each."""
        self.installed_plugins += brought.installed
        self.warnings += brought.warnings


@dataclass
class Opened:
    """What opening a library copy tells beyond the project itself: what its
    import into the library and this open's migration changed in it
    (``update_notes``, for the running project's notice), and what its saved
    bundle installed (``installs``, for the open's answer)."""

    update_notes: MigrationNotes = field(default_factory=MigrationNotes)
    installs: BundleInstalls = field(default_factory=BundleInstalls)


def bundled_driver_ids(bundle: Path | bytes | None) -> list[str]:
    """The ids the drivers in a project bundle declare: what a door holds
    (``driver_change.holding``) while it installs them. None for no bundle,
    or one this library would not open, which the install then refuses in
    its own words. A door runs it on a thread
    (``project_drivers.declared_ids``)."""
    if bundle is None:
        return []
    try:
        with zipfile.ZipFile(_readable(bundle), "r") as zf:
            _check_zip_safety(zf)
            return project_drivers.declared_ids(zf)
    except Exception:  # noqa: BLE001 - the install that follows says what is wrong
        return []


def _readable(bundle: Path | bytes) -> Path | io.BytesIO:
    """A bundle as ``zipfile`` reads it: a file on disk is read from where it
    is; one larger than a whole project can be is refused."""
    size = bundle.stat().st_size if isinstance(bundle, Path) else len(bundle)
    if size > _MAX_DECOMPRESSED_SIZE:
        raise UnusableImport(_larger_than_a_project(size))
    return bundle if isinstance(bundle, Path) else io.BytesIO(bundle)


def library_bundle(project_id: str) -> Path | None:
    """The bundle a library copy was saved with (a starter's), or None."""
    path = _lib_dir() / sanitize_id(project_id) / "bundle.zip"
    return path if path.is_file() else None


def _install_bundled_drivers(zf: zipfile.ZipFile) -> project_drivers.BundledDrivers:
    """Install the drivers a project bundle carries (``project_drivers.install``):
    a protected file anywhere in it refuses all of it first."""
    _check_bundled_driver_identity(zf)
    return project_drivers.install(zf, _DRIVER_REPO_DIR)


async def bring_bundle(bundle: Path, devices: Sequence[dict], *, again: str) -> BundleInstalls:
    """A bundle's drivers and plugins brought in on the running system, before
    the project they come with replaces the running one in place (a restored
    whole cloud backup, ``cloud/whole_restore``): its drivers installed as an
    import's are (a protected driver file anywhere in it refuses all of it,
    raised), then its plugins through the install transaction, which waits on
    pip, then what follows both (``follow_bundle``), whatever came of the
    plugins. What each came to, with the ``devices`` that use a driver left
    out. The caller holds the drivers' ids (``bundled_driver_ids``) from
    before this to after it; ``again`` is what a plugin's warning says to do
    to try it once more."""
    installs = BundleInstalls()
    try:
        with zipfile.ZipFile(_readable(bundle), "r") as zf:
            _check_zip_safety(zf)
            installs.add_drivers(_install_bundled_drivers(zf), devices)
        installs.add_plugins(await _bring(bundle, again=again))
    finally:
        await follow_bundle(installs)
    return installs


async def follow_bundle(installs: BundleInstalls) -> None:
    """What follows a bundle's drivers and plugins coming in on a running
    system (``driver_change.changed`` for the drivers it installed,
    ``plugin_drivers.follow_plugins`` for the plugins), at once, whatever
    came of the rest of the open or the restore: they are this server's from
    the moment they are in.

    Before the project reload, which builds the incoming project's devices
    from the drivers there now, so none of them is built twice, and a
    running simulation reads the new drivers before those devices first come
    up. The project being replaced is still running, so a device of its
    waiting for one of them comes up until the reload replaces it."""
    from openavc.drivers import plugin_drivers
    from openavc.drivers.driver_change import changed

    if installs.installed_drivers:
        await changed(*installs.installed_drivers)
    await plugin_drivers.follow_plugins(installs.installed_plugins)


async def bring_imported_plugins(file_content: bytes, filename: str) -> Brought:
    """The plugins an imported ``.zip`` carries, each through the install
    transaction (core/bundled_plugins.py): the second half of
    ``import_project``, which its door awaits once the project is in the
    library. A ``.avc`` carries none."""
    if not filename.endswith(".zip"):
        return Brought()
    return await _bring(file_content, again="import the project again")


async def bring_library_plugins(project_id: str) -> Brought:
    """The plugins a library copy's bundle carries (``library_bundle``),
    each through the install transaction: the second half of
    ``prepare_open``, which its door awaits before the opened project
    runs."""
    return await _bring(library_bundle(project_id), again="open the project again")


async def _bring(bundle: Path | bytes | None, *, again: str) -> Brought:
    """A bundle's plugins brought in. One this library would not open
    brings none and says nothing more: the import refused it already, and
    the open said so (``_install_bundled_from_library``)."""
    if bundle is None:
        return Brought()
    try:
        with zipfile.ZipFile(_readable(bundle), "r") as zf:
            _check_zip_safety(zf)
            return await bundled_plugins.bring(zf, again=again)
    except (zipfile.BadZipFile, ValueError, OSError) as e:
        log.warning("Could not read the plugins saved with a project: %s", e)
        return Brought()


def _not_loaded_plugin_warnings(data: dict, carried: Sequence[str] = ()) -> list[str]:
    """What an import says of each plugin the project uses that was installed
    here already but whose code did not load (core/plugin_outcome.py); one
    the bundle ``carried`` is said of as it comes in (core/bundled_plugins.py)."""
    used = [p for p in data.get("plugins", {}) if p not in carried]
    return [
        bundled_plugins.did_not_load_here(plugin_id)
        for plugin_id in plugin_outcome.not_loaded_among(used, _PLUGIN_REPO_DIR)
    ]


def _check_missing_plugins(
    data: dict, carried: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """Check which plugins referenced in the project are not installed.

    Returns an object list mirroring ``_check_missing_drivers`` so clients get
    a consistent shape (and the human-readable plugin name when the project
    carries it in ``plugin_dependencies``).

    ``carried`` names the plugins the import's bundle carries. Each comes in
    through the install transaction once the project is in the library
    (``bring_imported_plugins``), which says what came of it, so none of them
    is named here. Nor is one whose folder was here already: one that did not
    load is named by ``_not_loaded_plugin_warnings``.
    """
    from openavc.core.plugin_loader import get_plugin_registry

    here = set(get_plugin_registry()) | set(carried or ())
    missing: list[dict[str, Any]] = []
    for plugin_id in data.get("plugins", {}):
        if plugin_id in here or plugin_outcome.installed(plugin_id, _PLUGIN_REPO_DIR):
            continue
        dep_name = ""
        for dep in data.get("plugin_dependencies", []):
            if dep.get("plugin_id") == plugin_id:
                dep_name = dep.get("plugin_name", "")
                break
        missing.append({"plugin_id": plugin_id, "plugin_name": dep_name})
    return missing


def _extract_beside(zf: zipfile.ZipFile, member: str, project_dir: Path) -> None:
    """What sits beside the project file ``member`` in the zip, into the
    library copy ``project_dir``: its scripts and its file trees
    (``core/project_unit``), read at the top of an export or a template, or
    in the folder an update's backup keeps the project in
    (``import_left_out.folder_of``). The scripts are flat, each one plain
    file name (``plain_file_in``); a tree keeps its folders, and what it may
    hold is its own module's (``core/asset_tree``, ``core/custom_ui``,
    ``core/theme_tree``), so a member it does not take, or one whose path
    leaves the tree, is skipped and the rest goes ahead."""
    folder = import_left_out.folder_of(member)
    scripts = f"{folder}{project_unit.SCRIPTS_DIR}/"
    for name in zf.namelist():
        if name.startswith(scripts) and name.endswith(".py"):
            target = plain_file_in(project_dir / project_unit.SCRIPTS_DIR, Path(name).name)
            if target is None:
                log.warning("Skipping script with an unsafe file name: %r", name)
                continue
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(zf.read(name))
    asset_tree.extract_from_zip(zf, project_dir / project_unit.ASSETS_DIR, folder + project_unit.ASSETS_DIR)
    extract_from_zip(zf, project_dir / project_unit.UI_DIR, folder + project_unit.UI_DIR)
    theme_tree.extract_from_zip(zf, project_dir / project_unit.THEMES_DIR, folder + project_unit.THEMES_DIR)


def _import_zip(source: Path | bytes, override_id: str | None) -> dict[str, Any]:
    return _finish_zip_import(source, _write_zip_copy(source, override_id))


async def import_into_library(
    source: Path | bytes, filename: str, override_id: str | None = None,
    installs: BundleInstalls | None = None,
) -> dict[str, Any]:
    """``import_project`` for a door on the event loop: a bundle's library
    copy (its project file, scripts and file trees, which can be gigabytes)
    is written in a worker thread, and its drivers installed on the loop,
    where every other driver change runs (``drivers/driver_change``). The
    drivers are noted in ``installs`` as they go in, for the door to follow
    (``follow_bundle``) even when a later step raises."""
    if not filename.endswith(".zip"):
        return import_project(source, filename, override_id)
    copy = await asyncio.to_thread(_write_zip_copy, source, override_id)
    return _finish_zip_import(source, copy, installs)


def incoming_folder() -> Path:
    """Where an upload to the library waits while it is read
    (``api/upload_to_disk``): beside the copies, on the disk they go to,
    and dot-named, so no listing takes it for a project."""
    return _lib_dir() / ".incoming"


def larger_than_a_project(size: int) -> str:
    """What an import says of a file of ``size`` bytes past the most a
    whole project can be."""
    return _larger_than_a_project(size)


@dataclass
class _WrittenCopy:
    """A bundle's library copy, written: its id, its migrated project and
    the zip member it was read from."""

    pid: str
    data: dict[str, Any]
    member: str


_UNREADABLE_IMPORT = (
    "It is not a .zip file OpenAVC can read. It may be damaged, cut short, or "
    "locked with a password. Export the project again."
)


@contextmanager
def _opened_import(source: Path | bytes) -> Iterator[zipfile.ZipFile]:
    """An imported bundle, open to read. One that is not an archive, or whose
    entries cannot be read (damaged, locked, packed in a way Python does not
    unpack), is refused as a bad file rather than failing."""
    try:
        with zipfile.ZipFile(_readable(source), "r") as zf:
            _refuse_locked(zf)
            yield zf
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as unreadable:
        raise UnusableImport(_UNREADABLE_IMPORT) from unreadable


def _refuse_locked(zf: zipfile.ZipFile) -> None:
    """Refuse an archive with an entry that needs a password."""
    if any(info.flag_bits & 0x1 for info in zf.infolist()):
        raise UnusableImport(_UNREADABLE_IMPORT)


def _write_zip_copy(source: Path | bytes, override_id: str | None) -> _WrittenCopy:
    """A bundle's project file, scripts and file trees written into the
    library as one copy, checked first (the archive's size and entries, its
    drivers' ids, a project file in it, no copy of that id already, room on
    the disk) and removed whole if any write fails. Touches nothing outside
    the copy's own folder, so it may run off the event loop."""
    with _opened_import(source) as zf:
        _check_zip_safety(zf)  # zip-bomb guard
        _check_bundled_driver_identity(zf)

        member = import_left_out.project_member(zf.namelist())
        if member is None:
            raise UnusableImport("It holds no OpenAVC project file (.avc).")

        notes = MigrationNotes()
        data = migrated_sent_project(json.loads(zf.read(member).decode("utf-8")), notes)

        project = data.get("project", {})
        pid = sanitize_id(override_id or project.get("id", "imported"))

        if (_lib_dir() / pid / "project.avc").exists():
            raise ProjectExistsError(pid)
        _check_room(zf, _lib_dir())

        # Write the project (validated) + its scripts/assets as a unit that is
        # rolled back on any failure, BEFORE touching the shared driver/plugin
        # repos. Driver/plugin install mutates process-global state and the
        # filesystem; doing it after the project is safely on disk means a
        # failed import can't leave half-installed artifacts with no project.
        # Written in a dot-named folder beside the copies, which no listing
        # takes for a project, and renamed into place once whole: the copy
        # is not listed, opened or deleted while its files are still coming.
        project_dir = _lib_dir() / pid
        staging = _lib_dir() / f".{pid}.{secrets.token_hex(4)}.importing"
        with _new_copy(staging):
            staging.mkdir(parents=True)
            data["project"]["modified"] = datetime.now().isoformat()
            _atomic_write_text(
                staging / "project.avc",
                json.dumps(data, indent=4, ensure_ascii=False),
            )
            _extract_beside(zf, member, staging)
            flush_tree(staging)
            _move_in(staging, project_dir, pid)
        # What the migration changed waits beside the copy until it is opened.
        project_update.record(project_dir, notes)
    return _WrittenCopy(pid, data, member)


def _move_in(staging: Path, project_dir: Path, pid: str) -> None:
    """A copy written in ``staging`` renamed to ``project_dir``; another
    import that finished it first is the collision it would have been."""
    try:
        staging.rename(project_dir)
    except OSError:
        if project_dir.exists():
            raise ProjectExistsError(pid) from None
        raise


def clear_passing_folders() -> None:
    """At a start, what a server that stopped part way left in the library:
    an upload being read, an export being sent, a copy being imported, and a
    replace's new copy and a deleted copy not yet removed; a saved copy a
    replace moved aside is put back when the new one never took its place
    (``_settle_replaced``)."""
    clear_tree(incoming_folder())
    clear_tree(outgoing_folder())
    for staging in _lib_dir().glob(".*.importing"):
        clear_tree(staging)
    for aside in _lib_dir().glob(".*.previous"):
        _settle_replaced(aside)
    for staging in _lib_dir().glob(".*.replacing"):
        clear_tree(staging)
    clear_deleted(_lib_dir())


def _settle_replaced(aside: Path) -> None:
    """A saved copy a replace moved aside (``.<id>.previous``) and did not
    finish with: put back when nothing took its place, removed when the new
    copy did. A place that holds something that is not a copy is left, with
    the saved copy beside it."""
    home = aside.with_name(aside.name[1:-len(".previous")])
    if (home / "project.avc").exists():
        clear_tree(aside)
        return
    if os.path.lexists(home):
        log.warning("A saved copy of '%s' was left aside by a replace and its place is taken: kept at %s", home.name, aside)
        return
    try:
        aside.rename(home)
        log.info("Put back the saved copy of '%s' that a replace left aside", home.name)
    except OSError as error:
        log.warning("Could not put back the saved copy of '%s' a replace left aside: %s", home.name, error)


def _finish_zip_import(
    source: Path | bytes, copy: _WrittenCopy, installs: BundleInstalls | None = None,
) -> dict[str, Any]:
    """What follows a bundle's copy into the library: its drivers installed
    (and noted in ``installs``), its sealed logins held, and the answer naming
    what is still missing."""
    pid, data, member = copy.pid, copy.data, copy.member
    with zipfile.ZipFile(_readable(source), "r") as zf:
        # Project committed — now install bundled drivers (shared,
        # idempotent). A driver refused here leaves the project intact, and
        # is reported below with why, beside the devices that use it. The
        # bundle's plugins come in after, through the install transaction,
        # which waits on pip (``bring_imported_plugins``).
        drivers = _install_bundled_drivers(zf)
        if installs is not None:
            installs.installed_drivers += drivers.installed
        carried = bundled_plugins.carried(zf)

        sealed_logins, sealed_problem = _held_sealed_logins(zf, pid)
        names = zf.namelist()

    # After the drivers, which say which of their settings are logins.
    _move_copy_logins(pid)

    # Check for still-missing drivers after installing bundled ones
    missing = _check_missing_drivers(data)
    warnings = _missing_driver_warnings(missing, drivers.refused)

    # Check for missing plugins — the ones the bundle did not carry.
    missing_plugins = _check_missing_plugins(data, carried)
    for mp in missing_plugins:
        name = mp["plugin_name"] or mp["plugin_id"]
        warnings.append(
            f"Plugin '{name}' is not installed and was not bundled in the export. "
            f"Install it from the community repository."
        )

    warnings += _not_loaded_plugin_warnings(data, carried)

    if sealed_problem:
        warnings.append(sealed_problem)
    warnings += import_left_out.left_out(names, member)

    log.info(f"Imported project '{pid}' from .zip bundle")
    result: dict[str, Any] = {
        "id": pid,
        "installed_drivers": drivers.installed,
        "missing_drivers": missing,
        "missing_plugins": missing_plugins,
        "warnings": warnings,
    }
    if sealed_logins is not None:
        result["sealed_logins"] = sealed_logins
    return result


def _held_sealed_logins(zf: zipfile.ZipFile, pid: str) -> tuple[dict[str, str] | None, str | None]:
    """The export's sealed device logins, held for library copy ``pid`` until
    somebody enters the passphrase (``add_imported_logins``) or skips it.
    Returns what the import's answer says about them, and a warning when the
    file holds some this version cannot read."""
    login_bundle.release(pid)
    try:
        info_entry = zf.getinfo(login_bundle.BUNDLE_MEMBER)
    except KeyError:
        return None, None
    try:
        if info_entry.file_size > 2 * 1024 * 1024:
            raise login_bundle.BundleUnreadable("The sealed logins are larger than any export makes.")
        raw = zf.read(info_entry)
        info = login_bundle.read_info(raw)
    except login_bundle.BundleUnreadable as exc:
        return None, f"The logins in this file were left out: {exc}"
    login_bundle.hold(pid, raw)
    return {"sealed_at": info.sealed_at}, None
