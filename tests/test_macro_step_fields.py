"""What each built-in macro step takes: one table, and every reader held to it.

``macro_validation.STEP_FIELDS`` names each built-in step's fields with what
each holds, whether the step needs it, its default and its bound. The step
list the validator accepts and the required fields it checks are read from it,
the project model declares every field it names, and the lint reports a value
the step cannot use.

The Ask for Help step's message, urgency and cooldown are the case this was
written for: they rode undeclared on the step, so a misspelled urgency or a
cooldown of ``"abc"`` saved, validated clean, and the cooldown then failed the
step every time it ran.
"""

from __future__ import annotations

import math
import typing

import pytest

from openavc.cloud.protocol import vocabulary
from openavc.core.macro_validation import (
    BUILTIN_STEP_ACTIONS,
    STEP_FIELDS,
    STEP_REQUIRED_FIELDS,
    StepKind,
    macro_issues,
    validate_macro_step,
)
from openavc.core.project_loader import MacroStep, choice_rule
from openavc.core.state_store import DOOR_READONLY_PREFIXES, platform_key_sentence

HELP = "help.request"

#: The required fields as the validator listed them before the table.
REQUIRED_BEFORE = {
    "device.command": ("device", "command"),
    "group.command": ("group", "command"),
    "delay": ("seconds",),
    "state.set": ("key",),
    "macro": ("macro",),
    "event.emit": ("event",),
    "conditional": ("condition",),
    "wait_until": ("condition",),
    "ui.navigate": ("page",),
    "ui.subpage": ("container", "page"),
}


def _issues(**fields) -> list[dict]:
    return macro_issues([{"action": HELP, **fields}], [])


def _messages(**fields) -> list[str]:
    return [issue["message"] for issue in _issues(**fields)]


# --- the table ----------------------------------------------------------------


def test_the_steps_the_validator_accepts_are_the_tables():
    assert BUILTIN_STEP_ACTIONS == frozenset(STEP_FIELDS)


def test_the_required_fields_are_read_from_the_table():
    assert STEP_REQUIRED_FIELDS == REQUIRED_BEFORE


def test_the_model_declares_every_field_the_table_names():
    undeclared = sorted(
        f"{action}.{field.name}"
        for action, fields in STEP_FIELDS.items()
        for field in fields
        if field.name not in MacroStep.model_fields
    )
    assert undeclared == []


def test_a_fixed_choice_is_the_words_the_model_declares():
    for action, fields in STEP_FIELDS.items():
        for field in fields:
            if field.kind == "word":
                assert field.choices == choice_rule(MacroStep, field.name).words, f"{action}.{field.name}"


def test_ask_for_help_takes_a_message_an_urgency_and_a_cooldown():
    fields = {field.name: field for field in STEP_FIELDS[HELP]}
    assert set(fields) == {"message", "severity", "cooldown"}
    assert fields["message"].default == "Someone asked for help"
    assert fields["message"].most == 500
    assert fields["severity"].default == "warning"
    assert fields["cooldown"].default == 300


def test_the_urgency_is_one_an_alert_carries():
    """The step's urgency goes out as the alert's severity, so its words are the
    alert's, and a word the alert does not carry is sent as the default."""
    rule = choice_rule(MacroStep, "severity")
    assert rule.words == vocabulary("alert_severities")
    assert rule.otherwise == "warning"


# --- the model ----------------------------------------------------------------


def test_the_three_fields_are_declared_not_carried_as_extras():
    step = MacroStep(action=HELP, message="Lecture Hall 2 needs someone", severity="critical", cooldown=60)
    assert step.model_extra == {}
    assert (step.message, step.severity, step.cooldown) == ("Lecture Hall 2 needs someone", "critical", 60)


#: Values a project could hold before these fields were declared. Each still
#: loads, and is written back as it was.
HELD = [
    {"severity": "nonsense"},
    {"severity": "error"},
    {"severity": 5},
    {"severity": ""},
    {"cooldown": "abc"},
    {"cooldown": "300"},
    {"cooldown": -5},
    {"cooldown": True},
    {"cooldown": [1]},
    {"message": 5},
    {"message": "x" * 600},
    {"message": {"text": "help"}},
]


@pytest.mark.parametrize("held", HELD, ids=repr)
def test_any_value_a_project_held_still_loads_and_is_written_back(held):
    step = MacroStep(action=HELP, **held)
    dumped = step.model_dump(mode="json")
    for name, value in held.items():
        assert dumped[name] == value


def test_a_misspelled_field_still_rides_along():
    step = MacroStep(action=HELP, messge="x")
    assert step.model_extra == {"messge": "x"}
    assert _issues(messge="x") == []


# --- what Validate says ---------------------------------------------------------


@pytest.mark.parametrize("word", ["info", "warning", "error", "critical", None])
def test_an_urgency_an_alert_carries_is_not_reported(word):
    assert _issues(severity=word) == []


@pytest.mark.parametrize("word", ["nonsense", "Warning", "", 5])
def test_an_urgency_an_alert_does_not_carry_is_reported(word):
    assert _messages(severity=word) == [
        "help.request 'severity' must be 'info', 'warning', 'error' or 'critical'",
    ]


@pytest.mark.parametrize("seconds", [0, 300, 2.5, None])
def test_a_cooldown_in_seconds_is_not_reported(seconds):
    assert _issues(cooldown=seconds) == []


@pytest.mark.parametrize("seconds", ["abc", "300", -5, True, math.inf, math.nan, [1]], ids=repr)
def test_a_cooldown_that_is_no_number_of_seconds_is_reported(seconds):
    assert _messages(cooldown=seconds) == ["help.request 'cooldown' must be a non-negative number"]


@pytest.mark.parametrize("text", ["", "Lecture Hall 2 needs someone", "x" * 600, None])
def test_a_message_in_words_is_not_reported(text):
    assert _issues(message=text) == []


@pytest.mark.parametrize("held", [5, {"text": "help"}, ["help"]], ids=repr)
def test_a_message_that_is_not_text_is_reported(held):
    assert _messages(message=held) == ["help.request 'message' must be text"]


def test_a_finding_is_placed_on_the_step():
    (issue,) = _issues(severity="nonsense")
    assert (issue["scope"], issue["index"], issue["action"]) == ("step", 0, HELP)
    assert not issue.get("warning")


def test_the_ai_is_refused_a_step_it_wrote_wrong():
    assert validate_macro_step({"action": HELP, "cooldown": "abc"}, "steps[2]") == [
        "steps[2]: help.request 'cooldown' must be a non-negative number",
    ]


def test_a_step_inside_a_branch_is_read_too():
    issues = macro_issues([{
        "action": "conditional", "condition": {"key": "var.x", "operator": "truthy"},
        "then_steps": [{"action": HELP, "severity": "loud"}],
    }], [])
    assert [(i["path"], i["message"]) for i in issues] == [(
        "steps[0].then_steps[0]",
        "help.request 'severity' must be 'info', 'warning', 'error' or 'critical'",
    )]


def test_the_other_steps_say_what_they_said_before():
    """The sentences the checks read from the table are the ones they wrote."""
    cases = [
        ({"action": "delay", "seconds": -1}, "delay 'seconds' must be a non-negative number"),
        ({"action": "delay", "seconds": "5"}, "delay 'seconds' must be a non-negative number"),
        (
            {"action": "wait_until", "condition": {"key": "var.x", "operator": "truthy"}, "timeout": -1},
            "wait_until 'timeout' must be a non-negative number or null",
        ),
        (
            {"action": "wait_until", "condition": {"key": "var.x", "operator": "truthy"},
             "timeout": 5, "on_timeout": "stop"},
            "wait_until 'on_timeout' must be 'fail' or 'continue'",
        ),
    ]
    for step, sentence in cases:
        assert [i["message"] for i in macro_issues([step], [])] == [sentence], step
    assert macro_issues([{
        "action": "wait_until", "condition": {"key": "var.x", "operator": "truthy"}, "timeout": None,
    }], []) == []


def test_every_field_holds_a_kind_the_table_knows():
    known = set(typing.get_args(StepKind))
    unknown = sorted(
        f"{action}.{field.name}: {field.kind}"
        for action, fields in STEP_FIELDS.items()
        for field in fields
        if field.kind not in known
    )
    assert unknown == []


def test_a_set_variable_step_refuses_the_keys_its_picker_leaves_out():
    """The macro editor's picker leaves out the key prefixes the table says
    the step refuses, so a key it offers is never one the step refuses."""
    refuses = {field.name: field.refuses for field in STEP_FIELDS["state.set"]}["key"]
    assert set(refuses) == set(DOOR_READONLY_PREFIXES)
    assert all(platform_key_sentence(f"{prefix}anything") for prefix in refuses)
    assert platform_key_sentence("var.anything") is None
