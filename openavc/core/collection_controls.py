"""Which controls each part an add brought is for: a control itself, and a
macro or a script for every control that runs it, by way of another or not. A
person finishes what is left where they see it, on the control that does
nothing yet (``core/collection_problems``, ``core/collection_connect``).
"""

from __future__ import annotations

from collections.abc import Iterable

from openavc.core.collection_names import CONTROL, MACRO, SCRIPT, STATUS, Ref
from openavc.core.collection_record import Part, parts_of, read_parts
from openavc.core.collection_room import Room
from openavc.core.project_loader import AddedCollection


class Controls:
    """The controls of one add and what each runs, as the project has it now."""

    def __init__(self, room: Room, record: AddedCollection) -> None:
        self._runs: dict[Part, set[Part]] = {}
        self._walk = room.walk(self._visit)
        read_parts(room, parts_of(record), self._walk)

    def _visit(self, ref: Ref, where: str) -> str:
        runs = self._runs.setdefault(Part(*self._walk.at), set())
        if ref.kind in (MACRO, SCRIPT) and ref.use != STATUS:
            runs.add(Part(ref.kind, ref.name))
        return ref.name

    def behind(self, control: str) -> set[Part]:
        """One control, with every macro and script it runs."""
        found: set[Part] = set()
        reached = {Part(CONTROL, control)}
        while reached:
            found |= reached
            reached = {part for one in reached for part in self._runs.get(one, ())} - found
        return found

    def of(self, parts: Iterable[tuple[str, str]]) -> list[str]:
        """The controls that are one of ``parts``, or run one."""
        wanted = {Part(*part) for part in parts}
        return [part.id for part in self._runs if part.kind == CONTROL and not wanted.isdisjoint(self.behind(part.id))]
