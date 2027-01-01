"""A theme in a collection: the one a page of it has for its own, copied as it
is, and checked again when a collection is opened, since the file came from
elsewhere. One that comes with OpenAVC is on every system and is only named."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from openavc.core.themes import ID_PATTERN, ThemeRefused, check_theme, is_builtin

#: What makes a value of a theme load something from an address, or hides that it does.
_LOADS = re.compile(r"\\|\b(url|src|image|image-set)\(", re.IGNORECASE)
#: The most of an id that is kept in front of a number, with room left in it for one.
_ROOM_FOR_A_NUMBER = 56


def comes_with_openavc(id_: str) -> bool:
    return bool(ID_PATTERN.fullmatch(id_)) and is_builtin(id_)


def theme_problem(id_: str, theme: Any) -> str | None:
    """Why a theme cannot be in a collection under an id, None when it can."""
    try:
        check_theme(theme)
    except ThemeRefused as refused:
        return str(refused)
    if theme["id"] != id_:
        return f"Its id is {theme['id']} inside."
    if any(isinstance(value, str) and _LOADS.search(value) for value in theme["variables"].values()):
        return "One of its values loads something from an address."
    return None


def is_same_look(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two themes draw the same, whatever each is called."""
    return _look(one) == _look(other)


def _look(theme: Mapping[str, Any]) -> dict[str, Any]:
    return {name: theme.get(name) or {} for name in ("variables", "element_defaults", "page_defaults")}


def numbered_ids(id_: str) -> Iterator[str]:
    """The id, and then it with a number after it."""
    yield id_
    number = 2
    while True:
        yield f"{id_[:_ROOM_FOR_A_NUMBER]}-{number}"
        number += 1
