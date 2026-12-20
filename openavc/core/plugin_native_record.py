"""What each native download put in ``plugin_repo/.deps/``, so an install
that names the same download again fetches nothing.

A file the installer extracts from a download its entry pins by ``sha256``
gets a record (``.deps/.downloaded/<file name>.json``): the download's
SHA-256, the archive member the file came from, and the SHA-256 of the file
as written. A later install of an entry that names the same download and the
same member leaves the file as it is when it still has those bytes
(``already_here``). Anything else is downloaded again, as before: an entry
that names another download (a plugin update that moves its pin, or another
plugin that pins another build of the same file), a file deleted or changed
since, a record that is missing or cannot be read, and an entry that names
no ``sha256``, which nothing can tell apart from another download.

Two rules worth knowing before changing this:

- The record is written after the file is in place (``remember``), and the
  file's own bytes are checked against it every time, so a crash between the
  two, a record that could not be written, or another install that replaced
  the file leaves a record that no longer matches, and the next install
  downloads again rather than trusting it.
- Plugins share ``.deps/``, so two that pin different downloads of the same
  file name replace each other's file on each install, as they did before
  records were kept: the record is the last install's, as the file is.
  Neither is chosen over the other; the log names the replacement.
"""

import hashlib
import json
from pathlib import Path

from openavc.utils.fileio import TempName, atomic_write_text
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The folder in ``.deps/`` the records are kept in.
RECORDS_DIR = ".downloaded"

_CHUNK = 1024 * 1024


def pinned_digest(platform_info: dict) -> str | None:
    """The SHA-256 a download entry pins its file by, in lower case; None
    when it names none."""
    named = platform_info.get("sha256")
    return str(named).strip().lower() if named else None


def file_digest(path: Path) -> str:
    """The SHA-256 of the file at ``path``. Raises OSError when it cannot
    be read."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _record_path(target: Path) -> Path:
    return target.parent / RECORDS_DIR / f"{target.name}.json"


def _source(platform_info: dict) -> dict | None:
    """What a record says a file came from: the download and its member."""
    pinned = pinned_digest(platform_info)
    if pinned is None:
        return None
    return {"sha256": pinned, "extract": str(platform_info.get("extract", ""))}


def _read(target: Path) -> dict | None:
    try:
        record = json.loads(_record_path(target).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def already_here(dep_name: str, target: Path, platform_info: dict) -> bool:
    """True when ``target`` holds the file this entry's download and member
    give, as recorded when it was written, with the bytes it had then. Reads
    the whole file (sync; run via to_thread)."""
    source = _source(platform_info)
    record = _read(target)
    if source is None or record is None:
        return False
    if {key: record.get(key) for key in source} != source:
        log.info(f"Native dep '{dep_name}': {target.name} in {target.parent} is another download; replacing it")
        return False
    try:
        return file_digest(target) == record.get("file_sha256")
    except OSError:
        return False


def remember(target: Path, platform_info: dict, written_digest: str) -> None:
    """Record that ``target`` now holds the file with SHA-256
    ``written_digest`` from this entry's download. An entry that names no
    ``sha256`` is not recorded, and a record that cannot be written is
    logged and left: the next install downloads again."""
    source = _source(platform_info)
    if source is None:
        return
    path = _record_path(target)
    try:
        path.parent.mkdir(exist_ok=True)
        atomic_write_text(
            path, json.dumps({**source, "file_sha256": written_digest}), 0o644,
            temp=TempName(f".{path.name}.", ""),
        )
    except OSError as e:
        log.warning(f"Could not record what {target.name} was extracted from; the next install downloads it again: {e}")
