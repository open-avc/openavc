"""Whether a driver reads what its simulator sends: its reply rules, as the runtime selects them.

A driver reads a reply with its response rules, and which rule reads it is
the runtime's decision, asked here rather than worked out again: the rules
compiled as a running driver compiles them (``compiled_protocol.compile_driver``,
its ``{config_field}`` placeholders filled in as literal text), offered a line
in the runtime's order (``text_replies.line_read``): the ``json: true`` rules
first, each reading a body that is one JSON object only when its ``require:``
keys are there, its ``only_when:`` gate is open and the body carries a value
it maps (``json_replies.json_rule_reads``), then the first regex rule that
finds the line and whose gate is open (``text_replies.first_text_rule``), of
the ``after_json`` ones alone once a json rule has read it. A driver on a
delimited transport splits what arrives on its own terminator before any rule
is asked. ``ReplyRules`` holds the compiled rules, the gate and the
delimiter, read once per check.

A gate is the runtime's own reading of its shape (``reply_gate.gate_open``),
each condition judged against the state the simulator starts in: the device
the driver talks to holds that, and once the driver has read it back so does
the driver. That is its ``initial_state``, and every other variable at its
type's starting value (0, empty text, an enum's first value), where a running
driver holds nothing until a reply says: a gate on a variable no reply ever
writes can read one way here and the other on a running driver. A condition
on a key that is not the device's own (a variable, another device, the
system), or one the simulator holds nothing under, cannot be known here and
is taken as holding, as is every condition when there is no simulator to read
a state from (its build is the validator's error).

The validator asks this of three things the simulator sends, and each asks it
its own way, so each is its own reader and none is a variant of another:

* a handler's answer is read line by line (``reads``);
* a notification is read whole (stripped) and line by line (``reads_pushed``);
* the text a reply trails after its last delimiter is read as the line it
  becomes once the next reply arrives (``reads``).

A rule's children are taken as placed: the validator has no roster.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from openavc.drivers.compiled_protocol import CompiledProtocol, compile_driver
from openavc.drivers.driver_model import read_driver
from openavc.drivers.line_ending import decode_delimiter, reply_line_ending
from openavc.drivers.reply_gate import condition_key, gate_open, leaf_holds
from openavc.drivers.text_replies import line_read
from openavc.simulator.validator_simulator import muted_log
from openavc.transport.binary_helpers import received_text

#: The device id a gate's keys are resolved under here, which no key names:
#: a key that resolves to this device's own (a bare name, or ``device.$id.``)
#: is read from the simulator's state; any other is not the device's own.
_THIS_DEVICE = "\x00"
_OWN_PREFIX = f"device.{_THIS_DEVICE}."


def frame_delimiter(driver_def: dict, config: dict) -> bytes | None:
    """The bytes the driver splits replies on, under ``config`` (the
    driver's defaults where no device is known), or None: a transport that is
    not a byte stream, a ``frame_parser`` that frames the replies, or none
    (``line_ending.reply_line_ending``'s rule, read as bytes by
    ``line_ending.decode_delimiter``, as the running driver reads it)."""
    raw = reply_line_ending(driver_def, config)
    return (decode_delimiter(raw) or None) if raw else None


def response_lines(response_text: str, delimiter: str | None = None) -> list[str]:
    """One reply, split the way the driver's frame parser will split it.

    A handler answering with several lines sends the driver several messages,
    and each is matched against the response rules on its own — matching the
    concatenation instead finds nothing and reports a driver that is fine.
    The terminator arrives either as a real newline (a Python literal in
    script code) or as the two characters ``\\r`` (a YAML respond: template);
    both mean the same thing here. A driver framed on a terminator of its own
    (``>``, ``#``) is split on it too, and the driver never sees it: its
    rules are written without it.
    """
    text = (
        response_text.replace("\\r\\n", "\n")
        .replace("\\r", "\n")
        .replace("\\n", "\n")
    )
    if delimiter and delimiter.strip("\r\n"):
        text = text.replace(delimiter, "\n")
    return [line for line in (raw.strip() for raw in text.splitlines()) if line]


def _always_open(_condition: Any) -> bool:
    return True


def starting_gate(state: Mapping[str, Any] | None) -> Callable[[Any], bool]:
    """A rule's ``only_when:`` gate as the simulator's starting ``state``
    holds it: each condition on a key of the device's own that ``state``
    holds judged against it, any other taken as holding; with no state,
    every gate is open."""
    if state is None:
        return _always_open

    def own_key(key: Any) -> str | None:
        """The simulator's key a condition's key names, or None when it is
        not the device's own or the simulator holds nothing there."""
        if not isinstance(key, str) or not key:
            return None
        resolved = condition_key(key, _THIS_DEVICE)
        own = resolved[len(_OWN_PREFIX):] if resolved.startswith(_OWN_PREFIX) else None
        return own if own in state else None

    def holds(cond: dict[str, Any]) -> bool:
        own = own_key(cond.get("key"))
        return True if own is None else leaf_holds(cond, lambda _key: state[own])

    return lambda condition: gate_open(condition, holds)


@dataclass(frozen=True)
class ReplyRules:
    """A driver's reply rules, read once: compiled as the runtime compiles
    them, the gate they are judged under and the delimiter it splits a
    stream on."""

    tables: CompiledProtocol
    gate: Callable[[Any], bool]
    #: The line ending as the text it reads as (``binary_helpers.
    #: received_text`` of its bytes), which a reply's text is split on.
    delimiter: str | None

    @classmethod
    def of(cls, driver_def: dict, config: dict, state: Mapping[str, Any] | None) -> ReplyRules:
        """The rules ``driver_def`` declares, ``config`` filled into their
        patterns, each gate judged against the simulator's starting
        ``state`` (``starting_gate``), framed the way ``driver_def`` frames
        its replies. A pattern that does not compile is passed over, as the
        running driver passes over it; the compile's log is muted, as the
        validator's simulator build is."""
        with muted_log():
            tables = compile_driver(read_driver(driver_def), config)
        delimiter = frame_delimiter(driver_def, config)
        return cls(tables, starting_gate(state), received_text(delimiter) if delimiter else None)

    @property
    def any(self) -> bool:
        """Whether there is a rule of either kind to read a reply with."""
        return bool(self.tables.responses or self.tables.json_responses)

    def lines(self, text: str) -> list[str]:
        """``text`` split into the messages the driver reads one at a time."""
        return response_lines(text, self.delimiter)

    def reads(self, line: str) -> bool:
        """Whether a rule reads this line, as the runtime offers it one."""
        return line_read(line, self.tables, self.gate)

    def reads_pushed(self, message: str) -> bool:
        """Whether the driver reads a pushed message: a rule reads the whole
        message (stripped) or one of its lines. Pushed data is split on line
        endings and the driver's own delimiter, and stripped, before it is
        read."""
        return any(self.reads(c) for c in [message.strip()] + self.lines(message))
