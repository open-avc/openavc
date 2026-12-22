"""
OpenAVC Binary Protocol Helpers — utilities for binary AV control protocols.

Many AV devices — displays, switchers, control processors — use binary
protocols with checksums, escape sequences, and hex-encoded data. These
helpers provide the building blocks so drivers don't reinvent the wheel.
"""

from __future__ import annotations

import re

# Default max buffer size: 64 KB. Protects against unbounded growth from
# misbehaving devices or missing delimiters. It lives in this leaf, not in
# frame_parsers, because both sides of the wire need it: the receive-side
# parsers re-export it from here, and the shared send_frame walk the
# simulator runs on (openavc.drivers.compiled_protocol) is held to a purity
# contract that lets it import this module and not the transport stack.
DEFAULT_MAX_BUFFER = 65536

# Escape sequences recognized in driver delimiter/command strings
_ESCAPE_MAP = {
    r"\r": "\r",
    r"\n": "\n",
    r"\t": "\t",
    r"\\": "\\",
}

#: The backslash escapes a driver's text may carry, as ``encode_escape_sequences``
#: reads them: ``\r``, ``\n``, ``\t``, ``\\`` and ``\x`` with two hex digits.
ESCAPE_SEQUENCE = re.compile(r"\\(?:r|n|t|\\|x[0-9a-fA-F]{2})")


def encode_escape_sequences(s: str) -> bytes:
    r"""Convert a string with escape sequences (\r, \n, \t, \xHH) to bytes.

    THE reading of a typed escape: the running driver, the simulator, the
    simulator validator and the Builder's raw probe all ask it. Only safe,
    known sequences are processed; unknown backslash sequences are passed
    through literally. ``\xHH`` yields the single raw byte 0xHH, so binary
    delimiters and headers (e.g. ``\xFE`` / ``\xAA``) come out exact. All
    other text is encoded as UTF-8, so an on-screen message, label, or user
    string variable containing non-Latin-1 characters (an em dash, curly
    quotes, accented or CJK text) is sent instead of raising
    UnicodeEncodeError on a normal control path. A character is never a byte
    of its own: ``þ`` (what a YAML double-quoted ``"\xFE"`` already is) goes
    out as its UTF-8, C3 BE, and only the escape ``\xFE`` is byte FE.

    Used by drivers and frame parsers.
    """
    # Build the byte stream directly: an escaped ``\xHH`` must stay a single
    # byte, but a plain-latin-1 ``.encode()`` of the whole string would raise
    # on any character above U+00FF. So encode literal spans as UTF-8 and emit
    # ``\xHH`` as its raw byte.
    result = bytearray()
    pos = 0
    for m in ESCAPE_SEQUENCE.finditer(s):
        result += s[pos:m.start()].encode("utf-8")
        seq = m.group(0)
        if seq in _ESCAPE_MAP:
            # \r \n \t \\ resolve to single ASCII control bytes.
            result += _ESCAPE_MAP[seq].encode("utf-8")
        else:
            # \xHH — the regex guarantees exactly two hex digits (0x00-0xFF).
            result.append(int(seq[2:], 16))
        pos = m.end()
    result += s[pos:].encode("utf-8")
    return bytes(result)


def has_incomplete_byte_escape(s: str) -> bool:
    r"""Whether ``s`` holds a ``\x`` that ``encode_escape_sequences`` does not
    read as a byte (fewer than two hex digits after it), and so would send as
    typed. An escaped backslash before an ``x`` (``\\x``) is not one."""
    return any("\\x" in literal for literal in ESCAPE_SEQUENCE.split(s))


def high_characters(s: str) -> list[str]:
    """The characters of ``s`` from U+0080 to U+00FF, each once, in order: what
    a byte above 7F becomes when YAML reads its escape in double quotes, and
    what ``encode_escape_sequences`` sends as two bytes."""
    return list(dict.fromkeys(char for char in s if "\x80" <= char <= "\xff"))


def escaped_bytes(s: str) -> str:
    r"""``s`` with each of its ``high_characters``, and each control character,
    typed as the escape for the one byte it names, so
    ``encode_escape_sequences`` sends that byte. An escape already typed stays."""
    return re.sub(f"{ESCAPE_SEQUENCE.pattern}|[\\\x00-\x1f\x7f-\xff]", _as_escape, s)


def _as_escape(found: re.Match[str]) -> str:
    text = found.group(0)
    if len(text) > 1:
        return text
    named = {char: escape for escape, char in _ESCAPE_MAP.items()}
    return named.get(text) or f"\\x{ord(text):02X}"


def received_text(data: bytes) -> str:
    """Bytes off the wire as the text a reader matches them by: UTF-8, a byte
    that is not text read as U+FFFD. The simulator's dispatcher reads what
    arrives through it, the way the running driver's line reader decodes a
    reply."""
    return data.decode("utf-8", errors="replace")


def sent_text(s: str) -> str:
    r"""A line written with escapes, as the text it reads as at the far end:
    the bytes ``encode_escape_sequences`` sends, read by ``received_text``.
    What the simulator recognises a line the driver sends by, so an escaped
    byte above 7F (``\xFE``, never valid UTF-8 alone) matches what arrives."""
    return received_text(encode_escape_sequences(s))


def pack_length_prefix(value: int, size: int, endian: str = "big") -> bytes:
    """Pack an integer length into a fixed-width big/little-endian field.

    The send-side counterpart to :class:`LengthPrefixFrameParser` — used by a
    driver's ``send_frame`` block to build the computed data-length field of a
    binary packet header (e.g. an AV receiver protocol's 4-byte big-endian
    length that a static ``command_prefix`` can't express, since it varies
    per message). ``size`` is
    the field width in bytes; ``endian`` is "big" (default) or "little". A value
    too large for the field raises OverflowError — a genuine protocol error the
    author should see, not silently truncate.
    """
    if size < 1:
        raise ValueError("length field size must be >= 1")
    order = "little" if endian == "little" else "big"
    return int(value).to_bytes(size, order)


def checksum_xor(data: bytes) -> int:
    """XOR all bytes together. Common in display control protocols."""
    result = 0
    for b in data:
        result ^= b
    return result


def checksum_sum(data: bytes, mask: int = 0xFF) -> int:
    """Sum all bytes, masked to fit in one byte. Common in many protocols."""
    return sum(data) & mask


def crc16_ccitt(data: bytes, init: int = 0xFFFF) -> int:
    """
    CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF).

    Used by some advanced AV control protocols and industrial devices.
    """
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc = crc << 1
            crc &= 0xFFFF
    return crc


def hex_dump(data: bytes, width: int = 16) -> str:
    """
    Format bytes as a hex dump string for logging.

    Example output::

        00: AA 11 FE 01 00 00 01 11  |........|
        08: 0D 0A                    |..|
    """
    lines: list[str] = []
    for offset in range(0, len(data), width):
        chunk = data[offset : offset + width]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{offset:04X}: {hex_part:<{width * 3}}  |{ascii_part}|")
    return "\n".join(lines)


def _require_escape_char_mapped(
    escape_char: int,
    special: dict[int, int] | None,
) -> dict[int, int]:
    """Resolve ``special``, enforcing that ``escape_char`` is one of its keys.

    A framed binary protocol must escape its own escape byte, otherwise a raw
    escape byte in the payload is indistinguishable from an escape prefix on
    the way back out. ``None`` gets the self-escaping default; a caller-supplied
    map missing ``escape_char`` is a corruption-prone mistake, so raise.
    """
    if special is None:
        return {escape_char: escape_char}
    if escape_char not in special:
        raise ValueError(
            f"escape_char 0x{escape_char:02X} must be a key in `special` "
            f"(map it to itself, e.g. {{0x{escape_char:02X}: 0x{escape_char:02X}}}); "
            f"without it a raw escape byte is left unescaped and corrupts the "
            f"stream on the round-trip"
        )
    return special


def escape_bytes(
    data: bytes,
    escape_char: int = 0xFE,
    special: dict[int, int] | None = None,
) -> bytes:
    """
    Escape special bytes by prefixing with an escape character.

    Args:
        data: Raw bytes to escape.
        escape_char: The escape prefix byte.
        special: Map of byte_value -> escaped_value. If None, defaults to
                 escaping the escape_char itself (0xFE -> 0xFE 0xFE).

    ``escape_char`` MUST be a key in ``special`` (map it to itself). If it is
    not, a raw ``escape_char`` byte in ``data`` is emitted unescaped, and
    ``unescape_bytes`` then reads it as an escape prefix and silently corrupts
    the stream — so a missing key raises ValueError rather than corrupting.
    """
    special = _require_escape_char_mapped(escape_char, special)
    result = bytearray()
    for b in data:
        if b in special:
            result.append(escape_char)
            result.append(special[b])
        else:
            result.append(b)
    return bytes(result)


def unescape_bytes(
    data: bytes,
    escape_char: int = 0xFE,
    special: dict[int, int] | None = None,
) -> bytes:
    """
    Reverse of escape_bytes — remove escape prefixes.

    Args:
        data: Escaped bytes.
        escape_char: The escape prefix byte.
        special: Map of escaped_value -> original_byte. If None, defaults to
                 unescaping the escape_char itself (0xFE 0xFE -> 0xFE).

    ``escape_char`` MUST be a key in ``special`` (map it to itself) so it
    mirrors ``escape_bytes`` exactly; a missing key raises ValueError rather
    than silently mis-decoding an escaped escape byte.
    """
    special = _require_escape_char_mapped(escape_char, special)
    result = bytearray()
    i = 0
    while i < len(data):
        if data[i] == escape_char and i + 1 < len(data):
            next_byte = data[i + 1]
            if next_byte in special:
                result.append(special[next_byte])
                i += 2
                continue
        result.append(data[i])
        i += 1
    return bytes(result)
