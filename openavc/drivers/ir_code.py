"""THE rule for an IR code: the reading of its repeat (how many times a
code is sent, a whole number from 1 to 50), the shape a driver file's codes
are held to, and what a driver that rides a bridge may declare.

``ir_repeat(raw)`` is the repeat a code sends with. A whole number in the
range is read as written; any other number (text ``float()`` reads
included, ``usable_number``) is read as the nearest the range allows, a
fraction rounded down; anything that is no number (a boolean, NaN, an
infinity, other text) is read as 1, as a code written without a repeat is.
Rounding down is what the runtime always did with a fraction, so a project
saved before the rule sends what it sent, except that a repeat above 50 now
sends 50.

``ir_repeat_problem(raw)`` says so when ``raw`` is not a whole number in the
range, ending with what it is read as; None for a repeat left out or one
the rule takes as written. A device's page lists it, and an edit that adds
such a code is refused with it (``drivers/own_protocol_rows``).

The range is the contract's (``spec``'s ``irSendEntry``, a command's
``ir:`` block, and ``irCodeEntry``, one code a driver ships in
``default_config.ir_codes``), and the Programmer IDE's copy is generated
from the two constants here (``contract_gen_ts``; the IR Codes editor reads
them).

``ir_code_problems(definition)`` is what the author's doors refuse of a
driver file's codes, beside the shape walk's kinds: a code that is empty,
or a repeat written that is not a whole number in the range (text is not a
number in a file). A loaded driver keeps loading, its codes read as above,
and the same sentence is on its Installed entry (``driver_model``'s
problems).

``bridge_problems(definition)`` is what the author's doors refuse of a
driver that rides a bridge: a transport on which a driver sends no lines of
its own (``spec.TransportTraits.line_form`` None: the ``bridge`` sentinel,
an IR device on an emitter port) opens no connection, so each of its
commands sends an IR code or a ``udp:`` datagram (the forms sent beside a
connection), and it has no poll. The pairing the other way, an
``ir_codes: true`` driver on a transport of its own, is a warning
(``driver_warnings``): the platform runs it, and binding it to an IR port
makes it ride the bridge.

Who asks it: the reading of a device's IR codes
(``inline_protocol.read_ir_code``), which the running driver's merge, the
device page and the save doors read through; the YAML runtime's IR send
for an ``ir:`` command in a driver file (``side_sends``); and the bridge's
IR test (``api/models.IREmitRequest``).

Purity contract, as ``spec``: standard library plus ``spec``,
``usable_number``, ``command_form`` and ``transport_choice``, no logger. Vendored with the driver
contract.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from typing import Any

from openavc.drivers.command_form import command_form
from openavc.drivers.spec import DEFS, transport_traits
from openavc.drivers.transport_choice import declared_transport
from openavc.drivers.usable_number import number_value, usable_number

_FIELD = DEFS["irSendEntry"]["fields"]["repeat"]
IR_REPEAT_MIN: int = _FIELD["min"]
IR_REPEAT_MAX: int = _FIELD["max"]

#: The rule in the words every message about a repeat uses.
IR_REPEAT_RULE = f"a repeat is a whole number from {IR_REPEAT_MIN} to {IR_REPEAT_MAX}"

# The codes a driver model's problem carries: an IR code the contract does
# not take, and a part a driver riding a bridge cannot send.
IR_CODE_SHAPE = "ir_code_shape"
BRIDGE_ROUTED = "bridge_routed"

# How a message names each form a command sends over a connection of the
# device's own, which a driver riding a bridge has not.
_FORM_WORDS = {"raw": "a 'send' line", "http": "an HTTP request", "osc": "an OSC message"}


def ir_repeat(raw: Any) -> int:
    """The number of times a code whose repeat is ``raw`` is sent: a whole
    number from ``IR_REPEAT_MIN`` to ``IR_REPEAT_MAX`` (the module's rule)."""
    number = usable_number(raw) if raw is not None else None
    if number is None:
        return IR_REPEAT_MIN
    return max(IR_REPEAT_MIN, min(IR_REPEAT_MAX, math.floor(number)))


def is_whole_repeat(raw: Any) -> bool:
    """Whether ``raw`` is a repeat the rule takes as written."""
    number = usable_number(raw)
    return number is not None and number.is_integer() and IR_REPEAT_MIN <= number <= IR_REPEAT_MAX


def ir_repeat_problem(raw: Any) -> str | None:
    """What a device's page says of a code whose repeat is ``raw``, or None
    when it is left out or the rule takes it as written."""
    if raw is None or is_whole_repeat(raw):
        return None
    return f"has a repeat of {_shown(raw)}, but {IR_REPEAT_RULE}, so it is read as {ir_repeat(raw)}"


def ir_code_problems(definition: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Each IR code a driver file declares that the author's doors refuse,
    as its place and the words said there: a command's ``ir:`` block, then
    each code of ``default_config.ir_codes``."""
    for place, code in _declared_codes(definition):
        pronto, repeat = code.get("pronto"), code.get("repeat")
        if isinstance(pronto, str) and not pronto.strip():
            yield f"{place}.pronto", "is empty; write the code as Pronto hex, or remove it"
        if repeat is not None and not _whole_in_a_file(repeat):
            yield f"{place}.repeat", f"must be a whole number from {IR_REPEAT_MIN} to {IR_REPEAT_MAX}, not {_shown(repeat)}"


def _declared_codes(definition: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    """Each IR code a driver file declares as a mapping, with its place."""
    commands = _mapping(definition.get("commands"))
    blocks = [(f"commands.{name}.ir", _mapping(block).get("ir")) for name, block in commands.items()]
    shipped = _mapping(_mapping(definition.get("default_config")).get("ir_codes"))
    codes = [(f"default_config.ir_codes.{name}", code) for name, code in shipped.items()]
    return [(place, code) for place, code in blocks + codes if isinstance(code, Mapping)]


def _whole_in_a_file(raw: Any) -> bool:
    """Whether a driver file's repeat is a whole number in the range, written
    as a number (text is not one in a file)."""
    number = number_value(raw)
    return number is not None and number.is_integer() and IR_REPEAT_MIN <= number <= IR_REPEAT_MAX


def bridge_problems(definition: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """What a driver riding a bridge declares that needs a connection of its
    own (the module's rule), as each place and the words said there."""
    transport = declared_transport(definition)
    if not _rides_a_bridge(transport):
        return
    rides = f"a driver on the '{transport}' transport has no connection of its own"
    for name, block in _mapping(definition.get("commands")).items():
        form = command_form(block)
        if form in _FORM_WORDS:
            yield f"commands.{name}", f"{rides}, so a command sends an 'ir' code or a 'udp' datagram, not {_FORM_WORDS[form]}"
    if _mapping(definition.get("polling")).get("queries"):
        yield "polling.queries", f"{rides} to poll over; remove the queries"


def _rides_a_bridge(transport: str) -> bool:
    """Whether ``transport`` is one on which a driver sends no lines of its
    own (``line_form`` None)."""
    traits = transport_traits(transport)
    return traits is not None and traits.line_form is None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _shown(raw: Any) -> str:
    """``raw`` as it was written: text in quotes, true and false as JSON
    writes them."""
    if isinstance(raw, bool):
        return "true" if raw else "false"
    if isinstance(raw, str):
        return f'"{raw}"'
    return str(raw)
