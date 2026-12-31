"""Changing a collection: it is opened in the project on a page of its own, and
kept again as that page then is.

It is opened as it was saved. Each device it uses is the project's own on the
same driver, where there is one, and everything else is left open, so nothing
is asked. All of it is its own: a script the project has too comes in beside
it. While it is open nothing in it starts by itself (``core/collection_at_rest``),
since what it was saved from may be in the same project.

:func:`changed` is the collection it makes, with every name put back and all
the collection knew of a device or a page that is not here. One opened and
kept with nothing done to it is the same collection.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Any

from openavc.core.collection_add import Added, add_apart
from openavc.core.collection_choice import Choice, device_key, outside_key
from openavc.core.collection_file import Collection, DeviceRole
from openavc.core.collection_match import Match
from openavc.core.collection_names import DEVICE, GROUP, MACRO, PAGE, SCRIPT, Shape
from openavc.core.collection_needs import needs_of, shape_of
from openavc.core.collection_put_back import Known, put_back
from openavc.core.collection_record import record_of
from openavc.core.collection_room import Room
from openavc.core.collection_save import LeftOut, Picked, Saved, save
from openavc.core.not_connected import closed_name, open_name
from openavc.core.project_loader import AddedCollection, DeviceConfig, OpenCollection, ProjectConfig, UIPage

#: What the project keeps of the collection itself while it is open.
_ABOUT = {"name", "description", "devices", "groups", "outside"}


# --- Opening it ---


def open_apart(room: Room, collection: Collection, id_: str) -> tuple[Added, AddedCollection]:
    """Put it in the room's project to be changed. ``id_`` is what it is
    known by there, and the record holds what it takes to keep it again."""
    match = _as_it_is(room, collection)
    added = add_apart(room, collection, match)
    names = added.names | _outside_names(collection, match)
    record = record_of(room, id_, collection.name, added)
    record.editing = OpenCollection(
        id=collection.id, page=added.pages[-1] if _has_own_page(collection) else added.pages[0],
        names=_by_kind({(kind, new): own for (kind, own), new in names.items()}),
        called=_called(room.project, collection, added.names),
        about=collection.model_dump(mode="json", include=_ABOUT, exclude_defaults=True),
    )
    record.editing.left_out = [list(one) for one in _saved(_with_files(room, added, record), record).left_out]
    return added, record


def _with_files(room: Room, added: Added, record: AddedCollection) -> Room:
    """The room as it is once the files that came are written."""
    files = replace(
        room.files, script=lambda id_: added.scripts.get(f"{id_}.py") or room.files.script(id_),
        image=lambda name: added.images.get(name) or room.files.image(name),
    )
    return Room(room.project, room.installed, files, waited(record))


def _has_own_page(collection: Collection) -> bool:
    return collection.controls is not None or not collection.pages


def _as_it_is(room: Room, collection: Collection) -> Match:
    """What it names that is here: each device on the same driver, and what
    has both the id and the name it had."""
    project = room.project
    held = {
        GROUP: {(group.id, group.name) for group in project.device_groups},
        PAGE: {(page.id, page.name) for page in project.ui.pages},
    }
    found = {device_key(role): device for role, device in _own_devices(project, collection.devices).items()}
    found |= {outside_key(GROUP, id_): id_ for id_, group in collection.groups.items() if (id_, group.name) in held[GROUP]}
    found |= {
        outside_key(PAGE, ref.name): ref.name for ref in needs_of(collection).outside
        if ref.kind == PAGE and (ref.name, _outside_name(collection, ref.name)) in held[PAGE]
    }
    return Match({key: Choice(key, "", "", [], chosen) for key, chosen in found.items()})


def _outside_name(collection: Collection, page: str) -> str:
    about = collection.outside.get(outside_key(PAGE, page))
    return about.name if about else ""


def _own_devices(project: ProjectConfig, roles: Mapping[str, DeviceRole]) -> dict[str, str]:
    """The project's device for each one it uses, on the same driver and none
    twice: the very one it was saved with, one of its name, or any other."""
    tests: list[Callable[[DeviceConfig, str], bool]] = [
        lambda device, role: device.id == closed_name(role), lambda device, role: device.name == roles[role].name, lambda device, role: True,
    ]
    free, found = list(project.devices), dict[str, str]()
    for is_it in tests:
        for role in roles.keys() - found.keys():
            device = next((d for d in free if d.driver == roles[role].driver and is_it(d, role)), None)
            if device is not None:
                found[role] = device.id
                free.remove(device)
    return found


def _outside_names(collection: Collection, match: Match) -> dict[tuple[str, str], str]:
    """What stands here for each thing the collection does not hold."""
    named = {(DEVICE, role): device_key(role) for role in collection.devices}
    named |= {(GROUP, id_): outside_key(GROUP, id_) for id_ in collection.groups}
    named |= {(ref.kind, ref.name): outside_key(ref.kind, ref.name) for ref in needs_of(collection).outside}
    return {name: match.chosen(key) or open_name(name[1]) for name, key in named.items()}


def _called(project: ProjectConfig, collection: Collection, new: Mapping[tuple[str, str], str]) -> dict[str, dict[str, list[str]]]:
    """What each page and macro is called here, and was called before."""
    here = {PAGE: {page.id: page.name for page in project.ui.pages}, MACRO: {macro.id: macro.name for macro in project.macros}}
    held = [(PAGE, page.id, page.name) for page in collection.pages] + [(MACRO, macro.id, macro.name) for macro in collection.macros]
    called: dict[str, dict[str, list[str]]] = {}
    for kind, id_, name in held:
        called.setdefault(kind, {})[new[kind, id_]] = [here[kind][new[kind, id_]], name]
    return called


def _by_kind(names: Mapping[tuple[str, str], str]) -> dict[str, dict[str, str]]:
    held: dict[str, dict[str, str]] = {}
    for (kind, name), own in names.items():
        held.setdefault(kind, {})[name] = own
    return held


# --- While it is open ---


def waited(record: AddedCollection) -> dict[str, Shape]:
    """What each device it uses that is not in the project takes, for the room it is read in."""
    about = _about(record)
    return {open_name(role): shape_of(held) for role, held in about.devices.items()}


def _about(record: AddedCollection) -> Collection:
    return Collection.model_validate({"name": record.name, **_editing(record).about})


def _editing(record: AddedCollection) -> OpenCollection:
    if record.editing is None:
        raise ValueError("This collection is not open to be changed.")
    return record.editing


# --- Keeping it ---


def changed(room: Room, record: AddedCollection) -> Saved:
    """The collection its page and its parts make now, with what stays behind
    that did not when it was opened. A ``ValueError`` when nothing is left of it."""
    edit, saved = _editing(record), _saved(room, record)
    names = {(kind, name): own for kind, held in edit.names.items() for name, own in held.items()}
    called = {(kind, id_): (given, own) for kind, held in edit.called.items() for id_, (given, own) in held.items()}
    saved.collection = put_back(saved.collection, Known(names, called, _about(record)))
    saved.left_out = [
        *(one for one in saved.left_out if list(one) not in edit.left_out), *_only_of_the_page(_own_page(room.project, record)),
    ]
    return saved


def _saved(room: Room, record: AddedCollection) -> Saved:
    return save(room, _picked(room.project, record), record.name)


def _picked(project: ProjectConfig, record: AddedCollection) -> Picked:
    """Everything on its page, and what is left of what came with it."""
    own = _own_page(project, record)
    here = {MACRO: _ids(project.macros), SCRIPT: _ids(project.scripts), PAGE: _ids(project.ui.pages) - _ids([own] if own else [])}
    left = {kind: tuple(id_ for id_ in record.parts.get(kind, ()) if id_ in ids) for kind, ids in here.items()}
    return Picked(
        own.id if own else "", tuple(element.id for element in own.elements) if own else None,
        left[MACRO], left[SCRIPT], tuple((PAGE, id_) for id_ in left[PAGE]),
    )


def _own_page(project: ProjectConfig, record: AddedCollection) -> UIPage | None:
    """The page its controls were put on, which is not part of it; None for one that is whole pages."""
    edit = _editing(record)
    came_whole = edit.page in edit.names.get(PAGE, {})
    return next((page for page in project.ui.pages if page.id == edit.page and not came_whole), None)


#: What a page has that goes with the controls on it, or is only for placing them.
_GOES_ALONG = {"id", "name", "elements", "layouts", "snap"}


def _only_of_the_page(own: UIPage | None) -> list[LeftOut]:
    """What was set for that page itself, such as its background."""
    if own is None or not own.model_dump(exclude=_GOES_ALONG, exclude_defaults=True):
        return []
    return [LeftOut(own.name, "This collection is controls, to go on any page, so its page's own settings and background stay behind.")]


def _ids(held: Iterable[Any]) -> set[str]:
    return {item.id for item in held}
