"""
OpenAVC Cloud: what an alert rule says, read the one way the alert monitor
reads it (``cloud/alert_monitor.py``).

A rule comes from the cloud or is compiled from the project's monitors. These
read its shape: the keys a condition rule watches and sweeps, the keys and the
timeout an absence rule watches, how long a hold waits, and why a rule cannot
be judged at all, which sets it aside with a line in the log. Pure functions:
what a reading does to a rule is ``core/monitors.alert_answer``'s.
"""

from __future__ import annotations

from fnmatch import fnmatch
from typing import Any

from openavc.core.monitors import ALERT_OPERATORS, alert_operator, as_number
from openavc.utils.regex_safety import regex_safety_error


def matches_key_prefix(key: str, key_prefix: str) -> bool:
    """Match a state key against an absence rule's ``key_prefix``.

    Treat a glob (containing ``*``, ``?`` or ``[``) as fnmatch; otherwise treat
    it as a literal prefix (startswith). A bare ``fnmatch`` matched the portal
    default ``"device."`` against nothing, so every absence rule using the
    default silently never fired.
    """
    if any(c in key_prefix for c in "*?["):
        return fnmatch(key, key_prefix)
    return key.startswith(key_prefix)


def prefix_of(rule: dict[str, Any]) -> str:
    """The keys an absence rule watches: its ``key_prefix``, "device." when it names none."""
    key_prefix = absence_condition(rule).get("key_prefix") or "device."
    return key_prefix if isinstance(key_prefix, str) else "device."


def absence_condition(rule: dict[str, Any]) -> dict[str, Any]:
    """An absence rule's condition, or nothing for one that holds none."""
    condition = rule.get("condition")
    return condition if isinstance(condition, dict) else {}


def timeout_of(rule: dict[str, Any]) -> float | None:
    """An absence rule's ``threshold_seconds`` through ``as_number`` ("60" is
    60), 120 when it names none, None when it is no number ("1_000", "inf")."""
    return as_number(absence_condition(rule).get("threshold_seconds", 120))


def duration_of(rule: dict[str, Any]) -> float:
    """How long a rule's condition must hold before it fires. 0 = at once."""
    try:
        return max(0.0, float(rule.get("condition", {}).get("duration_seconds") or 0))
    except (TypeError, ValueError, AttributeError):
        return 0.0


#: The rule types judged by their condition against one reading
#: (``core/monitors.alert_answer``); an absence rule is judged by time.
CONDITION_RULES = ("threshold", "pattern")


def condition_problem(rule_id: str, rule: dict[str, Any]) -> str | None:
    """Why a rule cannot be evaluated, or None: an absence rule's timeout that
    is no number; a threshold or pattern rule's operator outside the monitor
    rule's table, which could never fire, or a ``matches`` pattern that is no
    regex or is prone to catastrophic backtracking, which the monitor rule
    would run with ``re.search`` on every state change."""
    if rule.get("rule_type") == "absence":
        if timeout_of(rule) is None:
            return f"its timeout {absence_condition(rule).get('threshold_seconds')!r} is no number of seconds"
        return None
    if rule.get("rule_type") not in CONDITION_RULES:
        return None
    operator_ = alert_operator(rule)
    if operator_ not in ALERT_OPERATORS:
        return f"{operator_!r} is no operator an alert rule may hold ({', '.join(ALERT_OPERATORS)})"
    if operator_ != "matches":
        return None
    return regex_safety_error(f"alert rule {rule_id}", str(rule["condition"].get("value", "")))


def swept_key(rule: dict[str, Any]) -> str | None:
    """The key pattern an enabled threshold or pattern rule watches, swept
    against the state as it stands; None for any other rule."""
    if not rule.get("enabled", True) or rule.get("rule_type", "") not in CONDITION_RULES:
        return None
    pattern = rule.get("condition", {}).get("key", "")
    return pattern if isinstance(pattern, str) and pattern else None


# The cloud stores alert messages in a String(2000) column. An over-length
# message (e.g. a device reporting a long string state into a matched key)
# makes PostgreSQL reject the insert (error 22001) and silently drops the
# alert — it passes on SQLite but fails in production. Clip before sending.
_MAX_MESSAGE_LEN = 2000


def clip_message(message: str) -> str:
    """Truncate an alert message to the cloud's column limit."""
    if len(message) <= _MAX_MESSAGE_LEN:
        return message
    return message[: _MAX_MESSAGE_LEN - 1] + "…"
