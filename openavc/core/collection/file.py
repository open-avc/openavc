"""A collection: anything a programmer would like to have ready-made, and THE
file it is kept in.

One format for every place a collection lives: saved on a system, downloaded,
in the cloud, and beside a driver (``<driver file>_collections.json``). A file
holds one or more. Each stands alone, complete, with no tie to another.

A collection's content keeps the ids it was saved with, and its script the
names in it: they are only names here, given new ones when it is added to a
project (``core/collection/add``). What it needs of a project is
``devices`` and ``groups``: each device it uses, by the id its content calls
it, with the driver it was on, the commands and readings it uses and the zones
or channels it names (:class:`DeviceRole`).

A file is brought up to date with the project's own migrations when it is
opened, so one saved today opens in a later release. One saved by a newer
release is refused with that release named. In a file of several, one that
cannot be used is left out and named, and the others open
(:class:`Opened`).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from openavc.core.collection.check import problem_in
from openavc.core.project_loader import MacroConfig, UIPage, VariableConfig
from openavc.core.project_migration import CURRENT_VERSION, MIGRATIONS, migrate_project
from openavc.drivers.spec import CHILD_ID_TYPES
from openavc.version import __version__

FORMAT_VERSION = 1
MAX_FILE = 4 * 1024 * 1024
MAX_COLLECTIONS = 32
MAX_SCRIPT = 128 * 1024
_MAX_DEPTH = 64
_NAME_MOST = 100
_PAD_MOST = 64

#: The page a lifted selection sits on, in the file only.
SELECTION_PAGE = "controls"


class CollectionUnusable(ValueError):
    """A collection or a file that cannot be used, in a sentence for a person."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)


def _is_whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


#: Each part of a driver's ``id_format``, and whether a value is one for it.
_ID_FORMAT: dict[str, Callable[[Any], bool]] = {
    "type": lambda value: isinstance(value, str) and value in CHILD_ID_TYPES,
    "min": _is_whole, "max": _is_whole,
    "pad_width": lambda value: _is_whole(value) and 0 <= value <= _PAD_MOST,
}


#: Said of those somebody chose to keep (``Children.fixed``).
KEEPS_ITS_OWN = "It always uses the one it was saved with."


class Children(_Strict):
    """The zones or channels of one type a collection names, as state keys
    spell them, each with the name it had."""

    id_format: dict[str, Any] = Field(default_factory=dict)
    used: dict[str, str] = Field(default_factory=dict)
    #: Those only picked from, as a matrix's rows are, which uses none of them up.
    picked: list[str] = Field(default_factory=list)
    #: The matrices that list every one the device had, each control with a mark of every such list of it.
    every: dict[str, list[str]] = Field(default_factory=dict)
    #: Why these stay the ones it was saved with, or empty when they are chosen on adding.
    fixed: str = ""
    #: Whether they only stand for those a device has, as on a driver's whole page (``core/collection/examples``).
    examples: bool = False

    @field_validator("id_format", mode="after")
    @classmethod
    def _as_it_is_read(cls, given: dict[str, Any]) -> dict[str, Any]:
        """The parts that say how an id is spelled, each only where it can be
        read as one: the runtime takes any other for undeclared too, and a
        file must not ask for an id a million digits long."""
        return {name: value for name, value in given.items() if name in _ID_FORMAT and _ID_FORMAT[name](value)}


class SettingInfo(_Strict):
    """What the driver said of one setting of a command, or of one reading:
    enough to find the same thing on another make of device."""

    label: str = ""
    type: str = ""
    min: float | None = None
    max: float | None = None
    #: Whether it takes only the values its driver lists, and those that were used, with their labels.
    listed: bool = False
    values: dict[str, str] = Field(default_factory=dict)
    #: Whether it is what a child entity is called, as a control's live name reads.
    names_it: bool = False


class CommandInfo(_Strict):
    label: str = ""
    settings: dict[str, SettingInfo] = Field(default_factory=dict)
    #: What it changes, as its driver declares: each reading, with the value or ``{setting}`` it is set to.
    sets: dict[str, str | bool | int | float | None] = Field(default_factory=dict)


class DeviceRole(_Strict):
    """One device a collection uses, to be matched to one in the project."""

    name: str
    driver: str = ""
    driver_name: str = ""
    category: str = ""
    commands: list[str] = Field(default_factory=list)
    readings: list[str] = Field(default_factory=list)
    children: dict[str, Children] = Field(default_factory=dict)
    #: What the driver said of each of those commands and readings.
    command_info: dict[str, CommandInfo] = Field(default_factory=dict)
    reading_info: dict[str, SettingInfo] = Field(default_factory=dict)
    #: Which parameters of a command take a zone or channel, and of which type.
    child_params: dict[str, dict[str, str]] = Field(default_factory=dict)
    #: Which of those readings say one, as what is routed to an output, and of which type.
    child_readings: dict[str, str] = Field(default_factory=dict)


class GroupRole(_Strict):
    """One device group a collection's macros command."""

    name: str
    commands: list[str] = Field(default_factory=list)


class OutsideRole(_Strict):
    """One page or control a collection names and does not hold, and the
    controls and macros in it that do."""

    name: str
    used_by: list[str] = Field(default_factory=list)


class CollectionScript(_Strict):
    source: str = Field(max_length=MAX_SCRIPT)
    description: str = ""


class Collection(_Strict):
    id: str = Field(pattern="^[a-f0-9]{32}$", default_factory=lambda: uuid4().hex)
    name: str = Field(min_length=1, max_length=_NAME_MOST)
    description: str = Field(default="", max_length=2000)
    #: Controls lifted off a page, to be placed on another.
    controls: UIPage | None = None
    #: Whole pages, and the dialogs and sub-pages the rest opens.
    pages: list[UIPage] = Field(default_factory=list)
    macros: list[MacroConfig] = Field(default_factory=list)
    variables: list[VariableConfig] = Field(default_factory=list)
    scripts: dict[str, CollectionScript] = Field(default_factory=dict)
    images: dict[str, str] = Field(default_factory=dict)
    #: The themes its pages have for their own, each by its id, but for those that come with OpenAVC.
    themes: dict[str, dict[str, Any]] = Field(default_factory=dict)
    devices: dict[str, DeviceRole] = Field(default_factory=dict)
    groups: dict[str, GroupRole] = Field(default_factory=dict)
    #: Each by its kind and id (``page:lobby``).
    outside: dict[str, OutsideRole] = Field(default_factory=dict)

    def all_pages(self) -> list[UIPage]:
        return [*([self.controls] if self.controls else []), *self.pages]

    def content(self) -> dict[str, Any]:
        """The pieces that go into a project, as plain JSON of their own."""
        return {
            "pages": [page.model_dump(mode="json") for page in self.all_pages()],
            "macros": [macro.model_dump(mode="json") for macro in self.macros],
            "variables": [variable.model_dump(mode="json") for variable in self.variables],
        }


@dataclass
class Opened:
    """A file's collections that can be used, and each one that cannot with why."""

    collections: list[Collection] = field(default_factory=list)
    unusable: list[tuple[str, str]] = field(default_factory=list)


# --- Writing ---


def write_file(collections: list[Collection]) -> bytes:
    """The file, the same bytes for the same collections, a value to a line so
    that a change to one can be read."""
    if len(collections) > MAX_COLLECTIONS:
        raise CollectionUnusable(f"A driver can have up to {MAX_COLLECTIONS} collections.")
    data = {
        "format_version": FORMAT_VERSION,
        "project_format_version": CURRENT_VERSION,
        "saved_with": __version__,
        "collections": [c.model_dump(mode="json", exclude_defaults=True) for c in collections],
    }
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=1)
    raw = (text + "\n").encode()
    if len(raw) > MAX_FILE:
        raise CollectionUnusable("This is over the 4 MB a collection can be. Use fewer or smaller images.")
    return raw


# --- Reading ---


def open_file(raw: bytes) -> Opened:
    """Every collection in a file, each brought up to date and checked."""
    data = _read_json(raw)
    held = data.get("collections")
    if not isinstance(held, list) or len(held) > MAX_COLLECTIONS:
        raise CollectionUnusable("This is not a collections file.")
    version = _project_format(data)
    opened = Opened()
    for entry in held:
        try:
            opened.collections.append(_read_collection(entry, version))
        except CollectionUnusable as error:
            name = entry.get("name") if isinstance(entry, dict) else None
            opened.unusable.append((str(name or "A collection with no name"), str(error)))
    return opened


def open_one(raw: bytes) -> Collection:
    """The one collection a saved or downloaded file holds."""
    opened = open_file(raw)
    if opened.unusable:
        raise CollectionUnusable(opened.unusable[0][1])
    if len(opened.collections) != 1:
        raise CollectionUnusable("This file holds more than one collection.")
    return opened.collections[0]


def name_in(raw: bytes) -> str:
    """What the collection in a file is called, for one that cannot be used;
    empty when the file does not say."""
    try:
        name = _read_json(raw)["collections"][0]["name"]
    except (CollectionUnusable, LookupError, TypeError):
        return ""
    return name[:_NAME_MOST] if isinstance(name, str) else ""


def _once_each(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("a field is written twice")
    return data


def _refuse_constant(value: str) -> None:
    raise ValueError(f"{value} is not a number")


def _depth(node: Any, limit: int) -> bool:
    """Whether ``node`` nests no deeper than ``limit``."""
    inner = node.values() if isinstance(node, dict) else node if isinstance(node, list) else ()
    return limit > 0 and all(_depth(value, limit - 1) for value in inner)


def _read_json(raw: bytes) -> dict[str, Any]:
    if len(raw) > MAX_FILE:
        raise CollectionUnusable("This file is over the 4 MB a collection can be.")
    try:
        data = json.loads(raw, object_pairs_hook=_once_each, parse_constant=_refuse_constant)
    except (ValueError, RecursionError):
        raise CollectionUnusable("This is not a collections file, or it is damaged.") from None
    if not isinstance(data, dict) or not _depth(data, _MAX_DEPTH):
        raise CollectionUnusable("This is not a collections file.")
    return data


def _project_format(data: dict[str, Any]) -> str:
    """The project format the file was written in, one this release can read."""
    version = data.get("project_format_version")
    known = {CURRENT_VERSION, *(source for source, _target, _step in MIGRATIONS)}
    if data.get("format_version") == FORMAT_VERSION and version in known:
        return str(version)
    release = data.get("saved_with")
    if not isinstance(release, str) or not isinstance(version, str):
        raise CollectionUnusable("This is not a collections file.")
    raise CollectionUnusable(f"This was saved in OpenAVC {release}. Update this system to {release} or later to use it.")


def _read_collection(entry: Any, version: str) -> Collection:
    if not isinstance(entry, dict):
        raise CollectionUnusable("It is damaged.")
    try:
        collection = Collection.model_validate(_up_to_date(entry, version))
    except (ValidationError, AttributeError, KeyError, TypeError, ValueError):
        raise CollectionUnusable("It holds something this release cannot read.") from None
    problem = problem_in(collection)
    if problem:
        raise CollectionUnusable(problem)
    return collection


def _up_to_date(entry: dict[str, Any], version: str) -> dict[str, Any]:
    """The content through the project's own migrations, as a project holding it."""
    if version == CURRENT_VERSION:
        return entry
    entry = copy.deepcopy(entry)
    controls, pages = entry.get("controls"), entry.get("pages") or []
    project = {
        "openavc_version": version,
        "project": {"id": "collection", "name": "Collection"},
        "devices": [{"id": id_, "driver": d.get("driver", ""), "name": d.get("name", id_), "config": {}}
                    for id_, d in (entry.get("devices") or {}).items()],
        "ui": {"pages": [*([controls] if controls else []), *pages]},
        "macros": entry.get("macros") or [], "variables": entry.get("variables") or [],
        "scripts": [], "connections": {},
    }
    project, _changed = migrate_project(project)
    held = project["ui"]["pages"]
    return {
        **entry, "controls": held[0] if controls else None, "pages": held[1:] if controls else held,
        "macros": project["macros"], "variables": project["variables"],
    }
