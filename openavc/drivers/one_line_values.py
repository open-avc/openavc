"""THE rule for a value placed in a line of a device's protocol: it stays on
that line.

A YAML driver's ``send`` is one line of the device's protocol, and what ends a
line starts the next command. The driver decodes escapes after it fills the
values in, so a line break inside a value, a real one or one typed as ``\\n``,
would send the device a second command the driver never declared, written by
whoever typed the value (a panel's text box, a variable, another device's own
text). :func:`adds_a_line` says when one would, and the two sends that place a
value in a line refuse it: :func:`refuse_added_lines` for a command's values
and :func:`refuse_added_setting_line` for a device setting's.

A value that **is** the line is not held to it: a raw command (``{command}\\r``)
carries what the person wrote on purpose. Nor, at the command gate, are a
parameter declared ``trim: false`` (its text goes out as given) and a word the
driver file wrote itself (a declared choice, a ``map:`` entry).

Only a line of the protocol: an OSC argument and an HTTP body carry a line
break inside their own message. A Python driver builds its own lines, so it
keeps its own values to one.

Pure: no logger and no transport.
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.param_validation import (
    declared_words,
    param_refusal,
    setting_value_refusal,
)
from openavc.drivers.spec import PLACEHOLDER, placeholder_names
from openavc.transport.binary_helpers import ESCAPE_SEQUENCE, encode_escape_sequences

_LINE_BREAKS = ("\r", "\n")

# What a refused value is told. It quotes no value: a secret's is refused by
# this rule too.
_RULE = "must be on one line. Take out the line break (a typed \\r or \\n counts as one)"


def refuse_added_lines(
    command: str, cmd_def: dict[str, Any], given: dict[str, Any], wire: dict[str, Any],
) -> None:
    """Refuse a command value that would start another line inside the
    command's ``send``. ``given`` is the values as the caller gave them and
    ``wire`` as they go out. A parameter the command does not declare is held
    to it too, since the send fills it all the same."""
    declared = cmd_def.get("params") or {}
    send = str(cmd_def["send"])
    for name in placeholder_names(send):
        value = given.get(name)
        if adds_a_line(send, name, value) and not _sent_as_given(declared.get(name), value, wire.get(name)):
            raise param_refusal(cmd_def.get("label") or command, name, declared.get(name), _RULE)


def refuse_added_setting_line(key: str, sdef: dict[str, Any], value: Any) -> None:
    """Refuse a device setting's text that would start another line inside the
    ``write`` line its definition ``sdef`` declares."""
    if adds_a_line(str(sdef["write"]["send"]), "value", value):
        raise setting_value_refusal(key, sdef, _RULE)


def _sent_as_given(pdef: Any, value: Any, wire_value: Any) -> bool:
    """Whether the driver file answers for the text: the parameter is declared
    ``trim: false``, or what goes out is a word the file wrote."""
    if not isinstance(pdef, dict):
        return False
    return pdef.get("trim", True) is False or value != wire_value or value in declared_words(pdef)


def adds_a_line(send: str, name: str, value: Any) -> bool:
    """Whether ``value``, put in place of ``{name}`` in ``send``, would start
    another line of the protocol. False for a value that is the whole line."""
    if not isinstance(value, str) or not _holds_line_break(value):
        return False
    return not _is_whole_line(send, name)


def _holds_line_break(text: str) -> bool:
    """A line break in ``text``: a real one, or an escape the send decodes to
    one (an escaped backslash before an ``n`` is not one)."""
    if any(char in text for char in _LINE_BREAKS):
        return True
    return any(
        encode_escape_sequences(found.group(0)) in (b"\r", b"\n")
        for found in ESCAPE_SEQUENCE.finditer(text)
    )


def _is_whole_line(send: str, name: str) -> bool:
    """Whether ``{name}`` is all ``send`` holds but its line ending."""
    rest = PLACEHOLDER.sub(lambda found: "" if found.group(1) == name else found.group(0), send)
    return not encode_escape_sequences(rest).strip()
