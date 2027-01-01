"""THE name written where something in a project is not connected, or not set
yet: a device, a page, a child entity, a command, a status or a value that a
collection uses and the project has nothing for so far.

Nothing has such a name, so what names it does nothing: a command that has one
is refused before it is sent (``core/command_gates.refuse_not_connected``), and
no status is ever equal to one. ``core/collection/connect`` finds it again by
the name it was made from.
"""

from __future__ import annotations

from collections.abc import Mapping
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


def not_chosen(action: Mapping[str, Any]) -> str | None:
    """What is still to be chosen of the command a step or a control sends,
    None when nothing is. A device that is not here is another matter."""
    if is_open(action.get("command")):
        return "Its command is not chosen yet."
    params = action.get("params")
    if isinstance(params, Mapping) and any(map(is_open, params.values())):
        return "One of its command's values is not chosen yet."
    return None
