"""
THE monitor rule: what a monitored reading is, and whether one is all right.

A room's project says which readings matter in *this* room -- lamp hours, a DSP
temperature, whether the amp is faulted, whether the room is occupied -- and
what "normal" is for each. That declaration drives three surfaces: the local
Dashboard, the cloud health card, and an alert. Decision 6 of the monitor plan
is that all three read ONE declaration, because a red tile with no alert firing
(or an alert firing over a calm tile) is worse than either alone.

So the judgement lives here, once, as a pure function of (monitor, value), and
everything that needs it asks. The Programmer IDE's mirror is
``monitorHelpers.ts``, pinned to this module case-for-case by
``tests/test_monitor_parity.py`` and its vitest twin over the shared corpus in
``tests/fixtures/monitor_parity_cases.json`` -- the same arrangement that holds
``page_review`` and ``reviewPage`` together, and for the same reason: a person
reading a tile and an alert arriving on a phone must not disagree.

Every alert rule is judged here too, a monitor's compiled one and one written
in the cloud portal alike (``alert_answer``): the operators a rule may hold
(``ALERT_OPERATORS``), how a reading compares with its value, and what opens
and closes the alert. A reading the rule cannot judge -- none, or no number
under a limit -- raises nothing and closes what is open, so an alert compiled
from a monitor is open exactly while its tile reads ABNORMAL. Equality is the
comparison rule's (``core/condition_eval``), which imports this module, so
the caller hands its ``eval_operator`` in.

Two things this module deliberately does NOT do:

* **It never invents a judgement.** A monitor with no limits declared is
  ``UNSET`` -- informational, drawn neutral, never green. Green is a claim, and
  a green tile on a reading nobody defined as healthy is a claim its author did
  not make.
* **It never renders ``true`` / ``false``.** A boolean reads "Occupied" /
  "Vacant", or failing that "Yes" / "No". The raw value is a fact about the
  wire, not a word for a person.

Pure stdlib, so the agent, the API and a test can all import it without pulling
in the engine.
"""

from __future__ import annotations

import decimal
import math
import operator
import re
from collections.abc import Callable
from typing import Any

#: Nothing was declared about this reading, so nothing is claimed about it.
UNSET = "unset"
#: The key has never reported. Draws "--", never 0 -- no value is not zero.
NO_VALUE = "no_value"
#: Inside the declared normal.
NORMAL = "normal"
#: Outside it.
ABNORMAL = "abnormal"

#: What a bare boolean reads as when the author wrote no words for it. Never
#: "true"/"false" -- see the module docstring.
_BOOLEAN_WORDS = {"true": "Yes", "false": "No"}


def value_words(value: Any) -> str:
    """A value as JavaScript spells it, so a map key reads the same on the
    panel and in the Programmer: a boolean is "true", and a float is written
    as ``String()`` writes a number (``_number_words``: 1.0 is "1", 0.00001 is
    "0.00001", 1e21 is "1e+21"). A number variable holds 1.0, which the
    Programmer's tile reads as the number 1, so this module's tile and alert
    read a value through it (``_norm``, ``monitor_reading``); so does
    ``core/condition_eval``, which reads every authored map's key through it
    and imports it from here, below them both."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return _number_words(value)
    return str(value)


def _number_words(number: float) -> str:
    """``String(number)`` in JavaScript: the shortest digits that read back
    as the number (``repr`` finds the same ones), written with a point from
    1e-7 up to 1e21 and with an exponent outside that. A float that is no
    finite number keeps Python's "inf", "-inf" and "nan": no JSON carries one
    to the panel, and a driver's value map names one that way."""
    if not math.isfinite(number):
        return str(number)
    if number == 0:
        return "0"
    _sign, digit_tuple, exponent = decimal.Decimal(repr(abs(number))).as_tuple()
    whole = "".join(map(str, digit_tuple))
    digits = whole.rstrip("0")
    point = len(whole) + int(exponent)  # the number is 0.<digits> x 10**point
    sign = "-" if number < 0 else ""
    if len(digits) <= point <= 21:
        return sign + digits + "0" * (point - len(digits))
    if 0 < point <= 21:
        return sign + digits[:point] + "." + digits[point:]
    if -6 < point <= 0:
        return sign + "0." + "0" * -point + digits
    power = point - 1
    mantissa = digits if len(digits) == 1 else digits[0] + "." + digits[1:]
    return f"{sign}{mantissa}e{'+' if power >= 0 else '-'}{abs(power)}"


def _norm(value: Any) -> str:
    """A value as the string both sides of a comparison agree on.

    Booleans are the whole reason this exists. The live value off a driver is a
    Python ``True``; the project spells the same thing ``"true"`` because a
    ``states`` map is keyed by JSON strings. Lowercasing anything that spells a
    boolean makes those the same value from either direction, and leaves every
    other enum comparison case-sensitive -- which it must be, since ``"Mic"``
    and ``"mic"`` are different inputs on plenty of frames. A number is spelled
    as the Programmer spells it (``value_words``), so 1.0 is the state "1".
    """
    text = value_words(value)
    lowered = text.lower()
    return lowered if lowered in ("true", "false") else text


def value_among(value: Any, values: Any) -> bool:
    """Whether a reading is one of ``values``: a monitor's normal set, as its
    tile reads it (``monitor_status``) and as the alert compiled from it does
    (``not_in``, ``cloud/alert_monitor.py``), so the two cannot disagree.
    A single value stands for a set of one."""
    options = values if isinstance(values, (list, tuple, set)) else [values]
    return _norm(value) in {_norm(option) for option in options}


#: What counts as a number when a range is compared against a reading.
#: Deliberately narrower than ``float()``: a state value is a flat primitive off
#: a wire, and ``float()`` also accepts ``"inf"``, ``"nan"`` and (unlike the
#: IDE's mirror) rejects things JavaScript's ``Number()`` takes. Pinning both
#: sides to one spelling of "is this a number" is what keeps the two from
#: disagreeing about a reading neither of them should be judging. Each digit
#: has one place it can match, so text a device sent that is no number fails
#: in time in proportion to its length (tests/test_number_reader_is_linear.py).
_NUMERIC_RE = re.compile(r"^[+-]?(\d+(?:\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


def as_number(value: Any) -> float | None:
    """The reading as a number, or ``None`` when a range cannot address it.

    A boolean is not a number here. ``float(True)`` is ``1.0`` in Python, so
    without this a range declared on a numeric key would quietly start judging
    an unrelated boolean as "0, which is below your minimum".
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and _NUMERIC_RE.match(value.strip()):
        return float(value.strip())
    return None


def normal_bounds(monitor: dict[str, Any]) -> tuple[float | None, float | None]:
    """The declared range, as the two numbers this rule can actually compare.

    **A bound that is not a number is not a limit.** ``normal_max: "warm"``
    states nothing this system can evaluate, so nothing is claimed about the
    reading and it stays informational -- the same answer ``monitor_status``
    already gives to the mirror-image case one function down, where a range is
    declared and the *reading* turns out not to be a number. Judging one and
    raising on the other would have been two rules for one situation.

    This is not theoretical tidiness. Before it, ``has_limits`` accepted any
    non-``None`` bound and the comparison then called ``float()`` on it, so a
    room declaring a word raised ``ValueError`` out of the shared rule. No door
    we ship can author that -- the project loader types both bounds as
    ``float | None`` -- but the cloud reads this list off the wire as raw JSON
    with no model behind it, and the copy of the rule that runs there samples
    history *inside the heartbeat's transaction*. So the reading nobody could
    judge took the whole room offline. It is the same lesson as a list naming
    one key twice: the door that wrote this did not have to be one of ours.

    A boolean is not a bound either, for the reason ``as_number`` gives.
    """
    return as_number(monitor.get("normal_min")), as_number(monitor.get("normal_max"))


def normal_values(monitor: dict[str, Any]) -> list[str]:
    """The values this monitor calls normal, normalised, in declared order.

    Empty means no value-level limit was declared. A ``states`` entry carrying
    only a ``label`` is vocabulary, not a limit -- it says what a value is
    CALLED, not whether it is all right.
    """
    states = monitor.get("states")
    if not isinstance(states, dict):
        return []
    return [
        _norm(value)
        for value, entry in states.items()
        if isinstance(entry, dict) and entry.get("normal") is True
    ]


def has_limits(monitor: dict[str, Any]) -> bool:
    """Whether anybody said what normal looks like for this reading.

    "Said something" is not enough -- it has to be something this rule can
    evaluate, so a bound that is not a number does not count (``normal_bounds``).
    """
    low, high = normal_bounds(monitor)
    if low is not None or high is not None:
        return True
    return bool(normal_values(monitor))


def monitor_status(monitor: dict[str, Any], value: Any) -> str:
    """Is this reading all right: one of the four constants above.

    ``value`` is the live state value, or ``None`` for a key that has never
    reported. ``None`` is the absence of a reading rather than a fourth type,
    so it is ``NO_VALUE`` even on a monitor with limits -- "the projector has
    not told us" is a different sentence from "the projector is wrong", and a
    key that stops reporting entirely is what an absence rule is for.
    """
    if not has_limits(monitor):
        return UNSET
    if value is None:
        return NO_VALUE

    allowed = normal_values(monitor)
    if allowed:
        return NORMAL if value_among(value, allowed) else ABNORMAL

    low, high = normal_bounds(monitor)
    number = as_number(value)
    if number is None:
        # A range was declared and the reading is not a number. Saying ABNORMAL
        # would be a judgement about a value the limits cannot address; the
        # honest answer is that nothing here applies to it.
        return UNSET
    if low is not None and number < low:
        return ABNORMAL
    if high is not None and number > high:
        return ABNORMAL
    return NORMAL


def monitor_word(monitor: dict[str, Any], value: Any) -> str | None:
    """The word for this value, or ``None`` when the value speaks for itself.

    Returns the author's word first, then the built-in Yes/No for a bare
    boolean. A number returns ``None`` -- 412 is already the right thing to
    show, and the unit rides beside it rather than inside it.
    """
    if value is None:
        return None
    key = _norm(value)
    states = monitor.get("states")
    if isinstance(states, dict):
        for candidate, entry in states.items():
            if _norm(candidate) == key and isinstance(entry, dict) and entry.get("label"):
                return str(entry["label"])
    if isinstance(value, bool):
        return _BOOLEAN_WORDS[key]
    return None


#: The clamp on a declared decimal place count, copied from the panel's
#: ``_displayDecimals`` rather than re-decided: ``toFixed`` throws a RangeError
#: outside 0..100, and a stray project value must never take a tile down. The
#: two must agree, because one author sets ``display_decimals`` on a Label and
#: on the monitor of the same reading and is entitled to the same answer.
_MAX_DECIMALS = 20

#: Above this, ``toFixed`` gives up on positional notation and returns
#: exponential ("1e+21"). Nothing a room reports goes near it, but pinning the
#: hand-off point is what stops the two sides printing different strings for
#: the same absurd value: past it, both print the number as it reads.
_TOFIXED_EXPONENTIAL_AT = 1e21


def display_decimals(monitor: dict[str, Any]) -> int | None:
    """How many decimals this reading is shown to, or ``None`` for as-reported.

    Unset is not zero. A reading nobody rounded prints exactly as it arrived --
    which is what every monitor did before this field existed, and what the
    parity corpus pins so no existing tile shifts under an author who never
    asked for anything.
    """
    raw = monitor.get("display_decimals")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        n = int(float(raw))
    except (TypeError, ValueError):
        return None
    return max(0, min(_MAX_DECIMALS, n))


def _to_fixed(num: float, decimals: int) -> str:
    """``num`` at ``decimals`` places, spelled exactly as JavaScript spells it.

    This is deliberately NOT ``f"{num:.{decimals}f}"``. Python's format rounds
    halves to even and ``Number.prototype.toFixed`` rounds them away from zero,
    so the two disagree on values a fader reaches constantly: 2.5 at 0 places is
    "2" one side and "3" the other, and -6.5 is "-6" against "-7". The IDE tile
    is rendered by the mirror and the cloud health card by the vendored copy of
    this module, so a divergence here is two screens showing one reading two
    ways -- the exact failure this module exists to prevent.

    ``Decimal(float)`` is the *exact* binary value, so 2.675 still rounds to
    "2.67" the way both languages do; only genuine ties are decided here.
    """
    if abs(num) >= _TOFIXED_EXPONENTIAL_AT:
        return str(num)
    with decimal.localcontext() as ctx:
        # Well clear of a 20-place render of a large reading; the default 28
        # would raise on one rather than print it.
        ctx.prec = 60
        ctx.rounding = decimal.ROUND_HALF_UP
        return format(decimal.Decimal(num), f".{decimals}f")


def monitor_reading(monitor: dict[str, Any], value: Any) -> str:
    """Value plus unit, as a tile shows it.

    "--" when nothing has reported: no value is not zero, and a key that has
    never spoken must not be drawn as one that answered 0.

    A number is rounded to the declared ``display_decimals``. Only a number:
    the author's word for a value and any text the device reports are shown
    exactly as they are, the same rule the panel's Label follows, because
    rounding is a statement about a quantity and nothing else is one.
    """
    if value is None:
        return "—"
    word = monitor_word(monitor, value)
    if word:
        return word
    shown = value_words(value)
    decimals = display_decimals(monitor)
    if decimals is not None:
        num = as_number(value)
        if num is not None:
            shown = _to_fixed(num, decimals)
    unit = str(monitor.get("unit") or "").strip()
    return f"{shown} {unit}" if unit else shown


def display_fields(monitor: dict[str, Any]) -> dict[str, Any]:
    """The part of a declaration that decides how a value READS, on its own.

    ``monitor_reading`` asks a monitor three things -- its words, its unit and
    its decimals -- and nothing else. Handing those three to something that
    renders a value (the alert does) keeps the limits, the key and the duration
    out of a place that has no business with them, while still guaranteeing the
    same string the tile shows.
    """
    return {
        "unit": monitor.get("unit") or "",
        "display_decimals": monitor.get("display_decimals"),
        "states": monitor.get("states") or {},
    }


def monitor_label(monitor: dict[str, Any]) -> str:
    """What to call this reading. Falls back to the key so a tile is never blank."""
    label = monitor.get("label")
    if isinstance(label, str) and label.strip():
        return label
    return str(monitor.get("key") or "")


# --- Keeping the list honest --------------------------------------------------
#
# A monitor whose key can never report again is a tile that reads "--" forever
# and an alert that can never fire. Every door that deletes the thing being
# watched takes its monitors with it, and each namespace is spelled out once,
# here, rather than three times at three delete sites.


def _monitor_key(monitor: Any) -> str:
    """The key off a monitor, whether it is a model or a plain dict."""
    key = monitor.get("key") if isinstance(monitor, dict) else getattr(monitor, "key", "")
    return key if isinstance(key, str) else ""


def drop_monitors_for_device(monitors: list[Any], device_id: str) -> list[Any]:
    """Monitors left after a device goes, its child entities included."""
    prefix = f"device.{device_id}."
    return [m for m in monitors if not _monitor_key(m).startswith(prefix)]


def drop_monitors_for_variable(monitors: list[Any], variable_id: str) -> list[Any]:
    """Monitors left after a variable goes."""
    key = f"var.{variable_id}"
    return [m for m in monitors if _monitor_key(m) != key]


# --- Compiling to alert rules -------------------------------------------------

#: Rule ids for project-declared monitors are namespaced so they cannot collide
#: with the cloud's UUIDs, and must contain no ``:`` -- the alert monitor's
#: bookkeeping key is ``rule:<id>:<state key>`` and splits on it.
_RULE_PREFIX = "monitor."

#: Every project-declared limit fires at the same severity. The authoring form
#: is deliberately one toggle, a "normal is..." widget and a duration;
#: a severity picker there would be a fourth control earning its place by
#: nothing, and the fleet-wide portal rules are where graded severity belongs.
_SEVERITY = "warning"


def rule_id_for(key: str) -> str:
    """The alert rule id a monitor on ``key`` compiles to."""
    return _RULE_PREFIX + key


def is_monitor_rule(rule_id: Any) -> bool:
    """Whether an alert rule id came from a project monitor rather than the cloud."""
    return isinstance(rule_id, str) and rule_id.startswith(_RULE_PREFIX)


def compile_alert_rules(monitors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Project monitors, as rules the existing AlertMonitor already evaluates.

    This is the whole of decision 6's mechanism: nothing new evaluates a limit.
    A monitor becomes an ordinary rule dict in the shape the cloud already
    pushes, so notification routes, acknowledgement, alert history and the
    alerts list all work exactly as they do for a portal-authored rule -- and
    the tile and the alert cannot drift, because both are reading the same
    declaration.

    ``Alert.alert_rule_id`` is nullable on the cloud and "Ask for help" already
    fires with ``rule_id="help"``, so there is no cloud row behind any of these.

    A value-level limit compiles to a ``pattern`` rule (``not_in`` the normal
    set), which is what carries the duration. A range compiles to up to two
    ``threshold`` rules, one per end, because a threshold rule holds one
    operator and one value.
    """
    rules: list[dict[str, Any]] = []
    for monitor in monitors:
        key = monitor.get("key")
        if not isinstance(key, str) or not key:
            continue
        if not has_limits(monitor):
            continue
        name = monitor_label(monitor)
        duration = _duration_seconds(monitor)
        base = {
            "id": rule_id_for(key),
            "name": name,
            "enabled": True,
            "severity": _SEVERITY,
            "category": "device" if key.startswith("device.") else "system",
            # What the reading READS as, carried so the alert can say the same
            # thing the tile says. One declaration stands behind all three
            # surfaces, and an alert quoting 0.08000000566244125 beside a tile
            # reading "0.08 A" breaks that just as surely as a wrong verdict
            # would. Only a rule compiled from a project monitor has this; a
            # rule pushed from the portal has no declaration behind it and is
            # rendered exactly as it always was.
            "display": display_fields(monitor),
        }
        allowed = normal_values(monitor)
        if allowed:
            rules.append({
                **base,
                "rule_type": "pattern",
                "condition": {
                    "key": key,
                    "operator": "not_in",
                    "value": allowed,
                    "duration_seconds": duration,
                },
            })
            continue

        # The bounds as numbers, so a rule is never compiled around a word. A
        # threshold rule carrying "warm" as its value would arm on every reading
        # and fire on none, which is an alert that exists and cannot go off --
        # worse than the tile that is now honestly neutral beside it.
        low, high = normal_bounds(monitor)
        if low is not None:
            rules.append({
                **base,
                "id": base["id"] + ".below",
                "rule_type": "threshold",
                "condition": {
                    "key": key,
                    "operator": "<",
                    "value": low,
                    "duration_seconds": duration,
                },
            })
        if high is not None:
            rules.append({
                **base,
                "id": base["id"] + ".above",
                "rule_type": "threshold",
                "condition": {
                    "key": key,
                    "operator": ">",
                    "value": high,
                    "duration_seconds": duration,
                },
            })
    return rules


def _duration_seconds(monitor: dict[str, Any]) -> float:
    """How long a reading must be wrong before anyone is told. 0 = immediately."""
    try:
        return max(0.0, float(monitor.get("duration_seconds") or 0))
    except (TypeError, ValueError):
        return 0.0


# --- Judging an alert rule ----------------------------------------------------
#
# THE rule for what an alert rule's condition says of one reading: which
# operators a rule may hold, how a reading compares with its value, and what
# opens and closes the alert. The agent's alert monitor
# (``cloud/alert_monitor.py``) asks it for every threshold and pattern rule, a
# portal rule and a compiled monitor alike, so a monitor's alert is open
# exactly while its tile reads ABNORMAL.

#: An alert rule's equality operators, each named as the comparison rule
#: (``core/condition_eval``) names it. That module imports this one, so the
#: caller hands its ``eval_operator`` in (``Equality``).
_EQUALITY = {"=": "eq", "==": "eq", "!=": "ne"}

#: The orderings, which compare two numbers as ``as_number`` reads them, as
#: the tile's range does: "inf" and "1_000" are no number to either.
_ORDERINGS: dict[str, Callable[[float, float], bool]] = {
    ">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le,
}

#: The searches of a reading's text.
_TEXT: dict[str, Callable[[str, str], bool]] = {
    "contains": lambda text, part: part in text,
    "not_contains": lambda text, part: part not in text,
    "matches": lambda text, pattern: re.search(pattern, text) is not None,
}

#: The two operators whose value is a list: a compiled monitor's normal set,
#: read as its tile reads it (``value_among``). True for ``in``.
_SETS = {"in": True, "not_in": False}

#: THE operators an alert rule may hold. Any other is no operator: a rule
#: holding one judges nothing, and the alert monitor sets it aside.
ALERT_OPERATORS: tuple[str, ...] = (*_EQUALITY, *_ORDERINGS, *_TEXT, *_SETS)

#: What a rule that names no operator compares with, by its type.
_DEFAULT_OPERATOR = {"threshold": ">", "pattern": "="}

#: Where a threshold's alert closes when it carries a ``resolve_value``: back
#: at that value or past it, the other way from where it fired.
_RESOLVED_AT = {">": "<=", ">=": "<=", "<": ">=", "<=": ">="}

#: ``condition_eval.eval_operator``: ``(name, reading, value)``, the name one
#: of ``_EQUALITY``'s.
Equality = Callable[[str, Any, Any], bool]

#: The reading holds the rule's condition: the alert is raised, after its
#: hold when it has one, and an open one stays open.
RAISE = "raise"
#: The reading is back, or the rule cannot judge it: an open alert closes and
#: an armed hold starts again.
CLEAR = "clear"
#: Inside a threshold's resolve band: nothing is raised, an armed hold starts
#: again, and an open alert stays open.
KEEP = "keep"


def alert_operator(rule: dict[str, Any]) -> Any:
    """The operator a threshold or pattern rule compares with: its own, or
    its type's when it names none. One outside ``ALERT_OPERATORS`` is
    returned as written, for the caller to name."""
    written = _condition_of(rule).get("operator")
    return written if written is not None else _DEFAULT_OPERATOR.get(str(rule.get("rule_type")))


def condition_holds(value: Any, operator_: Any, threshold: Any, equal: Equality) -> bool | None:
    """Whether ``value operator_ threshold`` holds: True, False, or None when
    the rule cannot judge the reading.

    It cannot judge a reading that has not arrived, a rule that holds no
    value, a boolean under an ordering or a search (a boolean is no number
    and no text), a reading or a value that is no number under an ordering,
    a pattern that is no regex, or an operator outside ``ALERT_OPERATORS``.
    """
    if value is None or threshold is None:
        return None
    family = _FAMILIES[operator_] if operator_ in ALERT_OPERATORS else None
    return None if family is None else family(value, operator_, threshold, equal)


def _equality(value: Any, operator_: str, threshold: Any, equal: Equality) -> bool | None:
    """``=``, ``==`` and ``!=``: the comparison rule's equality."""
    return equal(_EQUALITY[operator_], value, threshold)


def _membership(value: Any, operator_: str, threshold: Any, _equal: Equality) -> bool | None:
    """``in`` and ``not_in``: one of the set, as the tile reads it."""
    return value_among(value, threshold) == _SETS[operator_]


def _ordering(value: Any, operator_: str, threshold: Any, _equal: Equality) -> bool | None:
    """An ordering of two numbers; a boolean is none (``as_number``)."""
    number, limit = as_number(value), as_number(threshold)
    if number is None or limit is None:
        return None
    return _ORDERINGS[operator_](number, limit)


def _search(value: Any, operator_: str, threshold: Any, _equal: Equality) -> bool | None:
    """A search of the reading's text, which a boolean is not."""
    if isinstance(value, bool) or isinstance(threshold, bool):
        return None
    try:
        return _TEXT[operator_](str(value), str(threshold))
    except re.error:
        return None


#: How each operator in ``ALERT_OPERATORS`` judges a reading.
_FAMILIES: dict[str, Callable[[Any, str, Any, Equality], bool | None]] = {
    **dict.fromkeys(_EQUALITY, _equality),
    **dict.fromkeys(_SETS, _membership),
    **dict.fromkeys(_ORDERINGS, _ordering),
    **dict.fromkeys(_TEXT, _search),
}


def alert_answer(rule: dict[str, Any], value: Any, equal: Equality) -> str:
    """What one reading does to a threshold or pattern rule's alert: RAISE,
    CLEAR or KEEP.

    **A reading the rule cannot judge closes the alert:** an alert is open
    exactly while its reading is wrong, as a monitor's tile is red exactly
    while it reads ABNORMAL. An
    empty reading is common and is not wrong: a device's ``offline_reason``
    empties when it reconnects, and every reading of a device empties while
    it is deleted or set up again, so an alert that waited for a reading
    there would stay open with nothing left that could close it.

    A threshold rule's ``resolve_value`` holds its alert open until the
    reading is back at it or past it (fire above 90, close at 85 or below);
    without one an alert closes where the rule stops holding, which for a
    range is inclusive at the bound, where the tile turns green.
    """
    holds = condition_holds(value, alert_operator(rule), _condition_of(rule).get("value"), equal)
    if holds:
        return RAISE
    if holds is None:
        return CLEAR
    return _short_of_resolve(rule, value, equal)


def _condition_of(rule: dict[str, Any]) -> dict[str, Any]:
    """A rule's condition, or nothing for one that holds none."""
    condition = rule.get("condition")
    return condition if isinstance(condition, dict) else {}


def _short_of_resolve(rule: dict[str, Any], value: Any, equal: Equality) -> str:
    """KEEP while a threshold's reading, which no longer holds its condition,
    is not yet back at its ``resolve_value``; CLEAR otherwise, a rule with
    none, or with one that is no number, included."""
    operator_ = alert_operator(rule)
    if rule.get("rule_type") != "threshold" or operator_ not in _RESOLVED_AT:
        return CLEAR
    back = condition_holds(value, _RESOLVED_AT[operator_], _condition_of(rule).get("resolve_value"), equal)
    return KEEP if back is False else CLEAR
