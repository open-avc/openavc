"""The macro editor offers exactly the steps the runtime runs.

``STEP_TYPES`` in the IDE's ``macroHelpers.ts`` is the list both Add Step
menus draw from, ``macro_validation.BUILTIN_STEP_ACTIONS`` is the list the
validator and the AI accept, and ``MacroSteps.STEP_HANDLERS`` is what the
runtime actually runs. They are three copies of one fact. A step the runtime
has and the editor lacks can only be written by hand, and a step the editor
offers or the validator accepts that the runtime lacks saves and then fails on
every run as an unknown action.

Reading TypeScript with a regex is coarse on purpose: it fails loud when the
array's shape changes, and the fix is then to teach the parse.

What each step takes is held the other way round: the editor reads it from
the server's table (``macro_validation.STEP_FIELDS``, generated into
``projectValues.gen.ts`` and pinned by ``test_project_values_generated.py``),
and ``macroHelpers.stepFields.test.ts`` holds each Add Step entry's starting
fields to it.
"""

from __future__ import annotations

import re
from pathlib import Path

from openavc.core.macro_steps import MacroSteps
from openavc.core.macro_text import _ANNOUNCED
from openavc.core.macro_validation import BUILTIN_STEP_ACTIONS

OPENAVC_ROOT = Path(__file__).resolve().parents[1]
MACRO_HELPERS = (
    OPENAVC_ROOT / "openavc" / "web" / "programmer" / "src" / "components" / "macros"
    / "macroHelpers.ts"
)

_ARRAY = re.compile(r"export const STEP_TYPES: StepTypeInfo\[\] = \[(.*?)\n\];", re.S)
# An entry's own `action:` sits at four spaces; a `defaults` object repeats it
# deeper inside the same entry.
_ACTION = re.compile(r'^    action: "([^"]+)",$', re.M)


def _editor_step_actions() -> list[str]:
    match = _ARRAY.search(MACRO_HELPERS.read_text(encoding="utf-8"))
    assert match, "STEP_TYPES array not found in macroHelpers.ts; teach the parse"
    actions = _ACTION.findall(match.group(1))
    assert actions, "no entries parsed out of STEP_TYPES; teach the parse"
    return actions


def test_the_editor_offers_every_step_the_runtime_runs() -> None:
    actions = _editor_step_actions()
    assert len(actions) == len(set(actions)), f"a step is listed twice: {actions}"
    assert set(actions) == set(BUILTIN_STEP_ACTIONS), (
        f"editor only: {sorted(set(actions) - BUILTIN_STEP_ACTIONS)}; "
        f"runtime only: {sorted(BUILTIN_STEP_ACTIONS - set(actions))}"
    )


def test_the_runtime_runs_every_step_the_validator_accepts() -> None:
    runs = set(MacroSteps.STEP_HANDLERS)
    assert runs == set(BUILTIN_STEP_ACTIONS), (
        f"runtime only: {sorted(runs - BUILTIN_STEP_ACTIONS)}; "
        f"validator only: {sorted(BUILTIN_STEP_ACTIONS - runs)}"
    )


def test_every_step_the_runtime_runs_has_its_own_announcement() -> None:
    """A step missing from the announcements would show its bare action name
    while it runs."""
    assert set(_ANNOUNCED) == set(MacroSteps.STEP_HANDLERS)


def test_every_step_in_the_table_has_a_method() -> None:
    for action, method in MacroSteps.STEP_HANDLERS.items():
        assert callable(getattr(MacroSteps, method, None)), action
