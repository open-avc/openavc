"""THE shared core of the platform's backup zips: a zip in place whole or not
at all, readable by the server's account only from its first byte
(``write_zip``), and the rotation that keeps the newest of one kind
(``keep_newest``). Also THE way every zip the platform writes is opened
(``new_zip``), so none refuses a file dated before 1980.

Its writers: a project backup and the same backup written again with its
logins sealed (``core/backup_manager``), the backup before an update or a
rollback (``updater/backup``) and the Project Library's zip before its logins
move (``core/project_library``). What goes in each zip, what it is called and
how many are kept are each writer's own. Stdlib and ``utils/fileio`` only, so
the updater reads it without the project runtime.

A zip is written to a temporary file beside where it goes, named
``.<name>.<random>.tmp`` so that no list and no rotation takes it for a
backup, flushed to disk, then renamed into place and the rename flushed
too (``utils/fileio``), so a power cut never leaves a backup in place
empty. ``mkstemp`` creates it owner-only and the rename keeps that, so a
backup is never in place readable by another account. A write that fails, the disk full part way or the rename refused,
removes the temporary file and raises. One a power cut stopped cannot: its
temporary file stays until the next zip written in that folder, which removes
it first (``_remove_abandoned``).

The rotation orders by when each zip was written, never by its name: a name
that holds a version sorts 0.9.0 after 0.13.0. A project backup and an
update's backup can share one folder (a project kept at the data root), so
each rotation reads only the names its own pattern matches.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import time
import zipfile
from collections.abc import Callable, Collection
from pathlib import Path

from openavc.utils.fileio import flush_file, sync_folder

log = logging.getLogger(__name__)


#: How long a temporary file goes unwritten before it is taken for one that a
#: power cut left: far longer than a slow card takes to flush a large backup,
#: which another program may be doing.
ABANDONED_AFTER_SECONDS = 3600

#: A temporary file's name, as ``write_zip`` has ``mkstemp`` make it.
_UNFINISHED = re.compile(r"\..+\.[a-z0-9_]{8}\.tmp")

#: The names of the temporary files this program is writing now, left alone
#: whatever their dates say: a clock set forward once the network gives the
#: time makes one look old.
_being_written: set[str] = set()

#: The earliest date a zip can hold.
ZIP_EPOCH = (1980, 1, 1, 0, 0, 0)


class _AnyDateZip(zipfile.ZipFile):
    """A zip that dates a member written by name 1 January 1980 while the
    clock reads earlier; ``strict_timestamps=False`` does the same for a file
    written from disk."""

    def writestr(self, zinfo_or_arcname, data, compress_type=None, compresslevel=None):
        if not isinstance(zinfo_or_arcname, zipfile.ZipInfo) and time.localtime(time.time()).tm_year < 1980:
            zinfo_or_arcname = self._dated_1980(zinfo_or_arcname)
        return super().writestr(zinfo_or_arcname, data, compress_type, compresslevel)

    def _dated_1980(self, name: str) -> zipfile.ZipInfo:
        """The member ``writestr`` would make for ``name``, dated ZIP_EPOCH."""
        info = zipfile.ZipInfo(name, date_time=ZIP_EPOCH)
        info.compress_type = self.compression
        info.external_attr = (0o40775 << 16) | 0x10 if name.endswith("/") else 0o600 << 16
        return info


def new_zip(file) -> zipfile.ZipFile:
    """A deflated zip opened for writing at ``file`` (a path or a buffer).

    A zip cannot hold a date before 1980, and a computer with no clock
    battery that started without network time reads 1970 for a while, and
    has files dated then: every backup and update made then, or that took
    one of those files, was refused. Such a member goes in dated 1 January
    1980."""
    return _AnyDateZip(file, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False)


def write_zip(
    folder: Path,
    name: str,
    fill: Callable[[zipfile.ZipFile], None],
    *,
    place: Callable[[Path], Path] | None = None,
) -> Path:
    """A zip written by ``fill`` and put in ``folder`` once it is complete
    (the module docstring). ``place`` renames the finished temporary file
    into its name and returns where it went, for a writer that picks the name
    only then (a project backup takes the first free one under the save
    lock); without it the zip goes to ``folder / name``, replacing one there.
    Returns the zip; raises whatever stopped it, with nothing left behind."""
    _remove_abandoned(folder)
    fd, tmp_name = tempfile.mkstemp(dir=str(folder), prefix=f".{name}.", suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    _being_written.add(tmp.name)
    try:
        with new_zip(tmp) as zf:
            fill(zf)
        flush_file(tmp)
        if place is not None:
            target = place(tmp)
        else:
            target = folder / name
            os.replace(tmp, target)
        sync_folder(target.parent)
        return target
    finally:
        _remove_leftover(tmp)
        _being_written.discard(tmp.name)


def _remove_abandoned(folder: Path) -> None:
    """The temporary files in ``folder`` that a power cut left, removed: named
    as ``write_zip`` names one, not being written here, and unwritten for
    ``ABANDONED_AFTER_SECONDS``."""
    before = time.time() - ABANDONED_AFTER_SECONDS
    unfinished = [path for path in folder.glob(".*.tmp") if _UNFINISHED.fullmatch(path.name)]
    for path in unfinished:
        if path.name not in _being_written and _written_before(path, before):
            _remove_leftover(path)


def _written_before(path: Path, when: float) -> bool:
    """Whether ``path`` was last written before ``when``; one that is gone
    already was not."""
    try:
        return path.stat().st_mtime < when
    except OSError:
        return False


def _remove_leftover(tmp: Path) -> None:
    """A temporary file a write left when it stopped, removed; gone already
    once the zip is in place. One that cannot be removed is logged, and what
    stopped the write is what the writer hears."""
    try:
        tmp.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("Could not remove the unfinished backup %s: %s", tmp.name, exc)


def keep_newest(folder: Path, pattern: str, keep: int, *, spare: Collection[Path] = ()) -> int:
    """Remove the zips in ``folder`` matching ``pattern`` past the newest
    ``keep`` (``remove_past_newest``). Returns how many were removed."""
    return remove_past_newest(list(folder.glob(pattern)), keep, spare=spare)


def remove_past_newest(candidates: list[Path], keep: int, *, spare: Collection[Path] = ()) -> int:
    """Remove the zips in ``candidates``, one rotation, past the newest
    ``keep``, by when each was written. Each in ``spare`` is neither removed
    nor counted, so the folder holds that many more while they are spared:
    the backup a restore is about to read, which is the oldest when somebody
    goes back the furthest, or the backups a start is about to try. Paths
    are compared resolved, since a folder reached through a link names the
    same file two ways. A zip that cannot be removed is logged and left.
    Returns how many were removed."""
    if spare:
        spared = {path.resolve() for path in spare}
        candidates = [path for path in candidates if path.resolve() not in spared]
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    removed = 0
    for old in candidates[keep:]:
        try:
            old.unlink()
        except OSError as exc:
            log.warning("Could not remove the old backup %s: %s", old.name, exc)
            continue
        removed += 1
        log.debug("Removed the old backup %s", old.name)
    return removed
