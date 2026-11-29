"""The list of what each install type lays down outside its code tree
(installer/host-files/manifest) and every version of each the project shipped
(installer/host-files/shipped), which an update's keep rule reads
(installer/apply-lib.sh, refresh_host_files; tests/test_host_files_refresh.py
runs it).

A release whose own file is missing from the shipped list would read that file
as the integrator's at the next update and keep it, so the list holds each
source's version now; the earlier ones are read from the release tags by
scripts/host_files_history.py, checked here where the tags are fetched.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from openavc.updater.platform import DeploymentType

REPO_ROOT = Path(__file__).resolve().parents[1]
HOST_FILES = REPO_ROOT / "installer" / "host-files"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
import host_files_history  # noqa: E402

# The install type the Raspberry Pi image is, by its marker: a linux_package
# install with files of its own.
PI_IMAGE = "pi_image"


def _lines() -> list[list[str]]:
    return [
        line.split() for line in (HOST_FILES / "manifest").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]


def _shipped() -> set[tuple[str, str]]:
    return {
        tuple(line.split(" ", 1))
        for line in (HOST_FILES / "shipped").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    }


def test_every_line_has_its_seven_fields() -> None:
    for fields in _lines():
        assert len(fields) == 7, f"manifest line {' '.join(fields)} does not have seven fields"
        set_name, mode, owner, when, after, _source, path = fields
        assert re.fullmatch(r"[0-7]{3,4}", mode), fields
        assert re.fullmatch(r"[a-z_][a-z0-9_-]*:[a-z_][a-z0-9_-]*", owner), fields
        assert when in ("always", "present"), fields
        assert after in ("-", "unit", "enable") or re.fullmatch(r"udev:[a-z_][a-z0-9_-]*", after), fields
        assert path.startswith("/"), fields


def test_each_list_is_an_install_type() -> None:
    known = {member.value for member in DeploymentType} | {PI_IMAGE}
    unknown = {fields[0] for fields in _lines()} - known
    assert not unknown, f"manifest lists {unknown}, which is no deployment type in updater/platform.py"


def test_each_path_is_listed_once_per_install_type() -> None:
    seen = [(fields[0], fields[6]) for fields in _lines()]
    assert len(seen) == len(set(seen))


def test_every_source_is_in_the_tree() -> None:
    for fields in _lines():
        source = REPO_ROOT / host_files_history.source_path(fields[0], fields[5])
        assert source.is_file(), f"{fields[5]} ({fields[0]}) is not at {source}"


def test_every_pi_file_is_listed() -> None:
    listed = {fields[5] for fields in _lines() if fields[0] == PI_IMAGE}
    present = {f"pi/{path.name}" for path in (HOST_FILES / "pi").iterdir()}
    assert present == listed, f"in installer/host-files/pi but not the manifest: {present - listed}"


def test_each_sources_version_now_is_on_the_shipped_list() -> None:
    """Edited a source? Run python scripts/host_files_history.py."""
    shipped = _shipped()
    for fields in _lines():
        data = (REPO_ROOT / host_files_history.source_path(fields[0], fields[5])).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        assert (digest, fields[6]) in shipped, (
            f"this version of {fields[5]} is not on installer/host-files/shipped, so the next "
            f"update would read it as a file the integrator changed: run "
            f"python scripts/host_files_history.py"
        )


def test_the_shipped_list_holds_every_released_version() -> None:
    tags = subprocess.run(
        ["git", "tag", "-l", "v*"], cwd=REPO_ROOT, capture_output=True, text=True,
    ).stdout.split()
    if not tags:
        pytest.skip("no release tags in this checkout (a shallow clone); git fetch --tags")
    done = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "host_files_history.py"), "--check"],
        cwd=REPO_ROOT, capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def _unit_runs_as_root(text: str) -> bool:
    return not re.search(r"^User=", text, re.MULTILINE)


def test_every_script_a_root_unit_runs_is_roots() -> None:
    """A script root runs at boot, owned by the account the desktop session
    runs as, is that account's way to root."""
    lines = _lines()
    owners = {(fields[0], fields[6]): fields[2] for fields in lines}
    for fields in lines:
        if not fields[6].endswith(".service"):
            continue
        text = (REPO_ROOT / host_files_history.source_path(fields[0], fields[5])).read_text(encoding="utf-8")
        if not _unit_runs_as_root(text):
            continue
        for program in re.findall(r"^Exec\w*=[-+@!:]*(\S+)", text, re.MULTILINE):
            owner = owners.get((fields[0], program))
            if owner is not None:
                assert owner.startswith("root:"), f"{fields[6]} runs {program} as root, owned by {owner}"


def test_the_pi_image_lays_its_files_down_through_the_library() -> None:
    stage = REPO_ROOT / "installer" / "pi-image" / "stage-openavc"
    configure = (stage / "02-configure" / "00-run-chroot.sh").read_text(encoding="utf-8")
    assert "echo pi_image > \"$HOST_FILES_DIR/set\"" in configure
    assert re.search(r"refresh_host_files pi_image \S+ \S+ install", configure)
    run = (stage / "01-install-openavc" / "00-run.sh").read_text(encoding="utf-8")
    for fields in _lines():
        if fields[0] == PI_IMAGE:
            assert fields[6] not in run, f"00-run.sh still installs {fields[6]} itself"
            assert f"cat > {fields[6]}" not in configure, f"00-run-chroot.sh still writes {fields[6]} itself"
