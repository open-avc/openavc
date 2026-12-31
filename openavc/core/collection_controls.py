"""Which controls each part an add brought is for: a control itself, and a
macro or a function of a script for every control that runs it, by way of
another or not (``core/collection_runs``). A person finishes what is left where
they see it, on the control that does nothing yet
(``core/collection_problems``, ``core/collection_connect``).
"""

from __future__ import annotations

from collections.abc import Iterable

from openavc.core.collection_names import CONTROL, PAGE, SCRIPT
from openavc.core.collection_record import Part, parts_of
from openavc.core.collection_room import Room
from openavc.core.project_loader import AddedCollection


class Controls:
    """The controls of one add and what each runs of it, as the project has it now."""

    def __init__(self, room: Room, record: AddedCollection) -> None:
        self._runs, self._brought = room.runs, set(parts_of(record))
        self._own = [
            element.id for page in room.project.ui.pages for element in page.elements
            if not self._brought.isdisjoint({Part(CONTROL, element.id), Part(PAGE, page.id)})
        ]

    def behind(self, control: str) -> set[Part]:
        """One control, with every macro and function of a script it runs that
        the add brought."""
        part = Part(CONTROL, control)
        return {part} | {one for one in self._runs.behind(part) if _whole(one) in self._brought}

    def of(self, parts: Iterable[tuple[str, str]]) -> list[str]:
        """The controls that are one of ``parts``, or run one."""
        wanted = {Part(*part) for part in parts}
        return [id_ for id_ in self._own if any(one in wanted or _whole(one) in wanted for one in self.behind(id_))]


def _whole(part: Part) -> Part:
    """The script a function is in, or the part itself."""
    return Part(SCRIPT, part.id.partition(":")[0]) if part.kind == SCRIPT else part
