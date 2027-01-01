"""Which of a project's devices each one a collection uses becomes, none twice
unless a person says so.

The devices on the same driver come first, and of those the ones that do not have
what the collection does already (``core/collection_already``); and what the collection has on a driver the project has
too chooses before the rest of it does. One on another driver can be chosen for any of them,
those of the same sort that have the most of what the collection does under the
same name first. The first of those is picked for a person to look at, or the
only one there is of the same sort, and never one of another sort, whatever it
has: a video switcher recalls presets too, and is no camera.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import NamedTuple

from openavc.core.collection_already import Already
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


#: The category of a driver that is of none of the others, which says nothing of what it is.
_ANY_SORT = "utility"


class _Fit(NamedTuple):
    """One device that could be the one: whether it is on the same driver, how
    many of the things the collection uses it has, and whether it is the same
    sort of device, None where one of the two drivers does not say."""

    device: DeviceConfig
    is_same: bool
    has: int
    of: int
    is_same_sort: bool | None = True

    @property
    def is_whole(self) -> bool:
        return self.has == self.of

    @property
    def is_like(self) -> bool:
        return self.is_same or self.has > 0 or self.is_same_sort is True

    @property
    def is_likely(self) -> bool:
        """Whether it can be picked for a person to look at."""
        return self.is_whole and self.is_same_sort is not False or self.has > 0 and self.is_same_sort is True


class Devices:
    """``first`` is the one to pick before any other that is as good."""

    def __init__(self, room: Room, roles: Mapping[str, DeviceRole], needs: Needs, first: str) -> None:
        self.room, self.roles, self.needs, self.first = room, roles, needs, first
        self._taken: set[str] = set()
        self._before: dict[str, str] = {}
        self._unsure: set[str] = set()  # the drivers a question is open on
        self._having: dict[str, set[str]] = {}
        #: The devices whose driver is installed.
        self._known = {id_ for id_ in room.devices if room.info(id_)}

    def settle(self, add: Callable[[Choice], Choice], answers: Mapping[str, str]) -> None:
        """Give ``add`` a choice for each, which gives it back with what
        ``answers`` has for it. One that a person picks for one of them stays
        what it was for another that has no other to be."""
        picked = {answers[key] for id_ in self.roles if (key := device_key(id_)) in answers}
        if picked:
            self._before = {one.key: one.chosen for one in self._each(lambda choice: choice, set())}
        self._each(add, picked)

    def _each(self, add: Callable[[Choice], Choice], taken: set[str]) -> list[Choice]:
        self._taken, self._unsure = taken, set()
        found: list[Choice] = []
        for role_id, role in sorted(self.roles.items(), key=lambda one: not self._has_its_own(one[1])):
            choice = add(self._choice(role_id, role))
            self._taken.add(choice.chosen)
            if choice.ask:
                self._unsure.add(role.driver)
            found.append(choice)
        return found

    def _has_its_own(self, role: DeviceRole) -> bool:
        return any(device.driver == role.driver for device in self.room.project.devices)

    def _choice(self, role_id: str, role: DeviceRole) -> Choice:
        fits = self._fits(role, self.needs.by.get(role_id) or Want())
        choice = Choice(device_key(role_id), role.name, role_words(role), [
            Option(fit.device.id, fit.device.name, self._note(fit)) for fit in fits
        ])
        choice.ask = any(fit.is_like for fit in fits)
        same = [fit.device for fit in fits if fit.is_same and fit.is_whole]
        self._choose(choice, role, self._free(choice, same or _of_another_make(fits, role)), asked=not same)
        return choice

    def _free(self, choice: Choice, devices: list[DeviceConfig]) -> list[DeviceConfig]:
        """Those that no other one took, those that do not have it yet first."""
        free = [device for device in devices if device.id not in self._taken]
        before, having = self._before.get(choice.key), self._with_it(role_of(choice.key))
        return sorted(free, key=lambda device: device.id in having) or [one for one in devices if one.id == before]

    def _with_it(self, role_id: str) -> set[str]:
        """The devices that have what the collection does with that one."""
        if role_id not in self._having:
            role, want = self.roles[role_id], self.needs.by.get(role_id) or Want()
            self._having[role_id] = {id_ for id_ in self.room.devices if Already(self.room, id_, role, want).has_it()}
        return self._having[role_id]

    def _fits(self, role: DeviceRole, want: Want) -> list[_Fit]:
        """Every device it could be, the likeliest first."""
        there = [one for one in self.room.project.devices if one.driver == role.driver or one.id in self._known]
        return sorted((self._fit(device, role, want) for device in there), key=_likeliest_first)

    def _choose(self, choice: Choice, role: DeviceRole, free: list[DeviceConfig], *, asked: bool) -> None:
        """Choose the likeliest of the devices no other one took, and whether a
        person has to look at it."""
        if not free:
            return
        role_id = role_of(choice.key)
        found = _named(role_id, role.name, free)
        likeliest = self._likeliest(free, None if found and found.id in self._with_it(role_id) else found)
        choice.chosen = likeliest.id
        choice.ask = asked or not self._is_sure(role, free, found) or likeliest is not (found or free[0])

    def _likeliest(self, free: list[DeviceConfig], found: DeviceConfig | None) -> DeviceConfig:
        """The one a person came from, or the one of its name, or the first of them."""
        came_from = [device for device in free if device.id == self.first]
        return [*came_from, *([found] if found else []), *free][0]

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
        category = self.room.info(device.id).get("category")
        is_same_sort = role.category == category if role.category and category else None
        return _Fit(device, False, has, len(want.does) + len(readings), is_same_sort)

    def _note(self, fit: _Fit) -> str:
        make = self.room.there(fit.device.id).driver_name
        if fit.is_same or not fit.of:
            return make
        return f"{make}, a different kind of device" if fit.is_same_sort is False else f"{make}, a different brand or model"


def _of_another_make(fits: list[_Fit], role: DeviceRole) -> list[DeviceConfig]:
    others = [fit for fit in fits if not fit.is_same]
    alike = [fit for fit in others if fit.is_same_sort and role.category != _ANY_SORT]
    return [fit.device for fit in others if fit.is_likely or alike == [fit]]


def _likeliest_first(fit: _Fit) -> tuple[bool, bool, bool, float]:
    return not fit.is_same, not fit.is_like, fit.is_same_sort is False, -fit.has / max(fit.of, 1)


def _has_reading(there: There, reading: str, role: DeviceRole) -> bool:
    """Whether a device reports the same thing, a child entity's by any type of its own."""
    child_type, _, name = reading.rpartition(".*.")
    if name in (CHILD_RESERVED_PROPS if child_type else PLATFORM_DEVICE_KEYS):
        return True
    was = Setting.of(role, reading).named
    return any(there.same_reading(was, type_) for type_ in (there.child_types if child_type else ("",)))


def role_words(role: DeviceRole) -> str:
    """The device as it was called, with what it is when its name does not say."""
    return role.name if role.driver_name in ("", role.name) else f"{role.name} ({role.driver_name})"


def _named(id_: str, name: str, devices: list[DeviceConfig]) -> DeviceConfig | None:
    return next((d for d in devices if d.id == closed_name(id_)), None) or next((d for d in devices if d.name == name), None)
