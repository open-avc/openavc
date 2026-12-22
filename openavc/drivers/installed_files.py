"""The files one installed driver is, and THE rule that leaves one.

A driver id may be declared by several files in the driver folder: a
definition beside a Python driver, a renamed copy beside the file named for
the id. ``files_of`` finds them all, of either kind. ``remove_driver_file``
removes one with the companions that travel with it, which the uninstall asks
for each of them.

``remove_other_copies`` runs once a door has brought a driver in (an import, a
community install, an update): every other file of the id goes, so the one
brought in still serves the id after a restart. A companion goes with its copy
unless it is the arriving driver's own (``own_companions``, asked before the
swap, when the folder still says what was there).

Which of several files serves an id is ``driver_loader.serving_file``'s, and
putting a file in place is ``driver_change.admit``'s. Logs as
``openavc.api.routes.drivers``, as ``driver_change`` does.
"""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from openavc.drivers.driver_change import DriverChange, same_file
from openavc.drivers.driver_loader import (
    DISCOVERY_COMPANION_SUFFIX,
    DRIVER_EXTENSION,
    companion_names,
    driver_companions,
    driver_files_for,
    own_discovery_file_name,
)
from openavc.drivers.python_modules import forget_module
from openavc.utils.logger import get_logger

log = get_logger("openavc.api.routes.drivers")


def files_of(driver_repo: Path, driver_id: str) -> list[Path]:
    """Every file in the driver folder that is driver ``driver_id``,
    definitions first, a renamed copy included."""
    return [
        *driver_files_for(driver_repo, driver_id, DRIVER_EXTENSION),
        *driver_files_for(driver_repo, driver_id, ".py"),
    ]


def yaml_companion(main_file: Path, driver_repo: Path) -> Path | None:
    """The companion file an installed YAML driver owns: the one the uninstall
    removes with it and an update replaces.

    Only a ``_discovery.py`` file in the driver folder itself, the one the
    YAML owns (``own_discovery_file_name``). A name that resolves outside the
    folder (a link), or any other ``.py``, is the user's own and is never
    touched. ``None`` for a Python driver too, whose companions go by name
    (``driver_companions``), and for a YAML that cannot be read.
    """
    if main_file.suffix != DRIVER_EXTENSION:
        return None
    name = own_discovery_file_name(main_file)
    if name is None:
        return None
    candidate = driver_repo / name
    try:
        candidate.resolve().relative_to(driver_repo.resolve())
    except ValueError:
        return None
    if candidate.exists() and candidate.name.endswith(DISCOVERY_COMPANION_SUFFIX):
        return candidate
    return None


def remove_driver_file(
    deleted_file: Path, driver_repo: Path, keep: Collection[str] = ()
) -> None:
    """Remove one installed driver file and the companions that travel with
    it, except those named in ``keep``.

    A YAML's declared companion goes too: the install fetches the pair as one
    unit, and a companion left behind would clutter the Code tab and the
    Installed Drivers panel with an orphaned probe file. Python drivers carry
    their companions by naming convention rather than a YAML declaration; the
    discovery and sim siblings go to match the install side, which fetches them
    as part of the same install.
    """
    if deleted_file.suffix == ".py":
        companions = driver_companions(deleted_file)
    else:
        declared = yaml_companion(deleted_file, driver_repo)
        companions = [declared] if declared is not None else []
    for path in (deleted_file, *(c for c in companions if c.name not in keep)):
        path.unlink(missing_ok=True)
    if deleted_file.suffix == ".py":
        forget_module(deleted_file)


def own_companions(change: DriverChange) -> set[str]:
    """The names in the folder that are the arriving driver's own, asked
    before it is swapped in: the files it brings, the discovery file a
    definition names, and the conventional companions of the Python file it
    is written over."""
    kept = change.folder / change.main
    named = kept.suffix == DRIVER_EXTENSION or kept.is_file()
    return {
        *change.files,
        *(companion_names(change.main, change.files[change.main]) if named else ()),
    }


def remove_other_copies(change: DriverChange, driver_id: str, own: Collection[str]) -> None:
    """Remove every other file that is driver ``driver_id``, now that the one
    ``change`` brought is the driver, each with its companions except the
    driver's ``own``. A replaced Python copy's companions move to a new Python
    file's name instead (``_move_companions``). A copy that cannot be removed
    is logged and left: the new driver is in and runs."""
    kept = change.folder / change.main
    for other in files_of(change.folder, driver_id):
        if same_file(other, kept):  # one file under two names where case is ignored
            continue
        try:
            if other.suffix == kept.suffix == ".py":
                _move_companions(other, kept, dropped=change.removes)
            remove_driver_file(other, change.folder, keep=own)
        except OSError as e:
            log.warning(
                f"Driver '{driver_id}': {other.name}, which {kept.name} replaces, could not be "
                f"removed and may serve the driver again at the next start. Delete it: {e}"
            )
            continue
        log.info(f"Driver '{driver_id}': removed {other.name}, replaced by {kept.name}")


def _move_companions(other: Path, kept: Path, dropped: Collection[str]) -> None:
    """A replaced Python copy's simulator and discovery files move to the kept
    name, unless the kept name has its own, which wins, or the change
    ``dropped`` that name (the new version ships without it)."""
    for companion in driver_companions(other):
        target = kept.with_name(f"{kept.stem}{companion.name[len(other.stem):]}")
        if not target.exists() and target.name not in dropped:
            companion.rename(target)
