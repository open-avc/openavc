"""A heading that is the name of a child entity a collection was saved with, such
as ``Bar`` over that zone's level: in another project it says what the one in
its place is called there. Only text that is that name and nothing more is
changed, and only where it can mean one of them. A page that is called what a
device was is called what the one in its place is.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from typing import Any

from openavc.core.collection_children import child_words, children_of
from openavc.core.collection_choice import child_of, device_key
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_match import Match
from openavc.core.collection_names import CHILD
from openavc.core.collection_room import Room

#: What is written on a control.
_WRITTEN = ("label", "text")


def retitle(room: Room, match: Match, roles: Mapping[str, DeviceRole], controls: Iterable[Any], only: Set[str] | None = None) -> None:
    """Change it on each of ``controls``, for ``only`` those choices when they are given."""
    titles = _titles(room, match, roles, only)
    for control in controls:
        for field in _WRITTEN:
            new = titles.get(getattr(control, field, None) or "")
            if new:
                setattr(control, field, new)


def page_title(room: Room, match: Match, roles: Mapping[str, DeviceRole], name: str) -> str:
    """What a page is called here."""
    there = {match.chosen(device_key(id_)) for id_, role in roles.items() if name in (role.name, role.driver_name)}
    names = {room.devices[device].name for device in there if device in room.devices}
    return names.pop() if len(names) == 1 else name


def _titles(room: Room, match: Match, roles: Mapping[str, DeviceRole], only: Set[str] | None) -> dict[str, str]:
    """What each name becomes, none for one that would become two."""
    found: dict[str, set[str]] = {}
    for key in match.choices:
        if key.startswith(f"{CHILD}:") and (only is None or key in only):
            was, now = _names(room, match, roles, key)
            if was and now:
                found.setdefault(was, set()).add(now)
    return {was: next(iter(now)) for was, now in found.items() if len(now) == 1}


def _names(room: Room, match: Match, roles: Mapping[str, DeviceRole], key: str) -> tuple[str, str]:
    """What one was called, and what the one in its place is; empty where nobody has said."""
    role, child_type, used = child_of(key)
    held, id_, device = roles.get(role), match.written(key), match.chosen(device_key(role))
    was = held.children[child_type].used.get(used, "") if held and child_type in held.children else ""
    there = match.child_type(role, child_type)
    if not (was and id_ and device in room.devices):
        return was, ""
    called = children_of(room, device, there).get(id_)
    if called is None or (not called and id_ == used):
        return was, ""
    return was, called or child_words(there, id_, "")
