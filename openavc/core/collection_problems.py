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

from openavc.core.collection_choice import LIST, LIST_MORE, Check, trace
from openavc.core.collection_every import still_to_list
from openavc.core.collection_lists import Lists
from openavc.core.collection_names import CONTROL, READING, SCRIPT, Ref
from openavc.core.collection_record import DONE, parts_of, read_parts
from openavc.core.collection_refusals import refusals
from openavc.core.collection_room import Room
from openavc.core.collection_scale import scale_of, scale_sent, scale_shown
from openavc.core.collection_there import Command, Setting
from openavc.core.collection_told import Said, Shown, Told, as_text, is_written
from openavc.core.collection_unset import Unset, knowing, unset_in
from openavc.core.not_connected import closed_name, is_open
from openavc.core.project_loader import AddedCollection


class Left(NamedTuple):
    """What is left to do by hand or by choosing: what does not work, what a
    person has to look at, and which of the first are put right by choosing."""

    problems: list[Check]
    to_check: list[Check]
    to_choose: frozenset[Check]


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
        self._to_choose: set[Check] = set()
        self._does: set[str] = set()  # a mark of each thing that is done or looked at
        self._drawn: set[tuple[str, str]] = set()  # the controls whose list and scale are read

    def read(self) -> Left:
        read_parts(self.room, parts_of(self.record), self.walk)
        kept = [Check(**one) for one in self.record.to_check if not one.get(DONE)]
        to_check = [one for one in map(self._still, kept) if one]
        return Left(list(self.found), to_check, frozenset(self._to_choose))

    def _still(self, line: Check) -> Check | None:
        """A line as it is now, none once what it says is no more."""
        if line.fix in (LIST, LIST_MORE):
            return still_to_list(self.room, line)
        return line if not line.about or line.about in self._does else None

    def _say(self, where: str, *notes: str) -> None:
        self.found |= {self._check(where, note): None for note in notes if where}

    def _check(self, where: str, note: str) -> Check:
        return Check(where, note, *self.walk.at, function=self.walk.inside)

    def _to_set(self, where: str, note: str) -> None:
        self._say(where, note)
        self._to_choose |= {self._check(where, note)} if where else set()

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
        self._does.add(trace(shown.device, shown.reading, as_text(shown.value)))
        reading = self._there(shown)
        if reading is not None:
            self._compared(shown, reading, where)
        return shown.value

    def _compared(self, shown: Shown, reading: Setting, where: str) -> None:
        if is_open(shown.value):
            self._to_set(where, f"Choose which {self._on(shown, reading)} means {self._meant(shown)}.")
        elif not shown.is_any and not reading.can_be(shown.value):
            self._say(where, f"{self._on(shown, reading)} is never {as_text(shown.value)}. Choose another value for it.")

    def _there(self, shown: Shown | None) -> Setting | None:
        """What a device of another make reports, as its driver has it."""
        return self.room.there(shown.device).readings.get(shown.reading) if shown and shown.device in self.others else None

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
            reading = self._there(lit)
            never = _never_lit(reading, rows) if reading else ""
            self._say(where, *([f"{self._on(lit, reading)} {never}"] if never else []))
        self._goes_past(where)

    def _goes_past(self, where: str) -> None:
        """A level that goes further than the control that shows it. One that
        sends it too is told so by what it sends."""
        control = self.walk.element
        here = None if scale_sent(control) else scale_shown(control)
        shown = self.walk.shown_by(control) if here else None
        reading = self._there(shown)
        there = scale_of(reading) if reading else None
        if there and not here.holds(there):
            self._say(where, f"{self._on(shown, reading)} goes from {there}, and this control shows {here}.")

    # --- What it does ---

    def _tell(self, told: Told, where: str) -> Said:
        if is_open(told.command):
            self._not_set(told, where)
        elif told.device in self.others:
            there, scale = self.room.there(told.device), scale_sent(self.walk.element)
            self._does |= {trace(told.device, told.command, name, value, scale) for name, value in told.params.items()}
            if not told.kept or told.command not in there.defined:
                self._say(where, *map(str, refusals(there, told, self.walk.element)))
        return Said.same(told)

    def _not_set(self, told: Told, where: str) -> None:
        """A command with no answer yet, or whose answers are more than one place can send."""
        there, one = self.room.there(told.device), self.others.get(told.device)
        was = told._replace(command=closed_name(told.command))
        if one is None:
            if told.device in self.room.devices:
                self._say(where, f"Choose a command on {there.name} for {Command(was.command).called}.")
            return
        uses = one.uses(was)
        for use in uses:
            self._to_set(where, f"Choose what {one.called(use)} does on {there.name}.")
        if not uses:
            self._more_than_one(one, was, where)

    def _more_than_one(self, one: Unset, was: Told, where: str) -> None:
        """One place that would have to send more than one of what was chosen."""
        there = self.room.there(was.device)
        info = one.role.command_info.get(was.command)
        called = info.label if info and info.label else Command(was.command).called
        if self.walk.at[0] == SCRIPT:
            chosen = " or ".join(dict.fromkeys(there.command(id_).called for id_ in one.chosen(was)))
            its = f"{self.walk.inside} in {self.walk.at[1]}.py" if self.walk.inside else f"{self.walk.at[1]}.py"
            self._say(where, f"{its} works out what it sends with {called}. Change it there to send {chosen} to {there.name}.")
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
            self._say(where, *map(str, refusals(there, told, {})))


def _never_lit(reading: Setting, rows: list[dict[str, Any]]) -> str:
    """What a status never is of what a list has, where the list sends one
    thing and is lit by another. Empty when it can be all of it."""
    written = [row for row in rows if is_written(row["value"]) and not is_open(row["value"])]
    never = [str(row.get("label") or row["value"]) for row in written if not reading.can_be(row["value"])]
    if never and len(never) == len(written):
        return "has none of its choices, so it does not show which one is on."
    return f"is never {', '.join(never)}, so it does not show when that is on." if never else ""
