"""Telnet option negotiation, as a raw control client meets it.

A Telnet server opens a session by offering options: ``IAC WILL <option>``
(it would like to use one) and ``IAC DO <option>`` (it would like the client
to). Many devices send their banner, or their login prompt, without waiting
for an answer; some hold everything back until each offer is answered. A raw
client answers by refusing every offer: ``DONT`` to a ``WILL``, ``WONT`` to a
``DO``, the option byte returned as received. A ``DONT`` or ``WONT`` needs no
answer, since the option is already off, so none is sent; that is also what
keeps two refusing ends from answering each other forever.

THE reading of a Telnet stream for discovery. ``strip_negotiation`` is what
the device said with the negotiation left out: the port guard reads a login
prompt through it, and a probe that answers the negotiation is matched on it.
``OptionRefusal`` is the answers such a probe owes, worked out from
everything read so far, so a command split across two reads is answered once
both halves have arrived.
"""

from __future__ import annotations

import re

IAC = 0xFF
WILL = 0xFB
WONT = 0xFC
DO = 0xFD
DONT = 0xFE
SB = 0xFA
SE = 0xF0

# The refusal each offer gets.
_REFUSAL = {WILL: DONT, DO: WONT}
_OPTION_COMMANDS = frozenset({WILL, WONT, DO, DONT})

# At most this many refusals on one connection. A device opens with a dozen
# or two; a peer that keeps offering past this is not one to keep answering.
MAX_REFUSALS = 64

# Subnegotiation (IAC SB ... IAC SE), then three-byte option commands (the
# option byte can be any value, a line feed included), then two-byte
# commands, then a command cut off at the end of what has arrived so far.
_SUBNEGOTIATION = re.compile(rb"\xff\xfa.*?\xff\xf0", re.DOTALL)
_OPTION = re.compile(rb"\xff[\xfb-\xfe].", re.DOTALL)
_COMMAND = re.compile(rb"\xff[\xf0-\xf9]")
_CUT_OFF = re.compile(rb"\xff[\xfb-\xfe]?\Z")


def strip_negotiation(data: bytes) -> bytes:
    """What a Telnet port said, its option negotiation left out."""
    data = _SUBNEGOTIATION.sub(b"", data)
    data = _OPTION.sub(b"", data)
    data = _COMMAND.sub(b"", data)
    return _CUT_OFF.sub(b"", data)


class OptionRefusal:
    """The refusals one connection owes, as its bytes arrive.

    ``owed(received)`` takes everything read on the connection so far and
    returns the refusals for the offers that arrived since the last call.
    A command not yet complete is left for the next call.
    """

    def __init__(self, limit: int = MAX_REFUSALS) -> None:
        self._limit = limit
        self._read_to = 0
        self.count = 0

    def owed(self, received: bytes) -> bytes:
        out = bytearray()
        i = self._read_to
        while i < len(received):
            step = _command_at(received, i)
            if step is None:
                break  # cut off: the rest arrives in a later read
            length, offer = step
            if offer is not None and self.count < self._limit:
                out += offer
                self.count += 1
            i += length
        self._read_to = i
        return bytes(out)


def _command_at(received: bytes, i: int) -> tuple[int, bytes | None] | None:
    """How many bytes the item at ``i`` spans, and the refusal it is owed.

    A byte that is not ``IAC`` is one byte of what the device said. None
    when a command starts at ``i`` and has not all arrived.
    """
    if received[i] != IAC:
        return 1, None
    if i + 1 >= len(received):
        return None
    command = received[i + 1]
    if command in _OPTION_COMMANDS:
        if i + 2 >= len(received):
            return None
        return 3, _refusal(command, received[i + 2])
    if command == SB:
        end = received.find(bytes((IAC, SE)), i + 2)
        return None if end < 0 else (end + 2 - i, None)
    return 2, None  # a two-byte command, or IAC IAC (a data byte 0xFF)


def _refusal(command: int, option: int) -> bytes | None:
    refused = _REFUSAL.get(command)
    return None if refused is None else bytes((IAC, refused, option))
