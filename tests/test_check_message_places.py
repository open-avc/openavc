"""Every message a driver's checks report lands on the place it is about.

``validate_driver_issues`` pairs each message with a path, and the Driver
Builder puts the issue on the tab, and beside the control, that path names.
A check that reports about a place the walk is not standing on hands that
place back with its message; the place is never borrowed from where the walk
happened to stop last, nor cut from the message's own text.
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.drivers.avcdriver_semantic import validate_driver_issues

BASE: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "transport": "tcp",
    "state_variables": {"power": {"type": "boolean", "label": "Power"}},
    "commands": {"noop": {"send": "NOOP\r"}},
}

NOT_TEXT = "is not text. YAML reads"


def _places(definition: dict[Any, Any], needle: str, *, strict: bool) -> list[str]:
    """The path of every error whose message holds ``needle``."""
    return [
        issue["path"]
        for issue in validate_driver_issues({**BASE, **definition}, strict=strict)
        if issue["severity"] == "error" and needle in issue["message"]
    ]


# --- a name YAML read as a boolean or a number ------------------------------
#
# The message is about the map that holds the name, so it lands on that map,
# whichever of the map's other entries the walk read before it.

@pytest.mark.parametrize("definition,place", [
    pytest.param(
        {"state_variables": {"volume": {"type": "integer", "label": "V"},
                             1: {"type": "integer", "label": "One"}}},
        "state_variables",
        id="a variable after a variable",
    ),
    pytest.param(
        {"state_variables": {"power": {"type": "boolean", "label": "Power"},
                             True: {"type": "integer", "label": "On"}}},
        "state_variables",
        id="a variable after one the walk descended into",
    ),
    pytest.param(
        {"commands": {"set": {"send": "S", "params": {"level": {"type": "integer"}}},
                      0: {"send": "Z"}}},
        "commands",
        id="a command after a command with a parameter",
    ),
    pytest.param(
        {"commands": {"noop": {"send": "N"}, 5: {"send": "F"}}},
        "commands",
        id="a command after a command",
    ),
    pytest.param(
        {"commands": {"set": {"send": "S", "params": {
            "level": {"type": "integer", "label": "L"}, True: {"type": "integer"}}}}},
        "commands.set.params",
        id="a parameter after a parameter",
    ),
    pytest.param(
        {"state_variables": {False: {"type": "integer", "label": "Off"},
                             "power": {"type": "boolean", "label": "Power"}}},
        "state_variables",
        id="the first name",
    ),
])
def test_a_name_that_is_not_text_lands_on_its_map(definition, place):
    assert _places(definition, NOT_TEXT, strict=True) == [place]


def test_two_names_that_are_not_text_both_land_on_their_map():
    definition = {"config_schema": {1.5: {"type": "string"}, None: {"type": "string"}}}
    assert _places(definition, NOT_TEXT, strict=True) == ["config_schema", "config_schema"]


# --- a value conversion (scale, offset, unknown) ----------------------------
#
# The conversion check reads every declaration that may carry one, so each
# message lands on the declaration it is about, spelled as the unknown-key
# walk spells the same place.

CONVERSION = "to use scale"


@pytest.mark.parametrize("definition,place", [
    pytest.param(
        {"state_variables": {"power": {"type": "boolean", "label": "Power"},
                             "gain": {"type": "string", "label": "G", "scale": 2}}},
        "state_variables.gain",
        id="a state variable",
    ),
    pytest.param(
        {"child_entity_types": {"zone": {
            "id_format": {"type": "integer", "min": 1, "max": 4},
            "state_variables": {"level": {"type": "string", "label": "L", "scale": 2}},
        }}},
        "child_entity_types.zone.state_variables.level",
        id="a child type's state variable",
    ),
    pytest.param(
        {"commands": {"noop": {"send": "NOOP\r"}, "set": {"send": "SET\r", "params": {
            "level": {"type": "string", "label": "L", "scale": 2}}}}},
        "commands.set.params.level",
        id="a command's parameter",
    ),
])
@pytest.mark.parametrize("strict", [False, True])
def test_a_conversion_lands_on_its_declaration(definition, place, strict):
    assert _places(definition, CONVERSION, strict=strict) == [place]


def _action(params: dict[str, Any]) -> dict[str, Any]:
    return {"id": "go", "label": "Go", "kind": "command", "command": "noop", "params": params}


ON_AN_ACTION = "an action's parameters are not converted"


@pytest.mark.parametrize("strict", [False, True])
def test_a_conversion_on_an_actions_parameter_lands_on_that_parameter(strict):
    definition = {"actions": [_action({"level": {"type": "integer", "label": "L", "scale": 2}})]}
    assert _places(definition, ON_AN_ACTION, strict=strict) == ["actions[0].params.level"]


def test_an_actions_place_counts_the_entries_before_it_that_are_not_actions():
    definition = {"actions": ["go", _action({"level": {"type": "integer", "unknown": [1]}})]}
    assert _places(definition, ON_AN_ACTION, strict=False) == ["actions[1].params.level"]


def test_a_conversion_on_a_parameter_leaves_a_state_variables_own_problem_said():
    """A label that is a number is a shape refusal about the state variable. A
    conversion message about a command's parameter says nothing about it, so
    it does not stand in for it."""
    definition = {
        "state_variables": {"power": {"type": "boolean", "label": 5}},
        "commands": {"noop": {"send": "NOOP\r"}, "set": {"send": "SET\r", "params": {
            "level": {"type": "string", "label": "L", "scale": 2}}}},
    }
    assert "state_variables.power.label" in _places(definition, "", strict=True)


# --- a {name} that resolves to nothing --------------------------------------
#
# The placeholder check reads every template a driver writes, so each message
# lands on the template it was found in, whatever the names on the way there
# hold.

UNRESOLVED = "resolves to nothing"


@pytest.mark.parametrize("definition,place", [
    pytest.param(
        {"commands": {"noop": {"send": "NOOP\r"}, "set": {"send": "SET {levl}\r", "params": {
            "level": {"type": "integer", "label": "L"}}}}},
        "commands.set.send",
        id="a command's send",
    ),
    pytest.param(
        {"commands": {"noop": {"send": "NOOP\r"}, "zone:set": {"send": "SET {levl}\r", "params": {
            "level": {"type": "integer", "label": "L"}}}}},
        "commands.zone:set.send",
        id="a command whose name holds a colon",
    ),
    pytest.param(
        {"polling": {"queries": ["{missing} STA\r"]}},
        "polling.queries[0]",
        id="a poll's query",
    ),
])
@pytest.mark.parametrize("strict", [False, True])
def test_a_placeholder_lands_on_its_template(definition, place, strict):
    assert _places(definition, UNRESOLVED, strict=strict) == [place]


def test_a_python_driver_s_strict_errors_carry_their_places():
    """Both kinds of rule a Python driver is held to, in one list whose tags
    still say which field each message is about."""
    from openavc.drivers.python_info import python_driver_info_issues

    errors = python_driver_info_issues({
        "id": "acme_widget", "name": "Acme Widget", "transport": "tcp",
        "min_platform_version": "one", "push": {"type": "udp_listener", "port": 9000},
        "discovery": "x",
    })
    assert [place for place, _ in zip(errors.tags, errors)] == ["min_platform_version", "discovery"]
    assert len(errors.tags) == len(errors)


# --- a wrong kind beside a problem of its declaration's own -----------------
#
# A message about a whole declaration names one of its fields; a value of the
# wrong kind in another field is a second problem, and both are said at once.

_CONVERTED_TEXT = {"type": "string", "label": 5, "scale": 2}


@pytest.mark.parametrize("definition,place", [
    pytest.param(
        {"state_variables": {"volume": _CONVERTED_TEXT}}, "state_variables.volume",
        id="a state variable",
    ),
    pytest.param(
        {"commands": {"set": {"send": "S{level}", "params": {"level": _CONVERTED_TEXT}}}},
        "commands.set.params.level",
        id="a command's parameter",
    ),
    pytest.param(
        {"child_entity_types": {"zone": {
            "label": "Zone", "id_format": {"type": "integer"},
            "state_variables": {"gain": _CONVERTED_TEXT}}}},
        "child_entity_types.zone.state_variables.gain",
        id="a child's state variable",
    ),
])
def test_a_wrong_kind_is_said_beside_its_declarations_other_problem(definition, place):
    assert _places(definition, "to use scale", strict=True) == [place]
    assert _places(definition, f"{place}.label: must be a string", strict=True) == [f"{place}.label"]


def test_a_wrong_kind_its_declarations_message_already_names_is_said_once():
    """The rule's own message names the field in its own words, so the shape
    walk's sentence about that field is not a second one."""
    definition = {"responses": [{"match": "P", "throttle": "fast", "set": {"power": "true"}}]}
    issues = [
        i["message"] for i in validate_driver_issues({**BASE, **definition}, strict=True)
        if i["severity"] == "error"
    ]
    assert issues == ["Response Rule 1: throttle must be a positive number of seconds"]
