"""THE walk of what a piece of a project names: its devices, macros, variables,
pages, controls, scripts, images, themes, events, and the zones and channels of a
device.

A collection (``core/collection/file``) is controls, pages, macros, variables
and scripts lifted out of one project and put in another. Saving one has to
find everything it names (``core/collection/save``); adding one has to rename
all of it (``core/collection/add``). Both go through this walk, so what is
found is what is renamed: ``References`` hands each name to ``visit`` as a
:class:`Ref` and writes what comes back in its place. A command is handed to
``tell`` whole, with its settings, and a value something reported is compared
with to ``shown`` (``core/collection/told``), since another make of device may
have another command for one value of a setting.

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
  function does with them (``core/collection/script``).

Words a person reads (``DISPLAY_FIELDS``) name nothing. The content is plain
JSON and is rewritten in place.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection.lists import Lists
from openavc.core.collection.names import (
    CANCEL_GROUP, CHILD, COMMAND, CONTROL, DEVICE, EVENT, FOREIGN, GROUP, IMAGE, LISTEN, MACRO, PAGE, PICK, READ,
    READING, SCRIPT, SEND, STATUS, THEME, VARIABLE, WRITE, Part, Ref, Shape, as_written, in_words, mapping,
)
from openavc.core.collection.picks import One, picked
from openavc.core.collection.told import Said, Shown, Told, as_text, is_written, shown_the_same, told_the_same
from openavc.core.condition_eval import VALUELESS_OPERATORS, canonical_operator
from openavc.core.not_connected import closed_name, is_open, open_name
from openavc.core.pattern_index import is_glob
from openavc.ui.matrix_inference import is_source_param

#: The fields that hold an id, and what each names.
ID_FIELDS = {
    "device": DEVICE, "group": GROUP, "macro": MACRO, "page": PAGE, "container": CONTROL,
    "target_page": PAGE, "default_page": PAGE, "theme_id": THEME,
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
#: Each field that names a reading, the one beside it that holds a value it is compared with, and the one that says how.
_COMPARED = (("key", "value", "operator"), ("state_key", "state_value", "state_operator"), ("toggle_key", "toggle_value", ""))
#: What a look has for each value of its reading.
_LOOKS = ("states", "map", "style_map")
_ASSET = "assets://"
#: What each argument of a script call names, by its name, given the call and
#: the walk it is met in (``core/collection/script.call_roles``).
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
    #: The command to write in the place of one, None for one that is not set
    #: yet: it is written as open, with what it was given as it is.
    tell: Callable[[Told, str], Said | None] = told_the_same
    #: The value to write in the place of one a reading is compared with.
    shown: Callable[[Shown, str], Any] = shown_the_same
    #: The child entity to write in the place of one, in the form its device takes, given how it was written and how a state key spells it.
    child_form: Callable[[Ref, Any, str, str], Any] = lambda one, value, text, new: as_written(value, text, new)
    #: Whether what a reading says is one of the device's child entities, and not its word for none of them.
    is_child: Callable[[Ref], bool] = lambda child: True
    #: Told of each child entity something is read of, with what: ``zone.*.level``.
    child_read: Callable[[Ref, str], None] = lambda child, reading: None
    #: Told of each command given to a device group, by the group's id.
    to_group: Callable[[Told, str], None] = lambda told, where: None
    #: The kind and id of what is being read, and the control itself when it is one.
    at: tuple[str, str] = ("", "")
    #: The function that is being read, of a script.
    inside: str = ""
    element: Mapping[str, Any] = field(default_factory=dict)
    #: What was said of the commands that send what the control being read lists, by their place in it.
    _said: dict[int, Said | None] = field(default_factory=dict)
    #: The zones the control being read picks from, by device, type and id:
    #: showing one of those as well (what is on each output) does not work it.
    _picks: set[One] = field(default_factory=set)

    @property
    def part(self) -> Part:
        """What is being read: of a script, the function."""
        kind, id_ = self.at
        return Part(kind, f"{id_}:{self.inside}" if self.inside else id_)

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
        if new[1:2] != ["*"]:
            return new  # the device's own, or of one child entity whichever this was
        if is_glob(rest[1]):
            return [new[0], rest[1], *new[2:]]
        if (device, child_type, rest[1]) in self._picks:
            use = PICK
        child = Ref(CHILD, rest[1], use, device, child_type)
        self.child_read(child, ".".join([child_type, "*", *rest[2:]]))
        name = self.visit(child, where)
        return [new[0], rest[1] if is_open(new[0]) else name, *new[2:]]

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
        """A page's own images and theme, what its own code is let use, and every control on it."""
        self.at, name = (PAGE, page["id"]), page.get("name") or page["id"]
        self._granted(page, name)
        self._walk({k: v for k, v in page.items() if k == "background"}, name)
        if page.get("theme_id"):
            page["theme_id"] = self.visit(Ref(THEME, page["theme_id"]), name)
        for element in page.get("elements") or []:
            self.control(element)

    def control(self, element: dict[str, Any]) -> None:
        self.at, self.element = (CONTROL, element["id"]), element
        where = in_words(element)
        lists = Lists(self, element, where)
        self._picks = picked(element, self.shape) | {
            (one.device, one.child_type, self.shape(one.device).child_text(one.child_type, value)) for one, value in lists.children()
        }
        self._said = lists.write()
        self._granted(element, where)
        self._walk(element, where)
        self._picks, self._said, self.element = set(), {}, {}

    def theme(self, theme: dict[str, Any]) -> None:
        """A theme's own images. Everything else in it is how it looks."""
        self.at = THEME, str(theme.get("id"))
        self._images(theme, str(theme.get("name") or theme.get("id")))

    def _images(self, node: Any, where: str) -> None:
        for name, value in list(node.items() if isinstance(node, dict) else enumerate(node)):
            if isinstance(value, (dict, list)):
                self._images(value, where)
            elif isinstance(value, str) and value.startswith(_ASSET):
                node[name] = self.text(value, where)

    def _granted(self, holder: dict[str, Any], where: str) -> None:
        """The devices and variables a custom control's code is let use."""
        grant = mapping(holder.get("grant"))
        for name, kind in (("devices", DEVICE), ("variables", VARIABLE)):
            for id_ in grant.get(name) or ():
                self.visit(Ref(kind, id_), where)

    def macro(self, macro: dict[str, Any]) -> None:
        self.at = MACRO, macro["id"]
        name = macro.get("name") or macro["id"]
        if macro.get("cancel_group"):
            macro["cancel_group"] = self.visit(Ref(CANCEL_GROUP, macro["cancel_group"]), name)
        for number, step in enumerate(macro.get("steps") or [], 1):
            self._walk(step, f"{name} (step {number})")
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
        self.at, where = (VARIABLE, variable["id"]), variable.get("label") or variable["id"]
        one, held = self.reading_of(variable.get("source_key")), mapping(variable.get("source_map"))
        if one is not None and held:
            variable["source_map"] = self._looks(held, one, where)
        if variable.get("source_key"):
            variable["source_key"] = self.key(variable["source_key"], where)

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
        ``{"key": "device.tv.input", "value": "hdmi1"}``, and the looks a
        control has for each."""
        for key, value, operator in _COMPARED:
            one = self.reading_of(node.get(key))
            if one is not None and canonical_operator(node.get(operator)) in VALUELESS_OPERATORS:
                new = self._look_for_any(node[operator], one, where)
                node |= {} if new is None else {operator: "eq", value: new}
            elif one is not None:
                self._compare(node, one._replace(value=value), where)

    def reading_of(self, key: Any) -> Shown | None:
        """The reading a key names, a child entity's without which one."""
        found = _DEVICE_KEY.match(key) if isinstance(key, str) else None
        if found is None:
            return None
        device, parts = found[1], found[2].split(".")
        if len(parts) > 1 and parts[0] in self.shape(device).child_types:
            parts[1] = "*"
        return Shown(device, ".".join(parts), None)

    def shown_by(self, control: Mapping[str, Any]) -> Shown | None:
        """What a device reports that a control shows as its value."""
        show = mapping(mapping(control.get("bindings")).get("show"))
        return self.reading_of(mapping(show.get("value")).get("key"))

    def _look_for_any(self, operator: str, one: Shown, where: str) -> Any:
        """What stands for a condition with no value, that the reading is on or
        is not: the word it says so with there, None where it needs none."""
        new = self.shown(one._replace(value=canonical_operator(operator) == "truthy", is_any=True), where)
        return None if isinstance(new, bool) else new

    def _compare(self, node: dict[str, Any], one: Shown, where: str) -> None:
        """Each value beside a key, which is under the name ``one`` has for its value."""
        places = [(node, one.value)]
        if one.value == "value":
            places += [(mapping(node.get("condition")), "equals"), (node, "default_state")]
            node |= {name: self._looks(looks, one, where) for name in _LOOKS if (looks := mapping(node.get(name)))}
        for holder, name in places:
            if is_written(holder.get(name)):
                holder[name] = self.compared(one._replace(value=holder[name]), where)

    def compared(self, one: Shown, where: str) -> Any:
        """A value a reading is compared with: a child entity, where that is what the reading says."""
        child_type = self.shape(one.device).child_readings.get(one.reading, "")
        child = Ref(CHILD, "", PICK, one.device, child_type)
        return self.child(child, one.value, where) if self._says_one(child, one.value) else self.shown(one, where)

    def _says_one(self, child: Ref, value: Any) -> bool:
        """Whether a value is one of the child entities ``child`` is the type of."""
        shape = self.shape(child.device)
        if child.child_type not in shape.child_types or is_open(value):
            return child.child_type in shape.child_types
        text = shape.child_text(child.child_type, value)
        return bool(text) and self.is_child(child._replace(name=text))

    def _looks(self, looks: Mapping[str, Any], one: Shown, where: str) -> dict[str, Any]:
        """What a look has for each value. Two that are now the same keep the
        first, and the other under the name it had."""
        found: dict[str, Any] = {}
        for value, look in looks.items():
            new = as_text(self.compared(one._replace(value=value), where))
            found.setdefault(value if new in found else new, look)
        return found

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
        device, command = node.get("device"), node.get("command")
        if not isinstance(device, str) or not isinstance(command, str):
            return set()
        params = mapping(node.get("params"))
        named = {
            name: self._given(name, Ref(CHILD, "", use, device, child_type), params[name], where)
            for name, (child_type, use) in self.shape(device).takes(command).items() if name in params
        }
        said = self._said[id(node)] if id(node) in self._said else self.tell(Told(device, command, params), where)
        node["command"] = said.command if said else open_name(command)
        if said is None:
            return set()
        if isinstance(node.get("params"), dict) or said.values:
            held = {**params, **named}
            node["params"] = {**{new: held[name] for name, new in said.names.items() if name in held}, **said.values}
        return set()

    def _given(self, name: str, one: Ref, value: Any, where: str) -> Any:
        """A child entity a command is given, as its setting called ``name``."""
        text = self.shape(one.device).child_text(one.child_type, value)
        if is_source_param(name) and (one.device, one.child_type, text) in self._picks:
            one = one._replace(use=PICK)
        return self.child(one, value, where)

    def _group_command(self, node: dict[str, Any], where: str) -> set[str]:
        if isinstance(node.get("group"), str) and isinstance(node.get("command"), str):
            self.visit(Ref(COMMAND, node["command"], device=node["group"], child_type=GROUP), where)
            self.to_group(Told(node["group"], node["command"], mapping(node.get("params"))), where)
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
        """A child entity given as a value, 2, "2" or "002", kept in the form
        it was in, or in the one its device takes, also while it is not
        connected. ``one`` says whose it is and how it is used."""
        shape = self.shape(one.device)
        if one.child_type not in shape.child_types:
            return value
        name, value = shape.opened(one.child_type, value)
        text = shape.child_text(one.child_type, value) or (name and closed_name(name))
        if not text:
            return value
        one = one._replace(name=name or text)
        new = self.visit(one, where)
        return shape.left_open(one.child_type, new, value, text) if is_open(new) else self.child_form(one, value, text, new)


_ACTIONS: dict[Any, Callable[[References, dict[str, Any], str], set[str]]] = {
    "device.command": References._command,
    "group.command": References._group_command,
    "state.set": References._state_set,
    "event.emit": References._emit,
    "help.request": References._help,
    "script.call": References._call,
}
