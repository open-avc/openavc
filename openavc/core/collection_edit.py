"""Changing a collection: it is opened in the project on a page of its own, and
kept again as that page then is.

It is opened as it was saved. Each device it uses is the project's own on the
same driver, where there is one, and everything else is left open, so nothing
is asked. All of it is its own: a script the project has too comes in beside
it. While it is open nothing in it starts by itself (``core/collection_at_rest``),
since what it was saved from may be in the same project. What is made for it
meanwhile is part of it (``core/collection_belongs``).

:func:`changed` is the collection it makes, with every name put back and all
the collection knew of a device or a page that is not here. One opened and
kept with nothing done to it is the same collection. :func:`leave` puts back
what opening it changed in the project's own.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Any

from openavc.core.collection_add import Added, add_apart
from openavc.core.collection_belongs import made_meanwhile, there
from openavc.core.collection_choice import Choice, device_key, outside_key
from openavc.core.collection_file import Collection, DeviceRole
from openavc.core.collection_match import Match
from openavc.core.collection_names import CONTROL, DEVICE, GROUP, MACRO, PAGE, SCRIPT, Shape, script_calls
from openavc.core.collection_needs import controls_in, needs_of, shape_of
from openavc.core.collection_put_back import Known, put_back
from openavc.core.collection_record import Part, mark, parts_of, record_of, words
from openavc.core.collection_room import Room
from openavc.core.collection_save import LeftOut, Offer, Picked, Saved, save
from openavc.core.not_connected import closed_name, is_open, open_name
from openavc.core.project_loader import AddedCollection, DeviceConfig, OpenCollection, ProjectConfig, UIPage

#: What the project keeps of the collection itself while it is open.
_ABOUT = {"name", "description", "devices", "groups", "outside"}


# --- Opening it ---


def open_apart(room: Room, collection: Collection, id_: str) -> tuple[Added, AddedCollection]:
    """Put it in the room's project to be changed. ``id_`` is what it is
    known by there, and the record holds what it takes to keep it again."""
    match, before = _as_it_is(room, collection), there(room)
    added = add_apart(room, collection, match)
    names = added.names | _outside_names(collection, match)
    record = record_of(room, id_, collection, added)
    record.editing = OpenCollection(
        id=collection.id, page=added.pages[-1] if _has_own_page(collection) else added.pages[0],
        names=_by_kind({(kind, new): own for (kind, own), new in names.items()}),
        called=_called(room.project, collection, added.names),
        about=collection.model_dump(mode="json", include=_ABOUT, exclude_defaults=True),
        there=before, opened=mark_of(collection), calls=added.calls,
    )
    at_first = _saved(_with_files(room, added, record), record)
    record.editing.left_out = [list(one) for one in at_first.left_out]
    record.editing.offered = [[offer.kind, offer.id] for offer in at_first.offers]
    return added, record


def mark_of(collection: Collection) -> str:
    """Another one for any other content, whatever it is called."""
    return mark(collection.model_dump(mode="json", exclude={"id", "name", "description"}))


def _with_files(room: Room, added: Added, record: AddedCollection) -> Room:
    """The room as it is once the files that came are written."""
    files = replace(
        room.files, script=lambda id_: added.scripts.get(f"{id_}.py") or room.files.script(id_),
        image=lambda name: added.images.get(name) or room.files.image(name),
        themes=lambda: {**room.files.themes(), **added.themes},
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

_PAGE_GONE = "The page its controls were on was deleted. Choose Cancel, and the collection stays as it was before you opened it."
_EMPTY = "There is nothing left in it to save. Add a control to its page, or choose Cancel."


def changed(room: Room, record: AddedCollection, also: Iterable[tuple[str, str]] = ()) -> Saved:
    """The collection its page and its parts make now, with what stays behind
    that did not when it was opened, and what else could come that could not
    then. ``also`` are the offers taken. A ``ValueError`` when nothing is left of it."""
    edit, saved = _editing(record), _saved(room, record, also)
    names = {(kind, name): own for kind, held in edit.names.items() for name, own in held.items()}
    called = {(kind, id_): (given, own) for kind, held in edit.called.items() for id_, (given, own) in held.items()}
    saved.collection = put_back(saved.collection, Known(names, called, _about(record)))
    saved.left_out = [
        *(one for one in saved.left_out if list(one) not in edit.left_out), *_only_of_the_page(_own_page(room.project, record)),
    ]
    known = [*edit.offered, [PAGE, edit.page]]  # the page it is open on is not one of its own to take
    saved.offers = [
        *(offer for offer in saved.offers if [offer.kind, offer.id] not in known),
        *(Offer(*part, words(room, part), "You made it while this was open. Tick it if it belongs to this collection.") for part in made_meanwhile(room, record)),
    ]
    saved.news = _news(record, saved.collection)
    return saved


def _beside(added: DeviceRole, away: Iterable[DeviceRole]) -> list[LeftOut]:
    """A device something was put on, where others of its sort are ``away``."""
    rest = ", ".join(_with_make(other) for other in away if other.category == added.category)
    why = f"What you added uses this device, and the rest uses {rest}. When you add the collection to a project, it asks for both."
    return [LeftOut(_with_make(added), why)] if rest else []


def _news(record: AddedCollection, now: Collection) -> list[LeftOut]:
    """What a person may not have meant: something put on a device here where
    the rest is on one of the same sort that is not, and no control left where
    there were some."""
    edit, before = _editing(record), _about(record).devices
    away = [before[own] for name, own in edit.names.get(DEVICE, {}).items() if is_open(name) and own in now.devices]
    found = [said for id_, role in now.devices.items() if id_ not in before for said in _beside(role, away)]
    if edit.names.get(CONTROL) and not controls_in(now):
        found.append(LeftOut(now.name, "All of its controls were deleted. Only what is not on a page is left in it."))
    return found


def _with_make(role: DeviceRole) -> str:
    return f"{role.name} ({role.driver_name or role.driver})"


def and_these(room: Room, record: AddedCollection, also: Iterable[tuple[str, str]]) -> AddedCollection:
    """The record with what was made meanwhile and is wanted ``also`` among its parts."""
    wanted = {Part(*one) for one in also} & set(made_meanwhile(room, record))
    parts = {kind: dict(held) for kind, held in record.parts.items()}
    for part in wanted:
        parts.setdefault(part.kind, {})[part.id] = ""
    return record.model_copy(update={"parts": parts})


def _saved(room: Room, record: AddedCollection, also: Iterable[tuple[str, str]] = ()) -> Saved:
    picked = _picked(room.project, record)
    if _is_page_gone(room.project, record):
        raise ValueError(_PAGE_GONE)
    if not any(picked[1:]):
        raise ValueError(_EMPTY)
    own = set(parts_of(record))
    return save(room, picked._replace(also=(*picked.also, *(one for one in also if Part(*one) not in own))), record.name)


def _is_page_gone(project: ProjectConfig, record: AddedCollection) -> bool:
    """Whether its controls went with the page they were put on, or with every page of one that is whole pages."""
    edit, left = _editing(record), _ids(project.ui.pages)
    came_whole = edit.page in edit.names.get(PAGE, {})
    return bool(edit.names.get(CONTROL)) and edit.page not in left and not (came_whole and left & record.parts.get(PAGE, {}).keys())


def _picked(project: ProjectConfig, record: AddedCollection) -> Picked:
    """Everything on its page, and what is left of what came with it and of what was made for it."""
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


# --- Closing it ---


def leave(project: ProjectConfig, record: AddedCollection) -> None:
    """Take the script off each call of the project's own that was given one, where it still has it."""
    given = {(control, function): script for control, function, script in _editing(record).calls}
    for control, call in script_calls(project.ui):
        if call.get("script") and call["script"] == given.get((control, str(call.get("function")))):
            del call["script"]
