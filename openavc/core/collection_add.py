"""Putting a collection in a project: every piece under names of its own, every
reference between them following, and each device, zone, group and page it uses
the project's (``core/collection_match``).

Every add stands alone: added twice, for two zones, neither touches the other.
A name is kept when it is free and gets a number when it is not. An event only
one side of which is in the collection keeps its name, since the other side is
in the project. An image or a script the project already has, byte for byte, is
used again.

:func:`outside` is what a collection names and does not hold, which
``match`` settles first. :func:`add` changes the room's project and answers
the files to write with it (:class:`Added`); the caller saves both together
(``apply_project_edit``).
"""

from __future__ import annotations

from collections.abc import Callable, Collection as Names, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection_choice import Check, Choice
from openavc.core.collection_elsewhere import elsewhere
from openavc.core.collection_file import Collection
from openavc.core.collection_images import unpack
from openavc.core.collection_fit import Misfits
from openavc.core.collection_match import Match, child_key, device_key, outside_key
from openavc.core.collection_place import Spot, place
from openavc.core.collection_refs import (
    CANCEL_GROUP, CHILD, CONTROL, DEVICE, EVENT, GROUP, IMAGE, MACRO, PAGE, SCRIPT, SEND, VARIABLE,
    Ref, References, Shape, actions_in, open_name,
)
from openavc.core.collection_room import Room
from openavc.core.collection_script import ScriptNames, call_roles, to_check, words_in
from openavc.core.collection_stand_in import SAID
from openavc.core.collection_script_part import functions_in
from openavc.core.project_loader import MacroConfig, ScriptConfig, UIPage, VariableConfig


@dataclass
class Added:
    """What came in, by its name in the project, and what is not connected."""

    pages: list[str] = field(default_factory=list)
    controls: list[str] = field(default_factory=list)
    macros: list[str] = field(default_factory=list)
    variables: list[str] = field(default_factory=list)
    #: The files to write: a script's name with its source, an image's with its bytes.
    scripts: dict[str, str] = field(default_factory=dict)
    images: dict[str, bytes] = field(default_factory=dict)
    #: What each thing it uses was connected to, by its choice's key, empty
    #: for one that waits: the answers that make this very add again.
    connected: dict[str, str] = field(default_factory=dict)
    waiting: list[Choice] = field(default_factory=list)
    #: The zones and channels kept as they were saved, for a person to check.
    unsure: list[Choice] = field(default_factory=list)
    #: What its scripts keep as written, and what does not work on a device
    #: that is another kind, for the same.
    to_check: list[Check] = field(default_factory=list)
    #: The same, by the name written in its place, with what it has to be able to do.
    wanted: dict[str, dict[str, Any]] = field(default_factory=dict)


def outside(collection: Collection) -> list[Ref]:
    """Each page and control the collection names and does not hold, once."""
    names = _Names.of(collection)
    held = {PAGE: {page.id for page in collection.pages}, CONTROL: _controls(collection)}
    return [Ref(kind, name) for kind in (PAGE, CONTROL) for name in sorted(names.used[kind] - held[kind])]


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
    content = adder.content()
    adder.fit.commands((e for page in _pages(content) for e in page["elements"]), content["macros"])
    adder.logic(content)
    adder.whole_pages(content["pages"])
    if page is not None and content["controls"]:
        adder.controls(page, content["controls"], spot)
    adder.added.waiting, adder.added.unsure, adder.added.wanted = match.waiting, match.unsure, adder.wanted()
    adder.added.connected = {key: choice.chosen for key, choice in match.choices.items()}
    return adder.added


def _controls(collection: Collection) -> set[str]:
    return {element.id for page in collection.all_pages() for element in page.elements}


def _ids(held: Iterable[Any]) -> set[str]:
    return {item.id for item in held}


def _free(name: str, taken: Names[str], between: str = "_") -> str:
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
        _walk(collection, References(names.visit, shapes(collection)))
        for script in collection.scripts.values():
            ScriptNames(script.source, References(names.visit), collection.devices.__contains__, "").rewritten()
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


_KINDS = (DEVICE, GROUP, MACRO, VARIABLE, PAGE, CONTROL, SCRIPT, IMAGE, EVENT, CANCEL_GROUP)


def shapes(collection: Collection) -> Callable[[str], Shape]:
    """What each device a collection uses takes, from the collection itself."""
    held = {
        id_: Shape({t: {"id_format": c.id_format} for t, c in role.children.items()}, role.child_params)
        for id_, role in collection.devices.items()
    }
    return lambda device: held.get(device) or Shape()


def _walk(collection: Collection, references: References) -> dict[str, Any]:
    """The collection's pages, macros and variables as plain JSON, each name in
    them given to ``references``."""
    content = {
        "controls": collection.controls.model_dump(mode="json") if collection.controls else None,
        "pages": [page.model_dump(mode="json") for page in collection.pages],
        "macros": [macro.model_dump(mode="json") for macro in collection.macros],
        "variables": [variable.model_dump(mode="json") for variable in collection.variables],
    }
    for page in _pages(content):
        references.page(page)
    for macro in content["macros"]:
        references.macro(macro)
    for variable in content["variables"]:
        references.variable(variable)
    return content


def _pages(content: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The selection, when there is one, and the whole pages."""
    return [page for page in (content["controls"], *content["pages"]) if page]


class _Adder:
    """One add. ``new`` holds each of the collection's own names that changed."""

    def __init__(self, room: Room, collection: Collection, match: Match) -> None:
        self.room, self.project, self.collection, self.match = room, room.project, collection, match
        self.added, self.fit = Added(), Misfits(match, collection.devices)
        self.added.to_check = self.fit.found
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
            (CONTROL, _controls(held)), (PAGE, _ids(held.pages)), (MACRO, here.used[MACRO] | _ids(held.macros)),
            (VARIABLE, here.used[VARIABLE] | _ids(held.variables)),
            (SCRIPT, here.used[SCRIPT] - held.scripts.keys()),
            (CANCEL_GROUP, here.used[CANCEL_GROUP]), (EVENT, here.sends & here.hears),
        ):
            self._give(kind, ids, self._held(kind) | there.used[kind])
        self._images()
        for name in here.used[IMAGE] - held.images.keys():
            self.new[IMAGE, name] = next(n for n in _numbered_file(name) if self._no_image(n))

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
        for name in sorted(names):
            self.new[kind, name] = _free(name, taken)
            taken.add(self.new[kind, name])

    def _images(self) -> None:
        for name, text in self.collection.images.items():
            data = unpack(name, text)
            free = next(n for n in _numbered_file(name) if self._no_image(n) or self.room.files.image(n) == data)
            self.new[IMAGE, name] = free
            if self._no_image(free):
                self.added.images[free] = data

    def _no_image(self, name: str) -> bool:
        return self.room.files.image(name) is None and not self.room.files.in_the_way(name)

    def visit(self, ref: Ref, where: str) -> str:
        """The name to write in place of one of the collection's."""
        if ref.kind in SAID:
            self.fit.reading(ref, where)
            return self.match.said(ref)
        own = self.new.get((ref.kind, ref.name))
        if own is not None:
            return own
        key = CHOSEN.get(ref.kind)
        if key is None:
            return ref.name
        if ref.kind == DEVICE:
            self._on.add(ref.name)
        return self.match.chosen(key(ref)) or self._unconnected(ref)

    def _unconnected(self, ref: Ref) -> str:
        """What stands for something not connected. A zone of a device that is
        not connected either keeps its own name, to be known by then."""
        self._left_open = True
        on_open_device = ref.kind == CHILD and not self.match.chosen(device_key(ref.device))
        return ref.name if on_open_device else open_name(ref.name)

    def wanted(self) -> dict[str, dict[str, Any]]:
        """What is not connected, for connecting it later (``core/collection_connect``)."""
        held: dict[str, dict[str, Any]] = {}
        for choice in self.match.waiting:
            kind, _, name = choice.key.partition(":")
            about: dict[str, Any] = {"name": choice.called}
            if kind == CHILD:
                role, child_type, used = name.split(":", 2)
                there = self.match.child_type(role, child_type)
                key = child_key(self.match.chosen(device_key(role)), there, open_name(used))
            else:
                key = outside_key(kind, open_name(name))
                role_there = {
                    DEVICE: self.collection.devices.get(name), GROUP: self.collection.groups.get(name),
                }.get(kind, self.collection.outside.get(choice.key))
                about |= {"role": role_there.model_dump(mode="json", exclude_defaults=True)} if role_there else {}
            held[key] = about
        return held

    # --- Pieces ---

    def scripts(self) -> None:
        """Each script with the project's names in it, under its own name, or the
        project's own when that is the same script. One with something in it to
        connect later is never shared, since connecting changes it."""
        held: dict[str, str | None] = {s.id: self.room.files.script(s.id) for s in self.project.scripts}
        references = References(self.visit, shapes(self.collection))
        for id_, script in self.collection.scripts.items():
            self._left_open, self._on = False, set()
            names = ScriptNames(script.source, references, self.collection.devices.__contains__, id_)
            source = names.rewritten()
            shared = set() if self._left_open else {name for name, there in held.items() if there == source}
            name = next(n for n in _numbered(id_) if n in shared or n not in held and self._is_free(n, source))
            self.new[SCRIPT, id_] = name
            self.fit.add(*to_check(names, f"{name}.py", self._called))
            self.fit.script(f"{name}.py", self._on)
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
        ui = self.project.ui
        for element in (*(e for page in ui.pages for e in page.elements), *ui.master_elements):
            for call in actions_in(element.bindings, "script.call"):
                function = str(call.get("function"))
                reached = self._reached(function) if function in came and not call.get("script") else ""
                call |= {"script": reached} if reached else {}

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

    def content(self) -> dict[str, Any]:
        """The pages, macros and variables with every name in them the project's."""
        def roles(call: Mapping[str, Any], references: References) -> Mapping[str, Ref]:
            id_ = str(call.get("script"))
            script = self.collection.scripts.get(id_)
            if script is None:
                return {}
            found = call_roles(script.source, call, references, self.collection.devices.__contains__)
            self.fit.script(f"{self.new[SCRIPT, id_]}.py", (ref.name for ref in found.values() if ref.kind == DEVICE))
            return found

        return _walk(self.collection, References(self.visit, shapes(self.collection), roles))

    def logic(self, content: dict[str, Any]) -> None:
        names = {macro.name for macro in self.project.macros}
        triggers = {trigger.id for macro in self.project.macros for trigger in macro.triggers}
        for macro in content["macros"]:
            macro["id"], macro["name"] = self.new[MACRO, macro["id"]], _free(macro["name"], names, " ")
            for trigger in macro["triggers"]:
                trigger["id"] = _free(trigger["id"], triggers)
                triggers.add(trigger["id"])
            names.add(macro["name"])
            self.project.macros.append(MacroConfig.model_validate(macro))
            self.added.macros.append(macro["id"])
        for variable in content["variables"]:
            variable["id"] = self.new[VARIABLE, variable["id"]]
            self.project.variables.append(VariableConfig.model_validate(variable))
            self.added.variables.append(variable["id"])

    def whole_pages(self, pages: list[dict[str, Any]]) -> None:
        names = {page.name for page in self.project.ui.pages}
        for data in pages:
            page = self._page(data)
            page.id, page.name = self.new[PAGE, page.id], _free(page.name, names, " ")
            names.add(page.name)
            self.project.ui.pages.append(page)
            self.added.pages.append(page.id)

    def controls(self, page: UIPage, data: dict[str, Any], spot: Spot) -> None:
        controls = self._page(data)
        page.elements += [element.model_copy(deep=True) for element in controls.elements]
        place(page, controls, spot)

    def _page(self, data: dict[str, Any]) -> UIPage:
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
        return page


#: The key an answer names a reference by, for what a collection does not hold.
CHOSEN: dict[str, Callable[[Ref], str]] = {
    DEVICE: lambda ref: device_key(ref.name),
    CHILD: lambda ref: child_key(ref.device, ref.child_type, ref.name),
    GROUP: lambda ref: outside_key(GROUP, ref.name),
    PAGE: lambda ref: outside_key(PAGE, ref.name),
    CONTROL: lambda ref: outside_key(CONTROL, ref.name),
}
