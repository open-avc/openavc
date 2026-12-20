"""A {value, label} choice, as the simulator validator reads it.

An enum's choice may carry a label, which names it in pickers while the value
is what the device reports. A simulated notification keyed by that value, and
an initial state set to it, are one of the enum's values; the validator reads
the choice by its value (``declared_names.declared_enum_values``), never the
pair as text. An invented device (Acme) throughout.
"""

from __future__ import annotations

import yaml

from openavc.simulator.validate import validate_yaml_driver

DRIVER = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "delimiter": "\\r\\n",
    "state_variables": {
        "front_lock": {
            "type": "enum",
            "label": "Front Panel Lock",
            "values": [{"value": "on", "label": "Locked"}, {"value": "off", "label": "Unlocked"}],
        },
    },
    "commands": {"lock_query": {"send": "LOCK?\\r\\n"}},
    "responses": [{"match": "^LOCK (on|off)$", "set": {"front_lock": "$1"}}],
    "simulator": {
        "initial_state": {"front_lock": "off"},
        "notifications": {"front_lock": {"on": "LOCK on\\r\\n", "off": "LOCK off\\r\\n"}},
    },
}


def _messages(tmp_path, definition) -> list[str]:
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition, sort_keys=False), encoding="utf-8")
    return [issue.message for issue in validate_yaml_driver(path).issues]


def test_a_labeled_choice_is_one_of_the_enum_values(tmp_path):
    said = _messages(tmp_path, DRIVER)
    assert not [m for m in said if "enum values" in m], said


def test_a_value_the_enum_does_not_have_is_still_said(tmp_path):
    definition = yaml.safe_load(yaml.safe_dump(DRIVER))
    definition["simulator"]["initial_state"]["front_lock"] = "partial"
    said = _messages(tmp_path, definition)
    assert any("initial value 'partial' not in enum values: ['on', 'off']" in m for m in said), said
