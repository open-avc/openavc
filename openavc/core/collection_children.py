"""Which zone or channel of the project's device each one a collection uses becomes.

One a collection uses is one question however many places use it, and there is
no question when the device has only one, or when every one of several is there
and free. Added again, it starts at the next one nothing uses, except for those
it only picks from: a second matrix lists the same outputs. A device whose
zones are not known yet keeps the ones it was saved with, said to be unsure:
one that may not exist is never offered.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any, NamedTuple

from openavc.core.collection_file import Children
from openavc.core.collection_refs import CHILD, PICK, Ref, References, Shape, closed_name
from openavc.core.collection_room import Room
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
    """What a zone or channel is called on screen: ``Bar (zone 02)``, or
    ``Zone 02`` for one nobody has named."""
    numbered = f"{child_type.replace('_', ' ')} {closed_name(id_)}"
    return f"{name} ({numbered})" if name else numbered[:1].upper() + numbered[1:]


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


def settle(room: Room, device: str, child_type: str, uses: Children) -> dict[str, Settled]:
    """What each one in ``uses`` becomes on ``device``."""
    used, has = {closed_name(name): name for name in sorted(uses.used)}, children_of(room, device, child_type)
    if not has:
        note = f"Kept as saved. Check it once {room.devices[device].name} is online."
        return {name: Settled(id_, note=note, unsure=True) for id_, name in used.items()}
    if uses.fixed:
        return {name: _fixed(id_, id_ in has, uses.fixed) for id_, name in used.items()}
    busy = _busy(room, device, child_type) - {closed_name(name) for name in uses.picked}
    return dict(zip(used.values(), _settled(list(used), list(has), busy)))


def _fixed(id_: str, is_there: bool, why: str) -> Settled:
    """One that always stays the same, asked only where there is no such one."""
    return Settled(id_, note=why) if is_there else Settled("", ask=True, note=why)


def _settled(used: list[str], has: list[str], busy: Collection[str]) -> list[Settled]:
    if len(used) == len(has) == 1:
        return [Settled(has[0])]
    free = [id_ for id_ in has if id_ not in busy]
    if set(used) <= set(free):
        return [Settled(name, ask=len(used) == 1) for name in used]
    if len(free) >= len(used):
        return [Settled(id_, ask=True) for id_ in free[:len(used)]]
    return [Settled(name if name in has else "", ask=True) for name in used]


def _busy(room: Room, device: str, child_type: str) -> set[str]:
    """The ones the project's pages and macros already work, not those they
    only pick from."""
    refs: list[Ref] = []

    def visit(ref: Ref, where: str) -> str:
        refs.append(ref)
        return ref.name

    walk = References(visit, room.shape)
    for page in room.project.ui.pages:
        walk.page(page.model_dump(mode="json"))
    for macro in room.project.macros:
        walk.macro(macro.model_dump(mode="json"))
    return {
        ref.name for ref in refs
        if (ref.kind, ref.device, ref.child_type) == (CHILD, device, child_type) and ref.use != PICK
    }


def _in_order(name: str) -> tuple[bool, int, str]:
    return (not name.isdecimal(), int(name) if name.isdecimal() else 0, name)

