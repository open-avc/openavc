"""Which panel code this server serves: one stamp for the files under web/panel.

A panel page stays open for months and its socket comes back by itself after
a restart, so without a word from the server the page goes on running the
code it loaded before an update, against the project the updated server
sends it: a kind of control the update added is a blank space there until
somebody opens the panel again.

So every ``ui.definition`` names the code the server serves
(``Engine.panel_definition_frame``), and a page that hears another name than
the first one it heard loads itself again (``web/panel/modules/panel_code.js``).
The page names its code under a path that carries this stamp
(``api/panel_files``), so the load fetches what the server now has.

The stamp is of the files' paths and bytes, not the version number: two
builds can share a version, and a build's panel can be the same as the last
one's, which is no reason to load anything again. It is worked out again only
when a file under the folder changes (its name, size or time), so an edit in
a source checkout shows at the next load without a restart.

Seeing whether a file changed means walking the folder, so a caller asked
many times at once may take a stamp worked out moments ago: a panel's first
load asks for every code file together, and a walk for each held the server
(about 6 ms a walk of the folder's 58 files on a Raspberry Pi 4, 55 files at
once). The page itself, and a panel that connects, are told the stamp of the
files as they are now.
"""

from __future__ import annotations

import hashlib
import time
from functools import lru_cache
from pathlib import Path

# Hex digits kept of the digest: enough that two panels' code never share a
# stamp, short enough to read in a log.
_STAMP_LENGTH = 16


def stamp_of(folder: Path) -> str:
    """The stamp of the files under ``folder``, by their paths and bytes.

    ``""`` for a folder that holds no file or cannot be read, which a panel
    takes as nothing said.
    """
    digest = hashlib.sha256()
    try:
        files = sorted(
            (path.relative_to(folder).as_posix(), path)
            for path in folder.rglob("*") if path.is_file()
        )
        for name, path in files:
            data = path.read_bytes()
            # Each part is led by its length, so no two folders spell the same bytes.
            digest.update(f"{len(name.encode())}:{len(data)}:".encode())
            digest.update(name.encode())
            digest.update(data)
    except OSError:
        return ""
    return digest.hexdigest()[:_STAMP_LENGTH] if files else ""


def _listing(folder: Path) -> tuple:
    """Each file under ``folder`` with its size and time: what changes when a
    file does, read without reading the files."""
    try:
        return tuple(sorted(
            (path.relative_to(folder).as_posix(), info.st_size, info.st_mtime_ns)
            for path in folder.rglob("*") if path.is_file()
            for info in (path.stat(),)
        ))
    except OSError:
        return ()


@lru_cache(maxsize=4)
def _stamp_while(folder: str, listing: tuple) -> str:
    return stamp_of(Path(folder))


#: The last stamp worked out: (the folder, when, the stamp).
_last: tuple[str, float, str] | None = None


def panel_code(reuse_for: float = 0.0) -> str:
    """THE stamp of the panel code this process serves.

    ``reuse_for`` seconds: a stamp worked out less than that long ago is
    given again without walking the folder; 0, the files as they are now.
    """
    global _last
    from openavc.system_config import WEB_PANEL_DIR

    folder = str(WEB_PANEL_DIR)
    now = time.monotonic()
    recent = _recent(folder, now, reuse_for)
    if recent is not None:
        return recent
    stamp = _stamp_while(folder, _listing(WEB_PANEL_DIR))
    _last = (folder, now, stamp)
    return stamp


def _recent(folder: str, now: float, reuse_for: float) -> str | None:
    """The last stamp worked out, when it is of ``folder`` and less than
    ``reuse_for`` seconds old."""
    if _last is None:
        return None
    of, when, stamp = _last
    return stamp if of == folder and now - when < reuse_for else None
