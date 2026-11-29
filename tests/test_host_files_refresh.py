"""What an update does to the files an install laid down outside its code tree
(installer/apply-lib.sh, refresh_host_files), run for real in a sandbox.

Every path is taken under a sandbox root, and systemctl, udevadm and usermod
are stand-ins that only write down how they were called, so nothing here
touches the machine running it. Not run as root, the library sets no owner,
which is the one thing left to the bench.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import gates
from tests.test_update_system import _BASH_MISSING, _BASH_PATH, _to_msys2_path

REPO_ROOT = Path(__file__).resolve().parents[1]
LIBRARY = REPO_ROOT / "installer" / "apply-lib.sh"

MANIFEST = """\
# set     mode owner      when    then          source         path
acme_type 755  root:root  always  -             a/run.sh       /opt/acme/scripts/run.sh
acme_type 644  root:root  always  enable        a/acme.service /etc/systemd/system/acme.service
acme_type 644  root:root  present unit          a/acme.path    /etc/systemd/system/acme.path
acme_type 644  root:root  always  udev:plugdev  a/99-acme.rules /etc/udev/rules.d/99-acme.rules
other_type 644 root:root  always  -             a/other        /etc/other
"""

RELEASE = {
    "a/run.sh": "#!/bin/sh\necho release 3\n",
    "a/acme.service": "[Service]\nExecStart=/opt/acme/scripts/run.sh\n",
    "a/acme.path": "[Path]\nDirectoryNotEmpty=/var/lib/acme/requests\n",
    "a/99-acme.rules": 'SUBSYSTEM=="usb", GROUP="plugdev", MODE="0660"\n',
    "a/other": "another install type's\n",
}
# Versions earlier releases shipped, which ./shipped lists.
EARLIER = {
    "/opt/acme/scripts/run.sh": ["#!/bin/sh\necho release 1\n", "#!/bin/sh\necho release 2\n"],
    "/etc/udev/rules.d/99-acme.rules": ['SUBSYSTEM=="usb", MODE="0666"\n'],
}

STUB = '#!/bin/sh\necho "$(basename "$0") $*" >> "{calls}"\n'


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _bash(path: Path) -> str:
    return _to_msys2_path(str(path)) if sys.platform == "win32" else str(path)


class Host:
    """A release's host files, a sandboxed system, and the refresh run on it."""

    def __init__(self, tmp_path: Path) -> None:
        self.lists = tmp_path / "release" / "host-files"
        for name, text in RELEASE.items():
            (self.lists / name).parent.mkdir(parents=True, exist_ok=True)
            (self.lists / name).write_text(text)
        (self.lists / "manifest").write_text(MANIFEST)
        (self.lists / "shipped").write_text("".join(
            f"{_sha(text)} {path}\n" for path, texts in EARLIER.items() for text in texts
        ))
        self.root = tmp_path / "root"
        self.root.mkdir()
        self.state = tmp_path / "state"
        self.record = self.state / "laid-down"
        self.kept = self.state / "kept"
        self.calls = tmp_path / "calls"
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name in ("systemctl", "udevadm", "usermod"):
            stub = self.bin / name
            stub.write_text(STUB.format(calls=_bash(self.calls)))
            stub.chmod(0o755)

    def path(self, path: str) -> Path:
        return self.root / path.lstrip("/")

    def put(self, path: str, text: str) -> Path:
        target = self.path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        return target

    def run(self, set_name: str = "acme_type", mode: str = "update", *, lists: Path | None = None) -> str:
        lists = lists or self.lists
        script = (
            f'DATA_DIR="{_bash(self.state)}"; LOG_TAG=test; '
            f'. "{_bash(LIBRARY)}"; '
            f'HOST_ROOT="{_bash(self.root)}"; HOST_RECORD="{_bash(self.record)}"; '
            f'HOST_KEPT="{_bash(self.kept)}"; '
            f'refresh_host_files {set_name} "{_bash(lists)}" "{_bash(lists)}" {mode}'
        )
        env = dict(os.environ, PATH=f"{_bash(self.bin)}{os.pathsep}{os.environ['PATH']}")
        done = subprocess.run([_BASH_PATH, "-c", script], capture_output=True, text=True, timeout=30, env=env)
        assert done.returncode == 0, done.stderr
        return done.stdout

    def calls_made(self) -> list[str]:
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def kept_paths(self) -> list[str]:
        return self.kept.read_text().splitlines() if self.kept.exists() else []

    def recorded(self) -> list[str]:
        return self.record.read_text().splitlines() if self.record.exists() else []


@pytest.fixture
def host(tmp_path: Path) -> Host:
    gates.skip_or_fail(gates.BASH, _BASH_MISSING)
    return Host(tmp_path)


def test_a_missing_file_is_laid_down_and_recorded(host: Host) -> None:
    host.run()

    script = host.path("/opt/acme/scripts/run.sh")
    assert script.read_text() == RELEASE["a/run.sh"]
    if sys.platform != "win32":
        assert script.stat().st_mode & 0o777 == 0o755
    assert f"{_sha(RELEASE['a/run.sh'])} /opt/acme/scripts/run.sh" in host.recorded()
    assert not host.kept.exists()


def test_a_unit_laid_down_where_it_was_missing_is_enabled(host: Host) -> None:
    host.run()

    assert "systemctl enable acme.service" in host.calls_made()
    assert "systemctl daemon-reload" in host.calls_made()


def test_a_unit_already_there_is_not_enabled_again(host: Host) -> None:
    """Somebody may have disabled it on purpose."""
    host.put("/etc/systemd/system/acme.service", "[Service]\nExecStart=/bin/true\n")
    host.record.parent.mkdir(parents=True)
    host.record.write_text("{} /etc/systemd/system/acme.service\n".format(_sha("[Service]\nExecStart=/bin/true\n")))

    host.run()

    assert host.path("/etc/systemd/system/acme.service").read_text() == RELEASE["a/acme.service"]
    assert "systemctl enable acme.service" not in host.calls_made()


def test_a_file_refreshed_only_where_present_is_not_laid_down(host: Host) -> None:
    host.run()

    assert not host.path("/etc/systemd/system/acme.path").exists()


def test_another_install_types_files_are_left_alone(host: Host) -> None:
    host.run()

    assert not host.path("/etc/other").exists()


def test_a_file_at_an_earlier_shipped_version_is_replaced(host: Host) -> None:
    host.put("/opt/acme/scripts/run.sh", EARLIER["/opt/acme/scripts/run.sh"][0])

    host.run()

    assert host.path("/opt/acme/scripts/run.sh").read_text() == RELEASE["a/run.sh"]
    assert not host.path("/opt/acme/scripts/run.sh.new").exists()
    assert "/opt/acme/scripts/run.sh" not in host.kept_paths()


def test_a_file_the_integrator_changed_is_kept_and_the_new_one_saved_beside_it(host: Host) -> None:
    changed = "#!/bin/sh\necho release 2, with our room's tweak\n"
    host.put("/opt/acme/scripts/run.sh", changed)

    out = host.run()

    assert host.path("/opt/acme/scripts/run.sh").read_text() == changed
    assert host.path("/opt/acme/scripts/run.sh.new").read_text() == RELEASE["a/run.sh"]
    assert host.kept_paths() == ["/opt/acme/scripts/run.sh"]
    assert "kept /opt/acme/scripts/run.sh" in out


def test_once_the_integrator_takes_the_new_one_the_note_clears(host: Host) -> None:
    host.put("/opt/acme/scripts/run.sh", "#!/bin/sh\necho ours\n")
    host.run()
    assert host.kept_paths() == ["/opt/acme/scripts/run.sh"]

    new = host.path("/opt/acme/scripts/run.sh.new")
    host.path("/opt/acme/scripts/run.sh").write_text(new.read_text())
    host.run()

    assert not host.kept.exists()
    assert not new.exists(), "the .new the file was copied from is left behind"


def test_deleting_the_new_one_says_the_change_is_dealt_with(host: Host) -> None:
    """Kept on purpose: the .new deleted, the note clears and the same
    version is not saved beside it again."""
    ours = "#!/bin/sh\necho ours\n"
    host.put("/opt/acme/scripts/run.sh", ours)
    host.run()
    new = host.path("/opt/acme/scripts/run.sh.new")
    new.unlink()

    host.run()

    assert host.path("/opt/acme/scripts/run.sh").read_text() == ours
    assert not new.exists()
    assert not host.kept.exists()


def test_a_release_with_another_version_saves_it_beside_the_kept_one_again(host: Host) -> None:
    host.put("/opt/acme/scripts/run.sh", "#!/bin/sh\necho ours\n")
    host.run()
    host.path("/opt/acme/scripts/run.sh.new").unlink()
    host.run()

    later = "#!/bin/sh\necho release 4\n"
    (host.lists / "a" / "run.sh").write_text(later)
    host.run()

    assert host.path("/opt/acme/scripts/run.sh.new").read_text() == later
    assert host.kept_paths() == ["/opt/acme/scripts/run.sh"]


def test_a_file_this_system_recorded_is_ours_after_a_rollback(host: Host, tmp_path: Path) -> None:
    """The release rolled back to does not know the newer release's version,
    which the record holds."""
    newer = "#!/bin/sh\necho release 4\n"
    host.put("/opt/acme/scripts/run.sh", newer)
    host.record.parent.mkdir(parents=True)
    host.record.write_text(f"{_sha(newer)} /opt/acme/scripts/run.sh\n")

    host.run()

    assert host.path("/opt/acme/scripts/run.sh").read_text() == RELEASE["a/run.sh"]
    assert not host.kept.exists()


def test_a_file_someone_removed_stays_removed(host: Host) -> None:
    host.run()
    host.path("/opt/acme/scripts/run.sh").unlink()

    host.run()

    assert not host.path("/opt/acme/scripts/run.sh").exists()


def test_a_link_in_a_files_place_is_left_alone_and_not_written_through(host: Host, tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("symbolic links need privileges on Windows")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text(EARLIER["/opt/acme/scripts/run.sh"][0])
    target = host.path("/opt/acme/scripts/run.sh")
    target.parent.mkdir(parents=True)
    target.symlink_to(elsewhere)

    host.run()

    assert target.is_symlink()
    assert elsewhere.read_text() == EARLIER["/opt/acme/scripts/run.sh"][0]
    assert not host.path("/opt/acme/scripts/run.sh.new").exists()


def test_a_pipe_in_a_files_place_does_not_hold_up_the_start(host: Host) -> None:
    if sys.platform == "win32":
        pytest.skip("no named pipes in the filesystem on Windows")
    target = host.path("/opt/acme/scripts/run.sh")
    target.parent.mkdir(parents=True)
    os.mkfifo(target)

    host.run()  # a hash of the pipe would block, and the run's timeout fail it

    assert not host.path("/opt/acme/scripts/run.sh.new").exists()


def test_the_udev_rule_brings_the_group_it_grants(host: Host) -> None:
    host.put("/etc/udev/rules.d/99-acme.rules", EARLIER["/etc/udev/rules.d/99-acme.rules"][0])

    host.run()

    calls = host.calls_made()
    assert host.path("/etc/udev/rules.d/99-acme.rules").read_text() == RELEASE["a/99-acme.rules"]
    assert "usermod -aG plugdev openavc" in calls
    assert calls.index("usermod -aG plugdev openavc") < calls.index("udevadm control --reload-rules")


def test_an_install_writes_over_whatever_is_there(host: Host) -> None:
    host.put("/opt/acme/scripts/run.sh", "#!/bin/sh\necho not the release\n")

    host.run(mode="install")

    assert host.path("/opt/acme/scripts/run.sh").read_text() == RELEASE["a/run.sh"]
    assert host.path("/etc/systemd/system/acme.path").read_text() == RELEASE["a/acme.path"]
    assert not host.kept.exists()


def test_a_release_with_no_manifest_changes_nothing_and_clears_the_note(host: Host, tmp_path: Path) -> None:
    """A rollback to a release from before the manifest."""
    host.put("/opt/acme/scripts/run.sh", "#!/bin/sh\necho ours\n")
    host.run()
    assert host.kept.exists()

    empty = tmp_path / "older-release"
    empty.mkdir()
    host.run(lists=empty)

    assert host.path("/opt/acme/scripts/run.sh").read_text() == "#!/bin/sh\necho ours\n"
    assert not host.kept.exists()


# --- The update helper, which runs the refresh at every start -----------------

HELPER = REPO_ROOT / "installer" / "update-helper.sh"
HOST_FILES = REPO_ROOT / "installer" / "host-files"


def _run_the_helper(tmp_path: Path, root: Path) -> str:
    """update-helper.sh on an install whose release carries the real host
    files, with every path the refresh takes under ROOT."""
    import shutil

    app = tmp_path / "app"
    shutil.copytree(HOST_FILES, app / "installer" / "host-files")
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    env = {
        key: value for key, value in os.environ.items()
        if key not in ("OPENAVC_FIRMWARE_HOST", "OPENAVC_HELPER_REEXEC")
    }
    env.update(OPENAVC_HOST_ROOT=_bash(root), OPENAVC_BOOT_DIRS=_bash(tmp_path / "boot"))
    done = subprocess.run(
        [_BASH_PATH, _bash(HELPER), _bash(data), _bash(app)],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_the_helper_lays_down_a_pi_images_files_and_names_the_list(tmp_path: Path) -> None:
    """A Pi flashed before the image wrote a marker: its first-boot unit is how
    the helper knows it, and it writes the marker for the starts after."""
    gates.skip_or_fail(gates.BASH, _BASH_MISSING)
    root = tmp_path / "root"
    unit = root / "etc" / "systemd" / "system" / "openavc-firstboot.service"
    unit.parent.mkdir(parents=True)
    unit.write_bytes((HOST_FILES / "pi" / "openavc-firstboot.service").read_bytes())

    _run_the_helper(tmp_path, root)

    assert (root / "etc" / "openavc-host-files" / "set").read_text().strip() == "pi_image"
    rule = root / "etc" / "polkit-1" / "rules.d" / "50-openavc-network.rules"
    assert rule.read_bytes() == (HOST_FILES / "pi" / "50-openavc-network.rules").read_bytes()
    assert (root / "opt" / "openavc" / "scripts" / "panel-kiosk.sh").exists()
    assert not (root / "Library").exists(), "a Mac's files were laid down on a Pi"


def test_the_helper_lays_down_nothing_on_a_linux_install(tmp_path: Path) -> None:
    gates.skip_or_fail(gates.BASH, _BASH_MISSING)
    root = tmp_path / "root"
    root.mkdir()

    _run_the_helper(tmp_path, root)

    laid = [p for p in root.rglob("*") if p.is_file()]
    assert laid == [], f"a plain Linux install got {laid}"
