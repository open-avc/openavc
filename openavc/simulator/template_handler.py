"""A simulator: section's template text: a ``command_handlers`` entry with a
``receive:`` (or ``match:``) pattern and ``set_state:`` / ``respond:`` text
instead of a script, how its placeholders fill, and THE ``{state.key}``
placeholder every template the simulator sends is filled with.

A template says ``{N}`` for the line's capture group N and ``{state.key}``
for a value the device holds, written in the device's own numbers (the
caller's ``to_wire``), as every other reply the simulator sends is. The
groups fill first, then the state references found in the result, so a
capture that reads like a reference is filled too. A group that did not
match is empty up to the last group that did and stays as written after it;
``{0}`` and a reference to a key the device does not hold stay as written.

``{state.<text>}`` names the key ``<text>`` when the device holds it whole;
otherwise what follows the text's first colon is a format spec for the key
before it (``{state.level:03d}``), rendered as ``formatted`` renders one: a
boolean as 0 / 1, a numeric string as its number, the value as text when the
spec does not apply. A key holding a colon (a child's text id) is read whole
first, so it fills as it always has. A ``notifications:`` message names other
values with the same token, filled by the same ``fill_state`` from the
device's state read in its own numbers (``InWire``, ``push_channels``), and the simulator validator reads both kinds with
``state_ref`` against the keys the simulator holds, so what it says is
missing is what the simulator leaves as written.

A ``set_state:`` value with a placeholder in it carries the device's own
number, which the caller reads back to the real value; one without is the
author's, stored as written. The writes are made in the order the section
lists them, each one filled after the one before it is stored, so a later
value can read an earlier one, and the ``respond:`` text is filled after them
all.

A message sent on a line connection names bytes as a command's ``send:`` does:
an escape its author typed (``\\x03``, ``\\xFE``) is the byte
(``binary_helpers.encode_escape_sequences``), and a value filled into it is
sent as it is, a backslash included (``value_as_it_is``). ``reply_bytes`` is a
``respond:`` template's; an HTTP body, and an event's text, are as written.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Container, Iterator, Mapping
from typing import Any

from openavc.drivers.pattern_fill import FORMAT_REFUSALS
from openavc.transport.binary_helpers import encode_escape_sequences

#: A capture group in a template's text (``{1}``). The simulator fills groups
#: 1 up to the last that matched; the validator's capture check reads with it.
CAPTURE_TOKEN = re.compile(r"\{(\d+)\}")
#: Another value the device holds (``{state.key}``, ``{state.key:spec}``);
#: ``state_ref`` reads where its key ends.
STATE_TOKEN = re.compile(r"\{state\.([^{}]+)\}")
#: A template's placeholders: a capture group or another state value. Either
#: brings the device's own number into a ``set_state`` value; a value with
#: neither is the author's, as written.
PLACEHOLDER = re.compile(r"\{(?:\d+|state\.[^{}]+)\}")

#: The device's own number for a state value: (key, value) -> wire value.
ToWire = Callable[[str, Any], Any]


def as_held(_key: str, value: Any) -> Any:
    """A ``ToWire`` that sends each value as the device holds it."""
    return value


class InWire(Mapping[str, Any]):
    """A device's state read in its own numbers: each value through
    ``to_wire`` as it is read, the keys the state's own."""

    def __init__(self, state: Mapping[str, Any], to_wire: ToWire):
        self._state = state
        self._to_wire = to_wire

    def __getitem__(self, key: str) -> Any:
        return self._to_wire(key, self._state[key])

    def __contains__(self, key: object) -> bool:
        return key in self._state

    def __iter__(self) -> Iterator[str]:
        return iter(self._state)

    def __len__(self) -> int:
        return len(self._state)


class ExplicitHandler:
    """A template handler from the simulator: section's command_handlers."""
    def __init__(self, pattern: re.Pattern, respond: str | None, set_state: dict):
        self.pattern = pattern
        self.respond = respond
        self.set_state = set_state


def state_ref(text: str, keys: Container[str]) -> tuple[str, str | None] | None:
    """The key and format spec a ``{state.<text>}`` token names among
    ``keys``: the whole text when ``keys`` holds it, else the text before its
    first colon with the spec after it; None when ``keys`` holds neither."""
    if text in keys:
        return text, None
    key, colon, spec = text.partition(":")
    if colon and key in keys:
        return key, spec
    return None


def unheld_refs(text: str, keys: Container[str]) -> list[str]:
    """Each ``{state.key}`` token in ``text``, as written, that names no key
    ``keys`` holds: what ``fill_state`` leaves in the text from that state."""
    return [m.group(0) for m in STATE_TOKEN.finditer(text) if state_ref(m.group(1), keys) is None]


def formatted(value: Any, spec: str | None) -> str:
    """A placeholder's text: ``value`` through its format spec, a boolean as
    0 / 1, a numeric string coerced when the spec is numeric; as text when
    the spec does not apply."""
    if not spec:
        return str(value)
    if isinstance(value, bool):
        value = int(value)
    try:
        return format(value, spec)
    except FORMAT_REFUSALS:
        if isinstance(value, str):
            for conv in (int, float):
                try:
                    return format(conv(value), spec)
                except FORMAT_REFUSALS:
                    continue
        return str(value)


#: How a value's text goes into a template: (its text) -> what is put in.
PutIn = Callable[[str], str]


def value_as_it_is(text: str) -> str:
    """A ``PutIn`` for a template whose escapes are read once it is filled:
    the value's own backslashes come out of that reading as they went in."""
    return text.replace("\\", "\\\\")


def fill_state(text: str, state: Mapping[str, Any], to_wire: ToWire, put_in: PutIn = str) -> str:
    """``text`` with each ``{state.key}`` the device holds filled with its
    value in the device's own numbers, through the token's spec; one naming
    a key it does not hold stays as written."""
    def filled(m: re.Match) -> str:
        ref = state_ref(m.group(1), state)
        if ref is None:
            return m.group(0)
        key, spec = ref
        return put_in(formatted(to_wire(key, state[key]), spec))

    return STATE_TOKEN.sub(filled, text)


def fill(
    template: str, match: re.Match | None, state: Mapping[str, Any], to_wire: ToWire,
    put_in: PutIn = str,
) -> str:
    """``template`` with its capture groups, then its state references, filled."""
    return fill_state(_fill_groups(template, match, put_in), state, to_wire, put_in)


def reply_bytes(
    template: str, match: re.Match | None, state: Mapping[str, Any], to_wire: ToWire,
) -> bytes:
    """What a ``respond:`` template sends on a line connection: ``fill``'s
    text, the escapes its author typed as the bytes they name."""
    return encode_escape_sequences(fill(template, match, state, to_wire, value_as_it_is))


def state_writes(
    handler: ExplicitHandler, match: re.Match, state: Mapping[str, Any], to_wire: ToWire
) -> Iterator[tuple[str, str, bool]]:
    """Each ``set_state:`` entry as (key, its filled text, whether that text
    is the device's own number), in order. Lazy: an entry is filled only when
    asked for, so it reads the state the earlier ones left."""
    for key, value in handler.set_state.items():
        text = str(value)
        yield key, fill(text, match, state, to_wire), bool(PLACEHOLDER.search(text))


def _fill_groups(text: str, match: re.Match | None, put_in: PutIn) -> str:
    if match is None:
        return text
    for index in range(1, (match.lastindex or 0) + 1):
        text = text.replace(f"{{{index}}}", put_in(match.group(index) or ""))
    return text
