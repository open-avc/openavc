"""Where one add of a collection is in the project, and what it is connected to:
what tells two adds of the same collection apart in a list."""

from __future__ import annotations

from collections.abc import Iterable

from openavc.core.collection_children import child_words, children_of
from openavc.core.collection_record import content, parts_of
from openavc.core.collection_refs import CHILD, CONTROL, DEVICE, MACRO, PAGE, Ref, References, closed_name
from openavc.core.collection_room import Room
from openavc.core.project_loader import AddedCollection


def pages_of(room: Room, record: AddedCollection) -> list[str]:
    """The names of the pages it brought, and of those its controls are on."""
    came, controls = record.parts.get(PAGE, {}), record.parts.get(CONTROL, {})
    return [
        page.name for page in room.project.ui.pages
        if page.id in came or any(element.id in controls for element in page.elements)
    ]


def uses_of(room: Room, record: AddedCollection) -> list[str]:
    """Each device it is connected to, followed by the zones or channels of it."""
    used: dict[str, dict[tuple[str, str], None]] = {}

    def visit(ref: Ref, where: str) -> str:
        if ref.kind == DEVICE:
            used.setdefault(ref.name, {})
        elif ref.kind == CHILD and closed_name(ref.name) == ref.name:
            used.setdefault(ref.device, {})[ref.child_type, ref.name] = None
        return ref.name

    walk = References(visit, room.shape)
    read = {PAGE: walk.page, CONTROL: walk.control, MACRO: walk.macro}
    for part in parts_of(record):
        held = content(room, part) if part.kind in read else None
        if held is not None:
            read[part.kind](held)
    return [name for device, children in used.items() if room.is_device(device) for name in _named(room, device, children)]


def _named(room: Room, device: str, children: Iterable[tuple[str, str]]) -> list[str]:
    return [room.devices[device].name, *(
        child_words(child_type, id_, children_of(room, device, child_type).get(id_, "")) for child_type, id_ in children
    )]
