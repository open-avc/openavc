"""The child entities a driver's whole page was made on, which only stand for
those a device has (``Children.examples``): a light's id or a hardware address
is another one on every system.

Each is itself where the device has that one, else the next one the device has
that none of them is (``children.example_places``), and nobody is asked. One
there is nothing for yet waits, kept with its device in the project
(``DeviceConfig.examples``) until that one says what it has
(``core/collection/arrivals``). It is settled then wherever the project names
it, a copy of a control included: nobody means anything else by an address
their system does not have. A number somebody can have chosen ahead of the
device, so one is settled only on a page that came in. Once every one of them
is settled there is nothing kept, and nothing changes again.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from typing import NamedTuple

from openavc.core.collection.children import example_places
from openavc.core.collection.choice import device_key
from openavc.core.collection.file import DeviceRole
from openavc.core.collection.match import Match
from openavc.core.collection.names import CHILD, PAGE, Ref
from openavc.core.collection.record import mark_again, rewritten, unchanged
from openavc.core.collection.refs import References
from openavc.core.collection.room import Room
from openavc.core.collection.titles import renumber
from openavc.core.project_loader import DeviceConfig, ProjectConfig, UIElement
from openavc.ui.live_names import NameKey


def keep_waiting(room: Room, roles: Mapping[str, DeviceRole], match: Match, only: Collection[str] | None = None) -> None:
    """Keep what waits of the examples on each device just connected, those
    whose choices are in ``only`` when it is given."""
    for role, device in _connected(room, roles, match, only):
        for child_type, uses in role.children.items():
            if uses.examples:
                _keep(device, child_type, example_places(room, device.id, child_type, uses.used))


def _connected(
    room: Room, roles: Mapping[str, DeviceRole], match: Match, only: Collection[str] | None,
) -> Iterator[tuple[DeviceRole, DeviceConfig]]:
    for id_, role in roles.items():
        key = device_key(id_)
        device = room.devices.get(match.chosen(key)) if only is None or key in only else None
        if device is not None and device.driver == role.driver:
            yield role, device


def _keep(device: DeviceConfig, child_type: str, places: dict[str, str]) -> None:
    if all(places.values()):
        device.examples.pop(child_type, None)
    else:
        device.examples[child_type] = places


class Waiting(NamedTuple):
    """The examples of one type on a device that are not all settled."""

    device: str
    child_type: str


#: What takes the place of each example, by its id.
_New = Mapping[Waiting, Mapping[str, str]]


def waiting_in(project: ProjectConfig) -> set[Waiting]:
    return {Waiting(device.id, child_type) for device in project.devices for child_type in device.examples}


def settle(room: Room) -> bool:
    """Put each example that waited on the one that is there for it now, in
    the room's project. Whether that, or what is still to wait for, changed."""
    new: dict[Waiting, dict[str, str]] = {}
    for at in waiting_in(room.project):
        device = room.devices[at.device]
        took = device.examples[at.child_type]
        places = example_places(room, *at, took)
        if places != took:
            new[at] = {id_: one for id_, one in places.items() if one not in ("", id_, took[id_])}
            _keep(device, at.child_type, places)
    if any(new.values()):
        _write(room, new)
    return bool(new)


def _write(room: Room, new: _New) -> None:
    """Name the one that took the place of each, wherever it is meant."""
    records = room.project.added_collections
    as_it_came = [(record, unchanged(room, record)) for record in records]
    brought = {id_ for record in records for id_ in record.parts.get(PAGE, ())}
    addresses = {at: places for at, places in new.items() if not room.shape(at.device).is_numbered(at.child_type)}
    for page in room.project.ui.pages:
        page.elements = _controls(room, page.elements, new if page.id in brought else addresses)
    _write_the_rest(room, addresses)
    for record, parts in as_it_came:
        mark_again(room, record, parts, {})


def _controls(room: Room, controls: list[UIElement], new: _New) -> list[UIElement]:
    found = [rewritten(_walk(room, new).control, control) for control in controls]
    renumber(room, found, {NameKey(*at, one): id_ for at, places in new.items() for id_, one in places.items()})
    return found


def _write_the_rest(room: Room, new: _New) -> None:
    """What is on no page."""
    project, walk = room.project, _walk(room, new)
    project.ui.master_elements = [rewritten(walk.control, element) for element in project.ui.master_elements]
    project.macros = [rewritten(walk.macro, macro) for macro in project.macros]
    project.variables = [rewritten(walk.variable, variable) for variable in project.variables]


def _walk(room: Room, new: _New) -> References:
    def visit(ref: Ref, where: str) -> str:
        return new.get(Waiting(ref.device, ref.child_type), {}).get(ref.name, ref.name) if ref.kind == CHILD else ref.name

    return room.walk(visit)
