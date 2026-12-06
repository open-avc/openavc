"""THE status folder: what the server writes for the Windows tray app, the
macOS menu bar and the container's health check.

The data folder's status/ subfolder holds what they read. The tray and the
menu bar run as the signed-in user. On Windows the installer leaves this one
folder readable (and only readable) by every local account, while the rest
of the data folder belongs to the service and administrators
(installer/secure-data-dir.bat); on macOS the server runs as root, so every
file here is written readable by everyone (STATUS_FILE_MODE). Nothing secret
may be written here.
installer/tray.py and installer/menubar.py are standalone scripts that name
the same folder and files and read all three through their shared
installer/status_reader.py, which names the phases; the Raspberry Pi image's
screen launcher and console banner (installer/host-files/pi/) read where to
open the server from server.json; tests/test_status_folder.py holds the ends
together. The container's health check reads where the
server listens through ``read_server_address`` (openavc/health_probe.py).

Four files: where the server listens (server.json, at every start once bound),
where it is in its life (run-state.json, at each phase the run-state record
reaches, and at a port's or TLS's failure, which comes before any record), why
its start failed (startup-error.json, written only with that phase, and kept
until a start finishes: ``clear_startup_error``), and how many times in a row a
failed start has ended for its service manager to start it again
(start-retries.json, openavc/start_retry.py's record, taken by the next start).
run-state.json's ``pid`` and ``timestamp`` (with its UTC offset) tell a reader
a file the process left behind when it ended or was killed: its process is
gone, or it was written before the computer last started.
"""

from __future__ import annotations

import json
import os
from datetime import datetime


STATUS_DIR_NAME = "status"
STARTUP_ERROR_FILE_NAME = "startup-error.json"
SERVER_ADDRESS_FILE_NAME = "server.json"
RUN_STATE_FILE_NAME = "run-state.json"
START_RETRY_FILE_NAME = "start-retries.json"
STATUS_FILE_MODE = 0o644
# What a start that a stage of its own stopped is filed under (a port or TLS
# failure names its own).
START_FAILED = "start_failed"


def _status_dir():
    from openavc.system_config import get_data_dir
    return get_data_dir() / STATUS_DIR_NAME


def write_run_state(
    phase: str, version: str, error: str | None = None, error_type: str = START_FAILED,
) -> None:
    """Record where this process is in its life, for the tray app and the
    menu bar: the phase (the run-state record's, middleware/startup_splash.py),
    the version that started, and ``pid`` and ``timestamp``, so a reader can
    tell a file the process left behind when it ended. A start that failed
    passes its reason, ``error``, which goes to the startup-error file the
    tray's dialog reads first, so a reader that sees the phase finds it.
    Never raises."""
    from openavc.utils.fileio import atomic_write_text
    if error is not None:
        _write_startup_error(error_type, error)
    try:
        status_dir = _status_dir()
        status_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(status_dir / RUN_STATE_FILE_NAME, json.dumps({
            "phase": phase,
            "version": version,
            "pid": os.getpid(),
            "timestamp": datetime.now().astimezone().isoformat(),
        }), mode=STATUS_FILE_MODE)
    except OSError:
        pass


def _write_startup_error(error_type: str, message: str) -> None:
    """Why the start failed, for the tray app and the menu bar to report;
    written only with the phase (``write_run_state``)."""
    from openavc.utils.fileio import atomic_write_text
    try:
        status_dir = _status_dir()
        status_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(status_dir / STARTUP_ERROR_FILE_NAME, json.dumps({
            "error": error_type,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        }), mode=STATUS_FILE_MODE)
    except OSError:
        pass


def clear_startup_error() -> None:
    """Remove a failed start's reason, once a start has finished: it stays
    through every start before then, a retry's included."""
    try:
        error_file = _status_dir() / STARTUP_ERROR_FILE_NAME
        if error_file.exists():
            error_file.unlink()
    except OSError:
        pass


def write_start_retry(record: dict) -> None:
    """Record that a failed start is ending for its service manager to start
    it again (openavc/start_retry.py writes and reads what is in it). Never
    raises."""
    from openavc.utils.fileio import atomic_write_text
    try:
        status_dir = _status_dir()
        status_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            status_dir / START_RETRY_FILE_NAME, json.dumps(record), mode=STATUS_FILE_MODE,
        )
    except OSError:
        pass


def take_start_retry() -> dict | None:
    """The record a failed start left as it ended for a retry, removed so no
    later start reads it again; None when there is none or it cannot be
    read."""
    path = _status_dir() / START_RETRY_FILE_NAME
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        path.unlink()
    except OSError:
        pass
    try:
        record = json.loads(text)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def write_server_address() -> None:
    """Record where this server listens, for the apps and scripts beside it.

    The tray cannot read system.json, and it cannot ask the server without
    already knowing the port. These are the values the server binds,
    environment overrides included, rewritten at every start once the
    sockets are bound, so a port or a listen choice changed in Settings
    reaches the tray with the restart that applies it (``listen.running``),
    and again when the HTTP port beside HTTPS turns out not to bind.
    ``listen`` carries the addresses listened on and, when the chosen adapter
    is missing, the sentence that says so. ``this_computer`` is where to open
    the server on this computer (the tray, the menu bar, the Raspberry Pi
    image's screen) and ``other_devices`` where another device opens it (the
    Pi's console), each a scheme and a port, so no reader works them out.
    """
    from openavc import listen
    from openavc.utils.fileio import atomic_write_text

    serving = listen.running()
    plan = serving.plan
    try:
        status_dir = _status_dir()
        status_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_text(status_dir / SERVER_ADDRESS_FILE_NAME, json.dumps({
            "http_port": serving.http_port,
            "tls_enabled": serving.tls_enabled,
            "tls_port": serving.tls_port,
            "listen": {
                "mode": plan.mode,
                "addresses": list(plan.hosts),
                "problem": plan.problem.message if plan.problem else None,
            },
            "this_computer": {"scheme": serving.scheme, "port": serving.port},
            "other_devices": dict(zip(("scheme", "port"), serving.plain_endpoint())),
        }), mode=STATUS_FILE_MODE)
    except OSError:
        pass


def read_server_address() -> dict | None:
    """Where the server recorded it listens at its last start
    (``write_server_address``): ``http_port``, ``tls_enabled`` and
    ``tls_port``, or None when it has never started here or the file cannot
    be read."""
    try:
        recorded = json.loads((_status_dir() / SERVER_ADDRESS_FILE_NAME).read_text(encoding="utf-8"))
        return {
            "http_port": int(recorded["http_port"]),
            "tls_enabled": bool(recorded["tls_enabled"]),
            "tls_port": int(recorded["tls_port"]),
        }
    except (OSError, ValueError, TypeError, KeyError):
        return None
