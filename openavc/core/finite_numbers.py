"""THE rule that a project holds no number that is not finite.

A NaN or an infinity anywhere in a project is written to ``project.avc`` as a
bare ``NaN`` or ``Infinity``, which is not JSON: the panel drops the whole UI
it is sent and the Programmer cannot fetch the project, so the space cannot be
opened to fix it. So:

- every project model refuses one (``refuse_non_finite``, run by the models'
  shared base in ``core/project_loader.py``): a declared number, a value inside
  a free-form setting (a control's style, its own settings), or one under a key
  this release does not know. Every door that takes a whole project or a change
  to one validates it there first, so each refuses it, naming where it is;
- every load removes one a project already holds (``drop_non_finite``, run by
  ``core/saved_values.py``), each removal a note at its place;
- the file writer refuses one (``project_loader.project_text``), last of all.

A declared number field is also a ``FiniteFloat``, so text that reads as one
("NaN", "1e999") is refused too, and the generated value table says so.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from pydantic_core import PydanticCustomError

if TYPE_CHECKING:
    from pydantic import BaseModel

    from openavc.core.project_update import MigrationNotes

Path = tuple[Any, ...]


def is_non_finite(value: Any) -> bool:
    return isinstance(value, float) and not math.isfinite(value)


def non_finite_paths(value: Any, path: Path = ()) -> Iterator[Path]:
    """The path to each number in ``value`` that is not finite, in order,
    through dicts and lists. A model inside is not entered: its own
    validation checks it."""
    if is_non_finite(value):
        yield path
    for step, item in _children(value):
        yield from non_finite_paths(item, (*path, step))


def _children(value: Any) -> Iterator[tuple[Any, Any]]:
    """Each (key or index, item) of a dict or list; nothing for anything else."""
    if isinstance(value, dict):
        yield from value.items()
    elif isinstance(value, list | tuple):
        yield from enumerate(value)


def refuse_non_finite(model: BaseModel) -> None:
    """Raise a validation error naming the first value of ``model`` (a field
    or a key it does not declare) that is or holds a number that is not finite."""
    values = {name: getattr(model, name) for name in type(model).model_fields}
    values.update(model.__pydantic_extra__ or {})
    found = next(non_finite_paths(values), None)
    if found is not None:
        raise PydanticCustomError(
            "finite_number", "{where} should be a finite number", {"where": _say_path(found)},
        )


def drop_non_finite(data: dict, notes: MigrationNotes) -> None:
    """Every number in the project dict ``data`` that is not finite, removed,
    so it reads as its default, and then every number field holding text
    that reads as one ("NaN", "1e999"), which the field refuses; each removal
    a note at its place."""
    _drop(data, list(non_finite_paths(data)), notes)
    _drop(data, _number_text_refused(data), notes)


def _number_text_refused(data: dict) -> list[Path]:
    """The path to each declared number field of ``data`` holding text that
    reads as no finite number. A release before this rule read such text as
    a number, and its library import kept the text as it was sent, so a load
    that kept it would not open. Text in a free-form setting is left: only a
    number field refuses it."""
    from pydantic import ValidationError

    from openavc.core.project_loader import ProjectConfig

    try:
        ProjectConfig.model_validate(data)
    except ValidationError as invalid:
        return [
            tuple(error["loc"]) for error in invalid.errors()
            if error["type"] == "finite_number" and isinstance(error.get("input"), str)
            and _holds(data, tuple(error["loc"]), error["input"])
        ]
    return []


def _holds(data: Any, path: Path, value: Any) -> bool:
    """``data`` holds ``value`` at ``path``."""
    for step in path:
        try:
            data = data[step]
        except (KeyError, IndexError, TypeError):
            return False
    return data == value


def _drop(data: dict, paths: list[Path], notes: MigrationNotes) -> None:
    for path in paths:
        location, at, inner = _place(data, path)
        notes.changed(_removed(inner), location, **at)
    for path in reversed(paths):  # a list's later items go first, so each index still holds
        container = data
        for step in path[:-1]:
            container = container[step]
        del container[path[-1]]


def _removed(inner: Path) -> str:
    if not inner:
        return "A value was not a number, so it was removed."
    return f'"{_say_path(inner)}" was not a number, so it now reads as its default.'


def _say_path(path: Path) -> str:
    return ".".join(str(step) for step in path) or "A value"


def _place(data: dict, path: Path) -> tuple[str, dict[str, str], Path]:
    """Where ``path`` is, in the words the Programmer's notice uses: the
    location, the page and element it points the reader to, and the rest of
    the path inside that place."""
    match path:
        case ("ui", "pages", int(page_at), "elements", int(element_at), *inner):
            page = data["ui"]["pages"][page_at]
            element_id = _word(data["ui"]["pages"][page_at]["elements"][element_at], "id")
            return (f"{_page_name(page)} > {element_id}",
                    {"page_id": _word(page, "id"), "element_id": element_id}, tuple(inner))
        case ("ui", "pages", int(page_at), *inner):
            page = data["ui"]["pages"][page_at]
            return f"{_page_name(page)} > page", {"page_id": _word(page, "id")}, tuple(inner)
        case ("ui", "master_elements", int(element_at), *inner):
            element_id = _word(data["ui"]["master_elements"][element_at], "id")
            return f"Master Elements > {element_id}", {"element_id": element_id}, tuple(inner)
        case ("ui", "settings", *inner):
            return "Panel Settings", {}, tuple(inner)
        case ("macros", int(at), *inner):
            return f"Macros > {_named(data['macros'][at])}", {}, tuple(inner)
        case ("monitors", int(at), *inner):
            return f"Monitored Readings > {_word(data['monitors'][at], 'key')}", {}, tuple(inner)
        case (str(section), int(at), *inner) if isinstance(data[section][at], dict):
            return f"{_section(section)} > {_named(data[section][at])}", {}, tuple(inner)
        case (str(section), *inner):
            return _section(section), {}, tuple(inner)
    return "Project", {}, path


def _word(holder: Any, key: str) -> str:
    return str(holder.get(key, "")) if isinstance(holder, dict) else ""


def _named(holder: dict) -> str:
    return _word(holder, "name") or _word(holder, "id")


def _page_name(page: Any) -> str:
    return _word(page, "name") or _word(page, "id")


def _section(key: str) -> str:
    return key.replace("_", " ").capitalize()
