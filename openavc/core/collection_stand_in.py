"""One device in the place of another that is not the same: what it is told
instead of each thing the collection does (``core/collection_does``), and what
stands for each thing it reports (``core/collection_reports``).
"""

from __future__ import annotations

from typing import Any

from openavc.core.collection_between import Between
from openavc.core.collection_does import Does
from openavc.core.collection_names import as_written
from openavc.core.collection_reports import Reports
from openavc.core.collection_there import Setting
from openavc.core.collection_told import Said, Shown, Told
from openavc.core.collection_wants import Want


class StandIn:
    """``want`` is what the collection asks of the device. On the same driver
    only a command it does not have is another."""

    def __init__(self, between: Between, want: Want) -> None:
        self._between, self.there, self.is_same_driver = between, between.there, between.is_same_driver
        self._does = Does(between)
        self._reports = Reports(between, self._does)
        self._does.settle(want.does)
        if not self.is_same_driver:
            self._reports.settle(want)

    @property
    def half(self) -> set[str]:
        """The keys of what is picked and not set, with something it needs not answered."""
        return self._does.half | self._reports.half

    @property
    def types(self) -> dict[str, str]:
        """The type it has for each type of child entity the collection uses."""
        return self._between.types

    def tell(self, told: Told) -> Said | None:
        """The command to write in the place of one, None where it is not set."""
        return Said.same(told) if told.kept else self._does.tell(told)

    def reading(self, reading: str) -> str:
        return self._reports.reading(reading)

    def written(self, reading: str) -> str:
        """The same with the child entity in it that was picked for it alone."""
        return self._reports.written(reading)

    def shown(self, shown: Shown) -> Any:
        return self._reports.shown(shown)

    def child_form(self, child_type: str, value: Any, text: str, new: str) -> Any:
        """A child entity as a command there takes it: as a number or as the
        very text it is known by, whatever it was here."""
        if self.is_same_driver:
            return as_written(value, text, new)
        there = self.types.get(child_type, "")
        return self.there.shape.child_value(there, new) if there in self.there.child_types else new

    def was(self, reading: str) -> Setting:
        """A reading as the driver the collection was saved with has it."""
        return self._reports.was(reading)

    def child_type(self, child_type: str) -> str:
        """The type it has for one of the collection's child entities, empty
        while nothing that names one has a place there."""
        return self._between.types.get(child_type, child_type if self.is_same_driver else "")
