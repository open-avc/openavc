"""The two files a safety net keeps beside system.json: the marker, there
while a change is waiting for the Programmer to be opened, and the notice, the
one sentence said to the next Programmer load once the change has gone back.

A safety net undoes a setting that may have cut its own author off, unless
somebody shows they can still get in. There are two, each with its own files
and its own rule: who can connect (``listen_safety_net.py``) and this device's
address (``system/address_safety_net.py``).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.utils.logger import get_logger

log = get_logger(__name__)


def _write(path: Path, data: dict[str, Any]) -> None:
    from openavc.utils.fileio import atomic_write_text

    atomic_write_text(path, json.dumps(data, indent=2))


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@dataclass(frozen=True)
class SafetyNetFiles:
    marker_name: str
    notice_name: str

    def read(self, data_dir: Path) -> dict[str, Any] | None:
        """The armed marker, or None."""
        return _read(data_dir / self.marker_name)

    def write(self, data_dir: Path, marker: dict[str, Any]) -> None:
        _write(data_dir / self.marker_name, marker)

    def disarm(self, data_dir: Path) -> None:
        path = data_dir / self.marker_name
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            log.warning("Could not remove %s", path, exc_info=True)

    def leave_notice(self, data_dir: Path, message: str) -> None:
        _write(data_dir / self.notice_name, {"message": message, "at": time.time()})

    def take_notice(self, data_dir: Path) -> str | None:
        """The notice's sentence, once."""
        path = data_dir / self.notice_name
        notice = _read(path)
        if notice is None:
            return None
        try:
            path.unlink()
        except OSError:
            pass
        return str(notice.get("message") or "") or None
