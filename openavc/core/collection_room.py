"""What saving a collection and adding one know of a project: the project, its
files, and its devices as they are installed. Read-only; nothing here is kept."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any, NamedTuple

from openavc.core.collection_refs import CHILD, CONTROL, MACRO, PAGE, PICK, Ref, References, Shape
from openavc.core.collection_script_part import Handler, ScriptUnreadable, functions_in, handlers_in
from openavc.core.project_loader import DeviceConfig, ProjectConfig


@dataclass(frozen=True)
class Installed:
    """A device's ``DRIVER_INFO`` with its own commands, empty when its driver
    is not installed, and the zones or channels of a type it has now, by the
    text state keys spell them with, each with its label."""

    info: Callable[[DeviceConfig], Mapping[str, Any]]
    children: Callable[[str, str], Mapping[str, str]] = lambda device, child_type: {}


@dataclass(frozen=True)
class Files:
    """A script's source by its id, None when it cannot be read; an image's
    bytes by its name, None when there is none; the source of a ``.py`` in the
    scripts folder by its file name, one no script of the project's runs from
    included; a custom control's code by the file it opens; and whether
    something has an image's name that is no image to read."""

    script: Callable[[str], str | None]
    image: Callable[[str], bytes | None]
    beside: Callable[[str], str | None] = lambda name: None
    code: Callable[[str], str] = lambda file: ""
    in_the_way: Callable[[str], bool] = lambda name: False


class ChildUse(NamedTuple):
    """One zone or channel something in the project works, and what does: a
    macro, or a control and the page it is on, each as its kind and id."""

    by: frozenset[tuple[str, str]]
    device: str
    child_type: str
    name: str


class Room:
    """One project, with what is asked of it often answered once: one is made
    for each thing done, so an answer is never of a project since changed."""

    def __init__(self, project: ProjectConfig, installed: Installed, files: Files) -> None:
        self.project, self.installed, self.files = project, installed, files
        self.devices = {device.id: device for device in project.devices}
        self._shapes: dict[str, Shape] = {}
        self._sources: dict[str, str] = {}

    def is_device(self, name: str) -> bool:
        return name in self.devices

    def info(self, device: str) -> Mapping[str, Any]:
        """The device's driver, empty for a device or a driver that is not here."""
        config = self.devices.get(device)
        return self.installed.info(config) if config is not None else {}

    def shape(self, device: str) -> Shape:
        if device not in self._shapes:
            info = self.info(device)
            self._shapes[device] = Shape.of(info.get("commands"), info.get("child_entity_types"))
        return self._shapes[device]

    # --- What uses its zones ---

    @cached_property
    def child_uses(self) -> list[ChildUse]:
        """Each zone the project's pages and macros work, not those they only
        pick from."""
        found: list[ChildUse] = []
        for page in self.project.ui.pages:
            for element in page.elements:
                by = frozenset({(CONTROL, element.id), (PAGE, page.id)})
                self._find_uses(found, by, lambda walk, held=element: walk.control(held.model_dump(mode="json")))
        for macro in self.project.macros:
            by = frozenset({(MACRO, macro.id)})
            self._find_uses(found, by, lambda walk, held=macro: walk.macro(held.model_dump(mode="json")))
        return found

    def _find_uses(self, found: list[ChildUse], by: frozenset[tuple[str, str]], read: Callable[[References], None]) -> None:
        def visit(ref: Ref, where: str) -> str:
            if ref.kind == CHILD and ref.use != PICK:
                found.append(ChildUse(by, ref.device, ref.child_type, ref.name))
            return ref.name

        read(References(visit, self.shape))

    # --- Scripts ---

    @property
    def scripts(self) -> list[str]:
        return [script.id for script in self.project.scripts if script.enabled]

    def source(self, script: str) -> str:
        """A script's source, empty when there is none to read."""
        if script not in self._sources:
            self._sources[script] = self.files.script(script) or ""
        return self._sources[script]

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
