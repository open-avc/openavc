"""A heading that is the name of something a collection was saved with, a device
or its driver, or a child entity such as ``Bar`` over that zone's level: in
another project it says what the one in its place is called there. Only text
that is that name and nothing more is changed, and only where it can mean one
of them. A page called what a device or its driver was is called the same way, and
so is the example of one: "Acme Display Example" is "Bar TV Example".

A control with a live name (``ui/live_names``) says what its device calls it, and
its own words only stand in until there is a name: a device's own name for one
nobody has named ("Encoder 001") is none. They stay, except on another child
entity than the one they were written for. The number they end with is then the
one's here ("Display 1" is "Display 3" on decoder 3), and a name is its name.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Set
from typing import Any, NamedTuple

from openavc.core.collection.children import child_words, children_of
from openavc.core.collection.choice import child_of, device_key
from openavc.core.collection.file import DeviceRole
from openavc.core.collection.match import Match
from openavc.core.collection.names import CHILD
from openavc.core.collection.room import Room
from openavc.ui.live_names import NameKey, is_name, live_name_key, name_key, named_rows, numbered

#: How the name of a driver's whole page ends: it is there to copy from.
EXAMPLE = " Example"
#: What is written on a control.
_WRITTEN = ("label", "text")
#: The number some words end with.
_NUMBER = re.compile(r"\d+$")


class _Moved(NamedTuple):
    """A child entity that is another one here: what the one it was written for
    is called and its number, and the same of this one. With a word for an id, neither has a number."""

    was: str
    now: str
    old: int | None
    new: int | None

    def stands_in(self, words: str) -> str:
        """What stands in for the name of the one it is now."""
        number = _NUMBER.search(words)
        if number and int(number[0]) == self.old:
            return words[:number.start()] + str(self.new).zfill(len(number[0]))
        return self.now or words if words == self.was else words


class _Words(NamedTuple):
    """What becomes of words: what each title is here, and the child entities that are other ones here."""

    room: Room
    titles: Mapping[str, str]
    moved: Mapping[NameKey | None, list[_Moved]]

    def here(self, words: str, live: str) -> str:
        """Some words as they are here, over the live name they stand in for, if any."""
        if not live:
            return self.titles.get(words) or words
        of = name_key(live, lambda device: self.room.info(device).get("child_entity_types"))
        # Two that are one here: the words say which of them they were written for.
        return next((new for new in (one.stands_in(words) for one in self.moved.get(of, ())) if new != words), words)


def retitle(room: Room, match: Match, roles: Mapping[str, DeviceRole], controls: Iterable[Any], only: Set[str] | None = None) -> None:
    """Change it on each of ``controls``, for ``only`` those choices when they are given."""
    _write(controls, _Words(room, _titles(room, match, roles, only), _moved(room, match, roles, only)))


def renumber(room: Room, controls: Iterable[Any], new: Mapping[NameKey, str]) -> None:
    """Change the number in what stands in for a live name on each of
    ``controls``: ``new`` has the id each child entity's place had before, by the one it is."""
    numbers = {here: (int(was), int(here.child)) for here, was in new.items() if (was + here.child).isdecimal()}
    _write(controls, _Words(room, {}, {here: [_Moved("", "", *both)] for here, both in numbers.items()}))


def _write(controls: Iterable[Any], words: _Words) -> None:
    for control in controls:
        live = live_name_key(control.bindings)
        for field in (one for one in _WRITTEN if getattr(control, one, None)):
            setattr(control, field, words.here(getattr(control, field), live))
        for _, key, row in (one for one in named_rows(control) if isinstance(one[2].get("label"), str)):
            row["label"] = words.here(row["label"], key)


def _moved(room: Room, match: Match, roles: Mapping[str, DeviceRole], only: Set[str] | None) -> dict[NameKey | None, list[_Moved]]:
    """Each child entity that is another one here, by the one it is."""
    found: dict[NameKey | None, list[_Moved]] = {}
    for key in _children(match, only):
        role, child_type, used = child_of(key)
        id_ = match.written(key)
        if id_ not in ("", used):
            here = NameKey(match.chosen(device_key(role)), match.child_type(role, child_type), id_)
            numbers = (int(used), int(id_)) if (used + id_).isdecimal() else (None, None)
            found.setdefault(here, []).append(_Moved(*_names(room, match, roles, key), *numbers))
    return found


def _children(match: Match, only: Set[str] | None) -> list[str]:
    """The choices that are child entities."""
    return [key for key in match.choices if key.startswith(f"{CHILD}:") and (only is None or key in only)]


def page_title(room: Room, match: Match, roles: Mapping[str, DeviceRole], name: str) -> str:
    """What a page is called here."""
    called = _one_each(now for _, now in _of_devices(room, match, roles))
    of = name.removesuffix(EXAMPLE)
    return called.get(of, of) + name[len(of):]


def _titles(room: Room, match: Match, roles: Mapping[str, DeviceRole], only: Set[str] | None) -> dict[str, str]:
    """What each name becomes."""
    devices = (now for key, now in _of_devices(room, match, roles) if only is None or key in only)
    return _one_each([*devices, *(_names(room, match, roles, key) for key in _children(match, only))])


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
