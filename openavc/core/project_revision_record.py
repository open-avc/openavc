"""THE record that lets a project's revision outlast a restart.

A revision is minted per change and per run (``core/project_revision``), so
without a record every restart would start a new run of them, and an edit the
Programmer kept across a page reload would come back as a conflict even with
nothing changed. After each change the project file holds, the running
revision is written here with a fingerprint of the file (its SHA-256), the
file's path and the project format version (``write``). A start takes it back
only when all three still describe the file it loaded (``read``): a file
changed while the system was stopped, a save that landed without its record,
another project file, or a format a migration did not write back each start
a new revision, as before records.

The record sits at the data folder's root, a file no backup carries: a project
backup, an export and a library copy take the project's own files
(``core/project_unit``), and an update's backup the data folder's files it
names (``updater/backup._DATA_ROOT_FILES``). Engine-free.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from openavc.core.project_migration import CURRENT_VERSION
from openavc.utils.fileio import atomic_write_text

RECORD_FILENAME = "project_revision.json"

#: The project format a record is made at, and the one a start reads it at.
FORMAT_VERSION = CURRENT_VERSION


def record_path() -> Path:
    from openavc.system_config import get_data_dir

    return get_data_dir() / RECORD_FILENAME


def fingerprint(project_path: Path) -> str | None:
    """The SHA-256 of the project file's bytes, or None when it cannot be read."""
    try:
        return hashlib.sha256(Path(project_path).read_bytes()).hexdigest()
    except OSError:
        return None


def _where(project_path: Path) -> str:
    return str(Path(project_path).resolve())


def write(project_path: Path, revision: str) -> None:
    """Record ``revision`` as the one the project file now holds. With no file
    to read, any record is removed, so no start takes a revision back for a
    file it does not describe. Raises the OSError a write raises."""
    held = fingerprint(project_path)
    path = record_path()
    if held is None:
        path.unlink(missing_ok=True)
        return
    record = {"project": _where(project_path), "sha256": held, "format": FORMAT_VERSION, "revision": revision}
    atomic_write_text(path, json.dumps(record, indent=2))


def read(project_path: Path) -> str | None:
    """The revision recorded for the project file as it is now, or None: no
    record, one for another file or format, or a file whose bytes changed."""
    try:
        record = json.loads(record_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or not isinstance(record.get("revision"), str):
        return None
    if record.get("project") != _where(project_path) or record.get("format") != FORMAT_VERSION:
        return None
    if record.get("sha256") != fingerprint(project_path):
        return None
    return record["revision"] or None
