"""What saving a collection and adding one know of a project: the project, its
files, and its devices as they are installed. Read-only; nothing here is kept."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any, NamedTuple

from openavc.core.collection.names import CHILD, CONTROL, MACRO, PAGE, PICK, SCRIPT, Ref, Shape
from openavc.core.collection.refs import References
from openavc.core.collection.runs import Held, Runs
from openavc.core.collection.script import ScriptNames, call_roles
from openavc.core.collection.there import There
from openavc.core.collection.told import Said, Shown, Told, shown_the_same, told_the_same
from openavc.core.collection.wants import Want, Wants
from openavc.core.collection.script_part import Handler, ScriptUnreadable, functions_in, handlers_in, part_of
from openavc.core.project_loader import DeviceConfig, ProjectConfig


@dataclass(frozen=True)
class Installed:
    """A device's ``DRIVER_INFO`` with its own commands, empty when its driver
    is not installed, and the zones or channels of a type it has now, by the
    text state keys spell them with, each with its label, whether it
    reports something its driver does not declare, and those of a type the
    equipment itself has said it has, a simulator's left out."""

    info: Callable[[DeviceConfig], Mapping[str, Any]]
    children: Callable[[str, str], Mapping[str, str]] = lambda device, child_type: {}
    reports: Callable[[str, str], bool] = lambda device, reading: False
    own_children: Callable[[str, str], Collection[str]] = lambda device, child_type: ()


@dataclass(frozen=True)
class Files:
    """A script's source by its id, None when it cannot be read; an image's
    bytes by its name, None when there is none; the source of a ``.py`` in the
    scripts folder by its file name, one no script of the project's runs from
    included; a custom control's code by the file it opens; whether something
    has an image's name that is no image to read; and the project's own themes
    by their ids."""

    script: Callable[[str], str | None]
    image: Callable[[str], bytes | None]
    beside: Callable[[str], str | None] = lambda name: None
    code: Callable[[str], str] = lambda file: ""
    in_the_way: Callable[[str], bool] = lambda name: False
    themes: Callable[[], Mapping[str, dict[str, Any]]] = dict


#: What a project with no files beside it has, and one with no driver installed.
NO_FILES = Files(lambda id_: None, lambda name: None)
NONE_INSTALLED = Installed(lambda device: {})


class ChildUse(NamedTuple):
    """One zone or channel something in the project works, and what does: a
    macro, a script, or a control and the page it is on, each as its kind and id."""

    by: frozenset[tuple[str, str]]
    device: str
    child_type: str
    name: str


class Room:
    """One project, with what is asked of it often answered once: one is made
    for each thing done, so an answer is never of a project since changed.
    ``waited`` is what each device it names and does not have yet takes."""

    def __init__(
        self, project: ProjectConfig, installed: Installed, files: Files, waited: Mapping[str, Shape] | None = None,
    ) -> None:
        self.project, self.installed, self.files, self.waited = project, installed, files, waited or {}
        self.devices = {device.id: device for device in project.devices}
        self._there: dict[str, There] = {}
        self._sources: dict[str, str] = {}

    def is_device(self, name: str) -> bool:
        return name in self.devices or name in self.waited

    def info(self, device: str) -> Mapping[str, Any]:
        """The device's driver, empty for a device or a driver that is not here."""
        config = self.devices.get(device)
        return self.installed.info(config) if config is not None else {}

    def there(self, device: str) -> There:
        """What the device can be told to do and what it reports."""
        if device not in self._there:
            config = self.devices.get(device)
            self._there[device] = There(config.name if config else device, self.info(device))
        return self._there[device]

    def shape(self, device: str) -> Shape:
        if device in self.waited:
            return self.waited[device]
        return self.there(device).shape

    # --- Reading it ---

    def walk(
        self, visit: Callable[[Ref, str], str], tell: Callable[[Told, str], Said | None] = told_the_same,
        shown: Callable[[Shown, str], Any] = shown_the_same,
    ) -> References:
        """A walk of the project's own content, a script call's arguments and
        the script it reaches included."""
        return References(visit, self.shape, self.call_roles, self.script_with, tell, shown)

    def call_roles(self, call: Mapping[str, Any], references: References) -> Mapping[str, Ref]:
        try:
            return call_roles(self.source(str(call.get("script"))), call, references, self.is_device)
        except ScriptUnreadable:
            return {}

    def read_script(self, script: str, walk: References, functions: Collection[str] = ()) -> None:
        """Hand ``walk`` each name in a script, or in some ``functions`` of it
        with what they use. One that is not valid Python does not run, so it has none."""
        walk.at = SCRIPT, script
        try:
            source = part_of(self.source(script), functions) if functions else self.source(script)
            ScriptNames(source, walk, self.is_device, self.runs.called(script)).rewritten()
        except ScriptUnreadable:
            pass

    @cached_property
    def runs(self) -> Runs:
        """What runs what in it."""
        ui = self.project.ui
        return Runs(Held(
            [page.model_dump(mode="json") for page in ui.pages], [macro.model_dump(mode="json") for macro in self.project.macros],
            {script: self.source(script) for script in self.scripts}, self.script_with,
        ))

    # --- What uses its devices and zones ---

    def asks(self, device: str) -> Want:
        """Everything the project's pages, macros and scripts ask of a device."""
        return self._asked.by.get(device) or Want()

    @cached_property
    def _asked(self) -> Wants:
        wants = Wants(self.shape)
        for _by, read in self._each():
            read(wants.references(lambda ref, where: ref.name, call_roles=self.call_roles, script_with=self.script_with))
        return wants

    @cached_property
    def child_uses(self) -> list[ChildUse]:
        """Each zone the project's pages, macros and scripts work, not those
        they only pick from."""
        found: list[ChildUse] = []
        for by, read in self._each():
            self._find_uses(found, by, read)
        return found

    def _each(self) -> Iterator[tuple[frozenset[tuple[str, str]], Callable[[References], None]]]:
        """Each control, macro and script, as what works something, with how to read it."""
        for page in self.project.ui.pages:
            for element in page.elements:
                yield frozenset({(CONTROL, element.id), (PAGE, page.id)}), lambda walk, held=element: walk.control(held.model_dump(mode="json"))
        for macro in self.project.macros:
            yield frozenset({(MACRO, macro.id)}), lambda walk, held=macro: walk.macro(held.model_dump(mode="json"))
        for script in self.scripts:
            yield frozenset({(SCRIPT, script)}), lambda walk, held=script: self.read_script(held, walk)

    def _find_uses(self, found: list[ChildUse], by: frozenset[tuple[str, str]], read: Callable[[References], None]) -> None:
        def visit(ref: Ref, where: str) -> str:
            if ref.kind == CHILD and ref.use != PICK:
                found.append(ChildUse(by, ref.device, ref.child_type, ref.name))
            return ref.name

        read(self.walk(visit))

    # --- Scripts ---

    @property
    def scripts(self) -> list[str]:
        return [script.id for script in self.project.scripts if script.enabled]

    def source(self, script: str) -> str:
        """A script's source, empty when there is none to read, without the
        mark some editors start a file with."""
        if script not in self._sources:
            self._sources[script] = (self.files.script(script) or "").removeprefix("\ufeff")
        return self._sources[script]

    def script_with(self, function: str) -> str:
        """The script a function is in, empty when none has it."""
        return next((script for script in self.scripts if function in self.functions(script)), "")

    def functions(self, script: str) -> list[str]:
        """The functions a control can call, none in a script that is not valid Python."""
        try:
            return list(functions_in(self.source(script)))
        except ScriptUnreadable:
            return []

    def handlers(self, script: str) -> list[Handler]:
        try:
            return handlers_in(self.source(script))
        except ScriptUnreadable:
            return []
