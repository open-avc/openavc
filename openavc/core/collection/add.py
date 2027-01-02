"""Putting a collection in a project: every piece under names of its own, every
reference between them following, and each device, zone, group and page it uses
the project's (``core/collection/match``).

Every add stands alone: added twice, for two zones, neither touches the other.
A name is kept when it is free and gets a number when it is not. An event only
one side of which is in the collection keeps its name, since the other side is
in the project. An image or a script the project already has, byte for byte, is
used again.

What it names and does not hold (``core/collection/needs``) ``match`` settles
first. :func:`add` changes the room's project and answers
the files to write with it (:class:`Added`); the caller saves both together
(``apply_project_edit``).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection as Names, Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection.choice import Check, Choice, child_key, child_of, device_key, outside_key, role_of
from openavc.core.collection.elsewhere import elsewhere
from openavc.core.collection.file import Collection
from openavc.core.collection.images import unpack
from openavc.core.collection.match import Match
from openavc.core.collection.needs import controls_in, roles_in, runs_in, shapes, walked
from openavc.core.collection.notes import Notes
from openavc.core.collection.place import Spot, full_in, place
from openavc.core.collection.names import (
    CANCEL_GROUP, CHILD, CONTROL, DEVICE, EVENT, GROUP, IMAGE, MACRO, PAGE, READING, SCRIPT, SEND, THEME, VARIABLE,
    Ref, script_calls,
)
from openavc.core.collection.refs import References
from openavc.core.collection.room import Room
from openavc.core.collection.script import ScriptNames, to_check, words_in
from openavc.core.collection.script_part import functions_in
from openavc.core.collection.themes import comes_with_openavc, is_same_look, numbered_ids
from openavc.core.collection.titles import page_title, retitle
from openavc.core.collection.told import Said, Shown, Told
from openavc.core.not_connected import open_name
from openavc.core.project_loader import MacroConfig, MadeFor, ScriptConfig, UIPage, VariableConfig


@dataclass
class Added:
    """What came in, by its name in the project, and what is not connected."""

    pages: list[str] = field(default_factory=list)
    #: Its controls had no place on the page they were for, and are on one of their own.
    is_apart: bool = False
    #: The ways round, landscape and portrait, in which that page had no place left for them.
    no_room: list[str] = field(default_factory=list)
    controls: list[str] = field(default_factory=list)
    macros: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)
    #: The files to write: a script's name with its source, an image's with its bytes, a theme by its id.
    scripts: dict[str, str] = field(default_factory=dict)
    images: dict[str, bytes] = field(default_factory=dict)
    themes: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: What each thing it uses was connected to, by its choice's key, empty
    #: for one that waits: the answers that make this very add again.
    connected: dict[str, str] = field(default_factory=dict)
    waiting: list[Choice] = field(default_factory=list)
    #: The zones and channels kept as they were saved, by the choice's key, for a person to check.
    unsure: dict[str, Check] = field(default_factory=dict)
    #: What a person has to look at that the project does not show by itself (``core/collection/notes``).
    to_check: list[Check] = field(default_factory=list)
    #: The devices that are not what it was saved with, each with what that was.
    made_for: dict[str, MadeFor] = field(default_factory=dict)
    #: The same, by the name written in its place, with what it has to be able to do.
    wanted: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Each of its own names, by kind, with the one it was given.
    names: dict[tuple[str, str], str] = field(default_factory=dict)
    #: Each call of the project's own that was given the script it reaches: the control, the function and the script.
    calls: list[list[str]] = field(default_factory=list)


class NoPage(ValueError):
    """Controls with no page to go on."""


def add(room: Room, collection: Collection, match: Match, spot: Spot | None = None) -> Added:
    """Put the collection in the room's project. :class:`NoPage` when its
    controls have no page to go on, with nothing changed."""
    spot = spot or Spot("")
    page = next((p for p in room.project.ui.pages if p.id == spot.page), None)
    if collection.controls is not None and page is None:
        raise NoPage("Choose the page to put these controls on.")
    adder = _Adder(room, collection, match)
    adder.scripts()
    content = walked(collection, adder.walk)
    adder.logic(content)
    adder.whole_pages(content)
    if page is not None and content["controls"]:
        adder.controls(page, content["controls"], spot)
    adder.added.waiting, adder.added.unsure, adder.added.wanted = match.waiting, match.unsure, adder.wanted()
    adder.added.made_for = match.made_for(collection.devices)
    adder.added.to_check = adder.notes.named(adder.named)
    adder.added.connected = {key: choice.chosen for key, choice in match.choices.items() if not choice.listed}
    adder.added.names = adder.new
    return adder.added


def add_apart(room: Room, collection: Collection, match: Match, names: Mapping[tuple[str, str], str] | None = None) -> Added:
    """Put it in with nothing of it shared with the project, its controls on a
    page of their own, the last of ``Added.pages``. ``names`` is the name to
    give each thing where that is free, by its kind and the name it has."""
    adder = _Adder(room, collection, match, names, is_shared=False)
    adder.scripts()
    content = walked(collection, adder.walk)
    adder.logic(content)
    adder.whole_pages(content)
    if content["controls"] or not content["pages"]:
        adder.own_page(OWN_PAGE, adder.drawn(content["controls"]) if content["controls"] else UIPage(id=OWN_PAGE, name=""))
    adder.added.names = adder.new
    return adder.added


def _ids(held: Iterable[Any]) -> set[str]:
    return {item.id for item in held}


def first_free(name: str, taken: Names[str], between: str = "_") -> str:
    """The name, or the first one numbered after it that nothing has."""
    return next(candidate for candidate in _numbered(name, between) if candidate not in taken)


def _numbered(name: str, between: str = "_") -> Iterator[str]:
    yield name
    number = 2
    while True:
        yield f"{name}{between}{number}"
        number += 1


def _numbered_file(name: str) -> Iterator[str]:
    """The same for a file's name, the number before its ending."""
    stem, dot, suffix = name.rpartition(".")
    return (f"{numbered}{dot}{suffix}" for numbered in _numbered(stem))


@dataclass
class _Names:
    """Every name in a piece of content, by kind, and which events it sends and hears."""

    used: dict[str, set[str]] = field(default_factory=lambda: {k: set() for k in _KINDS})
    sends: set[str] = field(default_factory=set)
    hears: set[str] = field(default_factory=set)

    def visit(self, ref: Ref, where: str) -> str:
        if ref.kind in self.used:
            self.used[ref.kind].add(ref.name)
        if ref.kind == EVENT:
            (self.sends if ref.use == SEND else self.hears).add(ref.name)
        return ref.name

    @classmethod
    def of(cls, collection: Collection) -> _Names:
        names = cls()
        walked(collection, References(names.visit, shapes(collection)))
        for script in collection.scripts.values():
            ScriptNames(script.source, References(names.visit), collection.devices.__contains__, str).rewritten()
        for theme in collection.themes.values():
            References(names.visit).theme(deepcopy(theme))
        return names

    @classmethod
    def in_project(cls, room: Room) -> _Names:
        names, project = cls(), room.project
        walk = References(names.visit)
        for page in project.ui.pages:
            walk.page(page.model_dump(mode="json"))
        for other in elsewhere(room):
            names.used[PAGE] |= other.pages
            names._may_be(other.words)
            other.read(walk)
        for macro in project.macros:
            walk.macro(macro.model_dump(mode="json"))
        for variable in project.variables:
            walk.variable(variable.model_dump(mode="json"))
        for script in project.scripts:
            room.read_script(script.id, walk)
            names._may_be(words_in(room.source(script.id)))
        return names

    def _may_be(self, words: Names[str]) -> None:
        """Words that may each be the name of something."""
        for kind in (PAGE, CONTROL, MACRO, VARIABLE):
            self.used[kind].update(words)


_KINDS = (DEVICE, GROUP, MACRO, VARIABLE, PAGE, CONTROL, SCRIPT, IMAGE, THEME, EVENT, CANCEL_GROUP)


class _Adder:
    """One add. ``new`` holds each of the collection's own names that changed,
    ``names`` the name to give one where it is free. ``is_shared`` uses a
    script the project already has again."""

    def __init__(
        self, room: Room, collection: Collection, match: Match, names: Mapping[tuple[str, str], str] | None = None,
        *, is_shared: bool = True,
    ) -> None:
        self.room, self.project, self.collection, self.match = room, room.project, collection, match
        self.names, self.is_shared = names or {}, is_shared
        self.added = Added()
        self.walk = References(
            self.visit, shapes(collection), self._in_call, tell=self.tell, shown=self.shown, child_form=match.child_form,
            is_child=lambda child: child.name in collection.devices[child.device].children[child.child_type].used,
        )
        self.notes = Notes(match, collection.devices, self.walk)
        self.new: dict[tuple[str, str], str] = {}
        self._left_open = False
        self._on: set[str] = set()  # the devices the script being read uses
        self._rename()

    # --- Names ---

    def _rename(self) -> None:
        """A name for each of the collection's own that the project does not use
        for something else, in what it holds or in what that names. One it
        names and does not hold gets such a name too, so it stays the nothing
        it was: never the project's own macro of that name."""
        there, here, held = _Names.in_project(self.room), _Names.of(self.collection), self.collection
        for kind, ids in (
            (CONTROL, controls_in(held)), (PAGE, _ids(held.pages)), (MACRO, here.used[MACRO] | _ids(held.macros)),
            (VARIABLE, here.used[VARIABLE] | _ids(held.variables)),
            (SCRIPT, here.used[SCRIPT] - held.scripts.keys()),
            (CANCEL_GROUP, here.used[CANCEL_GROUP]), (EVENT, here.sends & here.hears),
        ):
            self._give(kind, ids, self._held(kind) | there.used[kind])
        self._images()
        for name in here.used[IMAGE] - held.images.keys():
            self.new[IMAGE, name] = next(n for n in _numbered_file(name) if self._no_image(n))
        self._themes(there.used[THEME])
        for name in here.used[THEME] - held.themes.keys():
            self.new[THEME, name] = name if comes_with_openavc(name) else ""

    def _held(self, kind: str) -> set[str]:
        """The ids of the project's own of one kind."""
        ui = self.project.ui
        held = {
            CONTROL: (*(e for page in ui.pages for e in page.elements), *ui.master_elements), PAGE: ui.pages,
            MACRO: self.project.macros, VARIABLE: self.project.variables,
            SCRIPT: self.project.scripts, DEVICE: self.project.devices, GROUP: self.project.device_groups,
        }
        return _ids(held.get(kind, ())) | (self.collection.scripts.keys() if kind == SCRIPT else set())

    def _give(self, kind: str, names: Names[str], taken: set[str]) -> None:
        taken = set(taken)
        for name in self._in_order(kind, sorted(names)):
            self.new[kind, name] = first_free(self._name_for(kind, name), taken)
            taken.add(self.new[kind, name])

    def _name_for(self, kind: str, name: str) -> str:
        return self.names.get((kind, name), name)

    def _in_order(self, kind: str, names: Iterable[str]) -> list[str]:
        """Those that are to have a certain name before those that take what is left."""
        return sorted(names, key=lambda name: (kind, name) not in self.names)

    def _images(self) -> None:
        for name, text in self.collection.images.items():
            data = unpack(name, text)
            free = next(
                n for n in _numbered_file(self._name_for(IMAGE, name)) if self._no_image(n) or self.room.files.image(n) == data
            )
            self.new[IMAGE, name] = free
            if self._no_image(free):
                self.added.images[free] = data

    def _themes(self, named: set[str]) -> None:
        """Each theme under its own id, or the project's own when that draws
        the same. ``named`` are the ids the project uses, for one it has not too."""
        held = self.room.files.themes()
        taken, called = {id_.casefold() for id_ in held} | named, {str(theme.get("name")) for theme in held.values()}
        for id_ in self._in_order(THEME, self.collection.themes):
            theme = deepcopy(self.collection.themes[id_])
            self.walk.theme(theme)
            shared = self._drawing_as(theme)
            free = numbered_ids(self._name_for(THEME, id_))
            name = next(n for n in free if n in shared or n not in taken and not comes_with_openavc(n))
            self.new[THEME, id_] = name
            if name not in shared:
                theme |= {"id": name, "name": first_free(theme["name"], called, " ") if self.is_shared else theme["name"]}
                self.added.themes[name] = theme
                taken, called = taken | {name}, called | {theme["name"]}

    def _drawing_as(self, theme: dict[str, Any]) -> set[str]:
        """The project's own themes that draw the same, which one stands for."""
        held = self.room.files.themes().items() if self.is_shared else ()
        return {name for name, own in held if is_same_look(own, theme)}

    def _no_image(self, name: str) -> bool:
        return self.room.files.image(name) is None and not self.room.files.in_the_way(name)

    def visit(self, ref: Ref, where: str) -> str:
        """The name to write in place of one of the collection's."""
        if ref.kind == READING:
            self.notes.reads(ref.device, ref.name, where)
            return self.match.reading(ref)
        own = self.new.get((ref.kind, ref.name))
        if own is not None:
            return own
        key = CHOSEN.get(ref.kind)
        if key is None:
            return ref.name
        if ref.kind == DEVICE:
            self._on.add(ref.name)
        return self.match.written(key(ref)) or self._unconnected(ref)

    def tell(self, told: Told, where: str) -> Said | None:
        said = self.match.tell(told)
        self.notes.told(told, said, where)
        return said

    def shown(self, shown: Shown, where: str) -> Any:
        new = self.match.shown(shown)
        self.notes.shown(shown, new, where)
        return new

    def _in_call(self, call: Mapping[str, Any], references: References) -> Mapping[str, Ref]:
        found = roles_in(self.collection)(call, references)
        self.notes.script(str(call.get("script")), [ref.name for ref in found.values() if ref.kind == DEVICE])
        return found

    def named(self, kind: str, id_: str) -> str:
        """What one of the collection's own is in the project."""
        return self.new.get((kind, id_), id_)

    def _unconnected(self, ref: Ref) -> str:
        """What stands for something not connected. A child entity keeps its own
        name where its device is not connected either, to be known by then, and
        where the device has nothing in its place."""
        self._left_open = True
        is_asked = ref.kind != CHILD or child_key(ref.device, ref.child_type, ref.name) in self.match.choices
        return open_name(ref.name) if is_asked else ref.name

    def wanted(self) -> dict[str, dict[str, Any]]:
        """What is not connected, for connecting it later (``core/collection/connect``)."""
        held: dict[str, dict[str, Any]] = {}
        for choice in [one for one in self.match.waiting if not self._is_read_again(one)]:
            key, role = self._wanted(choice)
            held[key] = {"name": choice.called, **({"role": role.model_dump(mode="json", exclude_defaults=True)} if role else {})}
        return held

    def _wanted(self, choice: Choice) -> tuple[str, Any]:
        """The key one waits under in the project, and what the collection kept of it."""
        kind, _, name = choice.key.partition(":")
        if kind == CHILD:
            role, child_type, used = child_of(choice.key)
            there = self.match.child_type(role, child_type)
            return child_key(self.match.chosen(device_key(role)), there, open_name(used)), None
        if kind == DEVICE:
            role = role_of(choice.key)
            return device_key(open_name(role)), self.collection.devices.get(role)
        held = self.collection.groups.get(name) if kind == GROUP else self.collection.outside.get(choice.key)
        return outside_key(kind, open_name(name)), held

    def _is_read_again(self, choice: Choice) -> bool:
        """Whether it is a child entity of another make of device, which is
        known by that device (``Added.made_for``) and needs no word of its own."""
        return choice.key.startswith(f"{CHILD}:") and role_of(choice.key) in self.match.stand_ins

    # --- Pieces ---

    def scripts(self) -> None:
        """Each script with the project's names in it, under its own name, or the
        project's own when that is the same script. One with something in it to
        connect later is never shared, since connecting changes it."""
        held: dict[str, str | None] = {s.id: self.room.files.script(s.id) for s in self.project.scripts}
        runs = runs_in(self.collection)
        for id_ in self._in_order(SCRIPT, self.collection.scripts):
            script = self.collection.scripts[id_]
            self._left_open, self._on, self.walk.at = not self.is_shared, set(), (SCRIPT, id_)
            names = ScriptNames(script.source, self.walk, self.collection.devices.__contains__, runs.called(id_))
            source = names.rewritten()
            shared = set() if self._left_open else {name for name, there in held.items() if there == source}
            free = _numbered(self._name_for(SCRIPT, id_))
            name = next(n for n in free if n in shared or n not in held and self._is_free(n, source))
            self.new[SCRIPT, id_] = name
            self.notes.add(*to_check(names, id_, self._called))
            self.notes.script(id_, self._on)
            if name not in held:
                held[name] = self.added.scripts[f"{name}.py"] = source
                self.project.scripts.append(ScriptConfig(id=name, file=f"{name}.py", description=script.description))
        self._name_scripts()

    def _called(self, role: str) -> str:
        """The name of the project's device in the place of one the collection uses."""
        device = self.room.devices.get(self.match.chosen(device_key(role)))
        return device.name if device else self.collection.devices[role].name

    def _name_scripts(self) -> None:
        """Each call of the project's own that names no script, given the one it
        reaches, where a script that came in has a function of the same name:
        with two to choose from it would reach neither."""
        came = {function for source in self.added.scripts.values() for function in functions_in(source)}
        for control, call in script_calls(self.project.ui):
            function = str(call.get("function"))
            reached = self._reached(function) if function in came and not call.get("script") else ""
            if reached:
                call["script"] = reached
                self.added.calls.append([control, function, reached])

    def _reached(self, function: str) -> str:
        """The one script of the project's own with a function, empty when several have it."""
        own = [s for s in self.room.scripts if f"{s}.py" not in self.added.scripts and function in self.room.functions(s)]
        return own[0] if len(own) == 1 else ""

    def _is_free(self, name: str, source: str) -> bool:
        """Whether a script can have this name: no other file is in its place,
        nor one another script of the project runs from."""
        file = f"{name}.py"
        run = {script.file.casefold() for script in self.project.scripts}
        return file.casefold() not in run and self.room.files.beside(file) in (None, source)

    def logic(self, content: dict[str, Any]) -> None:
        names = {macro.name for macro in self.project.macros}
        triggers = {trigger.id for macro in self.project.macros for trigger in macro.triggers}
        for macro in content["macros"]:
            macro["id"], macro["name"] = self.new[MACRO, macro["id"]], first_free(macro["name"], names, " ")
            for trigger in macro["triggers"]:
                own = trigger["id"]
                trigger["id"] = self.new[TRIGGER, own] = first_free(self._name_for(TRIGGER, own), triggers)
                triggers.add(trigger["id"])
            names.add(macro["name"])
            self.project.macros.append(MacroConfig.model_validate(macro))
            self.added.macros.append(macro["id"])
        for variable in content["variables"]:
            variable["id"] = self.new[VARIABLE, variable["id"]]
            self.project.variables.append(VariableConfig.model_validate(variable))
            self.added.variables.append(variable["id"])

    def whole_pages(self, content: Mapping[str, Any]) -> None:
        """Each page under its own name. One that is all there is has the
        collection's instead, where its own is taken or says nothing."""
        names, is_all = {page.name for page in self.project.ui.pages}, len(content["pages"]) == 1 and not content["controls"]
        for data in content["pages"]:
            page = self.drawn(data)
            if self.is_shared:
                page.name = page_title(self.room, self.match, self.collection.devices, page.name)
            if is_all and (page.name in names or _SAYS_NOTHING.fullmatch(page.name)):
                page.name = self.collection.name
            page.id, page.name = self.new[PAGE, page.id], self.page_name(page.name)
            self.project.ui.pages.append(page)
            self.added.pages.append(page.id)

    def controls(self, page: UIPage, data: dict[str, Any], spot: Spot) -> None:
        """Put its controls on the page, or on one of their own where it has no
        room and no person said where they go."""
        controls = self.drawn(data)
        self.added.no_room = full_in(page, controls, spot)
        if self.added.no_room and spot.x is None:
            self.added.is_apart = True
            self.own_page(_id_from(self.collection.name), controls)
            return
        page.elements += [element.model_copy(deep=True) for element in controls.elements]
        place(page, controls, spot)

    def own_page(self, id_: str, page: UIPage) -> None:
        """Put in a page that is called what the collection is, with the id where that is free."""
        ui, there = self.project.ui, _Names.in_project(self.room).used[PAGE]
        page.id = first_free(id_, there | _ids(ui.pages))
        page.name = self.page_name(self.collection.name)
        ui.pages.append(page)
        self.added.pages.append(page.id)

    def page_name(self, name: str) -> str:
        """A name for a page that no other has. One that is only here to be changed keeps its own."""
        return first_free(name, {page.name for page in self.project.ui.pages}, " ") if self.is_shared else name

    def drawn(self, data: dict[str, Any]) -> UIPage:
        """A page with its controls under their new names in it and in every arrangement."""
        page = UIPage.model_validate(data)

        def new(id_: str) -> str:
            return self.new.get((CONTROL, id_), id_)

        for element in page.elements:
            element.id, element.parent = new(element.id), new(element.parent) if element.parent else None
        for layout in page.layouts:
            layout.placements = {new(id_): box for id_, box in layout.placements.items()}
            layout.hidden = [new(id_) for id_ in layout.hidden]
        self.added.controls += [element.id for element in page.elements]
        if self.is_shared:
            retitle(self.room, self.match, self.collection.devices, page.elements)
        return page


def _id_from(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:40] or "page"


#: A page that nobody has named.
_SAYS_NOTHING = re.compile(r"Page \d+")

#: Kinds of name nothing else refers to.
TRIGGER = "trigger"
#: The page a collection that is open to be changed is on.
OWN_PAGE = "open_collection"

#: The key an answer names a reference by, for what a collection does not hold.
CHOSEN: dict[str, Callable[[Ref], str]] = {
    DEVICE: lambda ref: device_key(ref.name),
    CHILD: lambda ref: child_key(ref.device, ref.child_type, ref.name),
    GROUP: lambda ref: outside_key(GROUP, ref.name),
    PAGE: lambda ref: outside_key(PAGE, ref.name),
    CONTROL: lambda ref: outside_key(CONTROL, ref.name),
}
