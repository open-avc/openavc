"""The Windows installer and the macOS .pkg put a release in place as an update does.

An in-app update on Linux and the Mac, and a re-run of install.sh, put a
release in place through installer/apply-lib.sh. The Windows installer
(installer/setup.iss) and the .pkg (installer/macos/scripts/) do it by code of
their own, and these tests hold them to what the library decides:

- the copy kept to roll back to is the install that was running, and an older
  one never outlives an install. On Windows that copy is the running version's
  installer in the data folder's update-cache, which a rollback runs again;
- what the server left for its next start (an update staged or set aside to
  try again, a rollback) is dropped once a release is in place, so that start
  cannot put an older release over it or roll it back. On Windows an update
  and a rollback run an installer, never an instruction, and the one such
  record is the installer's own: an update whose service it could not set up;
- the data folder is the system's, and neither installer deletes from it
  beyond those records.

Both lay the release over the old copy where the library unpacks it into a
fresh folder, so a file a release removed stays unless the installer deletes
it by name. The two delete the same names: the layout releases before 0.25.0
left in the bundle.

The .pkg's scripts run here for real in a sandbox: OPENAVC_APP and
OPENAVC_DATA_DIR point into a temporary folder, which also keeps them off the
launchd of the Mac running the tests. Installer's own step between them,
laying the payload over the app, is a copy over it. The Windows installer is
read: Inno Setup runs only on Windows, and what it deletes and caches is
declared in its sections.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from openavc.updater import rollback
from openavc.updater.platform import DeploymentType
from openavc.updater.release_files import artifact_name
from openavc.utils.version_rule import read_version
from tests import gates
from tests.test_update_system import (
    _BASH_MISSING,
    _BASH_PATH,
    _as_bash_path,
    _build_bundle_tarball,
    _build_fake_bundle,
    _mac_install_with_a_previous_copy,
    _read_bundle_version,
    _run_mac_wrapper,
    _stage_mac_update,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
LIBRARY = REPO_ROOT / "installer" / "apply-lib.sh"
SETUP_ISS = REPO_ROOT / "installer" / "setup.iss"
PREINSTALL = REPO_ROOT / "installer" / "macos" / "scripts" / "preinstall"
POSTINSTALL = REPO_ROOT / "installer" / "macos" / "scripts" / "postinstall"

# What the Mac's next start acts on: the names openavc-macos-run.sh reads and
# the one the library sets an update aside under.
INSTRUCTIONS = ("apply-update.json", "apply-update.retry", "apply-rollback")

# The bundle's frozen payload, where a release's own files live.
INTERNAL = Path("Contents", "Resources", "server", "_internal")

# Records what it was asked, for the one test that lets the .pkg's preinstall
# stop services.
FAKE_LAUNCHCTL = '#!/bin/bash\necho "$*" >> "$FAKE_LAUNCHCTL_LOG"\nexit 0\n'

needs_bash = gates.skipif_missing(gates.BASH, _BASH_MISSING)


# --- The .pkg, run in a sandbox ----------------------------------------------


def _sandbox(app: Path, data: Path, **extra: str) -> dict[str, str]:
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("OPENAVC_", "FAKE_"))
    }
    environment.update({
        "OPENAVC_APP": _as_bash_path(app),
        "OPENAVC_DATA_DIR": _as_bash_path(data),
        "OPENAVC_LOG_DIR": _as_bash_path(data.parent / "Logs"),
        **extra,
    })
    return environment


def _run_script(script: Path, app: Path, data: Path, **extra: str) -> str:
    done = subprocess.run(
        [_BASH_PATH, _as_bash_path(script)],
        capture_output=True, text=True, timeout=60, env=_sandbox(app, data, **extra),
    )
    assert done.returncode == 0, done.stdout + done.stderr
    return done.stdout


def _payload(tmp_path: Path, version: str) -> Path:
    """The .pkg's payload: a bundle as build-macos.sh makes it, the apply
    library beside the run wrapper."""
    bundle = tmp_path / f"payload-{version}" / "OpenAVC.app"
    _build_fake_bundle(bundle, version)
    beside_wrapper = bundle / "Contents" / "MacOS"
    beside_wrapper.mkdir(parents=True, exist_ok=True)
    shutil.copy2(LIBRARY, beside_wrapper / "apply-lib.sh")
    return bundle


def _install_pkg(tmp_path: Path, app: Path, data: Path, version: str) -> None:
    """A .pkg install: preinstall, Installer laying the payload over the app
    (it merges into a bundle that is there), postinstall."""
    _run_script(PREINSTALL, app, data)
    shutil.copytree(_payload(tmp_path, version), app, dirs_exist_ok=True)
    _run_script(POSTINSTALL, app, data)


def _outcome(app: Path, data: Path) -> dict:
    """What an install leaves: the release in place, the copy Rollback offers,
    and what the next start would act on."""
    previous = Path(f"{app}.previous")
    return {
        "app": _read_bundle_version(app),
        "previous": _read_bundle_version(previous) if previous.exists() else None,
        "instructions": [name for name in INSTRUCTIONS if (data / name).exists()],
    }


def _data_files(data: Path) -> list[str]:
    return sorted(str(path.relative_to(data)) for path in data.rglob("*") if path.is_file())


def _with_projects_and_cache(data: Path) -> None:
    (data / "projects" / "default").mkdir(parents=True)
    (data / "projects" / "default" / "project.avc").write_text("{}")
    (data / "update-cache").mkdir()
    (data / "update-cache" / "openavc-1.0.0-macos-arm64.tar.gz").write_bytes(b"")


@needs_bash
def test_a_pkg_install_leaves_what_an_update_through_the_library_leaves(tmp_path):
    """The library's answer first: an in-app update from 1.0.0 to 2.0.0 on a
    Mac an earlier update left a 0.9.0 copy on. Then the .pkg of 2.0.0 over
    the same Mac."""
    by_update = tmp_path / "update"
    by_update.mkdir()
    data, app, _ = _mac_install_with_a_previous_copy(by_update)
    _stage_mac_update(data, _build_bundle_tarball(by_update / "staging", "2.0.0"))
    assert _run_mac_wrapper(data, app).returncode == 0
    expected = _outcome(app, data)

    by_pkg = tmp_path / "pkg"
    by_pkg.mkdir()
    data, app, _ = _mac_install_with_a_previous_copy(by_pkg)
    _with_projects_and_cache(data)
    kept = _data_files(data)
    _install_pkg(by_pkg, app, data, "2.0.0")

    assert _outcome(app, data) == expected, (
        "after the .pkg, Rollback would offer another copy than the update leaves: "
        "the copy kept is the app the install replaced"
    )
    assert _data_files(data) == kept, "the .pkg deleted something in the data folder"


@needs_bash
def test_a_first_pkg_install_leaves_no_copy_to_roll_back_to(tmp_path):
    """A copy left with no app beside it (the app dragged to the Trash rather
    than uninstalled) is no install this one replaces."""
    data = tmp_path / "Application Support"
    data.mkdir()
    app = tmp_path / "Applications" / "OpenAVC.app"
    _build_fake_bundle(Path(f"{app}.previous"), "0.9.0")

    _install_pkg(tmp_path, app, data, "2.0.0")

    assert _outcome(app, data) == {"app": "2.0.0", "previous": None, "instructions": []}


def _leave_for_the_next_start(data: Path, what: str, tarball: Path) -> None:
    record = {"artifact": _as_bash_path(tarball), "from_version": "1.0.0", "to_version": "1.5.0"}
    if what == "an update staged":
        (data / "apply-update.json").write_text(json.dumps(record))
    elif what == "an update set aside to try again":
        (data / "apply-update.retry").write_text(json.dumps(
            {**record, "attempts": 1, "reason": "no room", "final": False}
        ))
    else:
        (data / "apply-rollback").write_text("")


@needs_bash
@pytest.mark.parametrize(
    "left", ["an update staged", "an update set aside to try again", "a rollback asked for"]
)
def test_the_first_start_after_a_pkg_install_runs_the_release_it_installed(tmp_path, left):
    data, app, _ = _mac_install_with_a_previous_copy(tmp_path)
    _leave_for_the_next_start(data, left, _build_bundle_tarball(tmp_path / "staging", "1.5.0"))

    _install_pkg(tmp_path, app, data, "2.0.0")
    started = _run_mac_wrapper(data, app)

    assert started.returncode == 0, started.stdout + started.stderr
    assert "openavc-server stub v2.0.0" in started.stdout, (
        f"{left} outlived the .pkg install, and its first start acted on it: {started.stdout}"
    )
    assert _outcome(app, data) == {"app": "2.0.0", "previous": "1.0.0", "instructions": []}


@needs_bash
def test_the_pkg_stops_the_server_and_the_menu_bar_before_it_copies_the_app(tmp_path):
    data, app, _ = _mac_install_with_a_previous_copy(tmp_path)
    launchctl = tmp_path / "launchctl"
    launchctl.write_bytes(FAKE_LAUNCHCTL.encode("utf-8"))
    launchctl.chmod(0o755)
    log = tmp_path / "launchctl.log"

    _run_script(
        PREINSTALL, app, data,
        OPENAVC_LAUNCHCTL=_as_bash_path(launchctl),
        OPENAVC_CONSOLE_UID="501",
        FAKE_LAUNCHCTL_LOG=_as_bash_path(log),
    )

    assert log.read_text().splitlines() == [
        "bootout system/com.openavc.server",
        "bootout gui/501/com.openavc.menubar",
    ]


@needs_bash
def test_a_sandbox_run_that_names_no_launchctl_stops_nothing(tmp_path):
    """So running these tests never stops the server or the menu bar of the
    Mac they run on, even with a launchctl first on the PATH."""
    data, app, _ = _mac_install_with_a_previous_copy(tmp_path)
    launchctl = tmp_path / "bin" / "launchctl"
    launchctl.parent.mkdir()
    launchctl.write_bytes(FAKE_LAUNCHCTL.encode("utf-8"))
    launchctl.chmod(0o755)
    log = tmp_path / "launchctl.log"

    _run_script(
        PREINSTALL, app, data,
        PATH=os.pathsep.join([str(launchctl.parent), os.environ.get("PATH", "")]),
        FAKE_LAUNCHCTL_LOG=_as_bash_path(log),
    )
    _install_pkg(tmp_path, app, data, "2.0.0")

    assert not log.exists()


def test_the_installed_pkg_stops_its_services_with_the_system_launchctl():
    """The installed app's run is the one a test cannot make (it needs root
    and the real services); its launchctl is the system's."""
    script = PREINSTALL.read_text(encoding="utf-8")
    assert 'if [ "$APP" = "/Applications/OpenAVC.app" ]; then\n    LAUNCHCTL="${OPENAVC_LAUNCHCTL:-/bin/launchctl}"' in script
    assert 'APP="${OPENAVC_APP:-/Applications/OpenAVC.app}"' in script
    postinstall = POSTINSTALL.read_text(encoding="utf-8")
    assert 'APP="${OPENAVC_APP:-/Applications/OpenAVC.app}"' in postinstall


# --- What both installers delete in the bundle -------------------------------


def _iss_section(name: str) -> str:
    text = SETUP_ISS.read_text(encoding="utf-8")
    found = re.search(rf"^\[{name}\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
    assert found, f"setup.iss has no [{name}] section"
    return found.group(1)


def _windows_stale_layout() -> list[str]:
    names = re.findall(
        r'^Type: filesandordirs; Name: "\{app\}\\_internal\\([^"\\]+)"$',
        _iss_section("InstallDelete"), re.M,
    )
    assert names, "setup.iss's [InstallDelete] names nothing in {app}\\_internal; this reads the wrong lines"
    return sorted(names)


def _pkg_stale_layout() -> list[str]:
    found = re.search(r"^for stale in ([^;]+); do$", PREINSTALL.read_text(encoding="utf-8"), re.M)
    assert found, "preinstall has no `for stale in ...; do` loop; this reads the wrong lines"
    return sorted(found.group(1).split())


def test_both_installers_delete_the_same_layouts_releases_left_behind():
    """One bundle is built for both (installer/openavc.spec), so a name a
    release removed from it is deleted by both or it stays on one."""
    assert _pkg_stale_layout() == _windows_stale_layout()


@needs_bash
def test_the_pkg_deletes_them_after_it_keeps_the_app_as_it_ran(tmp_path):
    data, app, previous = _mac_install_with_a_previous_copy(tmp_path)
    stale = _pkg_stale_layout()
    for name in [*stale, "openavc"]:
        (app / INTERNAL / name).mkdir(parents=True)
        (app / INTERNAL / name / "__init__.py").write_text("")

    _run_script(PREINSTALL, app, data)

    assert sorted(p.name for p in (app / INTERNAL).iterdir()) == ["openavc"]
    assert sorted(p.name for p in (previous / INTERNAL).iterdir()) == sorted([*stale, "openavc"]), (
        "the copy kept to roll back to is not the app as it ran"
    )


# --- The Windows installer: the copy it keeps, and the data folder -----------


def _code_routine(name: str) -> str:
    text = SETUP_ISS.read_text(encoding="utf-8")
    found = re.search(rf"^(?:procedure|function) {name}\b.*?^end;$", text, re.M | re.S)
    assert found, f"setup.iss's [Code] has no {name}"
    return found.group(0)


def _service_data_dir() -> str:
    """The data folder the installer gives the service (install-service.bat's
    second argument), which the server's rollback reads update-cache from."""
    found = re.search(r"^  ServiceDataDir = '([^']+)';$", SETUP_ISS.read_text(encoding="utf-8"), re.M)
    set_up = _code_routine("SetUpService")
    assert found and "DataDir := ExpandConstant(ServiceDataDir);" in set_up and (
        "RunServiceScript('install-service.bat', AddQuotes(App) + ' ' + AddQuotes(DataDir));" in set_up
    ), "setup.iss no longer passes install-service.bat a data folder this can read"
    return found.group(1)


def test_every_windows_install_caches_itself_where_rollback_finds_it(tmp_path):
    """The running version's installer is the Windows copy to roll back to:
    the next update, or the next installer run by hand, leaves it in the cache,
    and Rollback runs it again. Under the name the in-app update downloads it
    by, so a version has one installer there, not two."""
    routine = _code_routine("CacheInstallerForRollback")
    cache_dir = re.search(r"CacheDir := ExpandConstant\('([^']+)'\);", routine)
    name = re.search(r"VersionedName := '([^']+)';", routine)
    assert cache_dir and name, "CacheInstallerForRollback no longer reads as this expects"
    assert cache_dir.group(1) == _service_data_dir() + "\\update-cache"

    cached = name.group(1).replace("{#MyAppVersion}", "0.41.0-rc1")
    assert cached == artifact_name("0.41.0-rc1", DeploymentType.WINDOWS_INSTALLER, "amd64")
    cache = tmp_path / "update-cache"
    cache.mkdir()
    (cache / cached).write_bytes(b"")
    assert rollback._cached_installers(cache) == [cache / cached]
    assert rollback._installer_version(cache / cached) == read_version("0.41.0rc1")

    post_install = re.search(
        r"if CurStep = ssPostInstall then\s*begin(.*?)end;", _code_routine("CurStepChanged"), re.S,
    )
    assert post_install and "CacheInstallerForRollback();" in post_install.group(1), (
        "an install no longer caches its own installer once its files are in place"
    )


def test_the_windows_installer_deletes_nothing_in_the_data_folder_but_its_own_record():
    """The one file it deletes there is the record of a service it could not
    set up, which only an installer writes on Windows: an instruction the next
    start reads, dropped once a release is in place, as the library's
    drop_instructions drops the rest (test_windows_service_setup.py)."""
    data_dir = _service_data_dir()
    for section in ("InstallDelete", "UninstallDelete"):
        try:
            entries = _iss_section(section)
        except AssertionError:
            continue
        assert data_dir.split("\\")[0] not in entries, (
            f"setup.iss's [{section}] deletes in {data_dir}"
        )
    text = SETUP_ISS.read_text(encoding="utf-8")
    record = re.search(r"^  ServiceRecordName = '([^']+)';$", text, re.M)
    assert record and record.group(1) in INSTRUCTIONS
    deleting = re.compile(r"\b(?:DelTree|DeleteFile|RemoveDir)\(([^;]*)\);")
    code = text[text.index("[Code]"):]
    for routine in re.finditer(r"^(?:procedure|function) (\w+).*?^end;$", code, re.M | re.S):
        name, body = routine.group(1), routine.group(0)
        for target in deleting.findall(body):
            if name == "DropServiceRecord":
                assert target == "DataDir + '\\' + ServiceRecordName", target
                continue
            assert not any(word in body for word in (data_dir.split("\\")[0], "ServiceDataDir", "DataDir")), (
                f"{name} reaches into {data_dir} and deletes"
            )
    assert "DropServiceRecord(DataDir);" in _code_routine("SetUpService")
