"""Where a driver's collections are in the driver folder: the file beside the
driver that goes wherever it goes (``driver_file_kind.collections_file``), and
in the folder's ``.collections/`` what this system alone knows of it: the file
as it last came in, from the driver library or from a file, which tells what
was changed here since, and which of its scripts somebody here has read.

All of it goes with the driver when that is removed (``forget``) and to its new
name when it gets another (``move``). A Python driver and a definition of the
same name have one file between them, which stays while either does. What is in
the file is ``core/driver_collections``'s.
"""

from __future__ import annotations

from pathlib import Path

from openavc.drivers.driver_file_kind import COLLECTIONS_SUFFIX, collections_file

_KNOWN = ".collections"

#: The kinds of driver file, the one that serves where there are both first.
KINDS = (".py", ".avcdriver")


def file_beside(main: Path) -> Path:
    return main.with_name(collections_file(main.name))


def library_copy(main: Path) -> Path:
    """The file as it came in, when that was last from the driver library."""
    return main.parent / _KNOWN / f"{main.stem}.library.json"


def imported_copy(main: Path) -> Path:
    """The file as it came in, when that was last with a driver file somebody imported."""
    return main.parent / _KNOWN / f"{main.stem}.imported.json"


def read_marks(main: Path) -> Path:
    """The versions whose scripts somebody has been shown, a line each."""
    return main.parent / _KNOWN / f"{main.stem}.read"


def _all(main: Path) -> tuple[Path, ...]:
    return file_beside(main), library_copy(main), imported_copy(main), read_marks(main)


def driver_of(collections: Path) -> Path | None:
    """The driver file a collections file is beside, None for one with none."""
    stem = collections.name.removesuffix(COLLECTIONS_SUFFIX)
    return next((main for kind in KINDS if (main := collections.with_name(f"{stem}{kind}")).is_file()), None)


def forget(main: Path) -> None:
    """Remove the collections of a driver file that was removed, unless a
    driver of the same name is still there, whose they are too."""
    if not any(main.with_suffix(kind).is_file() for kind in KINDS):
        for path in _all(main):
            path.unlink(missing_ok=True)


def move(old: Path, new: Path) -> None:
    """Have the driver file ``new`` take over the collections of ``old``, which
    it takes the place of, unless it has its own."""
    if old.stem == new.stem or file_beside(new).exists():
        return
    for was, now in zip(_all(old), _all(new)):
        if was.is_file():
            was.replace(now)
