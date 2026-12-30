"""The names in a script: found, and changed where they stand.

:class:`ScriptNames` finds each name in a script and rewrites it in place,
never by search and replace over the source: a device given to
``devices.send``, a state key, an event, a macro, an image, and a zone or
channel in a command's parameters. A device's id kept in a list or a table is
one too, in a script that hands ``devices`` something other than text. What
cannot be followed is said by its line (``ScriptNames.unclear``).

:func:`call_roles` reads what the arguments of a control's script call name.
Read by its source alone, never imported.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection_refs import CHILD, COMMAND, DEVICE, LISTEN, MACRO, READ, SEND, WRITE, Ref, References
from openavc.core.collection_script_part import ScriptUnreadable, callee, functions_in, parse, text_of

_KEY_IN_TEXT = re.compile(r"(?<![\w.])(?:device|var|system\.macro)\.[A-Za-z0-9_\-]+(?![\w{\-])")
#: The code an f-string runs, or a brace that is only text.
_CODE_IN_TEXT = re.compile(r"\{\{|\}\}|\{(?:[^{}]|\{[^{}]*\})*\}")
#: A key an f-string finishes as it runs, so its name is not written anywhere.
_KEY_BUILT = re.compile(r"(?<![\w.])(?:var|ui|system\.macro)\.\w*\{")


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
    """One ``devices.send``: its device as it is given, its command, and the
    parameters that are written out. ``more`` says there are others."""

    device: ast.expr | None
    command: str
    params: Mapping[str, ast.expr]
    more: bool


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
    written = zip(given.keys, given.values) if isinstance(given, ast.Dict) else ()
    params = {text_of(key) or "": value for key, value in written}
    return _Sent(_first(call), text_of(_argument(call, 1, "command")) or "", params, given is not None)


# --- What a call's arguments are ---


def call_roles(
    source: str, call: Mapping[str, Any], references: References, is_device: Callable[[str], bool],
) -> dict[str, Ref]:
    """What each argument of a control's script call names, by what the
    function does with it: hands it to ``devices``, puts it in a device's state
    key, or gives it to a command as a zone."""
    function = functions_in(source).get(str(call.get("function")))
    params = call.get("params")
    if function is None or not isinstance(params, Mapping):
        return {}
    roles = {
        name: Ref(DEVICE, params[name]) for name in _device_arguments(function) & params.keys()
        if isinstance(params[name], str) and is_device(params[name])
    }
    for name, device, child_type in _child_arguments(function, params, references):
        roles.setdefault(name, Ref(CHILD, str(params[name]), device=device, child_type=child_type))
    return roles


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


_BEFORE_A_CHILD = re.compile(r"^device\.([^.]+)\.([^.]+)\.$")


def _child_slots(
    node: ast.JoinedStr, params: Mapping[str, Any], references: References,
) -> Iterator[tuple[str, str, str]]:
    for name, before in _slots(node):
        found = _BEFORE_A_CHILD.match(before)
        if name in params and found:
            device = _given(found[1], params)
            if found[2] in references.shape(device).child_types:
                yield name, device, found[2]


def _given(text: str, params: Mapping[str, Any]) -> str:
    """``dsp``, or the argument ``{device_id}`` stands for."""
    return str(params.get(text[1:-1], "")) if text.startswith("{") else text


# --- The names in a script ---


@dataclass
class ScriptNames:
    """One script's names, found and rewritten through ``references``.

    ``is_device`` says which ids are devices, for one kept in a list. After
    :meth:`rewritten`, ``unclear`` holds the lines that build a name as they
    run, and ``pinned`` the zones (by device and child type) the script also
    reaches some other way, so they have to stay the ones it was written for.
    """

    source: str
    references: References
    is_device: Callable[[str], bool]
    where: str
    unclear: list[int] = field(default_factory=list)
    pinned: set[tuple[str, str]] = field(default_factory=set)

    def rewritten(self) -> str:
        tree = parse(self.source)
        self._roles: dict[int, Callable[[str], str]] = {}
        self._skip: set[int] = set()
        self._edits: list[tuple[int, int, str]] = []
        self._lists_devices = False
        self._starts = _line_starts(self.source)
        self._data = self.source.encode()
        for node in ast.walk(tree):
            self._note(node)
        for node in ast.walk(tree):
            self._read(node)
        for start, end, text in sorted(self._edits, reverse=True):
            self._data = self._data[:start] + text.encode() + self._data[end:]
        self.unclear = sorted(set(self.unclear))
        return self._data.decode()

    def _note(self, node: ast.AST) -> None:
        """What each call says its text is, before any of it is read."""
        for call in _calls_in(node):
            self._note_call(call)
        if _renames_the_api(node):
            self.unclear.append(node.lineno)
        elif isinstance(node, ast.JoinedStr):
            self._skip |= {id(inner) for inner in ast.walk(node) if inner is not node}
        elif isinstance(node, ast.Expr) and text_of(node.value) is not None:
            self._skip.add(id(node.value))

    def _note_call(self, call: ast.Call) -> None:
        name, first = callee(call), _first(call)
        owner = name.partition(".")[0]
        role = _role_of(name)
        if role is None or first is None:
            return
        if text_of(first) is not None:
            self._roles[id(first)] = lambda text: role(self, text)
        elif owner == "devices":
            self._lists_devices = True
        elif owner in ("macros", "events") and not isinstance(first, ast.JoinedStr):
            self.unclear.append(call.lineno)
        self._note_sent(_sent(call))

    def _note_sent(self, sent: _Sent | None) -> None:
        """The command a script sends, and the zones in its parameters: changed
        where they are written out, pinned where the script works them out."""
        device = text_of(sent.device) if sent else None
        if sent is None or not device or not sent.command:
            return
        self.references.visit(Ref(COMMAND, sent.command, device=device), self.where)
        for param, (child_type, use) in self.references.shape(device).takes(sent.command).items():
            value = sent.params.get(param)
            if isinstance(value, ast.Constant):
                self._child(value, Ref(CHILD, "", use, device, child_type))
            elif sent.more:
                self.pinned.add((device, child_type))

    def _child(self, node: ast.Constant, one: Ref) -> None:
        self._skip.add(id(node))
        new = self.references.child(one, node.value, self.where)
        if new != node.value:
            self._replace(node, repr(new))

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
        if self._lists_devices and self.is_device(text):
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
