"""The Windows installer sets up the OpenAVC service, or says that it did not.

install-service.bat removes the previous service and creates this one through
NSSM. Windows deletes a removed service only once nothing holds it open (the
Services window, or Windows itself just after the service stopped), and until
then creating one of the same name fails ("marked for deletion"). The script
waits for the old service to be gone, for a bounded time, checks every step,
and when the service was not set up it prints why and exits non-zero; it says
the service was installed only when it was.

Setup ignores the exit code of a program its [Run] section starts, so setup.iss
runs both service scripts from its [Code] (SetUpService) and reads their
results. When the service was not set up, an install run by hand says so and
offers no link to a server that is not running, a silent install (an update, or
a deployment tool) exits with ServiceNotSetUpExitCode, and the failure is
recorded where the next start reads why an update did not apply
(apply-update.retry, UpdateManager.get_deferred_update), so a system started
on an earlier version says on its Updates page why this one is not installed.

The first tests read the files, on every platform. The record's round trip
compiles the installer's own [Code] (Windows and Inno Setup, no elevation). The
last tests run the script against Windows' service manager under a service
name of their own, with only that name changed in it; they need an elevated
Windows shell, which CI's Windows leg is (the HOST_FIREWALL gate).
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from openavc.updater import update_run
from openavc.updater.manager import UpdateManager
from openavc.updater.platform import DeploymentType
from tests import gates, inno_harness
from tests.test_installer_keeps_admin_settings import _commands, _procedure, _section

INSTALLER = inno_harness.SETUP_ISS.parent
INSTALL_SERVICE_BAT = INSTALLER / "install-service.bat"
START_SERVICE_BAT = INSTALLER / "start-service.bat"
SECURE_BAT = INSTALLER / "secure-data-dir.bat"
NSSM = INSTALLER / "nssm.exe"

# install-service.bat's exit code when Windows was still removing the previous
# service (setup.iss's ServiceStillBeingRemoved).
STILL_BEING_REMOVED = 2


def _setup_iss() -> str:
    return inno_harness.SETUP_ISS.read_text(encoding="utf-8")


def _install_service_lines() -> list[str]:
    return _commands(INSTALL_SERVICE_BAT.read_text(encoding="utf-8"))


# -- the installer reads what the service scripts answered --------------------


def test_no_run_entry_starts_a_service_script():
    """Setup does not read the exit code of a program [Run] starts."""
    for line in _section(_setup_iss(), "Run"):
        assert "install-service.bat" not in line and "start-service.bat" not in line, line


def test_the_installer_sets_up_the_service_once_the_files_are_in_place():
    post_install = re.search(
        r"if CurStep = ssPostInstall then\s*begin(.*?)end;",
        _procedure(_setup_iss(), "procedure CurStepChanged("), re.S,
    )
    assert post_install, "CurStepChanged no longer reads as this expects"
    steps = post_install.group(1)
    assert "SetUpService();" in steps
    # Where the [Run] entries ran: before the post-install step's own work.
    assert steps.index("SetUpService();") < steps.index("AddFirewallRule();")


def test_a_service_that_was_not_installed_is_not_started():
    """The order of the steps is test_installer_keeps_admin_settings.py's."""
    body = _procedure(_setup_iss(), "procedure SetUpService(")
    install = body[body.index("'install-service.bat'"):body.index("KeepAdministratorEnvironment();")]
    assert "Code <> 0 then" in install and "ServiceNotSetUp(DataDir, Code);" in install and "Exit;" in install, (
        "a failed install-service.bat no longer stops the service being started"
    )
    start = body[body.index("'start-service.bat'"):]
    assert "<> 0 then" in start and "ServiceNotSetUp(" in start


def test_a_service_that_was_not_set_up_gets_no_link_to_the_server():
    """Unticked and greyed out on the Finish page: a Check on the entry is
    read before the post-install step sets the service up, so it offered the
    link after the message saying OpenAVC is not running (seen on a run by
    hand)."""
    declared = re.search(r"BrowserLinkDescription = '([^']+)';", _setup_iss())
    browser = [line for line in _section(_setup_iss(), "Run") if "programmer" in line.lower() and "Description:" in line]
    assert len(browser) == 2
    for line in browser:
        described = re.search(r'Description: "([^"]+)"', line)
        assert described and declared and described.group(1) == declared.group(1)
    page = _procedure(_setup_iss(), "procedure CurPageChanged(")
    assert "(CurPageID <> wpFinished) or ServiceIsSetUp()" in page
    assert "WizardForm.RunList.ItemCaption[I] = BrowserLinkDescription" in page
    assert "Checked[I] := False;" in page and "ItemEnabled[I] := False;" in page


# -- install-service.bat -------------------------------------------------------


def test_the_finish_page_opens_the_programmer_where_the_server_recorded_it_listens():
    """With the tray, the link goes through it (``--open``), as the
    shortcuts do, so an update over a system whose port was changed, or
    that serves HTTPS alone, opens the address it serves. Without the tray,
    a plain link to the port a new install listens on."""
    run = _section(_setup_iss(), "Run")
    through_tray = [line for line in run if '"--open programmer"' in line]
    plain = [line for line in run if '"http://localhost:8080/programmer"' in line]
    assert len(through_tray) == 1 and "Components: tray" in through_tray[0]
    assert 'Filename: "{app}\\openavc-tray.exe"' in through_tray[0]
    assert len(plain) == 1 and "Components: not tray" in plain[0]
    for line in through_tray + plain:
        assert "postinstall" in line and "skipifsilent" in line


def test_the_script_says_the_service_was_installed_only_at_its_end():
    lines = _install_service_lines()
    installed = [i for i, line in enumerate(lines) if line == "echo OpenAVC service installed."]
    assert len(installed) == 1
    assert lines[installed[0] + 1] == "exit /b 0"
    # Every other way out is a failure, with its reason printed first.
    exits = [i for i, line in enumerate(lines) if line.lower().startswith("exit /b")]
    for i in exits:
        if i == installed[0] + 1:
            continue
        assert lines[i] != "exit /b 0", f"a failure exits 0: {lines[i - 1]}"
        assert any("echo The OpenAVC service was not installed" in line for line in lines[i - 3:i]), (
            f"a failure exits with no reason printed: {lines[i]}"
        )


def test_every_step_that_makes_the_service_is_checked():
    lines = _install_service_lines()
    for i, line in enumerate(lines):
        if re.match(r'^"%INSTALL_DIR%\\nssm\.exe" (install|set) OpenAVC ', line):
            assert lines[i + 1].startswith("if errorlevel 1 goto openavc_"), (
                f"nothing checks: {line}"
            )


def test_the_script_waits_until_windows_has_removed_the_previous_service():
    """Asked of Windows (sc's 1060, no such service, in every language), never
    of nssm's exit code alone, which is 0 for some refusals."""
    lines = _install_service_lines()
    remove = lines.index('"%INSTALL_DIR%\\nssm.exe" remove OpenAVC confirm >nul 2>&1')
    query = '"%SystemRoot%\\System32\\sc.exe" query OpenAVC >nul 2>&1'
    assert lines[remove + 1] == query
    assert "1060" in lines[remove + 2] and "1061" in lines[remove + 3]
    tries = next(line for line in lines if line.startswith("set OPENAVC_TRIES="))
    assert 10 <= int(tries.split("=")[1]) <= 60, "the wait is not bounded to under a minute"


def test_start_service_says_started_only_when_the_server_answered():
    lines = _commands(START_SERVICE_BAT.read_text(encoding="utf-8"))
    started = lines.index("echo OpenAVC service started.")
    assert lines[started - 1] == ":openavc_answered"
    assert lines[started + 1] == "exit /b 0"


# -- the record the next start reads, through the installer's own code --------


def _code_host_reason() -> str | None:
    if not sys.platform.startswith("win"):
        return "this is not Windows"
    if not inno_harness.iscc():
        return "Inno Setup (iscc) is not installed"
    return None


@pytest.fixture(scope="module")
def run_code(tmp_path_factory):
    """Run lines of Pascal with the installer's [Code] in reach."""
    gates.skip_or_fail(gates.HOST_FIREWALL, _code_host_reason())
    folder = tmp_path_factory.mktemp("service_code")
    count = 0

    def run(body: list[str]) -> None:
        nonlocal count
        count += 1
        exe = inno_harness.build(
            inno_harness.code_harness(_setup_iss(), f"OpenAVC service check {count}", body, run_as_invoker=True),
            folder, f"service_check_{count}",
        )
        inno_harness.run(exe)

    return run


def _pascal(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def test_a_service_that_was_not_set_up_is_what_the_next_start_reads(run_code, tmp_path):
    data = tmp_path / "OpenAVC"
    data.mkdir()

    run_code([f"RecordServiceFailure({_pascal(data)}, '0.41.0', {STILL_BEING_REMOVED});"])

    deferred = _deferred(data, "0.40.0", DeploymentType.WINDOWS_INSTALLER)
    reason = "could not set up the OpenAVC Windows service while Windows was still removing the previous one"
    assert deferred == {"to_version": "0.41.0", "attempts": 1, "reason": reason, "final": True}

    # An update to 0.41.0 whose installer could not set up the service, on a
    # system started on 0.40.0 again: its history row says why.
    run = update_run.UpdateRun("0.41.0", update_run.CHECKED, step=update_run.RESTARTING, from_version="0.40.0")
    settled = update_run.settle(run, "0.40.0", deferred)
    assert (settled.end, settled.error) == (
        update_run.FAILED, f"Update did not apply ({reason}); install v0.41.0 again once that is fixed",
    )


def test_any_other_service_failure_gives_the_plain_reason(run_code, tmp_path):
    data = tmp_path / "OpenAVC"
    data.mkdir()
    run_code([f"RecordServiceFailure({_pascal(data)}, '0.41.0', 3);"])
    deferred = _deferred(data, "0.40.0", DeploymentType.WINDOWS_INSTALLER)
    assert deferred["reason"] == "could not set up the OpenAVC Windows service"


def test_a_first_install_leaves_no_record_where_no_data_folder_is(run_code, tmp_path):
    """Nothing earlier is there to start, and the folder would be made
    before the script that locks it ran."""
    data = tmp_path / "OpenAVC"
    run_code([f"RecordServiceFailure({_pascal(data)}, '0.41.0', 3);"])
    assert not data.exists()


def test_the_record_survives_an_earlier_installer_and_goes_with_its_own_version(run_code, tmp_path):
    """0.42.0's installer could not set up the service; 0.41.0's installer,
    run to get a system going again, sets up its own and leaves the record,
    so the 0.41.0 server says why 0.42.0 is not installed. Installing 0.42.0
    again drops it."""
    data = tmp_path / "OpenAVC"
    data.mkdir()
    record = data / "apply-update.retry"

    run_code([
        f"RecordServiceFailure({_pascal(data)}, '0.42.0', {STILL_BEING_REMOVED});",
        f"DropServiceRecordFor({_pascal(data)}, '0.41.0');",
    ])
    assert record.exists()
    deferred = _deferred(data, "0.41.0", DeploymentType.WINDOWS_INSTALLER)
    assert deferred["to_version"] == "0.42.0" and deferred["final"] is True

    run_code([f"DropServiceRecordFor({_pascal(data)}, '0.42.0');"])
    assert not record.exists()


def _deferred(data: Path, running: str, deployment: DeploymentType) -> dict | None:
    with patch("openavc.updater.manager.__version__", running):
        manager = UpdateManager(state_store=None, data_dir=data)
        manager._deployment_type = deployment
        return manager.get_deferred_update()


def test_a_windows_server_not_older_than_the_record_reads_none(tmp_path):
    """A record for 0.42.0 left after 0.43.0 was installed is no update that
    is still waiting."""
    (tmp_path / "apply-update.retry").write_text(json.dumps({
        "to_version": "0.42.0", "attempts": 1, "reason": "could not set up the OpenAVC Windows service",
        "final": True,
    }), encoding="utf-8")
    assert _deferred(tmp_path, "0.41.0", DeploymentType.WINDOWS_INSTALLER)["to_version"] == "0.42.0"
    for running in ("0.42.0", "0.43.0"):
        assert _deferred(tmp_path, running, DeploymentType.WINDOWS_INSTALLER) is None, running


def test_elsewhere_the_helper_s_record_is_read_whatever_its_version(tmp_path):
    """The Linux and Mac helper sets aside a downgrade the cloud sent too."""
    (tmp_path / "apply-update.retry").write_text(json.dumps({
        "to_version": "0.40.0", "attempts": 1, "reason": "no room", "final": False,
    }), encoding="utf-8")
    assert _deferred(tmp_path, "0.41.0", DeploymentType.LINUX_PACKAGE)["to_version"] == "0.40.0"


def test_setup_exits_non_zero_once_the_service_was_not_set_up(run_code, tmp_path):
    answers = tmp_path / "answers.txt"
    answer = (
        f"SaveStringToFile({_pascal(answers)}, IntToStr(GetCustomSetupExitCode()) + ' '"
        " + IntToStr(Ord(ServiceIsSetUp())) + ' ', True);"
    )
    run_code([answer, "ServiceFailure := 3;", answer])
    before_code, before_linked, after_code, after_linked = answers.read_text(encoding="ascii").split()
    assert (before_code, before_linked) == ("0", "1")
    assert after_linked == "0", "the Finish page still offers the link to a server that is not running"
    assert after_code not in ("0", "1", "2", "3", "4", "5", "6", "7", "8"), (
        "0 is success, and Setup's own exit codes say other things"
    )


# -- the script against Windows' service manager -------------------------------

SC_MANAGER_CONNECT = 0x0001
SERVICE_QUERY_STATUS = 0x0004
DOES_NOT_EXIST = 1060


def _elevated_reason() -> str | None:
    if not sys.platform.startswith("win"):
        return "this is not Windows"
    try:
        if not ctypes.windll.shell32.IsUserAnAdmin():
            return "this process is not elevated"
    except (AttributeError, OSError) as exc:
        return f"elevation could not be checked ({exc})"
    return None


def _sc_query(name: str) -> int:
    return subprocess.run(
        [os.path.join(os.environ["SystemRoot"], "System32", "sc.exe"), "query", name],
        capture_output=True, timeout=30,
    ).returncode


class _Hold:
    """A handle on a service, which keeps Windows from deleting it once it is
    removed: what an open Services window does."""

    def __init__(self, name: str):
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi.OpenSCManagerW.restype = ctypes.c_void_p
        advapi.OpenSCManagerW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        advapi.OpenServiceW.restype = ctypes.c_void_p
        advapi.OpenServiceW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
        advapi.CloseServiceHandle.argtypes = [ctypes.c_void_p]
        self._advapi = advapi
        self._manager = advapi.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
        assert self._manager, ctypes.WinError(ctypes.get_last_error())
        self._service = advapi.OpenServiceW(self._manager, name, SERVICE_QUERY_STATUS)
        assert self._service, ctypes.WinError(ctypes.get_last_error())

    def release(self) -> None:
        if self._service:
            self._advapi.CloseServiceHandle(self._service)
            self._service = None
        if self._manager:
            self._advapi.CloseServiceHandle(self._manager)
            self._manager = None


def _service_settings(name: str) -> dict | None:
    """Every value under a service's key, its NSSM parameters included, or
    None when there is no such service."""
    import winreg

    def values(key) -> dict:
        found, i = {}, 0
        while True:
            try:
                value_name, value, _kind = winreg.EnumValue(key, i)
            except OSError:
                return found
            found[value_name] = value
            i += 1

    def walk(key, prefix: str, found: dict) -> None:
        found.update({f"{prefix}[{k}]": v for k, v in values(key).items()})
        j = 0
        while True:
            try:
                sub = winreg.EnumKey(key, j)
            except OSError:
                return
            with winreg.OpenKey(key, sub) as opened:
                walk(opened, f"{prefix}{sub}\\", found)
            j += 1

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Services\{name}") as key:
            found: dict = {}
            walk(key, "", found)
            return found
    except FileNotFoundError:
        return None


@pytest.fixture
def service(tmp_path):
    """An install folder holding install-service.bat with only the service's
    name and display name changed; yields (run the script, the name). Spaces
    and parentheses in the folder, as in Program Files (x86).

    The display name too, because nssm finds a service by its display name:
    a second service shown as "OpenAVC Room Control Server" has every
    setting after the first written to the OpenAVC service. The OpenAVC
    service this computer may have is held to be left exactly as it was."""
    gates.skip_or_fail(gates.HOST_FIREWALL, _elevated_reason())
    name = f"OpenAVCTest{uuid.uuid4().hex[:8]}"
    install = tmp_path / "Open AVC (x86)"
    install.mkdir()
    text = INSTALL_SERVICE_BAT.read_text(encoding="utf-8")
    renamed, count = re.subn(r'(\.exe" \w+ )OpenAVC\b', rf"\g<1>{name}", text)
    assert count and not re.search(r'\.exe" \w+ OpenAVC\b', renamed)
    renamed, shown = re.subn(r' DisplayName "[^"]+"', f' DisplayName "{name} (a test)"', renamed)
    assert shown == 1
    (install / "install-service.bat").write_text(renamed, encoding="utf-8")
    shutil.copy2(SECURE_BAT, install / "secure-data-dir.bat")
    shutil.copy2(NSSM, install / "nssm.exe")
    # The program the service would run; never started here.
    shutil.copy2(NSSM, install / "openavc-server.exe")
    data = tmp_path / "data"
    script = install / "install-service.bat"

    def run() -> subprocess.CompletedProcess:
        return subprocess.run(
            f'cmd /d /s /c ""{script}" "{install}" "{data}""',
            capture_output=True, text=True, errors="replace", timeout=180,
        )

    installed = _service_settings("OpenAVC")
    try:
        yield run, name
    finally:
        # Windows' own sc, which takes the name as given.
        subprocess.run(
            [os.path.join(os.environ["SystemRoot"], "System32", "sc.exe"), "delete", name],
            capture_output=True, timeout=60,
        )
        for _ in range(30):
            if _sc_query(name) == DOES_NOT_EXIST:
                break
            time.sleep(1)
    assert _service_settings("OpenAVC") == installed, "the test changed this computer's OpenAVC service"


def _app_exit_42(name: str) -> str:
    import winreg

    key = rf"SYSTEM\CurrentControlSet\Services\{name}\Parameters\AppExit"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as opened:
        return winreg.QueryValueEx(opened, "42")[0]


def test_the_script_installs_the_service_and_writes_every_setting(service):
    run, name = service
    done = run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "OpenAVC service installed." in done.stdout
    assert _sc_query(name) == 0
    assert _app_exit_42(name) == "Exit"
    settings = _service_settings(name)
    assert settings["Parameters\\[AppDirectory]"].endswith("Open AVC (x86)")
    assert settings["Parameters\\[AppStopMethodConsole]"] == 20000
    assert any(entry.startswith("OPENAVC_DATA_DIR=") for entry in settings["Parameters\\[AppEnvironmentExtra]"])

    # An update over it, with nothing holding it open.
    again = run()
    assert again.returncode == 0, again.stdout + again.stderr
    assert _app_exit_42(name) == "Exit"


def test_a_reinstall_waits_for_windows_to_finish_removing_the_previous_service(service):
    run, name = service
    assert run().returncode == 0
    hold = _Hold(name)
    released = threading.Timer(4, hold.release)
    released.start()
    try:
        started = time.monotonic()
        done = run()
        took = time.monotonic() - started
    finally:
        released.cancel()
        hold.release()
    assert done.returncode == 0, done.stdout + done.stderr
    assert "OpenAVC service installed." in done.stdout
    assert took >= 3, "the reinstall did not wait: the previous service was never held"
    assert _sc_query(name) == 0
    assert _app_exit_42(name) == "Exit"


def test_a_service_windows_never_finishes_removing_fails_the_install_and_says_so(service):
    run, name = service
    assert run().returncode == 0
    hold = _Hold(name)
    try:
        done = run()
    finally:
        hold.release()
    assert done.returncode == STILL_BEING_REMOVED, done.stdout + done.stderr
    assert "installed." not in done.stdout
    assert "Windows was still removing the previous one" in done.stderr
    for _ in range(30):
        if _sc_query(name) == DOES_NOT_EXIST:
            break
        time.sleep(1)
    assert _sc_query(name) == DOES_NOT_EXIST, "the previous service outlived its last handle"


def test_the_record_is_written_in_ascii():
    """SaveStringToFile writes the system code page, so what the record says
    reads the same in every one only while it is ASCII; a version is."""
    body = _procedure(_setup_iss(), "procedure RecordServiceFailure(")
    reasons = _procedure(_setup_iss(), "function ServiceFailureReason(")
    for text in re.findall(r"'([^']*)'", body + reasons):
        assert text.isascii(), text
