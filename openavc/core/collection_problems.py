"""What a collection brought that does not work on the devices it is on, read
from the project as it is now: a command or a status that is not set yet, one
the device does not have, a value it does not take. Fixed, or taken out, it is
not here any more, and neither is what a person had to look at that the
control does no longer (``Check.about``).

Only the devices that are not the kind the collection was saved with are read
(``AddedCollection.made_for``), and any group of devices, since some of a group
may not have a command.
"""

from __future__ import annotations

from typing import Any, NamedTuple

from openavc.core.collection_choice import Check, trace
from openavc.core.collection_lists import Lists
from openavc.core.collection_names import CONTROL, READING, SCRIPT, Ref, mapping
from openavc.core.collection_record import read_parts
from openavc.core.collection_refusals import refusals
from openavc.core.collection_room import Room
from openavc.core.collection_scale import scale_of, scale_sent, scale_shown
from openavc.core.collection_there import Command, Setting
from openavc.core.collection_told import Said, Shown, Told, as_text, is_written
from openavc.core.collection_unset import knowing, unset_in
from openavc.core.not_connected import closed_name, is_open
from openavc.core.project_loader import AddedCollection


class Left(NamedTuple):
    """What is left to do by hand or by choosing: what does not work, what a
    person has to look at, and whether any of the first can be chosen where the
    collection is connected."""

    problems: list[Check]
    to_check: list[Check]
    can_be_set: bool


def left_in(room: Room, record: AddedCollection) -> Left:
    return _Problems(room, record).read()


def problems_in(room: Room, record: AddedCollection) -> list[Check]:
    """Each thing that does not work once, with the control, macro or script it is in."""
    return left_in(room, record).problems


class _Problems:
    def __init__(self, room: Room, record: AddedCollection) -> None:
        #: The devices that are another make than the one it was saved with.
        self.others = unset_in(room, record)
        self.room, self.record = knowing(room, self.others), record
        self.found: dict[Check, None] = {}
        self.walk = self.room.walk(self._visit, self._tell, self._shown)
        self.walk.to_group = self._group
        self._can_be_set = False
        self._does: set[str] = set()  # a mark of each thing that is done or looked at
        self._drawn: set[tuple[str, str]] = set()  # the controls whose list and scale are read

    def read(self) -> Left:
        read_parts(self.room, self.record, self.walk)
        kept = [Check(**one) for one in self.record.to_check]
        return Left(list(self.found), [one for one in kept if not one.about or one.about in self._does], self._can_be_set)

    def _say(self, where: str, *notes: str) -> None:
        self.found |= {Check(where, note, *self.walk.at): None for note in notes if where}

    def _to_set(self, where: str, note: str) -> None:
        self._can_be_set = True
        self._say(where, note)

    # --- What it shows and waits for ---

    def _visit(self, ref: Ref, where: str) -> str:
        if ref.kind == READING and ref.device in self.others:
            self._reading(ref, where)
            self._draws(where)
        return ref.name

    def _reading(self, ref: Ref, where: str) -> None:
        there = self.room.there(ref.device)
        if is_open(ref.name):
            was = self.others[ref.device].reading(closed_name(ref.name)).called
            self._to_set(where, f"Choose which status of {there.name} is {was}.")
        elif not there.has_reading(ref.name) and not self.room.installed.reports(ref.device, ref.name):
            self._say(where, f"{there.name} has no {there.reading_called(ref.name)} to show.")

    def _shown(self, shown: Shown, where: str) -> Any:
        reading = self.room.there(shown.device).readings.get(shown.reading) if shown.device in self.others else None
        self._does.add(trace(shown.device, shown.reading, as_text(shown.value)))
        if reading and is_open(shown.value):
            self._to_set(where, f"Choose which {self._on(shown, reading)} means {self._meant(shown)}.")
        elif reading and not shown.is_any and not reading.can_be(shown.value):
            self._say(where, f"{self._on(shown, reading)} is never {as_text(shown.value)}. Choose another value for it.")
        return shown.value

    def _on(self, shown: Shown, reading: Setting) -> str:
        return f"{reading.called} on {self.room.there(shown.device).name}"

    def _meant(self, shown: Shown) -> str:
        """A value that is not set, as it was called where the collection was saved."""
        one = self.others[shown.device]
        return next((one.value(mine) for mine in one.shown(shown)), closed_name(shown.value))

    # --- What it draws ---

    def _draws(self, where: str) -> None:
        """What a control lights and how far it goes, once for each."""
        if self.walk.at[0] != CONTROL or self.walk.at in self._drawn:
            return
        self._drawn.add(self.walk.at)
        for lit, rows in Lists(self.walk, self.walk.element, "").lights():
            self._never_lit(lit, rows, where)
        self._goes_past(where)

    def _never_lit(self, lit: Shown, rows: list[dict[str, Any]], where: str) -> None:
        """A list that sends one thing and is lit by another."""
        reading = self.room.there(lit.device).readings.get(lit.reading) if lit.device in self.others else None
        written = [row for row in rows if is_written(row["value"]) and not is_open(row["value"])]
        never = [str(row.get("label") or row["value"]) for row in written if reading and not reading.can_be(row["value"])]
        if never and len(never) == len(written):
            self._say(where, f"{self._on(lit, reading)} has none of its choices, so it does not show which one is on.")
        elif never:
            self._say(where, f"{self._on(lit, reading)} is never {', '.join(never)}, so it does not show when that is on.")

    def _goes_past(self, where: str) -> None:
        """A level that goes further than the control that shows it. One that
        sends it too is told so by what it sends."""
        control = self.walk.element
        shown = self.walk.reading_of(mapping(mapping(mapping(control.get("bindings")).get("show")).get("value")).get("key"))
        reading = self.room.there(shown.device).readings.get(shown.reading) if shown and shown.device in self.others else None
        there, here = scale_of(reading) if reading else None, scale_shown(control)
        if there and here and not here.holds(there) and not scale_sent(control):
            self._say(where, f"{self._on(shown, reading)} goes from {there}, and this control shows {here}.")

    # --- What it does ---

    def _tell(self, told: Told, where: str) -> Said:
        if is_open(told.command):
            self._not_set(told, where)
        elif told.device in self.others:
            there, scale = self.room.there(told.device), scale_sent(self.walk.element)
            self._does |= {trace(told.device, told.command, name, value, scale) for name, value in told.params.items()}
            if not told.kept or told.command not in there.defined:
                self._say(where, *refusals(there, told, self.walk.element))
        return Said.same(told)

    def _not_set(self, told: Told, where: str) -> None:
        """A command with no answer yet, or whose answers are more than one place can send."""
        there, one = self.room.there(told.device), self.others.get(told.device)
        was = told._replace(command=closed_name(told.command))
        uses = one.uses(was) if one else []
        for use in uses:
            self._to_set(where, f"Choose what {one.called(use)} does on {there.name}.")
        if uses:
            return
        called = one.role.command_info[was.command].label if one and was.command in one.role.command_info else ""
        called = called or Command(was.command).called
        if self.walk.at[0] == SCRIPT:
            self._say(where, f"This script works out what it sends with {called}. Change it to what you chose on {there.name}.")
        else:
            self._say(where, f"One list cannot send what you chose for {called} on {there.name}. Use a button for each choice.")

    def _group(self, told: Told, where: str) -> None:
        """A command given to a group, on each of its devices: some may not have it."""
        group = next((one for one in self.room.project.device_groups if one.id == told.device), None)
        members = [self.room.there(one) for one in group.device_ids if one in self.room.devices and self.room.info(one)] if group else []
        lack = [there.name for there in members if told.command not in there.defined]
        if lack:
            self._say(where, f"{', '.join(lack)} in {group.name} {'has' if len(lack) == 1 else 'have'} no {Command(told.command).called}.")
        for there in [one for one in members if told.command in one.defined]:
            self._say(where, *refusals(there, told, {}))
