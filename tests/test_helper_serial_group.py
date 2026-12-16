"""The update helper puts the service account in the serial port group, and
the gpio group where the host has one, at every start
(installer/update-helper.sh, join_serial_group and join_gpio_group).

A USB-to-serial adapter's device node belongs to dialout (uucp on Arch), mode
0660, and an install made the service account with no other group, so the
server could not open a device on a serial port. The helper runs as root
before every start, so a new install, a re-run of install.sh and an update
all get the group.

Run for real in a sandbox: getent, id and usermod are stand-ins that answer
from files the test writes and write down how they were called, so nothing
here touches the machine running it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gates
from tests.test_host_files_refresh import HELPER, HOST_FILES, _bash
from tests.test_update_system import _BASH_MISSING, _BASH_PATH

STAND_INS = {
    # The groups this host has, one per line.
    "getent": '#!/bin/sh\n[ "$1" = group ] && grep -qx "$2" "{root}/groups" && exit 0\nexit 2\n',
    # The account, when the file saying it exists is there; its groups; and a
    # caller that is not root.
    "id": (
        '#!/bin/sh\n'
        'case "$1" in\n'
        '  -u) echo 1000 ;;\n'
        '  -nG) cat "{root}/member-of" 2>/dev/null ;;\n'
        '  openavc) [ -f "{root}/account" ] || exit 1 ;;\n'
        '  *) exit 1 ;;\n'
        'esac\n'
    ),
    "usermod": '#!/bin/sh\necho "usermod $*" >> "{root}/calls"\n',
    "systemctl": '#!/bin/sh\nexit 0\n',
    "udevadm": '#!/bin/sh\nexit 0\n',
    "systemd-run": '#!/bin/sh\nexit 0\n',
}


class Host:
    def __init__(self, tmp_path: Path, *, groups=("dialout",), account=True, member_of="openavc"):
        self.tmp = tmp_path
        self.state = tmp_path / "host"
        self.state.mkdir()
        (self.state / "groups").write_text("".join(f"{g}\n" for g in groups))
        (self.state / "member-of").write_text(member_of + "\n")
        if account:
            (self.state / "account").write_text("")
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name, text in STAND_INS.items():
            stub = self.bin / name
            stub.write_bytes(text.format(root=_bash(self.state)).encode())
            stub.chmod(0o755)

    def start(self) -> str:
        """update-helper.sh as the service's start runs it, with no
        instruction waiting, on an install whose release carries the real
        host files."""
        app = self.tmp / "app"
        shutil.copytree(HOST_FILES, app / "installer" / "host-files")
        data = self.tmp / "data"
        data.mkdir()
        root = self.tmp / "root"
        root.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAVC_FIRMWARE_HOST", "OPENAVC_HELPER_REEXEC")}
        env.update(OPENAVC_HOST_ROOT=_bash(root), OPENAVC_BOOT_DIRS=_bash(self.tmp / "boot"))
        done = subprocess.run(
            [_BASH_PATH, "-c", f'PATH="{_bash(self.bin)}:$PATH"; exec "$BASH" "$0" "$@"',
             _bash(HELPER), _bash(data), _bash(app)],
            capture_output=True, text=True, timeout=60, env=env,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    def calls(self) -> list[str]:
        path = self.state / "calls"
        return path.read_text().splitlines() if path.exists() else []


@pytest.fixture(autouse=True)
def _needs_bash():
    gates.skip_or_fail(gates.BASH, _BASH_MISSING)


def test_the_account_joins_dialout(tmp_path):
    host = Host(tmp_path)
    out = host.start()
    assert host.calls() == ["usermod -aG dialout openavc"]
    assert "added openavc to the dialout group, for serial ports" in out


def test_an_account_already_in_it_is_left_as_it_is(tmp_path):
    host = Host(tmp_path, member_of="openavc dialout")
    host.start()
    assert host.calls() == []


def test_on_a_host_whose_serial_group_is_uucp_it_joins_that(tmp_path):
    host = Host(tmp_path, groups=("uucp",))
    host.start()
    assert host.calls() == ["usermod -aG uucp openavc"]


@pytest.mark.parametrize("groups, account", [((), True), (("dialout",), False)])
def test_with_no_serial_group_or_no_account_nothing_is_changed(tmp_path, groups, account):
    host = Host(tmp_path, groups=groups, account=account)
    host.start()
    assert host.calls() == []


def test_on_a_host_with_a_gpio_group_the_account_joins_it_too(tmp_path):
    host = Host(tmp_path, groups=("dialout", "gpio"))
    out = host.start()
    assert host.calls() == ["usermod -aG dialout openavc", "usermod -aG gpio openavc"]
    assert "added openavc to the gpio group, for GPIO pins" in out


def test_an_account_already_in_the_gpio_group_is_left_as_it_is(tmp_path):
    host = Host(tmp_path, groups=("dialout", "gpio"), member_of="openavc dialout gpio")
    host.start()
    assert host.calls() == []


def test_a_gpio_group_is_joined_on_a_host_with_no_serial_group(tmp_path):
    host = Host(tmp_path, groups=("gpio",))
    host.start()
    assert host.calls() == ["usermod -aG gpio openavc"]


def test_with_a_gpio_group_but_no_account_nothing_is_changed(tmp_path):
    host = Host(tmp_path, groups=("gpio",), account=False)
    host.start()
    assert host.calls() == []
