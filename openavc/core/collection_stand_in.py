"""One device in the place of another that is not the same: what it is told
instead of each thing the collection does (``core/collection_does``), and what
stands for each thing it reports (``core/collection_reports``).
"""

from __future__ import annotations

from typing import Any

from openavc.core.collection_between import Between
from openavc.core.collection_does import Does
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
            self._reports.settle(want.reads, want.shown)

    def tell(self, told: Told) -> Said | None:
        """The command to write in the place of one, None where it stays as it was saved."""
        return Said.same(told) if told.kept else self._does.tell(told)

    def reading(self, reading: str) -> str:
        return self._reports.reading(reading)

    def shown(self, shown: Shown) -> Any:
        return self._reports.shown(shown)

    def was(self, reading: str) -> Setting:
        """A reading as the driver the collection was saved with has it."""
        return self._reports.was(reading)

    def child_type(self, child_type: str) -> str:
        """The type it has for one of the collection's child entities, empty
        while nothing that names one has a place there."""
        return self._between.types.get(child_type, child_type if self.is_same_driver else "")
