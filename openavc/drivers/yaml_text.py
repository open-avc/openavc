"""THE rule for a value YAML did not read as text where a driver file means text.

The loader reads a driver file as YAML 1.1 (``yaml.safe_load``), which turns a
bare ``on``, ``off``, ``yes``, ``no``, ``true`` or ``false`` into a boolean and
bare digits into a number (``01`` into 1). Where the file means text, the
author meant the word they typed:

* a key of a reply's value map: a ``mappings:`` entry's ``map:``, a json
  ``set:`` value spec's, a child's ``state:`` value's. Every value map is
  looked up by its keys' words (``compiled_protocol.map_entry``), which still
  matches an unquoted ``01:`` by value, so the driver works; the author's doors
  refuse it so that what was written is what is meant, and a loaded driver
  names it.
* a value such a map writes into a variable that holds text or an enum choice:
  a bare ``on`` there stores ``True``, never the word "on". A value of the
  variable's own kind (a boolean into a boolean variable, a number into an
  integer one) is what the author meant, and null writes no value.
* a field that holds text or an enum choice, where YAML read a bare word as a
  boolean (``text_field_problems``): an entry of a text or enum entry's
  ``values:`` list (a ``{value, label}`` entry's value), its ``default:``, and
  a literal a reply rule's ``set:`` (a child's ``state:`` too) or a command's
  ``sets:`` writes into a variable that holds text or an enum. The runtime
  fills a boolean in as ``True``, so ``values: [on, off]`` sends
  ``VideoEnable1 True``. Booleans only: a number is an enum choice an author
  means, and a boolean is what a boolean field holds.

``NOT_TEXT`` is the words every such place says, the shape walk's for an
author-chosen name too (a setting's or a parameter's map key among them,
``avcdriver_semantic``), and a command parameter's map word YAML read as a
boolean (``param_aid_checks``). ``reply_map_problems`` and
``text_field_problems`` are read by the driver model (``driver_model``),
whose problems the author's doors refuse and a load names.

Pure: the standard library, ``spec`` and ``declared_names``, vendored with the
driver contract.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import Any

from openavc.drivers.declared_names import addressed_child_type, child_variables, typed_entries
from openavc.drivers.spec import TEXT_TYPES

NOT_TEXT = (
    "YAML reads bare on/off/yes/no/true/false as booleans and bare "
    "digits as numbers. Put it in quotes."
)

# The types whose field or variable holds text (spec.TEXT_TYPES: a string, a
# config field's multi-line text, the older password spelling), or one of its
# choices.
_TEXT_TYPES = (*TEXT_TYPES, "enum")

# A value spec with no type of its own and a variable that declares none is
# read as text, as the compile reads it.
_UNTYPED = "string"


def reply_map_problems(definition: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """``(place, words)`` for each reply map key YAML did not read as text,
    and each value such a map writes that is not text where its variable
    holds text, in rule order. Never raises."""
    responses = definition.get("responses")
    state_vars = _mapping(definition.get("state_variables"))
    child_types = _mapping(definition.get("child_entity_types"))
    for i, rule in enumerate(responses if isinstance(responses, list) else ()):
        if isinstance(rule, Mapping):
            for place, spec, variables, name in _value_specs(f"responses[{i}]", rule, state_vars, child_types):
                yield from _map_problems(place, spec, _declared_type(variables, name))


def text_field_problems(definition: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """``(place, words)`` for each boolean YAML read where the field holds
    text or an enum choice: an entry's choices and default (in the order the
    sections are checked), then each reply rule's literals, then each
    command's ``sets:``. Never raises."""
    for place, entry in typed_entries(definition):
        if isinstance(entry, Mapping) and _holds_text(entry, None):
            yield from _entry_field_problems(place, entry)
    yield from _reply_literal_problems(definition)
    yield from _sets_problems(definition)


def _entry_field_problems(place: str, entry: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """A text or enum entry's choices, each by its value, then its default."""
    values = entry.get("values")
    for i, choice in enumerate(values if isinstance(values, list) else ()):
        if isinstance(choice, Mapping):
            yield from _boolean_word(f"{place}.values[{i}].value", choice.get("value"))
        else:
            yield from _boolean_word(f"{place}.values[{i}]", choice)
    yield from _boolean_word(f"{place}.default", entry.get("default"))


def _reply_literal_problems(definition: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """A text or OSC rule's ``set:`` literal into a device variable, and a
    child's ``state:`` literal into the child's, where it holds text. A json
    rule's values name the field read, not a value."""
    responses = definition.get("responses")
    state_vars = _mapping(definition.get("state_variables"))
    child_types = _mapping(definition.get("child_entity_types"))
    for i, rule in enumerate(responses if isinstance(responses, list) else ()):
        if not isinstance(rule, Mapping) or rule.get("json"):
            continue
        place = f"responses[{i}]"
        yield from _literal_problems(f"{place}.set", rule.get("set"), state_vars)
        for where, entry in _child_entries(place, rule):
            variables = child_variables(_child_type(child_types, entry.get("type")))
            yield from _literal_problems(f"{where}.state", entry.get("state"), variables)


def _sets_problems(definition: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Each command's ``sets:`` literals (``_command_sets_problems``)."""
    state_vars = _mapping(definition.get("state_variables"))
    child_types = _mapping(definition.get("child_entity_types"))
    for name, command in _mapping(definition.get("commands")).items():
        yield from _command_sets_problems(f"commands.{name}.sets", _mapping(command), state_vars, child_types)


def _command_sets_problems(
    place: str, command: Mapping[str, Any], state_vars: Mapping[str, Any], child_types: Mapping[str, Any],
) -> Iterator[tuple[str, str]]:
    """A command's ``sets:`` literal into a variable that holds text: the
    addressed child's when its type has the name (as the simulator and the
    audit write it), else the device's."""
    child_type = addressed_child_type(command.get("params"), child_types)
    child_vars = child_variables(child_types.get(child_type)) if child_type is not None else {}
    for var, value in _mapping(command.get("sets")).items():
        variables = child_vars if var in child_vars else state_vars
        yield from _literal_problems(place, {var: value}, variables)


def _literal_problems(place: str, values: Any, variables: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Each boolean in ``values`` written into a declared variable that holds text."""
    for name, value in _mapping(values).items():
        var_def = variables.get(name) if isinstance(name, str) else None
        if isinstance(var_def, Mapping) and _holds_text(var_def, None):
            yield from _boolean_word(f"{place}.{name}", value)


def _boolean_word(place: str, value: Any) -> Iterator[tuple[str, str]]:
    if isinstance(value, bool):
        yield place, f"{json.dumps(value)} is not text. {NOT_TEXT}"


def _value_specs(
    place: str, rule: Mapping[str, Any], state_vars: Mapping[str, Any], child_types: Mapping[str, Any],
) -> Iterator[tuple[str, Any, Mapping[str, Any], Any]]:
    """Each value spec a rule writes through: its map's place, the spec, the
    variables it is typed by and the name it writes."""
    yield from _mapping_specs(place, rule.get("mappings"), state_vars)
    if rule.get("json"):
        # A text rule's set: takes no map (refused as such where it is checked).
        yield from _named_specs(f"{place}.set", rule.get("set"), state_vars)
    for where, entry in _child_entries(place, rule):
        variables = child_variables(_child_type(child_types, entry.get("type")))
        yield from _named_specs(f"{where}.state", entry.get("state"), variables)


def _mapping_specs(
    place: str, mappings: Any, state_vars: Mapping[str, Any],
) -> Iterator[tuple[str, Any, Mapping[str, Any], Any]]:
    """A ``mappings:`` list's entries, each naming the variable it writes."""
    listed = enumerate(mappings) if isinstance(mappings, list) else ()
    for j, mapping in listed:
        name = mapping.get("state") if isinstance(mapping, Mapping) else None
        yield f"{place}.mappings[{j}].map", mapping, state_vars, name


def _named_specs(
    place: str, specs: Any, variables: Mapping[str, Any],
) -> Iterator[tuple[str, Any, Mapping[str, Any], Any]]:
    """A ``set:`` or a child's ``state:``: each value spec under the name it writes."""
    for name, spec in _mapping(specs).items():
        yield f"{place}.{name}.map", spec, variables, name


def _child_entries(place: str, rule: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    child_set = rule.get("child_set")
    for j, entry in enumerate(child_set if isinstance(child_set, list) else ()):
        if isinstance(entry, Mapping):
            yield f"{place}.child_set[{j}]", entry
    child_list = rule.get("child_list")
    if isinstance(child_list, Mapping):
        yield f"{place}.child_list", child_list


def _child_type(child_types: Mapping[str, Any], child_type: Any) -> Any:
    """The child type an entry names, as declared (None for none)."""
    return child_types.get(child_type) if isinstance(child_type, str) else None


def _declared_type(variables: Mapping[str, Any], name: Any) -> Any:
    var_def = variables.get(name) if isinstance(name, str) else None
    return var_def.get("type") if isinstance(var_def, Mapping) else None


def _map_problems(place: str, spec: Any, declared: Any) -> Iterator[tuple[str, str]]:
    """A spec's map: each key that is not text, then, where the value it
    writes holds text, each value that is not."""
    value_map = spec.get("map") if isinstance(spec, Mapping) else None
    if not isinstance(value_map, Mapping):
        return
    holds_text = _holds_text(spec, declared)
    for key, value in value_map.items():
        yield from ((place, words) for words in _entry_words(key, value, holds_text))


def _holds_text(spec: Mapping[str, Any], declared: Any) -> bool:
    """Whether what a spec writes is text: its own type, else its variable's."""
    return (spec.get("type") or declared or _UNTYPED) in _TEXT_TYPES


def _entry_words(key: Any, value: Any, holds_text: bool) -> list[str]:
    """What one map entry says: its key when YAML did not read it as text,
    then its value when that holds text and YAML read a boolean or number
    (null writes no value)."""
    words = [] if isinstance(key, str) else [f"key '{key}' is not text. {NOT_TEXT}"]
    if holds_text and not isinstance(value, (str, type(None))):
        words.append(f"value '{value}' for '{key}' is not text. {NOT_TEXT}")
    return words


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}
