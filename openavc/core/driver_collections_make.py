"""Make a driver's collections from a terminal: what the UI Builder's
Collections tab and a driver's page do, for a driver file at any path, with no
server running.

``start`` writes a project with one device on the driver, and each collection
the driver has on a page of its own, to be changed. ``save`` puts what is named
of a project in the driver, in the file beside it. A collection of the same
name is replaced and keeps its id, so a system that has it is offered the
change.

What a collection holds is ``core/collection_save``'s to say, and whether it
belongs in the driver ``core/collection_fit``'s. A whole page is an example of
what the device does: it is called what its collection is, it keeps the child
entities it was made with, and adding it asks nothing about them. Every
collection asked for is put in, or none is. What stays behind, what could come too and what a panel
would draw wrong are said as notes, and stop nothing.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from openavc.core import asset_tree, project_unit
from openavc.core.collection_add import Added
from openavc.core.collection_edit import open_apart
from openavc.core.collection_file import KEEPS_ITS_OWN, Collection, CollectionUnusable
from openavc.core.collection_fit import NotForDriver, misfits, refuse_other_devices
from openavc.core.collection_names import MACRO, PAGE, SCRIPT
from openavc.core.collection_room import Installed, Room
from openavc.core.collection_save import Picked, Saved, save
from openavc.core.collection_shelf import REPLACE, Kept
from openavc.core.collection_there import There
from openavc.core.collection_titles import EXAMPLE
from openavc.core.driver_collections import DriverShelf
from openavc.core.project_collections import driver_info, files_beside
from openavc.core.project_changes import ProjectInvalidError
from openavc.core.project_loader import DeviceConfig, ProjectConfig, UIPage, project_text
from openavc.core.project_migration import CURRENT_VERSION
from openavc.core.project_replace import read_as_loaded
from openavc.core.themes import VARIABLES, ElementDefaults, theme_text
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.driver_loader import read_driver_file
from openavc.drivers.python_modules import read_python_driver_file
from openavc.drivers.registry import register_driver
from openavc.ui.page_frame import PageFrames
from openavc.ui.page_report import reported_issues
from openavc.ui.page_review import review_page
from openavc.utils.fileio import atomic_write_bytes, atomic_write_text

CONTROLS = "controls"


class _Kind(NamedTuple):
    """One kind of thing a collection can be made of: what it is, what the
    project calls it, where the project holds it and what is saved of one."""

    what: str
    called: str
    held: Callable[[ProjectConfig], list[Any]]
    picked: Callable[[Any], Picked]


_KINDS = {
    CONTROLS: _Kind(
        "the controls of a page, to go on any page", "page", lambda project: project.ui.pages,
        lambda page: Picked(page.id, tuple(element.id for element in page.elements)),
    ),
    PAGE: _Kind("a whole page, with the pages it opens over itself", "page", lambda project: project.ui.pages, lambda page: Picked(page.id)),
    MACRO: _Kind("a macro, with its triggers", "macro", lambda project: project.macros, lambda macro: Picked(macros=(macro.id,))),
    SCRIPT: _Kind("a script", "script", lambda project: project.scripts, lambda script: Picked(scripts=(script.id,))),
}


class CannotMake(ValueError):
    """Why nothing was written, a sentence for each thing that is wrong."""

    def __init__(self, *why: str) -> None:
        super().__init__("\n".join(why))


class Wanted(NamedTuple):
    """One collection to save: what of the project it is, by its kind and id,
    and what it is called and described as."""

    kind: str
    id: str
    name: str
    description: str

    def picked(self, project: ProjectConfig) -> Picked:
        kind = _KINDS[self.kind]
        held = {one.id: one for one in kind.held(project)}
        if self.id not in held:
            raise CannotMake(f"{self.name}: the project has no {kind.called} {self.id}. It has: {', '.join(held) or 'none'}.")
        return kind.picked(held[self.id])


def shelf_of(main: Path) -> DriverShelf:
    """The collections of the driver in this file, which is loaded."""
    cls = _python_driver(main) if main.suffix == ".py" else _defined_driver(main)
    register_driver(cls)
    return DriverShelf(str(cls.DRIVER_INFO["id"]), main, cls.DRIVER_INFO, can_change=True)


def _python_driver(main: Path) -> type[BaseDriver]:
    read = read_python_driver_file(main)
    if read.driver_class is None:
        raise CannotMake(f"{main.name}: {read.reason or 'There is no driver in this file.'}")
    return read.driver_class


def _defined_driver(main: Path) -> type[BaseDriver]:
    read = read_driver_file(main)
    if read.definition is None:
        raise CannotMake(*(f"{main.name}: {reason}" for reason in read.reasons))
    return create_configurable_driver_class(read.definition)


def room_at(path: Path) -> Room:
    """The project in a file, with what is beside it. The file is only read."""
    from openavc.api.errors import validation_error_lines

    try:
        project, _ = read_as_loaded(path.read_bytes())
    except ProjectInvalidError as error:
        raise CannotMake(*(f"{path}: {line}" for line in validation_error_lines(error.cause.errors()))) from None
    except json.JSONDecodeError as error:
        raise CannotMake(f"{path}: {error}") from None
    except Exception as error:  # what is wrong with a file by hand can be anywhere in it
        raise CannotMake(f"{path}: this is not a project that can be read. {type(error).__name__}: {error}") from None
    return _room(project, path.parent)


def _room(project: ProjectConfig, folder: Path) -> Room:
    return Room(project, Installed(lambda device: driver_info(project, device)), files_beside(project, folder))


# --- A project to start from ---


def start(shelf: DriverShelf, path: Path) -> list[Wanted]:
    """Write a project to make collections in, and answer what each one the
    driver has is in it. A file that is there is not written over."""
    if path.exists():
        raise CannotMake(f"{path} is there already. Name another file, or remove it.")
    kept = _usable(shelf)
    device = DeviceConfig(id=shelf.driver, driver=shelf.driver, name=shelf.name)
    project = ProjectConfig.model_validate({
        "openavc_version": CURRENT_VERSION, "project": {"id": "collections", "name": f"Collections for {shelf.name}"},
        "devices": [device.model_dump(mode="json")], "ui": {"pages": [] if kept else [_empty_page()]},
    })
    opened = [_opened(_room(project, path.parent), one.collection, path.parent) for one in kept]
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, project_text(project))
    return opened


def _usable(shelf: DriverShelf) -> list[Kept]:
    """What the driver has, none of which may be broken: saving would lose it."""
    kept, broken = shelf.all()
    if broken:
        raise CannotMake(*(f"{shelf.path.name}: {one.name}: {one.why}" for one in broken))
    return kept


def _empty_page() -> dict[str, Any]:
    layouts = [{"id": way, "orientation": way, "primary": way == "landscape", "placements": {}} for way in ("landscape", "portrait")]
    return UIPage.model_validate({"id": "first", "name": "First", "layouts": layouts}).model_dump(mode="json")


def _opened(room: Room, collection: Collection, folder: Path) -> Wanted:
    """Put one in the project, its files beside it, and say what it is there."""
    added, record = open_apart(room, collection, collection.id)
    _write_beside(added, folder)
    kind, id_ = _made_of(room.project, collection, added, record.editing.page)
    return Wanted(kind, id_, collection.name, collection.description)


def _write_beside(added: Added, folder: Path) -> None:
    files = {folder / "scripts" / name: source.encode() for name, source in added.scripts.items()}
    files |= {folder / asset_tree.ASSETS_DIR_NAME / name: data for name, data in added.images.items()}
    files |= {folder / project_unit.THEMES_DIR / f"{id_}.json": theme_text(theme).encode() for id_, theme in added.themes.items()}
    for file, data in files.items():
        file.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(file, data)


def _made_of(project: ProjectConfig, collection: Collection, added: Added, opened_on: str) -> tuple[str, str]:
    """The kind and id that save it again. The page it is opened on is its
    controls' or its own, and goes when it has neither."""
    if collection.pages and not collection.controls:
        return PAGE, opened_on
    page = next(page for page in project.ui.pages if page.id == opened_on)
    if collection.controls:
        page.name = collection.name
        return CONTROLS, opened_on
    project.ui.pages.remove(page)
    return (MACRO, added.macros[0]) if added.macros else (SCRIPT, next(iter(added.scripts)).removesuffix(".py"))


# --- Saving ---


class Made(NamedTuple):
    """One collection as it was put in the driver, and what there is to say of it."""

    collection: Collection
    notes: list[str]


def make(shelf: DriverShelf, room: Room, wanted: list[Wanted], folder: Path) -> list[Made]:
    """Put each in the driver, or none: :class:`CannotMake` has all that is wrong."""
    _usable(shelf)
    made = [_made(shelf, room, one, folder) for one in wanted]
    wrong = [f"{one.collection.name}: {said}" for one in made for said in _does_not_fit(shelf, one.collection)]
    if wrong:
        raise CannotMake(*wrong)
    return [one._replace(collection=shelf.keep(one.collection, REPLACE, unread=True).collection) for one in made]


def _made(shelf: DriverShelf, room: Room, wanted: Wanted, folder: Path) -> Made:
    picked = wanted.picked(room.project)
    try:
        saved = save(room, picked, wanted.name)
    except ValueError as error:
        raise CannotMake(f"{wanted.name}: {error}") from None
    collection = saved.collection.model_copy(update={"description": wanted.description.strip()})
    if wanted.kind == PAGE:
        _as_an_example(collection, wanted)
    drawn = {page.id for page in collection.pages} | ({wanted.id} if wanted.kind == CONTROLS else set())
    return Made(collection, [*_misnamed(wanted), *_said_of(saved), *_never_reported(shelf, collection), *_drawn_wrong(room, drawn, folder)])


def _as_an_example(collection: Collection, wanted: Wanted) -> None:
    next(page for page in collection.pages if page.id == wanted.id).name = wanted.name
    for uses in (uses for role in collection.devices.values() for uses in role.children.values()):
        uses.fixed = uses.fixed or KEEPS_ITS_OWN


def _does_not_fit(shelf: DriverShelf, collection: Collection) -> list[str]:
    try:
        refuse_other_devices(collection, shelf.driver)
    except NotForDriver as error:
        return [str(error), *(f"{one.name}: {one.note}" for one in error.others)]
    return [f"{one.name}: {one.note}" for one in misfits(collection, shelf.name, shelf.info)]


def _misnamed(wanted: Wanted) -> Iterator[str]:
    if wanted.kind == PAGE and not wanted.name.endswith(EXAMPLE):
        yield f'look at: the name {wanted.name}. Call it "{wanted.name}{EXAMPLE}", so that whoever adds the page knows it is there to copy from.'


def _said_of(saved: Saved) -> Iterator[str]:
    """What stayed behind, what is only offered, and what its scripts keep as written."""
    yield from (f"left out: {one.where}: {one.why}" for one in saved.left_out)
    yield from (f"not in it: {one.name}. {one.why}" for one in saved.offers)
    yield from (f"look at: {one.name}: {one.note}" for one in saved.to_check)


def _never_reported(shelf: DriverShelf, collection: Collection) -> Iterator[str]:
    """Each status it shows that the driver does not declare: a driver may
    report one all the same, and a name written wrong reads as one that does."""
    there = There(shelf.name, shelf.info)
    for reading in dict.fromkeys(reading for role in collection.devices.values() for reading in role.readings):
        if not there.has_reading(reading):
            yield f"look at: {shelf.name} declares no status {reading}. A control that shows it stays as it is until the device reports it."


def _drawn_wrong(room: Room, drawn: set[str], folder: Path) -> Iterator[str]:
    """What the page review says of the pages it came from."""
    project = room.project
    yield from (issue.message for issue in reported_issues(project.ui.pages) if issue.page in drawn)
    theme = ElementDefaults(project, folder / "project.avc")
    frames = PageFrames(project.ui, project.macros, theme.of)
    for page in (page for page in project.ui.pages if page.id in drawn):
        findings, _ = review_page(
            page, theme=theme.of(page).get("slider"), declared_range=lambda key: _declared(room, key),
            set_field=lambda *_: None, frame=frames.of(page),
        )
        yield from (finding.message for finding in findings)
        yield from _no_color(page)


def _no_color(page: UIPage) -> Iterator[str]:
    """Each color written as the name of a theme's, which the panel draws as none."""
    themes = {one.name: one.css_property for one in VARIABLES if one.kind == "color"}
    for element in page.elements:
        for name in sorted({value for value in _colors(element.model_dump()) if value in themes}):
            yield f'{element.id} has the color "{name}", which draws nothing. For the theme\'s own, write var({themes[name]}).'


def _colors(held: Any) -> Iterator[Any]:
    """The value of every field that is a color, however deep."""
    for name, value in held.items() if isinstance(held, dict) else enumerate(held):
        if isinstance(value, (dict, list)):
            yield from _colors(value)
        elif str(name).endswith("color") and isinstance(value, str):
            yield value


def _declared(room: Room, key: str) -> Mapping[str, Any] | None:
    """What the driver declares of the status behind a key, a child entity's too."""
    place, _, rest = key.partition(".")
    device, _, reading = rest.partition(".")
    if place != "device":
        return None
    info, (kind, _, below) = room.info(device), reading.partition(".")
    child = info.get("child_entity_types", {}).get(kind)
    held, name = (child, below.partition(".")[2]) if child else (info, reading)
    return held.get("state_variables", {}).get(name)


# --- The terminal ---


_COMMAND = ("python", "-m", "openavc.core.driver_collections_make")


class _Want(argparse.Action):
    """``--page ID NAME DESCRIPTION`` and its like, all in one list, in order."""

    def __call__(self, parser, namespace, values, option_string=None):
        kind = str(option_string).removeprefix("--")
        namespace.wanted = [*namespace.wanted, Wanted(kind, *values)]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=" ".join(_COMMAND),
        description="Make the collections that come with a driver, in a project file.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            f"  {' '.join(_COMMAND)} start my_mixer.avcdriver work/room.avc\n"
            f"  {' '.join(_COMMAND)} save my_mixer.avcdriver work/room.avc \\\n"
            '      --controls level "Level and mute" "A fader and a mute button."\n'
        ),
    )
    doing = parser.add_subparsers(dest="do", required=True)
    for name, says in (("start", "write a project to make them in, with those the driver has"), ("save", "put parts of the project in the driver")):
        one = doing.add_parser(name, help=says, description=says.capitalize() + ".")
        one.add_argument("driver", type=Path, help="the driver file, .avcdriver or .py")
        one.add_argument("project", type=Path, help="the project file, .avc")
        if name == "save":
            one.set_defaults(wanted=[])
            for word, kind in _KINDS.items():
                one.add_argument(f"--{word}", nargs=3, action=_Want, metavar=("ID", "NAME", "DESCRIPTION"), help=kind.what)
    return parser


def _start(shelf: DriverShelf, path: Path) -> None:
    opened = start(shelf, path)
    print(f"{path}: a project with one device on {shelf.name}, {shelf.driver}.")
    if opened:
        print("The driver's collections are in it. To put them back once they are changed:")
        print(shlex.join([*_COMMAND, "save", str(shelf.main), str(path), *(word for one in opened for word in (f"--{one.kind}", *one[1:]))]))


def _save(shelf: DriverShelf, path: Path, wanted: list[Wanted]) -> None:
    if not wanted:
        raise CannotMake("Name what to save: --controls, --page, --macro or --script.")
    made = make(shelf, room_at(path), wanted, path.parent)
    print(f"{shelf.path}: {len(made)} saved, {len(shelf.all()[0])} in the driver.")
    for collection, notes in made:
        print(f"  {collection.name}")
        for note in dict.fromkeys(notes):
            print(f"    note: {note}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.do == "start":
            _start(shelf_of(_there(args.driver)), args.project)
        else:
            _save(shelf_of(_there(args.driver)), _there(args.project), args.wanted)
    except (CannotMake, CollectionUnusable) as error:
        for why in str(error).splitlines():
            print(f"error: {why}", file=sys.stderr)
        return 1
    return 0


def _there(path: Path) -> Path:
    if not path.is_file():
        raise CannotMake(f"{path}: there is no such file.")
    return path


if __name__ == "__main__":
    sys.exit(main())
