"""Where one add of a collection is in the project, and what it is connected to:
what tells two adds of the same collection apart in a list."""

from __future__ import annotations

from collections.abc import Iterable

from openavc.core.collection_children import child_words, children_of
from openavc.core.collection_devices import role_words
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_record import parts_of, read_parts
from openavc.core.collection_names import CHILD, CONTROL, DEVICE, PAGE, Ref
from openavc.core.collection_room import Room
from openavc.core.not_connected import closed_name, open_name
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
    return [name for device, children in connected_to(room, record).items() for name in _named(room, device, children)]


def connected_to(room: Room, record: AddedCollection) -> dict[str, dict[tuple[str, str], None]]:
    """Each device here it uses, by its id, with the zones or channels of it."""
    used: dict[str, dict[tuple[str, str], None]] = {}

    def visit(ref: Ref, where: str) -> str:
        if ref.kind == DEVICE:
            used.setdefault(ref.name, {})
        elif ref.kind == CHILD and closed_name(ref.name) == ref.name:
            used.setdefault(ref.device, {})[ref.child_type, ref.name] = None
        return ref.name

    read_parts(room, parts_of(record), room.walk(visit))
    return {device: children for device, children in used.items() if room.is_device(device)}


def lacks(record: AddedCollection) -> list[str]:
    """The devices that one open to be changed uses and this project does not have."""
    edit = record.editing
    if edit is None:
        return []
    devices = edit.about.get("devices", {}).items()
    return [role_words(DeviceRole.model_validate(role)) for id_, role in devices if open_name(id_) in edit.names.get(DEVICE, {})]


def _named(room: Room, device: str, children: Iterable[tuple[str, str]]) -> list[str]:
    return [room.devices[device].name, *(
        child_words(child_type, id_, children_of(room, device, child_type).get(id_, "")) for child_type, id_ in children
    )]
