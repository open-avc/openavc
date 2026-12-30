"""Taking out what one add of a collection brought: THE rule Undo and Remove share.

A part goes when nobody has changed it since and nothing that stays uses it.
What stays keeps what it uses, and of the same add what it sets off (the macro a
button's press starts), and so on to the end. A page that came whole goes or
stays with everything on it. Each part that stays is said, with why.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.core.asset_references import asset_users
from openavc.core.collection_record import Part, content, drop, is_changed, parts_of, words
from openavc.core.collection_refs import (
    CONTROL, EVENT, IMAGE, LISTEN, MACRO, PAGE, SCRIPT, VARIABLE, Ref, References, in_words,
)
from openavc.core.collection_room import Room
from openavc.core.collection_script import ScriptNames
from openavc.core.collection_script_part import ScriptUnreadable
from openavc.core.project_loader import AddedCollection


class Stays(NamedTuple):
    name: str
    why: str


@dataclass
class TakeOut:
    """What goes, and what stays."""

    goes: list[Part] = field(default_factory=list)
    stays: list[Stays] = field(default_factory=list)
    names: list[str] = field(default_factory=list)

    def ids(self, kind: str) -> list[str]:
        """What goes of one kind."""
        return [part.id for part in self.goes if part.kind == kind]


def plan(room: Room, record: AddedCollection) -> TakeOut:
    """What taking an add out would do, with nothing changed."""
    here = [part for part in parts_of(record) if content(room, part) is not None]
    why = {part: "It has been changed since it was added." for part in here if is_changed(room, record, part)}
    owners = list(_owners(room, set(record.parts.get(PAGE, ()))))
    going = set(here) - why.keys()
    while kept := _kept(owners, going, why):
        why |= kept
        going -= kept.keys()
    goes = [part for part in here if part in going]
    return TakeOut(goes, [Stays(words(room, part), why[part]) for part in here if part in why],
                   [words(room, part) for part in goes])


def _kept(owners: list[_Owner], going: set[Part], why: Mapping[Part, str]) -> dict[Part, str]:
    """Each part still going that something staying needs, with what needs it."""
    staying = (owner for owner in owners if owner.part not in going)
    return {part: f"{owner.name} uses it." for owner in staying for part in _needed(owner, owners, owner.part in why) & going}


def _needed(owner: _Owner, owners: list[_Owner], came_with_it: bool) -> set[Part]:
    """What has to stay for ``owner`` to go on working."""
    woken = {other.part for other in owners if other.part and other.hears & owner.sets_off} if came_with_it else set()
    return owner.uses | woken


def take_out(room: Room, record: AddedCollection, themes: Any = None) -> TakeOut:
    """Take an add out of the room's project, its record too. The files that
    go with it are the caller's to remove (its SCRIPT and IMAGE parts)."""
    done, project = plan(room, record), room.project
    drop(project, set(done.goes))
    project.added_collections = [held for held in project.added_collections if held.id != record.id]
    done.goes = [part for part in done.goes if part.kind != IMAGE or not asset_users(project, part.id, themes=themes)]
    return done


@dataclass
class _Owner:
    """Something in the project with what it names: a part, or None for what
    can never go. ``hears`` is what sets it off, an event or a control, and
    ``sets_off`` the events it sends and the controls that are it."""

    part: Part | None
    name: str
    uses: set[Part] = field(default_factory=set)
    hears: set[Part] = field(default_factory=set)
    sets_off: set[Part] = field(default_factory=set)

    def read(self, walk: Callable[[References], Any]) -> _Owner:
        walk(References(self._visit))
        return self

    def _visit(self, ref: Ref, where: str) -> str:
        part = Part(ref.kind, ref.name)
        self.uses.add(part)
        if ref.use == LISTEN:
            self.hears.add(part)
        elif ref.kind == EVENT:
            self.sets_off.add(part)
        return ref.name


def _owners(room: Room, whole: set[str]) -> Iterator[_Owner]:
    """Everything in the project. ``whole`` are the pages that came whole."""
    project, on_whole = room.project, {}
    for page in project.ui.pages:
        if page.id in whole:
            on_whole |= {Part(CONTROL, element.id): Part(PAGE, page.id) for element in page.elements}
        yield from _on_page(page.model_dump(mode="json"), page.id in whole)
    for owner in _elsewhere(room):
        owner.uses |= {on_whole[used] for used in owner.uses if used in on_whole}
        yield owner


def _on_page(page: dict[str, Any], whole: bool) -> Iterator[_Owner]:
    here = Part(PAGE, page["id"])
    yield _Owner(here, page["name"]).read(lambda walk: walk.page({**page, "elements": []}))
    for element in page["elements"]:
        own = Part(CONTROL, element["id"])
        owner = _Owner(here, page["name"]) if whole else _Owner(own, in_words(element), {here})
        owner.sets_off.add(own)
        if element.get("parent"):
            owner.uses.add(Part(CONTROL, element["parent"]))
        yield owner.read(lambda walk, held=element: walk.control(held))


def _elsewhere(room: Room) -> Iterator[_Owner]:
    project = room.project
    for master in project.ui.master_elements:
        held = master.model_dump(mode="json")
        yield _Owner(None, in_words(held)).read(lambda walk, held=held: walk.control(held))
    for macro in project.macros:
        held = macro.model_dump(mode="json")
        yield _Owner(Part(MACRO, macro.id), macro.name).read(lambda walk, held=held: walk.macro(held))
    for variable in project.variables:
        held = variable.model_dump(mode="json")
        yield _Owner(Part(VARIABLE, variable.id), variable.label or variable.id).read(lambda walk, held=held: walk.variable(held))
    for script in project.scripts:
        yield _Owner(Part(SCRIPT, script.id), f"{script.id}.py").read(lambda walk, id_=script.id: _read_script(room, id_, walk))
    yield _Owner(None, "The project", _named_pages(room)).read(lambda walk: walk.control(_settings(room)))


def _read_script(room: Room, script: str, walk: References) -> None:
    try:
        ScriptNames(room.source(script), walk, room.is_device, "").rewritten()
    except ScriptUnreadable:
        pass  # it does not run either


def _named_pages(room: Room) -> set[Part]:
    ui = room.project.ui
    return {Part(PAGE, id_) for id_ in (ui.settings.idle_page, *(id_ for group in ui.page_groups for id_ in group.pages))}


def _settings(room: Room) -> dict[str, Any]:
    """The rest of the project: its settings, monitors, plugins and shared
    state. Read broadly, so what might be used stays."""
    project = room.project
    return {
        "id": "project", "settings": project.ui.settings.model_dump(mode="json"),
        "monitors": [monitor.model_dump(mode="json") for monitor in project.monitors],
        "plugins": {id_: plugin.model_dump(mode="json") for id_, plugin in project.plugins.items()},
        "shared": project.isc.model_dump(mode="json"),
    }
