"""A reply rule's ``set:`` that the runtime never reads is refused where a driver is written.

An OSC rule (``address:``) reads ``mappings:`` alone, and a ``json: true`` rule
with a ``mappings:`` list reads only that list. A ``set:`` on either wrote
nothing and nothing said so. The author's doors refuse it, naming the form the
rule reads; a door that loads a driver says it as a notice, so an installed
driver still loads.
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.drivers.avcdriver_semantic import check_driver_definition, validate_driver_issues
from openavc.drivers.compiled_protocol import compile_driver
from openavc.drivers.driver_model import read_driver

_OSC = (
    "Response Rule 1: set is not read on an OSC rule (address:), so its values are never "
    "stored; write each one in mappings:, as { arg: 0, state: power }"
)
_JSON = (
    "Response Rule 1: set is not read on a json: true rule that has mappings:, so its values are "
    "never stored; move each one into mappings:, as { key: <JSON field>, state: power }"
)


def _definition(rule: dict[str, Any], transport: str) -> dict[str, Any]:
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": transport,
        "state_variables": {
            "power": {"type": "string", "label": "Power"},
            "level": {"type": "integer", "label": "Level"},
        },
        "responses": [rule],
    }


UNREAD = [
    pytest.param({"address": "/a", "set": {"power": "$1"}}, "osc", _OSC, id="osc"),
    pytest.param(
        {"address": "/a", "set": {"power": "on"}, "mappings": [{"arg": 0, "state": "level"}]},
        "osc", _OSC, id="osc-beside-mappings",
    ),
    pytest.param(
        {"json": True, "set": {"power": "a"}, "mappings": [{"state": "level", "key": "b"}]},
        "http", _JSON, id="json-beside-mappings",
    ),
]


@pytest.mark.parametrize("rule, transport, message", UNREAD)
def test_a_set_the_rule_never_reads_is_refused_naming_mappings(rule, transport, message):
    issues = validate_driver_issues(_definition(rule, transport), strict=True)
    assert [(i["path"], i["message"]) for i in issues if i["severity"] == "error"] == [
        ("responses[0]", message)
    ]


@pytest.mark.parametrize("rule, transport, message", UNREAD)
def test_an_installed_driver_with_one_still_loads_and_says_so(rule, transport, message):
    verdict = check_driver_definition(_definition(rule, transport))
    assert verdict.errors == []
    assert verdict.notices == [message]


@pytest.mark.parametrize("rule, transport, _message", UNREAD)
def test_the_runtime_writes_nothing_from_it(rule, transport, _message):
    compiled = compile_driver(read_driver(_definition(rule, transport)), {}, "w1")
    [mappings] = [r[1] for r in compiled.osc_responses] + [r[0] for r in compiled.json_responses]
    assert "power" not in [m["state"] for m in mappings]


@pytest.mark.parametrize("rule, transport", [
    pytest.param({"match": "P(.)", "set": {"power": "$1"}}, "tcp", id="text"),
    pytest.param(
        {"match": "P(.)L(.)", "set": {"power": "$1"}, "mappings": [{"group": 2, "state": "level"}]},
        "tcp", id="text-beside-mappings",
    ),
    pytest.param({"json": True, "set": {"power": "a"}}, "http", id="json"),
    pytest.param({"json": True, "set": {"power": "a"}, "mappings": []}, "http", id="json-empty-mappings"),
    pytest.param(
        {"json": True, "set": {}, "mappings": [{"state": "level", "key": "b"}]}, "http",
        id="json-empty-set",
    ),
    pytest.param({"address": "/a", "mappings": [{"arg": 0, "state": "level"}]}, "osc", id="osc-mappings"),
])
def test_a_set_that_is_read_or_holds_nothing_passes(rule, transport):
    verdict = check_driver_definition(_definition(rule, transport), strict=True)
    assert verdict.errors == []
