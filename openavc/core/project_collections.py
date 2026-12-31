"""Collections and the running project: saving part of it as one, adding one
to it, connecting what an add still waits for, and taking an add out again.

Every change goes through the change door (``Engine.apply_project_edit``) with
its scripts and images, so all of it happens or none does, and names the
revision it was asked for against. An add is named by the id its sender gives
it, which is its record's. A change sent again, because the answer was lost, is
answered with what it did (``ProjectCollections.answered``).
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from openavc.core import asset_tree, file_news
from openavc.core.change_files import ChangeFiles
from openavc.core.collection_add import Added, add
from openavc.core.collection_connect import Connected, connect, questions, waiting
from openavc.core.collection_controls import Controls
from openavc.core.collection_edit import changed as as_changed, open_apart, waited
from openavc.core.collection_file import Collection
from openavc.core.collection_images import read_image
from openavc.core.collection_library import Kept, Library
from openavc.core.collection_choice import Choice
from openavc.core.collection_match import Match, match
from openavc.core.collection_needs import needs_of
from openavc.core.collection_place import Spot
from openavc.core.collection_problems import Left, left_in
from openavc.core.collection_record import DONE, record_of
from openavc.core.collection_names import IMAGE, SCRIPT
from openavc.core.collection_room import Files, Installed, Room
from openavc.core.collection_save import LeftOut, Picked, Saved, save
from openavc.core.collection_take_out import TakeOut, plan, take_out
from openavc.core.custom_ui import UI_DIR_NAME
from openavc.core.custom_ui_review import control_text_reader
from openavc.core.project_loader import AddedCollection, DeviceConfig, ProjectConfig
from openavc.core.project_revision import ProjectRevisionConflictError
from openavc.core.saved_params import commands_of
from openavc.core.themes import all_themes, project_themes_dir
from openavc.drivers.child_ids import child_display_name
from openavc.system_config import get_data_dir
from openavc.utils.paths import is_safe_script_filename, safe_path_within


#: What a script file that cannot be read reads as: nothing Python can.
_NO_SCRIPT = "\udcff"


class NotInProject(LookupError):
    """The project has no such add any more."""


class AlreadyAdded(Exception):
    """This very add is in the project: its answer was lost on the way."""


class NeedsAnswer(Exception):
    """An add with something only a person can say. ``match`` has the questions."""

    def __init__(self, asked: Match) -> None:
        super().__init__("Choose what this connects to.")
        self.match = asked


class StaysBehind(Exception):
    """Something put in a collection that it cannot hold, for a person to look at."""

    def __init__(self, left_out: list[LeftOut]) -> None:
        super().__init__("Some of this cannot be in a collection.")
        self.left_out = left_out


@dataclass(frozen=True)
class Wording:
    """What a person changed about the questions a saved collection asks: a
    device's name, and the kinds of zone or channel that always stay the same."""

    devices: Mapping[str, str] = field(default_factory=dict)
    fixed: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


class Adding(NamedTuple):
    """One add: the id its sender gave it, where it goes, the device it was
    dropped under, and the answers given."""

    id: str
    spot: Spot
    under: str = ""
    answers: Mapping[str, str] = {}


class _Last(NamedTuple):
    """The last change made here: what was asked, what it did, and the project it left."""

    asked: tuple[Any, ...]
    did: Any
    revision: str


class ProjectCollections:
    def __init__(self, engine: Any) -> None:
        self._engine = engine
        self._library: Library | None = None
        self._last: _Last | None = None

    @property
    def library(self) -> Library:
        if self._library is None:
            self._library = Library(get_data_dir())
        return self._library

    # --- The project as saving and adding see it ---

    def room(self, project: ProjectConfig | None = None, being_changed: AddedCollection | None = None) -> Room:
        """``project``, the running one without one, with its files and devices,
        and those that are not here of a collection that is ``being_changed``."""
        project = project or self._engine.project
        folder = Path(self._engine.project_path).parent
        files = {script.id: script.file for script in project.scripts}
        return Room(
            project,
            Installed(lambda device: self._driver_info(project, device), self._children, self._reports),
            Files(
                lambda id_: _script(folder, files.get(id_, "")),
                lambda name: read_image(folder / asset_tree.ASSETS_DIR_NAME, name),
                lambda name: _script(folder, name),
                _code_in(folder / UI_DIR_NAME),
                lambda name: os.path.lexists(folder / asset_tree.ASSETS_DIR_NAME / name),
            ),
            waited(being_changed) if being_changed else None,
        )

    def _driver_info(self, project: ProjectConfig, device: DeviceConfig) -> Mapping[str, Any]:
        from openavc.drivers.registry import get_driver_class

        cls = get_driver_class(device.driver)
        if cls is None:
            return {}
        return {**cls.DRIVER_INFO, "commands": commands_of(device, project.connections.get(device.id))}

    def _children(self, device: str, child_type: str) -> dict[str, str]:
        """The zones or channels a running device has now, by the id its driver
        gives them, each with the name the device or its driver gives it."""
        driver = self._engine.devices.get_driver(device)
        definition = driver.get_child_entity_types().get(child_type) if driver else None
        if definition is None:
            return {}
        return {
            driver.format_child_id(child_type, id_): child_display_name("", driver.get_child_state(child_type, id_), definition)
            for id_ in driver.list_children(child_type)
        }

    def _reports(self, device: str, reading: str) -> bool:
        """Whether a device has reported something, for any of its child entities."""
        return bool(self._engine.state.get_matching(f"device.{device}.{reading}"))

    # --- Saving ---

    def preview(self, picked: Picked, name: str) -> Saved:
        return save(self.room(), picked, name)

    def keep(self, picked: Picked, about: Collection, wording: Wording, clash: str = "") -> Kept:
        """Save what was picked under ``about``'s name and description."""
        collection = save(self.room(), picked, about.name).collection
        collection.description = about.description
        for id_, role in collection.devices.items():
            role.name = wording.devices.get(id_, "").strip() or role.name
            for child_type in role.children.keys() & set(wording.fixed.get(id_, ())):
                role.children[child_type].fixed = "It always uses the one it was saved with."
        return self.library.keep(collection, clash)

    # --- Adding ---

    def questions(self, collection: Collection, under: str = "", answers: Mapping[str, str] | None = None) -> Match:
        return match(collection, self.room(), needs_of(collection), under=under, answers=answers)

    def record(self, id_: str, project: ProjectConfig | None = None) -> AddedCollection:
        held = (project or self._engine.project).added_collections
        found = next((record for record in held if record.id == id_), None)
        if found is None:
            raise NotInProject("That collection is no longer in this project.")
        return found

    async def add(self, collection: Collection, adding: Adding, expected: str | None) -> tuple[Added, Any]:
        """Put a collection in the project. With nothing changed, raises
        :class:`NeedsAnswer` while a question has no answer, and
        :class:`AlreadyAdded` for an add that is in the project."""
        done: list[Added] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            self._refuse_again(adding.id, project)
            room = self.room(project)
            chosen = match(collection, room, needs_of(collection), under=adding.under, answers=adding.answers)
            if chosen.questions:
                raise NeedsAnswer(chosen)
            added = add(room, collection, chosen, adding.spot)
            self._write(files, added.scripts, added.images)
            project.added_collections.append(record_of(room, adding.id, collection.name, added))
            done.append(added)

        try:
            outcome = await self._change(change, expected)
        except ProjectRevisionConflictError:
            self._refuse_again(adding.id, self._engine.project)
            raise
        self._last = _Last(("add", adding.id), (done[0], outcome), outcome.revision)
        if done[0].images:
            await file_news.assets_changed(self._engine)
        return done[0], outcome

    def _refuse_again(self, id_: str, project: ProjectConfig) -> None:
        if any(record.id == id_ for record in project.added_collections):
            raise AlreadyAdded

    def waiting(self, id_: str, room: Room | None = None) -> list[Choice]:
        """What an add still waits for, in ``room`` when several are asked of one."""
        return waiting(room or self.room(), self.record(id_))

    def left_to_connect(self, id_: str, answers: Mapping[str, str], control: str = "") -> list[Choice]:
        """Everything there is to choose in connecting an add, or in what one
        ``control`` of it does and shows."""
        room, record = self.room(), self.record(id_)
        return questions(room, record, answers, Controls(room, record).behind(control) if control else None)

    def left(self, id_: str, room: Room | None = None) -> Left:
        """What an add brought that does not work on the devices it is on, or
        is still to be looked at."""
        return left_in(room or self.room(), self.record(id_))

    async def checked(self, id_: str, note: str, names: list[str], done: bool, expected: str | None) -> Any:
        """One thing a person had to look at is ``done`` with, in what
        ``names`` says, or is on the list again."""
        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            for one in self.record(id_, project).to_check:
                if one.get("note") == note and one.get("name") in names:
                    one.pop(DONE, None)
                    one |= {DONE: "yes"} if done else {}

        return await self._change(change, expected)

    async def connect(self, id_: str, answers: Mapping[str, str], expected: str | None) -> tuple[Connected, Any]:
        return await self._once(("connect", id_, dict(answers)), lambda: self._connect(id_, answers, expected))

    async def _connect(self, id_: str, answers: Mapping[str, str], expected: str | None) -> tuple[Any, Any]:
        done: list[Connected] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            connected = connect(self.room(project), self.record(id_, project), answers)
            names = {script.id: script.file for script in project.scripts}
            self._write(files, {names[script]: source for script, source in connected.scripts.items()}, {})
            done.append(connected)

        outcome = await self._change(change, expected)
        return (done[0], outcome), outcome

    # --- Changing one that is kept ---

    def being_changed(self, collection: str, project: ProjectConfig | None = None) -> AddedCollection | None:
        """The one that is open to be changed, with its page still there."""
        project = project or self._engine.project
        pages = {page.id for page in project.ui.pages}
        held = _open_in(project, collection)
        return held if held and held.editing and held.editing.page in pages else None

    async def open(self, collection: Collection, id_: str, expected: str | None) -> Any:
        """Put a collection in the project to be changed (``core/collection_edit``),
        in the place of what is left of one whose page was deleted."""
        came: list[Added] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            left = _open_in(project, collection.id)
            if left is not None:
                self._out(project, files, left.id, True)
            added, record = open_apart(self.room(project), collection, id_)
            self._write(files, added.scripts, added.images)
            project.added_collections.append(record)
            came.append(added)

        outcome = await self._change(change, expected)
        if came[0].images:
            await file_news.assets_changed(self._engine)
        return outcome

    async def keep_changed(self, id_: str, anyway: bool, expected: str | None) -> tuple[tuple[Kept, TakeOut], Any]:
        """Keep a collection as it is on its page now, and take it out of the
        project. :class:`StaysBehind`, with nothing done, when that leaves
        something out, unless ``anyway``."""
        return await self._once(("keep", id_), lambda: self._keep_changed(id_, anyway, expected))

    async def _keep_changed(self, id_: str, anyway: bool, expected: str | None) -> tuple[Any, Any]:
        self.record(id_)
        kept: list[Kept] = []

        def also(project: ProjectConfig, record: AddedCollection) -> None:
            saved = as_changed(self.room(project, record), record)
            if saved.left_out and not anyway:
                raise StaysBehind(saved.left_out)
            kept.append(self.library.put(record.editing.id if record.editing else "", saved.collection))

        done, outcome = await self._taken_out(id_, True, expected, also)
        return ((kept[0], done), outcome), outcome

    # --- Taking out ---

    def plan_out(self, id_: str, changed: bool) -> TakeOut:
        return plan(self.room(), self.record(id_), changed)

    async def take_out(self, id_: str, changed: bool, expected: str | None) -> tuple[TakeOut, Any]:
        """``changed`` takes what somebody has changed since too."""
        return await self._once(("take out", id_, changed), lambda: self._take_out(id_, changed, expected))

    async def _take_out(self, id_: str, changed: bool, expected: str | None) -> tuple[Any, Any]:
        self.record(id_)  # one taken out already is said to be, also when that changed the project since
        done = await self._taken_out(id_, changed, expected)
        return done, done[1]

    async def _taken_out(
        self, id_: str, changed: bool, expected: str | None,
        first: Callable[[ProjectConfig, AddedCollection], None] = lambda project, record: None,
    ) -> tuple[TakeOut, Any]:
        """Take one out, once ``first`` has had it."""
        done: list[TakeOut] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            first(project, self.record(id_, project))
            done.append(self._out(project, files, id_, changed))

        outcome = await self._change(change, expected)
        if done[0].ids(IMAGE):
            await file_news.assets_changed(self._engine)
        return done[0], outcome

    def _out(self, project: ProjectConfig, files: ChangeFiles, id_: str, changed: bool) -> TakeOut:
        names = {script.id: script.file for script in project.scripts}
        themes = all_themes(project_themes_dir(self._engine.project_path))
        out = take_out(self.room(project), self.record(id_, project), themes, changed)
        still_run = {script.file for script in project.scripts}
        self._remove(files, {names[id_] for id_ in out.ids(SCRIPT)} - still_run, out.ids(IMAGE))
        return out

    # --- The same asked again ---

    def answered(self, *asked: Any) -> Any:
        """What the last change made here did, when it is this one and nothing
        has changed the project since; None otherwise."""
        last = self._last
        return last.did if last and (last.asked, last.revision) == (asked, self._engine._project_revision) else None

    async def _once(self, asked: tuple[Any, ...], make: Callable[[], Awaitable[tuple[Any, Any]]]) -> Any:
        """Make a change, or answer what it did when it was the last one made.
        One sent again while the first is still being made is refused by the
        project the first left, and answered then."""
        did = self.answered(*asked)
        if did is not None:
            return did
        try:
            did, outcome = await make()
        except (NotInProject, ProjectRevisionConflictError):
            did = self.answered(*asked)
            if did is None:
                raise
            return did
        self._last = _Last(asked, did, outcome.revision)
        return did

    # --- The change door ---

    async def _change(self, change: Callable[[ProjectConfig, ChangeFiles], None], expected: str | None) -> Any:
        files = ChangeFiles()
        return await self._engine.apply_project_edit(
            lambda project: change(project, files), files=files, expected_revision=expected,
        )

    def _folder(self, name: str) -> Path:
        return Path(self._engine.project_path).parent / name

    def _write(self, files: ChangeFiles, scripts: Mapping[str, str], images: Mapping[str, bytes]) -> None:
        for name, source in scripts.items():
            files.write(self._folder("scripts") / name, source)
        for name, data in images.items():
            files.write(self._folder(asset_tree.ASSETS_DIR_NAME) / name, data, 0o644)

    def _remove(self, files: ChangeFiles, scripts: Iterable[str], images: Iterable[str]) -> None:
        for name in scripts:
            files.remove(self._folder("scripts") / name)
        for name in images:
            files.remove(self._folder(asset_tree.ASSETS_DIR_NAME) / name)


def _open_in(project: ProjectConfig, collection: str) -> AddedCollection | None:
    return next((held for held in project.added_collections if held.editing and held.editing.id == collection), None)


def _code_in(ui: Path) -> Callable[[str], str]:
    """A custom control's code by the file it opens, the folder read when first asked."""
    code = cache(lambda: control_text_reader(ui))
    return lambda file: code()(file)


def _script(folder: Path, name: str) -> str | None:
    """A script file's source, None when there is no such file. One that is not
    UTF-8 text, or cannot be read, is there all the same: it reads as no script."""
    if not is_safe_script_filename(name) or not os.path.lexists(folder / "scripts" / name):
        return None
    path = safe_path_within(folder / "scripts", name)
    try:
        return path.read_bytes().decode("utf-8", "surrogateescape") if path else _NO_SCRIPT
    except OSError:
        return _NO_SCRIPT
