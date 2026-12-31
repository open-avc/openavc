"""The names in a script: found, and changed where they stand.

:class:`ScriptNames` finds each name in a script and rewrites it in place,
never by search and replace over the source: a device given to
``devices.send``, a state key, an event, a macro, an image, and a zone or
channel in a command's parameters. A device's id kept in a list or a table is
one too, in a script that hands ``devices`` something other than text. What
cannot be followed is said by its line (``ScriptNames.unclear``).

:func:`to_check` says so in words, and :func:`call_roles` reads what the arguments of a control's script call name.
Read by its source alone, never imported.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection_choice import Check
from openavc.core.collection_names import CHILD, DEVICE, LISTEN, MACRO, READ, SCRIPT, SEND, WRITE, Ref, Shape
from openavc.core.collection_refs import References
from openavc.core.collection_script_given import given_by_a_control, set_once
from openavc.core.collection_script_part import ScriptUnreadable, callee, functions_in, parse, text_of
from openavc.core.collection_told import Said, Told, is_written
from openavc.core.not_connected import open_name

#: A key in an f-string, whole where all of it is written out.
_KEY_IN_TEXT = re.compile(
    r"(?<![\w.])(?:device|var|system\.macro)\.[A-Za-z0-9_\-]+(?:(?:\.[A-Za-z0-9_\-]+)+(?![\w.{\-]))?(?![\w{\-])",
)
#: The code an f-string runs, or a brace that is only text.
_CODE_IN_TEXT = re.compile(r"\{\{|\}\}|\{(?:[^{}]|\{[^{}]*\})*\}")
#: A key an f-string finishes as it runs, so its name is not written anywhere.
_KEY_BUILT = re.compile(r"(?<![\w.])(?:var|ui|system\.macro)\.\w*\{")

_COMMA_AFTER = re.compile(rb"\s*,\s*")

#: The start of a key, with the rest to be put after it.
_KEY_BEGUN = re.compile(r"(?:device|var|ui|system\.macro)\.(?:[\w\-]+\.)*$")


# --- The words that may be a name ---

_WORD = re.compile(r"[\w-]+")


def words_in(source: str) -> frozenset[str]:
    """Each word a script may give as a name some way that cannot be followed:
    kept in a list or a table, or put together from pieces. The words of its
    texts, those written for a person (with a space in them) left out, or every
    word of a script that cannot be read."""
    try:
        tree = parse(source)
    except ScriptUnreadable:
        return frozenset(_WORD.findall(source))
    texts = [text for node in ast.walk(tree) if (text := text_of(node)) is not None]
    return frozenset(word for text in texts if not any(map(str.isspace, text)) for word in _WORD.findall(text))


# --- One call ---


def _argument(call: ast.Call, place: int, name: str) -> ast.expr | None:
    """A call's argument, given by its place or by its name."""
    if len(call.args) > place:
        return call.args[place]
    return next((k.value for k in call.keywords if k.arg == name), None)


def _first(call: ast.Call) -> ast.expr | None:
    """What a scripting call is about: a device, a key, an event, a macro."""
    named = {"device_id", "key", "event", "macro_id", "pattern", "prefix"}
    return call.args[0] if call.args else next((k.value for k in call.keywords if k.arg in named), None)


@dataclass(frozen=True)
class _Sent:
    """One ``devices.send``: its device and its command as they are given, and
    the parameters that are written out, each with where it is ``named`` in the
    dict they are ``given`` in. ``more`` says there are others, and ``lead`` is
    what a dict put after the command starts with."""

    device: ast.expr | None
    said: ast.expr | None
    params: Mapping[str, ast.expr]
    named: Mapping[str, ast.expr]
    given: ast.expr | None
    more: bool
    lead: str

    @property
    def command(self) -> str:
        return text_of(self.said) or ""


def _calls_in(node: ast.AST) -> Iterator[ast.Call]:
    """A call, and each it is handed to make later: ``after(600, macros.start,
    "off")`` starts that macro as ``macros.start("off")`` does."""
    if not isinstance(node, ast.Call):
        return
    yield node
    for place, given in enumerate(node.args):
        if isinstance(given, (ast.Attribute, ast.Name)):
            later = ast.Call(func=given, args=node.args[place + 1:], keywords=[])
            if _role_of(callee(later)) is not None:
                yield ast.copy_location(later, node)


def _role_of(name: str) -> Callable[[ScriptNames, str], str] | None:
    return _CALLS.get(name) or _CALLS.get(name.partition(".")[0] + ".")


def _sent(call: ast.Call) -> _Sent | None:
    if callee(call) != "devices.send":
        return None
    given = _argument(call, 2, "params")
    written = list(zip(given.keys, given.values)) if isinstance(given, ast.Dict) else []
    params = {text_of(key) or "": value for key, value in written}
    named = {text_of(key) or "": key for key, _ in written if key is not None}
    more = given is not None and ("" in params or not isinstance(given, ast.Dict))
    said = _argument(call, 1, "command")
    return _Sent(_first(call), said, params, named, given, more, "" if said in call.args else "params=")


#: What stands for a setting a script works out: no value to read.
_WORKS_OUT = "$"


def _written_in(sent: _Sent) -> list[ast.expr]:
    """The values that are written out."""
    return [node for node in sent.params.values() if isinstance(node, ast.Constant) and is_written(node.value)]


def _told(sent: _Sent, device: str) -> Told:
    params = {name: node.value if isinstance(node, ast.Constant) else _WORKS_OUT for name, node in sent.params.items() if name}
    return Told(device, sent.command, params, kept=sent.more)


# --- What a call's arguments are ---


def call_roles(
    source: str, call: Mapping[str, Any], references: References, is_device: Callable[[str], bool],
) -> dict[str, Ref]:
    """What each argument of a control's script call names, by what the
    function does with it: hands it to ``devices``, puts it in a device's state
    key, or gives it to a command as a zone. Each command the function sends to
    a device it is given is visited, as one that device has to have."""
    function = functions_in(source).get(str(call.get("function")))
    params = call.get("params")
    if function is None or not isinstance(params, Mapping):
        return {}
    roles = {
        name: Ref(DEVICE, params[name]) for name in _device_arguments(function) & params.keys()
        if isinstance(params[name], str) and is_device(params[name])
    }
    for command, device in _commands_given_a_device(function, params):
        if is_device(device):
            references.tell(Told(device, command, {}, kept=True), "")
    for name, device, child_type in _child_arguments(function, params, references):
        roles.setdefault(name, Ref(CHILD, str(params[name]), device=device, child_type=child_type))
    return roles


def _commands_given_a_device(function: ast.AST, params: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    for node in ast.walk(function):
        for call in _calls_in(node):
            sent = _sent(call)
            if sent and sent.command:
                yield sent.command, str(params.get(getattr(sent.device, "id", ""), ""))


def _device_arguments(function: ast.AST) -> set[str]:
    found = {"device", "device_id"}
    for node in ast.walk(function):
        for call in _calls_in(node):
            first = _first(call) if callee(call).startswith("devices.") else None
            found |= {first.id} if isinstance(first, ast.Name) else set()
        if isinstance(node, ast.JoinedStr):
            found |= {name for name, before in _slots(node) if before.endswith("device.")}
    return found


def _slots(node: ast.JoinedStr) -> Iterator[tuple[str, str]]:
    """Each plain name in an f-string, with the text before it, a name before that as ``{name}``."""
    before = ""
    for value in node.values:
        if isinstance(value, ast.FormattedValue):
            name = value.value.id if isinstance(value.value, ast.Name) else ""
            if name:
                yield name, before
            before += "{" + name + "}"
        else:
            before += text_of(value) or ""


def _child_arguments(
    function: ast.AST, params: Mapping[str, Any], references: References,
) -> Iterator[tuple[str, str, str]]:
    for node in ast.walk(function):
        for call in _calls_in(node):
            yield from _sent_arguments(call, params, references)
        if isinstance(node, ast.JoinedStr):
            yield from _child_slots(node, params, references)


def _sent_arguments(
    call: ast.Call, params: Mapping[str, Any], references: References,
) -> Iterator[tuple[str, str, str]]:
    """Each argument a ``devices.send`` gives a command as its zone or channel."""
    sent = _sent(call)
    if sent is None:
        return
    named = isinstance(sent.device, ast.Name)
    device = str(params.get(sent.device.id, "")) if named else text_of(sent.device) or ""
    for param, child_type in references.shape(device).child_params.get(sent.command, {}).items():
        value = sent.params.get(param)
        if isinstance(value, ast.Name) and value.id in params:
            yield value.id, device, child_type


_BEFORE_A_CHILD = re.compile(r"(?<![\w.])device\.([^.]+)\.([^.]+)\.$")


def _child_slots(
    node: ast.JoinedStr, params: Mapping[str, Any], references: References,
) -> Iterator[tuple[str, str, str]]:
    for name, before in _slots(node):
        found = _BEFORE_A_CHILD.search(before)
        if name in params and found:
            device = _given(found[1], params)
            if found[2] in references.shape(device).child_types:
                yield name, device, found[2]


def _given(text: str, params: Mapping[str, Any]) -> str:
    """``dsp``, or the argument ``{device_id}`` stands for."""
    return str(params.get(text[1:-1], "")) if text.startswith("{") else text


# --- The names in a script ---


@dataclass
class _Loose:
    """Devices a script does not write where it uses them: each such place, the
    ids found in its lists and tables, and the zones it reaches on them and the
    commands it sends them."""

    devices: list[ast.expr] = field(default_factory=list)
    listed: set[str] = field(default_factory=set)
    reached: list[Callable[[Shape], list[str]]] = field(default_factory=list)
    sent: set[str] = field(default_factory=set)


@dataclass
class ScriptNames:
    """One script's names, found and rewritten through ``references``.

    ``is_device`` says which ids are devices, for one kept in a list, and
    ``called`` what a function of it is for, in words (empty for what is in
    none: ``core/collection_runs``). After
    :meth:`rewritten`, ``unclear`` holds the lines that name something no one
    can tell from the script, and ``pinned`` the zones (by device and child
    type) the script also reaches some other way, so they have to stay the
    ones it was written for.
    """

    source: str
    references: References
    is_device: Callable[[str], bool]
    called: Callable[[str], str]
    unclear: list[int] = field(default_factory=list)
    pinned: set[tuple[str, str]] = field(default_factory=set)

    def rewritten(self) -> str:
        tree = parse(self.source)
        self._roles: dict[int, Callable[[str], str]] = {}
        self._skip: set[int] = set()
        self._edits: list[tuple[int, int, str]] = []
        self._loose = _Loose()
        self._set_once, self._given = set_once(tree), given_by_a_control(tree)
        self._starts = _line_starts(self.source)
        self._data = self.source.encode()
        self._inside = {id(node): function.name for function in _functions(tree) for node in ast.walk(function)}
        for node in ast.walk(tree):
            self._go_to(node)
            self._note(node)
        for node in ast.walk(tree):
            self._go_to(node)
            self._read(node)
        self.references.inside = ""
        for start, end, text in sorted(self._edits, reverse=True):
            self._data = self._data[:start] + text.encode() + self._data[end:]
        self._settle_loose()
        self.unclear = sorted(set(self.unclear))
        return self._data.decode()

    def _go_to(self, node: ast.AST) -> None:
        self.references.inside = self._inside.get(id(node), "")

    @property
    def where(self) -> str:
        return self.called(self.references.inside)

    def _note(self, node: ast.AST) -> None:
        """What each call says its text is, before any of it is read."""
        for call in _calls_in(node):
            self._note_call(call)
        if _renames_the_api(node) or _joins_a_key(node):
            self.unclear.append(node.lineno)
        elif isinstance(node, ast.JoinedStr):
            self._skip |= {id(inner) for inner in ast.walk(node) if inner is not node}
            self._note_pieced(node)
        elif isinstance(node, ast.Expr) and text_of(node.value) is not None:
            self._skip.add(id(node.value))

    def _written(self, node: ast.expr | None) -> ast.expr | None:
        """What a name set once at the top stands for, or the node itself."""
        return self._set_once.get(node.id, node) if isinstance(node, ast.Name) else node

    def _note_call(self, call: ast.Call) -> None:
        name, first = callee(call), self._written(_first(call))
        owner = name.partition(".")[0]
        role = _role_of(name)
        if role is None or first is None:
            return
        if owner == "devices":
            self._note_device(first)
        elif text_of(first) is not None:
            self._roles[id(first)] = lambda text: role(self, text)
        elif isinstance(first, _WORKED_OUT.get(owner, ast.Call)):
            self.unclear.append(call.lineno)
        self._note_sent(_sent(call))

    def _note_device(self, node: ast.expr) -> str:
        """Something the script uses as a device: its id, empty for one of a
        list, a table or an argument."""
        written = self._written(node)
        device = text_of(written)
        if device is None:
            self._loose.devices.append(node)
            return ""
        self._roles[id(written)] = self._device
        return device

    def _note_sent(self, sent: _Sent | None) -> None:
        """The command a script sends, and the zones in its parameters: changed
        where they are written out, pinned where the script works them out."""
        if sent is None or not sent.command:
            return
        device = text_of(self._written(sent.device))
        if not device:
            self._loose.reached.append(lambda shape: [t for _, t, _ in self._children_sent(sent, shape)])
            self._loose.sent |= {sent.command} if id(sent.device) not in self._given else set()
            return
        self._skip |= {id(node) for node in (sent.said, *sent.named.values(), *_written_in(sent))}
        carried = self._carried(sent, self.references.tell(_told(sent, device), self.where))
        self._note_children(sent, device, {id(node) for name, node in sent.params.items() if name in carried})

    def _carried(self, sent: _Sent, said: Said | None) -> Collection[str]:
        """Write a command as it is there, or as one that is not set. Answers
        the settings that go along."""
        if said is not None and self._write(sent, said):
            return said.names
        self._requote(sent.said, open_name(sent.command))
        return ()

    def _note_children(self, sent: _Sent, device: str, carried: set[int]) -> None:
        """Each child entity a command is sent: written as it is there when its
        setting is ``carried`` over, pinned where the script works it out."""
        for value, child_type, use in self._children_sent(sent, self.references.shape(device)):
            if not isinstance(value, ast.Constant):
                self.pinned.add((device, child_type))
                continue
            self._skip.add(id(value))
            new = self.references.child(Ref(CHILD, "", use, device, child_type), value.value, self.where)
            if id(value) in carried and new != value.value:
                self._replace(value, repr(new))

    def _write(self, sent: _Sent, said: Said) -> bool:
        """Write a command as it is there: its name, its settings' names, a
        setting it has besides, and none of one it does not have. Answers
        whether it was, which is all of it or nothing: a setting that is worked
        out may do something else too, so it is never taken out."""
        dropped = [name for name in sent.named if name and name not in said.names]
        if not all(isinstance(sent.params[name], ast.Constant) for name in dropped):
            return False
        self._requote(sent.said, said.command)
        for name in sent.named.keys() & said.names.keys():
            self._requote(sent.named[name], said.names[name])
        for name in dropped:
            self._drop(sent, name)
        more = ", ".join(f"{name!r}: {value!r}" for name, value in said.values.items())
        self._put(sent, more, ", " if len(dropped) < len(sent.named) else "")
        return True

    def _requote(self, node: Any, new: str) -> None:
        if new != node.value:
            self._replace(node, self._requoted(node, new))

    def _drop(self, sent: _Sent, name: str) -> None:
        """Take a setting out of the dict it is in, with the comma after it."""
        start, end = self._span(sent.named[name])[0], self._span(sent.params[name])[1]
        after = _COMMA_AFTER.match(self._data, end)
        self._edits.append((start, after.end() if after else end, ""))

    def _put(self, sent: _Sent, more: str, between: str) -> None:
        """Give it settings it did not have, before those it keeps."""
        if not more:
            return
        if sent.given is None:
            end = self._span(sent.said)[1]
            self._edits.append((end, end, f", {sent.lead}{{{more}}}"))
        else:
            first = self._span(sent.given)[0] + 1
            self._edits.append((first, first, more + between))

    def _children_sent(self, sent: _Sent, shape: Shape) -> Iterator[tuple[ast.expr | None, str, str]]:
        """Each zone a command is sent, as it is given, with its type and its
        use, those a control gives left out: its call is where they are."""
        for param, (child_type, use) in shape.takes(sent.command).items():
            value = sent.params.get(param)
            is_sent = param in sent.params or sent.more
            if is_sent and id(value) not in self._given:
                yield value, child_type, use

    def _note_pieced(self, node: ast.JoinedStr) -> None:
        """The device and the zone an f-string puts in a key: ``device.{AMP}.power``,
        ``device.amp.zone.{n}.level``."""
        for before, piece, after in _pieces(node):
            if before.endswith("device."):
                self._note_key(self._note_device(piece), after.lstrip(".").partition(".")[0])
            elif (found := _BEFORE_A_CHILD.search(before)) and id(piece) not in self._given:
                self._note_key(found[1], found[2])

    def _note_key(self, device: str, child_type: str) -> None:
        """A key with a zone in it that nothing can follow."""
        reached = lambda shape: [child_type] if child_type in shape.child_types else []  # noqa: E731
        if device:
            self.pinned |= {(device, one) for one in reached(self.references.shape(device))}
        else:
            self._loose.reached.append(reached)

    def _settle_loose(self) -> None:
        """What is known once the whole script is read: a device from a list
        changes with the list, and its zones stay. One from nowhere is unclear."""
        self.unclear += [node.lineno for node in self._loose.devices if not self._is_known(node)]
        for device in self._loose.listed:
            self._settle_listed(device)

    def _is_known(self, node: ast.expr) -> bool:
        """Whether a device is one a control gives, or one of a list."""
        looked_up = isinstance(node, (ast.Name, ast.Subscript, ast.Attribute)) and bool(self._loose.listed)
        return looked_up or id(node) in self._given

    def _settle_listed(self, device: str) -> None:
        shape = self.references.shape(device)
        self.pinned |= {(device, child_type) for reached in self._loose.reached for child_type in reached(shape)}
        for command in sorted(self._loose.sent):
            self.references.tell(Told(device, command, {}, kept=True), self.where)

    def _read(self, node: ast.AST) -> None:
        if id(node) in self._skip:
            return
        if isinstance(node, ast.JoinedStr):
            self._read_pieced(node)
        elif text_of(node) is not None:
            self._read_text(node)

    def _read_text(self, node: Any) -> None:
        role = self._roles.get(id(node)) or self._plain
        new = role(node.value)
        if new != node.value:
            self._replace(node, self._requoted(node, new))

    def _plain(self, text: str) -> str:
        """Text no call explains: a device's id in a list, a key, an image, or just text."""
        if self._loose.devices and self.is_device(text):
            self._loose.listed.add(text)
            return self.references.visit(Ref(DEVICE, text), self.where)
        return self.references.text(text, self.where)

    def _read_pieced(self, node: ast.JoinedStr) -> None:
        """An f-string: the ids written out in it. One it builds is unclear."""
        start, end = self._span(node)
        old = self._data_at(start, end)
        code = [found.span() for found in _CODE_IN_TEXT.finditer(old)]

        def renamed(found: re.Match[str]) -> str:
            """In the code only a quoted one is a key: ``{device.id}`` is the script's own variable."""
            in_code = any(first < found.start() < last for first, last in code)
            own = in_code and old[found.start() - 1] not in "'\""
            return found[0] if own else self.references.key(found[0], self.where)

        new = _KEY_IN_TEXT.sub(renamed, old)
        if _KEY_BUILT.search(old):
            self.unclear.append(node.lineno)
        if new != old:
            self._edits.append((start, end, new))

    def _requoted(self, node: Any, new: str) -> str:
        """The text with its own quotes, or plain ones when the change does not fit them."""
        old = self._data_at(*self._span(node))
        text = old.replace(node.value, new)
        try:
            return text if ast.literal_eval(text) == new else repr(new)
        except (ValueError, SyntaxError):
            return repr(new)

    def _replace(self, node: Any, text: str) -> None:
        self._edits.append((*self._span(node), text))

    def _span(self, node: Any) -> tuple[int, int]:
        return (self._starts[node.lineno - 1] + node.col_offset,
                self._starts[node.end_lineno - 1] + node.end_col_offset)

    def _data_at(self, start: int, end: int) -> str:
        return self._data[start:end].decode()

    def _device(self, text: str) -> str:
        return self.references.visit(Ref(DEVICE, text), self.where)

    def _macro(self, text: str) -> str:
        return self.references.visit(Ref(MACRO, text), self.where)


def _functions(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    return [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]


#: The most of a line that is shown.
_LINE_SHOWN = 80


def to_check(names: ScriptNames, script: str, called: Callable[[str], str]) -> list[Check]:
    """What a script keeps as it is written in every project, once it has been
    read (:meth:`ScriptNames.rewritten`). ``called`` is a device's name."""
    notes = [
        f"This script works out which {child_type.replace('_', ' ')} of {called(device)} it uses. Check in it that it is the right one."
        for device, child_type in sorted(names.pinned)
    ]
    if names.unclear:
        many, line = len(names.unclear), names.source.splitlines()[names.unclear[0] - 1].strip()[:_LINE_SHOWN]
        notes.append(
            f"OpenAVC cannot tell what this line uses, so it stays as written: {line}" if many == 1 else
            f"OpenAVC cannot tell what {many} of its lines use, so they stay as written. The first is: {line}"
        )
    return [Check(f"{script}.py", note, SCRIPT, script) for note in notes]


def _pieces(node: ast.JoinedStr) -> Iterator[tuple[str, ast.expr, str]]:
    """Each piece an f-string puts in as it runs, with the text on either side."""
    texts = ["", *(text_of(value) or "" for value in node.values), ""]
    for place, value in enumerate(node.values, 1):
        if isinstance(value, ast.FormattedValue):
            yield texts[place - 1], value.value, texts[place + 1]


def _joins_a_key(node: ast.AST) -> bool:
    """``"device." + name``: a key put together from pieces."""
    return isinstance(node, ast.BinOp) and bool(_KEY_BEGUN.match(text_of(node.left) or ""))


def _renames_the_api(node: ast.AST) -> bool:
    """``import openavc`` or ``devices as d``: its calls are written another way, and are not followed."""
    if isinstance(node, ast.Import):
        return any(a.name.partition(".")[0] == "openavc" for a in node.names)
    return isinstance(node, ast.ImportFrom) and node.module == "openavc" and any(a.asname for a in node.names)


def _line_starts(source: str) -> list[int]:
    """Where each line starts, in bytes, which is how a node's column counts."""
    starts = [0]
    for line in source.encode().splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    return starts


def _key(use: str) -> Callable[[ScriptNames, str], str]:
    return lambda names, text: names.references.key(text, names.where, use)


def _event(use: str) -> Callable[[ScriptNames, str], str]:
    return lambda names, text: names.references.event(text, names.where, use)


#: What each kind of call is given when nothing can follow it: a macro or an
#: event some other way than written out, a key another call answers.
_NOT_WRITTEN = (ast.Name, ast.Attribute, ast.Subscript, ast.BinOp, ast.IfExp, ast.Call)
_WORKED_OUT = {"macros": _NOT_WRITTEN, "events": _NOT_WRITTEN}

#: What the first argument of each scripting call names.
_CALLS: dict[str, Callable[[ScriptNames, str], str]] = {
    "devices.": ScriptNames._device,
    "macros.": ScriptNames._macro,
    "events.": _event(LISTEN),
    "events.emit": _event(SEND),
    "on_event": _event(LISTEN),
    "on_state_change": _key(LISTEN),
    "state.set": _key(WRITE),
    "state.delete": _key(WRITE),
    "state.": _key(READ),
}
