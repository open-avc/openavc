"""Pins the exact error messages of every driver-validation rejection rule.

One synthetic invalid definition per rule in ``validate_driver_definition``
(and the actions/params/push/auth/liveness/child blocks it dispatches to).
The expected output lives in ``tests/fixtures/driver_validation_messages.json``
and is compared byte-for-byte, so any change to a rule's wording, ordering,
or trigger condition shows up as a reviewable diff instead of drifting
silently — the validator's messages are part of the authoring contract
(the Driver Builder, the community catalog CI, and the docs all surface
them).

The case inputs themselves are exported to
``tests/fixtures/driver_validation_cases.json`` so consumers of the shared
rules module — the community driver catalog vendors a copy — can replay the
identical corpus against their copy and prove verdict parity byte-for-byte.

Every case is a definition an *authoring* gate refuses: the Driver Builder,
the save/import routes, the AI tool, and catalog CI. The runtime loader
refuses less: an unrecognized key it only logs, so a driver written for a
newer platform still runs, and the shape walk's refusals (a value of the
wrong kind, outside its pattern, range or length) and the other rules only
the author's doors hold (``check_driver_definition``) it reports as notices
while the driver still loads. Replays therefore validate with
``strict=True``.

To regenerate both fixtures after an intentional rule or message change:

    python tests/test_driver_validation_messages.py --regen
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

# Import lazily and pin this checkout's root first: run as a script, the
# checkout containing this file must win over any installed `server`
# package, or --regen captures another tree's messages.
_ROOT = Path(__file__).resolve().parents[1]


def _validate(driver_def: Any) -> list[str]:
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from openavc.drivers.driver_loader import validate_driver_definition

    # strict, because the corpus is "what an authoring gate refuses" — the
    # bar the Builder, the save routes, import, the AI tool and catalog CI
    # all hold to. Unknown keys are the one rule the runtime loader
    # deliberately softens to a warning (see unknown_key_errors), so without
    # this the corpus could not cover them at all.
    return validate_driver_definition(driver_def, strict=True)


FIXTURE = Path(__file__).parent / "fixtures" / "driver_validation_messages.json"
CASES_FIXTURE = Path(__file__).parent / "fixtures" / "driver_validation_cases.json"


def _d(**over: Any) -> dict[str, Any]:
    """A minimal valid definition with per-case overrides."""
    base: dict[str, Any] = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "commands": {"noop": {"send": "NOOP\r"}},
        "state_variables": {"power": {"type": "string", "label": "Power"}},
    }
    base.update(over)
    return base


_CHILD_TYPES: dict[str, Any] = {
    "zone": {
        "id_format": {"type": "integer", "min": 1, "max": 8},
        "state_variables": {"level": {"type": "number", "label": "Level"}},
        "instances": {"count": 4},
    }
}


def _resp(**over: Any) -> dict[str, Any]:
    """A definition with one response entry."""
    return _d(responses=[over])


def _child_resp(**entry: Any) -> dict[str, Any]:
    """A definition with a child_set response against declared child types."""
    return _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"match": r"ZONE(\d) LVL (\d+)", "child_set": [entry]}],
    )


def _list_resp(**spec: Any) -> dict[str, Any]:
    """A definition with a child_list response against declared child types."""
    return _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"match": r"LEVELS (.+)", "child_list": spec}],
    )


_LIST = {"type": "zone", "element": r"(\d+)", "separator": ",", "state": {"level": "$1"}}


def _list_read(**query: Any) -> dict[str, Any]:
    """A definition with a list rule filling zone.level and one poll query."""
    return _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"match": r"LEVELS (.+)", "child_list": dict(_LIST)}],
        polling={"queries": [query]},
    )


def _osc_child_resp(**entry: Any) -> dict[str, Any]:
    return _d(
        transport="osc",
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"address": "/zone/*/level", "child_set": [entry]}],
    )


def _param(**pdef: Any) -> dict[str, Any]:
    """A definition whose command declares one 'level' param."""
    return _d(
        commands={"set_level": {"send": "LVL {level}\r", "params": {"level": pdef}}}
    )


def _cascade(**narrow: Any) -> dict[str, Any]:
    """A definition whose 'prop' param cascades off a 'zone' child_id param,
    with ``narrow`` (types / units) added to its options_from."""
    return _d(
        child_entity_types=dict(_CHILD_TYPES),
        commands={"set_zone": {"send": "Z {zone} {prop}\r", "params": {
            "zone": {"type": "child_id", "child_type": "zone"},
            "prop": {"type": "string", "options_from": {
                "param": "zone", "source": "child_schema", **narrow}},
        }}},
    )


def _setting(**sdef: Any) -> dict[str, Any]:
    body = {"type": "integer", "state_key": "power", "write": {"send": "SET {value}\r"}}
    body.update(sdef)
    return _d(device_settings={"knob": body})


def _push(transport: str = "tcp", **push: Any) -> dict[str, Any]:
    return _d(transport=transport, push=push)


def _child_param(**pdef: Any) -> dict[str, Any]:
    """A definition addressing a child through a ``child_id`` param.

    The declared ``zone`` type bounds ids to 1..8, so a case can contradict
    either the type name or the range.
    """
    body: dict[str, Any] = {"type": "child_id", "child_type": "zone"}
    body.update(pdef)
    return _d(
        child_entity_types=dict(_CHILD_TYPES),
        commands={"set_zone": {"send": "Z{zone}\r", "params": {"zone": body}}},
    )


def _child_type(**tdef: Any) -> dict[str, Any]:
    return _d(child_entity_types={"zone": tdef})


def _instances(idef: Any, **tdef_extra: Any) -> dict[str, Any]:
    tdef: dict[str, Any] = {
        "id_format": {"type": "integer", "min": 1, "max": 8},
        "state_variables": {"level": {"type": "number", "label": "Level"}},
        "instances": idef,
    }
    tdef.update(tdef_extra)
    return _d(child_entity_types={"zone": tdef})


# One case per rejection rule: name -> definition (or non-mapping payload).
CASES: dict[str, Any] = {
    # --- top level ---
    "not_a_mapping": ["not", "a", "dict"],
    "missing_required_fields": {"description": "nothing declared"},
    # A driver id outside the pattern: refused where it is given, kept by a
    # driver installed under it (tests/test_driver_id_rule.py).
    "id_outside_the_pattern": _d(id="acme.widget"),
    "id_empty": _d(id=""),
    "unsupported_transport": _d(transport="carrier_pigeon"),
    "ir_codes_not_bool": _d(ir_codes="yes"),
    # A misspelled key is the quietest failure there is: the driver loads,
    # the section is simply absent, and the device connects with nothing to
    # show. One case per level, since the check walks the whole tree.
    "unknown_top_level_key": _d(state_varibles={"power": {"type": "boolean"}}),
    "unknown_param_key": _d(
        commands={
            "set_volume": {
                "send": "VOL {level}\r",
                "params": {"level": {"type": "integer", "mn": 0}},
            }
        },
    ),
    # --- responses ---
    "responses_not_list": _d(responses={"a": 1}),
    "response_not_mapping": _d(responses=["PWR=1"]),
    "response_throttle_zero": _resp(match="OK", throttle=0),
    "response_throttle_bool": _resp(match="OK", throttle=True),
    "response_require_without_json": _resp(match="OK", require="power"),
    "response_require_empty_string": _resp(json=True, set={"power": "$.p"}, require=" "),
    "response_require_bad_list_entry": _resp(json=True, set={"power": "$.p"}, require=[""]),
    "response_require_wrong_type": _resp(json=True, set={"power": "$.p"}, require=5),
    # `after_json:` keeps a regex rule eligible after a json rule read the
    # body. On anything else it is inert, and inert reads as working.
    "response_after_json_on_json_rule": _resp(
        json=True, set={"power": "$.p"}, after_json=True
    ),
    "response_after_json_on_osc_rule": _d(
        transport="osc",
        responses=[
            {"json": True, "set": {"power": "p"}},
            {"address": "/power", "after_json": True},
        ],
    ),
    "response_after_json_without_a_json_rule": _resp(
        match="OK", set={"power": "$1"}, after_json=True
    ),
    "response_osc_address_no_slash": _d(transport="osc", responses=[{"address": "zone"}]),
    # A rule writes, and gates on, state variables the driver declares; a
    # name it does not declare is refused where a driver is written.
    "response_set_target_undeclared": _resp(match=r"PWR=(\w+)", set={"powr": "$1"}),
    "response_mapping_names_no_state": _resp(
        match=r"IN=(\w+)", mappings=[{"group": 1}]
    ),
    "response_mappings_target_undeclared": _resp(
        match=r"IN=(\w+)", mappings=[{"group": 1, "state": "source"}]
    ),
    "response_only_when_key_undeclared": _resp(
        match=r"PWR=(\w+)", set={"power": "$1"}, only_when={"key": "mode", "value": "1"}
    ),
    "response_only_when_group_key_undeclared": _resp(
        match=r"PWR=(\w+)",
        set={"power": "$1"},
        only_when={"any": [{"key": "var.room_mode"}, {"key": "zone_count"}]},
    ),
    # A child's fault code is one a driver may assert; parent_offline is the
    # platform's. Refused where a driver is written.
    "child_set_offline_reason_parent_offline": _child_resp(
        type="zone", id="$1", state={"online": False, "offline_reason": "parent_offline"}
    ),
    "child_set_offline_reason_not_a_code": _child_resp(
        type="zone",
        id="$1",
        state={"offline_reason": {"group": 2, "map": {"0": "", "1": "not_respondng"}}},
    ),
    "child_set_offline_reason_literal_beside_a_map": _child_resp(
        type="zone", id="$1", state={"offline_reason": {"value": "1", "map": {"1": "service_fault"}}},
    ),
    "child_list_offline_reason_not_a_code": _list_resp(
        type="zone", element=r"(\d+)", id="$1", state={"offline_reason": "down"}
    ),
    # A serial line setting the driver's default_config holds is one the
    # contract's table reads; one with no reading is refused where a driver is
    # written (the port refuses it at every connect).
    # A simulator control is one of the types the Simulator UI draws, with
    # the fields it cannot be drawn without, each of the kind it reads.
    "simulator_control_unknown_type": _d(simulator={"controls": [{"type": "meter", "key": "power"}]}),
    "simulator_control_missing_a_field": _d(
        simulator={"controls": [{"type": "slider", "key": "power", "max": 10}]}
    ),
    "simulator_control_option_a_mapping": _d(
        simulator={"controls": [{"type": "select", "key": "power", "options": [{"value": 1, "label": "On"}]}]}
    ),
    "simulator_control_in_a_group": _d(
        simulator={"controls": [{"type": "group", "label": "G", "controls": [{"type": "dial"}]}]}
    ),
    # The shape walk's own sentences (drivers/shape_checks.py): a value of the
    # wrong kind or outside its set, a mapping missing a key it must carry, a number no reader
    # can use, a text outside its pattern, a number outside its range, an
    # empty text and an empty list.
    "shape_text_written_as_a_number": _d(name=5),
    "shape_value_outside_its_set": _d(category="nope"),
    "shape_one_entry_where_a_list_goes": _d(on_connect="PWR?\r"),
    "shape_mapping_missing_a_key": _d(simulator={"capacity": {"rx_buffer": 10}}),
    "shape_number_too_large_for_a_float": _resp(match="P(\\d)", set={"power": "$1"}, throttle=10**400),
    "shape_version_two_numbers": _d(version="1.0"),
    "shape_source_url_not_the_web": _d(source_url="ftp://example.com/manual.pdf"),
    "shape_tag_with_capitals": _d(tags=["Video Wall"]),
    "shape_platform_version_words": _d(min_platform_version="latest"),
    "shape_osc_address_without_a_slash": _d(transport="osc", commands={"noop": {"address": "volume"}}),
    "shape_port_past_the_last": _d(ports=[70000]),
    "shape_simulator_buffer_past_its_max": _d(
        simulator={"capacity": {"rx_buffer": 99999999, "process_ms": 5}}
    ),
    "shape_protocol_empty": _d(protocols=[""]),
    "shape_enum_with_no_values": _d(
        state_variables={"power": {"type": "enum", "label": "Power", "values": []}}
    ),
    "shape_enum_value_with_only_a_label": _d(
        state_variables={"power": {"type": "enum", "label": "Power", "values": [{"label": "On"}]}}
    ),
    "shape_child_enum_with_no_values": _d(
        child_entity_types={
            "zone": {"state_variables": {"mode": {"type": "enum", "values": []}}}
        }
    ),
    "shape_child_enum_value_with_only_a_label": _d(
        child_entity_types={
            "zone": {"state_variables": {"mode": {"type": "enum", "values": [{"label": "Auto"}]}}}
        }
    ),
    "default_config_parity_no_reading": _d(
        transport="serial", default_config={"port": "", "parity": "X"}
    ),
    "default_config_baudrate_not_a_number": _d(
        transport="serial", default_config={"port": "", "baudrate": "fast"}
    ),
    "default_config_flow_control_unknown": _d(
        transport="serial", default_config={"port": "", "flow_control": "auto"}
    ),
    "default_config_stopbits_null": _d(
        transport="serial", default_config={"port": "", "stopbits": None}
    ),
    # The other settings a connect reads: one no device can connect with.
    "default_config_timeout_not_a_number": _d(default_config={"port": 5500, "timeout": "abc"}),
    "default_config_command_delay_not_a_number": _d(
        default_config={"port": 5500, "inter_command_delay": "x"}
    ),
    "default_config_verify_timeout_not_a_number": _d(
        transport="osc", default_config={"port": 5500, "verify_timeout": "abc"}
    ),
    "default_config_port_not_a_port": _d(default_config={"port": "telnet"}),
    "default_config_listen_port_not_a_port": _d(
        transport="osc", default_config={"port": 5500, "listen_port": 70000}
    ),
    "default_config_delimiter_not_text": _d(default_config={"port": 5500, "delimiter": 13}),
    "default_config_headers_not_headers": _d(
        transport="http", default_config={"default_headers": "abc"}
    ),
    "default_config_transport_unknown": _d(default_config={"port": 5500, "transport": "pigeon"}),
    # A spelling the releases before every spelling was read misread, on a
    # driver offered to them.
    "default_config_parity_word_below_its_release": _d(
        transport="serial", default_config={"port": "", "parity": "Even"}, min_platform_version="0.40.0"
    ),
    "response_json_child_set_entry_not_mapping": _resp(
        json=True, set={"power": "$.p"}, child_set=["zone"]
    ),
    "response_json_without_set_or_mappings": _resp(json=True),
    # child_set on a json rule routes by literal id and reads by JSON path.
    # Every borrowed shape (a capture ref, an OSC {arg}, the {group} long
    # form) writes nothing at runtime, so each is refused by name.
    "response_json_child_set_id_is_capture_ref": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {
                "json": True,
                "child_set": [
                    {"type": "zone", "id": "$1", "state": {"level": "a.b"}}
                ],
            }
        ],
    ),
    "response_json_child_set_id_missing": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {"json": True, "child_set": [{"type": "zone", "state": {"level": "a"}}]}
        ],
    ),
    "response_json_child_set_id_not_an_integer": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {
                "json": True,
                "child_set": [
                    {"type": "zone", "id": "main", "state": {"level": "a"}}
                ],
            }
        ],
    ),
    "response_json_child_set_state_is_capture_ref": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {
                "json": True,
                "child_set": [{"type": "zone", "id": 1, "state": {"level": "$2"}}],
            }
        ],
    ),
    "response_json_child_set_state_is_an_osc_arg": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {
                "json": True,
                "child_set": [
                    {"type": "zone", "id": 1, "state": {"level": {"arg": 0}}}
                ],
            }
        ],
    ),
    "response_json_child_set_state_is_a_literal": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {
                "json": True,
                "child_set": [{"type": "zone", "id": 1, "state": {"level": 5}}],
            }
        ],
    ),
    "response_json_child_set_state_missing": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"json": True, "child_set": [{"type": "zone", "id": 1}]}],
    ),
    "response_missing_pattern": _resp(set={"power": "$1"}),
    # Retired alias: `pattern:` was once accepted for `match:` — a rule
    # carrying only the old spelling must fail like any match-less rule.
    "response_legacy_pattern_alias": _resp(pattern="PWR=(\\d)", set={"power": "$1"}),
    "response_redos_pattern": _resp(match="(a+)+$"),
    # A {group, map} value spec is legal inside child_set and on a json: true
    # rule, so writing one in a regex `set:` is an easy mistake — and the
    # runtime accepts it as a static, storing str(dict) in the state variable.
    "response_set_value_is_value_map": _resp(
        match=r"MODE (\d)", set={"power": {"group": 1, "map": {"0": "off"}}}
    ),
    "response_set_value_is_list": _resp(match=r"MODE (\d)", set={"power": ["$1"]}),
    # --- byte-stream child_set ---
    "child_set_not_list": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"match": r"Z(\d)", "child_set": {}}],
    ),
    "child_set_entry_not_mapping": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"match": r"Z(\d)", "child_set": ["zone"]}],
    ),
    # --- references out of a command's params into child_entity_types ---
    # A dangling child_type used to fall through to plain integer coercion at
    # dispatch, so the user was told the value they typed was wrong when the
    # driver was. Bounds that contradict the type's id_format let the gate
    # accept an id the type cannot have.
    "child_param_unknown_type": _child_param(child_type="zne"),
    "child_param_no_type": _child_param(child_type=None),
    "child_param_max_above_id_format": _child_param(max=99),
    "child_param_min_below_id_format": _child_param(min=0),
    "child_set_unknown_type": _child_resp(type="relay", id="$1", state={"level": "$2"}),
    "child_set_missing_id": _child_resp(type="zone", state={"level": "$2"}),
    "child_set_id_group_invalid": _child_resp(type="zone", id={"group": True}, state={"level": "$2"}),
    "child_set_id_group_zero": _child_resp(type="zone", id={"group": 0}, state={"level": "$2"}),
    "child_set_id_group_exceeds": _child_resp(type="zone", id={"group": 9}, state={"level": "$2"}),
    "child_set_id_map_empty": _child_resp(type="zone", id={"group": 1, "map": {}}, state={"level": "$2"}),
    "child_set_id_map_bad_pairs": _child_resp(type="zone", id={"group": 1, "map": {"1": True}}, state={"level": "$2"}),
    "child_set_id_map_non_integer_local": _child_resp(type="zone", id={"group": 1, "map": {"A": "left"}}, state={"level": "$2"}),
    "child_set_id_ref_below_one": _child_resp(type="zone", id="$0", state={"level": "$2"}),
    "child_set_id_ref_exceeds": _child_resp(type="zone", id="$9", state={"level": "$2"}),
    "child_set_id_ref_not_numeric": _child_resp(type="zone", id="$x", state={"level": "$2"}),
    "child_set_missing_state": _child_resp(type="zone", id="$1"),
    "child_set_state_prop_undeclared": _child_resp(type="zone", id="$1", state={"gain": "$2"}),
    "child_set_state_ref_exceeds": _child_resp(type="zone", id="$1", state={"level": "$9"}),
    # --- child_list (a list in one reply, spread across children) ---
    "child_list_beside_child_set": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{
            "match": r"LEVELS (.+)",
            "child_list": dict(_LIST),
            "child_set": [{"type": "zone", "id": 1, "state": {"level": 1}}],
        }],
    ),
    "child_list_on_json_rule": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"json": True, "set": {"power": "p"}, "child_list": dict(_LIST)}],
    ),
    "child_list_on_osc_rule": _d(
        transport="osc",
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"address": "/levels", "child_list": dict(_LIST)}],
    ),
    "child_list_not_mapping": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"match": r"LEVELS (.+)", "child_list": "zone"}],
    ),
    "child_list_unknown_type": _list_resp(**{**_LIST, "type": "relay"}),
    "child_list_group_exceeds": _list_resp(**{**_LIST, "group": "$2"}),
    "child_list_missing_element": _list_resp(type="zone", state={"level": "$1"}),
    "child_list_element_invalid": _list_resp(**{**_LIST, "element": r"(\d+"}),
    "child_list_element_matches_empty": _list_resp(**{**_LIST, "element": r"(\d*)"}),
    "child_list_separator_empty": _list_resp(**{**_LIST, "separator": ""}),
    "child_list_id_exceeds_element": _list_resp(**{**_LIST, "id": "$2"}),
    "child_list_id_map_empty": _list_resp(
        **{**_LIST, "element": r"(\d+)>(\d+)", "id": {"group": 2, "map": {}}}
    ),
    "child_list_start_beside_id": _list_resp(
        **{**_LIST, "element": r"(\d+)>(\d+)", "id": "$2", "start": 1}
    ),
    "child_list_by_place_on_string_ids": _d(
        child_entity_types={
            "bus": {
                "id_format": {"type": "string"},
                "state_variables": {"level": {"type": "number", "label": "Level"}},
                "instances": {"ids": ["a", "b"]},
            }
        },
        responses=[{"match": r"LEVELS (.+)", "child_list": {**_LIST, "type": "bus"}}],
    ),
    "child_list_start_not_a_number": _list_resp(**{**_LIST, "start": 1.5}),
    "child_list_missing_state": _list_resp(type="zone", element=r"(\d+)"),
    "child_list_state_prop_undeclared": _list_resp(**{**_LIST, "state": {"gain": "$1"}}),
    "child_list_state_spec_without_group": _list_resp(
        **{**_LIST, "state": {"level": {"map": {"1": 1}}}}
    ),
    "child_list_state_ref_exceeds": _list_resp(**{**_LIST, "state": {"level": "$3"}}),
    # --- OSC child_set ---
    "osc_child_set_not_list": _d(
        transport="osc",
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"address": "/zone/*/level", "child_set": {}}],
    ),
    "osc_child_set_entry_not_mapping": _d(
        transport="osc",
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"address": "/zone/*/level", "child_set": ["zone"]}],
    ),
    "osc_child_set_unknown_type": _osc_child_resp(type="relay", id={"segment": 1}, state={"level": {"arg": 0}}),
    "osc_child_set_missing_id": _osc_child_resp(type="zone", state={"level": {"arg": 0}}),
    "osc_child_set_id_segment_not_int": _osc_child_resp(type="zone", id={"segment": "one"}, state={"level": {"arg": 0}}),
    "osc_child_set_id_segment_negative": _osc_child_resp(type="zone", id={"segment": -1}, state={"level": {"arg": 0}}),
    "osc_child_set_id_segment_past_end": _osc_child_resp(type="zone", id={"segment": 7}, state={"level": {"arg": 0}}),
    "osc_child_set_id_map_empty": _osc_child_resp(type="zone", id={"segment": 1, "map": {}}, state={"level": {"arg": 0}}),
    "osc_child_set_id_map_bad_pairs": _osc_child_resp(type="zone", id={"segment": 1, "map": {"1": True}}, state={"level": {"arg": 0}}),
    "osc_child_set_id_map_non_integer_local": _osc_child_resp(type="zone", id={"segment": 1, "map": {"A": "left"}}, state={"level": {"arg": 0}}),
    "osc_child_set_id_capture_ref": _osc_child_resp(type="zone", id="$1", state={"level": {"arg": 0}}),
    "osc_child_set_missing_state": _osc_child_resp(type="zone", id={"segment": 1}),
    "osc_child_set_state_prop_undeclared": _osc_child_resp(type="zone", id={"segment": 1}, state={"gain": {"arg": 0}}),
    "osc_child_set_state_capture_ref": _osc_child_resp(type="zone", id={"segment": 1}, state={"level": "$1"}),
    "osc_child_set_state_missing_arg_value": _osc_child_resp(type="zone", id={"segment": 1}, state={"level": {"format": "db"}}),
    "osc_child_set_state_arg_negative": _osc_child_resp(type="zone", id={"segment": 1}, state={"level": {"arg": -2}}),
    # --- commands ---
    "commands_not_mapping": _d(commands=["noop"]),
    "command_not_dict": _d(commands={"noop": "NOOP\r"}),
    "command_without_send_path_address": _d(commands={"noop": {"label": "No-op"}}),
    "command_two_shapes": _d(
        commands={"wake": {"send": "PWR ON\r", "udp": {"magic_packet": "mac_address"}}},
        config_schema={"mac_address": {"type": "string"}},
    ),
    "command_udp_not_mapping": _d(commands={"wake": {"udp": "mac_address"}}),
    "command_udp_payload_and_magic_packet": _d(
        commands={"wake": {"udp": {"port": 9, "payload": "WAKE", "magic_packet": "mac_address"}}},
        config_schema={"mac_address": {"type": "string"}},
    ),
    "command_udp_neither_payload_nor_magic_packet": _d(
        commands={"wake": {"udp": {"port": 9}}},
    ),
    "command_udp_payload_without_port": _d(
        commands={"say": {"udp": {"payload": "HELLO"}}},
    ),
    "command_udp_port_out_of_range": _d(
        commands={"say": {"udp": {"port": 70000, "payload": "HELLO"}}},
    ),
    "command_udp_port_not_a_number": _d(
        commands={"say": {"udp": {"port": "nine", "payload": "HELLO"}}},
    ),
    "command_udp_port_undeclared_config_field": _d(
        commands={"say": {"udp": {"port": "{udp_port}", "payload": "HELLO"}}},
    ),
    "command_udp_magic_packet_undeclared_field": _d(
        commands={"wake": {"udp": {"magic_packet": "mac_address"}}},
    ),
    "command_udp_magic_packet_state_only": _d(
        commands={"wake": {"udp": {"magic_packet": "mac_address"}}},
        state_variables={"mac_address": {"type": "string", "label": "MAC"}},
    ),
    "command_udp_host_not_string": _d(
        commands={"say": {"udp": {"host": 10, "port": 9, "payload": "HELLO"}}},
    ),
    "command_udp_broadcast_not_bool": _d(
        commands={"say": {"udp": {"port": 9, "payload": "HELLO", "broadcast": "yes"}}},
    ),
    # Retired alias: `string:` was once accepted for `send:` — a command
    # carrying only the old spelling must fail like any send-less command.
    "command_legacy_string_alias": _d(commands={"noop": {"string": "NOOP\r"}}),
    "command_restart_past_the_most": _d(commands={"reboot": {"send": "REBOOT\r", "restarts_device_for": 700}}),
    "command_restart_zero": _d(commands={"reboot": {"send": "REBOOT\r", "restarts_device_for": 0}}),
    "command_restart_negative": _d(commands={"reboot": {"send": "REBOOT\r", "restarts_device_for": -5}}),
    "command_restart_fraction": _d(commands={"reboot": {"send": "REBOOT\r", "restarts_device_for": 1.5}}),
    "command_restart_text": _d(commands={"reboot": {"send": "REBOOT\r", "restarts_device_for": "30"}}),
    "command_osc_args_not_list": _d(
        transport="osc", commands={"beep": {"address": "/beep", "args": "f"}}
    ),
    "command_osc_arg_not_mapping": _d(
        transport="osc", commands={"beep": {"address": "/beep", "args": ["f"]}}
    ),
    "command_osc_arg_unknown_type": _d(
        transport="osc", commands={"beep": {"address": "/beep", "args": [{"type": "z"}]}}
    ),
    # --- declared command semantics (sets / query_for) ---
    "command_sets_not_mapping": _d(commands={"go": {"send": "GO", "sets": ["power"]}}),
    "command_sets_undeclared_var": _d(
        commands={"go": {"send": "GO", "sets": {"ghost": True}}}
    ),
    "command_sets_undeclared_param_ref": _d(
        commands={"go": {
            "send": "GO {n}",
            "params": {"n": {"type": "integer"}},
            "sets": {"power": "{ghost}"},
        }}
    ),
    "command_sets_partial_brace_value": _d(
        commands={"go": {
            "send": "GO {n}",
            "params": {"n": {"type": "integer"}},
            "sets": {"power": "on-{n}"},
        }}
    ),
    "command_query_for_empty": _d(commands={"chk": {"send": "S?", "query_for": ""}}),
    "command_param_name_no_placeholder": _d(commands={"set": {
        "send": "Z{1x}\r", "params": {"1x": {"type": "integer", "label": "Zone"}},
    }}),
    "config_field_name_no_placeholder": _d(config_schema={"in-1": {"type": "string", "label": "Input"}}),
    "command_confirm_bad_type": _d(commands={"chk": {"send": "S?", "confirm": 5}}),
    # A file goes on the wire only from a Python driver's own code.
    "command_file_param_yaml": _d(commands={"up": {
        "send": "UP", "params": {"image": {"type": "file"}},
    }}),
    "command_returns_file_yaml": _d(commands={"dump": {"send": "DUMP", "returns_file": True}}),
    "command_file_fields_on_text_param": _d(commands={"chk": {
        "send": "S{name}", "params": {"name": {"type": "string", "accept": [".bin"], "max_bytes": 9}},
    }}),
    "command_returns_file_not_bool": _d(commands={"dump": {"send": "DUMP", "returns_file": "yes"}}),
    "command_query_for_undeclared_var": _d(
        commands={"chk": {"send": "S?", "query_for": "ghost"}}
    ),
    "query_entry_query_for_empty": _d(
        polling={"queries": [{"send": "I", "query_for": ""}]}
    ),
    "query_entry_query_for_undeclared_var": _d(
        polling={"queries": [{"send": "I", "query_for": "ghost"}]}
    ),
    "query_entry_query_for_each_child_not_child_var": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [
            {"each_child": "zone", "send": "Z{child_id}?", "query_for": "power"},
        ]},
    ),
    "on_connect_query_for_on_address": _d(
        transport="osc",
        on_connect=[{"address": "/status", "query_for": "power"}],
    ),
    # A list read names its child variable with the type, and a child_list
    # rule has to fill it; a bare child variable says nothing about which type.
    "query_entry_reads_a_property_the_type_does_not_declare": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [{"each_child": "zone", "send": "ZO{child_id}?", "query_for": "online"}]},
        min_platform_version="0.42.0",
    ),
    "query_entry_query_for_bare_child_var": _list_read(send="LEVELS?", query_for="level"),
    "query_entry_query_for_list_unknown_type": _list_read(send="LEVELS?", query_for="bus.level"),
    "query_entry_query_for_list_unknown_var": _list_read(send="LEVELS?", query_for="zone.gain"),
    "query_entry_query_for_list_no_list_rule": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [{"send": "LEVELS?", "query_for": "zone.level"}]},
    ),
    "query_entry_page_size_without_each_child": _list_read(
        send="LEVELS?", page_size=16, query_for="power"
    ),
    "query_entry_page_size_below_two": _list_read(
        each_child="zone", send="L{child_id}?", page_size=1
    ),
    "query_entry_paged_list_counts_from_a_fixed_start": _list_read(
        each_child="zone", send="L{child_id}?", page_size=2, query_for="level"
    ),
    "query_entry_paged_unnamed_list_counts_from_a_fixed_start": _list_read(
        each_child="zone", send="L{child_id}?", page_size=2
    ),
    "query_entry_paged_list_read_first_from_a_fixed_start": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[
            {"match": r"LEVELS \d+ (.+)", "child_list": dict(_LIST)},
            {"match": r"LEVELS (\d+) (.+)", "child_list": {**_LIST, "group": "$2", "start": "$1"}},
        ],
        polling={"queries": [
            {"each_child": "zone", "send": "L{child_id}?", "page_size": 2, "query_for": "level"},
        ]},
    ),
    "query_entry_paged_query_for_no_list_rule": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [
            {"each_child": "zone", "send": "L{child_id}?", "page_size": 16, "query_for": "level"},
        ]},
    ),
    "command_sets_child_var_neither": _d(
        child_entity_types=dict(_CHILD_TYPES),
        commands={"zl": {
            "send": "ZL {zone} {n}",
            "params": {
                "zone": {"type": "child_id", "child_type": "zone"},
                "n": {"type": "integer"},
            },
            "sets": {"ghost": "{n}"},
        }},
    ),
    "command_query_for_child_var_neither": _d(
        child_entity_types=dict(_CHILD_TYPES),
        commands={"zq": {
            "send": "ZQ {zone}",
            "params": {"zone": {"type": "child_id", "child_type": "zone"}},
            "query_for": "ghost",
        }},
    ),
    # --- command params (pickers / free-text aids) ---
    "param_pattern_redos": _param(type="string", pattern="(a+)+$"),
    "param_min_not_number": _param(type="number", min="low"),
    "param_min_greater_than_max": _param(type="number", min=10, max=1),
    "param_decimals_negative": _param(type="number", decimals=-1),
    "param_trim_not_bool": _param(type="string", trim="yes"),
    "param_secret_not_text": _param(type="integer", secret=True),
    "param_password_not_text": _d(
        commands={"login": {"send": "LOGIN {password}\r", "params": {"password": {"type": "integer"}}}}
    ),
    "param_map_empty": _param(type="string", map={}),
    "param_map_bad_pairs": _param(type="string", map={"a": True}),
    "param_map_word_not_scalar": _param(type="string", map={"a": [1]}),
    "reply_map_value_not_text": _d(responses=[{"match": r"P=(\d)", "mappings": [
        {"group": 1, "state": "power", "map": {"1": True, "0": "off"}}]}]),
    "enum_choice_not_text": _param(type="enum", values=[True, False]),
    "text_default_not_text": _param(type="string", default=True),
    "reply_set_literal_not_text": _d(responses=[{"match": r"P (\w+)", "set": {"power": False}}]),
    "command_sets_literal_not_text": _d(commands={"power_on": {"send": "PON\r", "sets": {"power": True}}}),
    "param_options_state_empty": _param(type="string", options_state=""),
    "param_options_from_not_mapping": _param(type="string", options_from="other"),
    "param_options_from_bad_source": _param(type="string", options_from={"source": "moon", "param": "level"}),
    "param_options_from_param_missing": _param(type="string", options_from={"source": "child_schema"}),
    "param_options_from_param_not_sibling": _param(type="string", options_from={"source": "child_schema", "param": "ghost"}),
    "param_options_from_sibling_not_child_id": _d(
        commands={"set": {"send": "S {a} {b}\r", "params": {
            "a": {"type": "string"},
            "b": {"type": "string", "options_from": {"source": "child_schema", "param": "a"}},
        }}}
    ),
    "param_options_from_types_unknown": _cascade(types=["switch"]),
    "param_options_from_types_empty": _cascade(types=[]),
    "param_options_from_units_not_list": _cascade(units="dB"),
    "param_options_from_units_blank": _cascade(units=[" "]),
    "param_type_from_not_mapping": _param(type="string", type_from="other"),
    "param_type_from_param_missing": _param(type="string", type_from={}),
    "param_type_from_param_not_sibling": _param(type="string", type_from={"param": "ghost"}),
    "param_type_from_sibling_not_cascade": _d(
        commands={"set": {"send": "S {a} {b}\r", "params": {
            "a": {"type": "string"},
            "b": {"type": "string", "type_from": {"param": "a"}},
        }}}
    ),
    # --- send-side framing strings ---
    "command_prefix_not_string": _d(command_prefix=2),
    "command_suffix_not_string": _d(command_suffix=["\r"]),
    # --- config fields learned from state ---
    "config_learned_from_undeclared": _d(
        config_schema={"model": {"type": "string", "learned_from": "ghost"}},
    ),
    "config_learned_from_empty": _d(
        config_schema={"model": {"type": "string", "learned_from": ""}},
    ),
    "config_learned_from_secret": _d(
        config_schema={"pin": {"type": "string", "secret": True, "learned_from": "power"}},
    ),
    # The older spelling of secret: true is a secret too.
    "config_learned_from_password_type": _d(
        config_schema={"pin": {"type": "password", "learned_from": "power"}},
    ),
    "config_learned_from_table": _d(
        config_schema={"map": {
            "type": "table", "learned_from": "power",
            "columns": {"name": {"type": "string"}},
        }},
    ),
    "config_learned_from_connection_field": _d(
        config_schema={"host": {"type": "string", "learned_from": "power"}},
    ),
    # --- device settings ---
    "device_settings_not_mapping": _d(device_settings=["knob"]),
    "device_setting_not_mapping": _d(device_settings={"knob": "integer"}),
    "device_setting_unknown_type": _setting(type="knob"),
    "device_setting_state_key_undeclared": _setting(state_key="ghost"),
    "device_setting_min_greater_than_max": _setting(min=10, max=1),
    "device_setting_missing_write": _d(device_settings={"knob": {"type": "integer", "state_key": "power"}}),
    "device_setting_write_fills_no_form": _setting(write={"send": "", "body": "{value}"}),
    "device_setting_osc_write_bad_args": _d(
        transport="osc",
        device_settings={"knob": {
            "type": "integer", "state_key": "power",
            "write": {"address": "/knob", "args": [{"type": "z"}]},
        }},
    ),
    "device_setting_map_empty": _setting(map={}),
    "device_setting_map_entry_not_scalar": _setting(map={"1": ["ONE"]}),
    "device_setting_map_boolean_key_not_boolean": _setting(type="boolean", map={"maybe": "MAYBE"}),
    "device_setting_map_enum_key_not_declared": _setting(
        type="enum", values=["low", {"value": "high", "label": "High"}], map={"mid": "MID"},
    ),
    # --- discovery (read by drivers/discovery_block.py) ---
    "discovery_invalid_block": _d(discovery={"tcp_probe": {"port": "not-a-port"}}),
    "discovery_every_problem_in_a_probe": _d(discovery={"tcp_probe": {
        "port": 0, "send_hex": "zz", "expect": "A", "timeout_ms": 0, "tls": "yes", "bogus": 1,
    }}),
    "discovery_cert_subject_without_tls": _d(discovery={"tcp_probe": {
        "port": 443, "cert_subject": "(", "expect": "x",
    }}),
    "discovery_follow_up_contents": _d(discovery={"tcp_probe": {
        "port": 5000, "send_ascii": "Q", "expect": "A",
        "then": {"send_hex": "zz", "expect_regex": "(", "expect": "b"},
    }}),
    "discovery_requires_not_a_version": _d(discovery={"requires": "banana", "port_open": [4352]}),
    "discovery_entry_unknown_keys": _d(discovery={
        "mdns": {"service": "_acme._tcp", "name": "x"},
        "ssdp": {"device_type": "urn:acme:device:Widget:1", "serial": "1"},
        "amx_ddp": {"make": "Acme", "sku": "1"},
    }),
    "discovery_empty_fingerprint_strings": _d(discovery={"mdns": "", "ssdp": ""}),
    "discovery_ws_discovery_prefixed_type": _d(discovery={"ws_discovery": {
        "type": "acme:AcmeTransmitter", "namespace": "http://example.com/acme",
    }}),
    "discovery_ws_discovery_entry_problems": _d(discovery={"ws_discovery": [
        {"type": "AcmeTransmitter", "hardware": 100, "sku": "1"},
        "AcmeReceiver",
    ]}),
    "state_variable_named_as_a_platform_key": _d(
        state_variables={"paused": {"type": "boolean", "label": "Paused"}}
    ),
    "discovery_file_the_scan_never_runs": _d(discovery={"python": "./acme_probe.py"}),
    "discovery_hostname_does_not_compile": _d(discovery={"hostname": ["("]}),
    # --- json contains ---
    "json_set_contains_not_scalar": _d(
        transport="http",
        commands={"q": {"method": "GET", "path": "/s"}},
        responses=[{"json": True, "set": {"power": {"key": "warnings", "contains": ["NoLink"]}}}],
    ),
    "json_mappings_contains_not_scalar": _d(
        transport="http",
        commands={"q": {"method": "GET", "path": "/s"}},
        responses=[{"json": True, "mappings": [
            {"state": "power", "key": "warnings", "contains": {"flag": "NoLink"}},
        ]}],
    ),
    "json_child_set_contains_not_scalar": _d(
        transport="http",
        commands={"q": {"method": "GET", "path": "/s"}},
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{"json": True, "child_set": [
            {"type": "zone", "id": 1, "state": {"level": {"key": "flags", "contains": None}}},
        ]}],
    ),
    # --- push ---
    "push_not_mapping": _d(push=["multicast"]),
    "push_unknown_type": _push(type="carrier_pigeon"),
    "push_unknown_keys": _push(type="multicast", group="239.1.1.1", port=5000, banana=1),
    "push_template_no_token": _push(type="multicast", group="{-}", port=5000),
    "push_template_undeclared_field": _push(type="multicast", group="{mcast_group}", port=5000),
    "push_multicast_missing_group": _push(type="multicast", port=5000),
    "push_multicast_bad_group": _push(type="multicast", group="10.0.0.1", port=5000),
    "push_multicast_missing_port": _push(type="multicast", group="239.1.1.1"),
    "push_multicast_bad_port": _push(type="multicast", group="239.1.1.1", port=0),
    "push_sse_wrong_transport": _push(type="sse", path="/events"),
    "push_sse_missing_path": _push(transport="http", type="sse"),
    "push_sse_path_wrong_type": _push(transport="http", type="sse", path=5),
    "push_sse_path_entry_empty": _push(transport="http", type="sse", path=[" "]),
    "push_sse_path_no_slash": _push(transport="http", type="sse", path="events"),
    "push_sse_idle_timeout_bad": _push(transport="http", type="sse", path="/events", idle_timeout=0),
    "push_tcp_listener_missing_port": _push(type="tcp_listener"),
    "push_tcp_listener_bad_port": _push(type="tcp_listener", port=70000),
    "push_frame_parser_not_mapping": _push(type="tcp_listener", port=0, frame_parser="struct_frame"),
    "push_frame_parser_unknown_type": _push(type="tcp_listener", port=0, frame_parser={"type": "delimiter"}),
    "push_struct_frame_reserve_negative": _push(
        type="tcp_listener", port=0,
        frame_parser={"type": "struct_frame", "header_reserve": -1},
    ),
    "push_struct_frame_bad_length_size": _push(
        type="tcp_listener", port=0,
        frame_parser={"type": "struct_frame", "length_size": 3},
    ),
    "push_struct_frame_bad_length_adjust": _push(
        type="tcp_listener", port=0,
        frame_parser={"type": "struct_frame", "length_adjust": "two"},
    ),
    "push_struct_frame_bad_endian": _push(
        type="tcp_listener", port=0,
        frame_parser={"type": "struct_frame", "length_endian": "mid"},
    ),
    "push_fixed_length_no_bytes": _push(
        type="tcp_listener", port=0,
        frame_parser={"type": "fixed_length", "length": 0},
    ),
    "push_length_prefix_negative_offsets": _push(
        type="tcp_listener", port=0,
        frame_parser={"type": "length_prefix", "length_offset": -1, "header_extra": -1},
    ),
    "push_register_not_a_name": _push(type="tcp_listener", port=0, register=5),
    "push_register_unknown_command": _push(type="tcp_listener", port=0, register="arm"),
    "push_register_list_empty": _push(type="tcp_listener", port=0, register=[]),
    "push_register_entry_unknown_key": _push(
        type="tcp_listener", port=0, register=[{"command": "noop", "banana": 1}]
    ),
    "push_register_entry_missing_command": _push(
        type="tcp_listener", port=0, register=[{"when": "host"}]
    ),
    "push_register_entry_when_undeclared": _push(
        type="tcp_listener", port=0, register=[{"command": "noop", "when": "meters"}]
    ),
    "push_register_entry_each_child_unknown_type": _push(
        type="tcp_listener", port=0, register=[{"command": "noop", "each_child": "zone"}]
    ),
    "push_register_entry_each_child_no_param": _d(
        push={"type": "tcp_listener", "port": 0,
              "register": [{"command": "noop", "each_child": "zone"}]},
        child_entity_types=dict(_CHILD_TYPES),
    ),
    "push_sse_register_unknown_command": _push(
        transport="http", type="sse", path="/events", register="arm"
    ),
    "push_sse_unregister_unknown_command": _push(
        transport="http", type="sse", path="/events", unregister="disarm"
    ),
    "push_sse_session_not_mapping": _push(
        transport="http", type="sse", path="/events", session="Content-Location"
    ),
    "push_sse_session_unknown_key": _push(
        transport="http", type="sse", path="/events",
        session={"header": "Content-Location", "cookie": "sid"},
    ),
    "push_sse_session_header_empty": _push(
        transport="http", type="sse", path="/events", session={"header": " "}
    ),
    "push_sse_session_key_without_event": _push(
        transport="http", type="sse", path="/events", session={"key": "sessionUUID"}
    ),
    "push_sse_session_no_source": _push(
        transport="http", type="sse", path="/events", session={"pattern": "[0-9a-f-]+"}
    ),
    "push_sse_session_pattern_empty": _push(
        transport="http", type="sse", path="/events",
        session={"header": "Content-Location", "pattern": ""},
    ),
    "push_sse_session_pattern_invalid": _push(
        transport="http", type="sse", path="/events",
        session={"header": "Content-Location", "pattern": "([0-9a-f-]+"},
    ),
    "push_sse_session_multiple_paths": _push(
        transport="http", type="sse", path=["/events", "/more"],
        session={"header": "Content-Location"},
    ),
    # --- auth ---
    "auth_not_mapping": _d(auth="telnet_login"),
    "auth_unsupported_type": _d(auth={"type": "oauth", "username_prompt": "U:", "password_prompt": "P:"}),
    "auth_wrong_transport": _d(transport="udp", auth={"username_prompt": "U:", "password_prompt": "P:"}),
    "auth_missing_prompts": _d(auth={"type": "telnet_login"}),
    "auth_redos_pattern": _d(auth={"username_prompt": "U:", "password_prompt": "P:", "success_pattern": "(a+)+$"}),
    "auth_timeout_not_positive": _d(auth={"username_prompt": "U:", "password_prompt": "P:", "timeout_seconds": 0}),
    # --- liveness ---
    "liveness_not_mapping": _d(liveness="ping"),
    "liveness_wrong_transport": _d(transport="http", liveness={"send": "PING\r"}),
    "liveness_missing_send": _d(liveness={"interval": 10}),
    "liveness_expect_not_string": _d(liveness={"send": "PING\r", "expect": 5}),
    "liveness_expect_redos": _d(liveness={"send": "PING\r", "expect": "(a+)+$"}),
    "liveness_interval_too_small": _d(liveness={"send": "PING\r", "interval": 0.5}),
    "liveness_timeout_too_small": _d(liveness={"send": "PING\r", "timeout": 0.05}),
    "liveness_max_failures_zero": _d(liveness={"send": "PING\r", "max_failures": 0}),
    "liveness_args_on_tcp": _d(liveness={"send": "PING\r", "args": []}),
    "liveness_args_not_list": _d(transport="osc", liveness={"send": "/ping", "args": "f"}),
    "liveness_arg_value_its_type_cannot_take": _d(
        transport="osc", liveness={"send": "/ping", "args": [{"type": "f", "value": "abc"}]},
    ),
    "liveness_line_placeholder_names_nothing": _d(
        default_config={"zone": 1}, liveness={"send": "PING {zne}\r"},
    ),
    # --- what a send carries, at every origin ---
    "command_arg_needs_a_whole_number": _d(
        transport="osc", commands={"beep": {"address": "/beep", "args": [{"type": "h", "value": 1.5}]}},
    ),
    "command_arg_with_no_value": _d(
        transport="osc", commands={"beep": {"address": "/beep", "args": [{"type": "i"}]}},
    ),
    "command_query_param_placeholder_names_nothing": _d(
        transport="http",
        commands={"set": {"path": "/z", "query_params": {"z": "{lvl}"}, "params": {"level": {"type": "integer"}}}},
    ),
    "setting_write_placeholder_names_nothing": _d(
        state_variables={"level": {"type": "integer", "label": "Level"}},
        device_settings={"level": {"type": "integer", "write": {"send": "LVL {vlaue}\r"}}},
    ),
    "start_up_message_arg_null_value": _d(
        transport="osc", on_connect=[{"address": "/subscribe", "args": [{"type": "d", "value": None}]}],
    ),
    # --- actions / quick_actions ---
    "quick_actions_not_list": _d(quick_actions="noop"),
    "quick_action_entry_empty": _d(quick_actions=[""]),
    "quick_action_unknown_command": _d(quick_actions=["ghost"]),
    "actions_not_list": _d(actions={"id": "noop"}),
    "action_not_mapping": _d(actions=["noop"]),
    "action_missing_id": _d(actions=[{"kind": "command"}]),
    "action_duplicate_id": _d(actions=[{"id": "noop"}, {"id": "noop"}]),
    "action_unknown_kind": _d(actions=[{"id": "noop", "kind": "wizardry"}]),
    "action_label_not_string": _d(actions=[{"id": "noop", "label": 5}]),
    "action_icon_not_string": _d(actions=[{"id": "noop", "icon": 5}]),
    "action_bad_availability": _d(actions=[{"id": "noop", "availability": "sometimes"}]),
    "action_confirm_bad_type": _d(actions=[{"id": "noop", "confirm": 5}]),
    "action_names_file_command": _d(
        commands={"noop": {"send": "N"}, "dump": {"send": "DUMP", "returns_file": True}},
        actions=[{"id": "backup", "command": "dump"}],
        quick_actions=["dump"],
    ),
    "action_param_map": _d(
        actions=[{"id": "noop", "params": {"level": {"type": "string", "map": {"a": "1"}}}}]
    ),
    "action_params_not_mapping": _d(actions=[{"id": "noop", "params": ["level"]}]),
    "action_url_on_command_kind": _d(actions=[{"id": "noop", "url": "http://x"}]),
    "action_link_url_empty": _d(actions=[{"id": "web", "kind": "link", "url": ""}]),
    "action_visible_when_not_mapping": _d(actions=[{"id": "noop", "visible_when": "power"}]),
    "action_visible_when_any_empty": _d(actions=[{"id": "noop", "visible_when": {"any": []}}]),
    "action_visible_when_missing_key": _d(actions=[{"id": "noop", "visible_when": {"operator": "eq"}}]),
    "action_visible_when_unknown_operator": _d(actions=[{"id": "noop", "visible_when": {"key": "device.x.power", "operator": "resembles"}}]),
    "action_command_undeclared": _d(actions=[{"id": "ghost"}]),
    "action_setup_kind_in_yaml": _d(actions=[{"id": "provision", "kind": "setup"}]),
    "action_param_pattern_redos": _d(actions=[{"id": "noop", "params": {"level": {"pattern": "(a+)+$"}}}]),
    # --- state variables ---
    "state_variables_not_mapping": _d(state_variables=["power"]),
    "state_variable_not_dict": _d(state_variables={"power": "string"}),
    "state_variable_unknown_type": _d(state_variables={"power": {"type": "voltage", "label": "Power"}}),
    "state_variable_missing_label": _d(state_variables={"power": {"type": "string"}}),
    "state_variable_unit_not_string": _d(state_variables={"power": {"type": "string", "label": "Power", "unit": 5}}),
    "state_variable_control_not_bool": _d(state_variables={"power": {"type": "string", "label": "Power", "control": "yes"}}),
    "state_variable_secret_true": _d(state_variables={"token": {"type": "string", "label": "Token", "secret": True}}),
    "state_variable_bad_cloud_priority": _d(state_variables={"power": {"type": "string", "label": "Power", "cloud_priority": "urgent"}}),
    "state_variable_scale_not_numeric": _d(state_variables={"power": {"type": "string", "label": "Power", "scale": 2}}),
    "state_variable_scale_zero": _d(state_variables={"power": {"type": "integer", "label": "Power", "scale": 0}}),
    "command_param_offset_not_numeric": _d(commands={"noop": {"send": "NOOP {x}\r", "params": {"x": {"type": "string", "offset": 1}}}}),
    "action_param_offset": _d(actions=[{"id": "noop", "kind": "command", "params": {"x": {"type": "integer", "offset": 1}}}]),
    # --- frame_parser ---
    "frame_parser_not_mapping": _d(frame_parser="length_prefix"),
    "frame_parser_bad_header_size": _d(frame_parser={"type": "length_prefix", "header_size": 3}),
    "frame_parser_header_offset_not_int": _d(frame_parser={"type": "length_prefix", "header_offset": "two"}),
    "frame_parser_length_offset_negative": _d(frame_parser={"type": "length_prefix", "length_offset": -1}),
    "frame_parser_bad_endian": _d(frame_parser={"type": "length_prefix", "length_endian": "mid"}),
    "frame_parser_fixed_bad_length": _d(frame_parser={"type": "fixed_length", "length": 0}),
    "frame_parser_unknown_type": _d(frame_parser={"type": "crc16"}),
    "frame_parser_missing_type": _d(frame_parser={"header_size": 2}),
    # --- send_frame ---
    "send_frame_not_mapping": _d(send_frame="length_prefix"),
    "send_frame_unknown_type": _d(send_frame={"type": "delimiter"}),
    "send_frame_bad_length_size": _d(send_frame={"length_size": 0}),
    "send_frame_bad_endian": _d(send_frame={"length_endian": "mid"}),
    "send_frame_header_not_string": _d(send_frame={"header": 5}),
    # --- child_entity_types ---
    "child_entity_types_not_mapping": _d(child_entity_types=["zone"]),
    "child_type_name_empty": _d(child_entity_types={"": {}}),
    "child_type_name_with_dot": _d(child_entity_types={"zone.a": {}}),
    "child_type_name_with_glob": _d(child_entity_types={"zone*": {}}),
    "child_type_def_not_mapping": _d(child_entity_types={"zone": "outputs"}),
    "child_id_format_not_mapping": _child_type(id_format="integer"),
    "child_id_format_unknown_type": _child_type(id_format={"type": "uuid"}),
    "child_id_format_min_not_int": _child_type(id_format={"min": "one"}),
    "child_id_format_min_greater_than_max": _child_type(id_format={"min": 8, "max": 1}),
    "child_id_format_pad_width_negative": _child_type(id_format={"pad_width": -1}),
    "child_state_variables_not_mapping": _child_type(state_variables=["level"]),
    "child_state_variable_not_mapping": _child_type(state_variables={"level": "number"}),
    "child_state_variable_unknown_type": _child_type(state_variables={"level": {"type": "voltage"}}),
    "child_state_variable_bad_cloud_priority": _child_type(state_variables={"level": {"type": "number", "cloud_priority": "urgent"}}),
    "child_state_variable_unit_not_string": _child_type(state_variables={"level": {"type": "number", "unit": 5}}),
    "child_state_variable_secret_not_bool": _child_type(state_variables={"token": {"type": "string", "secret": "no"}}),
    "child_state_variable_control_not_bool": _child_type(state_variables={"level": {"type": "number", "control": "yes"}}),
    "child_state_variable_offset_not_numeric": _child_type(state_variables={"level": {"type": "boolean", "offset": 1}}),
    # --- child instances roster ---
    "instances_not_mapping": _instances([4]),
    "instances_count_from_state_not_string": _instances({"count": 4, "count_from_state": 5}),
    "instances_count_from_state_undeclared": _instances({"count": 4, "count_from_state": "zones"}),
    # count_from_state follows the device beside count_from only.
    "instances_count_from_state_beside_count": _instances({"count": 4, "count_from_state": "power"}),
    "instances_count_from_state_beside_ids": _instances({"ids": [1, 2], "count_from_state": "power"}),
    "instances_count_from_state_beside_ids_from": _d(
        default_config={"zone_list": "1,2"},
        child_entity_types={"zone": {**_CHILD_TYPES["zone"],
                                     "instances": {"ids_from": "zone_list", "count_from_state": "power"}}},
    ),
    "instances_no_source": _instances({}),
    "instances_two_sources": _instances({"count": 4, "ids": [1, 2]}),
    "instances_ids_empty": _instances({"ids": []}),
    "instances_ids_non_scalar": _instances({"ids": [[1]]}),
    "instances_ids_non_integer": _instances({"ids": ["left"]}),
    "instances_count_zero": _instances({"count": 0}),
    "instances_count_exceeds_max": _instances({"count": 99}),
    "instances_count_with_string_ids": _instances(
        {"count": 4}, id_format={"type": "string"}
    ),
    "instances_count_from_not_string": _instances({"count_from": 5}),
    "instances_count_from_undeclared_field": _instances({"count_from": "zone_count"}),
    "instances_count_from_with_string_ids": _d(
        default_config={"zone_count": 4},
        child_entity_types={"zone": {
            "id_format": {"type": "string"},
            "state_variables": {"level": {"type": "number", "label": "Level"}},
            "instances": {"count_from": "zone_count"},
        }},
    ),
    "instances_label_not_string": _instances({"count": 4, "label": 5}),
    # --- polling / each_child queries ---
    "polling_not_mapping": _d(polling=["power?"]),
    "polling_interval_inert": _d(polling={"interval": 5, "queries": ["PWR?\r"]}),
    "polling_query_bad_mapping": _d(polling={"queries": [{"foo": 1}]}),
    "polling_when_not_string": _d(polling={"queries": [{"send": "PWR?\r", "when": 5}]}),
    "polling_when_undeclared_field": _d(polling={"queries": [{"send": "PWR?\r", "when": "has_zones"}]}),
    # `when_state:` reads the device's own state: a name that is not a
    # device-level variable never shuts the gate, and a value the variable
    # cannot take never opens it.
    "when_state_not_mapping": _d(
        polling={"queries": [{"send": "PWR?\r", "when_state": "standby"}]}
    ),
    "when_state_undeclared_variable": _d(
        polling={"queries": [{"send": "PWR?\r", "when_state": {"standby": False}}]}
    ),
    "when_state_child_variable": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [{"send": "PWR?\r", "when_state": {"level": 1}}]},
    ),
    "when_state_empty_list": _d(
        polling={"queries": [{"send": "PWR?\r", "when_state": {"power": []}}]}
    ),
    "when_state_boolean_quoted": _d(
        state_variables={"standby": {"type": "boolean", "label": "Standby"}},
        polling={"when_state": {"standby": "false"}, "queries": ["PWR?\r"]},
    ),
    "when_state_integer_wrong_type": _d(
        state_variables={"mode": {"type": "integer", "label": "Mode"}},
        on_connect=[{"send": "MODE?\r", "when_state": {"mode": [0, "2"]}}],
    ),
    "when_state_number_wrong_type": _d(
        state_variables={"temp": {"type": "number", "label": "Temp"}},
        polling={"when_state": {"temp": True}, "queries": ["PWR?\r"]},
    ),
    "when_state_enum_unknown_value": _d(
        state_variables={
            "power": {"type": "enum", "label": "Power", "values": ["on", "standby"]}
        },
        polling={"when_state": {"power": "sleep"}, "queries": ["PWR?\r"]},
    ),
    # One option listed twice: 1.0 is the number 1, and a labelled entry is
    # its value.
    "enum_value_listed_twice": _d(
        commands={
            "noop": {"send": "NOOP\r"},
            "set_mode": {
                "send": "MODE {mode}\r",
                "params": {"mode": {"type": "enum", "values": [1, 2, 1.0]}},
            },
        },
        state_variables={
            "power": {
                "type": "enum",
                "label": "Power",
                "values": ["on", {"value": "standby", "label": "Standby"}, {"value": "on", "label": "On"}],
            }
        },
    ),
    "when_state_string_bare_boolean": _d(
        polling={"when_state": {"power": True}, "queries": ["PWR?\r"]},
    ),
    "when_state_string_not_text": _d(
        polling={"when_state": {"power": 1}, "queries": ["PWR?\r"]},
    ),
    "when_state_string_empty": _d(
        polling={"when_state": {"power": ""}, "queries": ["PWR?\r"]},
    ),
    "each_child_undeclared_type": _d(
        polling={"queries": [{"each_child": "relay", "send": "Z{child_id}?\r"}]}
    ),
    "each_child_without_instances": _d(
        child_entity_types={"zone": {
            "state_variables": {"level": {"type": "number", "label": "Level"}},
        }},
        polling={"queries": [{"each_child": "zone", "send": "Z{child_id}?\r"}]},
    ),
    "each_child_missing_send": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [{"each_child": "zone"}]},
    ),
    "each_child_send_without_child_id": _d(
        child_entity_types=dict(_CHILD_TYPES),
        polling={"queries": [{"each_child": "zone", "send": "ZALL?\r"}]},
    ),
    "on_connect_bad_mapping_osc_variant": _d(
        transport="osc", on_connect=[{"foo": 1}]
    ),
    # --- then_query (a response rule's follow-up queries) ---
    "then_query_on_json_rule": _resp(json=True, set={"power": "p"}, then_query=["PWR?\r"]),
    "then_query_on_osc_rule": _d(
        transport="osc", responses=[{"address": "/power", "then_query": ["/power"]}]
    ),
    "then_query_empty": _resp(match="CHG", then_query=[]),
    "then_query_not_list": _resp(match="CHG", then_query="PWR?\r"),
    "then_query_child_id_without_child_set": _resp(match="CHG", then_query=["Z{child_id}?\r"]),
    "then_query_child_id_two_child_types": _d(
        child_entity_types={**_CHILD_TYPES, "bus": _CHILD_TYPES["zone"]},
        responses=[{
            "match": r"LINK (\d) (\d)",
            "child_set": [
                {"type": "zone", "id": "$1", "state": {"level": "0"}},
                {"type": "bus", "id": "$2", "state": {"level": "0"}},
            ],
            "then_query": ["Z{child_id}?\r"],
        }],
    ),
    "then_query_reads_what_rule_wrote": _resp(
        match=r"PWR=(\w+)", set={"power": "$1"},
        then_query=[{"send": "PWR?\r", "query_for": "power"}],
    ),
    "then_query_reads_what_rule_wrote_for_child": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{
            "match": r"ZONE(\d) LVL (\d+)",
            "child_set": [{"type": "zone", "id": "$1", "state": {"level": "$2"}}],
            "then_query": [{"send": "L{child_id}?\r", "query_for": "level"}],
        }],
    ),
    "then_query_child_query_for_not_child_variable": _d(
        child_entity_types=dict(_CHILD_TYPES),
        responses=[{
            "match": r"ZONE(\d) ON",
            "child_set": [{"type": "zone", "id": "$1", "state": {"level": "1"}}],
            "then_query": [{"send": "P{child_id}?\r", "query_for": "power"}],
        }],
    ),
    "then_query_each_child_undeclared_type": _resp(
        match="CHG", then_query=[{"each_child": "relay", "send": "R{child_id}?\r"}]
    ),
    "then_query_when_undeclared_field": _resp(
        match="CHG", then_query=[{"send": "PWR?\r", "when": "meters_on"}]
    ),
    "then_query_placeholder_names_nothing": _resp(
        match="CHG", then_query=["PWR {unit}?\r"]
    ),
    # --- read_back (a command's own read-back queries) ---
    "read_back_not_a_query": _d(commands={"set": {"send": "S\r", "read_back": 5}}),
    "read_back_empty_list": _d(commands={"set": {"send": "S\r", "read_back": []}}),
    "read_back_blank_entry": _d(commands={"set": {"send": "S\r", "read_back": ["G\r", " "]}}),
    "read_back_true_on_send_command": _d(commands={"set": {"send": "S\r", "read_back": True}}),
    "read_back_on_udp_command": _d(
        commands={"wake": {"udp": {"payload": "W", "port": 9}, "read_back": "G\r"}}
    ),
    "read_back_names_itself": _d(commands={"set": {"send": "S\r", "read_back": "set"}}),
    "read_back_names_a_command_that_reads_back": _d(
        commands={
            "set": {"send": "S\r", "read_back": "get"},
            "get": {"send": "G\r", "read_back": "G\r"},
        }
    ),
    "read_back_named_command_has_a_param_this_one_lacks": _d(
        commands={
            "set": {"send": "S\r", "read_back": ["get"]},
            "get": {"send": "G{zone}\r", "params": {"zone": {"type": "integer"}}},
        }
    ),
    "read_back_osc_not_an_address": _d(
        transport="osc",
        commands={"set": {"address": "/fader", "read_back": "fader"}},
    ),
    "read_back_placeholder_names_nothing": _d(
        commands={
            "set": {
                "send": "S{zone}\r",
                "params": {"zone": {"type": "integer"}},
                "read_back": "G{zon}\r",
            }
        }
    ),
    # --- {name} placeholders ---
    "command_placeholder_names_nothing": _d(
        commands={
            "set_level": {
                "send": "LVL {param1}\r",
                "params": {"lvl": {"type": "integer"}},
            }
        }
    ),
    # A name the platform fills, written where nothing fills it.
    "command_names_the_child_id_it_does_not_declare": _d(
        child_entity_types=_CHILD_TYPES,
        commands={"set": {"send": "Z{child_id} {level}\r", "params": {"level": {"type": "integer"}}}},
    ),
    "poll_line_sent_once_names_the_child_id": _d(polling={"queries": ["Z{child_id}?\r"]}),
    "poll_line_names_a_push_token": _d(polling={"queries": ["REG {push_session}\r"]}),
    "response_placeholder_names_nothing": _d(
        responses=[{"match": "ZONE {zone_count}", "set": {"power": "true"}}]
    ),
    # Compiles as written (an escaped brace) and not once the default is in:
    # a setting's value goes in as literal text, and \x needs hex digits.
    "response_pattern_fails_under_the_defaults": _d(
        default_config={"unit": "x"},
        responses=[{"match": r"A\{unit}PWR (on|off)", "set": {"power": "$1"}}],
    ),
}


def _current_verdicts() -> dict[str, list[str]]:
    return {name: _validate(case) for name, case in CASES.items()}


def test_every_case_is_rejected():
    """Every synthetic case must trip at least one validation error."""
    clean = [n for n, errs in _current_verdicts().items() if not errs]
    assert clean == [], f"cases that unexpectedly validated clean: {clean}"


def test_rejection_messages_match_fixture():
    expected = json.loads(FIXTURE.read_text(encoding="utf-8"))
    actual = _current_verdicts()
    assert sorted(actual) == sorted(expected), (
        "case list changed — regenerate the fixture "
        "(python tests/test_driver_validation_messages.py --regen)"
    )
    for name in sorted(expected):
        assert actual[name] == expected[name], (
            f"validation messages changed for '{name}':\n"
            f"  expected: {expected[name]}\n"
            f"  actual:   {actual[name]}"
        )


def test_cases_fixture_matches_case_table():
    """The exported case inputs must match CASES exactly.

    Consumers of the rules module replay the exported inputs, so an edited
    case that isn't re-exported would leave them proving parity against a
    stale corpus.
    """
    exported = json.loads(CASES_FIXTURE.read_text(encoding="utf-8"))
    assert exported == CASES, (
        "case inputs changed — regenerate the fixtures "
        "(python tests/test_driver_validation_messages.py --regen)"
    )


def test_the_recorded_messages_read_plainly():
    """The Driver Builder shows these to an author as they are."""
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    dashed = [m for messages in recorded.values() for m in messages if "\u2014" in m]
    assert dashed == []


# Where an author's driver is judged: drivers.check, the loader's validate
# (the Builder's Validate and save, the AI's driver tool) and the simulator
# validator. Whatever loads with them can put a sentence in front of the
# author, so the scan reads every module they import, not a list of files.
_AUTHOR_CHECKS = (
    "openavc.drivers.check",
    "openavc.drivers.driver_loader",
    "openavc.simulator.validate",
)


def _modules_an_author_check_loads() -> list[Path]:
    """This checkout's modules a fresh interpreter holds once the author
    checks are imported."""
    program = (
        "import importlib, json, sys\n"
        f"sys.path.insert(0, {str(_ROOT)!r})\n"
        "for name in sys.argv[1:]:\n"
        "    importlib.import_module(name)\n"
        "print(json.dumps(sorted(\n"
        "    m.__file__ for n, m in list(sys.modules.items())\n"
        "    if n.split('.')[0] == 'openavc' and getattr(m, '__file__', None)\n"
        ")))\n"
    )
    ran = subprocess.run(
        [sys.executable, "-c", program, *_AUTHOR_CHECKS],
        capture_output=True, text=True, cwd=_ROOT, check=True,
    )
    loaded = [Path(name).resolve() for name in json.loads(ran.stdout)]
    package = _ROOT / "openavc"
    assert all(path.is_relative_to(package) for path in loaded), (
        "the checks loaded another tree's openavc package"
    )
    return loaded


def _dashed_prose(node: Any) -> bool:
    """A string literal with an em dash in it. A dash alone is no punctuation
    in a sentence: it is the glyph a monitor shows for no reading
    (core/monitors, which the map lookup every value map asks reads numbers
    through)."""
    import ast

    text = node.value if isinstance(node, ast.Constant) else None
    return isinstance(text, str) and "\u2014" in text and text.strip() != "\u2014"


def test_every_message_an_author_check_can_show_reads_plainly():
    """The corpus reaches only some rules, so read every string the modules
    behind the author's checks build: any literal that is not a docstring is
    message text (a check's sentence, a log line, a schema description)."""
    import ast

    sources = _modules_an_author_check_loads()
    names = {path.relative_to(_ROOT).as_posix() for path in sources}
    assert {
        "openavc/drivers/avcdriver_semantic.py",
        "openavc/drivers/python_info.py",
        "openavc/simulator/validate.py",
    } <= names, "the scan must read the checks themselves"
    dashed = []
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        dashed += [
            f"{path.relative_to(_ROOT).as_posix()}:{node.lineno}: {node.value!r}"
            for node in ast.walk(tree)
            if _dashed_prose(node) and id(node) not in docstrings
        ]
    assert dashed == []


def _write_fixture(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, indent=1, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    if "--regen" in sys.argv:
        # Every case must survive a JSON round-trip unchanged, or the
        # exported corpus would silently diverge from what this file tests.
        round_tripped = json.loads(json.dumps(CASES))
        if round_tripped != CASES:
            print(
                "CASES is not JSON-round-trip-safe (non-string dict key, "
                "tuple, or similar) — fix the case before exporting",
                file=sys.stderr,
            )
            sys.exit(1)
        _write_fixture(FIXTURE, _current_verdicts())
        _write_fixture(CASES_FIXTURE, CASES)
        print(f"wrote {FIXTURE} ({len(CASES)} cases)")
        print(f"wrote {CASES_FIXTURE}")
    else:
        print("run with --regen to rewrite the fixtures", file=sys.stderr)
        sys.exit(2)
