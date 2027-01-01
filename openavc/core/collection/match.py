"""What a collection connects to in a project: which of its devices each one it
uses becomes, and the child entities, device groups and pages it names from
outside.

:func:`match` answers every one it can know and asks only the rest. Each is a
:class:`Choice`, all of them listed, so the ones settled by themselves can be
changed too; ``ask`` marks the few a person has to look at, with the likeliest
already chosen. A choice left empty waits: it is added, and listed as not
connected.

A device is matched in this order (``core/collection/devices``): the project's
only one on the same driver, or the only one left; several on it, asked, unless
each of the collection's is there under its own id or name; and with none, one
on another driver, always asked.
What stands for each thing the collection does is then a choice too
(``core/collection/stand_in``). One child entity is one question however many
places use it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection.already import Already
from openavc.core.collection.between import Between
from openavc.core.collection.child_types import Types
from openavc.core.collection.children import ChildrenHere, child_words, children_of
from openavc.core.collection.children_there import ChildrenThere, type_by_name
from openavc.core.collection.choice import (
    THERE,
    Check,
    Choice,
    Option,
    child_key,
    child_of,
    device_key,
    outside_key,
    role_of,
    without_role,
)
from openavc.core.collection.devices import Devices
from openavc.core.collection.file import Collection, DeviceRole, OutsideRole
from openavc.core.collection.names import CHILD, CONTROL, GROUP, PAGE, Ref, as_written, in_words
from openavc.core.collection.needs import Needs
from openavc.core.collection.room import Room
from openavc.core.collection.stand_in import StandIn
from openavc.core.collection.told import Said, Shown, Told
from openavc.core.collection.wants import Want
from openavc.core.not_connected import closed_name
from openavc.core.project_loader import MadeFor


@dataclass
class Match:
    """Every choice, in the order to show them."""

    choices: dict[str, Choice] = field(default_factory=dict)
    #: The devices that are not on the driver the collection was saved with, by role.
    stand_ins: dict[str, StandIn] = field(default_factory=dict)

    def tell(self, told: Told) -> Said | None:
        """The command to write in the place of one, None where it stays as it was saved."""
        stand_in = self.stand_ins.get(told.device)
        return stand_in.tell(told) if stand_in else Said.same(told)

    def reading(self, ref: Ref) -> str:
        stand_in = self.stand_ins.get(ref.device)
        return stand_in.written(ref.name) if stand_in else ref.name

    def shown(self, shown: Shown) -> Any:
        stand_in = self.stand_ins.get(shown.device)
        return stand_in.shown(shown) if stand_in else shown.value

    def child_form(self, ref: Ref, value: Any, text: str, new: str) -> Any:
        """A child entity as the device's own commands take it."""
        stand_in = self.stand_ins.get(ref.device)
        return stand_in.child_form(ref.child_type, value, text, new) if stand_in else as_written(value, text, new)

    def made_for(self, roles: Mapping[str, DeviceRole]) -> dict[str, MadeFor]:
        """Each project device that is not what the collection was saved with,
        with what it was and what stands for what."""
        return {
            self.chosen(device_key(id_)): MadeFor(
                role=roles[id_].model_dump(mode="json", exclude_defaults=True), types=stand_in.types,
                answers={
                    without_role(key): choice.chosen for key, choice in self.choices.items()
                    if choice.chosen and role_of(key) == id_ and key not in {device_key(id_), *stand_in.half}
                },
                begun={without_role(key): self.chosen(key) for key in stand_in.half if self.chosen(key)},
            ) for id_, stand_in in self.stand_ins.items()
        }

    def child_type(self, role: str, child_type: str) -> str:
        """The type a device has for one of the collection's child entities,
        empty where nothing the collection does with it has a place there."""
        stand_in = self.stand_ins.get(role)
        return stand_in.child_type(child_type) if stand_in else child_type

    def chosen(self, key: str) -> str:
        choice = self.choices.get(key)
        return choice.chosen if choice else ""

    def written(self, key: str) -> str:
        """What to write for one: a child entity of another make by its id alone."""
        stand_in, chosen = self.stand_ins.get(role_of(key)), self.chosen(key)
        is_typed = stand_in is not None and not stand_in.is_same_driver and key.startswith(f"{CHILD}:")
        return chosen.partition(":")[2] if is_typed else chosen

    @property
    def to_see(self) -> list[Choice]:
        """All but what a list of every one there is has in it."""
        return [choice for choice in self.choices.values() if not choice.listed]

    @property
    def questions(self) -> list[Choice]:
        return [choice for choice in self.choices.values() if choice.ask]

    @property
    def unsure(self) -> dict[str, Check]:
        """What is kept as it was saved, by its choice's key, for a person to check."""
        return {key: self._kept(choice) for key, choice in self.choices.items() if choice.unsure}

    def _kept(self, choice: Choice) -> Check:
        role, child_type, _used = child_of(choice.key)
        there = child_key(self.chosen(device_key(role)), self.child_type(role, child_type), self.written(choice.key))
        return Check(choice.name, choice.note, about=there, fix=THERE)

    @property
    def waiting(self) -> list[Choice]:
        return [choice for choice in self.choices.values() if not choice.chosen and not choice.optional]


def match(
    collection: Collection, room: Room, needs: Needs, *, answers: Mapping[str, str] | None = None,
    types: Mapping[str, Mapping[str, str]] | None = None, suggests: bool = True,
) -> Match:
    """``needs`` is what the collection asks of each device and names outside
    itself, ``answers`` what the
    programmer has chosen, by a choice's key, in the order they did, and
    ``types`` what is known already to stand for the types of child entity of
    each device. Without ``suggests`` nothing on another make is chosen that
    they did not."""
    matcher = _Matcher(room, answers or {}, types or {}, suggests)
    Devices(room, collection.devices, needs).settle(matcher.add, matcher.answers)
    matcher.match.choices = {key: matcher.match.choices[key] for key in map(device_key, collection.devices)}
    for role_id, role in collection.devices.items():
        matcher.on_device(role_id, role, needs.by.get(role_id) or Want())
    for role_id, group in collection.groups.items():
        matcher.named(outside_key(GROUP, role_id), group.name, "device group", [(g.id, g.name) for g in room.project.device_groups])
    for ref in needs.outside:
        key = outside_key(ref.kind, ref.name)
        about = collection.outside.get(key) or OutsideRole(name=ref.name)
        if ref.kind == PAGE:
            choice = matcher.named(key, about.name, "page", [(p.id, p.name) for p in room.project.ui.pages])
        else:
            choice = matcher.control(ref.name, about.name)
        choice.used_by = about.used_by
    return matcher.match


@dataclass
class _Matcher:
    room: Room
    answers: Mapping[str, str]
    types: Mapping[str, Mapping[str, str]]
    suggests: bool = True
    match: Match = field(default_factory=Match)

    def add(self, choice: Choice) -> Choice:
        """A choice, with the programmer's answer in place of the one worked out,
        which may be the same one: a child entity kept as it was saved is no option yet."""
        given = self.answers.get(choice.key)
        answer = None if given is None else choice.as_answer(given)
        if answer is not None:
            choice.chosen, choice.ask = answer, False
        elif given is not None:  # it has gone since it was chosen
            choice.chosen, choice.ask = choice.chosen if self.suggests else "", True
        self.match.choices[choice.key] = choice
        return choice

    def on_device(self, role_id: str, role: DeviceRole, want: Want) -> None:
        """Everything that is used on one device."""
        between = self.between(role_id, role, want)
        self.children(role_id, role, want, between)
        if between:
            self.match.stand_ins[role_id] = StandIn(between, want)

    def between(self, role_id: str, role: DeviceRole, want: Want) -> Between | None:
        """What a device is in the place of one it is not the same as: on
        another driver, or on the same one without a command that is used."""
        device = self.room.devices.get(self.match.chosen(device_key(role_id)))
        if device is None or not self.room.info(device.id):
            return None
        there, is_same = self.room.there(device.id), device.driver == role.driver
        if is_same and there.defined.keys() >= want.commands:
            return None
        between = Between(
            role_id, role, there, is_same, self.add, lambda type_: children_of(self.room, device.id, type_), self.suggests,
            dict(self.types.get(role_id) or {}),
        )
        if not is_same:
            answers = {key: answer for key, answer in self.answers.items() if role_of(key) == role_id}
            Types(between, want, answers, lambda type_: type_by_name(between.children, there.child_types, role.children.get(type_))).settle()
        return between

    def children(self, role_id: str, role: DeviceRole, want: Want, between: Between | None) -> None:
        """Which child entity each one used becomes. It is asked first, since
        its type says which commands there are likely."""
        device = self.match.chosen(device_key(role_id))
        is_other = between is not None and not between.is_same_driver
        already = Already(self.room, device, role, want)
        for child_type, uses in role.children.items() if device else ():
            if is_other:
                type_ = between.types.get(child_type, "")
                found = ChildrenThere(self.room, device, type_, self.suggests, already.children(child_type, type_)).found(uses)
            else:
                found = ChildrenHere(self.room, device, child_type, already.children(child_type, child_type)).found(uses)
            for name, one in found.items():
                called = uses.used[name]
                choice = Choice(child_key(role_id, child_type, name), called, child_words(child_type, name, called), one.options, *one.settled)
                choice.used_by, choice.typed = want.children.get((child_type, name), []), one.typed
                self.add(choice)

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
