"""The saved logins go back into the project before an earlier release goes in,
whichever start it goes in at.

The server puts them back as it ends for a downgrade or a rollback. One the
helper could not install then is set aside and installed at a later start, and
the newer version runs in between and moves the logins out of the project
again; one asked for while the server was still starting never had that last
step. So the script that makes the swap (update-helper.sh, on a Mac
openavc-macos-run.sh) runs the leaving install's ``--put-back-logins`` on the
project file the server named, before the swap.

These run the shipped scripts on stand-in installs whose program writes down
what it was asked and which version was in place when it was.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from tests import gates
from tests.test_update_system import (
    _BASH_MISSING,
    _as_bash_path,
    _build_bundle_tarball,
    _build_fake_bundle,
    _build_fake_install,
    _build_update_tarball,
    _read_bundle_version,
    _read_deferred,
    _read_version,
    _run_helper,
    _run_mac_wrapper,
)

pytestmark = [
    gates.skipif_missing(gates.BASH, _BASH_MISSING),
    pytest.mark.skipif(sys.platform == "win32", reason="the scripts run on Linux and macOS"),
]

# A project folder with a space, a quote and a letter outside ASCII: each
# passes through a JSON record the shell writes.
PROJECT = 'Hall "B" é/project.avc'


class _Install:
    """A stand-in install of 2.0.0 with 1.0.0 to go back to: ``start`` runs
    the shipped script once, ``asked`` is each put-back the running install
    was asked for, as (the version in place, the project, the data folder)."""

    def __init__(self, root: Path, project: Path) -> None:
        self.data = root / "data"
        self.data.mkdir()
        self.project = project
        self.log = root / "asked"

    @property
    def asked(self) -> list[tuple[str, str, str]]:
        if not self.log.exists():
            return []
        return [tuple(line.split("|")) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def one_put_back(self) -> list[tuple[str, str, str]]:
        return [("2.0.0", str(self.project), str(self.data))]

    def stage(self, artifact: Path, **more) -> None:
        (self.data / "apply-update.json").write_text(json.dumps({
            "artifact": str(artifact), "from_version": "2.0.0", "to_version": "1.0.0", **more,
        }), encoding="utf-8")

    def stage_downgrade(self) -> None:
        self.stage(self.artifact, put_back_logins=str(self.project))

    def ask_for_rollback(self, marker: str) -> None:
        self.keep_previous()
        (self.data / "apply-rollback").write_text(marker, encoding="utf-8")

    def _note(self, version_command: str) -> str:
        return (
            f'printf "%s|%s|%s\\n" "$({version_command})" "$project" "$OPENAVC_DATA_DIR" '
            f'>> "{_as_bash_path(self.log)}"\n'
        )


class _Linux(_Install):
    def __init__(self, root: Path, project: Path) -> None:
        super().__init__(root, project)
        self.app = root / "app"
        _build_fake_install(self.app, "2.0.0")
        (root / "release").mkdir()
        self.artifact = _build_update_tarball(root / "release", "1.0.0")
        program = self.app / "venv" / "bin" / "python3"
        program.write_text(
            "#!/bin/sh\n"
            'case "$*" in *--put-back-logins*) ;; *) exit 0 ;; esac\n'
            'for project; do :; done\n'
            '[ "$1 $2 $3" = "-m openavc.main --put-back-logins" ] || exit 9\n'
            + self._note("""sed -n "s/.*'\\(.*\\)'.*/\\1/p" openavc/version.py""")
            + 'exit "${PUT_BACK_EXIT:-0}"\n'
        )
        self.sync(works=True)

    def sync(self, *, works: bool) -> None:
        """The dependency sync, which decides whether an update is set aside."""
        pip = self.app / "venv" / "bin" / "pip"
        pip.write_text(f"#!/bin/sh\nexit {0 if works else 1}\n")
        pip.chmod(0o755)

    def keep_previous(self) -> None:
        _build_fake_install(Path(f"{self.app}.previous"), "1.0.0")

    def start(self):
        done = _run_helper(self.data, self.app)
        assert done.returncode == 0, done.stderr
        return done

    @property
    def version(self) -> str:
        return _read_version(self.app)


class _Mac(_Install):
    def __init__(self, root: Path, project: Path) -> None:
        super().__init__(root, project)
        self.app = root / "OpenAVC.app"
        _build_fake_bundle(self.app, "2.0.0")
        (root / "release").mkdir()
        self.artifact = _build_bundle_tarball(root / "release", "1.0.0")
        resources = self.app / "Contents" / "Resources"
        program = resources / "server" / "openavc-server"
        program.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "--put-back-logins" ]; then\n'
            'project="$2"\n'
            + self._note(f'cat "{resources}/bundle-version.txt"')
            + 'exit "${PUT_BACK_EXIT:-0}"\nfi\n'
            "echo started\n"
        )

    def sync(self, *, works: bool) -> None:
        """A folder beside the app that cannot be written over is what sets an
        update aside here: the staging folder's name taken by a file."""
        blocked = Path(f"{self.app}.previous")
        if works:
            if blocked.exists():
                blocked.chmod(0o755)
                (blocked / "held").chmod(0o755)
                shutil.rmtree(blocked)
            return
        (blocked / "held").mkdir(parents=True)
        (blocked / "held" / "file").write_text("x")
        (blocked / "held").chmod(0o555)

    def keep_previous(self) -> None:
        _build_fake_bundle(Path(f"{self.app}.previous"), "1.0.0")

    def start(self):
        done = _run_mac_wrapper(self.data, self.app)
        assert done.returncode == 0, done.stderr
        return done

    @property
    def version(self) -> str:
        return _read_bundle_version(self.app)


@pytest.fixture(params=[_Linux, _Mac], ids=["linux", "macos"])
def install(request, tmp_path):
    return request.param(tmp_path, tmp_path / "data" / PROJECT)


def test_a_downgrade_puts_them_back_before_the_swap(install):
    install.stage_downgrade()

    install.start()

    assert install.version == "1.0.0"
    assert install.asked == install.one_put_back()


def test_one_set_aside_puts_them_back_again_at_the_start_that_installs_it(install):
    """The newer version ran in between, and moved them out again."""
    install.stage_downgrade()
    install.sync(works=False)
    install.start()
    assert install.version == "2.0.0"
    assert _read_deferred(install.data)["put_back_logins"] == str(install.project)
    install.log.unlink()
    install.sync(works=True)

    install.start()

    assert install.version == "1.0.0"
    assert install.asked == install.one_put_back()


def test_an_update_to_a_later_release_asks_nothing(install):
    install.stage(install.artifact)

    install.start()

    assert install.version == "1.0.0"
    assert install.asked == []


def test_an_update_to_a_later_release_set_aside_says_nothing_of_them(install):
    install.stage(install.artifact)
    install.sync(works=False)

    install.start()

    assert "put_back_logins" not in _read_deferred(install.data)
    install.sync(works=True)


def test_a_rollback_puts_them_back_before_the_swap(install):
    install.ask_for_rollback(json.dumps({"put_back_logins": str(install.project)}))

    install.start()

    assert install.version == "1.0.0"
    assert install.asked == install.one_put_back()


def test_the_automatic_rollbacks_empty_marker_asks_nothing(install):
    """The start that wrote it put them back itself, and what it leaves is a
    version that does not start."""
    install.ask_for_rollback("")

    install.start()

    assert install.version == "1.0.0"
    assert install.asked == []


def test_a_put_back_that_fails_is_said_and_the_release_goes_in(install, monkeypatch):
    monkeypatch.setenv("PUT_BACK_EXIT", "1")
    install.stage_downgrade()

    done = install.start()

    assert install.version == "1.0.0"
    assert "logins could not be put back" in done.stdout


def test_a_rollback_with_nothing_to_go_back_to_puts_nothing_back(install):
    """The version that runs stays, so its logins stay where they are."""
    (install.data / "apply-rollback").write_text(json.dumps({"put_back_logins": str(install.project)}))

    install.start()

    assert install.version == "2.0.0"
    assert install.asked == []
