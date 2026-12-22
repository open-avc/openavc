"""THE way a file the server keeps is written in place, and the owner-only
rule for what holds a login.

A file the server keeps and rewrites where it lies (project.avc,
state.json, system.json, cloud.json, panel approvals, themes, script
sources, a Python driver, custom control files, assets, the update and
rollback markers) goes through ``atomic_write_bytes`` /
``atomic_write_text``, or ``replace_durably`` for a temp file its writer
built itself, so a crash or a power cut at any moment leaves the old file or
the new one, whole: the new contents reach the disk before the rename, and
the rename before the call returns. ``tests/test_durable_writes.py`` holds
every module that renames a file itself to a list of renames that move what
is already on disk. A file written new into a folder made for it (an
install, an import, a staged swap) is the folder owner's to flush, as
core/project_swap does for what it stages, core/plugin_installer for a
plugin's folder and core/project_library for a copy;
``tests/test_new_folders_reach_the_disk.py`` holds every plain write to a
list that names its owner. A write that runs on the event
loop and can be large (an upload, a download) goes through
``asyncio.to_thread``: the flush takes as long as the disk needs. A rename alone is not enough: appliance
hardware mounts its storage so that nothing writes a renamed file's contents
out first, and there a power cut a few seconds after a save could bring the
file back empty. ``sync_folder`` and ``flush_file`` are the two flushes,
``flush_tree`` both over a folder written whole (an install, a Library copy,
core/project_swap.py's staged swap) and ``flush_written`` over the files
added to a folder that holds others.

A folder or file that holds a login is readable by the server's account only
on POSIX (``private_dir``, ``make_private``): 0700 for a folder, 0600 for a
file. On Windows it inherits the data folder's ACL, which the installer
restricts (``installer/secure-data-dir.bat``) and chmod cannot change, so
nothing is set there.
"""

from __future__ import annotations

import logging
import os
import stat
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

log = logging.getLogger(__name__)

_FOLDER = stat.S_IRWXU
_FILE = stat.S_IRUSR | stat.S_IWUSR


def make_private(path: Path) -> bool:
    """``path``, a folder or a file, readable by its owner only on POSIX. A
    link is never followed: it is left as it is. False, with a warning in the
    log, when the mode cannot be set (a file another account owns); never
    raises, so what was being written goes ahead."""
    if os.name != "posix" or path.is_symlink():
        return False
    try:
        os.chmod(path, _FOLDER if path.is_dir() else _FILE)
    except OSError as exc:
        log.warning("Could not make %s readable by this account only: %s", path, exc)
        return False
    return True


def open_private(path: Path) -> BinaryIO:
    """``path`` opened to be written from nothing, readable by its owner only
    on POSIX from the moment it exists; a file already there is replaced, so
    its mode is not kept. Raises OSError when it cannot be."""
    path.unlink(missing_ok=True)
    return open(path, "wb", opener=lambda name, flags: os.open(name, flags, _FILE))


def private_dir(path: Path) -> Path:
    """``path``, made if needed, readable by its owner only (``make_private``).
    The mode is set after ``mkdir``, whose own mode the umask masks and which
    leaves a folder that exists as it is. Raises OSError when the folder
    cannot be made."""
    path.mkdir(parents=True, exist_ok=True)
    make_private(path)
    return path


def sync_folder(folder: Path) -> None:
    """The folder's own list of names on disk, so a rename in it is kept
    through a power cut. Not every system opens a folder (Windows): there the
    rename is as durable as the system makes it. Never raises."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def flush_file(path: Path) -> None:
    """``path``'s contents on disk. Windows flushes only a file opened for
    writing, and one that is read-only there is left as durable as the system
    makes it; elsewhere the file is opened for reading, so a file that kept a
    read-only mode is flushed too. Raises OSError when it cannot be opened."""
    if os.name == "nt":
        try:
            with open(path, "r+b") as handle:
                os.fsync(handle.fileno())
        except PermissionError:
            pass
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def flush_tree(root: Path) -> None:
    """Everything under ``root`` on disk: each file's contents, then each
    folder's list of names, the deepest first, then ``root``'s own name in
    the folder above it. A file under a name nothing held is kept empty
    through a power cut until its contents are written out (ext4's delayed
    allocation), so a folder written whole (an install, a Library copy, a
    staged project swap) is flushed before anything counts on it. A link is
    neither followed nor flushed."""
    for folder, _folders, files in os.walk(root, topdown=False):
        here = Path(folder)
        for name in files:
            path = here / name
            if not path.is_symlink() and path.is_file():
                flush_file(path)
        sync_folder(here)
    sync_folder(root.parent)


def flush_written(root: Path, files: Iterable[Path]) -> None:
    """``files``, written new below ``root`` beside others that were there
    already, on disk: each one's contents, then the list of names of each
    folder from it up to ``root``."""
    folders = {root}
    for path in files:
        flush_file(path)
        folders.update(above for above in path.parents if above.is_relative_to(root))
    for folder in sorted(folders, key=lambda folder: len(folder.parts), reverse=True):
        sync_folder(folder)


def replace_durably(tmp: str | Path, path: str | Path) -> None:
    """``tmp``, a finished file beside ``path``, put in its place so that a
    power cut at any moment leaves the old file or the new one, whole: the
    contents on disk first, then the rename, then the folder's names. A file
    renamed over another before its contents are written out can come back
    empty after a power cut wherever the file system does not write them out
    first by itself (appliance hardware, Windows, the Mac)."""
    flush_file(Path(tmp))
    os.replace(tmp, path)
    sync_folder(Path(path).parent)


@dataclass(frozen=True)
class TempName:
    """How the temp file beside the target is named while it is written: a
    leading dot keeps it out of a folder's listing, and a writer whose
    folder is listed or swept by name picks what the listing passes over."""

    prefix: str | None = None
    suffix: str = ".tmp"


_ANY_TEMP = TempName()


def _write_through_temp(
    path: Path, write: Callable[[int], None], mode: int | None, temp: TempName,
) -> None:
    """A temp file beside ``path``, filled by ``write`` (handed its open
    descriptor, which it closes) and on disk, then put in place
    (``replace_durably``); the temp file removed on any failure."""
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=temp.prefix, suffix=temp.suffix)
    try:
        write(fd)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    sync_folder(path.parent)


def atomic_write_bytes(
    path: Path, data: bytes, mode: int | None = None, *, temp: TempName = _ANY_TEMP,
) -> None:
    """Write bytes to ``path`` so that a crash or a power cut at any moment
    leaves the old file or the new one, whole (``replace_durably``).

    The file is readable by its owner only (``mkstemp``), unless ``mode`` is
    given: it is applied to the temp file before the rename, so the file is
    never in place with any other permissions. Raises OSError when the file
    cannot be written; the old file is then left as it was.
    """
    def write(fd: int) -> None:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    _write_through_temp(path, write, mode, temp)


def atomic_write_text(
    path: Path, content: str, mode: int | None = None, *, temp: TempName = _ANY_TEMP,
) -> None:
    """``atomic_write_bytes`` for text, as UTF-8 with the platform's line
    endings (a text-mode write)."""
    def write(fd: int) -> None:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

    _write_through_temp(path, write, mode, temp)
