"""A bare YAML word where a driver file means text is named: put it in quotes.

A driver file is read as YAML 1.1, so a bare ``on``, ``off``, ``yes``, ``no``,
``true`` or ``false`` is a boolean. Where the field holds text or an enum
choice the author meant the word: an enum's ``values:`` entry, the default of
a text or enum entry, and a literal a reply rule's ``set:`` or a command's
``sets:`` writes into a variable that holds text or an enum. There the
runtime's boolean sends the wrong word (``S True`` for ``S on``), so the
author's doors refuse it and a driver already installed still loads, the
problem named on it. A value of the field's own kind (a boolean default on a
boolean, a number among an enum's choices) is what the author meant.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from openavc.drivers.avcdriver_semantic import check_driver_definition, validate_driver_definition
from openavc.drivers.driver_loader import read_driver_file

_QUOTE_IT = "Put it in quotes."


def _widget(**sections: Any) -> dict[str, Any]:
    definition: dict[str, Any] = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "state_variables": {
            "mode": {"type": "string", "label": "Mode"},
            "power": {"type": "enum", "label": "Power", "values": ["on", "off"]},
            "muted": {"type": "boolean", "label": "Muted"},
        },
        "commands": {"noop": {"send": "NOOP\r"}},
    }
    definition.update(sections)
    return definition


def _quote_it(errors: list[str], place: str) -> list[str]:
    return [e for e in errors if e.startswith(f"{place}:") and _QUOTE_IT in e]


_CHANNEL = {"channel": {
    "label": "Channel",
    "id_format": {"type": "integer"},
    "state_variables": {"source": {"type": "enum", "label": "Source", "values": [True, "b"]}},
}}

# Each place a bare word changes meaning, with the definition that holds one.
_NAMED: dict[str, dict[str, Any]] = {
    "state_variables.input.values[0]": {
        "state_variables": {"input": {"type": "enum", "label": "Input", "values": [True, "hdmi"]}},
    },
    "child_entity_types.channel.state_variables.source.values[0]": {"child_entity_types": _CHANNEL},
    "commands.set_state.params.state.values[1]": {"commands": {"set_state": {
        "send": "S {state}\r",
        "params": {"state": {"type": "enum", "values": [True, False]}},
    }}},
    "actions[0].params.state.values[0]": {"actions": [{
        "id": "pick", "label": "Pick", "kind": "command", "command": "noop",
        "params": {"state": {"type": "enum", "values": [True, "auto"]}},
    }]},
    "config_schema.pick.values[0]": {
        "config_schema": {"pick": {"type": "enum", "label": "Pick", "values": [False, "auto"]}},
    },
    "config_schema.presets.columns.kind.values[0]": {"config_schema": {"presets": {
        "type": "table", "label": "Presets",
        "columns": {"kind": {"type": "enum", "label": "Kind", "values": [True, "b"]}},
    }}},
    "device_settings.standby.values[0]": {"device_settings": {"standby": {
        "type": "enum", "label": "Standby", "values": [True, "eco"], "write": {"send": "STBY {value}\r"},
    }}},
    "commands.set_state.params.state.values[0].value": {"commands": {"set_state": {
        "send": "S {state}\r",
        "params": {"state": {"type": "enum", "values": [{"value": True, "label": "On"}, "off"]}},
    }}},
    "commands.set_word.params.word.default": {"commands": {"set_word": {
        "send": "W {word}\r",
        "params": {"word": {"type": "string", "default": False}},
    }}},
    "config_schema.pick.default": {
        "config_schema": {"pick": {"type": "enum", "label": "Pick", "values": ["on", "off"], "default": True}},
    },
    "config_schema.note.default": {"config_schema": {"note": {"type": "text", "label": "Note", "default": True}}},
    "config_schema.pin.default": {"config_schema": {"pin": {"type": "password", "label": "PIN", "default": False}}},
    "commands.set_word.params.untyped.default": {"commands": {"set_word": {
        "send": "W {untyped}\r",
        "params": {"untyped": {"default": True}},
    }}},
    "responses[0].set.mode": {"responses": [{"match": r"M (\w+)", "set": {"mode": True}}]},
    "responses[0].set.power": {"responses": [{"match": r"P (\w+)", "set": {"power": False}}]},
    "commands.power_on.sets.power": {"commands": {"power_on": {"send": "PON\r", "sets": {"power": True}}}},
    "commands.pick_source.sets.source": {
        "child_entity_types": {"channel": {
            "label": "Channel", "id_format": {"type": "integer"},
            "state_variables": {"source": {"type": "string", "label": "Source"}},
        }},
        "commands": {"pick_source": {
            "send": "SRC {ch}\r",
            "params": {"ch": {"type": "child_id", "child_type": "channel"}},
            "sets": {"source": True},
        }},
    },
}


@pytest.mark.parametrize("place", sorted(_NAMED))
def test_a_bare_word_where_text_is_meant_says_to_quote_it(place: str) -> None:
    errors = validate_driver_definition(_widget(**_NAMED[place]), strict=True)
    assert len(_quote_it(errors, place)) == 1, errors


def test_the_words_name_what_yaml_read() -> None:
    errors = validate_driver_definition(_widget(**_NAMED["commands.set_state.params.state.values[1]"]), strict=True)
    assert _quote_it(errors, "commands.set_state.params.state.values[1]") == [
        "commands.set_state.params.state.values[1]: false is not text. YAML reads bare "
        "on/off/yes/no/true/false as booleans and bare digits as numbers. Put it in quotes."
    ]


# Each value of the field's own kind, which is what its author meant.
_LEFT: dict[str, dict[str, Any]] = {
    "numbers among an enum's choices": {"commands": {"set_input": {
        "send": "IN {input}\r",
        "params": {"input": {"type": "enum", "values": [1, 2, 3]}},
    }}},
    "words quoted": {"commands": {"set_state": {
        "send": "S {state}\r",
        "params": {"state": {"type": "enum", "values": ["on", "off"], "default": "off"}},
    }}},
    "a boolean default on a boolean": {"commands": {"set_flag": {
        "send": "F {flag}\r",
        "params": {"flag": {"type": "boolean", "default": True}},
    }}},
    "a reply's boolean into a boolean variable": {"responses": [{"match": r"MUTE (\w+)", "set": {"muted": True}}]},
    "a reply's capture into a text variable": {"responses": [{"match": r"M (\w+)", "set": {"mode": "$1"}}]},
    "a command's boolean into a boolean variable": {"commands": {"mute": {"send": "MUTE\r", "sets": {"muted": True}}}},
    "a command's parameter into a text variable": {"commands": {"set_mode": {
        "send": "M {m}\r", "params": {"m": {"type": "string"}}, "sets": {"mode": "{m}"},
    }}},
}


@pytest.mark.parametrize("case", sorted(_LEFT))
def test_a_value_of_the_fields_own_kind_is_left_alone(case: str) -> None:
    errors = validate_driver_definition(_widget(**_LEFT[case]), strict=True)
    assert [e for e in errors if _QUOTE_IT in e] == [], errors


def _both_declare_source(device_type: str, child_type: str) -> dict[str, Any]:
    return _widget(
        state_variables={"source": {"type": device_type, "label": "Source"}},
        child_entity_types={"channel": {
            "label": "Channel", "id_format": {"type": "integer"},
            "state_variables": {"source": {"type": child_type, "label": "Source"}},
        }},
        commands={"pick_source": {
            "send": "SRC {ch}\r",
            "params": {"ch": {"type": "child_id", "child_type": "channel"}},
            "sets": {"source": True},
        }},
    )


@pytest.mark.parametrize(("device_type", "child_type", "named"), [("boolean", "string", True), ("string", "boolean", False)])
def test_a_child_addressed_write_is_typed_by_the_childs_variable_first(
    device_type: str, child_type: str, named: bool,
) -> None:
    # The simulator and the audit write the name to the addressed child when
    # its type declares it, whatever the device declares.
    errors = validate_driver_definition(_both_declare_source(device_type, child_type), strict=True)
    assert len(_quote_it(errors, "commands.pick_source.sets.source")) == (1 if named else 0), errors


def test_a_bare_word_is_refused_only_at_the_authors_doors(tmp_path: Path) -> None:
    # A driver already installed keeps loading, so its devices stay up after
    # an update; the problem is named on it.
    place = "commands.set_state.params.state.values[1]"
    definition = _widget(**_NAMED[place])
    verdict = check_driver_definition(definition)
    assert not _quote_it(verdict.errors, place), verdict.errors
    assert _quote_it(verdict.notices, place), verdict.notices

    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition), encoding="utf-8")
    read = read_driver_file(path)
    assert read.definition is not None, read.reasons
    assert any(_QUOTE_IT in n for n in read.notices), read.notices


def test_a_file_read_as_the_loader_reads_it_names_every_bare_word(tmp_path: Path) -> None:
    text = "\n".join([
        "id: acme_widget",
        "name: Acme Widget",
        "transport: tcp",
        "commands:",
        "  set_state:",
        '    send: "S {state}\\r"',
        "    params:",
        "      state: {type: enum, values: [on, Auto, OFF]}",
        "",
    ])
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(text, encoding="utf-8")
    read = read_driver_file(path)
    assert read.definition is not None, read.reasons
    assert read.definition["commands"]["set_state"]["params"]["state"]["values"] == [True, "Auto", False]
    named = [n for n in read.notices if _QUOTE_IT in n and ".values[" in n]
    assert [n.split(":")[0] for n in named] == [
        "commands.set_state.params.state.values[0]",
        "commands.set_state.params.state.values[2]",
    ]
