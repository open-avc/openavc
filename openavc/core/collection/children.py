"""Which child entity of the project's device each one a collection uses becomes.

One a collection uses is one question however many places use it, and there is
no question when the device has only one, or when every one of several is there
and free. Added again, it starts at the next one without it
(``core/collection/already``). Every one the device has is always there to
pick. Those it only picks from stay as they are, and so do the ones beside
them, which are asked: a second matrix lists the same outputs. Where the device
has others, they are those in turn, whatever else has them already. A device that
has not said yet which it has keeps the ones it was saved with, said to be
unsure: one that may not exist is never offered. Those that always stay the
same (``Children.fixed``) are asked only when the device has others in their
place: one with fewer may get the rest later. Those on a driver's whole page
are examples, and nobody is asked about them (``core/collection/examples``). On
another make of device it is ``core/collection/children_there``.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from openavc.core.collection.choice import Option, Typed
from openavc.core.collection.file import Children
from openavc.core.collection.names import Ref, Shape
from openavc.core.collection.room import Room
from openavc.core.not_connected import closed_name
from openavc.drivers.child_ids import declared_child_ids, integer_id_range
from openavc.ui.live_names import plain


class Settled(NamedTuple):
    """The one a used zone becomes, empty when it is not known, whether a
    person has to look at it, what to tell them, and whether it was kept with
    nothing to check it against."""

    id: str
    ask: bool = False
    note: str = ""
    unsure: bool = False


def child_words(child_type: str, id_: str, name: str) -> str:
    """What a zone or channel is called on screen: ``Bar (zone 02)``,
    ``Zone 02`` for one nobody has named, or its name alone when that already
    says which one it is (``Zone 2``)."""
    numbered = f"{child_type.replace('_', ' ')} {closed_name(id_)}"
    if not name:
        return numbered[:1].upper() + numbered[1:]
    return name if plain(name) == plain(numbered) else f"{name} ({numbered})"


def children_of(room: Room, device: str, child_type: str) -> dict[str, str]:
    """A device's zones or channels as state keys spell them, each with its
    name, empty for one without: what it has now, what its driver declares,
    and what the project names."""
    definition = (room.info(device).get("child_entity_types") or {}).get(child_type)
    if definition is None:
        return {}
    named = room.devices[device].child_entities.get(child_type) or {}
    labels = [
        *((id_, "") for id_ in _declared(room, device, definition)),
        *room.installed.children(device, child_type).items(),
        *((id_, child.label) for id_, child in named.items()),
    ]
    return _by_state_key(room.shape(device), child_type, labels)


def sure_of(room: Room, device: str, child_type: str) -> list[str]:
    """Those of a type a device has for certain, in order: what its driver
    declares and what the equipment itself has said, not what a simulator or
    a name in the project has."""
    definition = (room.info(device).get("child_entity_types") or {}).get(child_type)
    if definition is None:
        return []
    ids = [*_declared(room, device, definition), *room.installed.own_children(device, child_type)]
    return list(_by_state_key(room.shape(device), child_type, ((id_, "") for id_ in ids)))


def can_be_one(room: Room, child: Ref) -> bool:
    """Whether what a reading says can be a child entity. Any number can, also
    of one the device does not have now. A word may be its word for none of them."""
    is_numbered = room.shape(child.device).is_numbered(child.child_type)
    return is_numbered or child.name in children_of(room, child.device, child.child_type)


def _by_state_key(shape: Shape, child_type: str, labels: Iterable[tuple[Any, str]]) -> dict[str, str]:
    """Each id as a state key spells it, in order, with the last name given it."""
    found: dict[str, str] = {}
    for id_, label in labels:
        text = shape.child_text(child_type, id_)
        if text is not None:
            found[text] = label or found.get(text, "")
    return {id_: found[id_] for id_ in sorted(found, key=in_order)}


def _declared(room: Room, device: str, definition: Mapping[str, Any]) -> Collection[Any]:
    config = {**(room.info(device).get("default_config") or {}), **room.devices[device].config}
    return declared_child_ids(definition, config) or ()


class Found(NamedTuple):
    """What one used can become, every one the device has, and what it does.
    One of a device that has not said which it has is written in."""

    options: list[Option]
    settled: Settled
    typed: Typed | None = None


def written_in(shape: Shape, child_type: str, before: str = "") -> Typed | None:
    """How the id of one is written in, None for a type the device does not have."""
    definition = shape.child_types.get(child_type)
    if definition is None:
        return None
    if not shape.is_numbered(child_type):
        return Typed(before=before, is_id=True)
    form = definition.get("id_format")
    low, high = integer_id_range(form)
    return Typed(True, low, high, before, is_id=True, digits=len(shape.child_text(child_type, low) or ""))


@dataclass(frozen=True)
class ChildrenHere:
    """On a device of the same make. Those in ``busy`` have it already, and come last."""

    room: Room
    device: str
    type_: str
    busy: set[str]

    def found(self, uses: Children) -> dict[str, Found]:
        """What each one in ``uses`` becomes."""
        used, has = {closed_name(name): name for name in sorted(uses.used)}, children_of(self.room, self.device, self.type_)
        options = _options(self.type_, has, self.busy)
        typed = None if has else written_in(self.room.shape(self.device), self.type_)
        return {name: Found(options, one, typed) for name, one in self._settled(uses, used, has, options).items()}

    def _settled(self, uses: Children, used: Mapping[str, str], has: Mapping[str, str], options: list[Option]) -> dict[str, Settled]:
        if uses.examples:
            there = example_places(self.room, self.device, self.type_, used)
            return {name: Settled(there[id_] or id_) for id_, name in used.items()}
        if uses.fixed:
            return _fixed(used, has, uses.fixed)
        if not has:
            return kept_in(self.room, self.device, self.type_, used)
        found = _settled(list(used), list(has), self.busy, bool(uses.picked))
        return {name: _with_why(one, id_, id_ in self.busy, options) for (id_, name), one in zip(used.items(), found)}


def example_places(room: Room, device: str, child_type: str, used: Iterable[str]) -> dict[str, str]:
    """What each example is, by its id: what took its place before, itself
    where the device has that one, or the next one that none of them is.
    Empty for one that there is none for yet."""
    took, has = room.devices[device].examples.get(child_type) or {}, sure_of(room, device, child_type)
    return _in_turn({id_: took.get(id_, "") for id_ in {*used, *took}}, has)


def _in_turn(took: Mapping[str, str], has: Collection[str]) -> dict[str, str]:
    """Each one as it is where that is known, itself where the device has that
    one, or the next one that none of them is. Empty once there is none left."""
    found = {id_: took[id_] or (id_ if id_ in has else "") for id_ in sorted(took, key=in_order)}
    free = iter([id_ for id_ in has if id_ not in found.values()])
    return {id_: one or next(free, "") for id_, one in found.items()}


def _options(child_type: str, has: Mapping[str, str], busy: set[str]) -> list[Option]:
    return [Option(id_, child_words(child_type, id_, has[id_]), USED if id_ in busy else "") for id_ in free_first(has, busy)]


def _with_why(one: Settled, was: str, is_used: bool, options: list[Option]) -> Settled:
    """With why it is not the same one, where that is there and in use."""
    called = next((option.name for option in options if option.id == was), "")
    return one._replace(note=f"{called} is used in this project already.") if one.id and one.id != was and is_used and called else one


#: Said beside one that something in the project works already.
USED = "Used in this project already"


def busy_in(room: Room, device: str, child_type: str, uses: Children) -> set[str]:
    """Those that something in the project uses, and not the ones that are
    only picked from, which is none where all of them are."""
    if uses.used.keys() <= set(uses.picked):
        return set()
    busy = {use.name for use in room.child_uses if (use.device, use.child_type) == (device, child_type)}
    return busy - {closed_name(name) for name in uses.picked}


def free_first(has: Iterable[str], busy: set[str]) -> list[str]:
    return sorted(has, key=lambda id_: id_ in busy)


def kept_in(room: Room, device: str, child_type: str, used: Mapping[str, str]) -> dict[str, Settled]:
    """Those of a device that has not said which it has."""
    note = _why_kept(room, device, child_type)
    return {name: Settled(id_, note=note, unsure=True) for id_, name in used.items()}


def _why_kept(room: Room, device: str, child_type: str) -> str:
    called = room.devices[device].name
    if room.info(device) and child_type not in room.shape(device).child_types:
        return f"{called} has no {child_type.replace('_', ' ')} to use for it."
    return f"{called} has not reported any {child_type.replace('_', ' ')} yet. Check that this is the right one."


def _fixed(used: Mapping[str, str], has: Mapping[str, str], why: str) -> dict[str, Settled]:
    """Each stays as it is unless the device has others and not that one."""
    is_smaller = has.keys() <= used.keys()
    return {name: Settled(id_, note=why) if is_smaller or id_ in has else Settled("", ask=True, note=why) for id_, name in used.items()}


def _settled(used: list[str], has: list[str], busy: set[str], picks: bool) -> list[Settled]:
    if len(used) == len(has) == 1:
        return [Settled(has[0])]
    in_use = busy.intersection(used)
    stay = picks or not in_use
    if stay and set(used) <= set(has):
        return [Settled(name, ask=len(used) == 1 or name in in_use) for name in used]
    return [Settled(id_, ask=True) for id_ in _next_ones(used, has, busy, picks)]


def _next_ones(used: list[str], has: list[str], busy: set[str], picks: bool) -> list[str]:
    """The next ones without it. When there are not enough, or one is only
    picked from, the same again and the device's own in turn for the others."""
    free = [id_ for id_ in has if id_ not in busy]
    if not picks and len(free) >= len(used):
        return free[:len(used)]
    there = _in_turn(dict.fromkeys(used, ""), has)
    return [there[name] for name in used]


def in_order(name: str) -> tuple[bool, int, str]:
    return (not name.isdecimal(), int(name) if name.isdecimal() else 0, name)

