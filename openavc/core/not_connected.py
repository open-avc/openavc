"""THE name written where something in a project is not connected, or not set
yet: a device, a page, a child entity, a command, a status or a value that a
collection uses and the project has nothing for so far.

Nothing has such a name, so what names it does nothing: a command that has one
is refused before it is sent (``core/command_gates.refuse_not_connected``), and
no status is ever equal to one. ``core/collection_connect`` finds it again by
the name it was made from.
"""

from __future__ import annotations

from typing import Any

_OPEN = "not_connected_"


def open_name(name: str) -> str:
    """The name written in place of one, the same for one that is open already."""
    return _OPEN + closed_name(name)


def closed_name(name: str) -> str:
    """The name it was saved with, whether or not it is connected."""
    return name.removeprefix(_OPEN)


def is_open(value: Any) -> bool:
    """Whether a value is one written where something is not connected."""
    return isinstance(value, str) and value.startswith(_OPEN)
