"""THE folder of saved reports: the newest few of one kind, on disk.

``ReportStore`` keeps the device audit's reports (``{data_dir}/audit_reports/``,
``audit/report.default_store``) and the problem reports
(``{data_dir}/problem_reports/``, ``support/problem_report.default_store``),
the newest ``REPORTS_KEPT`` of each, so closing a browser tab does not lose one.

- **Only its own names.** A name the store's pattern does not match is never
  saved, listed, served or pruned, so nothing else in the folder is touched.
- **Owner-only.** A report holds a device's address, its settings with
  passwords hidden and its recent traffic. The folder and each report are
  readable by the server's account only (``utils/fileio``): every save makes
  the folder private, and a start makes the folder and the reports an earlier
  version left the same (``make_owner_only``, from ``core/engine_lifecycle``).
- **Whole or not at all.** A report is written beside its name and renamed
  into place.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from openavc.core.checked_names import checked_file_name
from openavc.utils.fileio import atomic_write_bytes, make_private, private_dir, TempName

log = logging.getLogger("audit.report_store")

REPORTS_KEPT = 10
AUDIT_REPORT_NAME = re.compile(r"^openavc-device-audit-[a-z0-9-]+\.zip$")


def _write_private(path: Path, data: bytes) -> None:
    """``data`` in place as ``path``, whole (utils/fileio), readable by the
    server's account only from its first byte."""
    atomic_write_bytes(path, data, temp=TempName(f"{path.name}.", ".part"))


class ReportStore:
    """The newest ``keep`` report files, in one directory (the module docstring).

    Only a name ``name_pattern`` matches is saved, listed or found: the
    audit's own, ``openavc-device-audit-*.zip``, unless another is given.
    """

    def __init__(
        self, directory: Path, keep: int = REPORTS_KEPT, name_pattern: re.Pattern[str] = AUDIT_REPORT_NAME,
    ) -> None:
        self.directory = Path(directory)
        self.keep = keep
        self.name_pattern = name_pattern

    def _is_report(self, path: Path) -> bool:
        return path.is_file() and self.name_pattern.fullmatch(path.name) is not None

    def save(self, name: str, data: bytes) -> str:
        """Write ``data`` as ``name`` (made unique), prune, return the name used."""
        checked = checked_file_name(name) if self.name_pattern.fullmatch(name) else None
        if checked is None:
            raise ValueError(f"Not a report file name: {name}")
        name = checked
        private_dir(self.directory)
        final = name
        counter = 2
        while (self.directory / final).exists():
            final = name[: -len(".zip")] + f"-{counter}.zip"
            counter += 1
        _write_private(self.directory / final, data)
        self._prune()
        return final

    def replace(self, name: str, data: bytes) -> str:
        """Overwrite an existing report (a session saving itself again)."""
        path = self.path(name)
        if path is None:
            return self.save(name, data)
        private_dir(self.directory)
        _write_private(path, data)
        return name

    def make_owner_only(self) -> None:
        """The folder and each report in it readable by the server's account
        only: what an earlier version wrote there under the umask. Run at
        every start; nothing when the folder does not exist yet. A link is
        never followed."""
        if not self.directory.is_dir():
            return
        make_private(self.directory)
        for path in self.directory.iterdir():
            if not path.is_symlink() and self._is_report(path):
                make_private(path)

    def list(self) -> list[dict[str, Any]]:
        if not self.directory.is_dir():
            return []
        out = []
        for path in self.directory.iterdir():
            if self._is_report(path):
                stat = path.stat()
                out.append({"name": path.name, "size": stat.st_size, "modified": stat.st_mtime})
        out.sort(key=lambda r: r["modified"], reverse=True)
        return out

    def path(self, name: str) -> Path | None:
        """The report's path, or None when there is no such report."""
        checked = checked_file_name(name) if self.name_pattern.fullmatch(name) else None
        if checked is None:
            return None
        path = self.directory / checked
        return path if path.is_file() else None

    def delete(self, name: str) -> bool:
        path = self.path(name)
        if path is None:
            return False
        path.unlink()
        return True

    def _prune(self) -> None:
        for stale in self.list()[self.keep:]:
            try:
                (self.directory / stale["name"]).unlink()
            except OSError:
                log.debug("Could not remove old report %s", stale["name"], exc_info=True)
