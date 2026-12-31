"""Which of a project's devices each one a collection uses becomes, none twice.

The devices on the same driver come first. One on another driver can be chosen
for any of them, with how much of what the collection does it has under the
same name, and is chosen by itself only when that is all of it, to be looked at.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import NamedTuple

from openavc.core.collection_choice import Choice, Option, device_key, role_of
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_needs import Needs
from openavc.core.collection_offer import Doing
from openavc.core.collection_room import Room
from openavc.core.collection_there import Setting, There
from openavc.core.collection_ways import sure
from openavc.core.collection_wants import Want
from openavc.core.not_connected import closed_name
from openavc.core.project_loader import DeviceConfig
from openavc.drivers.spec import CHILD_RESERVED_PROPS, PLATFORM_DEVICE_KEYS


class _Fit(NamedTuple):
    """One device that could be the one: whether it is on the same driver, and
    how many of the things the collection uses it has."""

    device: DeviceConfig
    is_same: bool
    has: int
    of: int
    is_like: bool = True

    @property
    def is_whole(self) -> bool:
        return self.has == self.of


class Devices:
    """``under`` is the one the collection was dropped under."""

    def __init__(self, room: Room, roles: Mapping[str, DeviceRole], needs: Needs, under: str) -> None:
        self.room, self.roles, self.needs, self.under = room, roles, needs, under
        self._taken: set[str] = set()
        self._unsure: set[str] = set()  # the drivers a question is open on
        #: The devices whose driver is installed.
        self._known = {id_ for id_ in room.devices if room.info(id_)}

    def settle(self, add: Callable[[Choice], Choice], answers: Mapping[str, str]) -> None:
        """Give ``add`` a choice for each, which gives it back with what
        ``answers`` has for it."""
        self._taken = {answers.get(device_key(id_), "") for id_ in self.roles}
        for role_id, role in self.roles.items():
            choice = add(self._choice(role_id, role))
            self._taken.add(choice.chosen)
            if choice.ask:
                self._unsure.add(role.driver)

    def _choice(self, role_id: str, role: DeviceRole) -> Choice:
        fits = self._fits(role, self.needs.by.get(role_id) or Want())
        choice = Choice(device_key(role_id), role.name, _role_words(role), [
            Option(fit.device.id, fit.device.name, self._note(fit)) for fit in fits
        ])
        choice.ask = any(fit.is_like for fit in fits)
        whole = [fit for fit in fits if fit.is_whole]
        same = [fit for fit in whole if fit.is_same]
        self._choose(choice, role, [fit.device for fit in same or whole if fit.device.id not in self._taken], asked=not same)
        return choice

    def _fits(self, role: DeviceRole, want: Want) -> list[_Fit]:
        """Every device it could be, the likeliest first."""
        there = [one for one in self.room.project.devices if one.driver == role.driver or one.id in self._known]
        return sorted((self._fit(device, role, want) for device in there), key=_likeliest_first)

    def _choose(self, choice: Choice, role: DeviceRole, free: list[DeviceConfig], *, asked: bool) -> None:
        """Choose the likeliest of the devices no other one took, and whether a
        person has to look at it."""
        if any(device.id == self.under for device in free):
            choice.chosen, choice.ask = self.under, False
        elif free:
            found = _named(role_of(choice.key), role.name, free)
            choice.chosen = (found or free[0]).id
            choice.ask = asked or not self._is_sure(role, free, found)

    def _is_sure(self, role: DeviceRole, free: list[DeviceConfig], found: DeviceConfig | None) -> bool:
        """Whether nobody has to be asked which of ``free`` it is: there is one
        left, or it is one of several the collection uses, each there by name."""
        if role.driver in self._unsure:
            return False
        alike = sum(other.driver == role.driver for other in self.roles.values())
        return len(free) == 1 or alike > 1 and found is not None

    # --- How much of it a device has ---

    def _fit(self, device: DeviceConfig, role: DeviceRole, want: Want) -> _Fit:
        there, is_same = self.room.there(device.id), device.driver == role.driver
        if is_same:
            has = len(want.commands & there.defined.keys()) if self.room.info(device.id) else len(want.commands)
            return _Fit(device, True, has, len(want.commands))
        readings = [one for one in want.reads if one not in PLATFORM_DEVICE_KEYS]
        has = sum(sure(Doing.of(use, role), there) is not None for use in want.does)
        has += sum(_has_reading(there, reading, role) for reading in readings)
        is_like = has > 0 or role.category != "" and self.room.info(device.id).get("category") == role.category
        return _Fit(device, False, has, len(want.does) + len(readings), is_like)

    def _note(self, fit: _Fit) -> str:
        make = self.room.there(fit.device.id).driver_name
        if fit.is_whole or not fit.of:
            return make
        if fit.has == 0:
            return f"{make}. Nothing matches by name. You choose what to use."
        return f"{make}. {fit.has} of {fit.of} match by name. You choose the rest."


def _likeliest_first(fit: _Fit) -> tuple[bool, bool, float]:
    return not fit.is_same, not fit.is_like, -fit.has / max(fit.of, 1)


def _has_reading(there: There, reading: str, role: DeviceRole) -> bool:
    """Whether a device reports the same thing, a child entity's by any type of its own."""
    child_type, _, name = reading.rpartition(".*.")
    if name in (CHILD_RESERVED_PROPS if child_type else PLATFORM_DEVICE_KEYS):
        return True
    was = Setting.of(role, reading).named
    return any(there.same_reading(was, type_) for type_ in (there.child_types if child_type else ("",)))


def _role_words(role: DeviceRole) -> str:
    """The device as it was called, with what it is when its name does not say."""
    return role.name if role.driver_name in ("", role.name) else f"{role.name} ({role.driver_name})"


def _named(id_: str, name: str, devices: list[DeviceConfig]) -> DeviceConfig | None:
    return next((d for d in devices if d.id == closed_name(id_)), None) or next((d for d in devices if d.name == name), None)
