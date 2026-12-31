"""What a collection brought that does not work on the devices it is on, read
from the project as it is now: a command or a status a device does not have, a
value it does not take. Fixed, or taken out, it is not here any more.

Only the devices that are not the kind the collection was saved with are read
(``AddedCollection.made_for``), and any group of devices, since some of a group
may not have a command.
"""

from __future__ import annotations

from typing import Any

from openavc.core.collection_choice import Check
from openavc.core.collection_lists import Lists
from openavc.core.collection_names import COMMAND, GROUP, READING, Ref
from openavc.core.collection_record import read_parts
from openavc.core.collection_refusals import refusals
from openavc.core.collection_room import Room
from openavc.core.collection_there import Command, Setting
from openavc.core.collection_told import Said, Shown, Told, as_text, is_written
from openavc.core.project_loader import AddedCollection


def problems_in(room: Room, record: AddedCollection) -> list[Check]:
    """Each thing once, with the control, macro or script it is in."""
    return _Problems(room, record).read()


class _Problems:
    def __init__(self, room: Room, record: AddedCollection) -> None:
        self.room, self.record = room, record
        self.found: dict[Check, None] = {}
        self.walk = room.walk(self._visit, self._tell, self._shown)
        #: The devices that are another make than the one it was saved with.
        self._others = {id_ for id_ in record.made_for if id_ in room.devices and room.info(id_)}

    def read(self) -> list[Check]:
        read_parts(self.room, self.record, self.walk)
        return list(self.found)

    # --- What the walk meets ---

    def _say(self, where: str, *notes: str) -> None:
        self.found |= {Check(where, note, *self.walk.at): None for note in notes if where}

    def _visit(self, ref: Ref, where: str) -> str:
        if ref.kind == READING and ref.device in self._others:
            self._reading(ref, where)
        elif ref.kind == COMMAND and ref.child_type == GROUP:
            self._group(ref, where)
        return ref.name

    def _reading(self, ref: Ref, where: str) -> None:
        there = self.room.there(ref.device)
        if not there.has_reading(ref.name) and not self.room.installed.reports(ref.device, ref.name):
            self._say(where, f"{there.name} has no {there.reading_called(ref.name)} to show.")

    def _group(self, ref: Ref, where: str) -> None:
        group = next((one for one in self.room.project.device_groups if one.id == ref.device), None)
        members = [one for one in group.device_ids if one in self.room.devices and self.room.info(one)] if group else []
        lack = [self.room.there(one).name for one in members if ref.name not in self.room.there(one).defined]
        if lack:
            self._say(where, f"{', '.join(lack)} in {group.name} has no {Command(ref.name).called}.")

    def _tell(self, told: Told, where: str) -> Said:
        if told.device in self._others:
            there = self.room.there(told.device)
            if not told.kept or told.command not in there.defined:
                self._say(where, *refusals(there, told, self.walk.element))
            if told.rows:
                self._never_lit(told, where)
        return Said.same(told)

    def _never_lit(self, told: Told, where: str) -> None:
        """A list that sends one thing and is lit by another."""
        lit = Lists(self.walk, self.walk.element, "").lit
        reading = self._listing(lit) if lit else None
        rows = [row for held in told.rows.values() for row in held if is_written(row)]
        if reading and not any(map(reading.takes, rows)):
            on = f"{reading.called} on {self.room.there(lit.device).name}"
            self._say(where, f"{on} has none of its choices, so it does not show which one is on.")

    def _shown(self, shown: Shown, where: str) -> Any:
        reading = self._listing(shown)
        if reading and not reading.takes(shown.value):
            on = f"{reading.called} on {self.room.there(shown.device).name}"
            self._say(where, f"{on} is never {as_text(shown.value)}. Choose another value for it.")
        return shown.value

    def _listing(self, shown: Shown) -> Setting | None:
        """A reading of another make of device that says which values it has."""
        found = self.room.there(shown.device).readings.get(shown.reading) if shown.device in self._others else None
        return found if found and found.is_listed else None
