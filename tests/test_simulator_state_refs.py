"""A simulator: section's ``{state.key}`` placeholder: one grammar, one
renderer, and the validator reading it as the simulator fills it.

A template handler's ``respond:`` / ``set_state:`` text and a
``notifications:`` message both name another value the device holds as
``{state.key}``, with an optional format spec (``{state.level:03d}``). The
simulator fills both with ``template_handler``'s renderer, in the device's
own numbers; the validator reads the same token against the keys the built
simulator holds, and predicts a reply or a message with the same renderer,
the same state and the same conversion. Each case is an invented Acme
device.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
import yaml

from openavc.simulator.push_channels import Notice, render_notice
from openavc.simulator.template_handler import InWire, fill
from openavc.simulator.validate import validate_yaml_driver
from openavc.simulator.yaml_auto import YAMLAutoSimulator


def _as_given(_key: str, value: Any) -> Any:
    return value


# ── the token and the renderer ──


@pytest.mark.parametrize(("template", "state", "expected"), [
    ("L{state.level:03d}", {"level": 7}, "L007"),
    ("P{state.power:d}", {"power": True}, "P1"),
    ("P{state.power}", {"power": True}, "PTrue"),
    ("Z{state.zone.1.level}", {"zone.1.level": 40}, "Z40"),
    ("Z{state.zone.1.level:02d}", {"zone.1.level": 4}, "Z04"),
    ("O{state.out-1}", {"out-1": 3}, "O3"),
    # A key holding a colon fills whole before any spec is read off it.
    ("M{state.player.00:11.vol}", {"player.00:11.vol": 5}, "M5"),
    ("M{state.vol:02d}", {"vol": 5, "vol:02d": 9}, "M9"),
    # A key the device does not hold stays as written, spec and all.
    ("X{state.nope} {state.nope:d}", {"level": 1}, "X{state.nope} {state.nope:d}"),
    # A spec that does not apply to the value sends the value as text.
    ("S{state.name:d}", {"name": "abc"}, "Sabc"),
])
def test_a_handler_and_a_notification_fill_the_same_token_alike(template, state, expected):
    assert fill(template, None, state, _as_given) == expected
    assert render_notice(Notice(template, "other", 0), state) == expected


def test_each_value_goes_in_as_the_devices_own_number():
    def to_wire(key: str, value: Any) -> Any:
        return round(value * 100) if key == "level" else value

    state = {"level": -12.5}
    assert fill("L{state.level}", None, state, to_wire) == "L-1250"
    assert render_notice(
        Notice("L{value} {state.level:+d}", "level", to_wire("level", -12.5)),
        InWire(state, to_wire),
    ) == "L-1250 -1250"


def test_a_spec_in_a_set_state_value_reads_back_as_the_devices_number():
    definition = _definition(
        state_variables={"level": {"type": "number", "scale": 0.5, "label": "Level"},
                         "copy": {"type": "number", "scale": 0.5, "label": "Copy"}},
        simulator={
            "initial_state": {"level": 10},
            "command_handlers": [
                {"receive": "COPY", "set_state": {"copy": "{state.level:d}"}},
            ],
        },
    )
    sim = YAMLAutoSimulator("acme_widget", {}, driver_def=definition)
    sim.handle_command(b"COPY\r\n")
    assert sim.state["copy"] == 10


# ── the validator ──


_BASE: dict = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "delimiter": "\\r\\n",
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "level": {"type": "integer", "label": "Level"},
    },
    "commands": {
        "power_on": {"send": "PWR 1\\r\\n"},
        "power_off": {"send": "PWR 0\\r\\n"},
    },
    "responses": [
        {"match": "^PWR (\\d)$", "set": {"power": "$1"}},
    ],
}

_ZONES = {
    "zone": {
        "label": "Zone",
        "id_format": {"type": "integer", "min": 1, "max": 4},
        "state_variables": {
            "level": {"type": "integer", "label": "Level"},
            "mute": {"type": "boolean", "label": "Mute"},
        },
        "instances": {"count": 2},
    },
}


def _definition(**changes) -> dict:
    definition = copy.deepcopy(_BASE)
    definition.update(copy.deepcopy(changes))
    return definition


def _issues(tmp_path, definition: dict, *checks: str) -> list[tuple[str, str, str]]:
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
    result = validate_yaml_driver(path)
    return [(i.severity, i.check, i.message) for i in result.issues if i.check in checks]


def test_a_misspelt_child_reference_is_named(tmp_path):
    definition = _definition(
        child_entity_types=_ZONES,
        simulator={"command_handlers": [
            {"receive": "Z1\\?", "respond": "Z1 {state.zone.1.levle}"},
        ]},
    )
    (issue,) = _issues(tmp_path, definition, "set_state")
    assert issue[0] == "warning"
    assert "{state.zone.1.levle} which is not a state key" in issue[2]


def test_a_childs_value_the_roster_seeds_is_a_state_key(tmp_path):
    definition = _definition(
        child_entity_types=_ZONES,
        simulator={"command_handlers": [
            {"receive": "Z1\\?", "respond": "Z1 {state.zone.1.level} {state.zone.2.level:03d}"},
        ]},
    )
    assert _issues(tmp_path, definition, "set_state") == []


def test_a_child_the_project_adds_is_not_said_to_be_missing(tmp_path):
    """The roster grows with the project's own children, so a child the
    declared instances do not seed may still be there to fill."""
    definition = _definition(
        child_entity_types=_ZONES,
        simulator={"command_handlers": [
            {"receive": "Z4\\?", "respond": "Z4 {state.zone.4.level}"},
        ]},
    )
    assert _issues(tmp_path, definition, "set_state") == []


def test_a_misspelt_reference_with_a_spec_is_named(tmp_path):
    definition = _definition(simulator={"command_handlers": [
        {"receive": "L\\?", "respond": "L{state.levle:03d}"},
    ]})
    (issue,) = _issues(tmp_path, definition, "set_state")
    assert "{state.levle:03d} which is not a state key" in issue[2]


def test_a_scaled_reply_is_predicted_as_the_simulator_sends_it(tmp_path):
    """The simulator sends ``L-1250`` for -12.5 at a scale of 0.01, which the
    driver's anchored rule reads; a prediction of ``L-12.5`` would not."""
    definition = _definition(
        state_variables={"level": {"type": "number", "scale": 0.01, "label": "Level"}},
        responses=[{"match": "^L(-?\\d+)$", "set": {"level": "$1"}}],
        polling={"interval": 5, "queries": ["L?\\r\\n"]},
        commands={},
        simulator={
            "initial_state": {"level": -12.5},
            "command_handlers": [{"receive": "L\\?", "respond": "L{state.level}\\r\\n"}],
        },
    )
    assert _issues(tmp_path, definition, "response_parsing") == []


def test_a_reply_read_after_its_own_write_is_not_judged_on_the_value_before_it(tmp_path):
    """The simulator stores a template's writes before it fills the reply,
    so a reply naming a key its own handler writes is not known here."""
    definition = _definition(
        responses=[{"match": "^L5(\\d)$", "set": {"level": "$1"}}],
        polling={"interval": 5, "queries": ["L?\\r\\n"]},
        commands={},
        simulator={
            "initial_state": {"level": 0},
            "command_handlers": [
                {"receive": "L\\?", "set_state": {"level": "50"}, "respond": "L{state.level}\\r\\n"},
            ],
        },
    )
    assert _issues(tmp_path, definition, "response_parsing") == []


def test_a_bare_childs_boolean_in_a_reply_is_named_and_one_with_a_spec_is_not(tmp_path):
    definition = _definition(
        child_entity_types=_ZONES,
        simulator={"command_handlers": [
            {"receive": "M1\\?", "respond": "M1 {state.zone.1.mute}"},
            {"receive": "M2\\?", "respond": "M2 {state.zone.2.mute:d} {state.power:d}"},
        ]},
    )
    (issue,) = _issues(tmp_path, definition, "type_consistency")
    assert issue[:2] == ("error", "type_consistency")
    assert "{state.zone.1.mute}" in issue[2]


def test_a_scaled_notification_is_rendered_as_the_simulator_sends_it(tmp_path):
    definition = _definition(
        state_variables={"level": {"type": "number", "scale": 0.01, "label": "Level"},
                         "gain": {"type": "number", "scale": 0.01, "label": "Gain"}},
        responses=[{"match": "^L(-?\\d+) G(-?\\d+)$", "set": {"level": "$1", "gain": "$2"}}],
        simulator={
            "initial_state": {"level": -12.5, "gain": 0.5},
            "notifications": {"level": "L{value} G{state.gain}"},
        },
    )
    assert _issues(tmp_path, definition, "notifications") == []


def test_a_notification_naming_a_declared_value_is_rendered_and_judged(tmp_path):
    """``level`` is declared, not seeded: the simulator starts it at 0 and
    sends ``N 0``, which no rule reads."""
    definition = _definition(simulator={"notifications": {"power": "N {state.level}"}})
    (issue,) = _issues(tmp_path, definition, "notifications")
    assert issue[:2] == ("warning", "notifications")
    assert "'N 0'" in issue[2]


def test_a_misspelt_reference_in_a_notification_is_named(tmp_path):
    definition = _definition(simulator={"notifications": {"power": "PWR {state.levle}"}})
    (issue,) = _issues(tmp_path, definition, "notifications")
    assert issue[0] == "warning"
    assert "{state.levle} which is not a state key" in issue[2]
