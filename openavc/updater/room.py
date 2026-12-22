"""Whether the disk has room for an update.

Asked twice by ``UpdateManager``: before the update changes anything
(``require_room_for_update``: its backup and its download together, so a
refused update leaves no backup behind and the free space it names is the free
space there is), and again before the download, since the disk may have filled
meanwhile (``require_room_to_download``).
"""

from __future__ import annotations

import math
import shutil
from pathlib import Path

from openavc.updater.backup import most_a_backup_takes

#: Free space an update needs beside its backup: the download, and what
#: applying it writes.
ROOM_FOR_THE_UPDATE = 500 * 1000 * 1000
_MB = 1000 * 1000


class NoRoomForUpdate(RuntimeError):
    """The disk has no room for the update; its text is the sentence the run
    ends with, after "Update failed: "."""

    def __init__(self, needed: int, free: int) -> None:
        from openavc.drivers.command_files import describe_size

        short = math.ceil((needed - free) / _MB) * _MB
        super().__init__(
            f"the disk does not have room for this update: it needs {describe_size(needed)} free "
            f"and has {describe_size(free)}. Free up at least {describe_size(short)}, then try again."
        )


def require_room_for_update(data_dir: Path, project_path: Path | None) -> None:
    """Raise ``NoRoomForUpdate`` when the disk cannot take the update's backup
    and its download. What a backup holds that cannot be read is the backup's
    own to say."""
    try:
        backup = most_a_backup_takes(data_dir, project_path)
    except OSError:
        backup = 0
    _require(data_dir, ROOM_FOR_THE_UPDATE + backup)


def require_room_to_download(folder: Path) -> None:
    """Raise ``NoRoomForUpdate`` when the disk ``folder`` is on cannot take
    the download."""
    _require(folder, ROOM_FOR_THE_UPDATE)


def _require(folder: Path, needed: int) -> None:
    free = shutil.disk_usage(str(folder)).free
    if free < needed:
        raise NoRoomForUpdate(needed, free)
