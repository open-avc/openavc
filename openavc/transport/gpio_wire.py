"""THE messages a simulated GPIO device and the GPIO transport exchange.

A GPIO device in simulation has no pins: its transport talks to the
simulator's GPIO server (``simulator/gpio_simulator.py``) over a loopback TCP
connection instead, one JSON object per line. Both ends build and read the
messages here, so the two cannot drift apart.

The driver's side asks, and each ask carries an ``id`` its answer repeats::

    {"id": 1, "op": "claim", "line": 17, "direction": "in", "bias": "pull_up"}
    {"id": 1, "value": false}
    {"id": 2, "op": "claim", "line": 5, "direction": "out", "value": false}
    {"id": 3, "op": "set", "line": 5, "value": true}
    {"id": 4, "op": "release", "line": 5}

A refusal answers with ``error`` (one of ``ERRORS``) instead of ``value``.
The simulator tells the driver's side about an input that changed with a
message that has no ``id``::

    {"line": 17, "value": true}

Pure standard library: the simulator process reads it without the transport.
"""

from __future__ import annotations

import json
from typing import Any

#: What the driver's side may ask.
OPS = ("claim", "set", "release")

#: What a claim names a line as.
DIRECTIONS = ("in", "out")

#: Why the simulator refused an ask: the line is claimed already, the
#: line number is not one the simulated chip has, or the ask made no sense.
ERRORS = ("busy", "no_line", "bad_request")

#: The most lines a simulated chip has (line numbers 0 to LINES - 1): more than
#: a PC chipset's GPIO controller, which numbers its lines into the hundreds.
LINES = 1024


def encode(message: dict[str, Any]) -> bytes:
    """One message as the line that carries it."""
    return json.dumps(message, separators=(",", ":")).encode("utf-8") + b"\n"


def decode(line: bytes | str) -> dict[str, Any] | None:
    """The message a line carries, or None for a line that is not one (not
    JSON, or JSON that is not an object)."""
    try:
        message = json.loads(line)
    except (ValueError, UnicodeDecodeError):
        return None
    return message if isinstance(message, dict) else None


def ask(request_id: int, op: str, line: int, **fields: Any) -> bytes:
    """The line asking ``op`` of ``line``."""
    return encode({"id": request_id, "op": op, "line": line, **fields})


def answer(request_id: object, value: bool | None = None, error: str | None = None) -> bytes:
    """The line answering the ask ``request_id``: its value, or why not."""
    if error is not None:
        return encode({"id": request_id, "error": error})
    return encode({"id": request_id, "value": bool(value)})


def changed(line: int, value: bool) -> bytes:
    """The line telling the driver's side that input ``line`` now reads
    ``value``."""
    return encode({"line": line, "value": bool(value)})


def is_change(message: dict[str, Any]) -> bool:
    """Whether ``message`` tells of an input change rather than answering
    an ask."""
    return "id" not in message and isinstance(message.get("line"), int)
