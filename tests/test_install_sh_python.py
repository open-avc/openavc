"""install.sh on a Linux whose own Python is too old (Ubuntu 22.04).

The script adds the deadsnakes repository for Python 3.12. Adding it prints
the repository's whole description, about thirty lines, into the middle of
the install's own messages; that is kept out, and shown only when adding the
repository fails, beside the reason the install stops.

The real install.sh functions run with stand-in package tools on PATH, so
nothing on the machine running these is installed or changed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from tests import gates
from tests.test_install_sh_reinstall import _sourceable, _write

_BASH = shutil.which("bash") if sys.platform != "win32" else None
pytestmark = gates.skipif_missing(gates.BASH, None if _BASH else "bash not available")

DESCRIPTION = "This PPA contains more recent Python versions packaged for Ubuntu."
REFUSAL = "ERROR: ppa 'deadsnakes/ppa' not found (use --login if private)"


def _install_python(tmp_path: Path, *, ppa_works: bool) -> subprocess.CompletedProcess:
    stubs = tmp_path / "bin"
    _write(stubs / "apt-get", "#!/bin/sh\nexit 0\n", 0o755)
    _write(stubs / "apt-cache", "#!/bin/sh\necho 'Version: 3.10.12-1~22.04'\n", 0o755)
    ppa = (
        f"#!/bin/sh\necho 'Repository: deb https://ppa.launchpadcontent.net/deadsnakes/ppa/ubuntu/ jammy main'\n"
        f"echo '{DESCRIPTION}'\nexit 0\n"
        if ppa_works else f'#!/bin/sh\necho "{REFUSAL}"\nexit 1\n'
    )
    _write(stubs / "add-apt-repository", ppa, 0o755)
    script = f"""
        set -euo pipefail
        source "{_sourceable(tmp_path)}"
        PKG_MANAGER=apt
        find_python() {{ return 0; }}
        install_python
        echo "install_python finished"
    """
    return subprocess.run(
        [_BASH, "-c", script], capture_output=True, text=True, timeout=30,
        env={"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(tmp_path)},
    )


def test_the_repository_s_description_stays_out_of_the_install(tmp_path):
    run = _install_python(tmp_path, ppa_works=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "install_python finished" in run.stdout
    assert "Adding deadsnakes PPA" in run.stdout
    assert DESCRIPTION not in run.stdout + run.stderr


def test_a_repository_that_cannot_be_added_says_why_and_stops(tmp_path):
    run = _install_python(tmp_path, ppa_works=False)
    assert run.returncode == 1
    output = run.stdout + run.stderr
    assert REFUSAL in output
    assert "Could not add the deadsnakes PPA" in output
    assert "install_python finished" not in output

