"""The scripts root runs change nothing in the service account's folders with
root's own rights.

A plugin runs as that account, and that account can put a link in place of any
name in its data folder. Root following one wrote, owned or cleared whatever
the link named. Here the scripts run as root would run them (``id`` answers 0)
with a ``runuser`` that notes the account and what it was given and does
nothing, so a change that still happens in the data folder is one root made
itself.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_update_system import _build_fake_install, _build_update_tarball

INSTALLER = Path(__file__).resolve().parents[1] / "installer"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="the scripts run on Linux",
)


@pytest.fixture
def as_root(tmp_path):
    """Run one of the scripts as root would, every handover to the service
    account noted and not carried out: (run, handed over)."""
    stubs, notes = tmp_path / "bin", tmp_path / "handed-over"
    stubs.mkdir()
    notes.write_text("")
    for name, body in {
        "id": 'case "$*" in -u) echo 0 ;; *) exit 1 ;; esac',
        "stat": "echo svc",
        "runuser": f'echo "$*" >> "{notes}"',
        "chown": "exit 0", "chpasswd": f'cat > "{tmp_path}/chpasswd"', "passwd": "exit 0",
        "ufw": "exit 0", "logger": "exit 0", "usermod": "exit 0", "systemctl": "exit 0",
    }.items():
        (stubs / name).write_text(f"#!/bin/bash\n{body}\n")
        (stubs / name).chmod(0o755)

    def run(script: str, *args: object, **env: str) -> str:
        done = subprocess.run(
            ["bash", str(INSTALLER / script), *map(str, args)], capture_output=True, text=True, timeout=60,
            env={**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}", "PYTHON": sys.executable, **env},
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    return run, notes.read_text


def _contents(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_the_firewall_sync_hands_over_both_files_it_keeps(tmp_path, as_root):
    run, handed_over = as_root
    data = tmp_path / "data"
    data.mkdir()

    run("firewall-sync.sh", data, FIREWALL_SYNC_BACKEND="ufw")

    assert _contents(data) == {}
    assert handed_over().count("-u svc --") == 2
    assert ".firewall_ports" in handed_over() and ".firewall_backend" in handed_over()


def test_the_list_of_opened_ports_is_read_as_the_service_account(tmp_path, as_root):
    """A link in its place is any file on the system, and each word read from
    it went to the firewall's command line and the system log."""
    run, handed_over = as_root
    data, closed = tmp_path / "data", tmp_path / "closed"
    data.mkdir()
    (data / ".firewall_ports").write_text("9999/tcp")
    (tmp_path / "bin" / "ufw").write_text(f'#!/bin/bash\necho "$*" >> "{closed}"\n')

    run("firewall-sync.sh", data, FIREWALL_SYNC_BACKEND="ufw")

    assert "9999" not in closed.read_text()
    assert f"cat {data}/.firewall_ports" in handed_over()


def test_the_pi_helper_touches_the_spool_as_the_service_account_only(tmp_path, as_root):
    run, handed_over = as_root
    requests = tmp_path / "data" / "priv-requests"
    requests.mkdir(parents=True)
    (requests / "r1.json").write_text(json.dumps({"action": "set_password", "password": "x", "want_result": True}))
    before = _contents(tmp_path / "data")

    run("openavc-privileged-helper.sh", tmp_path / "data")

    assert _contents(tmp_path / "data") == before
    assert not (tmp_path / "data" / "priv-results").exists()
    assert all(line.startswith("-u openavc --") for line in handed_over().splitlines() if line.startswith("-u"))


def test_an_update_set_aside_is_recorded_by_the_service_account(tmp_path, as_root):
    """The record repeats words from the instruction, which that account
    writes, so root writing it through a link put those words anywhere."""
    run, handed_over = as_root
    data, app = tmp_path / "data", tmp_path / "app"
    data.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_install(app, "1.0.0")
    artifact = _build_update_tarball(tmp_path / "release", "2.0.0")
    (data / "apply-update.json").write_text(json.dumps({"artifact": str(artifact), "to_version": "2.0.0"}))
    # The release cannot be copied beside the install: set aside to try again.
    (tmp_path / "bin" / "cp").write_text("#!/bin/bash\nexit 1\n")
    (tmp_path / "bin" / "cp").chmod(0o755)

    said = run("update-helper.sh", data, app)

    assert "deferred after attempt 1" in said
    assert _contents(data) == {}
    assert "-u svc -- /bin/sh -c" in handed_over() and "apply-update.retry" in handed_over()


def test_the_python_environment_runs_as_the_account_that_can_change_it(tmp_path, as_root):
    """The desktop session of a Raspberry Pi is that account's too."""
    run, handed_over = as_root
    data, app = tmp_path / "data", tmp_path / "app"
    data.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_install(app, "1.0.0")
    ran = tmp_path / "ran-as-root"
    for name in ("python3", "pip"):
        program = app / "venv" / "bin" / name
        program.parent.mkdir(parents=True, exist_ok=True)
        program.write_text(f'#!/bin/bash\necho {name} >> "{ran}"\n')
        program.chmod(0o755)
    (app / "requirements.txt").write_text("")
    artifact = _build_update_tarball(tmp_path / "release", "2.0.0")
    (data / "apply-update.json").write_text(json.dumps({"artifact": str(artifact), "to_version": "2.0.0"}))

    run("update-helper.sh", data, app)

    assert not ran.exists(), ran.read_text()
    assert "venv/bin/python3" in handed_over() and "venv/bin/pip" in handed_over()


def test_what_was_checked_is_what_is_unpacked(tmp_path, as_root):
    """The downloaded file is the service account's: one swapped after its
    signature was checked was unpacked by root all the same."""
    run, _ = as_root
    data, app = tmp_path / "data", tmp_path / "app"
    data.mkdir()
    for name in ("release", "other"):
        (tmp_path / name).mkdir()
    _build_fake_install(app, "1.0.0")
    artifact = _build_update_tarball(tmp_path / "release", "2.0.0")
    other = _build_update_tarball(tmp_path / "other", "6.6.6")
    (app / "installer" / "trusted-keys").mkdir(parents=True)
    (app / "installer" / "trusted-keys" / "k.pem").write_text("key")
    Path(f"{artifact}.sig").write_text("signature")
    # The check itself is the moment of the swap.
    openssl = tmp_path / "bin" / "openssl"
    openssl.write_text(f'#!/bin/bash\ncp "{other}" "{artifact}"\n')
    openssl.chmod(0o755)
    (data / "apply-update.json").write_text(json.dumps({"artifact": str(artifact), "to_version": "2.0.0"}))

    run("update-helper.sh", data, app)

    assert "2.0.0" in (app / "openavc" / "version.py").read_text()
    assert not (tmp_path / "app.artifact").exists()


def test_the_copy_that_is_checked_is_closed_to_every_other_account(tmp_path, as_root):
    """From before the release is copied in, whatever umask the helper starts
    with, and where the mode cannot be changed afterwards."""
    run, _ = as_root
    data, app = tmp_path / "data", tmp_path / "app"
    data.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_install(app, "1.0.0")
    artifact = _build_update_tarball(tmp_path / "release", "2.0.0")
    (data / "apply-update.json").write_text(json.dumps({"artifact": str(artifact), "to_version": "2.0.0"}))
    seen = tmp_path / "seen"
    for name, body in {
        "cp": f'[ -d "{app}.artifact" ] && ls -ld "{app}.artifact" >> "{seen}"\nexec {shutil.which("cp")} "$@"',
        "chmod": f'case "$*" in *.artifact) exit 1 ;; esac\nexec {shutil.which("chmod")} "$@"',
    }.items():
        (tmp_path / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / "bin" / name).chmod(0o755)

    before = os.umask(0)
    try:
        run("update-helper.sh", data, app)
    finally:
        os.umask(before)

    assert seen.read_text().startswith("drwx------")
    assert "2.0.0" in (app / "openavc" / "version.py").read_text()


def test_the_logins_are_put_back_by_the_service_account(tmp_path, as_root):
    """Before an earlier release goes in. The project files stay that
    account's, and root runs nothing it can change."""
    run, handed_over = as_root
    data, app = tmp_path / "data", tmp_path / "app"
    data.mkdir()
    (tmp_path / "release").mkdir()
    _build_fake_install(app, "2.0.0")
    artifact = _build_update_tarball(tmp_path / "release", "1.0.0")
    (data / "apply-update.json").write_text(json.dumps({
        "artifact": str(artifact), "to_version": "1.0.0", "put_back_logins": "/srv/hall/project.avc",
    }))

    run("update-helper.sh", data, app)

    asked = [line for line in handed_over().splitlines() if "--put-back-logins" in line]
    assert len(asked) == 1
    assert asked[0].startswith(f"-u svc -- env OPENAVC_DATA_DIR={data} ")
    assert asked[0].endswith(f"{app}/venv/bin/python3 -m openavc.main --put-back-logins /srv/hall/project.avc")
