"""
OpenAVC System Tray Application.

Lightweight tray app that communicates with the OpenAVC server via the
localhost REST API. It does NOT run the server. The Windows service does
that independently.

Right-click menu:
  OpenAVC v0.1.0
  [status indicator]
  Open Programmer IDE
  Open Panel UI
  Check for Updates
  Reset Programmer Password...
  Start/Stop/Restart Service
  Exit

Uses infi.systray (BSD license) for Windows system tray integration.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import status_reader
from status_reader import FAILED, READY, STARTING, STOPPED, STOPPING

# Windows-only flag; 0 elsewhere, so the module imports (and is tested) anywhere.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WINDOWS = sys.platform == 'win32'

# Determine paths
if getattr(sys, 'frozen', False):
    # Running as PyInstaller bundle
    APP_DIR = Path(sys.executable).parent
    ICON_PATH = str(APP_DIR / 'openavc.ico')
    NSSM_PATH = str(APP_DIR / 'nssm.exe')
else:
    # Running from source
    APP_DIR = Path(__file__).parent
    ICON_PATH = str(APP_DIR / 'openavc.ico')
    NSSM_PATH = 'nssm.exe'

SERVICE_NAME = 'OpenAVC'
POLL_INTERVAL = 5  # seconds
DATA_DIR = Path(os.environ.get('PROGRAMDATA', 'C:\\ProgramData')) / 'OpenAVC'
# The installer restricts the data folder to the service and administrators,
# and the tray runs as the signed-in user, so the tray reads only status\, the
# one folder every local account can read. The server writes its three files
# there (STATUS_DIR_NAME and the file names in openavc/status_folder.py).
STATUS_DIR = DATA_DIR / 'status'
STARTUP_ERROR_FILE = STATUS_DIR / 'startup-error.json'
SERVER_ADDRESS_FILE = STATUS_DIR / 'server.json'
RUN_STATE_FILE = STATUS_DIR / 'run-state.json'
# Windows shows at most 127 characters of a tray icon's tooltip.
TOOLTIP_LIMIT = 127
# A file by this name in the data folder makes the server clear the Programmer
# login at its next start (RESET_REQUEST_NAMES in openavc/api/auth.py). The
# folder is administrators-only, so the tray relaunches itself elevated with
# RESET_ARG to write it and restart the service.
RESET_REQUEST_FILE = DATA_DIR / 'reset-programmer-password'
RESET_ARG = '--reset-programmer-password'
# `openavc-tray.exe --open programmer` (or `panel`) opens that page on the port
# the server last recorded, then exits. The installer's desktop and Start menu
# shortcuts go through it, because a fixed http://localhost:8080 link breaks
# as soon as the port is changed in Settings > Network.
OPEN_ARG = '--open'
OPEN_PAGES = {'programmer': '/programmer', 'panel': '/panel'}
# One tray icon per signed-in user: the Start menu has an OpenAVC Tray entry
# for bringing it back after Quit, and clicking it while the icon is up must
# not add a second one.
TRAY_MUTEX = 'Local\\OpenAVCTray'


def _server_address() -> dict:
    """Where to open the server on this computer, as it recorded it at its
    last start (status_reader.server_address)."""
    return status_reader.server_address(SERVER_ADDRESS_FILE)


def _get_listen_problem() -> str:
    """The server's own sentence when the network it was given cannot connect,
    or '' (status_reader.listen_problem)."""
    return status_reader.listen_problem(SERVER_ADDRESS_FILE)


def _run_state() -> dict:
    """Where the server is in its life, as it recorded it in the status
    folder (status_reader.read_run_state)."""
    return status_reader.read_run_state(RUN_STATE_FILE, STARTUP_ERROR_FILE)


def _fit_tooltip(text: str) -> str:
    if len(text) <= TOOLTIP_LIMIT:
        return text
    return text[:TOOLTIP_LIMIT - 3].rstrip() + '...'


_base_url = status_reader.base_url
_api_get = status_reader.api_get


def _service_command(command: str) -> bool:
    """Run an NSSM service command (start/stop/restart). Returns True on success.

    Service control requires admin privileges on Windows. First tries without
    elevation; if that fails, requests UAC elevation via ShellExecuteW.
    """
    try:
        # CREATE_NO_WINDOW: the tray is a windowed app with no console, so
        # without it every nssm call flashes a console window on the desktop.
        result = subprocess.run(
            [NSSM_PATH, command, SERVICE_NAME],
            capture_output=True,
            timeout=30,
            creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False

    # Non-zero exit — likely access denied. Retry with UAC elevation.
    try:
        import ctypes
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, 'runas', NSSM_PATH, f'{command} {SERVICE_NAME}', None, 0,
        )
        # ShellExecuteW returns > 32 on success
        return ret > 32
    except Exception:
        return False


def _kernel32():
    import ctypes
    return ctypes.windll.kernel32


def _search_path_as_windows_sets_it() -> None:
    """Undo what the frozen program's loader changed about where a program
    finds its libraries, for this process and every program it starts.

    The loader points the library search folder at the bundle folder inside
    the install folder, and a program started from here inherits that, as
    does every program that one starts. A browser started that way can load
    the bundle's copy of a shared library and hold it for as long as it runs,
    and an install cannot replace a file that is held. So the folder is reset
    and the bundle's entries are taken off PATH before a browser is opened.
    The tray has loaded what it needs by then.
    """
    if not WINDOWS:
        return
    try:
        _kernel32().SetDllDirectoryW(None)
    except (AttributeError, OSError):
        pass
    bundle = getattr(sys, '_MEIPASS', None)
    if not bundle:
        return
    inside = os.path.normcase(os.path.abspath(bundle))
    kept = [
        entry for entry in os.environ.get('PATH', '').split(os.pathsep)
        if entry and not _within(os.path.normcase(os.path.abspath(entry)), inside)
    ]
    os.environ['PATH'] = os.pathsep.join(kept)


def _within(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _open_in_browser(url: str) -> None:
    """Open ``url`` in the browser. Every page the tray opens goes through
    here (_search_path_as_windows_sets_it says why)."""
    _search_path_as_windows_sets_it()
    webbrowser.open(url)


def _open_page(page: str) -> int:
    """The --open half: open one page in the browser and return an exit code."""
    path = OPEN_PAGES.get(page)
    if path is None:
        return 2
    _open_in_browser(f'{_base_url(_server_address())}{path}')
    return 0


_tray_mutex = None


def _tray_already_running() -> bool:
    """True when this user's session already shows the tray icon. The mutex
    handle is kept for the life of the process, which is what holds the claim."""
    global _tray_mutex
    try:
        import ctypes
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        _tray_mutex = kernel32.CreateMutexW(None, False, TRAY_MUTEX)
        return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return False


def _reset_programmer_password_elevated() -> int:
    """The elevated half of Reset Programmer Password: write the request
    file, restart the service so the server applies it. Returns an exit code."""
    try:
        RESET_REQUEST_FILE.write_text('')
    except OSError:
        return 1
    try:
        result = subprocess.run(
            [NSSM_PATH, 'restart', SERVICE_NAME],
            capture_output=True,
            timeout=60,
            creationflags=CREATE_NO_WINDOW,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return 1
    return 0 if result.returncode == 0 else 1


def _launch_elevated_reset() -> bool:
    """Relaunch this program elevated with RESET_ARG. False when it could not
    start, most often because the Windows prompt was declined."""
    if getattr(sys, 'frozen', False):
        exe, params = sys.executable, RESET_ARG
    else:
        exe, params = sys.executable, f'"{Path(__file__).resolve()}" {RESET_ARG}'
    try:
        import ctypes
        ret = ctypes.windll.shell32.ShellExecuteW(None, 'runas', exe, params, None, 0)
    except Exception:
        return False
    # ShellExecuteW returns > 32 on success
    return ret > 32


def _ask_yes_no(title: str, message: str) -> bool:
    """A Yes/No Windows message box. True for Yes."""
    try:
        import ctypes
        # MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_TOPMOST; IDYES == 6
        return ctypes.windll.user32.MessageBoxW(0, message, title, 0x4 | 0x20 | 0x100 | 0x40000) == 6
    except Exception:
        return False


def _show_info_dialog(title: str, message: str) -> None:
    try:
        import ctypes
        # MB_OK | MB_ICONINFORMATION | MB_TOPMOST
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x40 | 0x40000)
    except Exception:
        pass


def _show_error_dialog(title: str, message: str) -> None:
    """Show a Windows message box on a background thread (non-blocking)."""
    try:
        import ctypes
        # MB_OK | MB_ICONWARNING | MB_TOPMOST
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x30 | 0x40000)
    except Exception:
        pass


# What the tooltip says for each phase short of running.
_STATUS_LABELS = {
    STARTING: 'Starting',
    STOPPING: 'Stopping',
    READY: 'Not responding',
    STOPPED: 'Stopped',
}


class OpenAVCTray:
    """OpenAVC system tray application."""

    def __init__(self):
        self._address = _server_address()
        self._base_url = _base_url(self._address)
        self._running = True
        # 'running' (health answered), a phase from the status folder
        # (STARTING, READY with no answer, FAILED, STOPPING), STOPPED, or
        # 'unknown' before the first poll.
        self._server_status: str = 'unknown'
        self._version: str = ''
        self._device_info: str = ''
        self._update_available: str = ''
        self._listen_problem: str = ''
        self._startup_error: str = ''
        self._failure_notice = status_reader.FailureNotice()

    def _note_run_state(self, run: dict) -> None:
        """Take where the server is in its life from the status folder, while
        /api/health does not answer that it is running. A failed start's
        reason is shown in a dialog once for each reason, through the
        service manager's retries, until the server runs again."""
        self._server_status = run['phase']
        self._version = run['version'] or self._version
        self._startup_error = run['error'] if run['phase'] == FAILED else ''
        if self._failure_notice.due(run):
            threading.Thread(
                target=_show_error_dialog,
                args=('OpenAVC could not start', run['error'] or 'The reason was not recorded.'),
                daemon=True,
            ).start()

    def _poll_once(self) -> None:
        # Read where the server listens at every poll, not once: a port
        # changed in Settings is recorded when the restart applies it.
        self._address = _server_address()
        self._base_url = _base_url(self._address)
        health = _api_get('/api/health', self._address)
        if health and health.get('status') == 'healthy':
            self._server_status = 'running'
            self._version = health.get('version', self._version)
            self._startup_error = ''
            self._failure_notice.running()
            devices = health.get('devices', {})
            total = devices.get('total', 0)
            connected = devices.get('connected', 0)
            if total > 0:
                self._device_info = f'{connected}/{total} devices online'
            else:
                self._device_info = ''
            # Passive update indicator: the server's periodic auto-check
            # caches the available version and reports it here (empty when
            # up to date), so the tooltip can surface it without the tray
            # itself hitting the network.
            self._update_available = health.get('update_available', '') or ''
            self._listen_problem = _get_listen_problem()
        else:
            self._device_info = ''
            self._update_available = ''
            self._listen_problem = ''
            self._note_run_state(_run_state())

    def _poll_status(self):
        """Background thread that polls the server health endpoint."""
        while self._running:
            self._poll_once()
            time.sleep(POLL_INTERVAL)

    def _open_programmer(self, systray):
        _open_in_browser(f'{self._base_url}/programmer')

    def _open_panel(self, systray):
        _open_in_browser(f'{self._base_url}/panel')

    def _check_updates(self, systray):
        """Trigger an update check, then open the Updates view in the browser."""
        # Fire-and-forget: tell the server to check now
        _api_get('/api/system/updates/check', self._address, timeout=15)
        # Open the Programmer IDE Updates view so the user can see the result.
        # The hash must be '#updates' (no slash): the IDE router strips the
        # leading '#' and matches the bare view id, so '#/updates' falls back
        # to the Dashboard and the update result never shows.
        _open_in_browser(f'{self._base_url}/programmer#updates')

    def _run_service_command(self, command: str) -> None:
        """Run a service command and surface a dialog if it clearly fails.

        Previously a failed command (e.g. the service isn't installed, or the
        user declined the elevation prompt) did nothing at all, which looked
        like the menu item was broken. Now the failure is at least visible.
        """
        if _service_command(command):
            return
        t = threading.Thread(
            target=_show_error_dialog,
            args=(
                'OpenAVC - Service control failed',
                f'Could not {command} the OpenAVC service.\n\n'
                'This needs administrator approval. Try again and accept the '
                'Windows prompt. If the service is missing, reinstall OpenAVC.',
            ),
            daemon=True,
        )
        t.start()

    def _start_service(self, systray):
        self._run_service_command('start')

    def _stop_service(self, systray):
        self._run_service_command('stop')

    def _restart_service(self, systray):
        self._run_service_command('restart')

    def _reset_programmer_password(self, systray):
        # Off the menu thread: the message boxes wait for a click.
        threading.Thread(target=self._reset_programmer_password_flow, daemon=True).start()

    def _reset_programmer_password_flow(self) -> None:
        title = 'OpenAVC - Reset Programmer Password'
        if not _ask_yes_no(
            title,
            'This clears the Programmer username, password and API key, and '
            'restarts OpenAVC. The next time you open the Programmer it asks you '
            'to choose a new username and password.\n\n'
            'Your project, devices, panels and cloud connection are not changed. '
            'Anything that uses the API key will need a new one.\n\n'
            'Reset now?',
        ):
            return
        if not _launch_elevated_reset():
            _show_error_dialog(
                title,
                'The password was not reset.\n\n'
                'This needs administrator approval. Try again and accept the '
                'Windows prompt.',
            )
            return
        _show_info_dialog(
            title,
            'OpenAVC is restarting. In a moment, open the Programmer and choose '
            'a new username and password.',
        )

    def _on_quit(self, systray):
        self._running = False

    def _build_tooltip(self) -> str:
        """Build the tooltip text for the tray icon."""
        title = f'OpenAVC v{self._version}' if self._version else 'OpenAVC'
        parts = [title]
        why_not = ''
        if self._server_status == 'running':
            parts.append('Running')
            status, why_not = status_reader.listen_problem_lines(self._listen_problem)
            # In place of the device count; the reason goes on a line of its
            # own, last, since Windows cuts a tooltip off at 128 characters.
            if status:
                parts.append(status)
            elif self._device_info:
                parts.append(self._device_info)
        elif self._server_status == FAILED:
            reason = status_reader.reason_summary(self._startup_error)
            parts.append(f'Could not start: {reason}' if reason else 'Could not start')
        else:
            parts.append(_STATUS_LABELS.get(self._server_status, 'Stopped'))
        if self._update_available:
            parts.append(f'Update available: v{self._update_available}')
        text = ' - '.join(parts)
        return _fit_tooltip(f'{text}\n{why_not}' if why_not else text)

    def run(self):
        """Start the tray application."""
        from infi.systray import SysTrayIcon

        # Start status polling thread
        poll_thread = threading.Thread(target=self._poll_status, daemon=True)
        poll_thread.start()

        # Build menu
        # infi.systray auto-appends "Quit" at the bottom
        menu_options = (
            ('Open Programmer IDE', None, self._open_programmer),
            ('Open Panel UI', None, self._open_panel),
            ('Check for Updates', None, self._check_updates),
            ('Reset Programmer Password...', None, self._reset_programmer_password),
            ('Service', None, (
                ('Start Service', None, self._start_service),
                ('Stop Service', None, self._stop_service),
                ('Restart Service', None, self._restart_service),
            )),
        )

        hover_text = self._build_tooltip()

        # Use our icon if it exists, otherwise None (default system icon)
        icon_path = ICON_PATH if os.path.exists(ICON_PATH) else None

        systray = SysTrayIcon(
            icon_path,
            hover_text,
            menu_options=menu_options,
            on_quit=self._on_quit,
            default_menu_index=0,  # Double-click opens Programmer IDE
        )

        systray.start()

        # Keep updating the tooltip while running
        try:
            while self._running:
                time.sleep(POLL_INTERVAL)
                systray.update(hover_text=self._build_tooltip())
        except KeyboardInterrupt:
            pass
        finally:
            self._running = False
            try:
                systray.shutdown()
            except Exception:
                pass


def main():
    args = sys.argv[1:]
    if RESET_ARG in args:
        sys.exit(_reset_programmer_password_elevated())
    if OPEN_ARG in args:
        at = args.index(OPEN_ARG)
        sys.exit(_open_page(args[at + 1] if at + 1 < len(args) else 'programmer'))
    if _tray_already_running():
        return
    app = OpenAVCTray()
    app.run()


if __name__ == '__main__':
    main()
