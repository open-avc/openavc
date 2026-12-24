"""How the checker names a response rule and where it places a pattern's errors.

A message names a rule as the Driver Builder's card does, "Response Rule 2" for
the second one, so the words over a card and the words in it agree. What is
wrong with a rule's pattern is placed at the pattern, which is what marks the
Builder's pattern box; anything else about the rule stays at the rule.
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.drivers.avcdriver_semantic import check_driver_definition, validate_driver_issues

_GOOD = {"match": r"^LVL=(\d+)$", "set": {"level": "$1"}}


def _definition(*rules: Any, **over: Any) -> dict[str, Any]:
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "state_variables": {"level": {"type": "integer", "label": "Level"}},
        "child_entity_types": {
            "zone": {
                "label": "Zone",
                "id_format": {"type": "integer", "min": 1, "max": 8},
                "instances": {"count": 2},
                "state_variables": {"gain": {"type": "integer", "label": "Gain"}},
            },
        },
        "responses": list(rules),
        **over,
    }


def _errors(definition: dict[str, Any]) -> list[tuple[str, str]]:
    return [
        (issue["path"], issue["message"])
        for issue in validate_driver_issues(definition, strict=True)
        if issue["severity"] == "error"
    ]


@pytest.mark.parametrize("pattern, words", [
    (r"(?<n>\d+)", "invalid regex"),
    ("(abc", "invalid regex"),
    ("(a+)+$", "catastrophic backtracking"),
    ("", "missing match or address"),
    (5, "match must be a string, got int"),
], ids=["group python does not read", "unclosed", "backtracking", "blank", "not text"])
def test_what_is_wrong_with_a_pattern_is_placed_at_the_pattern(pattern, words):
    [(path, message)] = _errors(_definition(_GOOD, {"match": pattern, "set": {"level": "7"}}))
    assert path == "responses[1].match"
    assert message.startswith("Response Rule 2: ")
    assert words in message


def test_what_is_wrong_beside_the_pattern_stays_at_the_rule():
    rule = {"match": "(abc", "set": {"level": "7"}, "throttle": 0}
    assert [path for path, _ in _errors(_definition(rule))] == ["responses[0]", "responses[0].match"]


@pytest.mark.parametrize("rule", [
    "not a mapping",
    {**_GOOD, "throttle": 0},
    {**_GOOD, "set": {"levl": "$1"}},
    {**_GOOD, "set": {"level": "$4"}},
    {"json": True, "set": {"level": "a"}, "then_query": ["Q"]},
    {"match": "X", "child_set": [{"type": "zone", "id": 1, "state": {"offline_reason": "broken"}}]},
    {"address": "/a", "set": {"level": "1"}},
], ids=["not a mapping", "throttle", "undeclared", "capture", "then_query", "fault code", "unread set"])
def test_each_check_of_a_rule_counts_it_as_the_builder_s_card_does(rule):
    said = [message for _, message in _errors(_definition(_GOOD, _GOOD, rule)) if message.startswith("Response")]
    assert said
    assert all(message.startswith("Response Rule 3: ") for message in said), said


def test_a_driver_with_one_is_refused_in_the_same_words_where_it_loads():
    definition = _definition({"match": "(abc", "set": {"level": "7"}})
    assert check_driver_definition(definition).errors == [m for _, m in _errors(definition)]
