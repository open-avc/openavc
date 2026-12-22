"""
OpenAVC Frame Parsers — extract complete messages from a TCP/serial byte stream.

A FrameParser accumulates raw bytes via feed() and returns zero or more
complete messages when enough data has arrived. This decouples framing
logic from the transport layer.

Built-in parsers:
    - DelimiterFrameParser: splits on a byte sequence (e.g., \\r, \\r\\n)
    - LengthPrefixFrameParser: reads a length header then N bytes of payload
    - FixedLengthFrameParser: returns messages of exactly N bytes
    - StructFrameParser: fixed reserve + length field + fixed reserve +
      payload + fixed reserve (device dial-back notification containers)
    - CallableFrameParser: wraps a user function for custom protocols

The three a driver file declares by ``type`` (length_prefix, fixed_length,
struct_frame) are rows of ``drivers/framing_checks.FRAME_TYPES``, which
``build_frame_parser`` builds them from. Each also writes a payload back into
one frame (``frame``), the inverse of ``feed``, which the simulator answers
with (``write_frame``).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

from openavc.drivers.framing_checks import field_problems, field_values, frame_type
from openavc.utils.logger import get_logger

# Re-exported: the bound belongs to both sides of the wire, so it is defined
# in the stdlib-only leaf and imported here. Every existing
# ``from openavc.transport.frame_parsers import DEFAULT_MAX_BUFFER`` keeps
# working — this is where a parser's caller expects to find it.
from openavc.transport.binary_helpers import DEFAULT_MAX_BUFFER as DEFAULT_MAX_BUFFER

log = get_logger(__name__)


class FrameParser(ABC):
    """Abstract base class for message frame parsers."""

    #: Device label for log messages, stamped by the transport that owns this
    #: parser (see TCPTransport / SerialTransport). Not a constructor argument
    #: on purpose: a Python driver builds its own parser in
    #: _create_frame_parser() and cannot be expected to pass its device id, so
    #: the transport that receives the parser fills this in instead. Without it
    #: an overflow warning names no device and 64 KB of dropped traffic cannot
    #: be attributed.
    device_label: str = ""

    def _where(self) -> str:
        """Log-line prefix identifying the device, empty when unstamped."""
        return f"[{self.device_label}] " if self.device_label else ""

    @abstractmethod
    def feed(self, data: bytes) -> list[bytes]:
        """
        Feed raw bytes into the parser.

        Returns a list of zero or more complete messages extracted from the
        internal buffer. Any incomplete trailing data is kept for the next
        feed() call.

        A frame that carries nothing (two delimiters in a row, a length of
        zero) is read past and is not a message: it reaches no driver and
        answers no ``send_and_wait`` waiting for a reply. The one parser that
        returns an empty message is ``CallableFrameParser``, when the driver's
        own function reports one.
        """

    @abstractmethod
    def reset(self) -> None:
        """Clear the internal buffer and any parser state."""

    def frame(self, payload: bytes) -> bytes:
        """The bytes a device sends for one ``payload``, framed so this parser
        reads it back: ``feed(frame(payload)) == [payload]``, or ``[]`` for an
        empty payload. Raises ValueError for a payload the frame cannot carry.
        A parser with no writer raises NotImplementedError."""
        raise NotImplementedError(f"{type(self).__name__} writes no frames")


def _length_field(value: int, size: int, endian: str) -> bytes:
    """``value`` as a length field of ``size`` bytes, or ValueError when the
    field cannot hold it (the frame would be read back wrong)."""
    if value < 0:
        raise ValueError(f"the frame would carry length {value}, which no length field holds")
    try:
        return value.to_bytes(size, endian)  # type: ignore[arg-type]
    except OverflowError:
        raise ValueError(f"length {value} does not fit a {size}-byte length field") from None


class DelimiterFrameParser(FrameParser):
    """
    Splits incoming bytes on a delimiter sequence.

    Messages are returned with the delimiter stripped.
    Empty messages (consecutive delimiters) are skipped.
    """

    def __init__(self, delimiter: bytes = b"\r", max_buffer: int = DEFAULT_MAX_BUFFER) -> None:
        if not delimiter:
            raise ValueError("Delimiter must not be empty")
        self._delimiter = delimiter
        self._buffer = b""
        self._max_buffer = max_buffer

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer += data
        messages: list[bytes] = []
        while self._delimiter in self._buffer:
            msg, self._buffer = self._buffer.split(self._delimiter, 1)
            if msg:  # Skip empty messages
                messages.append(msg)
        # Protect against unbounded growth (no delimiter arriving)
        if len(self._buffer) > self._max_buffer:
            log.warning(
                "%sDelimiter parser buffer overflow (%d bytes), clearing",
                self._where(),
                len(self._buffer),
            )
            self._buffer = b""
        return messages

    def reset(self) -> None:
        self._buffer = b""


class LengthPrefixFrameParser(FrameParser):
    """
    Reads a fixed-size length field, then that many bytes of payload.

    The length field is an unsigned int of ``header_size`` bytes (1, 2, or 4),
    ``length_endian`` byte order ("big" default). An optional ``header_offset``
    is added to the decoded length value (e.g., if the length field counts the
    header itself, set header_offset=-header_size).

    For binary protocols whose length field is not the first thing on the wire
    (e.g. eISCP: a 4-byte length at offset 8, behind an "ISCP" magic + a
    constant header-size field, followed by version/reserved bytes before the
    data), ``length_offset`` skips the constant bytes *before* the length field
    and ``header_extra`` accounts for the constant bytes *after* it, before the
    data. The full fixed header consumed per frame is
    ``length_offset + header_size + header_extra``. These mirror the send-side
    ``send_frame`` block's ``header`` (bytes before the length) and
    ``after_length`` (bytes after it) — receive skips the byte counts the send
    side emits as literal bytes.

    ``include_header`` controls whether the returned message includes the fixed
    header bytes or just the payload. With them, a frame of length zero is a
    message: its header.

    ``frame`` writes the constant bytes before and after the length field as
    zero bytes: the parser skips them unread.
    """

    def __init__(
        self,
        header_size: int = 2,
        header_offset: int = 0,
        include_header: bool = False,
        length_offset: int = 0,
        header_extra: int = 0,
        length_endian: str = "big",
        max_buffer: int = DEFAULT_MAX_BUFFER,
    ) -> None:
        if header_size not in (1, 2, 4):
            raise ValueError("header_size must be 1, 2, or 4")
        if length_offset < 0 or header_extra < 0:
            raise ValueError("length_offset and header_extra must be >= 0")
        self._header_size = header_size
        self._header_offset = header_offset
        self._include_header = include_header
        self._length_offset = length_offset
        self._header_extra = header_extra
        self._length_endian = "little" if length_endian == "little" else "big"
        # Total fixed header consumed before the data body: the constant bytes
        # before the length field + the length field + the constant bytes after.
        self._frame_header = length_offset + header_size + header_extra
        self._buffer = b""
        self._max_buffer = max_buffer

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer += data
        messages: list[bytes] = []
        while True:
            if len(self._buffer) < self._frame_header:
                break
            # Decode length from the length field (at length_offset within the
            # fixed header), then add header_offset to reach the payload length.
            lo = self._length_offset
            length_field = self._buffer[lo : lo + self._header_size]
            payload_len = (
                int.from_bytes(length_field, self._length_endian)
                + self._header_offset
            )
            if payload_len < 0:
                payload_len = 0
            total = self._frame_header + payload_len
            # A claimed frame larger than the whole buffer cap can never be
            # assembled — it's a desync or garbage. A length-prefixed stream
            # has no in-band resync point, so (like the sibling parsers on
            # overflow) clear the buffer instead of walking it one byte at a
            # time looking for a valid header — that byte-walk re-slices the
            # whole buffer each step (O(n^2)) on the shared event loop.
            if total > self._max_buffer:
                log.warning(
                    "%sLength-prefix parser: claimed frame size %d exceeds max "
                    "%d; clearing desynced buffer",
                    self._where(), total, self._max_buffer,
                )
                self._buffer = b""
                break
            if len(self._buffer) < total:
                break
            start = 0 if self._include_header else self._frame_header
            if total > start:  # Skip a frame of no payload
                messages.append(self._buffer[start:total])
            self._buffer = self._buffer[total:]
        # Defensive symmetry with the other parsers: never retain more than
        # max_buffer. A stalled partial frame (header received, payload never
        # completes) is otherwise silently pinned until disconnect.
        if len(self._buffer) > self._max_buffer:
            log.warning(
                "%sLength-prefix parser buffer overflow (%d bytes), clearing",
                self._where(),
                len(self._buffer),
            )
            self._buffer = b""
        return messages

    def reset(self) -> None:
        self._buffer = b""

    def frame(self, payload: bytes) -> bytes:
        length = _length_field(
            len(payload) - self._header_offset, self._header_size, self._length_endian
        )
        return bytes(self._length_offset) + length + bytes(self._header_extra) + payload


class FixedLengthFrameParser(FrameParser):
    """
    Returns messages of exactly ``length`` bytes.

    If the buffer contains fewer than ``length`` bytes, nothing is returned
    until enough data arrives.
    """

    def __init__(self, length: int, max_buffer: int = DEFAULT_MAX_BUFFER) -> None:
        if length <= 0:
            raise ValueError("length must be positive")
        self._length = length
        self._buffer = b""
        self._max_buffer = max_buffer

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer += data
        if len(self._buffer) > self._max_buffer:
            # Clear, don't trim. A fixed-length protocol has no in-band resync,
            # so keeping an arbitrary tail (max_buffer is rarely a multiple of
            # length) leaves every subsequent frame misaligned permanently.
            # Dropping to an empty buffer resyncs on the next whole frame.
            log.warning(
                "%sFixedLength parser buffer overflow (%d bytes), clearing",
                self._where(),
                len(self._buffer),
            )
            self._buffer = b""
        messages: list[bytes] = []
        while len(self._buffer) >= self._length:
            messages.append(self._buffer[: self._length])
            self._buffer = self._buffer[self._length :]
        return messages

    def reset(self) -> None:
        self._buffer = b""

    def frame(self, payload: bytes) -> bytes:
        if len(payload) != self._length:
            raise ValueError(
                f"a fixed_length frame is exactly {self._length} bytes; "
                f"this payload is {len(payload)}"
            )
        return bytes(payload)


class StructFrameParser(FrameParser):
    """
    Extracts the payload from fixed-structure frames of the shape::

        [header_reserve][length field][mid_reserve][payload][trailer_reserve]

    Several AV devices push notifications in a container like this — a
    constant-size reserved header, a length field, more reserved bytes, the
    variable-length payload, and a constant-size reserved trailer (Panasonic
    PTZ camera dial-back frames are 22 + 2 + 4 + payload + 24). The reserved
    regions carry undocumented metadata and are discarded; only the payload
    is returned.

    ``length_adjust`` is added to the decoded length-field value to get the
    payload byte count, for protocols whose length field includes constant
    overhead (Panasonic's counts the payload plus 8, so ``length_adjust: -8``).

    ``frame`` writes the reserved regions as zero bytes.
    """

    def __init__(
        self,
        header_reserve: int = 0,
        length_size: int = 2,
        length_endian: str = "big",
        length_adjust: int = 0,
        mid_reserve: int = 0,
        trailer_reserve: int = 0,
        max_buffer: int = DEFAULT_MAX_BUFFER,
    ) -> None:
        if length_size not in (1, 2, 4):
            raise ValueError("length_size must be 1, 2, or 4")
        if header_reserve < 0 or mid_reserve < 0 or trailer_reserve < 0:
            raise ValueError("reserve byte counts must be >= 0")
        self._header_reserve = header_reserve
        self._length_size = length_size
        self._length_endian = "little" if length_endian == "little" else "big"
        self._length_adjust = length_adjust
        self._mid_reserve = mid_reserve
        self._trailer_reserve = trailer_reserve
        self._payload_start = header_reserve + length_size + mid_reserve
        self._buffer = b""
        self._max_buffer = max_buffer

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer += data
        messages: list[bytes] = []
        while len(self._buffer) >= self._payload_start:
            lo = self._header_reserve
            length_field = self._buffer[lo : lo + self._length_size]
            payload_len = (
                int.from_bytes(length_field, self._length_endian)
                + self._length_adjust
            )
            if payload_len < 0:
                payload_len = 0
            total = self._payload_start + payload_len + self._trailer_reserve
            # A claimed frame beyond the buffer cap can never be assembled —
            # desync or garbage. Like the sibling parsers, clear rather than
            # walk byte-by-byte (there is no in-band resync point).
            if total > self._max_buffer:
                log.warning(
                    "%sStruct-frame parser: claimed frame size %d exceeds max "
                    "%d; clearing desynced buffer",
                    self._where(), total, self._max_buffer,
                )
                self._buffer = b""
                break
            if len(self._buffer) < total:
                break
            payload = self._buffer[self._payload_start : self._payload_start + payload_len]
            self._buffer = self._buffer[total:]
            if payload:
                messages.append(payload)
        # Defensive symmetry with the other parsers: a stalled partial frame
        # must not pin an unbounded buffer until disconnect.
        if len(self._buffer) > self._max_buffer:
            log.warning(
                "%sStruct-frame parser buffer overflow (%d bytes), clearing",
                self._where(),
                len(self._buffer),
            )
            self._buffer = b""
        return messages

    def reset(self) -> None:
        self._buffer = b""

    def frame(self, payload: bytes) -> bytes:
        length = _length_field(
            len(payload) - self._length_adjust, self._length_size, self._length_endian
        )
        return (
            bytes(self._header_reserve) + length + bytes(self._mid_reserve)
            + payload + bytes(self._trailer_reserve)
        )


#: The classes ``framing_checks.FRAME_TYPES`` names, by name.
_PARSERS: dict[str, type[FrameParser]] = {
    parser.__name__: parser
    for parser in (LengthPrefixFrameParser, FixedLengthFrameParser, StructFrameParser)
}


def build_frame_parser(config: dict | None) -> FrameParser | None:
    """Build a FrameParser from a declarative config mapping, or None.

    The shared interpreter for ``frame_parser:`` blocks — used by the YAML
    driver's top-level receive framing and by push-channel subscriptions
    (``push: {type: tcp_listener, frame_parser: ...}``). The type is a row of
    ``framing_checks.FRAME_TYPES``: the class it names, built from each field
    the row holds (its default when absent). A value the row refuses raises
    ValueError naming every such field in the checks' own words, so a parser
    is never built from a value it cannot frame with. Returns None for a
    missing config or a type the table does not hold, so callers can fall
    back to their default framing.
    """
    if not config or not isinstance(config, dict):
        return None
    row = frame_type(config)
    if row is None:
        return None
    refused = [
        f"{key} must be {words} (got {value!r})"
        for key, words, value in field_problems(row.fields, config)
    ]
    if refused:
        raise ValueError("; ".join(refused))
    return _PARSERS[row.parser](**field_values(row, config))


def write_frame(config: dict | None, payload: bytes) -> bytes:
    """``payload`` as a device sends it to a parser built from ``config``,
    which reads it back whole; as it is when ``config`` names no type the
    table holds. Raises ValueError for a field the table refuses or a payload
    the frame cannot carry."""
    parser = build_frame_parser(config)
    return payload if parser is None else parser.frame(payload)


# SLIP (RFC 1055) control bytes. OSC 1.1 frames OSC packets over a byte
# stream (TCP/serial) with SLIP "double END" framing — each packet is
# wrapped END ... END. Used by QLab and other OSC-over-TCP show-control gear.
_SLIP_END = 0xC0
_SLIP_ESC = 0xDB
_SLIP_ESC_END = 0xDC
_SLIP_ESC_ESC = 0xDD


def slip_encode(payload: bytes) -> bytes:
    """Wrap a payload in a SLIP (RFC 1055) "double END" frame.

    The packet is emitted as ``END <escaped payload> END``. Inside the
    payload, a literal END byte is escaped to ESC ESC_END and a literal
    ESC byte to ESC ESC_ESC, so END never appears within the data and can
    safely delimit frames.
    """
    out = bytearray()
    out.append(_SLIP_END)
    for b in payload:
        if b == _SLIP_END:
            out.append(_SLIP_ESC)
            out.append(_SLIP_ESC_END)
        elif b == _SLIP_ESC:
            out.append(_SLIP_ESC)
            out.append(_SLIP_ESC_ESC)
        else:
            out.append(b)
    out.append(_SLIP_END)
    return bytes(out)


class SlipFrameParser(FrameParser):
    """
    Extracts SLIP (RFC 1055) framed messages from a byte stream.

    Frames are delimited by the END byte (0xC0). This handles both
    plain END-terminated SLIP and the "double END" variant QLab and the
    OSC 1.1 spec use (each packet wrapped END ... END) — the empty run
    between two consecutive END bytes simply yields no message.

    Because END never appears inside an escaped payload, splitting the
    buffer on raw END bytes is safe; each non-empty segment is then
    un-escaped (ESC ESC_END -> END, ESC ESC_ESC -> ESC). A trailing ESC
    with no following byte is kept in the buffer until the next feed().
    """

    def __init__(self, max_buffer: int = DEFAULT_MAX_BUFFER) -> None:
        self._buffer = bytearray()
        self._max_buffer = max_buffer

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer.extend(data)
        messages: list[bytes] = []

        while True:
            try:
                idx = self._buffer.index(_SLIP_END)
            except ValueError:
                break  # No complete frame terminator yet
            message = _slip_unescape(bytes(self._buffer[:idx]))
            del self._buffer[: idx + 1]
            if message:  # Skip the empty run from double-END / leading END
                messages.append(message)

        # Protect against unbounded growth (END never arriving). A SLIP
        # stream resyncs on the next END, so clearing (like the sibling
        # parsers) is the right recovery rather than walking byte-by-byte.
        if len(self._buffer) > self._max_buffer:
            log.warning(
                "%sSLIP parser buffer overflow (%d bytes), clearing",
                self._where(),
                len(self._buffer),
            )
            self._buffer = bytearray()
        return messages

    def reset(self) -> None:
        self._buffer = bytearray()


def _slip_unescape(segment: bytes) -> bytes:
    """Reverse SLIP escaping within a single frame's payload."""
    if _SLIP_ESC not in segment:
        return segment  # Fast path — nothing escaped
    out = bytearray()
    escaped = False
    for b in segment:
        if escaped:
            if b == _SLIP_ESC_END:
                out.append(_SLIP_END)
            elif b == _SLIP_ESC_ESC:
                out.append(_SLIP_ESC)
            else:
                # Malformed escape — per RFC 1055 implementations are lenient;
                # keep the byte as-is rather than dropping data.
                out.append(b)
            escaped = False
        elif b == _SLIP_ESC:
            escaped = True
        else:
            out.append(b)
    return bytes(out)


class CallableFrameParser(FrameParser):
    """
    Wraps a user-supplied callable for custom framing logic.

    The callable signature is::

        def parse(buffer: bytes) -> tuple[bytes | None, bytes]

    It receives the current buffer and must return:
        - ``(message, remaining)`` if a complete message was found
        - ``(None, remaining)`` if no complete message is available yet

    An empty message is delivered: ``(b"", remaining)`` is the function saying
    a message came with nothing in it, which is how a device that answers a
    command with its prompt alone says it is done. ``None`` is no message.

    **The returned buffer is always authoritative, on both branches.** On the
    ``None`` branch, return the buffer unchanged to wait for more data, or a
    shorter buffer to drop bytes the protocol can never use: leading garbage
    before a start marker, or a frame whose checksum failed. That is how a
    binary protocol resyncs, and it is why the buffer is honored here rather
    than only when a message comes back -- discarding it would mean one
    corrupt frame wedges the stream until the max_buffer guard clears it, and
    a driver could not recover on its own.

    The parser calls the function repeatedly until it stops making progress:
    no message produced and no bytes consumed.
    """

    def __init__(
        self,
        parse_fn: Callable[[bytes], tuple[bytes | None, bytes]],
        max_buffer: int = DEFAULT_MAX_BUFFER,
    ) -> None:
        self._parse_fn = parse_fn
        self._buffer = b""
        self._max_buffer = max_buffer

    def feed(self, data: bytes) -> list[bytes]:
        self._buffer += data
        messages: list[bytes] = []
        try:
            while True:
                before = len(self._buffer)
                msg, remaining = self._parse_fn(self._buffer)
                # Authoritative on both branches — see the class docstring.
                self._buffer = remaining
                if msg is None:
                    if len(remaining) >= before:
                        # Nothing parsed and nothing consumed: the parse
                        # function is waiting for more data (the common case),
                        # or it cannot make progress at all. Either way this
                        # pass is done. This is also the hang guard for the
                        # None branch — without it a parse function that
                        # neither parses nor consumes would spin forever and
                        # wedge the shared event loop.
                        break
                    # Bytes dropped without a message: garbage discarded or a
                    # corrupt frame skipped. Keep going — the buffer strictly
                    # shrank, so this terminates, and the next frame may
                    # already be complete.
                    continue
                messages.append(msg)
                if len(remaining) >= before:
                    # No forward progress: a buggy parse_fn returned a message
                    # without consuming any buffer. Without this guard the loop
                    # spins forever and wedges the shared event loop (every
                    # device, poll, and WS client). Take the message it found,
                    # then stop this pass.
                    log.warning(
                        "%sCustom frame parser made no forward progress "
                        "(buffer not consumed); stopping to avoid a hang",
                        self._where(),
                    )
                    break
        except Exception:  # Catch-all: user-supplied parse_fn can raise anything
            log.exception(
                "%sError in custom frame parser function, clearing buffer", self._where()
            )
            self._buffer = b""
        # Protect against unbounded growth
        if len(self._buffer) > self._max_buffer:
            log.warning(
                "%sCallable parser buffer overflow (%d bytes), clearing",
                self._where(),
                len(self._buffer),
            )
            self._buffer = b""
        return messages

    def reset(self) -> None:
        self._buffer = b""
