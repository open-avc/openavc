"""No test in the gate asserts that something finished under a number of seconds.

On a loaded runner such a bound measures the runner, not the code: Windows'
coarse clock and a slow disk once made a run of these the cause of most failed
test jobs, each re-run and patched alone. What such a test claims is said
another way: the branch that ended the wait (an error's type or wording, a
flag the stand-in sets when it is cancelled), a count (reads, sleeps asked
for, waits that ran out), an injected clock, or an alternative made so long
that the test cannot finish by it. A lower bound ("it waited at least this
long") cannot be tripped by a slow runner and is left alone. A test that is
really about speed belongs in tests/perf/, which the gate does not run.

This reads every test file the gate runs for an ``assert`` that compares an
elapsed time with ``<`` or ``<=`` against a number. One that must stay says
why on its own line, in a comment beginning ``# wall-clock bound:``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
# What the gate leaves out: the benchmarks, and the browser tests' own run.
NOT_THE_GATE = ("perf", "e2e")
MARK = "# wall-clock bound:"
CLOCKS = {"monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns", "time", "process_time"}
ELAPSED_NAME = re.compile(r"(^|_)(elapsed|took|duration|spent)($|_)")


def _gate_files() -> list[Path]:
    return sorted(
        path for path in TESTS.rglob("*.py")
        if path.relative_to(TESTS).parts[0] not in NOT_THE_GATE
    )


def _reads_a_clock(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, (ast.Attribute, ast.Name))
        and (node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id) in CLOCKS
    )


def _is_elapsed(node: ast.AST) -> bool:
    """A clock reading minus a start, or a name that holds one."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
        return _reads_a_clock(node.left)
    if isinstance(node, ast.Name):
        return bool(ELAPSED_NAME.search(node.id))
    if isinstance(node, ast.Attribute):
        return bool(ELAPSED_NAME.search(node.attr))
    return False


def _is_number(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
    if isinstance(node, ast.BinOp):
        return _is_number(node.left) and _is_number(node.right)
    return isinstance(node, ast.Name) and node.id.isupper()


def _bounds_from_above(left: ast.AST, op: ast.cmpop, right: ast.AST) -> bool:
    """``elapsed < N``, ``elapsed <= N``, ``N > elapsed`` or ``N >= elapsed``."""
    if isinstance(op, (ast.Lt, ast.LtE)):
        return _is_elapsed(left) and _is_number(right)
    if isinstance(op, (ast.Gt, ast.GtE)):
        return _is_number(left) and _is_elapsed(right)
    return False


def _comparisons(test: ast.AST):
    """Each (left, op, right) in ``test``, a chained comparison taken a pair at a time."""
    for node in ast.walk(test):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            yield from zip(sides, node.ops, sides[1:])


def _upper_bounds(test: ast.AST) -> bool:
    """True when ``test`` holds ``elapsed < N`` (or ``N > elapsed``)."""
    return any(_bounds_from_above(*comparison) for comparison in _comparisons(test))


def stopwatch_asserts(source: str) -> list[int]:
    """The lines of each upper wall-clock bound in ``source`` that does not
    say why it stays."""
    lines = source.splitlines()
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Assert) and _upper_bounds(node.test):
            if not any(MARK in line for line in _said_with(lines, node)):
                found.append(node.lineno)
    return sorted(found)


def _said_with(lines: list[str], node: ast.Assert) -> list[str]:
    """The assert's own lines and the comment lines straight above it."""
    above = []
    index = node.lineno - 2
    while index >= 0 and lines[index].lstrip().startswith("#"):
        above.append(lines[index])
        index -= 1
    return lines[node.lineno - 1:node.end_lineno] + above


def test_no_test_in_the_gate_asserts_an_upper_wall_clock_bound():
    found = [
        f"{path.relative_to(TESTS.parent)}:{line}"
        for path in _gate_files()
        for line in stopwatch_asserts(path.read_text(encoding="utf-8"))
    ]
    assert found == [], (
        "an assert bounds an elapsed time from above; say what it claims another way "
        f"(this module's docstring), or say why it stays with '{MARK}': {found}"
    )


def test_the_reader_finds_each_shape_of_a_stopwatch():
    caught = stopwatch_asserts(
        "import time\n"
        "def t(loop, started, elapsed, took):\n"
        "    assert time.monotonic() - started < 1.0\n"
        "    assert loop.time() - started <= 2\n"
        "    assert 0.35 <= elapsed <= 0.9, 'pacing'\n"
        "    assert took < LIMIT\n"
        "    assert 5 > time.perf_counter() - started\n"
        "    assert (\n"
        "        elapsed < 0.5\n"
        "    ), 'slow'\n"
    )
    assert caught == [3, 4, 5, 6, 7, 8]


def test_the_reader_leaves_alone_what_a_slow_runner_cannot_trip():
    assert stopwatch_asserts(
        "import time\n"
        "def t(loop, started, elapsed, count):\n"
        "    assert time.monotonic() - started >= 0.4\n"
        "    assert elapsed > 0.2\n"
        "    assert count < 3\n"
        "    while loop.time() - started < 0.3:\n"
        "        pass\n"
        "    assert elapsed < 30  # wall-clock bound: the device's own 30 s limit is the claim\n"
        "    # wall-clock bound: the timer under test is the loop's own,\n"
        "    # read over two lines\n"
        "    assert time.monotonic() - started < 9\n"
    ) == []


def test_a_reason_must_sit_straight_above_its_assert():
    assert stopwatch_asserts(
        "import time\n"
        "def t(started):\n"
        "    # wall-clock bound: said of something else\n"
        "    x = 1\n"
        "    assert time.monotonic() - started < 9\n"
    ) == [5]
