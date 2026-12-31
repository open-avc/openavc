"""THE walk of what a piece of a project names: its devices, macros, variables,
pages, controls, scripts, images, events, and the zones and channels of a device.

A collection (``core/collection_file``) is controls, pages, macros, variables
and scripts lifted out of one project and put in another. Saving one has to
find everything it names (``core/collection_save``); adding one has to rename
all of it (``core/collection_add``). Both go through this walk, so what is
found is what is renamed: ``References`` hands each name to ``visit`` as a
:class:`Ref` and writes what comes back in its place.

A name is found in one of these forms, wherever it sits:

- a state key, whole, with or without ``$`` in front (``device.<id>.power``,
  ``var.<id>``, ``ui.<control>.label``, ``system.macro.<id>.running``), and
  inside a help request's sentence;
- a field that holds an id (``ID_FIELDS``), outside the values a command, a
  script or an event is given;
- an uploaded image (``assets://<name>``);
- an event name (``ui.press.<control>``, ``custom.<name>``);
- a command's parameter that takes a zone or channel, by the driver's own
  declaration (:class:`Shape`), and a script call's arguments, by what the
  function does with them (``core/collection_script``).

Words a person reads (``DISPLAY_FIELDS``) name nothing. The content is plain
JSON and is rewritten in place.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.core.pattern_index import is_glob
from openavc.drivers.child_entities import child_id_text
from openavc.drivers.child_ids import (
    DEFAULT_CHILD_ID_KIND, child_id_kind, coerce_child_local_id, integer_id_range_error,
)
from openavc.ui.matrix_inference import is_source_param

DEVICE, GROUP, MACRO, VARIABLE = "device", "group", "macro", "variable"
PAGE, CONTROL, SCRIPT, IMAGE = "page", "control", "script", "image"
EVENT, CHILD, READING, COMMAND = "event", "child", "reading", "command"
#: A setting of a command, a value given to one, and a value a reading is compared with.
SETTING, OPTION, SHOWN = "setting", "option", "shown"
#: A whole key of a plugin's or of another system's, with which of the two as its ``device``.
FOREIGN = "foreign"
CANCEL_GROUP = "cancel_group"

#: What is done with the name: read (or run), written, sent, listened for, or,
#: for a zone or channel, picked from: a route's source, or one of a matrix's
#: rows; for a macro, its status is shown, which does not run it.
READ, WRITE, SEND, LISTEN, PICK, STATUS = "read", "write", "send", "listen", "pick", "status"

#: The fields that hold an id, and what each names.
ID_FIELDS = {
    "device": DEVICE, "group": GROUP, "macro": MACRO, "page": PAGE, "container": CONTROL,
    "target_page": PAGE, "default_page": PAGE,
}

#: Fields whose text is for a person. A button that says "Preset 2" keeps saying it.
DISPLAY_FIELDS = frozenset({
    "text", "label", "description", "name", "title", "placeholder", "tag", "on_label", "off_label",
    "text_true", "text_false", "label_active", "label_inactive", "idle_text", "format",
})

#: Values handed on as they are: a field in here is somebody's parameter, not an id.
_HANDED_ON = frozenset({"params", "payload"})

#: A word of the platform's own, not a name: ``device.command`` is no device.
_PLATFORM_WORDS = frozenset({"action", "type", "operator", "source"})
_KEPT = DISPLAY_FIELDS | _PLATFORM_WORDS

#: What the platform's own events are about: ``device.connected.<device>``.
_EVENTS_ABOUT = {"ui": CONTROL, "device": DEVICE, "macro": MACRO}

#: Page moves that name no page.
_PAGE_MOVES = ("$back", "$dismiss")

_KEY = re.compile(r"^(\$?)(device|var|ui|system\.macro)\.([^\s]+)$")
#: A device and what is read of it.
_DEVICE_KEY = re.compile(r"^\$?device\.([^\s.]+)\.([^\s]+)$")
_FOREIGN_KEY = re.compile(r"^\$?((plugin|isc)\.[^\s]+)$")
_EMBEDDED_KEY = re.compile(r"\$((?:device|var|ui|system\.macro)(?:\.[A-Za-z0-9_]+)+)")
#: What an action sends that the control itself lists, and where it lists it.
_LISTED = {"$value": ("options",), "$output": ("matrix_config", "destinations"), "$input": ("matrix_config", "sources")}
#: ``output``, ``output_id``: a parameter called what the driver calls its children.
_PARAM_SUFFIX = re.compile(r"_(id|no|num|index)$")
_ASSET = "assets://"
_WORDS = 40


_OPEN = "not_connected_"
#: Between a zone left open and how its number was written, where that was as
#: text: ``not_connected_02 as 2``. No id has a space in it.
_WRITTEN_AS = " as "


def open_name(name: str) -> str:
    """What is written where something is not connected: a name nothing has, for
    a device, a page or a zone alike. What names it does nothing until it is
    connected, and is found again by it (``core/collection_connect``)."""
    return _OPEN + closed_name(name)


def closed_name(name: str) -> str:
    """The name it was saved with, whether or not it is connected."""
    return name.removeprefix(_OPEN)


def in_words(element: Mapping[str, Any]) -> str:
    """A control as a person knows it: its label, its text, else its id."""
    words = " ".join(str(element.get("label") or element.get("text") or element["id"]).split())
    return words if len(words) <= _WORDS else words[:_WORDS].rstrip() + "…"


class Ref(NamedTuple):
    """One name. ``device`` and ``child_type`` say whose zone, reading or
    command it is, and ``of`` what a setting or a value belongs to: the command
    (``set_input``), its setting (``set_input.input``), or the reading."""

    kind: str
    name: str
    use: str = READ
    device: str = ""
    child_type: str = ""
    of: str = ""


@dataclass(frozen=True)
class Shape:
    """What the walk has to know of one device's driver: its child types with
    how each spells an id, and which parameters of each command take one: those
    it declares to, and any it calls by the type's own name."""

    child_types: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    child_params: Mapping[str, Mapping[str, str]] = field(default_factory=dict)

    @classmethod
    def of(cls, commands: Any, child_types: Any) -> Shape:
        """From a driver's ``commands`` and ``child_entity_types``."""
        types = {name: d for name, d in _mapping(child_types).items() if isinstance(d, Mapping)}
        params = {
            command: {
                name: child_type for name, p in _mapping(_mapping(definition).get("params")).items()
                if (child_type := _child_type_of(name, _mapping(p), types))
            }
            for command, definition in _mapping(commands).items()
        }
        return cls(types, {command: found for command, found in params.items() if found})

    def child_text(self, child_type: str, value: Any) -> str | None:
        """A child's id as its state keys spell it, None when it is not one, as
        a value given as it runs (``$value``) is not."""
        definition = self.child_types.get(child_type)
        if definition is None or str(value).startswith("$"):
            return None
        local_id, form = coerce_child_local_id(dict(definition), value), _mapping(definition.get("id_format"))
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

    def opened(self, child_type: str, value: Any) -> tuple[str, Any]:
        """A zone left open as its name and the value it was, in the form that
        was written; no name for any other value."""
        if not _is_open(value):
            return "", value
        name, _, written = value.partition(_WRITTEN_AS)
        return name, written or self.child_value(child_type, closed_name(name))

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


def _is_open(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(_OPEN)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


#: What each argument of a script call names, by its name, given the call and
#: the walk it is met in (``core/collection_script.call_roles``).
CallRoles = Callable[[Mapping[str, Any], "References"], Mapping[str, Ref]]


def _names_nothing(call: Mapping[str, Any], references: References) -> Mapping[str, Ref]:
    return {}


@dataclass
class References:
    """One walk. ``visit(ref, where)`` answers the name to write in its place;
    ``where`` is the control or step it was found in, in a person's words.
    ``script_with`` is the script a function is in, for a call that names none:
    the walk writes it in."""

    visit: Callable[[Ref, str], str]
    shape: Callable[[str], Shape] = lambda device: Shape()
    call_roles: CallRoles = _names_nothing
    script_with: Callable[[str], str] = lambda function: ""
    #: The zones the control being read picks from, by device, type and id:
    #: showing one of those as well (what is on each output) does not work it.
    _picks: set[tuple[str, str, str | None]] = field(default_factory=set)

    # --- Names in a text ---

    def key(self, value: str, where: str, use: str = READ) -> str:
        """A state key, whole, or the text as it is when it is not one."""
        found = _KEY.match(value)
        if found is None:
            foreign = _FOREIGN_KEY.match(value)
            if foreign is not None:
                self.visit(Ref(FOREIGN, foreign[1], use, foreign[2]), where)
            return value
        sigil, scope, rest = found.groups()
        parts = rest.split(".")
        if scope == "device":
            return f"{sigil}device.{self._device_key(parts, where, use)}"
        kind = {"var": VARIABLE, "ui": CONTROL}.get(scope, MACRO)
        if kind == MACRO and use == READ:
            use = STATUS
        if not is_glob(parts[0]):
            parts[0] = self.visit(Ref(kind, parts[0], use), where)
        return f"{sigil}{scope}.{'.'.join(parts)}"

    def _device_key(self, parts: list[str], where: str, use: str) -> str:
        device, *rest = parts
        if is_glob(device):
            return ".".join(parts)
        rest = self._reading(device, rest, where, use) if rest else rest
        return ".".join([self.visit(Ref(DEVICE, device, use), where), *rest])

    def _reading(self, device: str, rest: list[str], where: str, use: str) -> list[str]:
        child_type = rest[0]
        if len(rest) < 2 or child_type not in self.shape(device).child_types:
            return self.visit(Ref(READING, ".".join(rest), use, device), where).split(".")
        new = self.visit(Ref(READING, ".".join([child_type, "*", *rest[2:]]), use, device), where).split(".")
        if is_glob(rest[1]):
            return [new[0], rest[1], *new[2:]]
        if (device, child_type, rest[1]) in self._picks:
            use = PICK
        return [new[0], self.visit(Ref(CHILD, rest[1], use, device, child_type), where), *new[2:]]

    def event(self, name: str, where: str, use: str = LISTEN) -> str:
        """An event's name, or a pattern of one."""
        family, _, rest = name.partition(".")
        if family == "custom":
            return name if not rest or is_glob(rest) else "custom." + self.visit(Ref(EVENT, rest, use), where)
        word, _, last = rest.partition(".")
        if not last:
            return name
        if family == "state":
            return f"state.{word}.{self.key(last, where, use)}"
        kind = PAGE if (family, word) == ("ui", "page") else _EVENTS_ABOUT.get(family)
        if kind is None or is_glob(last):
            return name
        return f"{family}.{word}.{self.visit(Ref(kind, last, use), where)}"

    def text(self, value: str, where: str) -> str:
        """Any other text: an image, a key, or neither."""
        if value.startswith(_ASSET):
            return _ASSET + self.visit(Ref(IMAGE, value.removeprefix(_ASSET)), where)
        return self.key(value, where)

    def sentence(self, value: str, where: str) -> str:
        """A sentence with keys inside it."""
        return _EMBEDDED_KEY.sub(lambda m: "$" + self.key(m.group(1), where), value)

    # --- Pieces of a project ---

    def page(self, page: dict[str, Any]) -> None:
        """A page's own images, what its own code is let use, and every control on it."""
        self._granted(page, page.get("name") or page["id"])
        self._walk({k: v for k, v in page.items() if k == "background"}, page.get("name") or page["id"])
        for element in page.get("elements") or []:
            self.control(element)

    def control(self, element: dict[str, Any]) -> None:
        where, listed = in_words(element), list(self._listed(element))
        picked = [*((one, row["value"]) for one, row in listed), *self._sources(element)]
        self._picks = {(one.device, one.child_type, self.shape(one.device).child_text(one.child_type, value)) for one, value in picked}
        for one, row in listed:
            row["value"] = self.given(one, row["value"], where)
        self._granted(element, where)
        self._walk(element, where)
        self._picks = set()

    def _granted(self, holder: dict[str, Any], where: str) -> None:
        """The devices and variables a custom control's code is let use."""
        grant = _mapping(holder.get("grant"))
        for name, kind in (("devices", DEVICE), ("variables", VARIABLE)):
            for id_ in grant.get(name) or ():
                self.visit(Ref(kind, id_), where)

    def _listed(self, element: dict[str, Any]) -> Iterator[tuple[Ref, dict[str, Any]]]:
        """Each value a control lists for its actions to send, a zone or any
        other, whose it is and the row it is in: the outputs of a matrix, the
        choices of a dropdown."""
        for token, path in _LISTED.items():
            for row in _rows(element, path):
                taken = next(self._takers(token, row, element.get("bindings"), element.get("matrix_config")), None)
                if taken is not None:
                    yield taken, row

    def _sources(self, element: dict[str, Any]) -> Iterator[tuple[Ref, Any]]:
        """Each source a control's commands route, whose it is and its value."""
        for node in commands_in(element):
            for name, (child_type, use) in self.shape(node["device"]).takes(node["command"]).items():
                if use == PICK and name in _mapping(node.get("params")):
                    yield Ref(CHILD, "", PICK, node["device"], child_type), node["params"][name]

    def _takers(self, token: str, *nodes: Any) -> Iterator[Ref]:
        """What each command parameter given ``token`` takes, a zone first."""
        given = [
            self._taken(node["device"], node["command"], name) for node in commands_in(nodes)
            for name, value in _mapping(node.get("params")).items() if value == token
        ]
        yield from sorted(given, key=lambda ref: ref.kind != CHILD)

    def _taken(self, device: str, command: str, name: str) -> Ref:
        child_type = self.shape(device).child_params.get(command, {}).get(name)
        if child_type:
            return Ref(CHILD, "", PICK, device, child_type)
        return Ref(OPTION, "", PICK, device, of=f"{command}.{name}")

    def given(self, one: Ref, value: Any, where: str) -> Any:
        """A value a command is given: a zone, or one of the values it takes."""
        return self.child(one, value, where) if one.kind == CHILD else self.value(one, value, where)

    def value(self, one: Ref, value: Any, where: str) -> Any:
        """A value given to a command or compared with a reading, in the form
        it was in. One worked out as it runs (``$value``) names nothing."""
        if type(value) not in (str, int, float) or str(value).startswith("$"):
            return value
        new = self.visit(one._replace(name=str(value)), where)
        return value if new == str(value) else new

    def macro(self, macro: dict[str, Any]) -> None:
        name = macro.get("name") or macro["id"]
        if macro.get("cancel_group"):
            macro["cancel_group"] = self.visit(Ref(CANCEL_GROUP, macro["cancel_group"]), name)
        for number, step in enumerate(macro.get("steps") or [], 1):
            self._walk(step, f"{name}, step {number}")
        for trigger in macro.get("triggers") or []:
            self.trigger(trigger, name)

    def trigger(self, trigger: dict[str, Any], where: str) -> None:
        if trigger.get("event_pattern"):
            trigger["event_pattern"] = self.event(trigger["event_pattern"], where)
        self._compared(trigger, where)
        if trigger.get("state_key"):
            trigger["state_key"] = self.key(trigger["state_key"], where, LISTEN)
        for name in ("state_value", "conditions"):
            if name in trigger:
                trigger[name] = self._field(name, trigger[name], where, handed_on=False)

    def variable(self, variable: dict[str, Any]) -> None:
        if variable.get("source_key"):
            variable["source_key"] = self.key(variable["source_key"], variable.get("label") or variable["id"])

    # --- The walk ---

    def _walk(self, node: Any, where: str, handed_on: bool = False) -> Any:
        if isinstance(node, list):
            node[:] = [self._field("", value, where, handed_on) for value in node]
        elif isinstance(node, dict):
            if not handed_on:
                self._compared(node, where)
            done = set() if handed_on else self._action(node, where)
            node.update({
                name: self._field(name, value, where, handed_on) for name, value in node.items() if name not in done
            })
        return node

    def _field(self, name: str, value: Any, where: str, handed_on: bool) -> Any:
        if isinstance(value, (list, dict)):
            return self._walk(value, where, handed_on or name in _HANDED_ON)
        if not isinstance(value, str) or not value:
            return value
        return self.text(value, where) if handed_on else self._written(name, value, where)

    def _written(self, name: str, value: str, where: str) -> str:
        """A field's own text, by what the field is."""
        if name in _KEPT:
            return value
        if name in ID_FIELDS and value not in _PAGE_MOVES:
            return self.visit(Ref(ID_FIELDS[name], value), where)
        return self.text(value, where)

    def _compared(self, node: dict[str, Any], where: str) -> None:
        """The values a reading is compared with, beside the key that names it:
        ``{"key": "device.tv.input", "value": "hdmi1"}``, and the states and
        colors a look has for each."""
        found = _DEVICE_KEY.match(str(node.get("key") or node.get("state_key") or ""))
        if found is None:
            return
        one = Ref(SHOWN, "", device=found[1], of=found[2])
        for holder, name in _tested(node):
            holder[name] = self.value(one, holder[name], where)
        for name in ("states", "map"):
            looks = _mapping(node.get(name))
            node |= {name: {self.value(one, value, where): look for value, look in looks.items()}} if looks else {}

    def _action(self, node: dict[str, Any], where: str) -> set[str]:
        """An action or a step's own fields that need more than their name to
        read. Answers the ones it has rewritten."""
        reader = _ACTIONS.get(node.get("action"))
        done = reader(self, node, where) if reader else set()
        return done | self._written_back(node, where)

    def _written_back(self, node: dict[str, Any], where: str) -> set[str]:
        if not node.get("write_back") or not isinstance(node.get("key"), str):
            return set()
        self.key(node["key"], where, WRITE)
        return set()  # and read, which the walk goes on to do

    def _command(self, node: dict[str, Any], where: str) -> set[str]:
        device, command, params = node.get("device"), node.get("command"), node.get("params")
        if not isinstance(device, str) or not isinstance(command, str):
            return set()
        node["command"] = self.visit(Ref(COMMAND, command, device=device), where)
        if isinstance(params, dict):
            node["params"] = {
                self.visit(Ref(SETTING, name, device=device, of=command), where):
                self.given(self.setting(device, command, name), value, where) for name, value in params.items()
            }
        return set()

    def setting(self, device: str, command: str, name: str) -> Ref:
        """What a command takes for one of its settings: a zone, worked or only
        picked from, or a value."""
        child_type, use = self.shape(device).takes(command).get(name, ("", READ))
        if child_type:
            return Ref(CHILD, "", use, device, child_type)
        return Ref(OPTION, "", device=device, of=f"{command}.{name}")

    def _group_command(self, node: dict[str, Any], where: str) -> set[str]:
        if isinstance(node.get("group"), str) and isinstance(node.get("command"), str):
            self.visit(Ref(COMMAND, node["command"], device=node["group"], child_type=GROUP), where)
        return set()

    def _state_set(self, node: dict[str, Any], where: str) -> set[str]:
        if isinstance(node.get("key"), str):
            node["key"] = self.key(node["key"], where, WRITE)
        return {"key"}

    def _emit(self, node: dict[str, Any], where: str) -> set[str]:
        if isinstance(node.get("event"), str):
            node["event"] = self.event(node["event"], where, SEND)
        return {"event"}

    def _help(self, node: dict[str, Any], where: str) -> set[str]:
        if isinstance(node.get("message"), str):
            node["message"] = self.sentence(node["message"], where)
        return {"message"}

    def _call(self, node: dict[str, Any], where: str) -> set[str]:
        function, params = str(node.get("function")), node.get("params")
        node["script"] = node.get("script") or self.script_with(function)
        roles = self.call_roles(node, self)
        if isinstance(node["script"], str) and node["script"]:
            node["script"] = self.visit(Ref(SCRIPT, node["script"], child_type=function), where)
        for name in params.keys() & roles.keys() if isinstance(params, dict) else ():
            role = roles[name]
            if role.kind == CHILD:
                params[name] = self.child(role, params[name], where)
            else:
                params[name] = self.visit(role, where)
        return {"script"}

    def child(self, one: Ref, value: Any, where: str) -> Any:
        """A zone or channel given as a value, 2, "2" or "002", kept in the form
        it was in, also while it is not connected. ``one`` says whose it is and
        how it is used."""
        shape = self.shape(one.device)
        if one.child_type not in shape.child_types:
            return value
        name, value = shape.opened(one.child_type, value)
        text = shape.child_text(one.child_type, value)
        if text is None:
            return value
        new = self.visit(one._replace(name=name or text), where)
        if not _is_open(new):
            return as_written(value, text, new)
        return new if value == shape.child_value(one.child_type, text) else f"{new}{_WRITTEN_AS}{value}"


def _rows(element: Any, path: tuple[str, ...]) -> list[dict[str, Any]]:
    """The rows a control lists at one place in it, each with a value."""
    for name in path:
        element = _mapping(element).get(name)
    return [row for row in element if "value" in _mapping(row)] if isinstance(element, list) else []


def _tested(node: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Where a condition holds the value it tests for."""
    places = ((node, "value"), (node, "state_value"), (node.get("condition"), "equals"))
    return [(holder, name) for holder, name in places if isinstance(holder, dict) and name in holder]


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


_ACTIONS: dict[Any, Callable[[References, dict[str, Any], str], set[str]]] = {
    "device.command": References._command,
    "group.command": References._group_command,
    "state.set": References._state_set,
    "event.emit": References._emit,
    "help.request": References._help,
    "script.call": References._call,
}
