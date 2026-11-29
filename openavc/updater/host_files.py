"""THE reader of the files an update kept because someone changed them.

Every start, the root helper (update-helper.sh, the macOS run wrapper, through
installer/apply-lib.sh's refresh_host_files) brings what the install laid down
outside its code tree (installer/host-files/manifest: a Raspberry Pi image's
launchers, units and rules, a Mac's launch settings) to the release it runs. A
file that matches no version the project shipped was changed on this system,
so it is kept and the release's version saved beside it as ``<path>.new``; the
helper lists each such path, one a line, in the note read here, which the
Updates page shows until the ``.new`` is deleted. The note is the helper's, in
a folder only root writes, and rewritten each start (gone when nothing is
listed), so it is only read here.
"""

from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

#: The helper's note of the files it kept (``HOST_KEPT`` in
#: installer/update-helper.sh and installer/openavc-macos-run.sh).
KEPT_NOTE = Path("/etc/openavc-host-files/kept")


def kept_host_files(note: Path = KEPT_NOTE) -> list[str]:
    """The paths the last start kept as changed on this system, each with the
    release's version beside it as ``<path>.new``; empty when there are none."""
    try:
        text = note.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError):
        log.warning("Could not read the note of kept files at %s", note)
        return []
    return [line for line in (raw.strip() for raw in text.splitlines()) if line.startswith("/")]
