"""
Shared regex-safety validation.

Rejects invalid or catastrophic-backtracking (ReDoS) patterns before they run
against attacker-influenced input on a synchronous path. Two callers share this
check:

    - the driver loader, where ``responses[]`` and ``auth:`` patterns are
      matched against raw pre-auth device bytes, and
    - the cloud alert monitor, where the ``matches`` operator runs a
      cloud-pushed pattern on every state change, inline on the event loop.

A ReDoS pattern in either place blocks its thread/loop, so both validate
patterns up front with the same detector. Structural detection is the primary
check; an empirical probe is a secondary backstop for shapes the structural
rules don't model.

Python's ``re`` holds the interpreter for the whole of one search, so no thread
or timer can cut a probe off part way. The probe is judged by the clock
instead, on inputs that grow one character at a time, and stops at the first
input whose search takes longer than the budget. Backtracking grows with the
input, so the search that crosses the budget runs a few times the budget at
most, and the check never waits out a full-length runaway search.
"""

from __future__ import annotations

import re
import time
from typing import Any

# A group close followed by a quantifier (`)+`, `)*`, `)?`, `){`). Used only to
# decide whether to run the (secondary) empirical probe — the structural
# detectors below are the primary, reliable check.
_REDOS_RISK_RE = re.compile(r"\)[*+?{]")

# Nested quantifier where a single quantified atom (a char, escape, or class)
# sits inside a quantified group: (.+)+, (\d+)*, ([a-z]+)+. These are the
# textbook exponential-backtracking shapes. The atom restriction avoids
# flagging benign repeats like (In\d+)+ whose literal prefix disambiguates.
_NESTED_QUANT_RE = re.compile(r"\((?:\\.|\[[^\]]*\]|[^()\[\]\\*+?])[*+]\)[*+]")

# A flat alternation group immediately followed by + or *. Captures the
# alternation body so we can check for the overlap that makes (a|a)+ and
# (foo|foobar)* blow up — duplicate or prefix-overlapping branches.
_ALT_QUANT_RE = re.compile(r"\(([^()]*\|[^()]*)\)[*+]")

# Short non-matching inputs for the secondary empirical probe, each built at a
# given length. A safe regex finishes these instantly; some backtracking shapes
# the structural checks don't model take longer with every character added.
_PROBE_SHAPES = (
    lambda n: "a" * n,
    lambda n: "x" * (n - 1) + "!",
    lambda n: ("0123456789" * 7)[:n],
    lambda n: ("\t \n" * 22)[:n],
)
# Long enough that a pattern whose search grows slowly with the input still
# crosses the budget on a fast computer; the probe stops at the first input
# that does, so the longer lengths cost a safe pattern only microseconds.
_PROBE_LENGTHS = range(4, 65)
# The longest one probe search may take, and the most the whole probe may take.
_PROBE_BUDGET_S = 0.1
_PROBE_TOTAL_S = 1.0


def redos_structural_reason(pattern: str) -> str | None:
    """Detect the catastrophic-backtracking shapes by structure (reliable)."""
    if _NESTED_QUANT_RE.search(pattern):
        return "has a nested quantifier"
    for m in _ALT_QUANT_RE.finditer(pattern):
        alts = m.group(1).split("|")
        if len(set(alts)) != len(alts):
            return "has duplicate alternatives under a quantifier"
        for a in alts:
            for b in alts:
                if a and a != b and b.startswith(a):
                    return "has overlapping alternatives under a quantifier"
    return None


def runaway_on_probe(compiled: "re.Pattern[str]", clock=time.monotonic) -> bool:
    """True when a search on the probe inputs runs past the budget by the clock.

    Every shape grows together, one character at a time, so whichever shape
    makes the pattern backtrack crosses the budget at its shortest length, and
    the probe stops there. A pattern slow at every length is stopped by the
    total.
    """
    spent = 0.0
    for length in _PROBE_LENGTHS:
        for shape in _PROBE_SHAPES:
            started = clock()
            compiled.search(shape(length))
            took = clock() - started
            spent += took
            if took > _PROBE_BUDGET_S or spent > _PROBE_TOTAL_S:
                return True
    return False


def _probe_reason(pattern: str, compiled: "re.Pattern[str]") -> str | None:
    """Why the empirical probe refuses ``pattern``, or None. Only a pattern
    with a quantified group is probed."""
    if not _REDOS_RISK_RE.search(pattern):
        return None
    if runaway_on_probe(compiled):
        return "shows runaway backtracking on a short input"
    return None


def regex_safety_error(label: str, pattern: Any) -> str | None:
    """Compile ``pattern`` and check it for catastrophic backtracking.

    Returns an error string (prefixed with ``label``) when the pattern is
    invalid or shows exponential blow-up; ``None`` when it looks safe.
    Structural detection is the primary check; the empirical probe is a
    secondary backstop for shapes the structural rules don't model.
    """
    if not isinstance(pattern, str):
        return f"{label}: pattern must be a string, got {type(pattern).__name__}"
    try:
        compiled = re.compile(pattern)
    except re.error as e:
        return f"{label}: invalid regex '{pattern}': {e}"

    reason = redos_structural_reason(pattern) or _probe_reason(pattern, compiled)

    if reason:
        return (
            f"{label}: regex '{pattern}' {reason}; this can cause catastrophic "
            f"backtracking against hostile input"
        )
    return None
