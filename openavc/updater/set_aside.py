"""THE reader of an update set aside: ``apply-update.retry`` in the data folder.

On Linux, the Raspberry Pi, appliance hardware and macOS the root helper
(update-helper.sh, openavc-macos-run.sh, through installer/apply-lib.sh's
defer_update) writes it, before this process exists, for an update that failed
for a reason about the box at that moment (a dependency sync or venv rebuild, a
swap that could not be made), and tries it again at the next start. That is
invisible from the server otherwise: the install still works, the server
reports healthy, and the only trace is a line in a boot log nobody reads.
Surfacing it is what makes an appliance stuck on its golden baseline
discoverable from the Updates page.

On Windows the installer writes it, for an update whose service it could not
set up (installer/setup.iss, RecordServiceFailure), and an earlier installer
run to get the system going again leaves it. There a record for the version
that runs or an earlier one is no update still waiting, and is not reported;
the helper's record elsewhere can name a downgrade the cloud sent, so it is
read whatever its version.

Read-only on purpose: the file is the helper's (or the installer's), and
clearing it here would cancel the retry it exists to schedule.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from openavc.updater.checker import still_an_update

log = logging.getLogger(__name__)

RECORD_NAME = "apply-update.retry"


def _attempts(data: dict[str, Any]) -> int:
    try:
        return int(data.get("attempts", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _record(path: Path) -> dict[str, Any] | None:
    """The record's fields, or None when there is none that names a version."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("Could not read deferred-update record at %s; ignoring", path)
        return None
    if not isinstance(data, dict) or not data.get("to_version"):
        return None
    return data


def read_set_aside(data_dir: Path, running: str, *, by_installer: bool) -> dict[str, Any] | None:
    """The update set aside in ``data_dir``, or None: its version, attempts,
    reason and whether nothing will try it again. ``by_installer`` is a
    Windows install, whose installer writes the record (the module's
    docstring says what that changes)."""
    data = _record(Path(data_dir) / RECORD_NAME)
    if data is None:
        return None
    if by_installer and not still_an_update(str(data["to_version"]), running):
        return None
    return {
        "to_version": str(data["to_version"]),
        "attempts": _attempts(data),
        "reason": str(data.get("reason", "")),
        # The helper owns the attempt ceiling and records whether it has
        # been reached, so nothing here or in the IDE keeps a second copy
        # of that number. An older record without the field predates the
        # ceiling and is still going to be retried.
        "final": bool(data.get("final", False)),
    }
