"""What does not start by itself: the triggers and the listeners of a
collection that is open to be changed (``core/collection_edit``), and of what
is made for it meanwhile. What it was saved from may be in the same project,
and would then do everything twice. A control still runs its macros and calls
its scripts, to try them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from openavc.core.collection_belongs import with_its_own
from openavc.core.collection_names import MACRO, SCRIPT
from openavc.core.collection_room import Room
from openavc.core.project_loader import ProjectConfig

__all__ = ["MACRO", "SCRIPT", "Rests", "Resting", "at_rest"]

#: The macros, and the scripts, that nothing starts, by id.
Resting = dict[str, frozenset[str]]
NONE_AT_REST: Resting = {MACRO: frozenset(), SCRIPT: frozenset()}


def at_rest(room: Room) -> Resting:
    """Those of the collections that are open in a project."""
    held = [with_its_own(room, record) for record in room.project.added_collections if record.editing]
    return {kind: frozenset(id_ for record in held for id_ in record.parts.get(kind, ())) for kind in NONE_AT_REST}


class Rests:
    """What rests in a project, worked out again only once the project or a script file is another."""

    def __init__(self, room: Callable[[ProjectConfig], Room], written: Callable[[ProjectConfig], tuple[Any, ...]]) -> None:
        self._room, self._written = room, written
        self._of: tuple[ProjectConfig, tuple[Any, ...]] | None = None
        self._last = NONE_AT_REST

    def of(self, project: ProjectConfig | None) -> Resting:
        if project is None or not any(record.editing for record in project.added_collections):
            return NONE_AT_REST
        if not self._knows(project, written := self._written(project)):
            self._of, self._last = (project, written), at_rest(self._room(project))
        return self._last

    def _knows(self, project: ProjectConfig, written: tuple[Any, ...]) -> bool:
        return self._of is not None and self._of[0] is project and self._of[1] == written
