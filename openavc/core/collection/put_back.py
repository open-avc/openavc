"""Giving a collection that was open in a project its own names again.

It goes through an add like any other (``core/collection/add.add_apart``), into
an empty project, with the name to give each thing that came from it. What it
says of a device, a group or a page is what it said before, wherever the
project it was open in has no better word: it may not have had that device.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.collection.add import add_apart, first_free
from openavc.core.collection.choice import Choice, device_key, outside_key
from openavc.core.collection.every import keep_only_every
from openavc.core.collection.file import (
    SELECTION_PAGE, Children, Collection, CollectionScript, DeviceRole, GroupRole, OutsideRole,
)
from openavc.core.collection.images import pack
from openavc.core.collection.match import Match
from openavc.core.collection.names import CONTROL, DEVICE, GROUP, MACRO, PAGE
from openavc.core.collection.needs import controls_in, needs_of
from openavc.core.collection.room import NO_FILES, NONE_INSTALLED, Room
from openavc.core.project_loader import ProjectConfig, ProjectMeta

#: One thing by its kind and its name.
_Name = tuple[str, str]


@dataclass(frozen=True)
class Known:
    """What is known of a collection that was open: the name of its own of
    each thing it brought, what each page and macro was called there and in
    it, and what it said of what it uses."""

    names: Mapping[_Name, str]
    called: Mapping[_Name, tuple[str, str]]
    about: Collection


def put_back(held: Collection, known: Known) -> Collection:
    """``held``, as it was saved from the project, under the names of its own."""
    outside = _outside(held, known.names)
    keys = {_key(name): Choice(_key(name), "", "", [], own) for name, own in outside.items()}
    empty = ProjectConfig(project=ProjectMeta(id="collection", name="collection"))
    empty.ui.settings.idle_page = ""
    added = add_apart(Room(empty, NONE_INSTALLED, NO_FILES), held, Match(keys), known.names)
    _call(empty, {(name[0], added.names[name]): called for name, called in known.called.items() if name in added.names})
    pages = empty.ui.pages
    controls = pages.pop() if held.controls or not held.pages else None
    collection = Collection(
        name=known.about.name, description=known.about.description,
        controls=controls.model_copy(update={"id": SELECTION_PAGE, "name": held.controls.name}) if controls and held.controls else None,
        pages=pages, macros=empty.macros, variables=empty.variables,
        scripts={script.id: CollectionScript(source=added.scripts[script.file], description=script.description) for script in empty.scripts},
        images={name: pack(data) for name, data in added.images.items()}, themes=added.themes,
        **_uses(_with_controls_named(held, added.names), outside, known),
    )
    keep_only_every(collection)
    return collection


def _with_controls_named(held: Collection, names: Mapping[_Name, str]) -> Collection:
    """``held``, with what it says of its controls under the names of its own."""
    held = held.model_copy(update={"devices": {id_: role.model_copy(deep=True) for id_, role in held.devices.items()}})
    for uses in (uses for role in held.devices.values() for uses in role.children.values()):
        uses.every = {names.get((CONTROL, control), control): ids for control, ids in uses.every.items()}
    return held


def _call(project: ProjectConfig, called: Mapping[_Name, tuple[str, str]]) -> None:
    """Its own name for each page and macro nobody has called something else."""
    for kind, item in (*((PAGE, page) for page in project.ui.pages), *((MACRO, macro) for macro in project.macros)):
        given, own = called.get((kind, item.id), ("", ""))
        if own and item.name == given:
            item.name = own


def _key(name: _Name) -> str:
    kind, id_ = name
    return device_key(id_) if kind == DEVICE else outside_key(kind, id_)


def _outside(held: Collection, own: Mapping[_Name, str]) -> dict[_Name, str]:
    """A name for each thing it uses and does not hold: the one it had, or for
    one it did not use before, its name in the project where that is free."""
    taken = {(kind, name) for (kind, _), name in own.items()} | _held_in(held)
    used = [*_ids(DEVICE, held.devices), *_ids(GROUP, held.groups), *((ref.kind, ref.name) for ref in needs_of(held).outside)]
    given = {}
    for kind, id_ in used:
        name = own.get((kind, id_)) or first_free(id_, {other for of, other in taken if of == kind})
        given[kind, id_] = name
        taken.add((kind, name))
    return given


def _held_in(held: Collection) -> set[_Name]:
    """The pages and controls it holds, under the names they have in the project."""
    return {*_ids(PAGE, (page.id for page in held.pages)), *_ids(CONTROL, controls_in(held))}


def _ids(kind: str, ids: Iterable[str]) -> Iterator[_Name]:
    return ((kind, id_) for id_ in ids)


# --- What it says of what it uses ---


def _uses(held: Collection, outside: Mapping[_Name, str], known: Known) -> dict[str, Any]:
    about, was = known.about, {name: own for name, own in outside.items() if name in known.names}
    devices = {
        outside[DEVICE, id_]: _same_device(role, about.devices.get(was.get((DEVICE, id_), ""))) for id_, role in held.devices.items()
    }
    groups = {
        outside[GROUP, id_]: GroupRole(name=_name(about.groups.get(was.get((GROUP, id_), "")), role.name), commands=role.commands)
        for id_, role in held.groups.items()
    }
    keys = {_key(name): _key((name[0], own)) for name, own in outside.items()}
    # One that is not in the project either has nothing said of it there.
    before = {key: about.outside[key] for key in keys.values() if key in about.outside}
    now = {keys[key]: _called_before(role, about.outside.get(keys[key])) for key, role in held.outside.items()}
    return {"devices": devices, "groups": groups, "outside": before | now}


def _called_before(now: OutsideRole, was: OutsideRole | None) -> OutsideRole:
    return now.model_copy(update={"name": _name(was, now.name)})


def _name(was: DeviceRole | GroupRole | OutsideRole | None, now: str) -> str:
    return was.name if was else now


def _same_device(now: DeviceRole, was: DeviceRole | None) -> DeviceRole:
    """A device the collection used before, called what it was, with what is
    used of it now, and said of that what is known where it is not here to ask."""
    if was is None:
        return now
    commands = _still(was.command_info, now.command_info, now.commands)
    shown = {*now.readings, *(reading for info in commands.values() for reading in info.sets)}
    return DeviceRole(
        name=was.name, driver=was.driver, driver_name=was.driver_name, category=was.category,
        commands=now.commands, readings=now.readings, command_info=commands,
        reading_info=_still(was.reading_info, now.reading_info, shown),
        child_params=_still(was.child_params, now.child_params, now.commands),
        child_readings=_still(was.child_readings, now.child_readings, now.readings),
        children={type_: _same_children(held, was.children.get(type_)) for type_, held in now.children.items()},
    )


def _still(was: Mapping[str, Any], now: Mapping[str, Any], used: Iterable[str]) -> dict[str, Any]:
    """What is said now, and what was said before of what is still used."""
    return {name: said for name, said in was.items() if name in set(used)} | dict(now)


def _same_children(now: Children, was: Children | None) -> Children:
    if was is None:
        return now
    return now.model_copy(update={
        "used": {id_: was.used.get(id_, name) for id_, name in now.used.items()}, "fixed": was.fixed or now.fixed,
        "every": was.every | now.every, "examples": was.examples and not now.fixed,
    })
