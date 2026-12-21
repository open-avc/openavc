"""The regex safety check refuses a runaway pattern the structural rules miss.

Python's ``re`` holds the interpreter for the whole of one search, so a probe
cannot be cut off part way: it is judged by the clock, on inputs that grow a
character at a time, and stops at the first one that takes too long. The
refusals are shown with real patterns that backtrack exponentially, never a
stand-in that sleeps (a sleep lets other threads run; a real search does not).
Where the probe stops is shown with a clock the test advances itself.
"""

import re

import pytest

from openavc.utils.regex_safety import (
    redos_structural_reason,
    regex_safety_error,
    runaway_on_probe,
)

# Each repeats a group of two quantified atoms, which the structural rules do
# not model; the last two grow slowly, crossing the budget only on inputs
# longer than thirty characters.
_MISSED_BY_STRUCTURE = [
    pytest.param(r"(a+a+)+b", id="letters"),
    pytest.param(r"(x+x+)+y", id="letters-then-mark"),
    pytest.param(r"(\d+\d)+;", id="digits"),
    pytest.param(r"(\s+\s)+x", id="whitespace"),
]


@pytest.mark.parametrize("pattern", _MISSED_BY_STRUCTURE)
def test_a_runaway_pattern_the_structural_rules_miss_is_refused(pattern):
    assert redos_structural_reason(pattern) is None, "the probe must be what catches it"

    error = regex_safety_error("liveness.expect", pattern)

    assert error is not None
    assert "runaway backtracking" in error


@pytest.mark.parametrize("pattern", [r"PWR=(\d)+", r"(In\d+)+", r"^(\w+,)*\w+$", r"(ab|cd)+e"])
def test_a_quantified_group_that_finishes_quickly_passes(pattern):
    assert regex_safety_error("liveness.expect", pattern) is None


class _Doubling:
    """A search whose cost doubles with every character, timed on a clock the
    test owns: 1 ms at 10 characters, past the 0.1 s budget at 17."""

    def __init__(self):
        self.now = 0.0
        self.lengths: list[int] = []

    def clock(self) -> float:
        return self.now

    def search(self, text: str) -> None:
        self.lengths.append(len(text))
        self.now += 0.001 * 2 ** (len(text) - 10)


def test_the_probe_stops_at_the_first_input_past_the_budget():
    search = _Doubling()

    assert runaway_on_probe(search, clock=search.clock) is True
    # Every shape is tried at each length before the next, so the probe ends on
    # the first shape at 17 characters, and never searches a longer input.
    assert max(search.lengths) == 17
    assert search.lengths[-1] == 17
    assert search.lengths.count(17) == 1


def test_a_safe_pattern_is_searched_at_every_length():
    assert runaway_on_probe(re.compile(r"PWR=(\d)")) is False
