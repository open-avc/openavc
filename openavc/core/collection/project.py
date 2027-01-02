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
from collections.abc import Awaitable, Callable, Collection as Names, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from openavc.core import asset_tree, file_news, project_unit
from openavc.core.change_files import ChangeFiles
from openavc.core.collection.add import Added, add
from openavc.core.collection.arrivals import Arrivals
from openavc.core.collection.at_rest import MACRO, SCRIPT, Rests, Resting
from openavc.core.collection.belongs import with_its_own
from openavc.core.collection.connect import Connected, connect, questions, waiting
from openavc.core.collection.controls import Controls
from openavc.core.collection.edit import and_these, changed as as_changed, leave, mark_of, open_apart, waited
from openavc.core.collection.every import chosen_in, list_all, list_every
from openavc.core.collection.examples import keep_waiting, settle
from openavc.core.collection.file import KEEPS_ITS_OWN, Collection
from openavc.core.collection.images import read_image
from openavc.core.collection.library import Library
from openavc.core.collection.choice import Choice
from openavc.core.collection.match import Match
from openavc.core.collection.place import Spot
from openavc.core.collection.problems import Left, left_in, looked_at
from openavc.core.collection.record import DONE, record_of
from openavc.core.collection.names import IMAGE, THEME
from openavc.core.collection.room import Files, Installed, Room
from openavc.core.collection.save import LeftOut, Offer, Picked, Saved, save
from openavc.core.collection.shelf import Kept, NoSuchCollection, Shelf
from openavc.core.collection.take_out import Stays, TakeOut, plan, take_out
from openavc.core.collection.undo import Before, Undo, Undoable
from openavc.core.custom_ui import UI_DIR_NAME
from openavc.core.custom_ui_review import control_text_reader
from openavc.core.collection.driver import DriverCollections, NoSuchDriver, in_a_driver
from openavc.core.live_name_choices import NameChoices, choices_for
from openavc.core.project_diff import ProjectDiff
from openavc.core.project_loader import AddedCollection, DeviceConfig, ProjectConfig
from openavc.core.project_revision import ProjectRevisionConflictError
from openavc.core.saved_params import commands_of
from openavc.core.themes import custom_themes, theme_text
from openavc.drivers.child_ids import child_display_name
from openavc.system_config import get_data_dir
from openavc.utils.paths import is_safe_script_filename, safe_path_within


#: What a script file that cannot be read reads as: nothing Python can.
_NO_SCRIPT = "\udcff"

#: What a driver that did not load declares.
_NOTHING: Mapping[str, Any] = {}


class NotInProject(LookupError):
    """The project has no such add any more."""


class AlreadyAdded(Exception):
    """This very add is in the project: its answer was lost on the way."""


class NeedsAnswer(Exception):
    """An add with something only a person can say. ``match`` has the questions."""

    def __init__(self, asked: Match) -> None:
        super().__init__("Choose what this connects to.")
        self.match = asked


@dataclass(eq=False)
class LookFirst(Exception):
    """What a person has to know before a collection that is open is kept:
    what is another way than it was (``news``), what it cannot hold, what could be saved with it, what stays in the
    project since something there uses it, and whether the one kept here was
    changed since this one was opened."""

    left_out: list[LeftOut]
    offers: list[Offer]
    stays: list[Stays]
    news: list[LeftOut]
    is_newer: bool

    def __str__(self) -> str:
        return "Look at what saving this does first."

    def is_answered(self, keeping: Keeping) -> bool:
        """Whether a person has seen each line of it, and said what to do about a newer one."""
        lines = {*self.news, *self.left_out, *((offer.kind, offer.id) for offer in self.offers), *((stays.name, stays.why) for stays in self.stays)}
        return lines <= keeping.seen and (not self.is_newer or bool(keeping.clash) or keeping.as_mine)


class Keeping(NamedTuple):
    """How to keep one that is open: what a person has ``seen`` of what
    :class:`LookFirst` says, the offers they took ``also``, ``clash`` for
    what to do about one changed since it was opened, and ``as_mine`` to keep
    one that is in a driver as one of your own instead."""

    seen: frozenset[tuple[str, str]] = frozenset()
    also: tuple[tuple[str, str], ...] = ()
    clash: str = ""
    as_mine: bool = False


@dataclass(frozen=True)
class Wording:
    """What a person changed about the questions a saved collection asks: a
    device's name, and the kinds of zone or channel that always stay the same."""

    devices: Mapping[str, str] = field(default_factory=dict)
    fixed: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


class Adding(NamedTuple):
    """One add: the id its sender gave it, where it goes, and the
    answers given."""

    id: str
    spot: Spot
    answers: Mapping[str, str] = {}


class Looked(NamedTuple):
    """One thing a person had to look at, on what ``names`` says: ``done`` with, or on the list again."""

    note: str
    names: list[str]
    done: bool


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
        self.drivers = DriverCollections(_driver_folders, _declared_by)
        self._rests = Rests(self.room, self._scripts_written)
        self._undoable = Undoable()
        #: What settles the examples of a driver's page once their device has said what it has.
        self.arrivals = Arrivals(engine, self._settle)

    @property
    def library(self) -> Library:
        if self._library is None:
            self._library = Library(get_data_dir())
        return self._library

    def shelf(self, id_: str) -> Shelf:
        """Where a collection is kept: in the driver its id names, or here."""
        driver = in_a_driver(id_)
        return self.drivers.of(driver) if driver else self.library

    def driver_named(self, id_: str) -> str:
        """What the driver a collection is in is called, empty for one in none that is here."""
        return str(_declared_by(in_a_driver(id_)).get("name") or "")

    def _put_back(self, record: AddedCollection, collection: Collection, keeping: Keeping) -> Kept:
        """One that was open, in the place it was opened from: as one of your
        own when its driver is gone, or that was asked for."""
        id_ = record.editing.id if record.editing else ""
        try:
            shelf = self.library if keeping.as_mine else self.shelf(id_)
        except NoSuchDriver:
            shelf = self.library
        return shelf.put(id_, collection, keeping.clash)

    # --- The project as saving and adding see it ---

    def room(self, project: ProjectConfig | None = None, being_changed: AddedCollection | None = None) -> Room:
        """``project``, the running one without one, with its files and devices,
        and those that are not here of a collection that is ``being_changed``."""
        project = project or self._engine.project
        return Room(
            project,
            Installed(lambda device: driver_info(project, device), self._children, self._reports, self._own_children),
            files_beside(project, Path(self._engine.project_path).parent),
            waited(being_changed) if being_changed else None,
        )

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

    def _own_children(self, device: str, child_type: str) -> list[str]:
        """Those of a type the equipment has said it has."""
        driver = self._engine.devices.get_driver(device)
        if driver is None or self._engine.devices.redirected_to_simulator(device):
            return []
        own = driver.list_own_children(child_type) if child_type in driver.get_child_entity_types() else ()
        return [driver.format_child_id(child_type, id_) for id_ in own]

    def _reports(self, device: str, reading: str) -> bool:
        """Whether a device has reported something, for any of its child entities."""
        return bool(self._engine.state.get_matching(f"device.{device}.{reading}"))

    # --- The names there are to show on a control ---

    def name_choices(self, element: Mapping[str, Any], chosen: Iterable[str]) -> NameChoices:
        """Whose name a control and each of its rows can show, and whose each
        key of ``chosen`` is."""
        return choices_for(self.room(), element, chosen)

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
                role.children[child_type].fixed = KEEPS_ITS_OWN
        return self.library.keep(collection, clash)

    # --- Adding ---

    def questions(self, collection: Collection, answers: Mapping[str, str] | None = None) -> Match:
        return chosen_in(self.room(), collection, answers)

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
            chosen = chosen_in(room, collection, adding.answers)
            if chosen.questions:
                raise NeedsAnswer(chosen)
            added = add(room, collection, chosen, adding.spot)
            list_every(room, collection, chosen, added)
            keep_waiting(room, collection.devices, chosen)
            self._write(files, added.scripts, added.images, added.themes)
            project.added_collections.append(record_of(room, adding.id, collection, added))
            done.append(added)

        try:
            outcome = await self._change(change, expected)
        except ProjectRevisionConflictError:
            self._refuse_again(adding.id, self._engine.project)
            raise
        self._last = _Last(("add", adding.id), (done[0], outcome), outcome.revision)
        await self._tell_of(done[0].images, done[0].themes)
        return done[0], outcome

    async def _settle(self) -> None:
        """Put the examples that wait on what their devices have by now, with
        no change made when that is nothing new."""
        if settle(self.room(self._engine.project.model_copy(deep=True))):
            await self._change(lambda project, files: settle(self.room(project)), None)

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

    async def checked(self, id_: str, looked: Looked, expected: str | None) -> Any:
        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            for one in looked_at(self.room(project), self.record(id_, project), looked.note, looked.names):
                one.pop(DONE, None)
                one |= {DONE: "yes"} if looked.done else {}

        return await self._change(change, expected)

    async def list_all(self, id_: str, control: str, expected: str | None) -> tuple[str, Any]:
        """List every child entity its device has in a matrix it brought, in
        place of the examples. Answers what undoing it is asked with."""
        return await self._once(("list", id_, control), lambda: self._list_all(id_, control, expected))

    async def _list_all(self, id_: str, control: str, expected: str | None) -> tuple[Any, Any]:
        undo: list[Undo] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            record, room = self.record(id_, project), self.room(project)
            before = Before.of(room, record)
            list_all(room, record, control)
            undo.append(before.connected(self.room(project), ()))

        outcome = await self._change(change, expected)
        return (self._undoable.keep(undo[0]), outcome), outcome

    async def connect(self, id_: str, answers: Mapping[str, str], expected: str | None) -> tuple[Connected, Any]:
        return await self._once(("connect", id_, dict(answers)), lambda: self._connect(id_, answers, expected))

    async def _connect(self, id_: str, answers: Mapping[str, str], expected: str | None) -> tuple[Any, Any]:
        done: list[Connected] = []
        undo: list[Undo] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            record = self.record(id_, project)
            before = Before.of(self.room(project), record)
            connected = connect(self.room(project), record, answers)
            undo.append(before.connected(self.room(project), connected.scripts))
            names = {script.id: script.file for script in project.scripts}
            self._write(files, {names[script]: source for script, source in connected.scripts.items()})
            done.append(connected)

        outcome = await self._change(change, expected)
        return (done[0]._replace(undo=self._undoable.keep(undo[0])), outcome), outcome

    async def undo(self, name: str, expected: str | None) -> Any:
        """Undo connecting an add or taking one out, by the name that gave
        (``undo``). :class:`CannotUndo` when that is not possible any more."""
        return await self._once(("undo", name), lambda: self._undo(name, expected))

    async def _undo(self, name: str, expected: str | None) -> tuple[Any, Any]:
        kept = self._undoable.of(name)
        scripts, images, themes = kept.files()

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            kept.put_back(self.room(project))
            self._write(files, scripts, images, themes)

        outcome = await self._change(change, expected)
        await self._tell_of(images, themes)
        return outcome, outcome

    # --- Changing one that is kept ---

    def being_changed(self, collection: str, project: ProjectConfig | None = None) -> AddedCollection | None:
        """The one a collection is open as."""
        held = (project or self._engine.project).added_collections
        return next((one for one in held if one.editing and one.editing.id == collection), None)

    def opened_from(self, id_: str) -> str:
        """The collection that one in the project was opened from, empty for one that is not open."""
        held = next((one for one in self._engine.project.added_collections if one.id == id_), None)
        return held.editing.id if held and held.editing else ""

    def open_now(self, room: Room) -> list[AddedCollection]:
        """Each one that is open, with what was made for it among its parts."""
        return [with_its_own(room, record) for record in room.project.added_collections if record.editing]

    async def open(self, collection: Collection, id_: str, expected: str | None) -> Any:
        """Put a collection in the project to be changed (``core/collection/edit``).
        :class:`AlreadyAdded` for one that is open."""
        came: list[Added] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            if self.being_changed(collection.id, project) is not None:
                raise AlreadyAdded
            added, record = open_apart(self.room(project), collection, id_)
            self._write(files, added.scripts, added.images, added.themes)
            project.added_collections.append(record)
            came.append(added)

        outcome = await self._change(change, expected)
        await self._tell_of(came[0].images, came[0].themes)
        return outcome

    async def keep_changed(self, id_: str, keeping: Keeping, expected: str | None) -> tuple[tuple[Kept, TakeOut], Any]:
        """Keep a collection as it is in the project now, with what was made
        for it, and take it out of the project. :class:`LookFirst`, with
        nothing done, when there is something to know first."""
        return await self._once(("keep", id_), lambda: self._keep_changed(id_, keeping, expected))

    async def _keep_changed(self, id_: str, keeping: Keeping, expected: str | None) -> tuple[Any, Any]:
        self.record(id_)
        kept: list[Kept] = []

        def first(project: ProjectConfig, record: AddedCollection) -> AddedCollection:
            room = self.room(project, record)
            record = and_these(room, record, keeping.also)
            saved = as_changed(room, record, keeping.also)
            look = LookFirst(saved.left_out, saved.offers, plan(room, record, True).stays, saved.news, self._is_newer(record))
            if not look.is_answered(keeping):
                raise look
            kept.append(self._put_back(record, saved.collection, keeping))
            return record

        done, outcome = await self._taken_out(id_, True, expected, first)
        return ((kept[0], done), outcome), outcome

    def _is_newer(self, record: AddedCollection) -> bool:
        """Whether the collection kept here was changed since this one was opened from it."""
        try:
            return bool(record.editing) and mark_of(self.shelf(record.editing.id).get(record.editing.id).collection) != record.editing.opened
        except NoSuchCollection:
            return False

    # --- What rests while one is open ---

    def at_rest(self, project: ProjectConfig | None = None) -> Resting:
        """What nothing starts by itself in ``project``, the running one without one."""
        return self._rests.of(project or self._engine.project)

    def _scripts_written(self, project: ProjectConfig) -> tuple[int, ...]:
        return tuple(_when(self._folder("scripts") / script.file) for script in project.scripts)

    def follow_rest(self, diff: ProjectDiff, after: ProjectConfig) -> None:
        """Have the running system take up what rests in the project ``after``
        a change and did not before it, or the other way round."""
        was, now = self.at_rest(), self.at_rest(after)
        there = {macro.id for macro in after.macros}
        diff.resting = not there.isdisjoint(was[MACRO] ^ now[MACRO])
        reloaded = {script["id"] for script in diff.scripts_to_reload}
        moved = (was[SCRIPT] ^ now[SCRIPT]) - reloaded
        diff.scripts_to_reload += [script.model_dump() for script in after.scripts if script.id in moved]

    # --- Taking out ---

    def plan_out(self, id_: str, changed: bool) -> TakeOut:
        room = self.room()
        return plan(room, with_its_own(room, self.record(id_)), changed)

    async def take_out(self, id_: str, changed: bool, expected: str | None) -> tuple[TakeOut, Any]:
        """``changed`` takes what somebody has changed since too."""
        return await self._once(("take out", id_, changed), lambda: self._take_out(id_, changed, expected))

    async def _take_out(self, id_: str, changed: bool, expected: str | None) -> tuple[Any, Any]:
        self.record(id_)  # one taken out already is said to be, also when that changed the project since
        done, outcome = await self._taken_out(id_, changed, expected)
        return (done, outcome), outcome

    async def _taken_out(
        self, id_: str, changed: bool, expected: str | None,
        first: Callable[[ProjectConfig, AddedCollection], AddedCollection] = lambda project, record: record,
    ) -> tuple[TakeOut, Any]:
        """Take one out, as ``first`` has it, with what was made for it when it was open."""
        done: list[TakeOut] = []
        undo: list[Undo] = []

        def change(project: ProjectConfig, files: ChangeFiles) -> None:
            record = first(project, with_its_own(self.room(project), self.record(id_, project)))
            before = Before.of(self.room(project), record)
            done.append(self._out(project, files, record, changed))
            undo.extend([] if record.editing else [before.without(done[-1].goes)])

        outcome = await self._change(change, expected)
        done[0].undo = self._undoable.keep(undo[0]) if undo else ""
        await self._tell_of(done[0].ids(IMAGE), done[0].ids(THEME))
        return done[0], outcome

    def _out(self, project: ProjectConfig, files: ChangeFiles, record: AddedCollection, changed: bool) -> TakeOut:
        names = {script.id: script.file for script in project.scripts}
        out = take_out(self.room(project), record, changed)
        if record.editing:
            leave(project, record)
        still_run = {script.file for script in project.scripts}
        self._remove(files, {names[id_] for id_ in out.ids(SCRIPT)} - still_run, out.ids(IMAGE), out.ids(THEME))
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

    def _write(
        self, files: ChangeFiles, scripts: Mapping[str, str], images: Mapping[str, bytes] = _NOTHING,
        themes: Mapping[str, dict[str, Any]] = _NOTHING,
    ) -> None:
        for name, source in scripts.items():
            files.write(self._folder("scripts") / name, source)
        for name, data in images.items():
            files.write(self._folder(asset_tree.ASSETS_DIR_NAME) / name, data, 0o644)
        for id_, theme in themes.items():
            files.write(self._folder(project_unit.THEMES_DIR) / f"{id_}.json", theme_text(theme), 0o644)

    def _remove(self, files: ChangeFiles, scripts: Iterable[str], images: Iterable[str], themes: Iterable[str]) -> None:
        for name in scripts:
            files.remove(self._folder("scripts") / name)
        for name in images:
            files.remove(self._folder(asset_tree.ASSETS_DIR_NAME) / name)
        for id_ in themes:
            files.remove(self._folder(project_unit.THEMES_DIR) / f"{id_}.json")

    async def _tell_of(self, images: Names[str], themes: Names[str]) -> None:
        """Say that images or themes beside the project are others now."""
        if images:
            await file_news.assets_changed(self._engine)
        if themes:
            await file_news.themes_changed(self._engine)


def driver_info(project: ProjectConfig, device: DeviceConfig) -> Mapping[str, Any]:
    """What a device's driver declares, with the commands this one has, empty
    when the driver is not installed."""
    from openavc.drivers.registry import get_driver_class

    cls = get_driver_class(device.driver)
    if cls is None:
        return {}
    return {**cls.DRIVER_INFO, "commands": commands_of(device, project.connections.get(device.id))}


def files_beside(project: ProjectConfig, folder: Path) -> Files:
    """What a project keeps in its ``folder``, read when it is asked for."""
    files, assets = {script.id: script.file for script in project.scripts}, folder / asset_tree.ASSETS_DIR_NAME
    return Files(
        lambda id_: _script(folder, files.get(id_, "")),
        lambda name: read_image(assets, name),
        lambda name: _script(folder, name),
        _code_in(folder / UI_DIR_NAME),
        lambda name: os.path.lexists(assets / name),
        cache(lambda: custom_themes(folder / project_unit.THEMES_DIR)),
    )


def _driver_folders() -> list[Path]:
    """Where installed drivers are: with a plugin, with OpenAVC, and last those put in here."""
    from openavc.drivers import plugin_drivers
    from openavc.system_config import DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR

    return [*plugin_drivers.folders(), DRIVER_DEFINITIONS_DIR, DRIVER_REPO_DIR]


def _declared_by(driver_id: str) -> Mapping[str, Any]:
    from openavc.drivers.registry import get_driver_class

    cls = get_driver_class(driver_id)
    return cls.DRIVER_INFO if cls else _NOTHING


def _when(path: Path) -> int:
    """When a file was last written, 0 for none."""
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _code_in(ui: Path) -> Callable[[str], str]:
    """A custom control's code by the file it opens, the folder read when first asked."""
    code = cache(lambda: control_text_reader(ui))
    return lambda file: code()(file)


def _script(folder: Path, name: str) -> str | None:
    """A script file's source, None when there is no such file. One that is not
    UTF-8 text, or cannot be read, is there all the same: it reads as no script.
    Its lines end the one way whatever the file has, since writing it again
    gives each the ending this system uses."""
    if not is_safe_script_filename(name) or not os.path.lexists(folder / "scripts" / name):
        return None
    path = safe_path_within(folder / "scripts", name)
    try:
        return path.read_bytes().decode("utf-8", "surrogateescape").replace("\r\n", "\n") if path else _NO_SCRIPT
    except OSError:
        return _NO_SCRIPT
