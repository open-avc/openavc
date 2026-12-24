"""What a response rule writes that the runtime reads, but never as meant,
refused at the author's doors only: the Driver Builder's save,
``openavc.drivers.check`` and catalog CI. Where a driver loads it is a notice,
so a driver that loaded before still does and the door can say what is wrong.

* A text or OSC rule's ``child_set:`` entry whose literal id no child of its
  type can hold (text on a type with integer ids, a boolean, a float). The
  runtime places it by the rule the json form's check reads at every door
  (``response_rule_checks.literal_id_errors``), so every reply passes over it.
* A ``set:`` the rule's reader never reads: any on an OSC rule, and one beside
  a ``mappings:`` list on a json rule (``reply_rule``). Nothing it names is
  ever written.
* A ``mappings:`` entry, of any form, that names no state variable: the rule
  matches and the entry writes nothing. One whose ``state`` is not text is the
  shape walk's to name.
* A json rule's value spec as ``json_value_spec`` reads it without complaint:
  a flat ``set:`` spec's key or path that is not text (read as its text, so
  ``key: 0`` reads the field ``"0"``), and a ``map`` that is not an object in
  a flat ``set:`` or a child's ``state:`` (not read). A ``mappings:`` entry's
  are the schema's (``mappingEntry``).

Purity contract, as for ``avcdriver_semantic``: standard library and the
sibling contract modules. The module is vendored with the rest of the driver
contract (openavc-drivers' catalog CI, openavc-sdk).
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.capture_ref import names_a_capture
from openavc.drivers.declared_names import declared_id_kind
from openavc.drivers.json_value_spec import FLAT, UNNAMED, written_key
from openavc.drivers.reply_rule import JSON, OSC, listed_mappings, rule_form, rule_name
from openavc.drivers.response_rule_checks import literal_id_errors


def authored_rule_errors(index: int, rule: Any, child_types: dict[str, Any]) -> list[str]:
    """What only the author's doors refuse in one response rule (the module
    docstring), each message opening with the rule's place."""
    where = rule_name(index)
    if not isinstance(rule, dict):
        return []
    unread = _unread_set_errors(where, rule) + _unnamed_state_errors(where, rule)
    if rule_form(rule) != JSON:
        return unread + _literal_child_id_errors(where, rule.get("child_set"), child_types)
    return unread + _flat_spec_errors(where, rule) + _child_map_errors(where, rule.get("child_set"))


def _unread_set_errors(where: str, rule: dict[str, Any]) -> list[str]:
    """A ``set:`` holding values that no reader of the rule's form takes."""
    written = rule.get("set")
    if not isinstance(written, dict) or not written:
        return []
    name = next(iter(written))
    if rule_form(rule) == OSC:
        return [
            f"{where}: set is not read on an OSC rule (address:), so its values are never "
            f"stored; write each one in mappings:, as {{ arg: 0, state: {name} }}"
        ]
    if rule_form(rule) == JSON and listed_mappings(rule):
        return [
            f"{where}: set is not read on a json: true rule that has mappings:, so its values "
            f"are never stored; move each one into mappings:, as "
            f"{{ key: <JSON field>, state: {name} }}"
        ]
    return []


def _unnamed_state_errors(where: str, rule: dict[str, Any]) -> list[str]:
    """Each ``mappings:`` entry with ``state`` left out or blank."""
    return [
        f"{where}: mappings[{j}] names no state variable, so what it reads is never "
        f"stored; add state: with the variable it sets"
        for j, entry in enumerate(listed_mappings(rule))
        if isinstance(entry, dict) and entry.get("state", "") == ""
    ]


def _child_set_entries(child_set: Any) -> list[tuple[int, dict[str, Any]]]:
    """Each entry of a ``child_set:`` that is a mapping, with its place."""
    entries = child_set if isinstance(child_set, list) else ()
    return [(j, entry) for j, entry in enumerate(entries) if isinstance(entry, dict)]


def _written_literal(child_id: Any) -> bool:
    """Whether an entry's id is written as a literal: not left out, not a
    long form, not a capture reference."""
    if child_id is None or isinstance(child_id, dict):
        return False
    return not names_a_capture(child_id)


def _literal_child_id_errors(
    where: str, child_set: Any, child_types: dict[str, Any]
) -> list[str]:
    errors: list[str] = []
    for j, entry in _child_set_entries(child_set):
        child_id, child_type = entry.get("id"), entry.get("type")
        type_def = child_types.get(child_type) if isinstance(child_type, str) else None
        if isinstance(type_def, dict) and _written_literal(child_id):
            errors += literal_id_errors(
                f"{where}: child_set[{j}]", child_id, child_type, declared_id_kind(type_def)
            )
    return errors


def _flat_spec_errors(where: str, rule: dict[str, Any]) -> list[str]:
    json_set = rule.get("set")
    errors: list[str] = []
    for name, spec in (json_set.items() if isinstance(json_set, dict) else ()):
        if isinstance(spec, dict):
            label = f"{where}: set.{name}"
            errors += _key_text_errors(label, spec) + _map_shape_errors(label, spec)
    return errors


def _key_text_errors(label: str, spec: dict[str, Any]) -> list[str]:
    key = written_key(spec, FLAT)
    if key is UNNAMED or isinstance(key, str):
        return []
    field = next(name for name in FLAT.names if name in spec)
    if isinstance(key, (int, float)) and not isinstance(key, bool):
        return [f'{label}: {field} {key} is not text; write it in quotes, as "{key}"']
    return [f"{label}: {field} must be text naming the JSON path to read (got {key!r})"]


def _map_shape_errors(label: str, spec: dict[str, Any]) -> list[str]:
    value_map = spec.get("map")
    if value_map is None or isinstance(value_map, dict):
        return []
    return [
        f"{label}: map must be a mapping of reply value -> stored value "
        f"(got {type(value_map).__name__})"
    ]


def _child_map_errors(where: str, child_set: Any) -> list[str]:
    errors: list[str] = []
    for j, entry in _child_set_entries(child_set):
        state = entry.get("state")
        for prop, spec in (state.items() if isinstance(state, dict) else ()):
            if isinstance(spec, dict):
                errors += _map_shape_errors(f"{where}: child_set[{j}]: state '{prop}'", spec)
    return errors
