"""A control's live name: the name its device has for something, shown in place
of the words written on the control.

A control keeps the key of the name, ``bindings.show.label`` (``{source: state,
key}``), beside its ``label``, which stands for it until there is a name to
show. Any state key will do: a child entity's name, a variable, what a plugin
reports. One choice of a Dropdown, or one typed row of a List, keeps its own
beside its label the same way, in ``label_key``, as a matrix's rows do.

``is_name`` is THE rule for what counts as a name. Nothing, blank text and a
true or false are none, and neither is a child entity's type with its number
("Encoder 001"), which is what equipment calls one that nobody has named. The
panel has the same rule (``web/panel/modules/live_name.js``), and
``tests/fixtures/live_name_cases.json`` holds the two together. Adding a
collection asks it here, so a label saved as a name is never replaced by a
number.

What the panel cannot know from state is sent to it beside the key
(``resolve_live_names``, called by ``Engine.panel_ui`` on a dumped UI, never on
the running project): the name typed for that child entity in the project,
which comes before the device's own (``drivers/child_ids.child_display_name``),
and the words that are only its type and number. The saved project holds the
key alone.

Reads any JSON without raising. Pure stdlib, so the smallest-size rule
(``control_minimums.py``) can ask it whether a control has a name to show.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, NamedTuple

#: The ``show`` slot a live name is kept in.
SLOT = "label"
#: The lists a control has of its own, and where each row keeps the key.
ROWS, ROW_KEY = ("options", "items"), "label_key"
#: What is added beside the key on the way to a panel: the name typed in the
#: project, and the words that are no name.
TYPED, NOT_NAMES = "typed", "not_names"

#: The child entity's own reserved name, for a type that says no other.
_RESERVED_NAME = "label"
#: A run of letters or of digits: "Encoder-001" and "encoder 1" are the same two.
_RUN = re.compile(r"[^\W\d_]+|\d+")

#: A device's id, or a driver's, -> that driver's ``child_entity_types``, empty when nobody can say.
ChildTypes = Callable[[str], Mapping[str, Any]]


class NameKey(NamedTuple):
    """A state key that is one child entity's own name."""

    device: str
    child_type: str
    child: str


def plain(words: Any) -> str:
    """Words as they are compared: no case, no punctuation, no leading zeros."""
    return " ".join(run.lstrip("0") or "0" if run[0].isdecimal() else run for run in _RUN.findall(str(words).lower()))


def is_name(value: Any, not_names: Iterable[str] = ()) -> bool:
    """Whether ``value`` names something. ``not_names`` are the words that do
    not, as ``plain`` writes them (``numbered``)."""
    if value is None or isinstance(value, bool):
        return False
    words = str(value).strip()
    return bool(words) and plain(words) not in set(not_names)


def numbered(child_type: str, definition: Any, child: str) -> list[str]:
    """What a child entity nobody has named is called: its type, by the
    driver's id for it and by its label, with its number."""
    label = definition.get("label") if isinstance(definition, Mapping) else None
    kinds = [child_type, *([label] if isinstance(label, str) else [])]
    return sorted({plain(f"{kind} {child}") for kind in kinds})


def name_key(key: Any, child_types: ChildTypes) -> NameKey | None:
    """The child entity whose name ``key`` is, or None for any other key: one
    of its other values is never covered by the name typed for it.
    ``child_types`` takes the device's id."""
    parts = key.split(".", 4) if isinstance(key, str) else []
    if len(parts) != 5 or parts[0] != "device":
        return None
    _, device, child_type, child, reading = parts
    definition = _definition(child_types(device), child_type)
    return NameKey(device, child_type, child) if reading in (name_variable(definition), _RESERVED_NAME) else None


def key_of(of: NameKey, definition: Mapping[str, Any]) -> str:
    """The state key the device's own name for a child entity is in."""
    return ".".join(("device", *of, name_variable(definition)))


def _definition(types: Any, child_type: str) -> Mapping[str, Any]:
    found = types.get(child_type) if isinstance(types, Mapping) else None
    return found if isinstance(found, Mapping) else {}


def name_variable(definition: Mapping[str, Any]) -> str:
    """The state variable the device's own name for one is in."""
    field = definition.get("label_field")
    return field.strip() if isinstance(field, str) and field.strip() else _RESERVED_NAME


def _live_names(element: Mapping[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Each live name a dumped control has: its key, and what holds that, the
    control's binding or one row of its list."""
    if key := live_name_key(element.get("bindings")):
        yield key, element["bindings"]["show"][SLOT]
    yield from ((key, row) for _name, key, row in named_rows(element))


def named_rows(element: Any) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Each row of a control's own lists that has a live name: the list it is
    in, the name's key and the row. ``element`` is a dump or the model."""
    held = element if isinstance(element, Mapping) else {name: getattr(element, name, None) for name in ROWS}
    rows = ((name, row) for name in ROWS if isinstance(held.get(name), list) for row in filter(_is_mapping, held[name]))
    for name, row in rows:
        key = row.get(ROW_KEY)
        if key and isinstance(key, str):
            yield name, key, row


def _elements(ui: Any) -> Iterator[Mapping[str, Any]]:
    ui = _mapping(ui)
    for page in ui.get("pages") or ():
        yield from filter(_is_mapping, _mapping(page).get("elements") or ())
    yield from filter(_is_mapping, ui.get("master_elements") or ())


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _is_mapping(value: Any) -> bool:
    return isinstance(value, Mapping)


def beside_key(key: Any, devices: Mapping[str, Any], child_types: ChildTypes) -> dict[str, Any]:
    """What a panel is sent beside a live name's key, empty for a key that is
    no child entity's name. ``devices`` are the project's, by id, and
    ``child_types`` takes the id of a driver."""
    def types(device_id: str) -> Mapping[str, Any]:
        return child_types(devices[device_id].driver) if device_id in devices else {}

    of = name_key(key, types)
    if of is None:
        return {}
    not_names = numbered(of.child_type, _definition(types(of.device), of.child_type), of.child)
    typed = typed_name(devices.get(of.device), of)
    return {NOT_NAMES: not_names, **({TYPED: typed} if is_name(typed, not_names) else {})}


def typed_name(device: Any, of: NameKey) -> str:
    """The name typed in the project for one child entity, "" for none."""
    entities = _mapping(getattr(device, "child_entities", None))
    entry = _mapping(entities.get(of.child_type)).get(of.child)
    return str(getattr(entry, "label", "") or "").strip()


def resolve_live_names(ui: Any, devices: Iterable[Any], child_types: ChildTypes) -> Any:
    """Add what a panel needs beside each live name's key (``beside_key``).
    Mutates and returns the dumped definition it is given, as ``resolve_ui`` does."""
    by_id = {device.id: device for device in devices}
    for element in _elements(ui):
        for key, held in _live_names(element):
            held.update(beside_key(key, by_id, child_types))
    return ui


def names_typed(project: Any) -> dict[str, tuple[str, str]]:
    """What a project says of each child entity a live name reads: its device's
    driver, whose words its type is called by, and the name typed for it, by
    state key. When it moves, what a panel is sent does too."""
    devices = {device.id: device for device in project.devices}
    elements = [*(each for page in project.ui.pages for each in page.elements), *project.ui.master_elements]
    keys = {key for element in elements for key in _keys_of(element)}
    of = {key: NameKey(*key.split(".")[1:4]) for key in keys if key.count(".") >= 4}
    return {key: (devices[one.device].driver, typed_name(devices[one.device], one)) for key, one in of.items() if one.device in devices}


def _keys_of(element: Any) -> Iterator[str]:
    """Every live name a control of the running project has, by its key."""
    yield live_name_key(element.bindings)
    yield from (key for _name, key, _row in named_rows(element))


def live_name_key(bindings: Any) -> str:
    """The state key a control's live name is read from, "" for one without."""
    key = _mapping(_mapping(_mapping(bindings).get("show")).get(SLOT)).get("key")
    return key if isinstance(key, str) else ""
