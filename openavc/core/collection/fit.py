"""Whether a collection goes with a driver, asked before one is put in a
driver, of every one that is in one (a driver may have changed since) and by
the check of a driver file.

Every device it uses has to be the driver's own, and what it uses of it has to
be in the driver: each command with what it is given, each status with what
that is compared with. The driver's id is not compared: a customized copy and
a renamed driver are the same driver to a collection.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import Any

from openavc.core.collection.choice import Check
from openavc.core.collection.devices import role_words
from openavc.core.collection.file import Collection, DeviceRole, SettingInfo
from openavc.core.collection.names import READING, SCRIPT, Ref
from openavc.core.collection.needs import needs_of, roles_in, runs_in, shapes, walked
from openavc.core.collection.refs import References
from openavc.core.collection.refusals import refusals
from openavc.core.collection.script import ScriptNames
from openavc.core.collection.there import Setting, There
from openavc.core.collection.told import Said, Shown, Told, as_text, is_written
from openavc.core.not_connected import is_open


class NotForDriver(ValueError):
    """A collection that cannot be in a driver: ``others`` are what in it uses
    a device the driver is not for, each once."""

    def __init__(self, why: str, others: tuple[Check, ...] = ()) -> None:
        super().__init__(why)
        self.others = others


def refuse_other_devices(collection: Collection, driver_id: str) -> None:
    """:class:`NotForDriver` for one that uses no device, or devices on more
    than one driver."""
    drivers = Counter(role.driver for role in collection.devices.values())
    if not drivers:
        raise NotForDriver("This collection uses no device, so it does not belong to a driver.")
    if len(drivers) == 1:
        return
    own = driver_id if driver_id in drivers else drivers.most_common(1)[0][0]
    others = {id_: role for id_, role in collection.devices.items() if role.driver != own}
    raise NotForDriver(
        "What a driver has can use only that driver's own device, and this collection uses others too.",
        tuple(_uses(collection, others)),
    )


def _uses(collection: Collection, roles: Mapping[str, DeviceRole]) -> list[Check]:
    """Each place in the collection that uses one of these devices."""
    by, found = needs_of(collection).by, dict[Check, None]()
    for id_, role in roles.items():
        want = by.get(id_)
        held = (want.does, want.reads, want.shown, want.any, want.children) if want else ()
        places = dict.fromkeys(where for what in held for wheres in what.values() for where in wheres)
        found |= {Check(where, f"It uses {role_words(role)}."): None for where in places or [collection.name]}
    return list(found)


def misfits(collection: Collection, name: str, driver: Mapping[str, Any]) -> tuple[Check, ...]:
    """What the collection does that a ``driver``, called ``name``, does not:
    each place in it, with why. Nothing is said of what the driver never
    declared, or is not connected in the collection itself."""
    return tuple(_Fit(collection, There(name, driver)).found)


class _Fit:
    def __init__(self, collection: Collection, there: There) -> None:
        self.roles, self.there = collection.devices, there
        self.found: dict[Check, None] = {}
        self.walk = References(self._visit, shapes(collection), roles_in(collection), tell=self._tell, shown=self._shown)
        walked(collection, self.walk)
        runs = runs_in(collection)
        for id_, script in collection.scripts.items():
            self.walk.at, self.walk.element = (SCRIPT, id_), {}
            ScriptNames(script.source, self.walk, self.roles.__contains__, runs.called(id_)).rewritten()

    def _say(self, where: str, note: str) -> None:
        self.found[Check(where, note, *self.walk.at)] = None

    def _visit(self, ref: Ref, where: str) -> str:
        role = self.roles.get(ref.device) if ref.kind == READING else None
        was = role.reading_info.get(ref.name, _UNDECLARED) if role else _UNDECLARED
        if role and was != _UNDECLARED and not is_open(ref.name) and not self.there.has_reading(ref.name):
            self._say(where, f"{self.there.name} has no {Setting.of(role, ref.name).called} to show.")
        return ref.name

    def _shown(self, shown: Shown, where: str) -> Any:
        reading = self.there.readings.get(shown.reading) if shown.device in self.roles else None
        is_a_value = is_written(shown.value) and not is_open(shown.value) and not shown.is_any
        if reading and is_a_value and not reading.can_be(shown.value):
            self._say(where, f"{reading.called} on {self.there.name} is never {as_text(shown.value)}.")
        return shown.value

    def _tell(self, told: Told, where: str) -> Said:
        if told.device in self.roles and not is_open(told.command):
            if not told.kept or told.command not in self.there.defined:
                for refusal in refusals(self.there, told, self.walk.element):
                    self._say(where, refusal.why)
        return Said.same(told)


#: What is known of a status that no driver declared when it was saved.
_UNDECLARED = SettingInfo()
