"""A collection: anything a programmer would like to have ready-made, and THE
file it is kept in.

One format for every place a collection lives: saved on a system, downloaded,
in the cloud, and beside a driver (``<driver file>_collections.json``). A file
holds one or more. Each stands alone, complete, with no tie to another.

A collection's content keeps the ids it was saved with, and its script the
names in it: they are only names here, given new ones when it is added to a
project (``core/collection_add``). What it needs of a project is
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
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from openavc.core.collection_images import unpack
from openavc.core.collection_script_part import ScriptUnreadable, parse
from openavc.core.macro_validation import BUILTIN_STEP_ACTIONS
from openavc.core.project_loader import MacroConfig, MacroStep, UIPage, VariableConfig
from openavc.core.project_migration import CURRENT_VERSION, MIGRATIONS, migrate_project
from openavc.ui.matrix_model import crosspoints
from openavc.ui.page_structure import page_issues, refusal
from openavc.utils.paths import is_safe_script_filename
from openavc.version import __version__

FORMAT_VERSION = 1
MAX_FILE = 4 * 1024 * 1024
MAX_COLLECTIONS = 32
MAX_CONTROLS = 512
#: The most of each other kind.
MAX_OF_EACH = 512
#: Every matrix's sources times its outputs, together: one of 128 by 128.
MAX_CROSSPOINTS = 128 * 128
MAX_SCRIPT = 128 * 1024
_MAX_DEPTH = 64
#: Controls something outside the project's own content draws, and what does.
DRAWN_ELSEWHERE = {"plugin": "a plugin draws it", "custom": "it is custom HTML"}

#: The page a lifted selection sits on, in the file only.
SELECTION_PAGE = "controls"


class CollectionUnusable(ValueError):
    """A collection or a file that cannot be used, in a sentence for a person."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)


class Children(_Strict):
    """The zones or channels of one type a collection names, as state keys
    spell them, each with the name it had."""

    id_format: dict[str, Any] = Field(default_factory=dict)
    used: dict[str, str] = Field(default_factory=dict)
    #: Those only picked from, as a matrix's rows are, which uses none of them up.
    picked: list[str] = Field(default_factory=list)
    #: Why these stay the ones it was saved with, or empty when they are chosen on adding.
    fixed: str = ""


class DeviceRole(_Strict):
    """One device a collection uses, to be matched to one in the project."""

    name: str
    driver: str = ""
    driver_name: str = ""
    commands: list[str] = Field(default_factory=list)
    readings: list[str] = Field(default_factory=list)
    children: dict[str, Children] = Field(default_factory=dict)
    #: Which parameters of a command take a zone or channel, and of which type.
    child_params: dict[str, dict[str, str]] = Field(default_factory=dict)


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
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    #: Controls lifted off a page, to be placed on another.
    controls: UIPage | None = None
    #: Whole pages, and the dialogs and sub-pages the rest opens.
    pages: list[UIPage] = Field(default_factory=list)
    macros: list[MacroConfig] = Field(default_factory=list)
    variables: list[VariableConfig] = Field(default_factory=list)
    scripts: dict[str, CollectionScript] = Field(default_factory=dict)
    images: dict[str, str] = Field(default_factory=dict)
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
    """The file, the same bytes for the same collections."""
    data = {
        "format_version": FORMAT_VERSION,
        "project_format_version": CURRENT_VERSION,
        "saved_with": __version__,
        "collections": [c.model_dump(mode="json", exclude_defaults=True) for c in collections],
    }
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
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


def problem_in(collection: Collection) -> str | None:
    """Why a collection cannot be used, None when it can. The one check every
    door asks: saving, opening, a driver's file and the catalog."""
    if not any((collection.all_pages(), collection.macros, collection.scripts)):
        return "There is nothing in it."
    return (
        _too_much(collection) or _repeated_name(collection) or _bad_script_name(collection) or _not_its_own(collection)
        or _unknown_step(collection)
        or refusal(page_issues(collection.all_pages())) or _file_problem(collection)
    )


def _too_much(collection: Collection) -> str | None:
    controls = [element for page in collection.all_pages() for element in page.elements]
    if len(controls) > MAX_CONTROLS:
        return f"It holds more than {MAX_CONTROLS} controls."
    counts = {
        "pages": collection.pages, "macros": collection.macros, "variables": collection.variables,
        "scripts": collection.scripts, "images": collection.images,
        "triggers": [trigger for macro in collection.macros for trigger in macro.triggers],
    }
    most = next((kind for kind, held in counts.items() if len(held) > MAX_OF_EACH), None)
    if most:
        return f"It holds more than {MAX_OF_EACH} {most}."
    if sum(crosspoints(element.matrix_config) for element in controls) > MAX_CROSSPOINTS:
        return "Its matrices have more sources and outputs than a panel can draw."
    return None


def _not_its_own(collection: Collection) -> str | None:
    """Something no collection is saved with: a file made by hand could hold
    code from outside it, and let that code use the space's devices."""
    pages = collection.all_pages()
    controls = [element for page in pages for element in page.elements]
    if any(page.render_mode == "custom" or page.custom_file for page in pages) or any(c.type in DRAWN_ELSEWHERE for c in controls):
        return "It holds custom HTML or a plugin's control, which a collection cannot hold."
    if any(held.grant is not None for held in (*pages, *controls)):
        return "It gives a control access to devices, which a collection cannot do."
    return None


def _bad_script_name(collection: Collection) -> str | None:
    bad = next((name for name in collection.scripts if not is_safe_script_filename(f"{name}.py")), None)
    return f"Its script {bad} has a name OpenAVC cannot use." if bad is not None else None


def _repeated_name(collection: Collection) -> str | None:
    """Two of one kind under one name. A file's name is one whatever its case."""
    kinds = (
        [macro.id for macro in collection.macros], [variable.id for variable in collection.variables],
        [page.id for page in collection.pages], [name.casefold() for name in collection.images],
        [name.casefold() for name in collection.scripts],
    )
    twice = next((name for names in kinds for name, times in Counter(names).items() if times > 1), None)
    return f"It holds two things named {twice}." if twice else None


def _unknown_step(collection: Collection) -> str | None:
    used = {action for macro in collection.macros for action in _actions(macro.steps)}
    unknown = sorted(used - BUILTIN_STEP_ACTIONS)
    return f"It uses the macro step {unknown[0]}, which this version of OpenAVC does not have." if unknown else None


def _actions(steps: list[MacroStep] | None) -> Iterator[str]:
    for step in steps or ():
        yield step.action
        yield from _actions(step.then_steps)
        yield from _actions(step.else_steps)


def _file_problem(collection: Collection) -> str | None:
    try:
        for name, text in collection.images.items():
            unpack(name, text)
        for name, script in collection.scripts.items():
            parse(script.source)
    except ScriptUnreadable:
        return f"Its script {name} is not valid Python."
    except ValueError as error:
        return str(error)
    return None
