"""The names a piece of a project uses for things: the kinds there are, how each
is written where something is not connected, and what of a device's driver has
to be known to read one (``core/collection/refs`` is the walk that finds them).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from itertools import chain
from typing import Any, NamedTuple

from openavc.core.not_connected import closed_name, is_open, open_name
from openavc.drivers.child_entities import child_id_text
from openavc.drivers.child_ids import (
    DEFAULT_CHILD_ID_KIND, child_id_kind, coerce_child_local_id, integer_id_range_error,
)
from openavc.ui.matrix_inference import is_source_param

DEVICE, GROUP, MACRO, VARIABLE = "device", "group", "macro", "variable"
PAGE, CONTROL, SCRIPT, IMAGE, THEME = "page", "control", "script", "image", "theme"
EVENT, CHILD, READING, COMMAND = "event", "child", "reading", "command"
#: A whole key of a plugin's or of another system's, with which of the two as its ``device``.
FOREIGN = "foreign"
CANCEL_GROUP = "cancel_group"

#: What is done with the name: read (or run), written, sent, listened for, or,
#: for a zone or channel, picked from: a route's source, or one of a matrix's
#: rows; for a macro, its status is shown, which does not run it.
READ, WRITE, SEND, LISTEN, PICK, STATUS = "read", "write", "send", "listen", "pick", "status"

#: ``output``, ``output_id``: a parameter called what the driver calls its children.
_PARAM_SUFFIX = re.compile(r"_(id|no|num|index)$")
_WORDS = 40
#: Between a zone left open and how its number was written, where that was as
#: text: ``not_connected_02 as 2``. No id has a space in it.
_WRITTEN_AS = " as "


def in_words(element: Mapping[str, Any]) -> str:
    """A control as a person knows it: its label, its text, else its id."""
    words = " ".join(str(element.get("label") or element.get("text") or element["id"]).split())
    return words if len(words) <= _WORDS else words[:_WORDS].rstrip() + "…"


class Ref(NamedTuple):
    """One name. ``device`` and ``child_type`` say whose zone or reading it is."""

    kind: str
    name: str
    use: str = READ
    device: str = ""
    child_type: str = ""


class Part(NamedTuple):
    """One part of a project, by its kind and id: ``room:start`` for one
    function of a script."""

    kind: str
    id: str


@dataclass(frozen=True)
class Shape:
    """What the walk has to know of one device's driver: its child types with
    how each spells an id, which parameters of each command take one: those it
    declares to, and any it calls by the type's own name, and which readings
    say one: what a route it declares goes from."""

    child_types: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    child_params: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    child_readings: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def of(cls, commands: Any, child_types: Any, routes: Iterable[tuple[str, str, str]] = ()) -> Shape:
        """From a driver's ``commands`` and ``child_entity_types``, and the
        ``routes`` it declares (``ui/matrix_inference.declared_routes``)."""
        types = {name: d for name, d in mapping(child_types).items() if isinstance(d, Mapping)}
        params = {
            command: {
                name: child_type for name, p in mapping(mapping(definition).get("params")).items()
                if (child_type := _child_type_of(name, mapping(p), types))
            }
            for command, definition in mapping(commands).items()
        }
        says = {reading: params.get(command, {}).get(source) for reading, command, source in routes}
        return cls(
            types, {command: found for command, found in params.items() if found},
            {reading: child_type for reading, child_type in says.items() if child_type},
        )

    def beside(self, saved: Shape) -> Shape:
        """This device's, with what another make of it had, each type and
        command of that by the name it is written with while it is not set."""
        types = {open_name(type_): held for type_, held in saved.child_types.items()}
        params = {
            open_name(command): {name: open_name(type_) for name, type_ in held.items()}
            for command, held in saved.child_params.items()
        }
        says = {open_name(reading): open_name(type_) for reading, type_ in saved.child_readings.items()}
        return Shape({**self.child_types, **types}, {**self.child_params, **params}, {**self.child_readings, **says})

    def is_numbered(self, child_type: str) -> bool:
        """Whether those of a type are 1, 2, 3, and not known by a name or an address."""
        return child_id_kind(dict(self.child_types[child_type])) == DEFAULT_CHILD_ID_KIND

    def child_text(self, child_type: str, value: Any) -> str | None:
        """A child's id as its state keys spell it, None when it is not one, as
        a value given as it runs (``$value``) is not."""
        definition = self.child_types.get(child_type)
        if definition is None or str(value).startswith("$"):
            return None
        local_id, form = coerce_child_local_id(dict(definition), value), mapping(definition.get("id_format"))
        # 0 is no output: it is how a route is taken off one.
        outside = isinstance(local_id, int) and integer_id_range_error(form, local_id)
        return None if local_id is None or outside else child_id_text(form, local_id)

    def takes(self, command: str) -> dict[str, tuple[str, str]]:
        """Each parameter of a command that takes a child: its type, and whether
        the child is worked or only picked from, as a route's source is."""
        params = self.child_params.get(command, {})
        return {
            name: (child_type, PICK if len(params) > 1 and is_source_param(name) else READ)
            for name, child_type in params.items()
        }

    def worked_by(self, command: str, params: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
        """The type and id of each child a command works, as it is given them."""
        for name, (child_type, use) in self.takes(command).items():
            text = self.child_text(child_type, params.get(name)) if use != PICK else None
            if text:
                yield child_type, text

    def opened(self, child_type: str, value: Any) -> tuple[str, Any]:
        """A zone left open as its name and the value it was, in the form that
        was written; no name for any other value."""
        if not is_open(value):
            return "", value
        name, _, written = value.partition(_WRITTEN_AS)
        return name, written or self.child_value(child_type, closed_name(name))

    def left_open(self, child_type: str, name: str, value: Any, text: str) -> str:
        """The other way about: a zone written as open, with how its number was
        written where that was as text."""
        return name if value == self.child_value(child_type, text) else f"{name}{_WRITTEN_AS}{value}"

    def child_value(self, child_type: str, text: str) -> Any:
        """A child's id as a command takes it: 2 for ``02``, where its ids are numbers."""
        local_id = coerce_child_local_id(dict(self.child_types[child_type]), text)
        return text if local_id is None else local_id


def _child_type_of(name: str, param: Mapping[str, Any], types: Mapping[str, Any]) -> str | None:
    """The type of child a command's parameter takes, None for any other."""
    if param.get("type") == "child_id":
        return param.get("child_type") if param.get("child_type") in types else None
    named = _PARAM_SUFFIX.sub("", name)
    numbered = named in types and child_id_kind(dict(types[named])) == DEFAULT_CHILD_ID_KIND
    return named if numbered and param.get("type") in ("integer", "string", "enum") else None


def mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def actions_in(node: Any, action: str) -> Iterator[dict[str, Any]]:
    """Every action of one kind in some content, however deep."""
    if isinstance(node, dict):
        if node.get("action") == action:
            yield node
        node = node.values()
    elif not isinstance(node, (list, tuple)):
        return
    for inner in node:
        yield from actions_in(inner, action)


def script_calls(ui: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    """Every call to a script a project's controls make, with the control's id."""
    for element in chain(*(page.elements for page in ui.pages), ui.master_elements):
        yield from ((element.id, call) for call in actions_in(element.bindings, "script.call"))


def commands_in(node: Any) -> Iterator[dict[str, Any]]:
    """Every device command that names its device and its command."""
    for found in actions_in(node, "device.command"):
        if isinstance(found.get("device"), str) and isinstance(found.get("command"), str):
            yield found


def as_written(value: Any, text: str, new: str) -> Any:
    """``new`` in the form ``value`` had, where ``text`` is how a state key spells ``value``."""
    if new == text:
        return value
    if not isinstance(value, str):
        return int(new) if new.isdecimal() else new
    return new if value == text or not new.isdecimal() else str(int(new))
