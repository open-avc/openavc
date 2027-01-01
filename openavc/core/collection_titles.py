"""A heading that is the name of something a collection was saved with, a device
or its driver, or a child entity such as ``Bar`` over that zone's level: in
another project it says what the one in its place is called there. Only text
that is that name and nothing more is changed, and only where it can mean one
of them. A control with a live name (``ui/live_names``) keeps its words: they
stand in until there is a name, and a device's own name for one nobody has
named ("Encoder 001") is none. A page called what a device or its driver was is
called the same way, and so is the example of one: "Acme Display Example" is
"Bar TV Example".
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Set
from typing import Any

from openavc.core.collection_children import child_words, children_of
from openavc.core.collection_choice import child_of, device_key
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_match import Match
from openavc.core.collection_names import CHILD
from openavc.core.collection_room import Room
from openavc.ui.live_names import is_name, live_name_key, numbered

#: How the name of a driver's whole page ends: it is there to copy from.
EXAMPLE = " Example"
#: What is written on a control.
_WRITTEN = ("label", "text")


def retitle(room: Room, match: Match, roles: Mapping[str, DeviceRole], controls: Iterable[Any], only: Set[str] | None = None) -> None:
    """Change it on each of ``controls``, for ``only`` those choices when they are given."""
    titles = _titles(room, match, roles, only)
    for control in (one for one in controls if not live_name_key(one.bindings)):
        for field in _WRITTEN:
            new = titles.get(getattr(control, field, None) or "")
            if new:
                setattr(control, field, new)


def page_title(room: Room, match: Match, roles: Mapping[str, DeviceRole], name: str) -> str:
    """What a page is called here."""
    called = _one_each(now for _, now in _of_devices(room, match, roles))
    of = name.removesuffix(EXAMPLE)
    return called.get(of, of) + name[len(of):]


def _titles(room: Room, match: Match, roles: Mapping[str, DeviceRole], only: Set[str] | None) -> dict[str, str]:
    """What each name becomes."""
    children = ((key, _names(room, match, roles, key)) for key in match.choices if key.startswith(f"{CHILD}:"))
    return _one_each(now for key, now in [*_of_devices(room, match, roles), *children] if only is None or key in only)


def _one_each(names: Iterable[tuple[str, str]]) -> dict[str, str]:
    """What each name becomes, none for one that would become two."""
    found: dict[str, set[str]] = {}
    for was, now in names:
        if was and now:
            found.setdefault(was, set()).add(now)
    return {was: next(iter(now)) for was, now in found.items() if len(now) == 1}


def _of_devices(room: Room, match: Match, roles: Mapping[str, DeviceRole]) -> Iterator[tuple[str, tuple[str, str]]]:
    """Each device's name and its driver's, by the choice of it, with the name of the one in its place."""
    for id_, role in roles.items():
        key = device_key(id_)
        here = room.devices.get(match.chosen(key))
        if here:
            yield from ((key, (was, here.name)) for was in (role.name, role.driver_name))


def _names(room: Room, match: Match, roles: Mapping[str, DeviceRole], key: str) -> tuple[str, str]:
    """What one was called, and what the one in its place is; empty where nobody has said."""
    role, child_type, used = child_of(key)
    held, id_, device = roles.get(role), match.written(key), match.chosen(device_key(role))
    was = held.children[child_type].used.get(used, "") if held and child_type in held.children else ""
    there = match.child_type(role, child_type)
    if not (was and id_ and device in room.devices):
        return was, ""
    called = children_of(room, device, there).get(id_)
    if called and not is_name(called, numbered(there, room.shape(device).child_types.get(there), id_)):
        called = ""
    if called is None or (not called and id_ == used):
        return was, ""
    return was, called or child_words(there, id_, "")
