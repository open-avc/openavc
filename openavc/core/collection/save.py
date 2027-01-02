"""Saving a collection: everything the picked controls, pages, macros or
scripts need, found by following what each names to the end of the chain.

It never refuses. What cannot come along is left out and said
(``Saved.left_out``), and what might be wanted but is not needed is offered
(``Saved.offers``).

What comes along by itself:

- each macro, variable, image and theme that is named, and each function of a script
  that is called, with the part of the script it needs
  (``core/collection/script.part_of``);
- a dialog, a sidebar or a sub-page that is opened, since it is part of what
  the control does. A link to an ordinary page is offered;
- what works by itself on what is here (``core/collection/starts``). A
  schedule, or another trigger that has nothing to do with it, is offered. A
  macro picked by name brings its triggers.

What stays behind: plugin and custom HTML controls, private values
(``core/collection/private``), and the project's own theme, master elements and CSS.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.core.collection.check import DRAWN_ELSEWHERE, problem_in
from openavc.core.collection.children import can_be_one, children_of
from openavc.core.collection.every import note_every
from openavc.core.collection.file import (
    Children, Collection, CollectionScript, CommandInfo, DeviceRole, GroupRole, OutsideRole, SettingInfo, write_file,
)
from openavc.core.collection.images import image_problem, pack
from openavc.core.collection.page import lifted, with_contents, without
from openavc.core.collection.private import take_private_out
from openavc.core.collection.choice import Check
from openavc.core.collection.names import (
    CHILD, COMMAND, CONTROL, DEVICE, EVENT, FOREIGN, GROUP, IMAGE, MACRO, PAGE, PICK, READ, READING, SCRIPT, SEND,
    THEME, VARIABLE, WRITE, Ref, in_words,
)
from openavc.core.collection.room import Room
from openavc.core.collection.script import ScriptNames, to_check
from openavc.core.collection.script_part import part_of
from openavc.core.collection.there import Setting
from openavc.core.collection.themes import comes_with_openavc, theme_problem
from openavc.core.collection.told import Said, Shown, Told, as_text, is_written
from openavc.core.collection.starts import Here, Logic, Start, logic_in, what_starts
from openavc.core.macro_validation import BUILTIN_STEP_ACTIONS, STEP_FIELDS
from openavc.core.not_connected import closed_name
from openavc.core.project_loader import MacroConfig, MacroStep, PageBackground, UIElement, UIPage, VariableConfig
from openavc.core.state_store import is_flat_primitive
from openavc.core.ui_events import DISPATCHED_ACTIONS

_ACTIONS = BUILTIN_STEP_ACTIONS | DISPATCHED_ACTIONS

#: What any macro step may hold, beside its own action's fields.
_EVERY_STEP = MacroStep.model_fields.keys() - {f.name for fields in STEP_FIELDS.values() for f in fields}


class Picked(NamedTuple):
    """What the programmer chose to save. ``also`` are offers they took, each
    as :class:`Offer` names it."""

    page: str = ""
    controls: tuple[str, ...] | None = None
    macros: tuple[str, ...] = ()
    scripts: tuple[str, ...] = ()
    also: tuple[tuple[str, str], ...] = ()


class LeftOut(NamedTuple):
    """Something that could not come, and what to do. ``where`` is the control
    or macro it was on."""

    where: str
    why: str


class Offer(NamedTuple):
    """Something that could come too: its kind and id, its name, and why."""

    kind: str
    id: str
    name: str
    why: str


@dataclass
class Saved:
    collection: Collection
    left_out: list[LeftOut]
    offers: list[Offer]
    #: What its scripts keep as written in every project.
    to_check: list[Check]
    #: What each thing that came along is used by, by (kind, id).
    used_by: dict[tuple[str, str], list[str]]
    #: What is another way than when it was opened to be changed, and what that does.
    news: list[LeftOut] = field(default_factory=list)


def save(room: Room, picked: Picked, name: str) -> Saved:
    """The collection, with what stayed behind and what else could come.
    A ``ValueError`` when nothing that was picked can be in one."""
    follower = _Follower(room)
    follower.start(picked)
    follower.follow()
    return follower.saved(name.strip())


@dataclass
class _Follower:
    """One save. Everything it takes is copied, so the project is never changed."""

    room: Room
    controls: UIPage | None = None
    pages: dict[str, UIPage] = field(default_factory=dict)
    macros: dict[str, dict[str, Any]] = field(default_factory=dict)
    variables: dict[str, dict[str, Any]] = field(default_factory=dict)
    functions: dict[str, set[str]] = field(default_factory=dict)
    images: dict[str, str] = field(default_factory=dict)
    themes: dict[str, dict[str, Any]] = field(default_factory=dict)
    devices: dict[str, DeviceRole] = field(default_factory=dict)
    groups: dict[str, GroupRole] = field(default_factory=dict)
    used_by: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    left_out: list[LeftOut] = field(default_factory=list)
    to_check: list[Check] = field(default_factory=list)
    offers: dict[tuple[str, str], Offer] = field(default_factory=dict)
    here: Here = field(default_factory=Here)
    _drawing: bool = False

    def __post_init__(self) -> None:
        self.project = self.room.project
        self.references = self.room.walk(self.visit, self.tell, self.shown)
        self.references.is_child = lambda child: can_be_one(self.room, child)

    # --- What was picked ---

    def start(self, picked: Picked) -> None:
        also: dict[str, list[str]] = {kind: [] for kind in (CONTROL, PAGE, MACRO, SCRIPT)}
        for kind, id_ in picked.also:
            also[kind].append(id_)
        self._start_on_page(picked, also[CONTROL])
        for id_ in also[PAGE]:
            self._page(Ref(PAGE, id_), "", wanted=True)
        for id_ in (*picked.macros, *also[MACRO]):
            self._macro_with_triggers(id_)
        for id_ in picked.scripts:
            self._whole_script(id_)
        for id_ in also[SCRIPT]:
            self._functions(*_function(id_), "")

    def _start_on_page(self, picked: Picked, also: list[str]) -> None:
        page = next((p for p in self.project.ui.pages if p.id == picked.page), None)
        if page is None:
            return
        if picked.controls is None:
            self._take_page(page, page.name)
            return
        self.controls = self._usable(lifted(page, with_contents(page, {*picked.controls, *also})))
        self._walk_page(self.controls)

    def _macro_with_triggers(self, id_: str) -> None:
        self._macro(Ref(MACRO, id_), "")
        for trigger in next((m.triggers for m in self.project.macros if m.id == id_), ()):
            self._take_trigger(id_, trigger.id)

    def _whole_script(self, script: str) -> None:
        functions = self.room.functions(script)
        if functions:
            self._functions(script, functions, "")
        else:
            self.left_out.append(LeftOut(f"{script}.py", "It has no function in it that can be read."))

    def _take_page(self, page: UIPage, where: str) -> None:
        if page.id in self.pages:
            return
        if page.render_mode == "custom":
            self.left_out.append(LeftOut(where, "This page is custom HTML, which a collection cannot hold."))
            return
        self.pages[page.id] = self._usable(page.model_copy(deep=True))
        self.here.pages.add(page.id)
        self._walk_page(self.pages[page.id])

    def _usable(self, page: UIPage) -> UIPage:
        """The page without the controls something else draws, and without what
        only custom HTML reads: its file, and the devices it may reach."""
        page.custom_file, page.custom_config, page.grant = None, {}, None
        self.here.controls |= {e.id for e in page.elements}
        dropped = {e.id: DRAWN_ELSEWHERE[e.type] for e in page.elements if e.type in DRAWN_ELSEWHERE}
        for element in page.elements:
            if element.id in dropped:
                self.left_out.append(LeftOut(_name(element), f"This control stays behind: {dropped[element.id]}."))
            element.grant = None
            if element.css_class and element.id not in dropped:
                element.css_class = None
                self.left_out.append(LeftOut(_name(element), "Its look from the project's own CSS stays behind."))
        return without(page, set(dropped))

    def _walk_page(self, page: UIPage) -> None:
        """Follow each control, and keep it as the walk leaves it."""
        data = page.model_dump(mode="json")
        for element in data["elements"]:
            self._tidy(element.get("bindings"), in_words(element))
            self._keep_private(element, in_words(element))
        self._keep_private(data, page.name)
        self._drawing = True
        self.references.page(data)
        self._drawing = False
        page.elements = [UIElement.model_validate(element) for element in data["elements"]]
        if page.background is not None:
            page.background = PageBackground.model_validate(data["background"])
        if page.theme_id not in self.themes and not comes_with_openavc(page.theme_id):
            page.theme_id = ""  # said of it already

    def _keep_private(self, node: Any, where: str) -> None:
        self.left_out += [LeftOut(where, why) for why in take_private_out(self.room, node)]

    def _tidy(self, node: Any, where: str) -> None:
        """What an action holds that cannot travel, taken out."""
        if isinstance(node, list):
            node[:] = [entry for entry in node if self._can_run(entry, where)]
        if isinstance(node, dict):
            self._tidy_action(node, where)
        for inner in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
            self._tidy(inner, where)

    def _can_run(self, entry: Any, where: str) -> bool:
        action = entry.get("action") if isinstance(entry, dict) else None
        if not action or action in _ACTIONS:
            return True
        self.left_out.append(LeftOut(where, f"The action {action} belongs to a plugin and stays behind."))
        return False

    def _tidy_action(self, node: dict[str, Any], where: str) -> None:
        if node.get("action") and node.get("panel_names"):
            self.left_out.append(LeftOut(where, f"It moves only these panels: {', '.join(node['panel_names'])}. Check them after adding."))

    # --- What each name brings ---

    def visit(self, ref: Ref, where: str) -> str:
        """Keep every name as it is, and take what it names."""
        if ref.kind == VARIABLE:
            self._note_variable(ref, where)
        taker = _TAKERS.get(ref.kind)
        if taker is not None:
            taker(self, ref, where)
        return ref.name

    def _note_variable(self, ref: Ref, where: str) -> None:
        if ref.use == WRITE:
            self.here.changes.add(ref.name)
        elif ref.use == READ and self._drawing:
            self.here.shows.setdefault(ref.name, where)

    def _use(self, kind: str, id_: str, where: str) -> None:
        uses = self.used_by.setdefault((kind, id_), [])
        if where and where not in uses:
            uses.append(where)

    def _device(self, ref: Ref, where: str) -> None:
        self._use(DEVICE, ref.name, where)
        self._role(ref.name)

    def _role(self, device: str) -> DeviceRole:
        if device not in self.devices:
            config = self.room.devices.get(device)
            driver = config.driver if config else ""
            self.devices[device] = DeviceRole(
                name=config.name if config else closed_name(device), driver=driver,
                driver_name=str(self.room.info(device).get("name") or driver),
                category=str(self.room.info(device).get("category") or ""),
            )
        return self.devices[device]

    def _reading(self, ref: Ref, where: str) -> None:
        role, there = self._role(ref.device), self.room.there(ref.device).readings.get(ref.name)
        _add(role.readings, ref.name)
        if there is not None:
            role.reading_info.setdefault(ref.name, _info(there))
        if child_type := self.room.shape(ref.device).child_readings.get(ref.name):
            role.child_readings[ref.name] = child_type

    def _group_command(self, ref: Ref, where: str) -> None:
        _add(self._group_role(ref.device).commands, ref.name)

    def tell(self, told: Told, where: str) -> Said:
        """Keep a command as it is, with what its driver says of it."""
        role, there = self._role(told.device), self.room.there(told.device)
        _add(role.commands, told.command)
        takes = there.shape.child_params.get(told.command)
        if takes:
            role.child_params[told.command] = dict(takes)
        if told.command in there.defined:
            command = there.command(told.command)
            info = role.command_info.setdefault(told.command, CommandInfo(label=command.label, sets=_flat(command.sets)))
            for reading in info.sets.keys() & there.readings.keys():
                role.reading_info.setdefault(reading, _info(there.readings[reading]))
            for name in told.params.keys() & command.settings.keys():
                held = info.settings.setdefault(name, _info(command.settings[name]))
                _keep_labels(held, command.settings[name], (told.params[name], *told.rows.get(name, ())))
        return Said.same(told)

    def shown(self, shown: Shown, where: str) -> Any:
        reading = self.room.there(shown.device).readings.get(shown.reading)
        if reading is not None:
            held = self._role(shown.device).reading_info.setdefault(shown.reading, _info(reading))
            _keep_labels(held, reading, (shown.value,))
        return shown.value

    def _group(self, ref: Ref, where: str) -> None:
        self._use(GROUP, ref.name, where)
        self._group_role(ref.name)

    def _group_role(self, group: str) -> GroupRole:
        found = next((g for g in self.project.device_groups if g.id == group), None)
        return self.groups.setdefault(group, GroupRole(name=found.name if found else group))

    def _child(self, ref: Ref, where: str) -> None:
        self._use(CHILD, f"{ref.device}:{ref.child_type}:{ref.name}", where)
        definition = self.room.shape(ref.device).child_types.get(ref.child_type) or {}
        children = self._role(ref.device).children.setdefault(
            ref.child_type, Children(id_format=dict(definition.get("id_format") or {})),
        )
        if ref.name not in children.used:
            children.used[ref.name] = children_of(self.room, ref.device, ref.child_type).get(ref.name, "")
            children.picked += [ref.name] if ref.use == PICK else []
        elif ref.use != PICK and ref.name in children.picked:
            children.picked.remove(ref.name)

    def _variable(self, ref: Ref, where: str) -> None:
        self._use(VARIABLE, ref.name, where)
        found = next((v for v in self.project.variables if v.id == ref.name), None)
        if found is None or ref.name in self.variables:
            return
        self.variables[ref.name] = found.model_dump(mode="json")
        self._keep_private(self.variables[ref.name], found.label or found.id)
        self._quietly(self.references.variable, self.variables[ref.name])

    def _macro(self, ref: Ref, where: str) -> None:
        self._use(MACRO, ref.name, where)
        found = next((m for m in self.project.macros if m.id == ref.name), None)
        if found is None and where:
            self.left_out.append(LeftOut(where, f"It uses the macro {ref.name}, which is not in this project."))
        if found is None or ref.name in self.macros:
            return
        macro = {**found.model_dump(mode="json"), "triggers": []}
        self.macros[ref.name] = macro
        self.here.macros.add(ref.name)
        _keep_known_fields(macro["steps"])
        self._tidy(macro["steps"], found.name)
        self._keep_private(macro["steps"], found.name)
        self._quietly(self.references.macro, macro)

    def _quietly(self, walk: Callable[[dict[str, Any]], None], node: dict[str, Any]) -> None:
        """Follow something that is not drawn: what it reads is not shown."""
        drawing, self._drawing = self._drawing, False
        walk(node)
        self._drawing = drawing

    def _page(self, ref: Ref, where: str, wanted: bool = False) -> None:
        page = next((p for p in self.project.ui.pages if p.id == ref.name and p.id not in self.pages), None)
        if page is None:
            return
        self._use(PAGE, ref.name, where)
        if wanted or page.page_type != "page":
            self._take_page(page, page.name)
        else:
            self._offer(PAGE, page.id, page.name, f"{where} goes to it.")

    def _offer(self, kind: str, id_: str, name: str, why: str) -> None:
        self.offers.setdefault((kind, id_), Offer(kind, id_, name, why))

    def _image(self, ref: Ref, where: str) -> None:
        self._use(IMAGE, ref.name, where)
        if ref.name in self.images:
            return
        data = self.room.files.image(ref.name)
        problem = image_problem(ref.name, data) if data is not None else "it is not in this project's Assets"
        if problem or data is None:
            self.left_out.append(LeftOut(where, f"The image {ref.name} stays behind: {problem}."))
            return
        self.images[ref.name] = pack(data)

    def _theme(self, ref: Ref, where: str) -> None:
        """A page's own theme, with the images in it."""
        self._use(THEME, ref.name, where)
        if ref.name in self.themes or comes_with_openavc(ref.name):
            return
        theme = self.room.files.themes().get(ref.name)
        problem = theme_problem(ref.name, theme) if theme is not None else "It is not in this project."
        if problem or theme is None:
            self.left_out.append(LeftOut(where, f"Its theme {ref.name} stays behind, and it is drawn in the project's. {problem}"))
            return
        self.themes[ref.name] = deepcopy(theme)
        self.references.theme(self.themes[ref.name])

    def _event(self, ref: Ref, where: str) -> None:
        if ref.use == SEND:
            self.here.sends.add(f"custom.{ref.name}")

    def _foreign(self, ref: Ref, where: str) -> None:
        self.left_out.append(LeftOut(where, _FROM_ELSEWHERE[ref.device].format(key=ref.name)))

    # --- Scripts ---

    def _script(self, ref: Ref, where: str) -> None:
        function = ref.child_type
        if function in self.room.functions(ref.name):
            self._functions(ref.name, [function], where)
        else:
            self.left_out.append(LeftOut(where, f"The function {function} in {ref.name}.py could not be read."))

    def _functions(self, script: str, names: Iterable[str], where: str) -> None:
        """Take some of a script's functions, and follow the part they need."""
        self._use(SCRIPT, script, where)
        taken = self.functions.setdefault(script, set())
        if set(names) <= taken:
            return
        taken |= set(names)
        part = part_of(self.room.source(script), taken)
        self._quietly(lambda _node: self._names(script, part), {})

    def _names(self, script: str, source: str) -> ScriptNames:
        names = ScriptNames(source, self.references, self.room.is_device, self.room.runs.called(script))
        names.rewritten()
        return names

    # --- What works by itself on what is here ---

    def follow(self) -> None:
        """Take what belongs with what is here, until nothing more does, and
        offer the rest of what sets a value shown here. What hears several
        controls by one pattern is said: with it, two adds would hear each other."""
        logic = logic_in(self.room)
        while (found := self._next(logic)) is not None:
            self._take(*found)
        for piece in logic:
            self._offer_rest(piece)
            for pattern in self.here.heard_by_pattern(piece):
                self.left_out.append(LeftOut(piece.name, (
                    f"It starts on {pattern}, which covers controls that are saved here. "
                    "To save it with them, start it on each control by name."
                )))

    def _next(self, logic: list[Logic]) -> tuple[Logic, Start] | None:
        return next((
            (piece, start) for piece in logic for start in piece.starts
            if not self._has(piece, start) and self.here.wants(piece, start)
        ), None)

    def _has(self, piece: Logic, start: Start | None = None) -> bool:
        """Whether a macro or a function came along, and by this start of it."""
        if piece.kind == SCRIPT:
            script, (function,) = _function(piece.id)
            return function in self.functions.get(script, ())
        macro = self.macros.get(piece.id)
        return macro is not None and (start is None or any(t["id"] == start.id for t in macro["triggers"]))

    def _take(self, piece: Logic, start: Start) -> None:
        if piece.kind == SCRIPT:
            self._functions(*_function(piece.id), "")
        else:
            self._macro(Ref(MACRO, piece.id), "")
            self._take_trigger(piece.id, start.id)

    def _take_trigger(self, macro_id: str, trigger_id: str) -> None:
        macro = next(m for m in self.project.macros if m.id == macro_id)
        copied = next(t for t in macro.triggers if t.id == trigger_id).model_dump(mode="json")
        self._quietly(lambda node: self.references.trigger(node, macro.name), copied)
        self.macros[macro_id]["triggers"].append(copied)

    def _offer_rest(self, piece: Logic) -> None:
        if self._has(piece):
            left = [start for start in piece.starts if not self._has(piece, start)]
            if left:
                self._offer(piece.kind, piece.id, piece.name, f"It comes without its {what_starts(left)}.")
            return
        variable = self.here.shown_by(piece)
        if variable is not None:
            label = self.variables.get(variable, {}).get("label") or variable
            self._offer(piece.kind, piece.id, piece.name, f"It sets {label}, which {self.here.shows[variable]} shows.")

    # --- The collection ---

    def _offer_controls(self) -> None:
        elsewhere = {e.id: _name(e) for page in self.project.ui.pages for e in page.elements}
        for id_ in elsewhere.keys() - self.here.controls:
            if (CONTROL, id_) in self.used_by:
                self._offer(CONTROL, id_, elsewhere[id_], f"{', '.join(self.used_by[CONTROL, id_])} uses it.")

    def saved(self, name: str) -> Saved:
        self._offer_controls()
        collection = Collection(
            name=name, controls=self.controls if self.controls and self.controls.elements else None,
            pages=list(self.pages.values()),
            macros=[MacroConfig.model_validate(m) for m in self.macros.values()],
            variables=[VariableConfig.model_validate(v) for v in self.variables.values()],
            scripts=self._script_parts(), images=self.images, themes=self.themes,
            devices=self.devices, groups=self.groups, outside=self._outside(),
        )
        note_every(collection, self.room)
        problem = problem_in(collection)
        if problem:
            raise ValueError(problem)
        write_file([collection])  # says when it is too large
        offers = [o for (kind, id_), o in self.offers.items() if kind != PAGE or id_ not in self.pages]
        return Saved(collection, list(dict.fromkeys(self.left_out)), offers, self.to_check, self.used_by)

    def _outside(self) -> dict[str, OutsideRole]:
        """What it names on the panel and leaves behind, as a person knows it."""
        names = {(PAGE, page.id): page.name for page in self.project.ui.pages if page.id not in self.pages}
        names |= {(CONTROL, e.id): _name(e) for page in self.project.ui.pages for e in page.elements if e.id not in self.here.controls}
        return {
            f"{kind}:{id_}": OutsideRole(name=names[kind, id_], used_by=uses)
            for (kind, id_), uses in self.used_by.items() if (kind, id_) in names
        }

    def _script_parts(self) -> dict[str, CollectionScript]:
        descriptions = {s.id: s.description for s in self.project.scripts}
        parts = {}
        for script, functions in self.functions.items():
            source = part_of(self.room.source(script), functions)
            names = self._names(script, source)
            self._keep_pinned(f"{script}.py", names)
            self.to_check += to_check(names, script, lambda device: self.devices[device].name if device in self.devices else device)
            parts[script] = CollectionScript(source=source, description=descriptions.get(script, ""))
        return parts

    def _keep_pinned(self, file: str, names: ScriptNames) -> None:
        """The zones a script works out stay the ones it was written for,
        wherever else they are used."""
        for device, child_type in names.pinned:
            role = self.devices.get(device)
            if role is not None and child_type in role.children:
                role.children[child_type].fixed = f"{file} is written for these."


def _function(id_: str) -> tuple[str, list[str]]:
    """A script and its function, from ``<script>:<function>``."""
    script, _, name = id_.partition(":")
    return script, [name]


def _keep_known_fields(steps: list[dict[str, Any]]) -> None:
    """Drop what a step holds that its action does not read: another action's
    leftovers, which can name a device of the project it came from."""
    for step in steps:
        known = _EVERY_STEP | {field_.name for field_ in STEP_FIELDS.get(step["action"], ())}
        for name in step.keys() - known if step["action"] in STEP_FIELDS else ():
            del step[name]
        for inner in ("then_steps", "else_steps"):
            _keep_known_fields(step.get(inner) or [])


def _info(one: Setting) -> SettingInfo:
    return SettingInfo(label=one.label, type=one.type, min=one.low, max=one.high, listed=one.is_listed, names_it=one.names_it)


def _keep_labels(info: SettingInfo, one: Setting, values: Iterable[Any]) -> None:
    """Keep the label of each value that was used, of a setting that lists its own."""
    texts = {as_text(value) for value in values if is_written(value)}
    if one.type != "boolean":
        info.values |= {held.text: held.label for held in one.values if held.text in texts}


def _flat(sets: Mapping[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in sets.items() if is_flat_primitive(value)}


def _add(names: list[str], name: str) -> None:
    if name not in names:
        names.append(name)


def _name(element: UIElement) -> str:
    return in_words({"id": element.id, "label": element.label, "text": element.text})


def _used_control(follower: _Follower, ref: Ref, where: str) -> None:
    follower._use(CONTROL, ref.name, where)


_TAKERS: dict[str, Callable[[_Follower, Ref, str], None]] = {
    DEVICE: _Follower._device, GROUP: _Follower._group, CHILD: _Follower._child,
    READING: _Follower._reading, COMMAND: _Follower._group_command, VARIABLE: _Follower._variable,
    MACRO: _Follower._macro, PAGE: _Follower._page, IMAGE: _Follower._image, SCRIPT: _Follower._script,
    THEME: _Follower._theme, EVENT: _Follower._event, CONTROL: _used_control, FOREIGN: _Follower._foreign,
}

#: What a state key that is not the project's own is said to need.
_FROM_ELSEWHERE = {
    "plugin": "It uses {key}, which comes from a plugin. Set up that plugin where you add this.",
    "isc": "It uses {key}, which comes from another system. Check it after adding.",
}

