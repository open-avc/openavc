"""A test changes one of app.state's values through the dict State keeps them in.

pytest 9.2's monkeypatch.setattr takes an instance's old value from its __dict__, and Starlette's
State keeps its values in a dict of its own (State._state). So monkeypatch.setattr on app.state
finds no old value, and its teardown deletes the value instead of putting it back.
monkeypatch.setitem(app.state._state, name, value) and monkeypatch.delitem put it back.
"""

from __future__ import annotations

import re
from pathlib import Path

from starlette.datastructures import State

TESTS = Path(__file__).resolve().parent
# Read across line breaks, and whatever the app is called (app, main.app).
AS_AN_ATTRIBUTE = re.compile(r"monkeypatch\.(?:setattr|delattr)\(\s*[\w.]*app\.state\s*,")


def test_no_test_changes_app_state_as_an_attribute():
    found = []
    for path in sorted(TESTS.rglob("*.py")):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        for match in AS_AN_ATTRIBUTE.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append(f"{path.relative_to(TESTS).as_posix()}:{line}")
    assert found == [], f"use monkeypatch.setitem(app.state._state, ...): {found}"


def test_the_check_sees_a_call_split_over_lines_and_another_name_for_the_app():
    assert AS_AN_ATTRIBUTE.search('monkeypatch.setattr(\n    main.app.state, "run_state", None\n)')
    assert AS_AN_ATTRIBUTE.search('monkeypatch.delattr(app.state, "run_state")')
    assert not AS_AN_ATTRIBUTE.search('monkeypatch.setattr(app.state.policy, "check", f)')


def test_the_state_keeps_its_values_where_the_tests_patch_them():
    state = State()
    state._state["probe"] = 1
    assert state.probe == 1
