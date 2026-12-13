"""The Windows installer moves aside a file another program holds.

A program that is not OpenAVC's can hold a file in the install folder (a
library it loaded from there). Setup cannot replace a held file, and a silent
install, as an update runs it, gave up at the first one with part of the
install already replaced, leaving a server that could not start. Now
PrepareToInstall, after stopping the service and the tray and before anything
is copied, renames each file that cannot be replaced where it is to a name
beside it, which Windows allows for a loaded library. A held file that cannot
be renamed stops the install there, with everything moved put back, the
service and the tray started again, and the reason recorded for the Updates
page.

The first tests read setup.iss, which is all a test can do with it off
Windows. The rest run the installer's own [Code] on Windows against real held
files: a library this process loaded, and a file it holds open without
letting it be renamed.
"""

from __future__ import annotations

import ctypes
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openavc.updater import update_run
from openavc.updater.manager import UpdateManager
from openavc.updater.platform import DeploymentType
from tests import gates, inno_harness

ENDING = ".openavc-replaced"
KEY = r"Software\OpenAVC installer held files test"


def _setup_iss() -> str:
    return inno_harness.SETUP_ISS.read_text(encoding="utf-8")


def _procedure(text: str, header: str) -> str:
    start = text.index(header)
    return text[start:text.index("\nend;", start)]


# -- what setup.iss says -------------------------------------------------------


def test_held_files_are_moved_aside_after_the_stops_and_before_any_copy():
    prepare = _procedure(_setup_iss(), "function PrepareToInstall(")
    stop = prepare.index("'stop OpenAVC'")
    tray = prepare.index("'/F /IM openavc-tray.exe'")
    wait = prepare.index("WaitUntilReplaceable(App + '\\openavc-server.exe');")
    move = prepare.index("Held := MoveHeldFilesAside(App);")
    assert stop < tray < wait < move


def test_a_file_that_cannot_be_moved_stops_the_install_and_starts_what_was_stopped():
    prepare = _procedure(_setup_iss(), "function PrepareToInstall(")
    refusal = prepare[prepare.index("if Held <> '' then"):]
    record = refusal.index("RecordNotApplied(")
    started = refusal.index("StartAgainWhatWasStopped();")
    message = refusal.index("Result := HeldFileMessage(Held);")
    assert record < started < message


def test_an_install_that_stops_part_way_starts_what_was_stopped():
    deinit = _procedure(_setup_iss(), "procedure DeinitializeSetup(")
    assert "if not InstallFinished then\n    StartAgainWhatWasStopped();" in deinit
    steps = _procedure(_setup_iss(), "procedure CurStepChanged(")
    assert steps.index("InstallFinished := True;") < steps.index("SetUpService();")


def test_an_uninstall_deletes_the_copies_an_install_moved_aside():
    """Otherwise a copy nothing holds any more keeps the install folder there
    after an uninstall."""
    steps = _procedure(_setup_iss(), "procedure CurUninstallStepChanged(")
    deleted = steps.index("DeleteMovedAside(ExpandConstant('{app}'));")
    assert deleted < steps.index("RemoveAppDirLeftovers();")
    assert deleted > steps.index("usPostUninstall")


def test_a_moved_copy_is_never_taken_for_a_library_or_a_module():
    """The bundle folder is where the server finds its libraries and modules,
    so a moved copy must not end in a name either would load."""
    assert f"MovedAsideEnding = '{ENDING}';" in _setup_iss()
    for loaded in (".dll", ".pyd", ".py", ".exe", ".zip"):
        assert not ENDING.endswith(loaded)


# -- the installer's own code, on Windows --------------------------------------


def _windows_reason() -> str | None:
    if not sys.platform.startswith("win"):
        return "this is not Windows"
    if not inno_harness.iscc():
        return "Inno Setup (iscc) is not installed"
    return None


@pytest.fixture(scope="module")
def move_aside(tmp_path_factory):
    """MoveHeldFilesAside on a folder, as the installer runs it: the folder
    and the file to write its answer to are read from the registry."""
    gates.skip_or_fail(gates.HOST_FIREWALL, _windows_reason())
    import winreg

    exe = inno_harness.build(
        inno_harness.code_harness(
            _setup_iss(), "OpenAVC held files check",
            [
                f"if RegQueryStringValue(HKCU, '{KEY}', 'Folder', Folder) and",
                f"  RegQueryStringValue(HKCU, '{KEY}', 'Answer', Answer) then",
                "  SaveStringToFile(Answer, '[' + MoveHeldFilesAside(Folder) + ']', False);",
            ],
            variables=["Folder, Answer: String;"],
            run_as_invoker=True,
        ),
        tmp_path_factory.mktemp("held_files"), "held_files",
    )

    def run(folder: Path) -> str:
        answer = folder.parent / f"{folder.name}.answer"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.SetValueEx(key, "Folder", 0, winreg.REG_SZ, str(folder))
            winreg.SetValueEx(key, "Answer", 0, winreg.REG_SZ, str(answer))
        try:
            inno_harness.run(exe)
        finally:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        text = answer.read_text(encoding="mbcs")
        assert text.startswith("[") and text.endswith("]"), text
        return text[1:-1]

    return run


@pytest.fixture
def loaded(tmp_path):
    """Loads a copy of a library from a folder, as another program would, and
    lets it go after the test."""
    handles = []

    source = Path(sys.base_prefix) / "python3.dll"
    assert source.is_file(), f"no library to load a copy of at {source}"

    def load(path: Path) -> Path:
        shutil.copyfile(source, path)
        handles.append(ctypes.WinDLL(str(path)))
        return path

    yield load
    import _ctypes

    for library in handles:
        _ctypes.FreeLibrary(library._handle)


def _install_folder(tmp_path: Path) -> Path:
    app = tmp_path / "OpenAVC"
    (app / "_internal" / "acme").mkdir(parents=True)
    (app / "openavc-server.exe").write_bytes(b"server")
    (app / "_internal" / "acme" / "widget.py").write_text("x = 1\n", encoding="utf-8")
    return app


def test_a_loaded_library_is_moved_aside_and_nothing_else_moves(move_aside, loaded, tmp_path):
    app = _install_folder(tmp_path)
    library = loaded(app / "_internal" / "ACME140.dll")
    deeper = loaded(app / "_internal" / "acme" / "acme_native.dll")

    assert move_aside(app) == ""

    for path in (library, deeper):
        assert not path.exists(), f"{path.name} is still where the new one goes"
        assert path.with_name(path.name + ENDING).is_file()
    assert (app / "openavc-server.exe").read_bytes() == b"server"
    assert (app / "_internal" / "acme" / "widget.py").is_file()
    assert not list(app.rglob(f"widget.py{ENDING}"))


def test_a_file_that_cannot_be_moved_is_named_and_nothing_stays_moved(move_aside, loaded, tmp_path):
    """A file open without leave to rename it (as an editor holds one) cannot
    be moved, so the install stops before anything is replaced; the library
    moved before it is put back, so the system starts as it was."""
    app = _install_folder(tmp_path)
    library = loaded(app / "_internal" / "ACME140.dll")
    # Found after the library (a folder's files come in name order), so the
    # library is moved first and has to be put back.
    script = app / "scripts" / "x.py"
    script.parent.mkdir()
    script.write_text("x = 1\n", encoding="utf-8")
    with open(script, encoding="utf-8"):
        assert move_aside(app) == str(script)

    assert library.is_file()
    assert script.is_file()
    assert not list(app.rglob(f"*{ENDING}"))


def test_a_copy_an_earlier_install_moved_aside_goes_once_nothing_holds_it(move_aside, loaded, tmp_path):
    app = _install_folder(tmp_path)
    free_leftover = app / "_internal" / f"old.dll{ENDING}"
    free_leftover.write_bytes(b"old")
    held_leftover = loaded(app / "_internal" / f"ACME140.dll{ENDING}")
    library = loaded(app / "_internal" / "ACME140.dll")

    assert move_aside(app) == ""

    assert not free_leftover.exists()
    assert held_leftover.is_file()
    assert not library.exists()
    assert library.with_name(f"ACME140.dll.1{ENDING}").is_file()


def test_nothing_is_moved_in_a_folder_nobody_holds_anything_in(move_aside, tmp_path):
    app = _install_folder(tmp_path)
    before = sorted(p.relative_to(app) for p in app.rglob("*"))
    assert move_aside(app) == ""
    assert sorted(p.relative_to(app) for p in app.rglob("*")) == before


# -- the record the Updates page reads ------------------------------------------


@pytest.fixture(scope="module")
def record_not_applied(tmp_path_factory):
    gates.skip_or_fail(gates.HOST_FIREWALL, _windows_reason())
    import winreg

    exe = inno_harness.build(
        inno_harness.code_harness(
            _setup_iss(), "OpenAVC not applied record check",
            [
                f"if RegQueryStringValue(HKCU, '{KEY}', 'DataDir', DataDir) and",
                f"  RegQueryStringValue(HKCU, '{KEY}', 'Held', Held) then",
                "  RecordNotApplied(DataDir, '0.42.0', HeldFileReason(Held));",
            ],
            variables=["DataDir, Held: String;"],
            run_as_invoker=True,
        ),
        tmp_path_factory.mktemp("not_applied"), "not_applied",
    )

    def run(data: Path, held: str) -> None:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
            winreg.SetValueEx(key, "DataDir", 0, winreg.REG_SZ, str(data))
            winreg.SetValueEx(key, "Held", 0, winreg.REG_SZ, held)
        try:
            inno_harness.run(exe)
        finally:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)

    return run


@pytest.mark.parametrize("held", [
    r"C:\Program Files\OpenAVC\_internal\VCRUNTIME140.dll",
    "D:\\Räume \"AV\" Übersicht\\OpenAVC\\_internal\\acme.dll",
    "E:\\Spaces \U0001F39B\\OpenAVC\\scripts\\x.py",
])
def test_a_refused_install_says_which_file_on_the_updates_page(record_not_applied, tmp_path, held):
    data = tmp_path / "OpenAVC"
    data.mkdir()

    record_not_applied(data, held)

    raw = (data / "apply-update.retry").read_bytes()
    assert raw.isascii()
    assert json.loads(raw)["reason"] == f"could not replace {held}, which another program has open"
    with patch("openavc.updater.manager.__version__", "0.41.0"):
        manager = UpdateManager(state_store=None, data_dir=data)
        manager._deployment_type = DeploymentType.WINDOWS_INSTALLER
        deferred = manager.get_deferred_update()
    assert deferred["to_version"] == "0.42.0" and deferred["final"] is True
    run = update_run.UpdateRun("0.42.0", update_run.CHECKED, step=update_run.RESTARTING, from_version="0.41.0")
    settled = update_run.settle(run, "0.41.0", deferred)
    assert settled.end == update_run.FAILED
    assert held in settled.error
