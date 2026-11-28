"""The simulator validator reads a reply with the rule the runtime would choose.

Whether the driver reads what its simulator sends is decided by the running
driver's own rule selection: a json rule reads a body only when its
``require:`` keys are there, its ``only_when:`` gate is open and the body
carries a value it maps; a regex rule takes a line only when its gate is
open. The validator asks that selection, each gate judged against the state
the simulator starts in, so a reply the driver turns away is not counted as
read. The last test holds the validator's verdict to a running driver's on
the same lines. Invented Acme drivers throughout.
"""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.simulator.reply_reading import ReplyRules
from openavc.simulator.validate import validate_yaml_driver

_BASE: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "version": "1.0.0",
    "transport": "tcp",
    "delimiter": "\\r\\n",
    "default_config": {"host": "", "port": 5000},
    "state_variables": {
        "power": {"type": "string", "label": "Power"},
        "mode": {"type": "string", "label": "Mode"},
        "level": {"type": "integer", "label": "Level"},
    },
    "commands": {"power_on": {"send": "PWR ON\\r\\n"}},
}


def _driver(responses: list[dict[str, Any]], **sections: Any) -> dict[str, Any]:
    definition = copy.deepcopy(_BASE)
    definition["responses"] = responses
    definition.update(sections)
    return definition


def _issues(tmp_path: Path, definition: dict[str, Any], check: str) -> list[tuple[str, str]]:
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
    result = validate_yaml_driver(path)
    return [(i.severity, i.message) for i in result.issues if i.check == check]


def _notifying(responses: list[dict[str, Any]], template: str, **initial: Any) -> dict[str, Any]:
    return _driver(
        responses,
        simulator={"initial_state": {"power": "on", **initial}, "notifications": {"power": template}},
    )


def _polled(responses: list[dict[str, Any]], respond: str, **initial: Any) -> dict[str, Any]:
    """A driver polling ``PWR?``, its simulator answering ``respond``."""
    return _driver(
        responses,
        polling={"interval": 5, "queries": [{"send": "PWR?\\r\\n", "query_for": "power"}]},
        simulator={
            "initial_state": {"power": "on", **initial},
            "command_handlers": [{"receive": "PWR\\?", "respond": respond}],
        },
    )


_IGNORED = "which no driver response rule reads"
_UNREAD_ANSWER = "Simulator answers a query this driver polls with a reply no response rule reads"


# --- require: ---------------------------------------------------------------

_REQUIRES_KIND = [{"json": True, "require": "kind", "set": {"power": "power"}}]


def test_a_body_without_the_keys_a_rule_requires_is_one_the_driver_ignores(tmp_path):
    lines = _issues(tmp_path, _notifying(_REQUIRES_KIND, '{"power": "{value}"}'), "notifications")
    assert [severity for severity, message in lines if _IGNORED in message] == ["warning"]


def test_a_body_carrying_the_keys_a_rule_requires_is_read(tmp_path):
    template = '{"kind": "main", "power": "{value}"}'
    lines = _issues(tmp_path, _notifying(_REQUIRES_KIND, template), "notifications")
    assert not [message for _, message in lines if _IGNORED in message]


def test_a_polled_answer_without_the_required_keys_is_an_answer_nothing_reads(tmp_path):
    definition = _polled(_REQUIRES_KIND, '{"power": "{state.power}"}\r\n')
    lines = _issues(tmp_path, definition, "response_parsing")
    assert [severity for severity, message in lines if _UNREAD_ANSWER in message] == ["warning"]


def test_a_body_whose_path_does_not_resolve_is_one_the_driver_ignores(tmp_path):
    rules = [{"json": True, "set": {"power": "status.power"}}]
    lines = _issues(tmp_path, _notifying(rules, '{"status": {}}'), "notifications")
    assert [severity for severity, message in lines if _IGNORED in message] == ["warning"]


# --- only_when: -------------------------------------------------------------

_PRO_ONLY = [{"match": "^PWR (\\w+)$", "only_when": {"key": "mode", "value": "pro"}, "set": {"power": "$1"}}]


def test_an_answer_whose_only_rule_is_shut_in_the_starting_state_is_one_nothing_reads(tmp_path):
    definition = _polled(_PRO_ONLY, "PWR {state.power}\r\n", mode="basic")
    lines = _issues(tmp_path, definition, "response_parsing")
    assert [severity for severity, message in lines if _UNREAD_ANSWER in message] == ["warning"]


def test_an_answer_whose_rule_is_open_in_the_starting_state_is_read(tmp_path):
    definition = _polled(_PRO_ONLY, "PWR {state.power}\r\n", mode="pro")
    assert not [m for _, m in _issues(tmp_path, definition, "response_parsing") if _UNREAD_ANSWER in m]


def test_a_shut_rule_leaves_the_line_to_the_next_rule_that_matches(tmp_path):
    rules = [*_PRO_ONLY, {"match": "^PWR (\\w+)$", "set": {"power": "$1"}}]
    definition = _polled(rules, "PWR {state.power}\r\n", mode="basic")
    assert not [m for _, m in _issues(tmp_path, definition, "response_parsing") if _UNREAD_ANSWER in m]


@pytest.mark.parametrize("key", ["var.room_mode", "device.other_widget.mode", "system.mode"])
def test_a_condition_on_a_key_that_is_not_the_devices_own_is_taken_as_holding(tmp_path, key):
    rules = [{"match": "^PWR (\\w+)$", "only_when": {"key": key, "value": "pro"}, "set": {"power": "$1"}}]
    definition = _polled(rules, "PWR {state.power}\r\n", mode="basic")
    assert not [m for _, m in _issues(tmp_path, definition, "response_parsing") if _UNREAD_ANSWER in m]


def test_a_condition_on_the_devices_own_key_by_its_full_name_is_judged(tmp_path):
    rules = [{"match": "^PWR (\\w+)$", "only_when": {"key": "device.$id.mode", "value": "pro"}, "set": {"power": "$1"}}]
    definition = _polled(rules, "PWR {state.power}\r\n", mode="basic")
    lines = _issues(tmp_path, definition, "response_parsing")
    assert [severity for severity, message in lines if _UNREAD_ANSWER in message] == ["warning"]


def test_a_json_rule_shut_in_the_starting_state_reads_no_notification(tmp_path):
    rules = [{"json": True, "only_when": {"key": "mode", "value": "pro"}, "set": {"power": "power"}}]
    shut = _issues(tmp_path, _notifying(rules, '{"power": "{value}"}', mode="basic"), "notifications")
    opened = _issues(tmp_path, _notifying(rules, '{"power": "{value}"}', mode="pro"), "notifications")
    assert [m for _, m in shut if _IGNORED in m] and not [m for _, m in opened if _IGNORED in m]


def test_a_variable_the_simulator_seeds_is_judged_at_its_starting_value(tmp_path):
    # No initial_state for level: the simulator seeds 0, so a gate on
    # "level at most 16" is open here, where a running driver holds nothing
    # until a reply says.
    rules = [{"match": "^PWR (\\w+)$", "only_when": {"key": "level", "operator": "lte", "value": 16},
              "set": {"power": "$1"}}]
    definition = _polled(rules, "PWR {state.power}\r\n")
    assert not [m for _, m in _issues(tmp_path, definition, "response_parsing") if _UNREAD_ANSWER in m]


def test_a_key_the_simulator_holds_nothing_under_is_taken_as_holding():
    rules = [{"match": "^PWR (\\w+)$", "only_when": {"key": "output.1.input", "value": 3},
              "set": {"power": "$1"}}]
    definition = _driver(rules)
    assert ReplyRules.of(definition, definition["default_config"], {"power": "on"}).reads("PWR on")


@pytest.mark.parametrize(
    "rule",
    [
        {"match": "^PWR (\\w+)$", "set": {"power": "$1"}, "child_set": "junk"},
        {"match": "^PWR (\\w+)$", "set": {"power": "$1"}, "child_set": [None, {"type": "nope", "id": "$9"}]},
        {"match": "^PWR (\\w+)$", "set": {"power": "$1"}, "child_list": "junk"},
        {"match": "^PWR (\\w+)$", "set": {"power": "$1"}, "child_list": {"type": "nope", "element": "("}},
        {"match": "^PWR (\\w+)$", "set": {"power": "$1"}, "throttle": "soon"},
        {"match": "^PWR (\\w+)$", "set": {"power": "$1"}, "only_when": "junk"},
        {"match": "(", "set": {"power": "$1"}},
        {"match": 5, "set": {"power": "$1"}},
        {"json": True, "require": 5, "set": {"power": "power"}},
    ],
)
def test_a_rule_the_checker_refuses_is_read_without_raising(rule):
    definition = _driver([rule])
    ReplyRules.of(definition, definition["default_config"], {"mode": "basic"}).reads("PWR on")


# --- the validator against a running driver ---------------------------------

# Each case: rules, the state the device holds, a line. Every one is asked of
# a running driver and of the validator's reading; the two must agree.
_CASES: list[tuple[str, list[dict[str, Any]], dict[str, Any], str]] = [
    ("regex read", [{"match": "^PWR (\\w+)$", "set": {"power": "$1"}}], {}, "PWR on"),
    ("regex unmatched", [{"match": "^PWR (\\w+)$", "set": {"power": "$1"}}], {}, "LVL 3"),
    ("gate shut", _PRO_ONLY, {"mode": "basic"}, "PWR on"),
    ("gate open", _PRO_ONLY, {"mode": "pro"}, "PWR on"),
    ("gate any", [{"match": "^PWR (\\w+)$", "only_when": {"any": [{"key": "mode", "value": "pro"},
                                                                   {"key": "mode", "operator": "falsy"}]},
                   "set": {"power": "$1"}}], {"mode": "basic"}, "PWR on"),
    ("gate all", [{"match": "^PWR (\\w+)$", "only_when": {"all": [{"key": "mode", "value": "pro"},
                                                                   {"key": "level", "operator": "gt", "value": 2}]},
                   "set": {"power": "$1"}}], {"mode": "pro", "level": 3}, "PWR on"),
    ("shut then open", [*_PRO_ONLY, {"match": "^PWR", "set": {"mode": "seen"}}], {"mode": "basic"}, "PWR on"),
    ("require missing", _REQUIRES_KIND, {}, '{"power": "on"}'),
    ("require carried", _REQUIRES_KIND, {}, '{"kind": "x", "power": "on"}'),
    ("path missing", [{"json": True, "set": {"power": "status.power"}}], {}, '{"status": {}}'),
    ("path read", [{"json": True, "set": {"power": "status.power"}}], {}, '{"status": {"power": "on"}}'),
    ("one wrapped object", [{"json": True, "set": {"power": "power"}}], {}, '[{"power": "on"}]'),
    ("json gate shut", [{"json": True, "only_when": {"key": "mode", "value": "pro"}, "set": {"power": "power"}}],
     {"mode": "basic"}, '{"power": "on"}'),
    ("json then regex", [{"json": True, "require": "kind", "set": {"power": "power"}},
                         {"match": "power", "set": {"mode": "text"}}], {}, '{"power": "on"}'),
    ("after json only", [{"json": True, "set": {"power": "power"}},
                         {"match": "level", "set": {"level": "1"}}], {}, '{"power": "on", "level": 1}'),
]


async def _runtime_reads(definition: dict[str, Any], state: dict[str, Any], line: str) -> bool:
    store = StateStore()
    events = EventBus()
    store.set_event_bus(events)
    cls = create_configurable_driver_class(definition)
    driver = cls("w1", {**definition["default_config"], "host": "127.0.0.1"}, store, events)
    for key, value in state.items():
        driver.set_state(key, value)
    before = driver._parsed_messages
    await driver.on_data_received(line.encode())
    return driver._parsed_messages > before


@pytest.mark.parametrize("name, rules, state, line", _CASES, ids=[c[0] for c in _CASES])
def test_the_validator_reads_a_line_as_a_running_driver_does(name, rules, state, line):
    definition = _driver(rules)
    runtime = asyncio.run(_runtime_reads(definition, state, line))
    validator = ReplyRules.of(definition, definition["default_config"], state).reads(line)
    assert validator == runtime, name


def test_the_cases_cover_both_verdicts():
    verdicts = {
        asyncio.run(_runtime_reads(_driver(rules), state, line)) for _, rules, state, line in _CASES
    }
    assert verdicts == {True, False}


def test_with_no_starting_state_every_gate_is_open():
    definition = _driver(_PRO_ONLY)
    assert ReplyRules.of(definition, definition["default_config"], None).reads("PWR on")
