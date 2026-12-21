"""The regex safety check refuses a runaway pattern the structural rules miss.

Python's ``re`` holds the interpreter for the whole of one search, so a probe
cannot be cut off part way: it is judged by the clock, on inputs that grow a
character at a time, and stops at the first one that takes too long. These
tests use real patterns that backtrack exponentially, never a stand-in that
sleeps (a sleep lets other threads run; a real search does not).
"""

import re
import time

import pytest

from openavc.utils.regex_safety import (
    redos_structural_reason,
    regex_safety_error,
    runaway_on_probe,
)

# Each repeats a group of two quantified atoms, which the structural rules do
# not model; each takes about a second on its probe's full-length input.
_MISSED_BY_STRUCTURE = [
    pytest.param(r"(a+a+)+b", id="letters"),
    pytest.param(r"(x+x+)+y", id="letters-then-mark"),
]


@pytest.mark.parametrize("pattern", _MISSED_BY_STRUCTURE)
def test_a_runaway_pattern_the_structural_rules_miss_is_refused(pattern):
    assert redos_structural_reason(pattern) is None, "the probe must be what catches it"

    started = time.monotonic()
    error = regex_safety_error("liveness.expect", pattern)
    took = time.monotonic() - started

    assert error is not None
    assert "runaway backtracking" in error
    # Inputs grow one character at a time, so the search that crosses the
    # budget runs a few times the budget at most, never the full-length search.
    assert took < 2.0, f"the check held the caller for {took:.2f}s"


@pytest.mark.parametrize("pattern", [r"PWR=(\d)+", r"(In\d+)+", r"^(\w+,)*\w+$", r"(ab|cd)+e"])
def test_a_quantified_group_that_finishes_quickly_passes(pattern):
    assert regex_safety_error("liveness.expect", pattern) is None


def test_the_probe_judges_a_real_search_by_the_clock():
    assert runaway_on_probe(re.compile(r"(a+a+)+b")) is True
    assert runaway_on_probe(re.compile(r"PWR=(\d)")) is False
