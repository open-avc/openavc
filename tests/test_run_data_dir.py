"""A test run leaves no data folder behind in the system's temp folder."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.run_data_dir import PREFIX, VARIABLE

REPO = Path(__file__).resolve().parent.parent

#: What a run does with its folder: the suite's own setup, then a log file
#: open in it and a file Windows will not delete as it stands.
A_RUN = """
import logging, os, stat, sys
from pathlib import Path
import tests.conftest
folder = Path(os.environ["OPENAVC_DATA_DIR"])
logging.getLogger().addHandler(logging.FileHandler(folder / "openavc.log"))
logging.getLogger().warning("open when the run ends")
kept = folder / "logo.png"
kept.write_bytes(b"PNG")
os.chmod(kept, stat.S_IREAD)
print(folder)
"""


def _run(temp: Path, **extra: str) -> Path:
    """``A_RUN`` in a process whose temp folder is ``temp``: the data folder it used."""
    env = {key: value for key, value in os.environ.items() if key != VARIABLE}
    env.update({name: str(temp) for name in ("TMP", "TEMP", "TMPDIR")}, **extra)
    done = subprocess.run(
        [sys.executable, "-c", A_RUN], cwd=REPO, env=env, capture_output=True, text=True, timeout=90,
    )
    assert done.returncode == 0, done.stderr
    assert "could not be removed" not in done.stderr
    return Path(done.stdout.strip().splitlines()[-1])


def test_the_folder_a_run_makes_goes_with_it(tmp_path):
    used = _run(tmp_path)

    assert used.parent == tmp_path and used.name.startswith(PREFIX)
    assert list(tmp_path.glob(f"{PREFIX}*")) == []


def test_a_run_given_a_folder_makes_none_and_leaves_it(tmp_path):
    given = tmp_path / "mine"
    given.mkdir()

    used = _run(tmp_path, **{VARIABLE: str(given)})

    assert used == given and (given / "logo.png").is_file()
    assert list(tmp_path.glob(f"{PREFIX}*")) == []
