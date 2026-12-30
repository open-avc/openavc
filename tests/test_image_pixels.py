"""An image's size from its first bytes, against files Pillow-free and by hand."""

import struct

import pytest

from openavc.core.collection_images import image_problem
from openavc.core.image_pixels import pixels


def _png(wide: int, high: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", wide, high) + b"\x08\x06\0\0\0"


def _jpeg(wide: int, high: int) -> bytes:
    app = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\0" * 9
    return b"\xff\xd8" + app + b"\xff" + b"\xff\xc2" + struct.pack(">HBHH", 17, 8, high, wide) + b"\0" * 10


def _webp(form: bytes, body: bytes) -> bytes:
    return b"RIFF\0\0\0\0WEBP" + form + b"\0\0\0\0" + body


@pytest.mark.parametrize("data", [
    _png(300, 200), b"GIF89a" + struct.pack("<HH", 300, 200),
    b"BM" + b"\0" * 16 + struct.pack("<ii", 300, -200), _jpeg(300, 200),
    _webp(b"VP8X", b"\0" * 4 + (299).to_bytes(3, "little") + (199).to_bytes(3, "little")),
    _webp(b"VP8L", b"\x2f" + struct.pack("<I", 299 | 199 << 14)),
    _webp(b"VP8 ", b"\0" * 6 + struct.pack("<HH", 300, 200)),
], ids=["png", "gif", "bmp", "jpeg", "webp_extended", "webp_lossless", "webp"])
def test_the_size_is_read(data):
    assert pixels(data) == (300, 200)


@pytest.mark.parametrize("data", [b"", b"<svg/>", b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff\xe0", b"\xff\xd8\x00\x00", _webp(b"ABCD", b"")])
def test_a_file_that_does_not_say(data):
    assert pixels(data) is None


def test_a_small_file_too_large_to_draw_is_no_part_of_a_collection():
    assert image_problem("wall.png", _png(4096, 4096)) is None
    assert "20000 by 20000" in image_problem("wall.png", _png(20000, 20000))
