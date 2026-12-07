"""
OpenAVC Project Library — saved project file management.

All saved projects live in saved_projects/<id>/project.avc with optional
scripts/, assets/, themes/ and ui/ (custom controls) trees beside it.
Starter projects are seeded from openavc/templates/ on first run.
No distinction between bundled and user projects — all are equal.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from openavc import config
from openavc.core import asset_tree, project_unit, theme_tree
from openavc.core.custom_ui import extract_from_zip, zip_entries
from openavc.core import import_left_out, login_bundle, plugin_outcome, project_drivers, project_identity, project_update
from openavc.core.device_logins import (
    FoundView,
    StoreView,
    device_logins,
    held_as_saved,
    in_project,
    move_logins,
    saved_logins_of,
)
from openavc.core.plugin_catalogs import export_files as plugin_export_files
from openavc.core.project_replace import PreparedProject, replace_files
from openavc.core.project_update import MigrationNotes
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
from openavc.utils.backup_zip import write_zip
from openavc.utils.fileio import atomic_write_text as _atomic_write_text
from openavc.utils.fileio import private_dir
from openavc.utils.logger import get_logger
from openavc.utils.paths import files_below, plain_file_in, safe_path_within
from openavc.drivers.registry import is_driver_registered

log = get_logger(__name__)

_SEED_DIR = SEED_TEMPLATES_DIR
_MAX_IMPORT_SIZE = 10 * 1024 * 1024  # 10 MB compressed
# Zip-bomb guards for archive extraction (generous — a real project bundle is
# text + already-compressed images; these only stop pathological archives).
_MAX_DECOMPRESSED_SIZE = 250 * 1024 * 1024  # 250 MB total uncompressed
_MAX_ZIP_MEMBERS = 10_000

# Names Windows reserves as legacy device files; a directory named any of these
# (case-insensitively, with or without an extension) can't be created normally.
_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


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


def sanitize_id(raw: str) -> str:
    """Sanitize a string to a valid, lowercase, filesystem-safe project ID.

    Lowercased so ids that differ only in case (``Lobby`` vs ``lobby``) map to
    one project on case-insensitive filesystems instead of spuriously
    colliding. Windows reserved device names (``con``, ``nul``, ``com1`` ...)
    get a suffix so the project directory can actually be created.
    """
    s = re.sub(r"[^a-zA-Z0-9_-]", "_", raw.strip())
    s = re.sub(r"_+", "_", s).strip("_").lower()
    if not s:
        return "untitled"
    if s in _WINDOWS_RESERVED:
        s = f"{s}_project"
    return s


def _check_zip_safety(zf: zipfile.ZipFile) -> None:
    """Reject archives whose member count or total uncompressed size would make
    extraction a DoS (zip bomb). Uses the central-directory declared sizes."""
    infos = zf.infolist()
    if len(infos) > _MAX_ZIP_MEMBERS:
        raise ValueError(f"Archive has too many entries (max {_MAX_ZIP_MEMBERS}).")
    total = 0
    for info in infos:
        total += info.file_size
        if total > _MAX_DECOMPRESSED_SIZE:
            raise ValueError(
                f"Archive is too large uncompressed "
                f"(max {_MAX_DECOMPRESSED_SIZE // (1024 * 1024)} MB)."
            )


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
    """Read all .py files from a scripts directory."""
    result: dict[str, str] = {}
    if scripts_dir.exists():
        for f in sorted(scripts_dir.glob("*.py")):
            result[f.name] = f.read_text(encoding="utf-8")
    return result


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
    from openavc.core.project_migration import migrate_project

    project_dir = lib / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        _check_zip_safety(zf)
        # Extract and migrate the project file
        member = import_left_out.project_member(zf.namelist())
        if member is None:
            raise ValueError(f"No .avc file found in {zip_path.name}")

        data = json.loads(zf.read(member).decode("utf-8"))
        data, _ = migrate_project(data)
        from openavc.core.project_loader import ProjectConfig
        ProjectConfig(**data)  # validate before writing
        # Atomic: the .seeded marker + exists checks mean a truncated seed
        # project.avc would never be repaired on a later start.
        _atomic_write_text(
            project_dir / "project.avc",
            json.dumps(data, indent=4, ensure_ascii=False),
        )
        # A starter template may ship scripts, images, a control or a theme.
        _extract_beside(zf, member, project_dir)

    # Copy the original .zip alongside the project so bundled drivers
    # can be installed when the user opens it
    shutil.copy2(zip_path, project_dir / "bundle.zip")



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
    from openavc.core.project_migration import migrate_project
    from openavc.core.project_loader import ProjectConfig
    for avc_file in sorted(_SEED_DIR.glob("*.avc")):
        project_dir = lib / sanitize_id(avc_file.stem)
        if project_dir.exists():
            continue
        try:
            data = json.loads(avc_file.read_text(encoding="utf-8"))
            data, _ = migrate_project(data)
            ProjectConfig(**data)  # validate before writing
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
    # is written with the markers that point at them.
    data = _file_library_logins(sid, data)

    avc_path = project_dir / "project.avc"
    _atomic_write_text(avc_path, json.dumps(data, indent=4, ensure_ascii=False))

    if scripts_dir.exists():
        dest_scripts = project_dir / "scripts"
        dest_scripts.mkdir(exist_ok=True)
        for f in scripts_dir.glob("*.py"):
            shutil.copy2(f, dest_scripts / f.name)

    # Carry uploaded assets so the saved project's image/background references
    # still resolve.
    if assets_dir is not None:
        _copy_tree(assets_dir, project_dir / "assets")

    # Same for hand-written custom controls: a saved project whose ui/ tree
    # stayed behind opens with empty boxes where its controls were.
    if ui_dir is not None:
        _copy_tree(ui_dir, project_dir / "ui")
    if themes_dir is not None:
        theme_tree.copy_tree(themes_dir, project_dir / "themes")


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

    _write_project_tree(
        project_dir, sid, project, scripts_dir, name, description,
        assets_dir, ui_dir, themes_dir, created=datetime.now().isoformat(),
    )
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
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(previous, ignore_errors=True)

    _write_project_tree(
        staging, sid, project, scripts_dir, name, description,
        assets_dir, ui_dir, themes_dir, created=created,
    )
    project_dir.rename(previous)
    try:
        staging.rename(project_dir)
    except OSError:
        previous.rename(project_dir)
        raise
    finally:
        shutil.rmtree(previous, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)

    log.info(f"Replaced project '{sid}' in library")


def delete_project(project_id: str) -> bool:
    """Delete a project from the library. Returns True if deleted."""
    sid = sanitize_id(project_id)
    project_dir = _lib_dir() / sid
    if not project_dir.exists():
        return False
    shutil.rmtree(project_dir)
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

    project_dir = _lib_dir() / new_sid
    project_dir.mkdir(parents=True, exist_ok=True)

    # The copy's saved logins go with it.
    try:
        device_logins().copy_library(sanitize_id(source_id), new_sid)
    except Exception:  # opening it then finds the running project's
        log.exception("Could not copy the saved device logins of library project '%s'", source_id)

    avc_path = project_dir / "project.avc"
    _atomic_write_text(avc_path, json.dumps(data, indent=4, ensure_ascii=False))

    if scripts:
        dest_scripts = project_dir / "scripts"
        dest_scripts.mkdir(exist_ok=True)
        for fname, source_code in scripts.items():
            (dest_scripts / fname).write_text(source_code, encoding="utf-8")

    # Carry the source project's uploaded assets and custom UI files so the
    # duplicate's references resolve (get_project returns only data + scripts).
    src_dir = _lib_dir() / sanitize_id(source_id)
    _copy_tree(src_dir / "assets", project_dir / "assets")
    _copy_tree(src_dir / "ui", project_dir / "ui")
    theme_tree.copy_tree(src_dir / "themes", project_dir / "themes")

    log.info(f"Duplicated project '{source_id}' -> '{new_sid}'")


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
    anything is written. If the project has a bundle.zip with drivers and
    plugins, they are installed; the caller holds the drivers' ids
    (``bundled_driver_ids``). It brings its scripts and file trees and no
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

    # Install bundled drivers/plugins from the original zip if present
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
    the project as written."""
    prepared = prepare_open(project_id, new_project_id, new_project_name, opened=opened)
    replace_files(prepared, project_path)
    return prepared.project


def _install_bundled_from_library(
    project_id: str, installs: BundleInstalls | None = None, devices: Sequence[dict] = ()
) -> BundleInstalls:
    """Install drivers and plugins from a project's bundle.zip if it exists:
    what each came to, added to ``installs``, a driver left out named with
    the ``devices`` that use it."""
    installs = installs if installs is not None else BundleInstalls()
    bundle_path = library_bundle(project_id)
    if bundle_path is None:
        return installs

    from openavc.core.installed_equipment import InstalledEquipmentError

    try:
        with zipfile.ZipFile(bundle_path, "r") as zf:
            _check_zip_safety(zf)
            installs.add_drivers(_install_bundled_drivers(zf), devices)
            installs.add_plugins(*_install_bundled_plugins(zf))
    except InstalledEquipmentError:
        raise
    except Exception as e:
        log.warning("Failed to install bundled drivers/plugins for '%s': %s",
                    project_id, e)
        installs.warnings.append(
            f"The drivers and plugins saved with this project could not be installed: {e}"
        )
    return installs


def _unloadable_plugin_warning(plugin_id: str) -> str:
    """What a door says of a plugin a project brought that would not load:
    it is on disk, so telling the user to install it would be wrong."""
    return (
        f"Plugin '{plugin_id}' came with this project but did not load on "
        f"this system. Check the Plugins page."
    )


def _find_driver_files(driver_deps: list[dict]) -> list[tuple[str, Path]]:
    """Find non-builtin drivers and their simulator/discovery companions.

    Returns list of (filename, filepath) tuples.
    """
    driver_repo = _DRIVER_REPO_DIR
    if not driver_repo.exists():
        return []

    from openavc.drivers.driver_loader import (
        _is_driver_file, driver_companions, serving_file,
    )

    files: dict[str, Path] = {}
    for dep in driver_deps:
        if dep.get("source") == "builtin":
            continue
        driver_id = dep.get("driver_id", "")
        # The file that serves the driver (``serving_file``: either kind,
        # the copy that loads, the one named for the id over a renamed copy),
        # or the one that would when none loads. A file named for the id in
        # some other spelling is the fallback for a driver whose id cannot
        # be read.
        main = serving_file([driver_repo], driver_id, refused_too=True) or next(
            (
                f for ext in (".avcdriver", ".py") for f in sorted(driver_repo.glob(f"*{ext}"))
                if _is_driver_file(f) and driver_id in (f.stem, f.stem.replace("-", "_"))
            ),
            None,
        )
        if main is not None:
            files[main.name] = main
            for companion in driver_companions(main):
                files[companion.name] = companion
    return list(files.items())


def _find_plugin_files(plugin_deps: list[dict]) -> list[tuple[str, Path]]:
    """Find plugin directories on disk for non-builtin plugins.

    Returns list of (archive_path, filepath) tuples for all plugin files.
    """
    plugin_repo = _PLUGIN_REPO_DIR
    if not plugin_repo.exists():
        return []

    files = []
    for dep in plugin_deps:
        plugin_id = dep.get("plugin_id", "")
        plugin_dir = plugin_repo / plugin_id
        if not plugin_dir.is_dir():
            continue
        # Every file of the plugin that travels (core/plugin_catalogs.py).
        for f in plugin_export_files(plugin_dir):
            rel = f.relative_to(plugin_repo)
            files.append((f"plugins/{rel.as_posix()}", f))
    return files


def _bundle_bytes(
    data: dict[str, Any], scripts: dict[str, str], project_dir: Path, sealed_logins: bytes | None = None,
) -> bytes:
    """Build the project bundle: project.avc + everything it needs to run.

    One builder for both export doors -- the library's and the current
    project's. They used to be different code producing different things: the
    toolbar's wrote the project JSON on its own and nothing else, so the most
    obvious way to move a room to another machine was the one that left the
    custom controls, drivers and plugins behind.
    """
    driver_files = _find_driver_files(data.get("driver_dependencies", []))
    plugin_files = _find_plugin_files(data.get("plugin_dependencies", []))

    asset_files = asset_tree.zip_entries(project_dir / "assets")

    # Hand-written custom controls travel with the project: an export that
    # left them behind would open on the other machine with empty boxes.
    ui_files = zip_entries(project_dir / "ui")
    theme_files = theme_tree.zip_entries(project_dir / "themes")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("project.avc", json.dumps(data, indent=4, ensure_ascii=False))
        for fname, source in scripts.items():
            zf.writestr(f"scripts/{fname}", source)
        for fname, fpath in driver_files:
            zf.writestr(f"drivers/{fname}", fpath.read_bytes())
        for archive_path, fpath in plugin_files:
            zf.writestr(archive_path, fpath.read_bytes())
        for archive_path, fpath in asset_files:
            zf.writestr(archive_path, fpath.read_bytes())
        for archive_path, fpath in ui_files:
            zf.writestr(archive_path, fpath.read_bytes())
        for archive_path, fpath in theme_files:
            zf.writestr(archive_path, fpath.read_bytes())
        if sealed_logins is not None:
            zf.writestr(login_bundle.BUNDLE_MEMBER, sealed_logins)
    return buf.getvalue()


def export_project(project_id: str, logins_passphrase: str | None = None) -> tuple[bytes, str, str]:
    """Export a saved project as a .zip bundle.

    With ``logins_passphrase``, the bundle also holds the device logins the
    copy would get if opened here, sealed with it (``core.login_bundle``).
    Returns (content_bytes, filename, content_type).
    """
    data, scripts = get_project(project_id)
    sid = sanitize_id(project_id)
    sealed = None
    if logins_passphrase is not None:
        sealed = _sealed_logins(data, _library_login(sid), logins_passphrase)
    return _bundle_bytes(data, scripts, _lib_dir() / sid, sealed), f"{sid}.zip", "application/zip"


def export_active_project(
    project_path: Path, logins_passphrase: str | None = None,
) -> tuple[bytes, str, str]:
    """Export the project the room is running as the same .zip bundle.

    Reads what is on disk rather than what an editor is holding, so the caller
    saves first -- see the export route. With ``logins_passphrase``, the
    bundle also holds the project's saved device logins, sealed with it.
    """
    data = _load_avc(project_path)
    scripts = _read_scripts_dir(project_path.parent / "scripts")
    sid = sanitize_id(data.get("project", {}).get("id") or "project")
    sealed = None
    if logins_passphrase is not None:
        sealed = _sealed_logins(data, StoreView(device_logins()), logins_passphrase)
    return (
        _bundle_bytes(data, scripts, project_path.parent, sealed),
        f"{sid}.zip",
        "application/zip",
    )


def import_project(
    file_content: bytes, filename: str, override_id: str | None = None
) -> dict[str, Any]:
    """Import a .avc or .zip file into the library.

    Returns dict with: id, installed_drivers, missing_drivers, warnings.
    """
    if len(file_content) > _MAX_IMPORT_SIZE:
        raise ValueError("File too large (max 10 MB)")

    if filename.endswith(".zip"):
        return _import_zip(file_content, override_id)
    elif filename.endswith((".avc", ".json")):
        return _import_avc(file_content, override_id)
    else:
        raise ValueError("File must be .avc, .json, or .zip")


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
    from openavc.core.project_migration import migrate_project

    data = json.loads(content.decode("utf-8"))
    notes = MigrationNotes()
    data, _ = migrate_project(data, notes)
    ProjectConfig(**data)  # validate

    project = data.get("project", {})
    pid = sanitize_id(override_id or project.get("id", "imported"))

    if (_lib_dir() / pid / "project.avc").exists():
        raise ProjectExistsError(pid)

    project_dir = _lib_dir() / pid
    try:
        project_dir.mkdir(parents=True, exist_ok=True)
        data["project"]["modified"] = datetime.now().isoformat()
        _atomic_write_text(
            project_dir / "project.avc",
            json.dumps(data, indent=4, ensure_ascii=False),
        )
    except BaseException:
        shutil.rmtree(project_dir, ignore_errors=True)
        raise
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
        "installed_plugins": [],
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
    """What a library copy's saved bundle installed as it opened, for the
    open's answer."""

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

    def add_plugins(self, installed: list[str], unloadable: dict[str, str]) -> None:
        """The bundle's plugins: those installed, and each that did not load."""
        self.installed_plugins += installed
        self.warnings += [_unloadable_plugin_warning(p) for p in installed if p in unloadable]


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
    its own words."""
    if bundle is None:
        return []
    try:
        with zipfile.ZipFile(_readable(bundle), "r") as zf:
            _check_zip_safety(zf)
            return project_drivers.declared_ids(zf)
    except Exception:  # noqa: BLE001 - the install that follows says what is wrong
        return []


def _readable(bundle: Path | bytes) -> Path | io.BytesIO:
    """A bundle as ``zipfile`` reads it; one sent larger than an import takes
    is refused."""
    if isinstance(bundle, Path):
        return bundle
    if len(bundle) > _MAX_IMPORT_SIZE:
        raise ValueError("File too large (max 10 MB)")
    return io.BytesIO(bundle)


def library_bundle(project_id: str) -> Path | None:
    """The bundle a library copy was saved with (a starter's), or None."""
    path = _lib_dir() / sanitize_id(project_id) / "bundle.zip"
    return path if path.is_file() else None


def _install_bundled_drivers(zf: zipfile.ZipFile) -> project_drivers.BundledDrivers:
    """Install the drivers a project bundle carries (``project_drivers.install``):
    a protected file anywhere in it refuses all of it first."""
    _check_bundled_driver_identity(zf)
    return project_drivers.install(zf, _DRIVER_REPO_DIR)


def _install_bundled_plugins(zf: zipfile.ZipFile) -> tuple[list[str], dict[str, str]]:
    """Install plugin files bundled in a zip's plugins/ directory.

    Returns ``(installed plugin ids, {plugin id: why it did not load})``.

    A plugin is registered as soon as it lands, the same way a bundled driver
    is a few functions up. Writing the files and stopping left the import
    reporting a plugin it had just installed as missing, and told the user to
    go and install it again.
    """

    from openavc.core.plugin_installer import load_installed

    plugin_repo = _PLUGIN_REPO_DIR
    plugin_repo.mkdir(exist_ok=True)
    installed: list[str] = []
    unloadable: dict[str, str] = {}

    # Collect plugin directories from the zip
    plugin_dirs: set[str] = set()
    for name in zf.namelist():
        if not name.startswith("plugins/"):
            continue
        parts = name.split("/")
        if len(parts) >= 2 and parts[1]:
            plugin_dirs.add(parts[1])

    for plugin_id in sorted(plugin_dirs):
        # Zip-slip guard: a malicious plugin_id (e.g. "..") would escape the
        # repo. Skip anything that doesn't resolve to a dir inside plugin_repo.
        dest_dir = safe_path_within(plugin_repo, plugin_id)
        if dest_dir is None:
            log.warning("Skipping bundled plugin with unsafe id: %r", plugin_id)
            continue
        if dest_dir.exists():
            continue  # Don't overwrite existing plugins

        # Extract all files for this plugin
        dest_dir.mkdir(parents=True, exist_ok=True)
        prefix = f"plugins/{plugin_id}/"
        for name in zf.namelist():
            if not name.startswith(prefix):
                continue
            rel = name[len(prefix):]
            if not rel:
                continue
            # Zip-slip guard: reject members whose path escapes the plugin dir
            # (e.g. "plugins/foo/../../evil.py"). Plugin .py files get imported,
            # so an escape here is arbitrary code execution.
            dest_file = safe_path_within(dest_dir, rel)
            if dest_file is None:
                log.warning("Skipping unsafe plugin file path in bundle: %r", name)
                continue
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            dest_file.write_bytes(zf.read(name))

        installed.append(plugin_id)
        log.info(f"Installed bundled plugin: {plugin_id}")

        # Register it now, so the project that arrived with it can run it
        # without a restart, its load recorded as every way a plugin arrives
        # records it (core/plugin_outcome.py). Executing plugin code here is
        # the same trust the bundled-driver path already takes: whoever
        # imported this file chose to run it.
        try:
            error = load_installed(plugin_id, dest_dir)
        except Exception as e:  # Catch-all: plugin import runs arbitrary Python
            error = f"{type(e).__name__}: {e}"
            log.warning("Bundled plugin '%s' installed but did not load: %s", plugin_id, error)
            plugin_outcome.note_load(dest_dir, error)
        if error:
            unloadable[plugin_id] = error

    return installed, unloadable


def _not_loaded_plugin_warnings(data: dict, brought: Sequence[str] = ()) -> list[str]:
    """What an import says of each plugin the project uses that was installed
    here already but whose code did not load (core/plugin_outcome.py); one
    the import ``brought`` has its own sentence."""
    used = [p for p in data.get("plugins", {}) if p not in brought]
    return [
        f"Plugin '{plugin_id}' is installed on this system but did not load. Check the Plugins page."
        for plugin_id in plugin_outcome.not_loaded_among(used, _PLUGIN_REPO_DIR)
    ]


def _check_missing_plugins(
    data: dict, installed: list[str] | None = None
) -> list[dict[str, Any]]:
    """Check which plugins referenced in the project are not installed.

    Returns an object list mirroring ``_check_missing_drivers`` so clients get
    a consistent shape (and the human-readable plugin name when the project
    carries it in ``plugin_dependencies``).

    ``installed`` names the plugins this import just unpacked from the bundle.
    They are on disk whether or not their code loaded, so they are not missing
    and must not be reported as such -- the registry alone cannot tell the two
    apart. Nor is one whose folder was here already: one that did not load is
    named by ``_not_loaded_plugin_warnings``.
    """
    from openavc.core.plugin_loader import get_plugin_registry

    here = set(get_plugin_registry()) | set(installed or ())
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


def _import_zip(content: bytes, override_id: str | None) -> dict[str, Any]:
    from openavc.core.project_migration import migrate_project

    buf = io.BytesIO(content)
    with zipfile.ZipFile(buf, "r") as zf:
        _check_zip_safety(zf)  # zip-bomb guard
        _check_bundled_driver_identity(zf)

        member = import_left_out.project_member(zf.namelist())
        if member is None:
            raise ValueError("No .avc file found in zip")

        data = json.loads(zf.read(member).decode("utf-8"))
        notes = MigrationNotes()
        data, _ = migrate_project(data, notes)
        ProjectConfig(**data)  # validate

        project = data.get("project", {})
        pid = sanitize_id(override_id or project.get("id", "imported"))

        if (_lib_dir() / pid / "project.avc").exists():
            raise ProjectExistsError(pid)

        # Write the project (validated) + its scripts/assets as a unit that is
        # rolled back on any failure, BEFORE touching the shared driver/plugin
        # repos. Driver/plugin install mutates process-global state and the
        # filesystem; doing it after the project is safely on disk means a
        # failed import can't leave half-installed artifacts with no project.
        project_dir = _lib_dir() / pid
        try:
            project_dir.mkdir(parents=True, exist_ok=True)
            data["project"]["modified"] = datetime.now().isoformat()
            _atomic_write_text(
                project_dir / "project.avc",
                json.dumps(data, indent=4, ensure_ascii=False),
            )
            _extract_beside(zf, member, project_dir)
        except BaseException:
            shutil.rmtree(project_dir, ignore_errors=True)
            raise
        # What the migration changed waits beside the copy until it is opened.
        project_update.record(project_dir, notes)

        # Project committed — now install bundled drivers/plugins (shared,
        # idempotent). A driver refused here leaves the project intact, and
        # is reported below with why, beside the devices that use it.
        drivers = _install_bundled_drivers(zf)
        installed_plugins, unloadable_plugins = _install_bundled_plugins(zf)

        sealed_logins, sealed_problem = _held_sealed_logins(zf, pid)

    # After the drivers, which say which of their settings are logins.
    _move_copy_logins(pid)

    # Check for still-missing drivers after installing bundled ones
    missing = _check_missing_drivers(data)
    warnings = _missing_driver_warnings(missing, drivers.refused)

    # Check for missing plugins — the ones the bundle did not carry.
    missing_plugins = _check_missing_plugins(data, installed_plugins)
    for mp in missing_plugins:
        name = mp["plugin_name"] or mp["plugin_id"]
        warnings.append(
            f"Plugin '{name}' is not installed and was not bundled in the export. "
            f"Install it from the community repository."
        )

    # A plugin that arrived in the bundle but would not load is a different
    # sentence: it is on disk, so telling the user to install it is wrong.
    warnings += [_unloadable_plugin_warning(p) for p in installed_plugins if p in unloadable_plugins]
    warnings += _not_loaded_plugin_warnings(data, installed_plugins)

    if sealed_problem:
        warnings.append(sealed_problem)
    warnings += import_left_out.left_out(zf.namelist(), member)

    log.info(f"Imported project '{pid}' from .zip bundle")
    result: dict[str, Any] = {
        "id": pid,
        "installed_drivers": drivers.installed,
        "installed_plugins": installed_plugins,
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
