"""Connecting, later, what a collection used that the project did not have when
it was added: the devices, zones, groups, pages and controls its record still
waits for (``core/collection_record``).

Only what that add brought is changed, so another add of the same collection
keeps waiting, or stays with what it was connected to.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from openavc.core.collection_add import CHOSEN
from openavc.core.collection_choice import Choice, child_key, device_key, outside_key
from openavc.core.collection_file import Children, Collection, DeviceRole, GroupRole, OutsideRole
from openavc.core.collection_match import Match, match
from openavc.core.collection_needs import Needs
from openavc.core.collection_notes import Notes
from openavc.core.collection_record import Part, as_kept, drop, is_changed, mark, parts_of, read_parts, set_in
from openavc.core.collection_names import (
    CHILD, CONTROL, DEVICE, GROUP, MACRO, PAGE, READING, SCRIPT, VARIABLE, Ref, Shape, open_name,
)
from openavc.core.collection_refs import References
from openavc.core.collection_room import Room
from openavc.core.collection_script import ScriptNames
from openavc.core.collection_told import Said, Shown, Told
from openavc.core.collection_wants import Want, Wants
from openavc.core.project_loader import AddedCollection, MacroConfig, UIElement, UIPage, VariableConfig


class ChoiceGone(LookupError):
    """An answer names something the project no longer has."""


def questions(room: Room, record: AddedCollection, answers: Mapping[str, str] | None = None) -> list[Choice]:
    """Everything there is to choose, with what it could be and the likeliest
    chosen, ``ask`` for each that is not connected yet. Answering for a device
    adds what is used on it. What was answered is not connected until
    :func:`connect`."""
    choices = _match(room, record, answers).choices
    for key, choice in choices.items():
        choice.ask = choice.ask or key in record.waiting
    return list(choices.values())


def waiting(room: Room, record: AddedCollection, answers: Mapping[str, str] | None = None) -> list[Choice]:
    """Those that are still not connected, or were answered just now."""
    return [choice for choice in questions(room, record, answers) if choice.ask or choice.key in (answers or {})]


class Connected(NamedTuple):
    """Each script that changed, by its id, for the caller to write, and what
    everything was connected to, by a choice's key, empty for one left open:
    the answers that connect it the very same way again."""

    scripts: dict[str, str]
    answers: dict[str, str]


def connect(room: Room, record: AddedCollection, answers: Mapping[str, str]) -> Connected:
    """Connect what ``answers`` names, by a choice's key, with each child
    entity of a device it names that needs no answer. Changes the room's
    project and the record."""
    chosen = _match(room, record, answers)
    _check(chosen, answers)
    done = _settled(chosen, answers)
    untouched = [part for part in parts_of(record) if not is_changed(room, record, part)]
    writer = _Writer(room, record, chosen, _chosen(done))
    scripts = writer.write()
    _mark(room, record, untouched, scripts)
    record.waiting = _still(record, chosen, done)
    made_for = chosen.made_for(writer.roles)
    record.made_for |= {device: made_for[device] for device in _chosen(done).values() if device in made_for}
    record.to_check += [one for one in as_kept(writer.notes.found) if one not in record.to_check]
    left_open = dict.fromkeys(_children_of(done, chosen.choices), "")
    return Connected(scripts, {**answers, **left_open, **_chosen(done)})


def _check(chosen: Match, answers: Mapping[str, str]) -> None:
    if any(answer and chosen.chosen(key) != answer for key, answer in answers.items()):
        raise ChoiceGone("Something you chose is no longer in this project. Choose again.")


def _mark(room: Room, record: AddedCollection, parts: list[Part], scripts: Mapping[str, str]) -> None:
    """Take ``parts`` as they are now for what the add brought."""
    for part in parts:
        held = scripts.get(part.id) if part.kind == SCRIPT else None
        record.parts[part.kind][part.id] = mark(held if held is not None else set_in(room, part))


def _roles(room: Room, record: AddedCollection) -> tuple[dict[str, DeviceRole], dict[str, str]]:
    """Each device to connect, or with a zone to connect, as a collection uses
    one, and for the second kind that it is the device it is."""
    roles = {name: DeviceRole.model_validate(_role(about)) for name, about in _waits(record, DEVICE)}
    settled: dict[str, str] = {}
    for name, about in _waits(record, CHILD):
        device, child_type, used = name.split(":", 2)
        if there := room.devices.get(device):
            role = roles.setdefault(device, DeviceRole(name=there.name, driver=there.driver))
            role.children.setdefault(child_type, Children()).used[used] = about["name"]
            settled[device_key(device)] = device
    return roles, settled


def _waits(record: AddedCollection, wanted: str) -> list[tuple[str, dict[str, Any]]]:
    """What waits of one kind: its name in the project, and what is known of it."""
    held = [(key.partition(":"), about) for key, about in record.waiting.items()]
    return [(name, about) for (kind, _, name), about in held if kind == wanted]


def _role(about: dict[str, Any]) -> dict[str, Any]:
    return {"name": about["name"], **about.get("role", {})}


def _match(room: Room, record: AddedCollection, answers: Mapping[str, str] | None) -> Match:
    roles, settled = _roles(room, record)
    groups = {name: GroupRole.model_validate(_role(about)) for name, about in _waits(record, GROUP)}
    outside = {Ref(kind, name): about for kind in (PAGE, CONTROL) for name, about in _waits(record, kind)}
    wants = Collection(name=record.name, devices=roles, groups=groups, outside={
        outside_key(ref.kind, ref.name): OutsideRole.model_validate(_role(about)) for ref, about in outside.items()
    })
    needs = Needs(_asked_of(room, record, roles), list(outside))
    found = match(wants, _without_its_own(room, record), needs, answers={**(answers or {}), **settled})
    for key in settled:
        choice = found.choices[key]
        choice.options = [one for one in choice.options if one.id == choice.chosen]
    return found


def _asked_of(room: Room, record: AddedCollection, roles: Mapping[str, DeviceRole]) -> dict[str, Want]:
    """What the add asks of each device it waits for."""
    known = _knowing(room, roles)
    wants = Wants(known.shape)
    read_parts(room=known, record=record, walk=known.walk(wants.visit, wants.tell, wants.shown))
    return {role: want for role, want in wants.by.items() if role in roles}


def _knowing(room: Room, roles: Mapping[str, DeviceRole]) -> Room:
    """The same project, with what each device that is not in it yet takes."""
    return Room(room.project, room.installed, room.files, waited={
        name: Shape({t: {"id_format": c.id_format} for t, c in role.children.items()}, role.child_params)
        for name, role in roles.items() if name not in room.devices
    })


def _without_its_own(room: Room, record: AddedCollection) -> Room:
    """The project as it is without this add, whose own controls neither use
    up a zone nor are one it could connect to."""
    project = room.project.model_copy(update={"ui": room.project.ui.model_copy()})
    own = set(parts_of(record))
    drop(project, own)
    without = Room(project, room.installed, room.files)
    without.child_uses = [use for use in room.child_uses if use.by.isdisjoint(own)]
    return without


def _chosen(done: Mapping[str, Choice]) -> dict[str, str]:
    return {key: choice.chosen for key, choice in done.items()}


def _settled(chosen: Match, answers: Mapping[str, str]) -> dict[str, Choice]:
    """What is answered, the one zone a device among these could mean, and
    what one on another driver uses instead."""
    held = {key: choice for key, choice in chosen.choices.items() if choice.chosen}
    done = {key: choice for key, choice in held.items() if key in answers}
    instead = {key: c for key, c in chosen.choices.items() if c.optional and device_key(key.split(":")[1]) in done}
    return done | instead | {key: held[key] for key in _children_of(done, held) if not held[key].ask}


def _kind(key: str) -> str:
    return key.partition(":")[0]


def _children_of(done: Mapping[str, Choice], choices: Mapping[str, Choice]) -> list[str]:
    """The choices that are child entities of the devices in ``done``."""
    return [key for key in choices if _kind(key) == CHILD and device_key(key.split(":")[1]) in done]


def _still(record: AddedCollection, chosen: Match, done: Mapping[str, Choice]) -> dict[str, dict[str, Any]]:
    """What is waiting once ``done`` is connected: the zones of a device just
    connected that were not chosen join it, under the device they are now on."""
    still = {key: about for key, about in record.waiting.items() if key not in done}
    for key in _children_of(done, chosen.choices):
        _child, device, rest = key.split(":", 2)
        if key not in done:
            child_type, _, used = rest.partition(":")
            there = chosen.child_type(device, child_type) or child_type
            on_it = child_key(done[device_key(device)].chosen, there, open_name(used))
            still.setdefault(on_it, {"name": chosen.choices[key].called})
    return still


class _Writer:
    """Writes each connected name in place of the one that waited, in what the
    add brought. ``new`` is what each choice that is connected is now."""

    def __init__(self, room: Room, record: AddedCollection, match: Match, new: Mapping[str, str]) -> None:
        self.room, self.record, self.match, self.new = room, record, match, new
        self.roles = _roles(room, record)[0]
        self.known = _knowing(room, self.roles)
        self.walk = self.known.walk(self.visit, self.tell, self.shown)
        self.notes = Notes(match, self.roles, self.walk, self._called)
        self._on: set[str] = set()  # the devices just connected that the script being read uses

    def write(self) -> dict[str, str]:
        ids = {kind: set(held) for kind, held in self.record.parts.items()}
        _rewrite_pages(self.room, self.walk, ids)
        _rewrite_logic(self.room, self.walk, ids)
        return self._scripts(ids.get(SCRIPT, set()))

    def visit(self, ref: Ref, where: str) -> str:
        if ref.kind == READING:
            return self.match.reading(ref) if self._is_connected(ref.device) else ref.name
        key = CHOSEN.get(ref.kind)
        if key is None:
            return ref.name
        if key(ref) in self.new:
            self._on |= {ref.name} if ref.kind == DEVICE else set()
            return self.new[key(ref)]
        left_open = ref.kind == CHILD and self._is_connected(ref.device) and key(ref) in self.match.choices
        return open_name(ref.name) if left_open else ref.name

    def tell(self, told: Told, where: str) -> Said | None:
        if not self._is_connected(told.device):
            return Said.same(told)
        said = self.match.tell(told)
        self.notes.told(told, said, where)
        return said

    def shown(self, shown: Shown, where: str) -> Any:
        if not self._is_connected(shown.device):
            return shown.value
        new = self.match.shown(shown)
        self.notes.shown(shown, new, where)
        return new

    def _called(self, device: str) -> str:
        there = self.room.devices.get(self.new.get(device_key(device), device))
        return there.name if there else self.roles[device].name

    def _is_connected(self, device: str) -> bool:
        """Whether it is one of the devices being connected now."""
        return device_key(device) in self.new

    def _scripts(self, ids: set[str]) -> dict[str, str]:
        """The scripts that name something connected, as they are now."""
        changed: dict[str, str] = {}
        for script in self.room.project.scripts:
            source = self.room.files.script(script.id) if script.id in ids else None
            if source is None:
                continue
            self._on, self.walk.at = set(), (SCRIPT, script.id)
            written = ScriptNames(source, self.walk, self.known.is_device, f"{script.id}.py").rewritten()
            self.notes.script(script.id, self._on)
            if written != source:
                changed[script.id] = written
        return changed


def _rewrite_logic(room: Room, walk: References, ids: Mapping[str, set[str]]) -> None:
    project, macros, variables = room.project, ids.get(MACRO, set()), ids.get(VARIABLE, set())
    project.macros = [_read(walk.macro, m, MacroConfig) if m.id in macros else m for m in project.macros]
    project.variables = [_read(walk.variable, v, VariableConfig) if v.id in variables else v for v in project.variables]


def _rewrite_pages(room: Room, walk: References, ids: Mapping[str, set[str]]) -> None:
    controls, pages = ids.get(CONTROL, set()), ids.get(PAGE, set())
    for index, page in enumerate(room.project.ui.pages):
        page.elements = [_read(walk.control, e, UIElement) if e.id in controls else e for e in page.elements]
        if page.id in pages:
            data = page.model_dump(mode="json")
            walk.page(data)
            room.project.ui.pages[index] = UIPage.model_validate(data)


def _read(walk: Any, held: Any, model: Any) -> Any:
    data = held.model_dump(mode="json")
    walk(data)
    return model.model_validate(data)
