"""What belongs to a collection that is open to be changed, beside what came
with it: THE rule for what is saved with it, rests with it and goes with it.

While one is open, things are made for it: a macro for a new button, a dialog
that opens, another collection dropped on its page. What was made since belongs
to it when it uses a part of it or a part uses it, and so on to the end. An
event is such a use when one sends it and the other waits for it, unless
something the project had before has that event too: then it could be either's.
Nothing the project had before belongs, whatever uses it, and what was made
since with nothing to do with it is the project's (:func:`made_meanwhile`),
which is asked about unless another collection brought it somewhere else.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from openavc.core.collection.names import CONTROL, EVENT, MACRO, PAGE, SCRIPT, THEME, VARIABLE
from openavc.core.collection.record import Part, parts_of
from openavc.core.collection.room import Room
from openavc.core.collection.take_out import owners
from openavc.core.project_loader import AddedCollection, ProjectConfig

#: The mark of a part that did not come with it: it is one that was changed.
_MADE_SINCE = ""


def there(room: Room) -> dict[str, list[str]]:
    """What a project has of each kind that can be made for one, by id."""
    project = room.project
    held = {PAGE: project.ui.pages, MACRO: project.macros, VARIABLE: project.variables, SCRIPT: project.scripts}
    return {**{kind: [item.id for item in items] for kind, items in held.items()}, THEME: list(room.files.themes())}


def with_its_own(room: Room, record: AddedCollection) -> AddedCollection:
    """The record of one that is open, with what was made for it since among its parts."""
    mine, since = set(parts_of(record)), _made_since(room, record)
    if not since:
        return record
    links = _links(room, mine | since)
    while joined := _joined(links, mine, since):
        mine |= joined
        since -= joined
    parts = {kind: dict(held) for kind, held in record.parts.items()}
    for part in sorted(mine - set(parts_of(record))):
        parts.setdefault(part.kind, {})[part.id] = _MADE_SINCE
    return record.model_copy(update={"parts": parts})


def made_meanwhile(room: Room, record: AddedCollection) -> list[Part]:
    """The pages, macros and scripts made since one was opened that have
    nothing to do with it. ``record`` has its own."""
    made = _made_since(room, record) - _brought_elsewhere(room.project, record)
    return sorted(part for part in made if part.kind not in (VARIABLE, THEME))


def _brought_elsewhere(project: ProjectConfig, record: AddedCollection) -> set[Part]:
    """What the added collections brought that have nothing in this one and no control on its page."""
    page = record.editing.page if record.editing else ""
    mine = {*parts_of(record), *(Part(CONTROL, element.id) for one in project.ui.pages if one.id == page for element in one.elements)}
    return {part for held in project.added_collections if mine.isdisjoint(parts_of(held)) for part in parts_of(held)}


def _made_since(room: Room, record: AddedCollection) -> set[Part]:
    """What the project has now and did not have when this one was opened, but
    for the parts of the others that are open."""
    if record.editing is None:
        return set()
    others = {part for held in room.project.added_collections if held.editing and held.id != record.id for part in parts_of(held)}
    before = record.editing.there
    return {
        Part(kind, id_) for kind, ids in there(room).items() if kind in before for id_ in ids if id_ not in before[kind]
    } - others - set(parts_of(record))


@dataclass
class _Links:
    """What connects a part to others: what it names, and the events it sends and waits for."""

    names: set[Part] = field(default_factory=set)
    sends: set[Part] = field(default_factory=set)
    waits_for: set[Part] = field(default_factory=set)

    def take(self, other: _Links) -> None:
        self.names |= other.names
        self.sends |= other.sends
        self.waits_for |= other.waits_for

    def reach(self, other: _Links) -> bool:
        return not (self.sends.isdisjoint(other.waits_for) and self.waits_for.isdisjoint(other.sends))


def _links(room: Room, parts: set[Part]) -> dict[Part, _Links]:
    """Those of each of ``parts``, a control on a page as that page's, with no
    event that anything else in the project has too."""
    links = {part: _Links() for part in parts}
    others: set[Part] = set()
    for owner in owners(room, {part.id for part in parts if part.kind == PAGE}):
        if owner.part in links:
            links[owner.part].take(_Links(owner.uses - _events(owner.uses), _events(owner.sets_off), _events(owner.hears)))
        else:
            others |= owner.uses
    for link in links.values():
        link.sends -= others
        link.waits_for -= others
    return links


def _events(parts: set[Part]) -> set[Part]:
    return {part for part in parts if part.kind == EVENT}


def _joined(links: dict[Part, _Links], mine: set[Part], since: set[Part]) -> set[Part]:
    """What of ``since`` is connected to something of ``mine``."""
    all_mine = _together(links[part] for part in mine if part in links)
    return {
        part for part in since
        if part in all_mine.names or not links[part].names.isdisjoint(mine) or links[part].reach(all_mine)
    }


def _together(links: Iterable[_Links]) -> _Links:
    every = _Links()
    for link in links:
        every.take(link)
    return every
