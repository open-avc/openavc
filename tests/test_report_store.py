"""The folder of saved reports (``openavc/audit/report_store.py``): the newest
few kept, only the store's own names touched, and every report readable by the
server's account only, a start included."""

from __future__ import annotations

import os
import re
import stat
import sys
import time

import pytest

from openavc.audit.report_store import ReportStore

owner_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")


def test_the_store_keeps_the_newest_and_refuses_odd_names(tmp_path):
    store = ReportStore(tmp_path / "audit_reports", keep=3)
    names = []
    past = time.time() - 100
    for i in range(5):
        saved = store.save("openavc-device-audit-acme-widget-20260925-1200.zip", b"zip%d" % i)
        # Oldest first, each still older than the next save.
        os.utime(store.path(saved), (past + i, past + i))
        names.append(saved)
    assert names[1] == "openavc-device-audit-acme-widget-20260925-1200-2.zip"
    listed = [r["name"] for r in store.list()]
    assert listed == list(reversed(names))[:3]
    assert store.path("../secrets.zip") is None
    assert store.path("report.json") is None
    with pytest.raises(ValueError):
        store.save("../x.zip", b"")
    assert store.delete(listed[0]) is True
    assert store.delete(listed[0]) is False


def test_a_store_given_its_own_name_pattern_keeps_only_those_files(tmp_path):
    store = ReportStore(tmp_path, name_pattern=re.compile(r"^acme-widget-report-[a-z0-9-]+\.zip$"))
    saved = store.save("acme-widget-report-20260925-1200.zip", b"zip")
    (tmp_path / "openavc-device-audit-acme-widget-20260925-1200.zip").write_bytes(b"audit")
    assert [r["name"] for r in store.list()] == [saved]
    assert store.path("openavc-device-audit-acme-widget-20260925-1200.zip") is None
    with pytest.raises(ValueError):
        store.save("openavc-device-audit-acme-widget-20260925-1200.zip", b"")


@owner_only
def test_a_saved_report_and_its_folder_are_owner_only_whatever_the_umask(tmp_path):
    folder = tmp_path / "audit_reports"
    folder.mkdir(mode=0o755)
    (folder / "openavc-device-audit-acme-widget-20260925-1100.zip").write_bytes(b"older")
    store = ReportStore(folder)
    previous = os.umask(0o022)
    try:
        saved = store.save("openavc-device-audit-acme-widget-20260925-1200.zip", b"zip")
        replaced = store.replace(saved, b"zip again")
    finally:
        os.umask(previous)

    # The folder too, so a report saved before this held is hidden with it.
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(store.path(saved).stat().st_mode) == 0o600
    assert replaced == saved
    assert stat.S_IMODE(store.path(replaced).stat().st_mode) == 0o600


@owner_only
def test_a_start_makes_the_reports_an_earlier_version_left_owner_only():
    from openavc.core import engine_lifecycle
    from openavc.support import problem_report
    from openavc.system_config import get_data_dir

    left = [
        get_data_dir() / "audit_reports" / "openavc-device-audit-acme-widget-20261101-1200.zip",
        get_data_dir() / "problem_reports" / "openavc-problem-report-acme-widget-20261101-1200.zip",
    ]
    for path in left:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.parent.chmod(0o755)
        path.write_bytes(b"zip")
        path.chmod(0o644)
    try:
        steps = [fn for fn, _ in engine_lifecycle._AFTER_SYSTEM_JSON]
        assert engine_lifecycle._make_reports_owner_only in steps
        engine_lifecycle._make_reports_owner_only(None, None)

        for path in left:
            assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
        # Nothing was saved or removed: the reports are as they were.
        assert [r["name"] for r in problem_report.default_store().list()] == [left[1].name]
    finally:
        for path in left:
            path.unlink()
