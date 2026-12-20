"""Test files that must never run at the same moment share one xdist group.

Under ``--dist loadgroup`` a group runs on one worker, one test after another,
so two files in one group can never overlap. The pairs here were found
overlapping in the failures they caused.
"""

from __future__ import annotations

import os
import subprocess
import sys
from types import ModuleType

from tests import test_ssh_real_client, test_windows_firewall_live
from tests.conftest import xdist_group_for


def test_the_real_ssh_client_never_connects_while_the_firewall_is_being_changed():
    assert xdist_group_for(test_ssh_real_client) == xdist_group_for(test_windows_firewall_live)


def test_a_file_names_its_own_group_unless_it_spreads():
    plain = ModuleType("tests.test_plain")
    spread = ModuleType("tests.test_spread")
    spread.XDIST_SPREAD = True

    assert xdist_group_for(plain) == "tests.test_plain"
    assert xdist_group_for(spread) is None


# A run of three files that each record the worker every test of theirs ran on, marked into
# groups by file as this suite's hook marks them (tests/conftest.py). Each test writes a file of
# its own: workers appending to one shared file overwrite each other on Windows, where an append
# is a seek to the end and then a write.
_INNER_CONFTEST = """
import pytest

@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    for item in items:
        item.add_marker(pytest.mark.xdist_group(item.module.__name__))
"""

_INNER_TEST = """
import os, time, pytest

@pytest.mark.parametrize("n", range(4))
def test_it(n):
    time.sleep(0.05)
    record = os.path.join(os.path.dirname(__file__), "workers", f"{__name__}-{n}.txt")
    with open(record, "w") as fh:
        fh.write(f"{__name__} {os.environ['PYTEST_XDIST_WORKER']}")
"""


def test_a_loadgroup_run_keeps_each_file_on_one_worker(tmp_path):
    # The installed pytest and pytest-xdist together: pytest 9.2 with xdist 3.8 marked no
    # group, and every file's tests were spread across workers again. How xdist marks a group
    # is its own (3.9 stopped adding it to the test's id), so the run itself is checked.
    (tmp_path / "conftest.py").write_text(_INNER_CONFTEST, encoding="utf-8")
    (tmp_path / "workers").mkdir()
    for name in ("test_one", "test_two", "test_three"):
        (tmp_path / f"{name}.py").write_text(_INNER_TEST, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    # Its own temp folder, and stopped well inside this test's own time limit (pyproject's
    # --timeout), which on Windows ends the worker this test runs on rather than the test.
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "3", "--dist", "loadgroup", "-q", "-p", "no:cacheprovider",
         "--basetemp", str(tmp_path / "inner-tmp"), "--rootdir", str(tmp_path), str(tmp_path)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=90,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    records = sorted((tmp_path / "workers").iterdir())
    assert len(records) == 12, [r.name for r in records]
    workers: dict[str, set[str]] = {}
    for record in records:
        module, worker = record.read_text(encoding="utf-8").split()
        workers.setdefault(module, set()).add(worker)
    assert sorted(workers) == ["test_one", "test_three", "test_two"]
    assert all(len(seen) == 1 for seen in workers.values()), workers
