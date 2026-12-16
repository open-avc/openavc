"""Where the OpenAVC server is in its life and where to open it, as it
recorded them in the status folder: the one reader the Windows tray app
(tray.py) and the macOS menu bar app (menubar.py) share.

Standalone like them: it imports nothing from the server, and PyInstaller
bundles it into each from this folder. The server's side is
openavc/status_folder.py (write_run_state, write_server_address), the phases
are the run-state record's (PHASES in openavc/middleware/startup_splash.py),
and where to open the server is its own answer (listen.Running), recorded
with the ports; tests/test_status_folder.py holds the two ends together.
"""

from __future__ import annotations

import json
import os
import ssl
import time
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

STARTING, READY, FAILED, STOPPING = 'starting', 'ready', 'failed', 'stopping'
# The apps' own word for no server running.
STOPPED = 'stopped'
# Where to open a server that has never recorded where it listens: where a
# server with nothing saved listens (DEFAULTS in openavc/system_config.py).
NEW_SERVER_ADDRESS = {'scheme': 'http', 'port': 8080}
SCHEMES = ('http', 'https')
# The status line while the server is not accepting connections from the
# network it was given; the server's sentence (``listen_problem``) opens with
# NOT_ACCEPTING_PREFIX (_NOT_ACCEPTING in openavc/listen.py).
NOT_ACCEPTING_STATUS = 'Not accepting network connections'
NOT_ACCEPTING_PREFIX = 'Not accepting connections from the network: '


def server_address(server_file: Path) -> dict:
    """Where to open the server from this computer, ``scheme`` and ``port``,
    as it recorded them once its listeners were bound (``this_computer``):
    an environment variable that set a port is in it already, and nothing
    here adds to it. NEW_SERVER_ADDRESS when there is no record yet, it
    cannot be read, or a server from before the record said where to open
    it wrote it."""
    try:
        recorded = json.loads(server_file.read_text(encoding='utf-8'))['this_computer']
        scheme, port = recorded['scheme'], recorded['port']
    except (OSError, ValueError, TypeError, KeyError):
        return dict(NEW_SERVER_ADDRESS)
    if scheme in SCHEMES and _is_port(port):
        return {'scheme': scheme, 'port': port}
    return dict(NEW_SERVER_ADDRESS)


def _is_port(value) -> bool:
    return type(value) is int and 0 < value < 65536


def listen_problem(server_file: Path) -> str:
    """The server's own sentence when it is not accepting connections from
    the network it was given (the chosen adapter is unplugged or has no
    address), or ''. Recorded at every start, so it changes when the server
    restarts on the adapter coming back."""
    try:
        problem = json.loads(server_file.read_text(encoding='utf-8')).get('listen', {}).get('problem')
    except (OSError, ValueError, AttributeError, TypeError):
        return ''
    return problem if isinstance(problem, str) else ''


def listen_problem_lines(problem: str) -> tuple[str, str]:
    """The server's sentence (``listen_problem``) as a menu or a tooltip
    shows it: a short status, and the reason on a line of its own ("The
    Ethernet adapter isn't connected."). ('', '') when there is none."""
    if not problem:
        return '', ''
    reason = problem[len(NOT_ACCEPTING_PREFIX):] if problem.startswith(NOT_ACCEPTING_PREFIX) else problem
    return NOT_ACCEPTING_STATUS, reason[:1].upper() + reason[1:]


def base_url(address: dict, host: str = 'localhost') -> str:
    """``address`` (``server_address``'s answer) as the start of a URL."""
    return f"{address['scheme']}://{host}:{address['port']}"


def api_get(path: str, address: dict, timeout: float = 3.0) -> dict | None:
    """GET the server's API at ``address`` on this computer: the parsed
    answer, or None. Over HTTPS the certificate is not checked: it is the
    server's own, self-signed unless one was installed, and named for its
    address rather than 127.0.0.1."""
    context = ssl._create_unverified_context() if address['scheme'] == 'https' else None
    try:
        request = Request(base_url(address, '127.0.0.1') + path, headers={'Accept': 'application/json'})
        with urlopen(request, timeout=timeout, context=context) as response:
            return json.loads(response.read().decode('utf-8'))
    except (URLError, OSError, ValueError, TimeoutError):
        return None


def process_running(pid: int) -> bool:
    """Whether a process with this id is running. The server runs as the
    service's account (root on macOS) and the apps as the signed-in user, so
    the question may be refused, and a refusal means it is there.
    ``os.kill`` asks only on macOS and Linux: on Windows it ends the process."""
    if os.name != 'nt':
        try:
            os.kill(pid, 0)
        except PermissionError:
            return True
        except OSError:
            return False
        return True
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    process_query_limited_information, error_access_denied, still_active = 0x1000, 5, 259
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return ctypes.get_last_error() == error_access_denied
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def computer_started_at() -> float:
    """When this computer last started, in seconds since the epoch. Windows
    counts the time since then, and so does macOS's monotonic clock (Linux's
    boot clock), sleep included."""
    if os.name == 'nt':
        import ctypes
        kernel32 = ctypes.WinDLL('kernel32')
        kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - kernel32.GetTickCount64() / 1000
    return time.time() - time.clock_gettime(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))


def startup_error(error_file: Path) -> str:
    """Why the server's last start failed, as it recorded it, or ''."""
    try:
        message = json.loads(error_file.read_text(encoding='utf-8')).get('message')
    except (json.JSONDecodeError, OSError, AttributeError):
        return ''
    return message if isinstance(message, str) else ''


def read_run_state(run_state_file: Path, error_file: Path) -> dict:
    """Where the server is in its life, as it recorded it: ``phase``,
    ``version``, ``error`` (a failed start's reason, else '') and ``running``,
    whether the process that recorded it still runs.

    A file the process left behind when it ended or was killed reads as
    STOPPED: its process is gone, or it was written before this computer last
    started (an ended process's id goes to another in time, soon on Windows).
    A failed start stands either way, since its process can end by itself,
    and its reason is in the startup-error file. No file, or one that cannot
    be read, reads as STOPPED.
    """
    stopped = {'phase': STOPPED, 'version': '', 'error': '', 'running': False}
    try:
        recorded = json.loads(run_state_file.read_text(encoding='utf-8'))
        phase, pid = recorded['phase'], int(recorded['pid'])
        written = datetime.fromisoformat(recorded['timestamp']).timestamp()
        version = str(recorded.get('version') or '')
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return stopped
    running = written >= computer_started_at() and process_running(pid)
    if phase == FAILED:
        return {'phase': FAILED, 'version': version, 'error': startup_error(error_file), 'running': running}
    if phase not in (STARTING, READY, STOPPING) or not running:
        return dict(stopped, version=version)
    return {'phase': phase, 'version': version, 'error': '', 'running': True}


class FailureNotice:
    """When to put a failed start's reason in front of the person: once for
    each reason, until the server runs again. A service manager starts a
    failed start again a few times (openavc/start_retry.py), and the same
    failure each time is not news; a different reason is."""

    def __init__(self) -> None:
        self._shown: str | None = None

    def due(self, run: dict) -> bool:
        """Whether to show ``run``'s reason now (``read_run_state``'s
        answer); True once for each reason while it fails."""
        if run['phase'] != FAILED or run['error'] == self._shown:
            return False
        self._shown = run['error']
        return True

    def running(self) -> None:
        """The server answers that it is running: the next failure is news."""
        self._shown = None


def reason_summary(message: str) -> str:
    """A failed start's reason on one line: its first paragraph (the remedy
    after it is for a dialog)."""
    return ' '.join(message.split('\n\n', 1)[0].split())
