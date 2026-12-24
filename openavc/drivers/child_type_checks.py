"""A driver's child types, checked when it loads, and what refers to them.

Two jobs, both read against the same declaration: one ``child_entity_types``
entry's own checks (``child_type_errors``), and the references a command's
``child_id`` parameters make into those types (``child_param_reference_errors``,
asked by both kinds of driver; a Python driver reaches it through
``python_info``), whose bounds are judged against the type's ``id_format``.
``undeclared_child_type_reason`` is the one wording of a reference that does
not resolve, which the runtime's dispatch gate (``core/command_gates.py``)
shows too.

A child type is checked in this order: its name, that its declaration is a
mapping, its ``id_format``, its ``state_variables`` (each variable's fields
from ``state_variable_checks``, as the driver's own are), then its
``instances:`` roster. ``validate_driver_definition`` asks ``child_type_errors``
about each type and tags what comes back with the type's place.

The name becomes a state-key segment, ``device.<id>.<child_type>.<local_id>.
<prop>``, and feeds ``subscribe_children``' ``device.<id>.<child_type>.*``
pattern, so a dot would corrupt the key and a glob character (``* ? [``) the
fnmatch dispatch that routes a child's state changes.

A roster declares exactly one source (``spec.INSTANCE_SOURCES``) and each has
one function in ``_SOURCE_CHECKS``, so a new way to say which children exist is
a function and a row here, and the message naming the sources follows the
table; ``count_from_state``, the device-reported count a roster follows once
connected, goes with ``count_from`` only (``roster_source.FOLLOWED_SOURCE``).
Beside a source that fixes the roster it is refused at the author's doors and
a notice at load (``followed_count_issues``, which the definition walk adds
to its author's-door refusals), so a driver that loaded with one still loads,
and no reader follows it (``roster_source.roster_source``). That is this check
only: the roster is also read by ``child_ids.declared_child_ids``,
``declared_roster.py``, which registers it, the poll-length warning in
``avcdriver_semantic`` and the query entries' ``each_child`` check, and outside
the contract by the Driver Builder and the simulator, and a new source reaches
each of them. ``child_entities.py`` keeps the registry a type's name keys.

Purity contract, as for ``avcdriver_semantic``: standard library and the
sibling contract modules only. The module is vendored with the rest of the
driver contract (openavc-drivers' catalog CI, openavc-sdk).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterator

from openavc.drivers.child_ids import coerce_child_local_id
from openavc.drivers.roster_source import FOLLOWED_SOURCE
from openavc.drivers.declared_names import (
    UNEVALUATED_KEY,
    config_field_names,
    declared_id_kind,
)
from openavc.drivers.spec import CHILD_ID_TYPES, INSTANCE_SOURCES
from openavc.drivers.state_variable_checks import CHILD_VARIABLE, state_variable_errors
from openavc.drivers.usable_number import is_number_value

# The characters that make a pattern a glob: core/pattern_index.GLOB_CHARS,
# written out because this module imports nothing outside the driver contract.
_GLOB_CHARACTERS = "*?["


class RosterNames:
    """What a roster may name, read once from the definition.

    A ``count_from`` or ``ids_from`` names a config field (``config_derived``
    keys resolve into config at runtime, so they count). A
    ``count_from_state`` names a state variable, judged against the
    ``state_variables`` block as written, not the walk's mapping-only view of
    it: a block that is not a mapping is named on its own, earlier.
    """

    def __init__(self, driver_def: dict[str, Any]) -> None:
        self.config_fields = config_field_names(driver_def)
        self.state_variables = driver_def.get("state_variables") or {}


def child_type_errors(child_type: Any, type_def: Any, names: RosterNames) -> list[str]:
    """What is wrong with one child type, in the order it is reported.

    A name that is not text, or a declaration that is not a mapping, ends the
    type's checks there.
    """
    if not isinstance(child_type, str) or not child_type:
        return [f"child_entity_types: type name {child_type!r} must be a non-empty string"]
    errors = _name_errors(child_type)
    where = f"child_entity_types.{child_type}"
    if not isinstance(type_def, dict):
        return errors + [f"{where}: must be a mapping"]
    errors += _id_format_errors(where, type_def.get("id_format"))
    errors += _child_variable_errors(where, type_def.get("state_variables"))
    errors += _instances_errors(where, child_type, type_def, names)
    return errors


def followed_count_errors(child_type: Any, type_def: Any) -> list[str]:
    """``count_from_state`` beside the one source that fixes the roster
    instead of ``count_from``. A block naming no source, or several, is told
    to declare one (``_source_errors``), and that is said first."""
    instances = type_def.get("instances") if isinstance(type_def, dict) else None
    if not isinstance(instances, dict) or instances.get("count_from_state") is None:
        return []
    sources = [key for key in INSTANCE_SOURCES if key in instances]
    if len(sources) != 1 or sources[0] == FOLLOWED_SOURCE:
        return []
    return [
        f"child_entity_types.{child_type}.instances: count_from_state beside {sources[0]}: "
        f"ids, ids_from and count fix the roster; use count_from with count_from_state"
    ]


def child_type_issues(
    driver_def: dict[str, Any], child_types: dict[str, Any],
) -> Iterator[tuple[str, str]]:
    """``child_type_errors`` for each child type, with its place, its roster
    read against what ``driver_def`` declares; one type's after another's."""
    names = RosterNames(driver_def)
    for child_type, type_def in child_types.items():
        for message in child_type_errors(child_type, type_def, names):
            yield f"child_entity_types.{child_type}", message


def followed_count_issues(child_types: dict[str, Any]) -> list[tuple[str, str]]:
    """``followed_count_errors`` for each child type, with its place."""
    return [
        (f"child_entity_types.{child_type}", message)
        for child_type, type_def in child_types.items()
        for message in followed_count_errors(child_type, type_def)
    ]


def _name_errors(child_type: str) -> list[str]:
    errors: list[str] = []
    if "." in child_type:
        errors.append(
            f"child_entity_types: type name '{child_type}' must not contain dots "
            f"(used as state key separator)"
        )
    bad = [c for c in _GLOB_CHARACTERS if c in child_type]
    if bad:
        errors.append(
            f"child_entity_types: type name '{child_type}' must not contain "
            f"glob metacharacters ({', '.join(bad)}); they break state-change dispatch"
        )
    return errors


# --- id_format -----------------------------------------------------------
# Checked at load so a malformed declaration says so here, not at connect (a
# bad id_format used to surface as a confusing device-offline).


def _id_format_errors(where: str, id_format: Any) -> list[str]:
    if id_format is None:
        return []
    if not isinstance(id_format, dict):
        return [f"{where}.id_format: must be a mapping"]
    where = f"{where}.id_format"
    return (
        _id_kind_errors(where, id_format)
        + _id_bound_errors(where, id_format)
        + _pad_width_errors(where, id_format)
    )


def _id_kind_errors(where: str, id_format: dict[str, Any]) -> list[str]:
    id_type = id_format.get("type", "integer")
    if id_type in CHILD_ID_TYPES:
        return []
    return [f"{where}: unknown type '{id_type}' (expected 'integer' or 'string')"]


def _id_bound_errors(where: str, id_format: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    mn, mx = id_format.get("min"), id_format.get("max")
    for label, val in (("min", mn), ("max", mx)):
        if val is not None and not _is_integer(val):
            errors.append(f"{where}: {label} must be an integer (got {val!r})")
    # A boolean bound is named above and still compared here, as an int.
    if _all_ints(mn, mx) and mn > mx:
        errors.append(f"{where}: min ({mn}) is greater than max ({mx})")
    return errors


def _pad_width_errors(where: str, id_format: dict[str, Any]) -> list[str]:
    # 0 means "don't pad": it is the runtime's own default (the id is drawn
    # bare when pad_width is falsy), the field registry's minimum, and what the
    # Driver Builder seeds a new child type with. Only a negative width is
    # meaningless.
    pad = id_format.get("pad_width")
    if pad is None:
        return []
    if _is_integer(pad) and pad >= 0:
        return []
    return [f"{where}: pad_width must be zero or a positive integer (got {pad!r})"]


def _is_integer(value: Any) -> bool:
    """An int that is not a bool, which YAML's true/false would otherwise be."""
    return isinstance(value, int) and not isinstance(value, bool)


def _all_ints(*values: Any) -> bool:
    """Every value an int, a bool included (a bool compares as 0 or 1)."""
    return all(isinstance(value, int) for value in values)


def _child_variable_errors(where: str, child_vars: Any) -> list[str]:
    if child_vars is None:
        return []
    if not isinstance(child_vars, dict):
        return [f"{where}.state_variables: must be a mapping"]
    errors: list[str] = []
    for var_name, var_def in child_vars.items():
        var_where = f"{where}.state_variables.{var_name}"
        if not isinstance(var_def, dict):
            errors.append(f"{var_where}: must be a mapping")
            continue
        errors += state_variable_errors(var_where, var_def, CHILD_VARIABLE)
    return errors


# --- the instances: roster ---------------------------------------------------
# A misdeclared roster silently registers nothing: the "declared types, empty
# panel" failure the block exists to replace.


@dataclass(frozen=True)
class _Roster:
    """One type's roster, and what its source's check reads beside it."""

    where: str
    child_type: str
    id_format: dict[str, Any]
    id_kind: Any
    names: RosterNames


def _instances_errors(
    where: str, child_type: str, type_def: dict[str, Any], names: RosterNames,
) -> list[str]:
    """``count_from_state``, then the one source, then ``label``."""
    instances = type_def.get("instances")
    if instances is None:
        return []
    if not isinstance(instances, dict):
        return [f"{where}.instances: must be a mapping"]
    id_format = type_def.get("id_format")
    roster = _Roster(
        where=f"{where}.instances",
        child_type=child_type,
        id_format=id_format if isinstance(id_format, dict) else {},
        id_kind=declared_id_kind(type_def),
        names=names,
    )
    return (
        _count_from_state_errors(roster, instances.get("count_from_state"))
        + _source_errors(roster, instances)
        + _label_errors(roster, instances.get("label"))
    )


def _source_errors(roster: _Roster, instances: dict[str, Any]) -> list[str]:
    sources = [key for key in INSTANCE_SOURCES if key in instances]
    if len(sources) != 1:
        listed = ", ".join(f"'{key}'" for key in INSTANCE_SOURCES)
        return [f"{roster.where}: declare exactly one of {listed}"]
    source = sources[0]
    return _SOURCE_CHECKS[source](roster, source, instances[source])


def _label_errors(roster: _Roster, label: Any) -> list[str]:
    if label is None or isinstance(label, str):
        return []
    return [f"{roster.where}: label must be a string"]


def _count_from_state_errors(roster: _Roster, state_name: Any) -> list[str]:
    if state_name is None:
        return []
    if not isinstance(state_name, str) or not state_name:
        return [f"{roster.where}: count_from_state must name a state variable"]
    declared = roster.names.state_variables
    # Judged only against a mapping of variables; a block of another shape is
    # named where the definition walk checks it.
    if isinstance(declared, dict) and state_name not in declared:
        return [
            f"{roster.where}: count_from_state {state_name!r} is not a declared "
            f"state variable"
        ]
    return []


def _ids_errors(roster: _Roster, source: str, raw_ids: Any) -> list[str]:
    """``ids``: a literal list, each entry a scalar, an integer on integer ids.

    The first entry that fails is the one named.
    """
    if not isinstance(raw_ids, list) or not raw_ids:
        return [f"{roster.where}: ids must be a non-empty list of literal child ids"]
    for item in raw_ids:
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            return [f"{roster.where}: ids entries must be scalars (got {item!r})"]
        if roster.id_kind == "integer" and not _reads_as_integer(item):
            return [
                f"{roster.where}: id {item!r} is not an integer "
                f"({roster.child_type} declares integer ids)"
            ]
    return []


def _reads_as_integer(item: str | int) -> bool:
    """Whether a listed id names a child of a type with integer ids, by the
    runtime's rule (``child_ids.coerce_child_local_id``; a type with no
    ``id_format`` has integer ids)."""
    return coerce_child_local_id(None, item) is not None


def _count_errors(roster: _Roster, source: str, count: Any) -> list[str]:
    """``count``: an integer of at least 1, within the id range."""
    errors: list[str] = []
    if not _is_integer(count) or count < 1:
        errors.append(f"{roster.where}: count must be an integer >= 1 (got {count!r})")
    else:
        mx = roster.id_format.get("max")
        if _is_integer(mx) and count > mx:
            errors.append(f"{roster.where}: count ({count}) exceeds id_format.max ({mx})")
    return errors + _integer_ids_errors(roster, source)


def _config_field_errors(roster: _Roster, source: str, field: Any) -> list[str]:
    """``count_from`` / ``ids_from``: a config field this driver declares."""
    errors: list[str] = []
    if not isinstance(field, str) or not field:
        errors.append(f"{roster.where}: {source} must name a config field")
    elif field not in roster.names.config_fields:
        errors.append(
            f"{roster.where}: {source} '{field}' is not a declared config field "
            f"(config_schema / default_config / config_derived)"
        )
    if source == "count_from":
        errors += _integer_ids_errors(roster, source)
    return errors


def _integer_ids_errors(roster: _Roster, source: str) -> list[str]:
    """A count numbers its children 1..N, which a string-keyed type cannot use."""
    if roster.id_kind != "string":
        return []
    return [
        f"{roster.where}: '{source}' requires integer ids (id_format.type is "
        f"'string'; use 'ids_from')"
    ]


_SOURCE_CHECKS: dict[str, Callable[[_Roster, str, Any], list[str]]] = {
    "count": _count_errors,
    "count_from": _config_field_errors,
    "ids_from": _config_field_errors,
    "ids": _ids_errors,
}


# --- what a command's parameters say about child types -----------------------


def undeclared_child_type_reason(
    child_type: str, child_types: dict[str, Any],
) -> str:
    """Why a ``child_type`` reference does not resolve, as one reason fragment.

    Shared with the runtime, which is the point. The static rule below rejects
    this before a driver is published; a driver copied straight into
    ``driver_repo/`` only warns at load, so the dispatch gate
    (``core/command_gates.py``) meets the same fault again at command time and
    has to describe it the same way, rather than fall through to integer
    coercion and blame the value the user typed. A fragment rather than a
    sentence, so each surface frames it: the static rule prefixes the dotted
    path, the gate prefixes the command and parameter name.
    """
    # Named as text: a type named by a number is refused where the types are
    # checked, and the reason still has to be a sentence.
    declared = sorted(str(k) for k in child_types if k != UNEVALUATED_KEY)
    return (
        f"child_type '{child_type}' is not a declared child_entity_type"
        + (
            f" (declared: {', '.join(declared)})"
            if declared
            else " (the driver declares none)"
        )
    )


def child_param_reference_errors(
    driver_def: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """Every reference a command parameter makes into ``child_entity_types``.

    Two references, both decidable from the definition alone:

      * ``commands.*.params.*.child_type`` must name a declared child type.
        A typo does not fail; it falls through to plain integer coercion at
        the dispatch gate, so the user is told the value they typed is wrong
        when it is the driver that is wrong.
      * a ``child_id`` param's own ``min``/``max`` must sit inside that type's
        ``id_format`` range, so the two declarations cannot contradict each
        other and leave the runtime to pick a winner.

    Returns ``(errors, skipped)``. ``skipped`` names each reference that could
    not be decided because its *target set* is computed rather than declared:
    a Python driver may build ``commands`` or ``child_entity_types`` at
    runtime, and a check whose target set is unknown has to say so rather than
    report a dangling reference it cannot see the target of. The skip is per
    reference, never per driver: an unreadable ``child_entity_types`` silences
    only the references that resolve against it, and every other rule still
    runs. Callers print the skips; none of them change a verdict. Both kinds
    of driver ask this one function (a Python driver through ``python_info``),
    so a dangling child_type reads the same whichever declared it.
    """
    errors: list[str] = []
    skipped: list[str] = []
    # As written, not through declared_names.DeclaredSections: a block that is
    # not a mapping is one a Python driver computes, and is named as skipped.
    commands = driver_def.get("commands")
    if commands is None:
        return errors, skipped
    if not isinstance(commands, dict):
        skipped.append("commands is computed, so no command params were checked")
        return errors, skipped
    raw_types = driver_def.get("child_entity_types")
    if raw_types is not None and not isinstance(raw_types, dict):
        skipped.append(
            "child_entity_types is computed, so no child_type reference was "
            "checked"
        )
        return errors, skipped
    if UNEVALUATED_KEY in commands:
        skipped.append(
            f"{len(commands) - 1} of an unknown number of commands were "
            f"readable; params of the rest were not checked"
        )
    targets = _ReferenceTargets(raw_types if isinstance(raw_types, dict) else {})
    for where, param_def in _child_id_params(commands):
        found, not_decided = targets.reference_errors(where, param_def)
        errors += found
        skipped += not_decided
    return errors, skipped


def _child_id_params(commands: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each ``child_id`` parameter of every command that could be read."""
    for cmd_name, params in _readable_params(commands):
        for param_name, param_def in params.items():
            if isinstance(param_def, dict) and param_def.get("type") == "child_id":
                yield f"commands.{cmd_name}.params.{param_name}", param_def


def _readable_params(commands: dict[str, Any]) -> Iterator[tuple[Any, dict[str, Any]]]:
    """Each command's ``params`` mapping, where both could be read."""
    for cmd_name, cmd_def in commands.items():
        if cmd_name == UNEVALUATED_KEY or not isinstance(cmd_def, dict):
            continue
        params = cmd_def.get("params")
        if isinstance(params, dict):
            yield cmd_name, params


class _ReferenceTargets:
    """The child types a ``child_id`` parameter may name.

    When their names were built at runtime (the map holds the computed-keys
    marker), "not in this map" proves nothing about whether a reference
    resolves, so it is skipped rather than reported.
    """

    def __init__(self, child_types: dict[str, Any]) -> None:
        self.child_types = child_types
        self.names_computed = UNEVALUATED_KEY in child_types

    def reference_errors(
        self, where: str, param_def: dict[str, Any],
    ) -> tuple[list[str], list[str]]:
        """(errors, skipped) for one ``child_id`` parameter."""
        child_type = param_def.get("child_type")
        if child_type is None:
            return [
                f"{where}: a child_id param must declare 'child_type' "
                f"(without it the id cannot be resolved to a child type "
                f"and is coerced as a plain integer)"
            ], []
        if not isinstance(child_type, str):
            return [], [f"{where}: child_type is computed"]
        if child_type not in self.child_types:
            return self._undeclared(where, child_type)
        type_def = self.child_types.get(child_type)
        id_format = type_def.get("id_format") if isinstance(type_def, dict) else None
        if not isinstance(id_format, dict):
            return [], []
        return _child_id_bound_errors(where, child_type, param_def, id_format), []

    def _undeclared(self, where: str, child_type: str) -> tuple[list[str], list[str]]:
        if self.names_computed:
            return [], [
                f"{where}: child_type '{child_type}', because "
                f"child_entity_types keys are computed"
            ]
        return [f"{where}: {undeclared_child_type_reason(child_type, self.child_types)}"], []


# Each bound a child_id parameter may declare, how it falls outside the
# child type's own, and the word for it.
_BOUNDS: tuple[tuple[str, Callable[[float, float], bool], str], ...] = (
    ("min", lambda declared, allowed: declared < allowed, "below"),
    ("max", lambda declared, allowed: declared > allowed, "above"),
)


def _child_id_bound_errors(
    where: str, child_type: str, param_def: dict[str, Any], id_format: dict[str, Any],
) -> list[str]:
    """A child_id param's declared bounds against its type's ``id_format``.

    A bound that is not a usable number (a bool, an infinity or NaN included)
    is not compared; a float is, as the gate compares it.
    """
    errors: list[str] = []
    for bound, outside, word in _BOUNDS:
        declared = _bound_number(param_def.get(bound))
        allowed = _bound_number(id_format.get(bound))
        if None not in (declared, allowed) and outside(declared, allowed):
            errors.append(
                f"{where}: {bound} {declared:g} is {word} "
                f"child_entity_types.{child_type}.id_format.{bound} ({allowed:g}), so "
                f"the gate would accept an id the child type cannot have"
            )
    return errors


def _bound_number(value: Any) -> int | float | None:
    """The bound as written when it is a usable number (``is_number_value``)."""
    return value if is_number_value(value) else None
