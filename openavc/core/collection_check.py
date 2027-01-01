"""Whether a collection can be used: THE check every door asks, whether it is
being saved, opened from a file, or came with a driver."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from typing import TYPE_CHECKING

from openavc.core.collection_images import unpack
from openavc.core.collection_script_part import ScriptUnreadable, parse
from openavc.core.collection_themes import theme_problem
from openavc.core.macro_validation import BUILTIN_STEP_ACTIONS
from openavc.core.project_loader import MacroStep, UIElement
from openavc.ui.matrix_model import crosspoints
from openavc.ui.page_structure import page_issues, refusal
from openavc.utils.paths import is_safe_script_filename

if TYPE_CHECKING:
    from openavc.core.collection_file import Collection

MAX_CONTROLS = 512
#: The most of each other kind.
MAX_OF_EACH = 512
#: Every matrix's sources times its outputs, together: one of 128 by 128.
MAX_CROSSPOINTS = 128 * 128
#: Controls something outside the project's own content draws, and what does.
DRAWN_ELSEWHERE = {"plugin": "a plugin draws it", "custom": "it is custom HTML"}


def problem_in(collection: Collection) -> str | None:
    """Why a collection cannot be used, None when it can."""
    if not any((collection.all_pages(), collection.macros, collection.scripts)):
        return "There is nothing in it."
    checks = (_too_much, _repeated_name, _bad_script_name, _not_its_own, _unknown_step, _page_problem, _bad_theme, _file_problem)
    return next((problem for check in checks if (problem := check(collection))), None)


def _controls(collection: Collection) -> list[UIElement]:
    return [element for page in collection.all_pages() for element in page.elements]


def _too_much(collection: Collection) -> str | None:
    controls = _controls(collection)
    if len(controls) > MAX_CONTROLS:
        return f"It holds more than {MAX_CONTROLS} controls."
    counts = {
        "pages": len(collection.pages), "macros": len(collection.macros), "variables": len(collection.variables),
        "scripts": len(collection.scripts), "images": len(collection.images),
        "themes": len(collection.themes),
        "triggers": sum(len(macro.triggers) for macro in collection.macros),
    }
    most = next((kind for kind, count in counts.items() if count > MAX_OF_EACH), None)
    if most:
        return f"It holds more than {MAX_OF_EACH} {most}."
    if sum(crosspoints(element.matrix_config) for element in controls) > MAX_CROSSPOINTS:
        return "Its matrices have more sources and outputs than a panel can draw."
    return None


def _not_its_own(collection: Collection) -> str | None:
    """Something no collection is saved with: a file made by hand could hold
    code from outside it, and let that code use the space's devices."""
    pages, controls = collection.all_pages(), _controls(collection)
    outside = [page for page in pages if page.render_mode == "custom" or page.custom_file]
    if outside or any(element.type in DRAWN_ELSEWHERE for element in controls):
        return "It holds custom HTML or a plugin's control, which a collection cannot hold."
    if any(held.grant is not None for held in (*pages, *controls)):
        return "It gives a control access to devices, which a collection cannot do."
    return None


def _bad_script_name(collection: Collection) -> str | None:
    bad = next((name for name in collection.scripts if not is_safe_script_filename(f"{name}.py")), None)
    return f"Its script {bad} has a name OpenAVC cannot use." if bad is not None else None


def _page_problem(collection: Collection) -> str | None:
    return refusal(page_issues(collection.all_pages()))


def _bad_theme(collection: Collection) -> str | None:
    problems = ((theme.get("name") or id_, theme_problem(id_, theme)) for id_, theme in collection.themes.items())
    return next((f"Its theme {name} cannot be used. {problem}" for name, problem in problems if problem), None)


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
