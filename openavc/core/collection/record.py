"""What one add of a collection brought, kept in the project
(``added_collections``): each part with a mark of what it was, so that a part
somebody has changed since is known, and what it still waits for.

A control's place on a page is not part of the control. Everything on a page
that came whole, its arrangement included, is part of that page.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Set
from typing import Any, TypeVar

from pydantic import BaseModel

from openavc.core.collection.add import Added
from openavc.core.collection.choice import Check
from openavc.core.collection.file import Collection
from openavc.core.collection.page import without
from openavc.core.collection.names import CONTROL, IMAGE, MACRO, PAGE, SCRIPT, THEME, VARIABLE, Part, in_words
from openavc.core.collection.refs import References
from openavc.core.collection.room import Room
from openavc.core.project_loader import AddedCollection, ProjectConfig

_Held = TypeVar("_Held", bound=BaseModel)


def record_of(room: Room, id_: str, collection: Collection, added: Added) -> AddedCollection:
    """The record of an add of ``collection`` that is in the room's project now."""
    in_project = {PAGE: added.pages, CONTROL: _apart(room, added), MACRO: added.macros, VARIABLE: added.variables}
    marks = {
        **{kind: {id_: mark(set_in(room, Part(kind, id_))) for id_ in ids} for kind, ids in in_project.items()},
        SCRIPT: {file.removesuffix(".py"): mark(source) for file, source in added.scripts.items()},
        IMAGE: {file: mark(data) for file, data in added.images.items()},
        THEME: {id_: mark(theme) for id_, theme in added.themes.items()},
    }
    return AddedCollection(
        id=id_, name=collection.name, collection=collection.id, parts={kind: held for kind, held in marks.items() if held}, waiting=added.wanted,
        made_for=added.made_for, to_check=as_kept([*added.unsure.values(), *added.to_check]),
    )


#: Set on what a person has said they looked at. It stays in the record, so that saying so can be undone.
DONE = "done"


def as_kept(checks: Iterable[Check]) -> list[dict[str, str]]:
    """What a person has to look at, as the project keeps it."""
    return [{name: value for name, value in one._asdict().items() if value} for one in checks]


def _apart(room: Room, added: Added) -> list[str]:
    """The controls that came in by themselves, not on a page that came whole."""
    whole = [page for page in room.project.ui.pages if page.id in added.pages]
    on_whole = {element.id for page in whole for element in page.elements}
    return [id_ for id_ in added.controls if id_ not in on_whole]


def parts_of(record: AddedCollection) -> list[Part]:
    return [Part(kind, id_) for kind, ids in record.parts.items() for id_ in ids]


def read_parts(room: Room, parts: Iterable[Part], walk: References) -> None:
    """Give ``walk`` each of ``parts``, as the project has it now, and of a
    script only the functions that are parts of their own."""
    read = {PAGE: walk.page, CONTROL: walk.control, MACRO: walk.macro, VARIABLE: walk.variable}
    wanted = list(parts)
    for kind, held in [(part.kind, content(room, part)) for part in wanted if part.kind in read]:
        if held is not None:
            read[kind](held)
    for script, names in _functions(room, wanted).items():
        room.read_script(script, walk, names if all(names) else ())


def _functions(room: Room, parts: list[Part]) -> dict[str, list[str]]:
    """The functions named of each script the project has, one with no name being all of it."""
    found: dict[str, list[str]] = {}
    for script, _, function in (part.id.partition(":") for part in parts if part.kind == SCRIPT):
        found.setdefault(script, []).append(function)
    return {script: names for script, names in found.items() if script in room.scripts}


def is_changed(room: Room, record: AddedCollection, part: Part) -> bool:
    """Whether somebody has changed a part that is still here since it came in."""
    return mark(set_in(room, part)) != record.parts[part.kind][part.id]


def unchanged(room: Room, record: AddedCollection) -> list[Part]:
    """The parts that are as they came in."""
    return [part for part in parts_of(record) if not is_changed(room, record, part)]


def mark_again(room: Room, record: AddedCollection, parts: Iterable[Part], scripts: Mapping[str, str]) -> None:
    """Take ``parts`` as they are now for what the add brought, a script by its source in ``scripts``."""
    for part in parts:
        held = scripts.get(part.id) if part.kind == SCRIPT else None
        record.parts[part.kind][part.id] = mark(held if held is not None else set_in(room, part))


def rewritten(walk: Callable[[dict[str, Any]], None], held: _Held) -> _Held:
    """A piece of the project with the names in it that ``walk`` writes."""
    data = held.model_dump(mode="json")
    walk(data)
    return type(held).model_validate(data)


def mark(held: Any) -> str:
    """A short word for some content, another one for any other content."""
    if isinstance(held, str):
        held = held.replace("\r\n", "\n").encode("utf-8", "surrogateescape")
    if not isinstance(held, bytes):
        held = json.dumps(held, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(held).hexdigest()[:16]


def set_in(room: Room, part: Part) -> Any:
    """A part as :func:`content` has it, with nothing that was left out of it:
    a later version's new setting, at its default, is no change of anybody's."""
    if part.kind in (SCRIPT, IMAGE, THEME):
        return content(room, part)
    held = _found(room, part)
    return None if held is None else what_is_set(held)


def what_is_set(held: BaseModel) -> Any:
    return _without_empty(held.model_dump(mode="json", exclude_defaults=True))


def _without_empty(held: Any) -> Any:
    """Some content with no field in it that is empty, which says no more than one left out."""
    if isinstance(held, dict):
        return {name: _without_empty(inner) for name, inner in held.items() if inner not in (None, "", [], {})}
    return [_without_empty(inner) for inner in held] if isinstance(held, list) else held


def content(room: Room, part: Part) -> Any:
    """A part as the project holds it now, None when it is gone."""
    if part.kind == SCRIPT:
        return room.files.script(part.id)
    if part.kind == IMAGE:
        return room.files.image(part.id)
    if part.kind == THEME:
        return room.files.themes().get(part.id)
    found = _found(room, part)
    return found.model_dump(mode="json") if found is not None else None


def _found(room: Room, part: Part) -> Any:
    return next((held for held in _held(room, part.kind) if held.id == part.id), None)


def _held(room: Room, kind: str) -> list[Any]:
    project = room.project
    return {
        CONTROL: [element for page in project.ui.pages for element in page.elements],
        PAGE: project.ui.pages, MACRO: project.macros, VARIABLE: project.variables,
    }[kind]


def drop(project: ProjectConfig, parts: Set[Part]) -> None:
    """The project without some parts, and no arrangement naming their controls."""
    def left(kind: str, held: list[Any]) -> list[Any]:
        return [item for item in held if Part(kind, item.id) not in parts]

    controls = {part.id for part in parts if part.kind == CONTROL}
    project.ui.pages = [without(page, controls) for page in left(PAGE, project.ui.pages)]
    project.macros, project.variables = left(MACRO, project.macros), left(VARIABLE, project.variables)
    project.scripts = left(SCRIPT, project.scripts)


def words(room: Room, part: Part) -> str:
    """A part as a person knows it."""
    if part.kind == SCRIPT:
        return f"{part.id}.py"
    held = content(room, part) if part.kind != IMAGE else None
    if held is None:
        return part.id
    return in_words(held) if part.kind == CONTROL else held.get("name") or held.get("label") or part.id
