"""Undoing what connecting an add or taking one out did to the project: each
part it changed or took is what it was again, where it was, and so is the
record of the add. What was changed since in anything else stays.

It is kept in memory, the last few only (:class:`Undoable`): the Programmer's
undo history asks for it, and that ends with the page it is on.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from openavc.core.collection_names import CONTROL, IMAGE, MACRO, PAGE, SCRIPT, THEME, VARIABLE, Part
from openavc.core.collection_record import content, parts_of
from openavc.core.collection_room import Room
from openavc.core.project_loader import AddedCollection, Layout, ProjectConfig, UIPage


class CannotUndo(LookupError):
    """It is not known any more, or something else is in its place."""


@dataclass(frozen=True)
class Before:
    """What one add brought as it was before a change, and the project it was in."""

    record: str
    project: ProjectConfig
    parts: dict[Part, Any]

    @classmethod
    def of(cls, room: Room, record: AddedCollection) -> Before:
        held = {part: content(room, part) for part in parts_of(record)}
        return cls(record.id, room.project.model_copy(deep=True), {part: one for part, one in held.items() if one is not None})

    def connected(self, room: Room, scripts: Iterable[str]) -> Undo:
        """How to undo connecting it, ``scripts`` being those that are about to be written."""
        return Undo(self, {part for part, held in self.parts.items() if content(room, part) != held} | {Part(SCRIPT, id_) for id_ in scripts})

    def without(self, gone: Iterable[Part]) -> Undo:
        """How to undo taking out what is ``gone``."""
        parts = set(gone)
        return Undo(self, parts, parts)


@dataclass(frozen=True)
class Undo:
    """``parts`` are those that are another way since, ``gone`` those among them that were taken out."""

    was: Before
    parts: set[Part]
    gone: set[Part] = field(default_factory=set)

    def files(self) -> tuple[dict[str, str], dict[str, bytes], dict[str, dict[str, Any]]]:
        """The scripts, by their file's name, the images and the themes to write again."""
        names = {script.id: script.file for script in self.was.project.scripts}
        held = {part: self.was.parts[part] for part in self.parts}
        return (
            {names[part.id]: source for part, source in held.items() if part.kind == SCRIPT and part.id in names},
            {part.id: data for part, data in held.items() if part.kind == IMAGE},
            {part.id: theme for part, theme in held.items() if part.kind == THEME},
        )

    def put_back(self, room: Room) -> None:
        """Make the room's project what it was, in these parts."""
        project, before = room.project, self.was.project
        if any(self._is_there(room, part) for part in self.gone):
            raise CannotUndo("Something else in this project has the same name now, so this cannot be undone.")
        project.ui.pages = _back(before.ui.pages, project.ui.pages, self._ids(PAGE))
        for page in before.ui.pages:
            _controls_back(page, project.ui.pages, self._ids(CONTROL))
        project.macros = _back(before.macros, project.macros, self._ids(MACRO))
        project.variables = _back(before.variables, project.variables, self._ids(VARIABLE))
        project.scripts = _back(before.scripts, project.scripts, self._ids(SCRIPT))
        project.added_collections = _back(before.added_collections, project.added_collections, {self.was.record})

    def _ids(self, kind: str) -> set[str]:
        return {part.id for part in self.parts if part.kind == kind}

    def _is_there(self, room: Room, part: Part) -> bool:
        if part.kind == SCRIPT:
            return part.id in room.scripts or content(room, part) is not None
        return part.kind != IMAGE and content(room, part) is not None


def _back(before: list[Any], now: list[Any], ids: set[str]) -> list[Any]:
    """What there is now, with those in ``ids`` as they were: in place of what
    they are now, or after the one they came after."""
    was = {one.id: one.model_copy(deep=True) for one in before if one.id in ids}
    held = [was.get(one.id, one) for one in now]
    for index, one in enumerate(before):
        there = [other.id for other in held]
        if one.id in was and one.id not in there:
            after = next((there.index(other.id) + 1 for other in reversed(before[:index]) if other.id in there), 0)
            held.insert(after, was[one.id])
    return held


def _controls_back(was: UIPage, pages: list[UIPage], ids: set[str]) -> None:
    """The controls of a page that is still there, and their places on it."""
    page = next((one for one in pages if one.id == was.id), None)
    if page is None or ids.isdisjoint(element.id for element in was.elements):
        return
    page.elements = _back(was.elements, page.elements, ids)
    before = {layout.id: layout for layout in was.layouts}
    for layout in [one for one in page.layouts if one.id in before]:
        _places_back(before[layout.id], layout, ids)


def _places_back(was: Layout, layout: Layout, ids: set[str]) -> None:
    layout.placements = {**layout.placements, **{id_: box.model_copy() for id_, box in was.placements.items() if id_ in ids}}
    layout.hidden = [*layout.hidden, *(id_ for id_ in was.hidden if id_ in ids and id_ not in layout.hidden)]


#: How many changes can be undone, the last of them.
_KEPT = 20


class Undoable:
    """The changes that can be undone, each by the name it was given."""

    def __init__(self) -> None:
        self._held: dict[str, Undo] = {}

    def keep(self, undo: Undo) -> str:
        name = uuid4().hex
        self._held[name] = undo
        for old in list(self._held)[:-_KEPT]:
            del self._held[old]
        return name

    def of(self, name: str) -> Undo:
        if name not in self._held:
            raise CannotUndo("This can no longer be undone.")
        return self._held[name]
