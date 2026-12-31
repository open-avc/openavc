"""Connecting, later, what a collection used that the project did not have when
it was added: the devices, child entities, groups, pages and controls its record
still waits for (``core/collection_record``), and setting what was left for
later on another make of device (``core/collection_unset``).

Only what that add brought is changed, so another add of the same collection
keeps waiting, or stays with what it was connected to.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, NamedTuple

from openavc.core.collection_add import CHOSEN
from openavc.core.collection_choice import Check, Choice, child_key, device_key, outside_key, role_of
from openavc.core.collection_file import Children, Collection, DeviceRole, GroupRole, OutsideRole
from openavc.core.collection_match import Match, match
from openavc.core.collection_needs import Needs
from openavc.core.collection_notes import Notes
from openavc.core.collection_record import Part, as_kept, drop, is_changed, mark, parts_of, read_parts, set_in
from openavc.core.collection_names import CHILD, CONTROL, DEVICE, GROUP, MACRO, PAGE, READING, SCRIPT, VARIABLE, Ref
from openavc.core.collection_refs import References
from openavc.core.collection_room import Room
from openavc.core.collection_script import ScriptNames
from openavc.core.collection_told import Said, Shown, Told
from openavc.core.collection_unset import Unset, knowing, unset_in
from openavc.core.collection_wants import Want, Wants
from openavc.core.not_connected import is_open, open_name
from openavc.core.project_loader import AddedCollection, MacroConfig, MadeFor, UIElement, UIPage, VariableConfig


class ChoiceGone(LookupError):
    """An answer names something the project no longer has."""


def questions(room: Room, record: AddedCollection, answers: Mapping[str, str] | None = None) -> list[Choice]:
    """Everything there is to choose, with what it could be and the likeliest
    chosen, ``ask`` for each that is not connected or set yet. Answering for a
    device adds what is used on it. What was answered is not connected until
    :func:`connect`."""
    return _Open(room, record).questions(answers or {})


def waiting(room: Room, record: AddedCollection) -> list[Choice]:
    """What is not connected: the devices, and the child entities, groups,
    pages and controls. What is not set on a device is said with what it does
    (``core/collection_problems``)."""
    still = _Open(room, record)
    return [choice for choice in still.questions({}) if choice.key in still.not_connected]


class Connected(NamedTuple):
    """Each script that changed, by its id, for the caller to write, and what
    everything was connected to, by a choice's key, empty for one left open:
    the answers that connect it the very same way again."""

    scripts: dict[str, str]
    answers: dict[str, str]


def connect(room: Room, record: AddedCollection, answers: Mapping[str, str]) -> Connected:
    """Connect what ``answers`` names, by a choice's key, with everything on a
    device it names that needs no answer. Changes the room's project and the
    record."""
    still = _Open(room, record)
    chosen = still.match(answers)
    if any(answer and chosen.chosen(key) != answer for key, answer in answers.items()):
        raise ChoiceGone("Something you chose is no longer in this project. Choose again.")
    new = _settled(chosen, answers, still.others)
    untouched = [part for part in parts_of(record) if not is_changed(room, record, part)]
    writer = _Writer(still, chosen, new)
    scripts = writer.write()
    _mark(room, record, untouched, scripts)
    record.waiting = {key: about for key, about in still.waits.items() if key not in new} | _left_open(chosen, new)
    for device, made in chosen.made_for(still.roles).items():
        if device:
            record.made_for[device] = _with_the_last(record.made_for.get(device), made)
    kept = [Check(choice.name, choice.note) for choice in chosen.unsure if choice.key in new]
    record.to_check += [one for one in as_kept([*kept, *writer.notes.found]) if one not in record.to_check]
    on = {role for role in still.roles if device_key(role) in new}
    every = {key: new.get(key, "") for key in chosen.choices if key in answers or role_of(key) in on}
    return Connected(scripts, {**answers, **every})


def _settled(chosen: Match, answers: Mapping[str, str], others: Mapping[str, Unset]) -> dict[str, str]:
    """What everything is connected to now, by its choice's key: what is
    answered, and on the devices among it what needs no answer."""
    held = {key: choice for key, choice in chosen.choices.items() if choice.chosen}
    on = {role_of(key) for key in held if key.partition(":")[0] == DEVICE and (key in answers or role_of(key) in others)}
    return {
        key: choice.chosen for key, choice in held.items()
        if key in answers or role_of(key) in on and not (choice.ask and _kind(key) == CHILD)
    }


def _with_the_last(before: MadeFor | None, now: MadeFor) -> MadeFor:
    """What is known of a device once more of it is set."""
    if before is None:
        return now
    return MadeFor.model_validate(_both(before.model_dump(), now.model_dump()))


def _both(one: Any, other: Any) -> Any:
    if isinstance(one, dict) and isinstance(other, dict):
        return {**one, **{name: _both(one[name], held) if name in one else held for name, held in other.items()}}
    if isinstance(one, list) and isinstance(other, list):
        return [*one, *(held for held in other if held not in one)]
    return other


def _mark(room: Room, record: AddedCollection, parts: list[Part], scripts: Mapping[str, str]) -> None:
    """Take ``parts`` as they are now for what the add brought."""
    for part in parts:
        held = scripts.get(part.id) if part.kind == SCRIPT else None
        record.parts[part.kind][part.id] = mark(held if held is not None else set_in(room, part))


def _kind(key: str) -> str:
    return key.partition(":")[0]


def _role(about: dict[str, Any]) -> dict[str, Any]:
    return {"name": about["name"], **about.get("role", {})}


def _left_open(chosen: Match, new: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """The child entities of a device just connected that were not chosen,
    under that device. On another make they are known by its record."""
    left: dict[str, dict[str, Any]] = {}
    for key, choice in chosen.choices.items():
        role = role_of(key)
        if _kind(key) == CHILD and key not in new and device_key(role) in new and role not in chosen.stand_ins:
            _child, _device, child_type, used = key.split(":", 3)
            left[child_key(new[device_key(role)], child_type, open_name(used))] = {"name": choice.called}
    return left


# --- What is still open ---


@dataclass
class _Named:
    """Everything open that an add names, by the key it waits under."""

    keys: set[str] = field(default_factory=set)

    def visit(self, ref: Ref, where: str) -> str:
        if is_open(ref.name) and ref.kind in CHOSEN:
            self.keys.add(CHOSEN[ref.kind](ref))
        return ref.name


class _Open:
    """What an add still has open in the project as it is: ``waits`` is what
    its record waits for and it still names, ``others`` the devices it is on
    that are another make, and ``roles`` each device there is something to
    choose for, as the collection uses one."""

    def __init__(self, room: Room, record: AddedCollection) -> None:
        self.room, self.record, self.others = room, record, unset_in(room, record)
        named = _Named()
        read_parts(room, record, room.walk(named.visit))
        self.waits = {key: about for key, about in record.waiting.items() if key in named.keys}

    def _waits(self, wanted: str) -> list[tuple[str, dict[str, Any]]]:
        """What waits of one kind: its name in the project, and what is known of it."""
        held = [(key.partition(":"), about) for key, about in self.waits.items()]
        return [(name, about) for (kind, _, name), about in held if kind == wanted]

    @cached_property
    def waited(self) -> dict[str, DeviceRole]:
        return {name: DeviceRole.model_validate(_role(about)) for name, about in self._waits(DEVICE)}

    @cached_property
    def known(self) -> Room:
        return knowing(self.room, self.others, self.waited)

    @cached_property
    def _asked(self) -> _Asked:
        found = _Asked(self.known, self.others)
        read_parts(self.known, self.record, self.known.walk(found.visit, found.tell, found.shown))
        return found

    @cached_property
    def wants(self) -> dict[str, Want]:
        """What the add asks of each device that is not set yet, in the collection's words."""
        held = self._asked.by.items()
        return {id_: want for id_, want in held if id_ in self.waited or id_ in self.others and want != Want()}

    @property
    def not_connected(self) -> set[str]:
        """The keys of what names something the project does not have: what
        waits, and each child entity a command that is set has still to be given."""
        return {*self.waits, *self._asked.children}

    @cached_property
    def roles(self) -> dict[str, DeviceRole]:
        """The devices to connect, those with something to set, and those with
        a child entity to connect."""
        roles = {**self.waited, **{id_: one.role for id_, one in self.others.items() if id_ in self.wants}}
        for name, about in self._waits(CHILD):
            device, child_type, used = name.split(":", 2)
            there = self.room.devices.get(device)
            if there and device not in self.others:
                role = roles.setdefault(device, DeviceRole(name=there.name, driver=there.driver))
                role.children.setdefault(child_type, Children()).used[used] = about["name"]
        return roles

    # --- Asking it ---

    def match(self, answers: Mapping[str, str]) -> Match:
        groups = {name: GroupRole.model_validate(_role(about)) for name, about in self._waits(GROUP)}
        outside = {Ref(kind, name): about for kind in (PAGE, CONTROL) for name, about in self._waits(kind)}
        wants = Collection(name=self.record.name, devices=self.roles, groups=groups, outside={
            outside_key(ref.kind, ref.name): OutsideRole.model_validate(_role(about)) for ref, about in outside.items()
        })
        needs, types = Needs(self.wants, list(outside)), {id_: one.made.types for id_, one in self.others.items()}
        return match(wants, self._without_its_own, needs, answers={**self._known_already, **answers, **self._settled}, types=types)

    @property
    def _settled(self) -> dict[str, str]:
        """The devices that are connected, each being itself."""
        return {device_key(name): name for name in self.roles if name in self.room.devices}

    @property
    def _known_already(self) -> dict[str, str]:
        return {key: chosen for id_, one in self.others.items() if id_ in self.roles for key, chosen in one.answers.items()}

    def questions(self, answers: Mapping[str, str]) -> list[Choice]:
        choices = self.match(answers).choices
        settled = {**self._settled, **self._known_already}
        for key, choice in choices.items():
            choice.ask = choice.ask or key in self.not_connected
            if key in self._settled or key in settled and _kind(key) in _WRITTEN:
                choice.options = [one for one in choice.options if one.id == choice.chosen]
            if key in self._settled:
                choice.options = [one._replace(note=self.room.there(one.id).driver_name) for one in choice.options]
        return [choice for key, choice in choices.items() if choice.ask or self._is_used(key)]

    def _is_used(self, key: str) -> bool:
        """Whether something that is not set needs it: a child entity can be
        one that everything has."""
        role = role_of(key)
        if _kind(key) != CHILD or role not in self.others:
            return True
        _child, _role, child_type, used = key.split(":", 3)
        return (child_type, used) in self.wants[role].children

    @cached_property
    def _without_its_own(self) -> Room:
        """The project as it is without this add, whose own controls neither use
        up a child entity nor are one it could connect to."""
        project = self.room.project.model_copy(update={"ui": self.room.project.ui.model_copy()})
        own = set(parts_of(self.record))
        drop(project, own)
        without = Room(project, self.room.installed, self.room.files)
        without.child_uses = [use for use in self.room.child_uses if use.by.isdisjoint(own)]
        return without


#: What is written once it is answered, and would not change by another answer.
_WRITTEN = (CHILD, READING)


class _Asked(Wants):
    """What is asked of each device an add waits for, and of those in
    ``others`` only what is not set."""

    def __init__(self, known: Room, others: Mapping[str, Unset]) -> None:
        super().__init__(known.shape)
        self.others = others
        #: The child entities of ``others`` not connected in what is set, by their choice's key.
        self.children: set[str] = set()

    def visit(self, ref: Ref, where: str) -> str:
        one = self.others.get(ref.device) if ref.kind in (READING, CHILD) else None
        mine = one.ref(ref) if one else ref
        if mine is not None:
            super().visit(mine, where)
        if one and mine and mine.kind == CHILD and not is_open(ref.child_type):
            self.children.add(child_key(mine.device, mine.child_type, mine.name))
        return ref.name

    def tell(self, told: Told, where: str) -> Said:
        one = self.others.get(told.device)
        mine = one.told(told) if one else told
        if mine is not None:
            self.asked(mine, one.role.child_params if one else self._shape(told.device).child_params, where)
        return Said.same(told)

    def shown(self, shown: Shown, where: str) -> Any:
        one = self.others.get(shown.device)
        for mine in one.shown(shown)[:1] if one else [shown]:
            super().shown(mine, where)
            super().visit(Ref(READING, mine.reading, device=mine.device), where)
        return shown.value


# --- Writing it ---


class _Writer:
    """Writes each connected name in place of the one that waited, in what the
    add brought. ``new`` is what each choice that is connected is now."""

    def __init__(self, still: _Open, match: Match, new: Mapping[str, str]) -> None:
        self.room, self.record, self.others = still.room, still.record, still.others
        self.match, self.new, self.roles, self.known = match, new, still.roles, still.known
        self.walk = self.known.walk(self.visit, self.tell, self.shown)
        self.walk.child_form = self._child_form
        self.notes = Notes(match, self.roles, self.walk)
        self._on: set[str] = set()  # the devices just connected that the script being read uses

    def write(self) -> dict[str, str]:
        ids = {kind: set(held) for kind, held in self.record.parts.items()}
        _rewrite_pages(self.room, self.walk, ids)
        _rewrite_logic(self.room, self.walk, ids)
        return self._scripts(ids.get(SCRIPT, set()))

    # --- Each name ---

    def visit(self, ref: Ref, where: str) -> str:
        mine = self._mine(ref)
        if mine is None:
            return ref.name
        if ref.kind == READING:
            self.notes.reads(ref.device, mine.name, where)
            return self.match.reading(mine)
        key = CHOSEN.get(ref.kind)
        if key is None:
            return ref.name
        if key(mine) in self.new:
            self._on |= {ref.name} if ref.kind == DEVICE else set()
            return self.new[key(mine)]
        left_open = ref.kind == CHILD and self._is_connected(ref.device) and key(mine) in self.match.choices
        return open_name(ref.name) if left_open else ref.name

    def tell(self, told: Told, where: str) -> Said | None:
        one = self.others.get(told.device)
        mine = one.told(told) if one else told
        if mine is None or not self._is_connected(told.device):
            return Said.same(told)
        said = self.match.tell(mine)
        self.notes.told(mine, said, where)
        return said

    def shown(self, shown: Shown, where: str) -> Any:
        one = self.others.get(shown.device)
        mine = next(iter(one.shown(shown)), None) if one else shown
        if mine is None or not self._is_connected(shown.device):
            return shown.value
        new = self.match.shown(mine)
        self.notes.shown(mine, new, where)
        return new

    def _mine(self, ref: Ref) -> Ref | None:
        """A name on a device in the collection's words, None for one that is
        not to be changed."""
        if ref.kind not in (READING, CHILD):
            return ref
        one = self.others.get(ref.device)
        if one:
            return one.ref(ref) if ref.device in self.roles else None
        return ref if ref.kind == CHILD or self._is_connected(ref.device) else None

    def _child_form(self, ref: Ref, value: Any, text: str, new: str) -> Any:
        return self.match.child_form(self._mine(ref) or ref, value, text, new)

    def _is_connected(self, device: str) -> bool:
        """Whether it is one of the devices being connected now, or one with something being set."""
        return device_key(device) in self.new

    def _scripts(self, ids: Iterable[str]) -> dict[str, str]:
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
