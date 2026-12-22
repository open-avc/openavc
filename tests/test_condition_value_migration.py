"""The 0.19.0 step: a condition's value that starts with `$` names a key.

An earlier release compared such a value as text, so a project whose condition
was written to match the text itself takes the other branch from 0.19.0.
Nothing in the project moves: opening it names each condition in the
Programmer's update notice. Every name, page and control here is invented.
"""

from __future__ import annotations

import copy

import pytest

from openavc.core.project_migration import CURRENT_VERSION, migrate_project
from openavc.core.project_update import FOUND, MigrationNotes, UpdateNote


def _project(**parts) -> dict:
    return {
        "openavc_version": "0.18.0",
        "project": {"id": "acme", "name": "Acme"},
        "devices": [], "variables": [], "macros": [],
        "ui": {"settings": {}, "pages": [{"id": "main", "name": "Main", "elements": []}]},
        **parts,
    }


def _macro(steps=(), triggers=()) -> dict:
    return _project(macros=[
        {"id": "price", "name": "Price", "steps": list(steps), "triggers": list(triggers)},
    ])


def _condition(value, operator="eq") -> dict:
    return {"key": "var.label", "operator": operator, "value": value}


def _notes(data: dict) -> list[UpdateNote]:
    """What opening ``data`` notes, having changed nothing in it but the
    format it is written in."""
    before = copy.deepcopy(data)
    notes = MigrationNotes()
    out, migrated = migrate_project(data, notes, repair=False)
    assert migrated
    assert out == {**before, "openavc_version": CURRENT_VERSION}
    return notes.notes


def _said(what: str, value: str) -> str:
    return (
        f"{what} compares with '{value}', which now means the value of the key "
        f"'{value[1:]}'. Before this update it was compared as text. To match the text "
        f"itself, keep it in a variable and name that variable here ('$var.<name>')."
    )


def test_each_condition_in_a_macro_s_steps_is_named_branches_included():
    data = _macro(steps=[
        {"action": "delay", "seconds": 1, "skip_if": _condition("$skip")},
        {"action": "conditional", "condition": _condition("$50", "!="),
         "then_steps": [{"action": "wait_until", "condition": _condition("$then")}],
         "else_steps": [{"action": "delay", "seconds": 1, "skip_if": _condition("$else")}]},
    ])

    assert _notes(data) == [
        UpdateNote(FOUND, _said(what, value), "Macros > Price") for what, value in [
            ("Step 1 (Skip If)", "$skip"),
            ("Step 2 (Conditional)", "$50"),
            ("Step 2, Then step 1 (Wait Until)", "$then"),
            ("Step 2, Else step 1 (Skip If)", "$else"),
        ]
    ]


def test_a_trigger_s_own_value_and_its_conditions_are_named():
    data = _macro(triggers=[{
        "id": "on_label", "type": "state_change", "state_key": "var.label",
        "state_operator": "eq", "state_value": "$own",
        "conditions": [_condition("plain"), _condition("$guard")],
    }])

    assert _notes(data) == [
        UpdateNote(FOUND, _said("The trigger's value", "$own"), "Macros > Price > on_label")
        if value == "$own" else
        UpdateNote(FOUND, _said("Condition 2", value), "Macros > Price > on_label")
        for value in ("$own", "$guard")
    ]


def test_a_control_s_visible_when_is_named_groups_included():
    def label(element_id, visible_when):
        return {"id": element_id, "type": "label", "bindings": {"show": {"visible_when": visible_when}}}

    data = _project(ui={
        "settings": {},
        "pages": [{"id": "main", "name": "Main", "elements": [
            label("one", _condition("$one")),
            label("group", {"all": [_condition("$all"), _condition("text")], "any": [_condition("$any")]}),
        ]}],
        "master_elements": [label("banner", {**_condition("$own"), "all": [_condition("on")]})],
    })

    assert _notes(data) == [
        UpdateNote(FOUND, _said("Visible when", "$one"), "Main > one", "main", "one"),
        UpdateNote(FOUND, _said("Visible when", "$all"), "Main > group", "main", "group"),
        UpdateNote(FOUND, _said("Visible when", "$any"), "Main > group", "main", "group"),
        UpdateNote(FOUND, _said("Visible when", "$own"), "Master Elements > banner", "", "banner"),
    ]


def test_a_dollar_alone_is_said_to_match_nothing():
    (note,) = _notes(_macro(steps=[{"action": "delay", "seconds": 1, "skip_if": _condition("$")}]))
    assert note.message.startswith(
        "Step 1 (Skip If) compares with '$', which now names a key and has none after it, "
        "so there is no value to compare with. Before this update it was compared as text."
    )


@pytest.mark.parametrize("data", [
    _macro(steps=[{"action": "delay", "seconds": 1, "skip_if": _condition("US$")}]),
    _macro(steps=[{"action": "delay", "seconds": 1, "skip_if": _condition(5)}]),
    _macro(steps=[{"action": "delay", "seconds": 1, "skip_if": _condition("$x", "truthy")}]),
    _macro(steps=[{"action": "delay", "seconds": 1, "condition": _condition("$x")}]),
    _macro(steps=[{"action": "device.command", "device": "d", "command": "c", "params": {"value": "$var.x"}}]),
    _macro(triggers=[{"id": "t", "type": "state_change", "state_key": "var.x", "state_value": "$x"}]),
    _macro(triggers=[{"id": "t", "type": "state_change", "state_key": "var.x",
                      "state_operator": "any", "state_value": "$x"}]),
    _macro(triggers=[{"id": "t", "type": "event", "event_pattern": "custom.x",
                      "state_operator": "eq", "state_value": "$x"}]),
], ids=["a dollar later in the text", "a number", "an operator that reads no value",
        "a step that has no condition", "a step's parameter", "a trigger with no operator",
        "a trigger on any change", "another type of trigger"])
def test_what_keeps_its_meaning_is_not_named(data):
    assert _notes(data) == []


@pytest.mark.parametrize("data", [
    _project(macros=None, ui=None),
    _project(macros=["x", {"steps": [None, {"action": "conditional", "condition": "x"}],
                           "triggers": [None, {"type": "state_change", "conditions": "x"}]}]),
    _project(ui={"pages": [{"elements": [{"bindings": {"show": {"visible_when": ["x"]}}}, {"bindings": []}]}]}),
], ids=["nothing", "a macro written by hand", "controls written by hand"])
def test_a_file_the_loader_will_refuse_is_passed_over(data):
    assert _notes(data) == []


def test_a_project_already_in_this_format_is_not_noted():
    """It may hold one somebody wrote as a key."""
    data = {**_macro(steps=[{"action": "delay", "seconds": 1, "skip_if": _condition("$var.wanted")}]),
            "openavc_version": "0.19.0"}
    notes = MigrationNotes()
    migrate_project(data, notes, repair=False)
    assert notes.notes == []
