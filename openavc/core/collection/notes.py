"""What a person has to look at once a collection is in the project, that the
project itself does not show: a value that keeps the scale it was saved for, a
script written for another make of device. What a device would refuse is not
here: that is read from the project as it is (``core/collection/problems``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Any, NamedTuple

from openavc.core.collection.choice import Check, device_key, trace
from openavc.core.collection.file import DeviceRole
from openavc.core.collection.match import Match
from openavc.core.collection.offer import Doing
from openavc.core.collection.names import SCRIPT
from openavc.core.collection.refs import References
from openavc.core.collection.scale import Scale, is_other_level, is_which_one, scale_of, scale_sent, scale_shown
from openavc.core.collection.stand_in import StandIn
from openavc.core.collection.there import Setting, There
from openavc.core.collection.told import Said, Shown, Told, as_text, is_written, uses_of
from openavc.core.not_connected import is_open
from openavc.drivers.usable_number import usable_number


class Notes:
    """Each thing once, in the order found. ``walk`` is the one that is reading."""

    def __init__(self, match: Match, roles: Mapping[str, DeviceRole], walk: References) -> None:
        self.match, self.roles, self.walk = match, roles, walk
        self.found: dict[Check, None] = {}

    def add(self, *checks: Check) -> None:
        self.found |= dict.fromkeys(checks)

    def named(self, name: Callable[[str, str], str]) -> list[Check]:
        """Each of them, with the id of what it is in as ``name`` has it."""
        there = {check: name(check.kind, check.id) for check in self.found}
        return [
            one._replace(name=one.name.replace(f"{one.id}.py", f"{id_}.py") if one.kind == SCRIPT else one.name, id=id_)
            for one, id_ in there.items()
        ]

    def _another(self, role: str) -> StandIn | None:
        """What stands for a device, when it is another make."""
        stand_in = self.match.stand_ins.get(role)
        return stand_in if stand_in and not stand_in.is_same_driver else None

    def told(self, told: Told, said: Said | None, where: str) -> None:
        """A command that is another now, and what it is given."""
        stand_in, scale = self._another(told.device), scale_sent(self.walk.element)
        for sent in _carried(told, said, self.roles[told.device], stand_in.there) if stand_in and said else ():
            about = trace(self._device(told.device), said.command, sent.there.id, sent.value, scale)
            self.add(*(Check(where, note, *self.walk.at, about, self.walk.inside) for note in sent.notes(self.walk.element)))

    def _device(self, role: str) -> str:
        return self.match.chosen(device_key(role))

    def _reading(self, role: str, reading: str) -> _Looked | None:
        """A reading on another make of device: what it was, and what it is there."""
        stand_in = self._another(role)
        there = stand_in.there.readings.get(stand_in.reading(reading)) if stand_in else None
        return _Looked(stand_in.was(reading), there, stand_in.there.name) if stand_in and there else None

    def shown(self, shown: Shown, new: Any, where: str) -> None:
        """A value compared with what the device reports, where nothing says
        that it reports that, or counts the same way."""
        looked = None if shown.is_any or is_open(new) else self._reading(shown.device, shown.reading)
        if looked is None:
            return
        about = trace(self._device(shown.device), self.match.stand_ins[shown.device].reading(shown.reading), as_text(new))
        self.add(*(Check(where, note, *self.walk.at, about, self.walk.inside) for note in looked.compared(shown.value, new)))

    def reads(self, role: str, reading: str, where: str) -> None:
        """A level a control shows, as far as it went on the old device."""
        control, here = self.walk.element, scale_shown(self.walk.element)
        shown = None if here is None or scale_sent(control) else self.walk.shown_by(control)
        looked = self._reading(role, reading) if shown and shown[:2] == (role, reading) else None
        if looked and here:
            self.add(*(Check(where, note, *self.walk.at) for note in looked.drawn(here)))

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


def _on_another_scale(was: Setting, now: Setting) -> str:
    """The two scales in words, empty where a number means the same on both.
    One of so many things, from 1 up, is no level."""
    before, after = scale_of(was), scale_of(now)
    if before and after:
        return f"was on a scale of {before}" if is_other_level(was, now) else ""
    known = before or after
    return "" if known and known.low > 0 or is_which_one(was) or is_which_one(now) else "?"


class _Looked(NamedTuple):
    """Something a device reports, as it ``was`` and as it is ``now`` on the
    device called ``name``."""

    was: Setting
    now: Setting
    name: str

    def compared(self, value: Any, new: Any) -> Iterator[str]:
        if self.now.is_any_text:
            meant = self.was.value(str(value)).called if new == value else str(new)
            yield f"Depends on {self.now.called} being {meant}. Check that {self.name} reports exactly that."
        elif self.now.is_number and usable_number(value) is not None:
            yield from self._counted(value)

    def _counted(self, value: Any) -> Iterator[str]:
        """A number, which can count another way there."""
        scales = _on_another_scale(self.was, self.now)
        if scales == "?":
            yield f"Compares {self.now.called} with a number. Check that {self.name} counts the same way."
        elif scales:
            yield f"Compares {self.now.called} with {value}, which {scales}. On {self.name} it goes from {scale_of(self.now)}."

    def drawn(self, here: Scale) -> Iterator[str]:
        """A control that showed all of it, and shows more than there is now."""
        there = scale_of(self.now)
        if there and here == scale_of(self.was) and here.goes_past(there):
            yield f"Shows {here}. {self.now.called} on {self.name} goes from {there}."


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
        elif _takes(self.there, self.value):
            yield from self._counted()

    def _as_it_runs(self, control: Mapping[str, Any]) -> Iterator[str]:
        """A slider that goes as far as the old command did, or a value from
        somewhere else for a setting that lists its own."""
        here = scale_sent(control) if self.value == "$value" else None
        found = self._as_it_slides(here) if here else ""
        if found:
            yield found
        elif self.was.has_codes or self.there.has_codes:
            yield f"Gives {self.on} a value as it runs. Check that {self.there.called} takes the same values."

    def _as_it_slides(self, here: Scale) -> str:
        """A slider that went as far as the old command, or nobody knows how
        far, and goes only part of the way now."""
        was, now = scale_of(self.was), scale_of(self.there)
        if now is None:
            return f"Sends {here} to {self.on}. Check that this is as far as {self.there.called} goes." if self.there.is_number else ""
        return f"Sends {here}. {self.on} takes {now}." if was in (None, here) and now.goes_past(here) else ""

    def _counted(self) -> Iterator[str]:
        """A number, which can count another way there."""
        scales = _on_another_scale(self.was, self.there)
        if scales == "?":
            yield f"Sends a number to {self.on}. Check that {self.there.called} counts the same way."
        elif scales:
            yield f"Sends {self.value}, which {scales}. {self.on} takes {scale_of(self.there)}."


def _takes(setting: Setting, value: Any) -> bool:
    """Whether a number is one a setting goes to: any other is refused, and said so."""
    scale = scale_of(setting)
    return scale is None or scale.has(value, otherwise=False)
