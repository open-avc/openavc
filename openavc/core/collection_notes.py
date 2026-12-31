"""What a person has to look at once a collection is in the project, that the
project itself does not show: a value that keeps the scale it was saved for, a
script written for another make of device. What a device would refuse is not
here: that is read from the project as it is (``core/collection_problems``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any

from openavc.core.collection_choice import Check
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_match import Match
from openavc.core.collection_offer import Doing
from openavc.core.collection_names import SCRIPT
from openavc.core.collection_refs import References
from openavc.core.collection_scale import Scale, is_other_level, scale_of, scale_sent
from openavc.core.collection_stand_in import StandIn
from openavc.core.collection_there import Setting, There
from openavc.core.collection_told import Said, Shown, Told, is_written, uses_of


class Notes:
    """Each thing once, in the order found. ``walk`` is the one that is
    reading, and ``called`` the name of a device."""

    def __init__(self, match: Match, roles: Mapping[str, DeviceRole], walk: References, called: Callable[[str], str]) -> None:
        self.match, self.roles, self.walk, self.called = match, roles, walk, called
        walk.apart = self.apart
        self.found: dict[Check, None] = {}

    def add(self, *checks: Check) -> None:
        self.found |= dict.fromkeys(checks)

    def named(self, name: Callable[[str, str], str]) -> list[Check]:
        """Each of them, with the id of what it is in as ``name`` has it."""
        there = {check: name(check.kind, check.id) for check in self.found}
        return [Check(f"{id_}.py" if one.kind == SCRIPT else one.name, one.note, one.kind, id_) for one, id_ in there.items()]

    def _another(self, role: str) -> StandIn | None:
        """What stands for a device, when it is another make."""
        stand_in = self.match.stand_ins.get(role)
        return stand_in if stand_in and not stand_in.is_same_driver else None

    def told(self, told: Told, said: Said | None, where: str) -> None:
        """A command that is another now, and what it is given."""
        stand_in = self._another(told.device)
        for sent in _carried(told, said, self.roles[told.device], stand_in.there) if stand_in and said else ():
            self.add(*(Check(where, note, *self.walk.at) for note in sent.notes(self.walk.element)))

    def shown(self, shown: Shown, new: Any, where: str) -> None:
        """A value compared with what the device reports, where nothing says what it reports."""
        stand_in = self._another(shown.device)
        there = stand_in.there.readings.get(stand_in.reading(shown.reading)) if stand_in else None
        if there and there.is_any_text and new == shown.value:
            was = stand_in.was(shown.reading).value(str(shown.value))
            note = f"Looks for {was.called} in {there.called}. Check that {stand_in.there.name} says it that way."
            self.add(Check(where, note, *self.walk.at))

    def apart(self, first: str, other: str, where: str) -> None:
        """One list for two devices that each need another value of it."""
        note = f"Its list goes to {self.called(first)} and to {self.called(other)}, which need different values. The list has those for {self.called(first)}."
        self.add(Check(where, note, *self.walk.at))

    def script(self, id_: str, roles: Iterable[str]) -> None:
        """A script written for one kind of device and used with another."""
        for role in sorted(set(roles)):
            stand_in = self._another(role)
            if stand_in:
                was = self.roles[role].driver_name or self.roles[role].name
                self.add(Check(f"{id_}.py", f"Written for {was}. Check that it works with {stand_in.there.name}.", SCRIPT, id_))


def _carried(told: Told, said: Said, role: DeviceRole, there: There) -> Iterator[_Sent]:
    """Each value a command is given that goes along as it is, child entities apart."""
    if told.kept:
        return
    use = next(uses_of(told, role.child_params.get(told.command, {})))
    was, now = Doing.of(use, role).command.settings, there.command(said.command)
    for name in [one for one in said.names if one in was]:
        setting = now.settings[said.names[name]]
        if not setting.child_type:
            yield _Sent(was[name], setting, told.params[name], f"{now.called} on {there.name}")


class _Sent:
    """One value carried over: the setting it was for, the one it is given
    now, and the command that is ``on`` a device, in words."""

    def __init__(self, was: Setting, there: Setting, value: Any, on: str) -> None:
        self.was, self.there, self.value, self.on = was, there, value, on

    def notes(self, control: Mapping[str, Any]) -> Iterator[str]:
        if not is_written(self.value):
            yield from self._as_it_runs(control)
        elif self.was.is_listed or self.there.is_any_text:
            yield f"Sends {self.value} to {self.on}. Check that this is what {self.there.called} takes."
        else:
            yield from self._on_another_scale()

    def _as_it_runs(self, control: Mapping[str, Any]) -> Iterator[str]:
        """A slider that goes as far as the old command did, or a value from
        somewhere else for a setting that lists its own."""
        here = scale_sent(control) if self.value == "$value" else None
        if here and self._goes_further_now(here):
            yield f"Sends {here}. {self.on} takes {scale_of(self.there)}."
        elif self.was.has_codes or self.there.has_codes:
            yield f"Gives {self.on} a value as it runs. Check that {self.there.called} takes the same values."

    def _goes_further_now(self, here: Scale) -> bool:
        """Whether a slider that went as far as the old command goes only part of the way."""
        now = scale_of(self.there)
        if now is None or here != scale_of(self.was):
            return False
        return now != here and now.holds(here)

    def _on_another_scale(self) -> Iterator[str]:
        """A number that is one of so many things, from 1 up, is no level."""
        was, now = scale_of(self.was), scale_of(self.there)
        if was and now and is_other_level(was, now):
            yield f"Sends {self.value}, which was on a scale of {was}. {self.on} takes {now}."
