"""Which child entity of the project's device each one a collection uses becomes.

One a collection uses is one question however many places use it, and there is
no question when the device has only one, or when every one of several is there
and free. Added again, it starts at the next one nothing uses. Every one the
device has is always there to pick. Those it only picks from stay as they are,
and so do the ones beside them, which are asked: a second matrix lists the same
outputs. A device that has not said yet which it has keeps the ones it was
saved with, said to be unsure: one that may not exist is never offered. On
another make of device it is ``core/collection_children_there``.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any, NamedTuple

from openavc.core.collection_choice import Option
from openavc.core.collection_file import Children
from openavc.core.collection_names import Shape
from openavc.core.collection_room import Room
from openavc.core.not_connected import closed_name
from openavc.drivers.child_ids import declared_child_ids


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
    return name if _plain(name) == _plain(numbered) else f"{name} ({numbered})"


def _plain(words: str) -> list[str]:
    return [word.lstrip("0") for word in words.casefold().split()]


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


def _by_state_key(shape: Shape, child_type: str, labels: Iterable[tuple[Any, str]]) -> dict[str, str]:
    """Each id as a state key spells it, in order, with the last name given it."""
    found: dict[str, str] = {}
    for id_, label in labels:
        text = shape.child_text(child_type, id_)
        if text is not None:
            found[text] = label or found.get(text, "")
    return {id_: found[id_] for id_ in sorted(found, key=_in_order)}


def _declared(room: Room, device: str, definition: Mapping[str, Any]) -> Collection[Any]:
    config = {**(room.info(device).get("default_config") or {}), **room.devices[device].config}
    return declared_child_ids(definition, config) or ()


class Found(NamedTuple):
    """What one used can become, every one the device has, and what it does."""

    options: list[Option]
    settled: Settled


def on_the_same(room: Room, device: str, child_type: str, uses: Children) -> dict[str, Found]:
    """What each one in ``uses`` becomes on a device of the same make: those
    nothing uses yet come first."""
    used, has = {closed_name(name): name for name in sorted(uses.used)}, children_of(room, device, child_type)
    busy = busy_in(room, device, child_type, uses)
    options = [Option(id_, child_words(child_type, id_, has[id_]), USED if id_ in busy else "") for id_ in free_first(has, busy)]
    if not has:
        settled = kept_in(room, device, child_type, used)
    elif uses.fixed:
        settled = {name: _fixed(id_, id_ in has, uses.fixed) for id_, name in used.items()}
    else:
        settled = dict(zip(used.values(), _settled(list(used), list(has), busy, bool(uses.picked))))
    return {name: Found(options, one) for name, one in settled.items()}


#: Said beside one that something in the project works already.
USED = "Used in this project already"


def busy_in(room: Room, device: str, child_type: str, uses: Children) -> set[str]:
    """Those that something in the project uses, and not the ones that are only picked from."""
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
    return f"Kept as saved. Check it once {called} is online."


def _fixed(id_: str, is_there: bool, why: str) -> Settled:
    """One that always stays the same, asked only where there is no such one."""
    return Settled(id_, note=why) if is_there else Settled("", ask=True, note=why)


def _settled(used: list[str], has: list[str], busy: set[str], picks: bool) -> list[Settled]:
    if len(used) == len(has) == 1:
        return [Settled(has[0])]
    in_use = busy.intersection(used)
    stay = picks or not in_use
    if stay and set(used) <= set(has):
        return [Settled(name, ask=len(used) == 1 or name in in_use) for name in used]
    return [Settled(id_, ask=True) for id_ in _next_free(used, has, busy)]


def _next_free(used: list[str], has: list[str], busy: set[str]) -> list[str]:
    """The next ones nothing uses, or the same again when there are not enough,
    empty for one the device does not have."""
    free = [id_ for id_ in has if id_ not in busy][:len(used)]
    return free if len(free) == len(used) else [name if name in has else "" for name in used]


def _in_order(name: str) -> tuple[bool, int, str]:
    return (not name.isdecimal(), int(name) if name.isdecimal() else 0, name)

