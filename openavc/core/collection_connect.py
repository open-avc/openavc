"""Connecting, later, what a collection used that the project did not have when
it was added: the devices, child entities, groups, pages and controls its record
still waits for (``core/collection_record``), and setting what was left for
later on another make of device (``core/collection_unset``).

Only what that add brought is changed, so another add of the same collection
keeps waiting, or stays with what it was connected to.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cached_property
from typing import Any, NamedTuple

from openavc.core.collection_add import CHOSEN
from openavc.core.collection_choice import Check, Choice, Option, child_key, child_of, device_key, outside_key, role_of, without_role
from openavc.core.collection_file import Children, Collection, DeviceRole, GroupRole, OutsideRole
from openavc.core.collection_match import Match, match
from openavc.core.collection_needs import Needs
from openavc.core.collection_notes import Notes
from openavc.core.collection_record import DONE, Part, as_kept, drop, is_changed, mark, parts_of, read_parts, set_in
from openavc.core.collection_names import CHILD, CONTROL, DEVICE, GROUP, MACRO, PAGE, READING, SCRIPT, VARIABLE, Ref
from openavc.core.collection_refs import References
from openavc.core.collection_room import Room
from openavc.core.collection_script import ScriptNames
from openavc.core.collection_titles import retitle
from openavc.core.collection_told import Said, Shown, Told
from openavc.core.collection_unset import Unset, knowing, unset_in
from openavc.core.collection_wants import Want, Wants
from openavc.core.not_connected import is_open, open_name
from openavc.core.project_loader import AddedCollection, MacroConfig, MadeFor, UIElement, UIPage, VariableConfig


class ChoiceGone(LookupError):
    """An answer names something the project no longer has."""


def questions(
    room: Room, record: AddedCollection, answers: Mapping[str, str] | None = None, parts: Iterable[Part] | None = None,
) -> list[Choice]:
    """Everything there is to choose, for ``parts`` of what it brought when
    they are given, with what it could be and the likeliest chosen, ``ask`` for
    each that is not connected or set yet. Answering for a device adds what is
    used on it. What was answered is not connected until :func:`connect`."""
    return _Open(room, record, parts).questions(answers or {})


def waiting(room: Room, record: AddedCollection) -> list[Choice]:
    """What is not connected: the devices, and the child entities, groups,
    pages and controls. What is not set on a device is said with what it does
    (``core/collection_problems``)."""
    still = _Open(room, record)
    choices = [choice for choice in still.questions({}) if choice.key in still.not_connected]
    for choice in choices:
        choice.waits_in = still.not_connected[choice.key]
    return choices


class Connected(NamedTuple):
    """Each script that changed, by its id, for the caller to write, and what
    everything was connected to, by a choice's key, empty for one left open:
    the answers that connect it the very same way again."""

    scripts: dict[str, str]
    answers: dict[str, str]
    #: What undoing it is asked with (``core/collection_undo``).
    undo: str = ""


def connect(room: Room, record: AddedCollection, answers: Mapping[str, str]) -> Connected:
    """Connect what ``answers`` names, by a choice's key, with everything on a
    device it names that needs no answer. Changes the room's project and the
    record."""
    still = _Open(room, record)
    chosen = _matched(still, answers)
    new = _settled(chosen, answers, still.others)
    untouched = [part for part in parts_of(record) if not is_changed(room, record, part)]
    writer = _Writer(still, chosen, new)
    scripts = writer.write()
    retitle(room, chosen, still.roles, _controls_of(room, record), new.keys())
    _mark(room, record, untouched, scripts)
    record.waiting = {key: about for key, about in still.waits.items() if key not in new} | _left_open(chosen, new)
    _keep_made_for(record, chosen, still.roles)
    _keep_checks(record, [*(Check(choice.name, choice.note) for choice in chosen.unsure if choice.key in new), *writer.notes.found])
    return Connected(scripts, {**answers, **_answered(still, chosen, answers, new)})


def _controls_of(room: Room, record: AddedCollection) -> list[UIElement]:
    own = {part.id for part in parts_of(record) if part.kind == CONTROL}
    return [element for page in room.project.ui.pages for element in page.elements if element.id in own]


def _answered(still: _Open, chosen: Match, answers: Mapping[str, str], new: Mapping[str, str]) -> dict[str, str]:
    """Everything that was asked, and all there is on the devices it is on now."""
    on = {role for role in still.roles if device_key(role) in new}
    return {key: new.get(key, "") for key in chosen.choices if key in answers or role_of(key) in on}


def _matched(still: _Open, answers: Mapping[str, str]) -> Match:
    """With nothing in it that is only likely: that is for a person to say."""
    chosen = still.match(answers, suggests=False)
    if any(answer and chosen.chosen(key) != answer for key, answer in answers.items()):
        raise ChoiceGone("Something you chose is no longer in this project. Choose again.")
    return chosen


def _keep_made_for(record: AddedCollection, chosen: Match, roles: Mapping[str, DeviceRole]) -> None:
    """Keep what each device is instead of the one it was saved with. An
    answer that was cleared is none."""
    made = {device: held for device, held in chosen.made_for(roles).items() if device}
    record.made_for |= {device: _with_the_last(record.made_for.get(device), held) for device, held in made.items()}
    cleared = [key for key, choice in chosen.choices.items() if not choice.chosen]
    for key in [one for one in cleared if role_of(one) in record.made_for]:
        for held in (record.made_for[role_of(key)].answers, record.made_for[role_of(key)].begun):
            held.pop(without_role(key), None)


def _keep_checks(record: AddedCollection, checks: list[Check]) -> None:
    """Add what a person has to look at now. What they said is done stays so."""
    listed = [{name: held for name, held in one.items() if name != DONE} for one in record.to_check]
    record.to_check += [one for one in as_kept(checks) if one not in listed]


def _settled(chosen: Match, answers: Mapping[str, str], others: Mapping[str, Unset]) -> dict[str, str]:
    """What everything is connected to now, by its choice's key: what is
    answered, and on the devices among it what needs no answer."""
    held = {key: choice for key, choice in chosen.choices.items() if choice.chosen}
    devices = {role_of(key) for key in held if _kind(key) == DEVICE}
    on = (devices & others.keys()) | {role for role in devices if device_key(role) in answers}
    asked = {key for key, choice in held.items() if choice.ask and _kind(key) == CHILD}
    by_itself = {key for key in held.keys() - asked if role_of(key) in on}
    return {key: choice.chosen for key, choice in held.items() if key in answers.keys() | by_itself}


def _with_the_last(before: MadeFor | None, now: MadeFor) -> MadeFor:
    """What is known of a device once more of it is set."""
    if before is None:
        return now
    both = _both(before.model_dump(), now.model_dump())
    return MadeFor.model_validate({**both, "begun": {key: held for key, held in both["begun"].items() if key not in both["answers"]}})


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


def _name(key: str) -> str:
    """What a choice outside any device is about."""
    return key.partition(":")[2]


def _role(about: dict[str, Any]) -> dict[str, Any]:
    return {"name": about["name"], **about.get("role", {})}


def _left_open(chosen: Match, new: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """The child entities of a device just connected that were not chosen,
    under that device. On another make they are known by its record."""
    on = {role: new[device_key(role)] for role in map(role_of, new) if device_key(role) in new and role not in chosen.stand_ins}
    left: dict[str, dict[str, Any]] = {}
    for key in [one for one in chosen.choices if _kind(one) == CHILD and one not in new]:
        role, child_type, used = child_of(key)
        if role in on:
            left[child_key(on[role], child_type, open_name(used))] = {"name": chosen.choices[key].called}
    return left


# --- What is still open ---


class _Named:
    """Everything open that some parts name, by the key it waits under, with
    the parts that name it."""

    def __init__(self, room: Room, parts: Iterable[Part]) -> None:
        self.keys: dict[str, set[Part]] = {}
        self.walk = room.walk(self.visit)
        read_parts(room, parts, self.walk)

    def visit(self, ref: Ref, where: str) -> str:
        if is_open(ref.name) and ref.kind in CHOSEN:
            self.keys.setdefault(CHOSEN[ref.kind](ref), set()).add(self.walk.part)
        return ref.name


class _Open:
    """What an add still has open in the project as it is: ``waits`` is what
    its record waits for and it still names, ``others`` the devices it is on
    that are another make, and ``roles`` each device there is something to
    choose for, as the collection uses one."""

    def __init__(self, room: Room, record: AddedCollection, parts: Iterable[Part] | None = None) -> None:
        self.room, self.record, self.others = room, record, unset_in(room, record)
        self.parts = parts_of(record) if parts is None else list(parts)
        self._named = _Named(room, self.parts).keys
        self.waits = {key: about for key, about in record.waiting.items() if key in self._named}

    def _waits(self, wanted: str) -> list[tuple[str, dict[str, Any]]]:
        """What waits of one kind, by its key, and what is known of it."""
        return [(key, about) for key, about in self.waits.items() if _kind(key) == wanted]

    @cached_property
    def waited(self) -> dict[str, DeviceRole]:
        return {role_of(key): DeviceRole.model_validate(_role(about)) for key, about in self._waits(DEVICE)}

    @cached_property
    def known(self) -> Room:
        return knowing(self.room, self.others, self.waited)

    @cached_property
    def _asked(self) -> _Asked:
        found = _Asked(self.known, self.others)
        read_parts(self.known, self.parts, found.walk)
        return found

    @cached_property
    def wants(self) -> dict[str, Want]:
        """What the add asks of each device that is not set yet, in the collection's words."""
        held = self._asked.by.items()
        return {id_: want for id_, want in held if id_ in self.waited or id_ in self.others and want != Want()}

    @property
    def not_connected(self) -> dict[str, set[Part]]:
        """What names something the project does not have, by its key: what
        waits, and each child entity a command that is set has still to be
        given. Each with the parts that name it."""
        return {**self._asked.children, **{key: self._named[key] for key in self.waits}}

    @cached_property
    def roles(self) -> dict[str, DeviceRole]:
        """The devices to connect, those with something to set, and those with
        a child entity to connect."""
        roles = {**self.waited, **{id_: one.role for id_, one in self.others.items() if id_ in self.wants}}
        for key, about in self._waits(CHILD):
            device, child_type, used = child_of(key)
            there = self.room.devices.get(device)
            if there and device not in self.others:
                role = roles.setdefault(device, DeviceRole(name=there.name, driver=there.driver))
                role.children.setdefault(child_type, Children()).used[used] = about["name"]
        return roles

    # --- Asking it ---

    def match(self, answers: Mapping[str, str], suggests: bool = True) -> Match:
        groups = {_name(key): GroupRole.model_validate(_role(about)) for key, about in self._waits(GROUP)}
        outside = {Ref(kind, _name(key)): about for kind in (PAGE, CONTROL) for key, about in self._waits(kind)}
        wants = Collection(name=self.record.name, devices=self.roles, groups=groups, outside={
            outside_key(ref.kind, ref.name): OutsideRole.model_validate(_role(about)) for ref, about in outside.items()
        })
        needs, types = Needs(self.wants, list(outside)), {id_: one.made.types for id_, one in self.others.items()}
        return match(
            wants, self._without_its_own, needs, answers={**self._begun, **self._known_already, **answers, **self._settled}, types=types,
            suggests=suggests,
        )

    @property
    def _settled(self) -> dict[str, str]:
        """The devices that are connected, each being itself."""
        return {device_key(name): name for name in self.roles if name in self.room.devices}

    @property
    def _known_already(self) -> dict[str, str]:
        return {key: chosen for id_, one in self.others.items() if id_ in self.roles for key, chosen in one.answers.items()}

    @property
    def _begun(self) -> dict[str, str]:
        """What was picked, and still has a value to be given."""
        return {key: chosen for id_, one in self.others.items() if id_ in self.roles for key, chosen in one.begun.items()}

    def questions(self, answers: Mapping[str, str]) -> list[Choice]:
        choices = self.match(answers).choices
        settled = {**self._settled, **self._known_already}
        for key, choice in choices.items():
            choice.ask = choice.ask or key in self.not_connected
            choice.settled = key in settled and _kind(key) in _WRITTEN
            choice.unsure = choice.unsure or key in self._begun
        for name in [one for one in self.roles if one in self.room.devices]:
            device, there = choices[device_key(name)], self.room.there(name)
            device.options = [Option(name, there.name, there.driver_name)]
        return [choice for key, choice in choices.items() if self._is_shown(key, choice)]

    def _is_shown(self, key: str, choice: Choice) -> bool:
        """What is written already is not chosen again: only its device is
        shown, to say what the rest is on."""
        if choice.settled and _kind(key) != DEVICE:
            return False
        return choice.ask or self._is_used(key)

    def _is_used(self, key: str) -> bool:
        """Whether something that is not set needs it: a child entity can be
        one that everything has."""
        if _kind(key) != CHILD or role_of(key) not in self.others:
            return True
        role, *child = child_of(key)
        return tuple(child) in self.wants[role].children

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
_WRITTEN = (DEVICE, CHILD, READING)


class _Asked(Wants):
    """What is asked of each device an add waits for, and of those in
    ``others`` only what is not set."""

    def __init__(self, known: Room, others: Mapping[str, Unset]) -> None:
        super().__init__(known.shape)
        self.others, self.walk = others, known.walk(self.visit, self.tell, self.shown)
        #: The child entities of ``others`` not connected in what is set, by their choice's key, with where.
        self.children: dict[str, set[Part]] = {}

    def visit(self, ref: Ref, where: str) -> str:
        one = self.others.get(ref.device) if ref.kind in (READING, CHILD) else None
        if one is None:
            return super().visit(ref, where)
        mine = one.ref(ref)
        if mine is not None:
            super().visit(mine, where)
            if mine.kind == CHILD and not is_open(ref.child_type):
                self.children.setdefault(child_key(mine.device, mine.child_type, mine.name), set()).add(self.walk.part)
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
            return self.match.written(key(mine))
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
            written = ScriptNames(source, self.walk, self.known.is_device, self.room.runs.called(script.id)).rewritten()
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
