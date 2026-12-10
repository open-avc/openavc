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
"""

from __future__ import annotations

import hashlib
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


def panel_code() -> str:
    """THE stamp of the panel code this process serves."""
    from openavc.system_config import WEB_PANEL_DIR

    return _stamp_while(str(WEB_PANEL_DIR), _listing(WEB_PANEL_DIR))
