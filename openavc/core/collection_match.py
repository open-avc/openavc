"""What a collection connects to in a project: which of its devices each one it
uses becomes, and the zones, device groups and pages it names from outside.

:func:`match` answers every one it can know and asks only the rest. Each is a
:class:`Choice`, all of them listed, so the ones settled by themselves can be
changed too; ``ask`` marks the few a person has to look at, with the likeliest
already chosen. A choice left empty waits: it is added, and listed as not
connected.

A device is matched in this order: the one the collection was dropped under;
the project's only one on the same driver, or the only one left; several on
it, asked, unless each of the collection's is there under its own id or name;
and with none, one on another driver, always asked: the likeliest is chosen
only when its driver has everything used, and what each device lacks is said
beside it. What stands for the rest is then a choice too
(``core/collection_stand_in``). One zone or channel is one question however many
places use it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection_alike import alike
from openavc.core.collection_children import child_words, children_of, settle
from openavc.core.collection_choice import Choice, Option
from openavc.core.collection_file import Collection, DeviceRole, OutsideRole
from openavc.core.collection_refs import CHILD, CONTROL, DEVICE, GROUP, PAGE, Ref, closed_name, in_words
from openavc.core.collection_room import Room
from openavc.core.collection_stand_in import StandIn
from openavc.core.project_loader import DeviceConfig
from openavc.drivers.param_labels import param_label, readable_key
from openavc.drivers.spec import CHILD_RESERVED_PROPS, PLATFORM_DEVICE_KEYS


@dataclass
class Match:
    """Every choice, in the order to show them."""

    choices: dict[str, Choice] = field(default_factory=dict)
    #: The devices that are not on the driver the collection was saved with, by role.
    stand_ins: dict[str, StandIn] = field(default_factory=dict)

    def said(self, ref: Ref) -> str:
        """The name to write for a command, a setting, a value or a reading."""
        stand_in = self.stand_ins.get(ref.device)
        return stand_in.said(ref) if stand_in else ref.name

    def child_type(self, role: str, child_type: str) -> str:
        """The type a device has for one of the collection's child entities."""
        stand_in = self.stand_ins.get(role)
        return (stand_in.child_type(child_type) if stand_in else "") or child_type

    def chosen(self, key: str) -> str:
        choice = self.choices.get(key)
        return choice.chosen if choice else ""

    @property
    def questions(self) -> list[Choice]:
        return [choice for choice in self.choices.values() if choice.ask]

    @property
    def unsure(self) -> list[Choice]:
        return [choice for choice in self.choices.values() if choice.unsure]

    @property
    def waiting(self) -> list[Choice]:
        return [choice for choice in self.choices.values() if not choice.chosen and not choice.optional]


def device_key(role: str) -> str:
    return f"{DEVICE}:{role}"


def child_key(role: str, child_type: str, used: str) -> str:
    return f"{CHILD}:{role}:{child_type}:{used}"


def outside_key(kind: str, name: str) -> str:
    return f"{kind}:{name}"


def match(
    collection: Collection, room: Room, *,
    outside: Iterable[Ref] = (), under: str = "", answers: Mapping[str, str] | None = None,
) -> Match:
    """``outside`` is each page and control the collection names and does not
    hold, ``under`` the device it was dropped under, and ``answers`` what the
    programmer has chosen, by a choice's key."""
    matcher = _Matcher(room, answers or {})
    _Devices(matcher, collection.devices, under).settle()
    for role, uses in collection.devices.items():
        matcher.stand_in(role, uses)
        matcher.children(role, uses)
    for role, group in collection.groups.items():
        matcher.named(outside_key(GROUP, role), group.name, "device group", [(g.id, g.name) for g in room.project.device_groups])
    for ref in outside:
        key = outside_key(ref.kind, ref.name)
        about = collection.outside.get(key) or OutsideRole(name=ref.name)
        if ref.kind == PAGE:
            choice = matcher.named(key, about.name, "page", [(p.id, p.name) for p in room.project.ui.pages])
        else:
            choice = matcher.control(ref.name, about.name)
        choice.note = f"Used by {', '.join(about.used_by)}." if about.used_by else ""
    return matcher.match


@dataclass
class _Matcher:
    room: Room
    answers: Mapping[str, str]
    match: Match = field(default_factory=Match)

    def add(self, choice: Choice) -> Choice:
        """A choice, with the programmer's answer in place of the one worked out,
        which may be the same one: a zone kept as it was saved is no option yet."""
        answer = self.answers.get(choice.key)
        if answer in {"", choice.chosen, *(option.id for option in choice.options)}:
            choice.chosen, choice.ask = answer, False
        elif answer is not None:
            choice.chosen, choice.ask = "", True  # it has gone since it was chosen
        self.match.choices[choice.key] = choice
        return choice

    def stand_in(self, role_id: str, role: DeviceRole) -> None:
        """What a device on another driver has for each thing used, or one on
        the same driver for the commands it does not have."""
        device = self.room.devices.get(self.match.chosen(device_key(role_id)))
        info = self.room.info(device.id) if device else {}
        if device is None or not info:
            return
        other = device.driver != role.driver
        if other or not (info.get("commands") or {}).keys() >= set(role.commands):
            self.match.stand_ins[role_id] = StandIn(role_id, role, device.name, info, self.add).settle(readings=other)

    def children(self, role_id: str, role: DeviceRole) -> None:
        device = self.match.chosen(device_key(role_id))
        for child_type, uses in role.children.items() if device else ():
            there = self.match.child_type(role_id, child_type)
            held = children_of(self.room, device, there)
            options = [Option(id_, child_words(there, id_, name)) for id_, name in held.items()]
            for name, settled in settle(self.room, device, there, uses).items():
                called = uses.used[name]
                self.add(Choice(
                    child_key(role_id, child_type, name), called, child_words(child_type, name, called), options, *settled,
                ))

    def named(self, key: str, called: str, kind: str, held: list[tuple[str, str]]) -> Choice:
        """One the project has under the same id or name is the one; any other is asked."""
        id_ = closed_name(key.partition(":")[2])
        found = next((h for h, _ in held if h == id_), None) or next((h for h, n in held if n == called), "")
        return self.add(Choice(
            key, called, f"{called} ({kind})", [Option(*h) for h in held], found, ask=not found and bool(held),
        ))

    def control(self, id_: str, called: str) -> Choice:
        """A control the collection reads or changes and does not hold: only a
        person knows whether the one here of that name is the one meant."""
        held = {e.id: in_words(e.model_dump()) for page in self.room.project.ui.pages for e in page.elements}
        return self.add(Choice(
            outside_key(CONTROL, id_), called, f"{called} (control)", [Option(*h) for h in held.items()],
            closed_name(id_) if closed_name(id_) in held else "", ask=bool(held),
        ))


class _Devices:
    """Each device a collection uses matched to one in the project, none twice."""

    def __init__(self, matcher: _Matcher, roles: Mapping[str, DeviceRole], under: str) -> None:
        self.matcher, self.room, self.roles, self.under = matcher, matcher.room, roles, under
        self.taken = {matcher.answers.get(device_key(id_), "") for id_ in roles}
        self.unsure: set[str] = set()  # the drivers a question is open on

    def settle(self) -> None:
        for role_id, role in self.roles.items():
            choice = self.matcher.add(self._choice(role_id, role))
            self.taken.add(choice.chosen)
            if choice.ask:
                self.unsure.add(role.driver)

    def _choice(self, role_id: str, role: DeviceRole) -> Choice:
        fits, short, others, partly, rest = self._candidates(role)
        choice = Choice(device_key(role_id), role.name, _role_words(role), [
            *(Option(d.id, d.name) for d in fits),
            *(Option(d.id, d.name, f"It has no {_some(self._lacks(d, role))}.") for d in short),
            *(Option(d.id, d.name, "It uses another driver.") for d in others),
            *(Option(d.id, d.name, f"It uses another driver, with no {_some(self._lacks(d, role))}.") for d in [*partly, *rest]),
        ])
        choice.ask = len(choice.options) > len(rest)
        free = [d for d in fits or others if d.id not in self.taken]
        self._likeliest(choice, role, free, asked=not fits)
        return choice

    def _likeliest(self, choice: Choice, role: DeviceRole, free: list[DeviceConfig], *, asked: bool) -> None:
        """Choose the likeliest of the devices it could be that no other one
        took, and whether a person has to look at it."""
        if any(d.id == self.under for d in free):
            choice.chosen, choice.ask = self.under, False
        elif free:
            found = _named(choice.key.partition(":")[2], role.name, free)
            choice.chosen = (found or free[0]).id
            choice.ask = asked or not self._sure(role, free, found)

    def _candidates(self, role: DeviceRole) -> tuple[list[DeviceConfig], ...]:
        """The devices on its driver that can do all of it, those that cannot,
        those on another driver that can, those that can do some of it or are the
        same sort of device, and every other one, which is there to pick and is
        no reason to ask."""
        found: tuple[list[DeviceConfig], ...] = ([], [], [], [], [])
        for device in self.room.project.devices:
            other, lacks = device.driver != role.driver, self._lacks(device, role)
            if not other or self.room.info(device.id):
                unlike = other and len(lacks) >= max(_asked_of(role), 1) and not self._same_sort(device, role)
                found[4 if unlike else 2 * other + bool(lacks)].append(device)
        found[3].sort(key=lambda device: len(self._lacks(device, role)))
        return found

    def _same_sort(self, device: DeviceConfig, role: DeviceRole) -> bool:
        return role.category != "" and self.room.info(device.id).get("category") == role.category

    def _sure(self, role: DeviceRole, free: list[DeviceConfig], found: DeviceConfig | None) -> bool:
        """Whether nobody has to be asked which of ``free`` it is: there is one
        left, or it is one of several the collection uses, each there by name."""
        if role.driver in self.unsure:
            return False
        alike = sum(other.driver == role.driver for other in self.roles.values())
        return len(free) == 1 or alike > 1 and found is not None

    def _lacks(self, device: DeviceConfig, role: DeviceRole) -> list[str]:
        """The commands, and on another driver the readings, a device has
        nothing for, under that name or one that says the same."""
        info, same = self.room.info(device.id), device.driver == role.driver
        if not info:
            return [] if same else [*role.commands, *role.readings, "driver"]
        commands = {id_: param_label(id_, one) for id_, one in (info.get("commands") or {}).items()}
        lacks = [name for name in role.commands if name not in commands and not alike([name], commands).sure]
        return lacks + [name for name in role.readings if not same and not _has_reading(info, name)]


def _role_words(role: DeviceRole) -> str:
    """The device as it was called, with what it is when its name does not say."""
    return role.name if role.driver_name in ("", role.name) else f"{role.name} ({role.driver_name})"


def _named(id_: str, name: str, devices: list[DeviceConfig]) -> DeviceConfig | None:
    return next((d for d in devices if d.id == closed_name(id_)), None) or next((d for d in devices if d.name == name), None)


def _has_reading(info: Mapping[str, Any], reading: str) -> bool:
    """Whether a driver has a reading: its own, one OpenAVC gives every device,
    or a child's (``zone.*.level``)."""
    child_type, _, rest = reading.partition(".*.")
    definition = (info.get("child_entity_types") or {}).get(child_type) or {} if rest else info
    held, always = definition.get("state_variables") or {}, CHILD_RESERVED_PROPS if rest else PLATFORM_DEVICE_KEYS
    name = rest or reading
    return name in always or name in held or alike([name], dict.fromkeys(held, "")).sure


def _asked_of(role: DeviceRole) -> int:
    """How much of what is used is a driver's own, and not in every device."""
    return len(role.commands) + sum(name not in PLATFORM_DEVICE_KEYS for name in role.readings)


#: How many of the things a device lacks are named beside it.
_NAMED = 3


def _some(lacks: list[str]) -> str:
    """The names of what a device lacks, and how many more there are."""
    named = [readable_key(name.replace(".*.", "_")) for name in lacks[:_NAMED]]
    rest = [f"{len(lacks) - _NAMED} more"] if len(lacks) > _NAMED else []
    return " or ".join(filter(None, [", ".join([*named, *rest][:-1]), [*named, *rest][-1]]))
