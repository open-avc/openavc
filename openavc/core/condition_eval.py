"""
THE comparison of a reading with what an author wrote.

Asked by every reader of a condition on the server: a macro's ``skip_if`` and
conditional steps, a trigger's guards, a panel press the server resolves
(``ui_events.resolve_press``), a select's value map, and both page reviews.
``match_key`` is also every driver value map's lookup (a reply's, a device
setting's and a command parameter's), asked by the driver runtime and the
simulator through ``drivers/compiled_protocol.map_entry``; this module stays
standard-library-only (and ``core.monitors``, ``drivers.truth_words`` and
``core.value_resolver``) for them, since the simulator and the driver
validator import it.
The rule, in the order it is applied:

- a reading that has not arrived (None) is never equal; what it does to
  not-equal is the reader's mode (``MODES``, below);
- a boolean on either side compares both as booleans
  (``drivers/truth_words``: the words that mean true and false, trimmed and
  apart from case, and a number by value, non-zero true);
- values of different types compare as numbers when both read as one
  (``core/monitors.py``'s ``as_number``: trimmed digits, a sign, a point, an
  exponent; never "1_000", "inf" or "nan", which compare as text);
- two words compare apart from case;
- an authored map is read in one order (``match_key``): the exact key, then
  one apart from case, then one the reading equals as a boolean or number;
- a condition's value that names a key (``$var.wanted``) is compared with
  what that key holds, one with no value being a reading that has not
  arrived (``read_value``, ``NOT_ARRIVED``; ``condition_keys`` are the keys a
  condition reads),
  over ``tests/fixtures/condition_reference_cases.json`` in every copy;
- a block of conditions (a control's or a driver action's ``visible_when``,
  a reply rule's ``only_when``) holds when every part present holds: its
  own key's comparison, each condition in ``all`` and at least one in
  ``any`` (``block_holds``; ``block_conditions`` are the conditions it
  reads, and ``block_parts`` its shape read once: what must each hold and
  what one of must, which both page reviews' proof that two stacked
  controls are never shown together reads), over the corpus's ``blocks``.

Copied twice in this repo, and nowhere else here: ``conditionEval.ts`` in
the Programmer (the trigger editor's "Evaluated now", the page reviews, a
driver action on the device page) and the panel's
``modules/compare.js``, both reading the words that mean true and false from
files generated from ``drivers/truth_words`` (``types.gen.ts``,
``truth_words.gen.js``). All three run
``tests/fixtures/condition_parity_cases.json`` in both modes
(``tests/test_condition_parity.py``, ``conditionEval.test.ts``,
``tests/test_panel_condition_parity.py``): a change here goes into both
copies and the corpus in the same commit. openavc-plugins' Stream Deck keeps
a third (``control_surfaces/streamdeck/conditions.py``: its key visibility
in the surface mode, its page and brightness rules deciding, and what a key
draws as a touch panel draws it: ``match_key`` for its named states,
``same_value`` for its two-state look and its toggle, ``value_words`` for a
live value), whose ``tests/test_validate_matches_platform.py`` runs both
corpora over it in both modes and ``tests/test_streamdeck_reads_as_the_panel.py``
the corpus's ``keys`` and equality cases over each of those readers, from a
platform checkout beside it, so a change here fails that repo's CI until the
deck's copy follows.

Also THE rule for what a macro or trigger condition is where it sits
(``PLACES``: a step's Skip If, a Conditional, a Wait Until, a trigger's guard,
a State Change trigger's own operator): the operator names and their aliases
(``OPERATORS``, ``OPERATOR_ALIASES``) and the trigger's own ``ANY_CHANGE``,
what an operator left out reads as, and what a condition lacks. A macro or
trigger condition is one key: it takes no ``all:`` or ``any:`` group, which a
control's visibility and a reply gate take (``condition_groups``). ``judge`` is
asked by every place that acts on one (``core/macro_steps.py``,
``core/trigger_engine.py``) and ``condition_issues`` by the validator
(``core/macro_validation.py``) for every one it checks. A condition ``judge``
cannot read raises ``UnreadableCondition`` (``UnknownOperator`` for its
operator, ``GroupedCondition`` for a group), and no place acts on one: THE rule
for a condition that cannot be read (``UnreadableCondition``'s docstring, which
names the reply gate's exception), which
``tests/test_condition_sites_pinned.py`` holds at each place. The Programmer's operator pickers, its trigger
summaries and ``conditionEval.ts`` read the operator lists and the places from
``conditionOperators.gen.ts``, rendered from here by ``core/condition_gen``
(run it after changing them), and read an operator where it sits as
``written_operator`` does, over ``tests/fixtures/written_operator_cases.json``.
"""

from __future__ import annotations

import math
import operator
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, NamedTuple

from openavc.core.monitors import as_number
from openavc.core.value_resolver import referenced_key
from openavc.drivers.truth_words import read_truth

#: A reader that acts (a macro, a trigger, a reply gate, an alert) makes no
#: decision on a reading that has not arrived: never equal, never not-equal,
#: so ``power != "on"`` fires no shutdown against a device that has not
#: polled. The default.
DECIDE = "decide"
#: A reader that shows or hides (the panel, the IDE's preview of it, the page
#: reviews) reads one as unequal to every value: a control shown while
#: ``power != "on"`` shows before the projector reports, and one shown while
#: ``power == "on"`` stays hidden.
SURFACE = "surface"
#: Whether a reading that has not arrived holds ``ne``, by mode. The two
#: modes differ there and nowhere else; an authored value that is None never
#: holds in either (``falsy`` is the operator for an unset value).
MODES: dict[str, bool] = {DECIDE: False, SURFACE: True}

#: The operators a condition may name, by their own names, in the order an
#: editor lists them. ``OPERATOR_ALIASES`` maps every other spelling the rule
#: takes onto one of them; anything else, a name in another case included, is
#: no operator.
OPERATORS: tuple[str, ...] = ("eq", "ne", "gt", "lt", "gte", "lte", "truthy", "falsy")

#: The operators that read no value: whether the reading holds one at all.
#: An editor asks for no value under them.
VALUELESS_OPERATORS: tuple[str, ...] = ("truthy", "falsy")

#: The other spellings of an operator, each mapped to its own name.
OPERATOR_ALIASES: dict[str, str] = {
    "equals": "eq",
    "not_equals": "ne",
    "==": "eq",
    "!=": "ne",
    ">": "gt",
    "<": "lt",
    ">=": "gte",
    "<=": "lte",
    "equal": "eq",
    "not_equal": "ne",
    "greater_than": "gt",
    "less_than": "lt",
    "greater_or_equal": "gte",
    "less_or_equal": "lte",
}


def _coerce_numeric(value: Any) -> float | int | None:
    """A value as a number to compare: ``as_number``'s reading, and a
    boolean as 1 or 0, so ``true < 2`` still orders the way it always has.
    Equality never reaches a boolean here: the boolean branch comes first."""
    if isinstance(value, bool):
        return int(value)
    return _finite_number(value)


def _finite_number(value: Any) -> float | None:
    """``as_number``'s reading, less a float inf or nan, which the panel's
    number reader refuses too: a device's nan is no number to compare."""
    number = as_number(value)
    return number if number is not None and math.isfinite(number) else None


def reads_as_on(value: Any) -> bool:
    """A config value read as an on/off switch.

    A bool, a word or a number says what it says (``drivers/truth_words``:
    "disabled", "00" and "0.0" are off); anything else counts by plain
    truthiness, so an unset field (None) or an empty one is off. The
    integrator's opt-in checkboxes a driver declares (a ``when:`` on a poll
    query or a push registration) read this.
    """
    as_bool = read_truth(value)
    return bool(value) if as_bool is None else as_bool


def canonical_operator(op: Any) -> str | None:
    """``op``'s own name (``OPERATORS``): itself, or the one its alias names.
    None for anything else, a name in another case and one that is not text
    included."""
    if not isinstance(op, str):
        return None
    canonical = OPERATOR_ALIASES.get(op, op)
    return canonical if canonical in OPERATORS else None


class UnreadableCondition(ValueError):
    """A condition no place can judge: what ``judge`` raises, as
    ``UnknownOperator`` or ``GroupedCondition``.

    No place acts on a condition it cannot read. A macro's Skip If,
    Conditional or Wait Until fails its step before the step acts, with
    ``macro.step_error``. A trigger whose guard or own operator cannot be
    read does not fire, on any of its paths (at the fire, after its delay,
    after a queue wait): it is skipped as ``invalid_condition``, which its
    last-run record keeps (``core/trigger_engine.py``). A control whose
    visibility names an operator nobody knows stays hidden on the panel
    (``web/panel/modules/visibility.js``), and the Builder's Validate names it.
    A reply rule's ``only_when:`` gate is the one place that reads one as
    holding: a malformed gate opens (``drivers/reply_gate.py``), so the
    device's replies are still read rather than going unread.
    """


class UnknownOperator(UnreadableCondition):
    """An operator nobody knows, or one its place does not take: what
    ``eval_operator`` and ``judge`` raise, with the operator as written in
    ``operator``."""

    def __init__(self, op: Any) -> None:
        super().__init__(
            f"Unknown condition operator: '{op}'. Valid operators: {', '.join(OPERATORS)}"
        )
        self.operator = op


def eval_operator(op: str, actual: Any, target: Any, mode: str = DECIDE) -> bool:
    """Whether ``actual op target`` holds, for a reader in ``mode`` (``MODES``).

    An alias reads as its own name (``canonical_operator``); any other
    operator raises ``UnknownOperator``. A ``target`` of ``NOT_ARRIVED`` (a
    value naming a key that holds nothing, ``read_value``) is a reading that
    has not arrived.
    """
    canonical = canonical_operator(op)
    if canonical is None:
        raise UnknownOperator(op)
    if target is NOT_ARRIVED:
        return _against_not_arrived(canonical, actual, mode)
    if canonical in ("eq", "ne"):
        return _equality(canonical, actual, target, mode)
    if canonical in _ORDERINGS:
        return _ordering(_ORDERINGS[canonical], actual, target)
    return bool(actual) == (canonical == "truthy")


_ORDERINGS: dict[str, Callable[[Any, Any], bool]] = {
    "gt": operator.gt, "lt": operator.lt, "gte": operator.ge, "lte": operator.le,
}


def _equality(op: str, actual: Any, target: Any, mode: str) -> bool:
    """``eq`` or ``ne``. An authored None compares with nothing (the falsy
    operator is the one for an unset value); a reading that has not arrived
    is never equal, and not-equal only to a reader that shows or hides."""
    if target is None:
        return False
    if actual is None:
        return op == "ne" and MODES[mode]
    return _same(actual, target) == (op == "eq")


def _ordering(compare: Callable[[Any, Any], bool], actual: Any, target: Any) -> bool:
    """An ordering: as numbers when both read as one, else two words as text."""
    if actual is None or target is None:
        return False
    a_num, t_num = _coerce_numeric(actual), _coerce_numeric(target)
    if a_num is not None and t_num is not None:
        return compare(a_num, t_num)
    return isinstance(actual, str) and isinstance(target, str) and compare(actual, target)


def _booleans_equal(actual: Any, target: Any) -> bool | None:
    """Equal as booleans, when one side is a boolean and both read as one; else None."""
    if not (isinstance(actual, bool) or isinstance(target, bool)):
        return None
    a_bool, t_bool = read_truth(actual), read_truth(target)
    return None if a_bool is None or t_bool is None else a_bool == t_bool


def _numbers_equal(actual: Any, target: Any) -> bool | None:
    """Equal as numbers, when the types differ and both read as one; else None."""
    if type(actual) is type(target):
        return None
    a_num, t_num = _coerce_numeric(actual), _coerce_numeric(target)
    return None if a_num is None or t_num is None else a_num == t_num


def _words_equal(actual: Any, target: Any) -> bool:
    """Words apart from case, so `power == "On"` matches a device reporting
    "on" (device casing varies by vendor); anything else as given. Distinct
    tokens stay distinct: "on" and "true" are not made equivalent here."""
    if isinstance(actual, str) and isinstance(target, str):
        return actual.casefold() == target.casefold()
    return bool(actual == target)


def _same(actual: Any, target: Any) -> bool:
    """Whether two values, neither of them None, are equal under the rule:
    as booleans, else as numbers, else as words."""
    for reading in (_booleans_equal, _numbers_equal):
        answer = reading(actual, target)
        if answer is not None:
            return answer
    return _words_equal(actual, target)


def same_value(actual: Any, target: Any) -> bool:
    """Whether a reading equals an authored value: ``eq`` under the rule,
    the same in both modes."""
    return eval_operator("eq", actual, target)


class _NotArrived:
    """The type of ``NOT_ARRIVED``: one value, which prints as its name."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "NOT_ARRIVED"


#: What a condition's value reads as when the key it names holds nothing
#: (``read_value``): a reading that has not arrived, on the authored side.
#: Never equal, never ordered, and not-equal only in the surface mode
#: (``MODES``), so ``power != $var.wanted`` makes no decision while
#: ``var.wanted`` is unset. An authored None is not this: it compares with
#: nothing in either mode.
NOT_ARRIVED: Any = _NotArrived()


def read_value(value: Any, read: Callable[[str], Any]) -> Any:
    """A condition's value as ``eval_operator`` compares it: as written, or
    for one that names a key (``value_resolver.referenced_key``:
    ``$var.wanted``) what ``read`` reads for that key, ``NOT_ARRIVED`` when
    that is nothing. A value is read once: text the key holds that starts with
    ``$`` is compared as that text. The panel's ``modules/compare.js`` and
    ``conditionEval.ts`` read one the same way (``readValue``), over
    ``tests/fixtures/condition_reference_cases.json``."""
    named = referenced_key(value)
    if named is None:
        return value
    target = read(named)
    return NOT_ARRIVED if target is None else target


def _against_not_arrived(canonical: str, actual: Any, mode: str) -> bool:
    """``actual canonical NOT_ARRIVED``: an operator that reads no value reads
    ``actual`` alone; otherwise only not-equal, and only in the surface mode."""
    if canonical in VALUELESS_OPERATORS:
        return bool(actual) == (canonical == "truthy")
    return canonical == "ne" and MODES[mode]


def condition_keys(condition: Mapping[str, Any]) -> list[str]:
    """The keys a condition reads: its own, and the one its value names
    (``referenced_key``). A change to either can change its answer, so a Wait
    Until wakes on both and a panel draws a ``visible_when`` again on both."""
    keys = [condition["key"]] if condition.get("key") else []
    named = referenced_key(condition.get("value"))
    if named and named not in keys:
        keys.append(named)
    return keys


# --- a block of conditions --------------------------------------------------------


def _group_conditions(group: Any) -> list[Mapping[str, Any]]:
    """The conditions in one group: the objects in it, when it is a list."""
    if not isinstance(group, list):
        return []
    return [item for item in group if isinstance(item, Mapping)]


def has_own_condition(block: Mapping[str, Any]) -> bool:
    """Whether a block with a group names a key of its own beside it, which
    is one of its parts: a key that is neither missing nor blank."""
    return block.get("key") not in (None, "")


class BlockParts(NamedTuple):
    """A condition block read into what its meaning asks of it."""

    #: The conditions that must each hold.
    every: list[Mapping[str, Any]]
    #: The conditions of which at least one must hold; empty when the block
    #: asks for none.
    some: list[Mapping[str, Any]]


def block_parts(block: Mapping[str, Any]) -> BlockParts:
    """A condition block as the two lists its meaning reads: THE reading of
    a block's shape, which ``block_holds`` and ``block_conditions`` ask, and
    the page reviews' proof that two stacked controls are never shown
    together (``ui/page_review``); ``conditionEval.ts``'s ``blockParts``
    copies it for the UI Builder's.

    A block with no group is one condition, the block itself, in ``every``.
    Else ``every`` holds its own key's condition when it names one
    (``has_own_condition``), then each condition in ``all``, and ``some``
    each condition in ``any``. A group counts when it is a list holding a
    condition; anything else in it is passed over, and a group with none
    asks nothing."""
    every = _group_conditions(block.get("all"))
    some = _group_conditions(block.get("any"))
    if not every and not some:
        return BlockParts([block], [])
    own = [block] if has_own_condition(block) else []
    return BlockParts(own + every, some)


def block_holds(
    block: Mapping[str, Any], holds: Callable[[Mapping[str, Any]], bool]
) -> bool:
    """Whether a condition block holds, ``holds`` judging each
    ``{key, operator, value}`` condition in it: THE meaning of a block (a
    control's or a driver action's ``visible_when``, a reply rule's
    ``only_when``), which the panel's ``modules/compare.js`` and the IDE's
    ``conditionEval.ts`` copy over the ``blocks`` of
    ``tests/fixtures/condition_parity_cases.json``.

    A block is one condition, or carries an ``all:`` group, an ``any:``
    group or both, with or without a key of its own beside them, and holds
    when every part present holds: the block's own key's comparison, each
    condition in ``all`` and at least one in ``any`` (``block_parts``). A
    block with no group is one condition, which ``holds`` decides, a key or
    none: what a malformed condition does is the reader's own."""
    every, some = block_parts(block)
    return all(holds(c) for c in every) and (not some or any(holds(c) for c in some))


def block_conditions(block: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every condition ``block_holds`` reads in a block, in the order it reads
    them: the block itself when it has no group; else its own key's
    condition when it names one, then each condition in ``all``, then each in
    ``any``. What a reader checks, and the keys whose change redraws it."""
    every, some = block_parts(block)
    return every + some


def value_words(value: Any) -> str:
    """A value as JavaScript spells it, so a map key reads the same on the
    panel: a boolean is "true", and a float is written as ``String()``
    writes a number (``_number_words``: 1.0 is "1", 0.00001 is "0.00001",
    1e21 is "1e+21")."""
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
    _sign, digit_tuple, exponent = Decimal(repr(abs(number))).as_tuple()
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


def match_key(keys: Iterable[Any], reading: Any) -> Any:
    """The key of an authored map (a look's states, a value map, an LED's
    colours, a select's or a list's values) that ``reading`` picks, or None.

    The exact key first (the reading's words, ``value_words``), then one
    apart from case, then one the reading equals as a boolean or number
    (``same_value``). Where several keys in one tier match, the first in code
    point order: the author's order cannot decide it, since JavaScript lists a
    map's number-like keys first. A reading that has not arrived picks none.
    """
    if reading is None:
        return None
    candidates = [key for key in keys if key is not None]
    words = value_words(reading)
    tiers = (
        lambda key: value_words(key) == words,
        lambda key: value_words(key).casefold() == words.casefold(),
        lambda key: same_value(reading, key),
    )
    for matches in tiers:
        found = sorted((key for key in candidates if matches(key)), key=value_words)
        if found:
            return found[0]
    return None


# --- a condition where it sits ----------------------------------------------------

#: A State Change trigger's own operator: every change to its key fires it.
ANY_CHANGE = "any"


def condition_groups(condition: Mapping[str, Any]) -> tuple[str, ...]:
    """The groups a condition carries, by name: each of ``all`` and ``any``
    that ``block_holds`` reads (a list holding a condition). A macro or trigger
    condition takes none (``judge``)."""
    return tuple(name for name in ("all", "any") if _group_conditions(condition.get(name)))


def groups_words(groups: Iterable[str]) -> str:
    """Groups as a sentence names them: "an 'any' group", "'all' and 'any'
    groups"."""
    quoted = [f"'{name}'" for name in groups]
    if len(quoted) == 1:
        return f"an {quoted[0]} group"
    return f"{', '.join(quoted[:-1])} and {quoted[-1]} groups"


class GroupedCondition(UnreadableCondition):
    """A macro or trigger condition with an ``all:`` or ``any:`` group, named in
    ``groups``: what ``judge`` raises for one, a key of its own beside it or
    none. Such a condition checks one key, operator and value, and following
    the key alone, or reading a condition with no key, would act on part of
    what it says."""

    def __init__(self, groups: Iterable[str]) -> None:
        self.groups = tuple(groups)
        super().__init__(
            f"This condition has {groups_words(self.groups)}, which a macro or trigger "
            "condition cannot check. Use one key, operator and value."
        )


#: The places a condition sits, each named the way ``judge`` and
#: ``condition_issues`` are asked for it (``PLACES``).
SKIP_IF = "skip_if"
CONDITIONAL = "conditional"
WAIT_UNTIL = "wait_until"
GUARD = "guard"
STATE_TRIGGER = "state_trigger"


@dataclass(frozen=True)
class Place:
    """What one place a condition sits takes, and what its validator says.

    ``takes_any_change``: the place takes ``ANY_CHANGE``, and reads an
    operator left out, blank or null as it (a trigger saved with no operator
    carries an explicit null). Everywhere else an operator left out reads as
    ``eq``, and a blank or null one is no operator.

    ``no_key`` is the validator's sentence for a condition with no key and
    ``key_field`` the field an editor names for it; ``bad_operator`` is its
    sentence for an operator the place does not take, written ``{op}``, and
    ``grouped`` for a condition with a group (``condition_groups``), written
    ``{groups}`` (``groups_words``). A State Change trigger's own condition is
    made from its fields and holds none.
    """

    no_key: str
    key_field: str
    bad_operator: str
    takes_any_change: bool = False
    grouped: str = ""


#: What a macro step's and a trigger's validator says of a condition's groups.
_STEP_GROUPED = "{groups}, which a macro step cannot check: use one key, operator and value"
_GUARD_GROUPED = "{groups}, which a trigger cannot check: use one key, operator and value"

PLACES: dict[str, Place] = {
    SKIP_IF: Place(
        "skip_if requires 'key'", "skip_if.key", "skip_if operator '{op}' is not valid",
        grouped="skip_if has " + _STEP_GROUPED,
    ),
    CONDITIONAL: Place(
        "conditional condition requires 'key'", "condition.key",
        "condition operator '{op}' is not valid", grouped="condition has " + _STEP_GROUPED,
    ),
    WAIT_UNTIL: Place(
        "wait_until condition requires 'key'", "condition.key",
        "wait_until condition operator '{op}' is not valid",
        grouped="wait_until condition has " + _STEP_GROUPED,
    ),
    GUARD: Place(
        "missing 'key'", "conditions.key", "operator '{op}' is not valid",
        grouped="condition has " + _GUARD_GROUPED,
    ),
    STATE_TRIGGER: Place(
        "state_change trigger requires 'state_key'", "state_key",
        "state_operator '{op}' is not valid. Use: " + ", ".join((ANY_CHANGE, *OPERATORS)),
        takes_any_change=True,
    ),
}


def state_condition(trigger: Mapping[str, Any], key: str | None = None) -> dict[str, Any]:
    """A State Change trigger's own condition, as ``judge`` and
    ``condition_issues`` read it at ``STATE_TRIGGER``: its ``state_operator``
    and ``state_value``, on ``key`` (the trigger's ``state_key`` when none is
    given)."""
    return {
        "key": trigger.get("state_key") if key is None else key,
        "operator": trigger.get("state_operator"),
        "value": trigger.get("state_value"),
    }


def written_operator(condition: Mapping[str, Any], where: str) -> Any:
    """The operator ``condition`` names at ``where`` (``PLACES``), as written:
    at a place that takes ``ANY_CHANGE``, one left out, blank or null reads as
    it; elsewhere one left out reads as ``eq``. Kept as written otherwise, so
    an alias stays itself and a word nobody knows stays that word.

    The Programmer's ``writtenOperator`` reads it the same way, over
    ``tests/fixtures/written_operator_cases.json``.
    """
    if PLACES[where].takes_any_change:
        return condition.get("operator") or ANY_CHANGE
    return condition.get("operator", "eq")


def _takes(place: Place, op: Any) -> bool:
    return canonical_operator(op) is not None or (place.takes_any_change and op == ANY_CHANGE)


def judge(condition: Mapping[str, Any], read: Callable[[str], Any], where: str) -> bool:
    """Whether ``condition`` holds at ``where`` (``PLACES``): THE judge every
    place that acts on a condition asks.

    ``read`` is what the condition's key reads there: a state key, or a field
    of the firing context (``value_resolver.read_operand``). A value that
    names a key (``$var.wanted``) is read through it too, so both sides follow
    the place's rule for the firing context (``read_value``). ``ANY_CHANGE``, at a
    place that takes it, holds without a read. A condition with a group raises
    ``GroupedCondition``, and an operator the place does not take
    ``UnknownOperator``: the one answer for a condition that cannot be judged,
    each an ``UnreadableCondition``.
    """
    groups = condition_groups(condition)
    if groups:
        raise GroupedCondition(groups)
    place = PLACES[where]
    op = written_operator(condition, where)
    if place.takes_any_change and op == ANY_CHANGE:
        return True
    return eval_operator(op, read(condition.get("key", "")), read_value(condition.get("value"), read))


class ConditionIssue(NamedTuple):
    """One thing that keeps a condition from being judged where it sits: the
    validator's sentence, and for a part left out, the field an editor names."""

    sentence: str
    missing: str | None = None


def condition_issues(condition: Mapping[str, Any], where: str) -> list[ConditionIssue]:
    """What ``condition`` lacks at ``where`` (``PLACES``): no group, then a key,
    then an operator the place takes. Empty for a condition ``judge`` reads."""
    place = PLACES[where]
    issues: list[ConditionIssue] = []
    groups = condition_groups(condition)
    if groups:
        issues.append(ConditionIssue(place.grouped.format(groups=groups_words(groups))))
    if not condition.get("key"):
        issues.append(ConditionIssue(place.no_key, place.key_field))
    op = written_operator(condition, where)
    if not _takes(place, op):
        issues.append(ConditionIssue(place.bad_operator.format(op=op)))
    return issues
