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
  ``var.<id>``, ``ui.<control>.label``), and inside a help request's sentence;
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
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.core.pattern_index import is_glob
from openavc.drivers.child_entities import child_id_text
from openavc.drivers.child_ids import coerce_child_local_id

DEVICE, GROUP, MACRO, VARIABLE = "device", "group", "macro", "variable"
PAGE, CONTROL, SCRIPT, IMAGE = "page", "control", "script", "image"
EVENT, CHILD, READING, COMMAND = "event", "child", "reading", "command"
CANCEL_GROUP = "cancel_group"

#: What is done with the name: read (or run), written, sent, listened for.
READ, WRITE, SEND, LISTEN = "read", "write", "send", "listen"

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

_KEY = re.compile(r"^(\$?)(device|var|ui)\.([^\s]+)$")
_EMBEDDED_KEY = re.compile(r"\$((?:device|var|ui)(?:\.[A-Za-z0-9_]+)+)")
_ASSET = "assets://"
_WORDS = 40


def in_words(element: Mapping[str, Any]) -> str:
    """A control as a person knows it: its label, its text, else its id."""
    words = " ".join(str(element.get("label") or element.get("text") or element["id"]).split())
    return words if len(words) <= _WORDS else words[:_WORDS].rstrip() + "…"


class Ref(NamedTuple):
    """One name. ``device`` and ``child_type`` say whose zone, reading or command it is."""

    kind: str
    name: str
    use: str = READ
    device: str = ""
    child_type: str = ""


@dataclass(frozen=True)
class Shape:
    """What the walk has to know of one device's driver: its child types with
    how each spells an id, and which parameters of each command take one."""

    child_types: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    child_params: Mapping[str, Mapping[str, str]] = field(default_factory=dict)

    @classmethod
    def of(cls, commands: Any, child_types: Any) -> Shape:
        """From a driver's ``commands`` and ``child_entity_types``."""
        types = {name: d for name, d in _mapping(child_types).items() if isinstance(d, Mapping)}
        params = {
            command: {
                name: p["child_type"] for name, p in _mapping(_mapping(definition).get("params")).items()
                if isinstance(p, Mapping) and p.get("type") == "child_id" and p.get("child_type") in types
            }
            for command, definition in _mapping(commands).items()
        }
        return cls(types, {command: found for command, found in params.items() if found})

    def child_text(self, child_type: str, value: Any) -> str | None:
        """A child's id as its state keys spell it, None when it is not one."""
        definition = self.child_types.get(child_type)
        if definition is None:
            return None
        local_id = coerce_child_local_id(dict(definition), value)
        return None if local_id is None else child_id_text(_mapping(definition.get("id_format")), local_id)


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


#: What each argument of a script call names, by its name (``core/collection_script``).
CallRoles = Callable[[Mapping[str, Any]], Mapping[str, Ref]]


def _names_nothing(call: Mapping[str, Any]) -> Mapping[str, Ref]:
    return {}


@dataclass
class References:
    """One walk. ``visit(ref, where)`` answers the name to write in its place;
    ``where`` is the control or step it was found in, in a person's words."""

    visit: Callable[[Ref, str], str]
    shape: Callable[[str], Shape] = lambda device: Shape()
    call_roles: CallRoles = _names_nothing

    # --- Names in a text ---

    def key(self, value: str, where: str, use: str = READ) -> str:
        """A state key, whole, or the text as it is when it is not one."""
        found = _KEY.match(value)
        if found is None:
            return value
        sigil, scope, rest = found.groups()
        parts = rest.split(".")
        if scope == "device":
            return f"{sigil}device.{self._device_key(parts, where, use)}"
        kind = VARIABLE if scope == "var" else CONTROL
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
            self.visit(Ref(READING, ".".join(rest), use, device), where)
            return rest
        self.visit(Ref(READING, ".".join([child_type, "*", *rest[2:]]), use, device), where)
        if is_glob(rest[1]):
            return rest
        return [child_type, self.visit(Ref(CHILD, rest[1], use, device, child_type), where), *rest[2:]]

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
        """A page's own images and every control on it."""
        self._walk({k: v for k, v in page.items() if k == "background"}, page.get("name") or page["id"])
        for element in page.get("elements") or []:
            self.control(element)

    def control(self, element: dict[str, Any]) -> None:
        self._walk(element, in_words(element))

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
        self.visit(Ref(COMMAND, command, device=device), where)
        if isinstance(params, dict):
            takes = self.shape(device).child_params.get(command, {})
            for name in params.keys() & takes.keys():
                params[name] = self.child(device, takes[name], params[name], where)
        return set()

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
        roles, params = self.call_roles(node), node.get("params")
        if isinstance(node.get("script"), str) and node["script"]:
            node["script"] = self.visit(Ref(SCRIPT, node["script"], child_type=str(node.get("function"))), where)
        for name in params.keys() & roles.keys() if isinstance(params, dict) else ():
            role = roles[name]
            if role.kind == CHILD:
                params[name] = self.child(role.device, role.child_type, params[name], where)
            else:
                params[name] = self.visit(role, where)
        return {"script"}

    def child(self, device: str, child_type: str, value: Any, where: str) -> Any:
        """A zone or channel given as a value: 2, "2" or "002", kept in the form it was in."""
        if isinstance(value, str) and value.startswith("$"):
            return value
        text = self.shape(device).child_text(child_type, value)
        if text is None:
            return value
        return as_written(value, text, self.visit(Ref(CHILD, text, device=device, child_type=child_type), where))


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
