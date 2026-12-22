"""THE copy of the project the AI Assistant's Undo goes back to.

The Programmer asks for a copy before each message it sends (``capture``)
and Undo or Revert all puts one back (``prepare``, then
``Engine.replace_with``), so what a reply changed is undone whether it was in
the project file or in a file beside it: a script's code, a custom control.

A copy is a folder of its own under ``backups/ai_undo/``, named by the id
the Programmer holds:

- ``project.zip``, the project as a backup holds it (its scripts, custom
  controls, themes, saved values and sealed logins) but for the images and
  sounds;
- ``assets/``, those, hard-linked, since a project can hold gigabytes of
  them and a copy is made before every message. Nothing writes into an asset
  in place (an upload renames a finished file over it), so a link keeps what
  it was made of. A disk that takes no links gets copies, up to
  ``COPIED_AT_MOST``; past that there is no copy and the message has no Undo.

The newest ``KEPT`` are kept. They are not backups: the Backups list does
not show them, and an update's backup leaves the folder out.

Going back within the running project is not a restore. The variables keep
the values the room has now, and what the assistant has no way to write (an
image, a sound, a theme, a file beside the scripts that is not one) stays as
it is now, since a change to one is somebody else's; only one that is gone
comes back. Commands already sent to equipment, and drivers and plugins
installed, are not the project's and are not undone.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from openavc.core import asset_tree, project_identity, project_unit, theme_tree
from openavc.core.backup_manager import BACKUPS_DIR, BackupUnreadable, write_project_zip
from openavc.core.project_loader import ProjectConfig
from openavc.core.project_replace import PreparedProject, from_backup
from openavc.core.project_swap import RECOVERY_NOTICE
from openavc.utils.fileio import flush_tree, private_dir, sync_folder
from openavc.utils.logger import get_logger
from openavc.utils.paths import files_below, safe_path_within
from openavc.utils.tree_removal import clear_tree

log = get_logger(__name__)

#: The folder of the copies, under the project's ``backups/``.
UNDO_DIR = "ai_undo"
#: How many copies are kept. A chat offers Undo on its last 10 replies, and
#: more than one can be open.
KEPT = 20
#: The most a copy may hold of images and sounds, in bytes, on a disk that
#: takes no hard links.
COPIED_AT_MOST = 100 * 1024 * 1024
#: The name of the backup an Undo takes of the project it changes.
BACKUP_REASON = "Before undoing AI changes"

_ARCHIVE = "project.zip"
_POINT = re.compile(r"[0-9a-f]{32}")
# A copy still being written after this long was left by a stop part way.
_LEFT_BEHIND_SECONDS = 3600


_USE_A_BACKUP = "To go back, restore a backup: Backups is at the bottom of the Program view."
_GONE = f"The copy of the project from before this message is no longer kept. {_USE_A_BACKUP}"
_UNREADABLE = (
    "The copy of the project from before this message could not be read, so nothing was changed. "
    f"{_USE_A_BACKUP}"
)
_ANOTHER_PROJECT = "Another project has been opened since this message was sent, so nothing was changed."


class UndoRefused(Exception):
    """A copy that is not put back, with nothing changed: ``status`` is the
    HTTP status a door answers it with, the text why."""

    def __init__(self, status: int, why: str) -> None:
        super().__init__(why)
        self.status = status


def _folder(project_file: Path) -> Path:
    return project_file.parent / BACKUPS_DIR / UNDO_DIR


# --- Making a copy --------------------------------------------------------------


def capture(project_file: Path) -> str:
    """A copy of the project at ``project_file``; returns its id. Raises the
    ``OSError`` that stopped it, with nothing left behind. Run through
    ``Engine.read_project_files``, so it never holds two projects."""
    folder = private_dir(_folder(project_file))
    point = uuid.uuid4().hex
    building = folder / f".{point}"
    try:
        building.mkdir()
        write_project_zip(
            project_file, building, _ARCHIVE, trees=(project_unit.UI_DIR, project_unit.THEMES_DIR),
        )
        _hold_assets(project_file.parent / project_unit.ASSETS_DIR, building)
        flush_tree(building)
        os.replace(building, folder / point)
        sync_folder(folder)
    except BaseException:
        clear_tree(building)
        raise
    _keep_newest(folder)
    return point


def _hold_assets(assets_dir: Path, building: Path) -> None:
    """Every image and sound under ``assets_dir`` linked into ``building``,
    or copied where the disk takes no links, up to ``COPIED_AT_MOST``."""
    copied = 0
    for archive_path, source in asset_tree.zip_entries(assets_dir):
        copied += _link_or_copy(source, building / archive_path)
        if copied > COPIED_AT_MOST:
            raise OSError(
                "The project's images and sounds are too large to copy, and this disk takes no hard links"
            )


def _link_or_copy(source: Path, target: Path) -> int:
    """``source`` at ``target``, by a hard link or else a copy. Returns the
    bytes a copy took; none for a link."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
        return 0
    except OSError:
        shutil.copy2(source, target)
        return target.stat().st_size


def _keep_newest(folder: Path) -> None:
    """The copies past the newest ``KEPT``, and any a stop left part made,
    removed. Never raises: the copy just made is kept whatever happens."""
    try:
        with os.scandir(folder) as found:
            made = {Path(entry.path): entry.stat().st_mtime for entry in found if entry.is_dir()}
    except OSError as error:
        log.warning("The copies kept for the AI Assistant's Undo could not be listed: %s", error)
        return
    finished = sorted((path for path in made if _POINT.fullmatch(path.name)), key=made.__getitem__, reverse=True)
    long_ago = time.time() - _LEFT_BEHIND_SECONDS
    left_behind = [path for path in made if path.name.startswith(".") and made[path] < long_ago]
    for old in (*finished[KEPT:], *left_behind):
        clear_tree(old)


# --- Putting one back -----------------------------------------------------------


def prepare(project_file: Path, point: str) -> PreparedProject:
    """The copy ``point`` prepared to take the running project back to it,
    read as a backup is (``project_replace.from_backup``). Raises
    ``UndoRefused`` for one that is not kept or cannot be read, and, once the
    replace starts, when another project runs by then."""
    held = _held(_folder(project_file), point)
    archive = held / _ARCHIVE
    try:
        copy = from_backup(archive)
        values = _saved_values(archive)
    except BackupUnreadable as unreadable:
        log.error("The copy of the project kept for the AI Assistant's Undo cannot be read: %s", unreadable)
        raise UndoRefused(422, _UNREADABLE) from unreadable

    def fill(dest: Path) -> None:
        if copy.fill is not None:
            copy.fill(dest)
        _fill_as_now(project_file.parent, dest)
        _fill_what_is_gone(held, dest)

    return replace(copy, backup_reason=BACKUP_REASON, fill=fill, spare=None, settle=_settle, going_back=values)


def _held(folder: Path, point: str) -> Path:
    """The folder of the copy ``point``, or its refusal."""
    held = safe_path_within(folder, point) if _POINT.fullmatch(point) else None
    if held is None or not (held / _ARCHIVE).is_file():
        raise UndoRefused(404, _GONE)
    return held


def _settle(prepared: PreparedProject, running: ProjectConfig | None) -> None:
    if running is not None and not project_identity.same_project(running.project, prepared.project.project):
        raise UndoRefused(409, _ANOTHER_PROJECT)


def _saved_values(archive: Path) -> dict[str, Any]:
    """The saved variable values the copy holds, by state key."""
    with zipfile.ZipFile(archive) as zf:
        if project_unit.STATE_FILE not in zf.namelist():
            return {}
        try:
            values = json.loads(zf.read(project_unit.STATE_FILE))
        except ValueError:
            return {}
    return values if isinstance(values, dict) else {}


def _fill_as_now(live: Path, dest: Path) -> None:
    """What stays as it is now, from the running project's folder ``live``
    into the one being staged: its images, sounds and themes, a file under
    ``scripts/`` that is not a script (no backup holds one), the saved values
    and the notice a start left."""
    for archive_path, source in asset_tree.zip_entries(live / project_unit.ASSETS_DIR):
        _link_or_copy(source, dest / archive_path)
    for archive_path, source in theme_tree.zip_entries(live / project_unit.THEMES_DIR):
        shutil.copy2(source, dest / archive_path)
    for source in _beside_the_scripts(live / project_unit.SCRIPTS_DIR):
        _link_or_copy(source, dest / source.relative_to(live))
    for name in (project_unit.STATE_FILE, RECOVERY_NOTICE):
        if (live / name).is_file():
            shutil.copy2(live / name, dest / name)


def _beside_the_scripts(scripts_dir: Path) -> list[Path]:
    """The files under ``scripts_dir`` that are not the project's scripts
    (the ``.py`` files directly in it), nor Python's own cache."""
    return [
        path for path in files_below(scripts_dir)
        if "__pycache__" not in path.parts and not (path.parent == scripts_dir and path.suffix == ".py")
    ]


def _fill_what_is_gone(held: Path, dest: Path) -> None:
    """Each image and sound the copy holds that the project no longer has."""
    for archive_path, source in asset_tree.zip_entries(held / project_unit.ASSETS_DIR):
        if not (dest / archive_path).exists():
            _link_or_copy(source, dest / archive_path)
