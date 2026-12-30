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
and with none, any device whose driver has every command and reading used. One zone or channel is
one question however many places use it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.core.collection_children import child_words, children_of, settle
from openavc.core.collection_file import Collection, DeviceRole, OutsideRole
from openavc.core.collection_refs import CHILD, CONTROL, DEVICE, GROUP, PAGE, Ref, closed_name, in_words
from openavc.core.collection_room import Room
from openavc.core.project_loader import DeviceConfig
from openavc.drivers.spec import CHILD_RESERVED_PROPS, PLATFORM_DEVICE_KEYS


class Option(NamedTuple):
    """One thing a choice can be, and what to know before choosing it."""

    id: str
    name: str
    note: str = ""


@dataclass
class Choice:
    """One thing outside the collection it connects to. ``key`` is how an
    answer names it (``device:projector``, ``child:dsp:zone:2``), ``called``
    what it was called where the collection was made, and ``name`` that and
    what kind of thing it is."""

    key: str
    called: str
    name: str
    options: list[Option]
    chosen: str = ""
    ask: bool = False
    note: str = ""
    #: Kept as it was saved, with nothing here to check it against yet.
    unsure: bool = False


@dataclass
class Match:
    """Every choice, in the order to show them."""

    choices: dict[str, Choice] = field(default_factory=dict)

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
        return [choice for choice in self.choices.values() if not choice.chosen]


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

    def children(self, role_id: str, role: DeviceRole) -> None:
        device = self.match.chosen(device_key(role_id))
        for child_type, uses in role.children.items() if device else ():
            held = children_of(self.room, device, child_type)
            options = [Option(id_, child_words(child_type, id_, name)) for id_, name in held.items()]
            for name, settled in settle(self.room, device, child_type, uses).items():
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
        fits, short, others = self._candidates(role)
        choice = Choice(device_key(role_id), role.name, _role_words(role), [
            *(Option(d.id, d.name) for d in fits),
            *(Option(d.id, d.name, f"It has no {', '.join(self._lacks(d, role))}.") for d in short),
            *(Option(d.id, d.name, "It uses another driver.") for d in others),
        ])
        self._likeliest(choice, role_id, role, fits or others, asked=not fits)
        return choice

    def _likeliest(self, choice: Choice, role_id: str, role: DeviceRole, could: list[DeviceConfig], *, asked: bool) -> None:
        """Choose the likeliest of the devices it could be that no other one
        took, and whether a person has to look at it."""
        free = [d for d in could if d.id not in self.taken]
        if any(d.id == self.under for d in free):
            choice.chosen = self.under
        elif free:
            found = _named(role_id, role.name, free)
            choice.chosen = (found or free[0]).id
            choice.ask = asked or not self._sure(role, free, found)
        else:
            choice.ask = bool(choice.options)

    def _candidates(self, role: DeviceRole) -> tuple[list[DeviceConfig], ...]:
        """The devices on its driver that can do all of it, those that cannot,
        and those on another driver that can."""
        devices = self.room.project.devices
        same = [d for d in devices if d.driver == role.driver]
        fits = [d for d in same if not self._lacks(d, role)]
        others = [d for d in devices if d.driver != role.driver and not self._lacks(d, role)]
        return fits, [d for d in same if d not in fits], others

    def _sure(self, role: DeviceRole, free: list[DeviceConfig], found: DeviceConfig | None) -> bool:
        """Whether nobody has to be asked which of ``free`` it is: there is one
        left, or it is one of several the collection uses, each there by name."""
        if role.driver in self.unsure:
            return False
        alike = sum(other.driver == role.driver for other in self.roles.values())
        return len(free) == 1 or alike > 1 and found is not None

    def _lacks(self, device: DeviceConfig, role: DeviceRole) -> list[str]:
        """The commands, and on another driver the readings, a device does not have."""
        info, same = self.room.info(device.id), device.driver == role.driver
        if not info:
            return [] if same else ["driver installed"]
        commands = [name for name in role.commands if name not in (info.get("commands") or {})]
        return commands + [name for name in role.readings if not same and not _has_reading(info, name)]


def _role_words(role: DeviceRole) -> str:
    """The device as it was called, with what it is when its name does not say."""
    return role.name if role.driver_name in ("", role.name) else f"{role.name} ({role.driver_name})"


def _named(id_: str, name: str, devices: list[DeviceConfig]) -> DeviceConfig | None:
    return next((d for d in devices if d.id == closed_name(id_)), None) or next((d for d in devices if d.name == name), None)


def _has_reading(info: Mapping[str, Any], reading: str) -> bool:
    """Whether a driver has a reading: its own, one OpenAVC gives every device,
    or a child's (``zone.*.level``)."""
    child_type, _, rest = reading.partition(".*.")
    if rest:
        definition = (info.get("child_entity_types") or {}).get(child_type) or {}
        return rest in CHILD_RESERVED_PROPS or rest in (definition.get("state_variables") or {})
    return reading in PLATFORM_DEVICE_KEYS or reading in (info.get("state_variables") or {})
