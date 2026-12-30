"""How many pixels an image file has, read from its first bytes without drawing it."""

from __future__ import annotations

import struct


def pixels(data: bytes) -> tuple[int, int] | None:
    """Width and height, None for a file that does not say (an SVG, or one that is damaged)."""
    try:
        return next((read(data) for starts, read in _READERS if data.startswith(starts)), None)
    except (struct.error, IndexError):
        return None


def _png(data: bytes) -> tuple[int, int]:
    return struct.unpack_from(">II", data, 16)


def _gif(data: bytes) -> tuple[int, int]:
    return struct.unpack_from("<HH", data, 6)


def _bmp(data: bytes) -> tuple[int, int]:
    wide, high = struct.unpack_from("<ii", data, 18)
    return abs(wide), abs(high)


def _webp(data: bytes) -> tuple[int, int] | None:
    form = data[12:16]
    if form == b"VP8X":
        return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
    if form == b"VP8L":
        packed, = struct.unpack_from("<I", data, 21)
        return 1 + (packed & 0x3FFF), 1 + (packed >> 14 & 0x3FFF)
    if form == b"VP8 ":
        wide, high = struct.unpack_from("<HH", data, 26)
        return wide & 0x3FFF, high & 0x3FFF
    return None


#: The JPEG segments that hold the size: every start of frame.
_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def _jpeg(data: bytes) -> tuple[int, int] | None:
    at = 2
    while data[at] == 0xFF:
        kind = data[at + 1]
        if kind == 0xFF:  # padding before a marker
            at += 1
            continue
        length, = struct.unpack_from(">H", data, at + 2)
        if kind in _FRAMES:
            high, wide = struct.unpack_from(">HH", data, at + 5)
            return wide, high
        at += 2 + length
    return None


_READERS = (
    (b"\x89PNG\r\n\x1a\n", _png), (b"GIF8", _gif), (b"BM", _bmp), (b"RIFF", _webp), (b"\xff\xd8", _jpeg),
)
