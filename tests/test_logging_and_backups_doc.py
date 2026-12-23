"""The logging, telemetry and backup page (docs/logging-and-backups.md) against the code.

The page gives a security reviewer numbers and places: how big the log file
grows and how many are kept, how much device traffic is held in memory, how
many reports and backups are kept, how often a project is backed up, and where
each install writes its logs. Each is read here from the code that decides it,
so a change to one fails this test instead of leaving the page wrong.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from openavc import system_config
from openavc.api import request_log
from openavc.audit import report_store
from openavc.core import backup_manager, device_traffic
from openavc.core.engine import Engine
from openavc.support import problem_report
from openavc.system_config import DEFAULTS
from openavc.updater import backup as update_backup
from openavc.utils import log_buffer

REPO = Path(__file__).resolve().parents[1]
TEXT = (REPO / "docs" / "logging-and-backups.md").read_text(encoding="utf-8")
SETTINGS = REPO / "openavc" / "web" / "programmer" / "src" / "views" / "settings"

# The page writes a count under 13 as a word.
WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
         8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}


def _count(n: int) -> str:
    return WORDS.get(n, str(n))


def _on_page(phrase: str) -> None:
    assert phrase in TEXT, f"the page should say: {phrase!r}"


def test_the_log_file_size_and_count_are_the_defaults():
    logging_defaults = DEFAULTS["logging"]
    _on_page(
        f"starts a new file at {logging_defaults['max_size_mb']} MB "
        f"and keeps the {_count(logging_defaults['max_files'])} before it"
    )
    assert DEFAULTS["logging"]["level"] == "info"
    _on_page("(Info by default)")


def test_what_the_page_says_each_log_holds_is_the_logger_s_rule():
    # tests/test_log_destinations.py writes a line of each kind and reads where it went.
    assert request_log.ROUTINE_CHECKS and request_log.PUSH_PREFIX == "/api/push/"
    _on_page("The console output** holds warnings and errors.")
    _on_page("What a device sends and receives is not written to it at any level")
    _on_page("an update a device sends to OpenAVC, which is in that device's traffic, "
             "and the checks the system makes of itself every few seconds, when they are answered")
    _on_page("also records the following at any level")


def test_the_traffic_held_in_memory_is_what_the_recorder_and_buffer_keep():
    _on_page(
        f"the newest {device_traffic.RING_ENTRIES} messages for each device, "
        f"up to {device_traffic.RING_BYTES // 1024} KB"
    )
    shared = inspect.signature(log_buffer.LogBuffer.__init__).parameters["maxlen"].default
    _on_page(f"the newest {shared} log lines across the system")
    _on_page(f"the newest {log_buffer.DEVICE_LINES_KEPT} log lines for each device")


def test_the_reports_kept_are_the_stores_count():
    assert problem_report.default_store().keep == report_store.REPORTS_KEPT
    _on_page(f"the newest {_count(report_store.REPORTS_KEPT)} of each")
    config = (REPO / "openavc" / "config.py").read_text(encoding="utf-8")
    assert 'REPORT_URL = os.environ.get("OPENAVC_REPORT_URL"' in config
    _on_page("`OPENAVC_REPORT_URL`")


def test_the_backup_schedule_and_counts_are_the_code():
    minutes = Engine._PERIODIC_BACKUP_INTERVAL // 60
    _on_page(f"Every {minutes} minutes if the project has changed since the last one")
    kept = _count(backup_manager.MAX_BACKUPS)
    _on_page(f"| The newest {kept} automatic ones, and apart from them the newest {kept} made with **Create Backup**")
    _on_page(f"| The newest {_count(update_backup.KEEP)} of each kind |")


def test_the_update_check_interval_is_the_default():
    assert DEFAULTS["updates"]["auto_check_interval_hours"] == 24
    _on_page("then once a day, a request to `api.github.com`")


def test_each_install_writes_its_logs_where_the_page_says():
    unit = (REPO / "installer" / "openavc.service").read_text(encoding="utf-8")
    assert "Environment=OPENAVC_LOG_DIR=/var/log/openavc" in unit
    _on_page("`/var/log/openavc/openavc.log`")

    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    assert "ENV OPENAVC_LOG_DIR=/data/logs" in dockerfile
    _on_page("`/data/logs/openavc.log`")

    plist = (REPO / "installer" / "com.openavc.server.plist").read_text(encoding="utf-8")
    assert "<string>/Library/Logs/OpenAVC/server.out.log</string>" in plist
    assert "<string>/Library/Logs/OpenAVC/server.err.log</string>" in plist
    _on_page("`/Library/Logs/OpenAVC/openavc.log`")
    _on_page("`server.out.log` and `server.err.log` in the same folder")

    service = (REPO / "installer" / "install-service.bat").read_text(encoding="utf-8")
    assert r'AppStdout "%DATA_DIR%\logs\service-stdout.log"' in service
    assert r'AppStderr "%DATA_DIR%\logs\service-stderr.log"' in service
    assert "AppRotateBytes 52428800" in service
    assert "AppRotateOnline" not in service, "the page says a file is renamed when the service starts"
    _on_page(r"`C:\ProgramData\OpenAVC\logs\openavc.log`")
    _on_page("a file over 50 MB is renamed with its date")


def test_the_mac_log_folder_is_the_one_the_server_picks(monkeypatch):
    monkeypatch.delenv("OPENAVC_LOG_DIR", raising=False)
    monkeypatch.setattr(system_config, "_is_docker", lambda: False)
    monkeypatch.setattr(system_config, "_is_dev_environment", lambda: False)
    monkeypatch.setattr(system_config.sys, "platform", "darwin")
    assert system_config.get_log_dir() == Path("/Library/Logs/OpenAVC")


def test_the_settings_the_page_names_are_on_the_settings_page():
    cards = "".join(p.read_text(encoding="utf-8") for p in SETTINGS.glob("*.tsx"))
    for label in ("Log level", "File logging", "Check for updates", "Advertise on the network"):
        assert f'"{label}"' in cards, f"{label} is not a label in Settings"
        _on_page(label)
