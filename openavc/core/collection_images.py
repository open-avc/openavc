"""An image in a collection: read from the project's Assets, carried as text,
and checked again when a collection is opened, since the file came from elsewhere."""

from __future__ import annotations

import base64
import binascii
from pathlib import Path

from openavc.core.asset_tree import IMAGE_EXTENSIONS, svg_problem
from openavc.core.image_pixels import pixels
from openavc.utils.paths import is_link, passes_through_link, plain_file_in

MAX_IMAGE = 2 * 1024 * 1024
#: A small file can unpack into more than a panel has memory to draw.
MAX_PIXELS = 4096 * 4096


def image_problem(name: str, data: bytes) -> str | None:
    """Why an image cannot be in a collection, None when it can."""
    if not _plain_name(name) or Path(name).suffix.lower() not in IMAGE_EXTENSIONS:
        return "it is not an image in this project's Assets"
    if not data:
        return "it is empty"
    if len(data) > MAX_IMAGE:
        return "it is larger than 2 MB"
    wide, high = pixels(data) or (0, 0)
    if wide * high > MAX_PIXELS:
        return f"it is {wide} by {high} pixels, and the most is about 4096 by 4096"
    return svg_problem(data) if name.lower().endswith(".svg") else None


def _plain_name(name: str) -> bool:
    return bool(name) and not name.startswith(".") and not Path(name).is_reserved() and not any(
        c in '/\\:"*?<>|' or ord(c) < 32 for c in name
    )


def read_image(folder: Path, name: str) -> bytes | None:
    """A project image's bytes, None when there is no such plain file in the folder."""
    path = plain_file_in(folder, name) if _plain_name(name) else None
    if path is None or not path.is_file() or is_link(folder) or passes_through_link(folder, name):
        return None
    with path.open("rb") as file:
        return file.read(MAX_IMAGE + 1)


def pack(data: bytes) -> str:
    return base64.b64encode(data).decode()


def unpack(name: str, text: str) -> bytes:
    """The image's bytes. A ValueError says what is wrong with it."""
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(f"The image {name} is damaged.") from None
    problem = image_problem(name, data)
    if problem:
        raise ValueError(f"The image {name} cannot be used: {problem}.")
    return data
