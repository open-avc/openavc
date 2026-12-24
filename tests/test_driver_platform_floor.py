"""min_platform_version is computed from the contract, not remembered.

Every field the platform grew carries the release that grew it (``since`` in
the driver-contract registry). That makes "what platform does this driver
need" a property of the definition rather than something an author has to
recall, and it makes an under-declared ``min_platform_version`` catchable:
the install gate honours the declaration, so a driver claiming too low a
floor installs on a release that reads the file, silently ignores the fields
it doesn't know, and runs wrong.

Covered here: the computation (which fields, which nesting, which enum
values), the rule that compares it against the declaration, that both driver
formats get the same verdict, and a sweep proving no shipped driver is
currently under-declared.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from openavc.drivers import spec
from openavc.drivers.avcdriver_semantic import (
    platform_version_errors,
    validate_driver_definition,
)
from openavc.drivers.python_info import python_driver_info_issues
from openavc.drivers.spec import (
    parse_version,
    platform_requirements,
    required_platform_version,
)
from tests import gates
from tests.driver_library import DRIVERS_ROOT, yaml_driver_files


def _d(**over):
    """A minimal valid definition with per-case overrides."""
    base = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "commands": {"noop": {"send": "NOOP\r"}},
        "state_variables": {"power": {"type": "string", "label": "Power"}},
    }
    base.update(over)
    return base


# --- what the walk finds -----------------------------------------------------


def test_a_plain_driver_has_no_floor():
    """Nothing gated, nothing to declare."""
    assert platform_requirements(_d()) == []
    assert required_platform_version(_d()) is None
    assert platform_version_errors(_d(), require_declaration=True) == []


def test_a_top_level_field_reports_its_own_floor():
    reqs = platform_requirements(_d(web_ui=True))
    assert reqs == [("web_ui", "0.24.0")]


def test_the_highest_floor_wins_and_every_field_is_still_listed():
    definition = _d(
        web_ui=True,                       # 0.24.0
        command_suffix="\r",               # 0.23.0
        liveness={"send": "P\r", "interval": 30},   # 0.22.0
    )
    reqs = dict(platform_requirements(definition))
    assert reqs == {
        "web_ui": "0.24.0",
        "command_suffix": "0.23.0",
        "liveness": "0.22.0",
    }
    assert required_platform_version(definition) == "0.24.0"


def test_a_nested_field_is_reported_by_its_path():
    definition = _d(
        commands={
            "say": {
                "send": "SAY {text}\r",
                "params": {"text": {"type": "string", "trim": False}},
            }
        }
    )
    assert platform_requirements(definition) == [
        ("commands.say.params.text.trim", "0.22.0")
    ]


def test_an_enum_value_can_carry_its_own_floor():
    """Whole fields aren't the only thing that lands in a release.

    ``config_schema`` shipped long before its ``table`` row editor did, so
    the floor belongs to the value, not the field.
    """
    text = _d(config_schema={"notes": {"type": "text", "label": "Notes"}})
    assert platform_requirements(text) == []

    table = _d(
        config_schema={
            "registers": {
                "type": "table",
                "label": "Registers",
                "columns": {"addr": {"type": "integer"}},
            }
        }
    )
    assert platform_requirements(table) == [
        ("config_schema.registers.type: table", "0.23.0")
    ]


def test_an_alternative_shape_does_not_impose_its_floor():
    """``on_connect`` holds three unrelated shapes in one list.

    A bare string is the oldest of them. It must not pick up the floor of
    the per-child template that shares the list, or every driver written
    before child entities existed would read as needing them.
    """
    assert platform_requirements(_d(on_connect=["PWR?\r"])) == []

    gated = _d(on_connect=[{"send": "LVL?\r", "when": "enable_meters"}])
    assert platform_requirements(gated) == [("on_connect[0].when", "0.23.0")]

    per_child = _d(
        child_entity_types={"input": {"label": "Input"}},
        on_connect=[{"each_child": "input", "send": "IN{child_id}?\r"}],
    )
    assert dict(platform_requirements(per_child))["on_connect[0]"] == "0.22.0"


# --- the rule ----------------------------------------------------------------


def test_an_undershooting_declaration_is_rejected_and_names_the_field():
    errors = platform_version_errors(_d(min_platform_version="0.23.0", web_ui=True))
    assert len(errors) == 1
    assert "web_ui" in errors[0]
    assert "0.24.0" in errors[0]
    assert "0.23.0" in errors[0]


def test_a_sufficient_declaration_passes():
    assert platform_version_errors(_d(min_platform_version="0.24.0", web_ui=True)) == []
    assert platform_version_errors(_d(min_platform_version="1.2.0", web_ui=True)) == []


def test_a_pre_release_declaration_is_older_than_its_release():
    """The version rule's order: a release candidate is older than its
    release, so declaring one undershoots a field that release grew, as the
    install gate reads that declaration."""
    for declared in ("0.24.0-rc1", "0.24.0rc1"):
        errors = platform_version_errors(_d(min_platform_version=declared, web_ui=True))
        assert len(errors) == 1, declared
        assert 'Raise it to "0.24.0"' in errors[0]
    assert platform_version_errors(_d(min_platform_version="0.25.0-rc1", web_ui=True)) == []


def test_a_missing_declaration_is_only_a_publishing_error():
    """Local authoring has no install gate to satisfy; publishing does."""
    definition = _d(web_ui=True)
    assert platform_version_errors(definition) == []

    errors = platform_version_errors(definition, require_declaration=True)
    assert len(errors) == 1
    assert "0.24.0" in errors[0] and "web_ui" in errors[0]


def test_a_declaration_that_is_not_a_version_is_reported():
    errors = platform_version_errors(_d(min_platform_version="latest", web_ui=True))
    assert len(errors) == 1
    assert "version number" in errors[0]


def test_the_message_stops_listing_fields_but_says_how_many_it_dropped():
    definition = _d(
        min_platform_version="0.9.0",
        commands={
            f"cmd{i}": {"send": f"C{i}\r", "query_for": "power"}
            for i in range(9)
        },
    )
    (message,) = platform_version_errors(definition)
    assert "(+5 more)" in message


def test_the_rule_runs_in_strict_validation_only():
    """The loader must never drop a driver over this.

    A driver written for a newer platform vanishing at load takes its
    devices offline with it — worse than the wrong declaration. Authoring
    gates are where it belongs.
    """
    definition = _d(min_platform_version="0.23.0", web_ui=True)
    assert validate_driver_definition(definition) == []
    assert any(
        "min_platform_version" in err
        for err in validate_driver_definition(definition, strict=True)
    )


def test_a_python_driver_gets_the_same_verdict():
    info = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "min_platform_version": "0.36.0",
        "state_variables": {"level": {"type": "number", "label": "Level", "scale": 0.1}},
    }
    assert any("0.37.0" in issue and "scale" in issue for issue in python_driver_info_issues(info))

    info["min_platform_version"] = "0.37.0"
    assert not any("min_platform_version" in i for i in python_driver_info_issues(info))


# --- the floors that are not a field -----------------------------------------


def _python(**over):
    info = {"id": "acme_widget", "name": "Acme Widget", "transport": "tcp"}
    info.update(over)
    return info


def test_a_python_driver_loads_only_from_0_25_0():
    """0.24.x and earlier shipped the platform under another package name, so
    a Python driver, which imports openavc, loads on none of them."""
    (message,) = platform_version_errors(_python(min_platform_version="0.24.0"), tier="python")
    assert 'min_platform_version is "0.24.0"' in message
    assert "Python driver" in message and 'Raise it to "0.25.0"' in message
    assert any("0.25.0" in i for i in python_driver_info_issues(_python(min_platform_version="0.24.1")))

    assert platform_version_errors(_python(min_platform_version="0.25.0"), tier="python") == []
    assert platform_version_errors(_d(min_platform_version="0.24.0")) == []


def test_a_python_driver_needs_no_declaration_for_its_format_alone():
    """The format sets the floor a declaration may not undershoot; it asks
    for no declaration where nothing else does."""
    assert platform_version_errors(_python(), tier="python") == []
    assert platform_version_errors(_python(), require_declaration=True, tier="python") == []
    scaled = _python(state_variables={"level": {"type": "number", "label": "Level", "scale": 0.1}})
    (message,) = platform_version_errors(scaled, require_declaration=True, tier="python")
    assert 'Add min_platform_version: "0.37.0"' in message


def test_a_serial_setting_written_as_a_word_needs_the_release_that_reads_words():
    serial = {"transport": "serial", "default_config": {"parity": "Even", "baudrate": 9600}}
    (message,) = platform_version_errors(_d(min_platform_version="0.40.0", **serial))
    assert 'default_config.parity written "Even"' in message
    assert 'Write it "E"' in message
    assert 'raise min_platform_version to "0.41.0"' in message

    assert platform_version_errors(_d(min_platform_version="0.41.0", **serial)) == []
    lettered = {"transport": "serial", "default_config": {"parity": "e"}}
    assert platform_version_errors(_d(min_platform_version="0.40.0", **lettered)) == []


def test_every_misread_setting_is_named_with_its_fix():
    config = {"parity": "Odd", "baudrate": "19200.0"}
    (message,) = platform_version_errors(
        _d(transport="serial", default_config=config, min_platform_version="0.30.0")
    )
    assert 'default_config.baudrate written "19200.0" or default_config.parity written "Odd"' in message
    assert 'Write them 19200 and "O"' in message


def test_a_word_spelling_with_no_declaration_is_only_a_publishing_error():
    definition = _d(transport="serial", default_config={"flow_control": "Hardware (RTS/CTS)"})
    assert platform_version_errors(definition) == []
    (message,) = platform_version_errors(definition, require_declaration=True)
    assert 'Write it "hardware"' in message
    assert 'add min_platform_version: "0.41.0"' in message


def test_a_python_drivers_serial_settings_are_held_to_the_same_forms():
    info = _python(transport="serial", default_config={"parity": "Even"}, min_platform_version="0.40.0")
    assert any("0.41.0" in i and '"Even"' in i for i in python_driver_info_issues(info))


def _http(line: str, **over) -> dict:
    return _d(**{"transport": "http", "polling": {"queries": [line]}, **over})


@pytest.mark.parametrize("line", [
    "POST /api/status",
    "get /api/status",
    'PUT /api/x {"a": 1}',
    '/api/x {"a": 1}',
    "/api/x and more",
])
def test_a_request_line_with_more_than_a_path_needs_the_release_that_reads_it(line):
    """Releases before 0.42.0 send the whole line as the path of a GET."""
    (message,) = platform_version_errors(_http(line, min_platform_version="0.41.0"))
    assert "polling.queries[0]" in message and "before 0.42.0" in message
    assert 'raise min_platform_version to "0.42.0"' in message
    assert platform_version_errors(_http(line, min_platform_version="0.42.0")) == []


@pytest.mark.parametrize("line", ["/api/status", "api/status?x=1", "/out/{host}/level", "noop"])
def test_a_bare_path_or_a_command_name_needs_no_newer_release(line):
    definition = _http(line, commands={"noop": {"method": "POST", "path": "/noop"}})
    assert platform_version_errors(definition, require_declaration=True) == []


def test_a_command_named_like_a_request_line_runs_as_the_command():
    definition = _http("POST /noop", commands={"POST /noop": {"method": "POST", "path": "/noop"}})
    assert platform_version_errors(definition, require_declaration=True) == []


def test_every_request_line_a_driver_sends_on_its_own_is_read():
    definition = _http(
        "/status",
        on_connect=["POST /login"],
        responses=[{"match": "x", "set": {"power": "$0"}, "then_query": ["POST /a"]}],
        commands={"on": {"method": "POST", "path": "/on", "read_back": "POST /b"}},
        child_entity_types={"output": {
            "label": "Output", "id_format": {"type": "integer"},
            "state_variables": {"input": {"type": "integer", "label": "Input"}},
        }},
    )
    definition["polling"]["queries"].append({"each_child": "output", "send": "POST /out/{child_id}"})
    (message,) = platform_version_errors({**definition, "min_platform_version": "0.41.0"})
    for place in ("on_connect[0]", "responses[0].then_query[0]", "commands.on.read_back", "polling.queries[1]"):
        assert place in message
    assert "polling.queries[0]" not in message


def test_a_request_line_with_no_declaration_is_only_a_publishing_error():
    assert platform_version_errors(_http("POST /api/status")) == []
    (message,) = platform_version_errors(_http("POST /api/status"), require_declaration=True)
    assert 'add min_platform_version: "0.42.0"' in message


def test_a_line_of_another_transport_is_not_a_request_line():
    for transport in ("tcp", "serial", "udp"):
        definition = _http("GET STATUS", transport=transport)
        assert platform_version_errors(definition, require_declaration=True) == []


def test_the_author_is_told_where_the_driver_is_written():
    definition = _http("POST /api/status", min_platform_version="0.41.0")
    assert any("before 0.42.0" in e for e in validate_driver_definition(definition, strict=True))
    assert not any("0.42.0" in e for e in validate_driver_definition(definition))


def test_the_highest_floor_is_the_one_named():
    """One sentence: the floor that covers every other. Fixing it the other
    way (writing the letter) shows the next."""
    info = _python(transport="serial", default_config={"parity": "Even"}, min_platform_version="0.24.0")
    (message,) = platform_version_errors(info, tier="python")
    assert "0.41.0" in message and "0.25.0" not in message

    info["default_config"] = {"parity": "E"}
    (message,) = platform_version_errors(info, tier="python")
    assert "0.25.0" in message


# --- the annotations themselves ----------------------------------------------


def _annotated_nodes(node, seen=frozenset()):
    """Every registry node carrying a floor, with the versions it names."""
    if not isinstance(node, dict):
        return
    if node.get("since"):
        yield node["since"]
    if node.get("enhancement_since"):
        yield node["enhancement_since"]
    yield from (node.get("since_values") or {}).values()
    yield from (node.get("yaml_since_values") or {}).values()
    if "ref" in node and node["ref"] not in seen:
        yield from _annotated_nodes(spec.DEFS[node["ref"]], seen | {node["ref"]})
    for sub in (node.get("fields") or {}).values():
        yield from _annotated_nodes(sub, seen)
    for key in ("items", "extra", "prop_names"):
        yield from _annotated_nodes(node.get(key), seen)
    for combinator in ("one_of", "any_of", "all_of"):
        for branch in node.get(combinator, ()):
            yield from _annotated_nodes(branch, seen)


def test_every_declared_floor_is_a_version_number():
    """A typo'd floor is inert: nothing would ever compare against it."""
    versions = [v for f in spec.FIELDS.values() for v in _annotated_nodes(f)]
    assert versions, "no since annotations found — did the key get renamed?"
    bad = sorted({v for v in versions if parse_version(v) is None})
    assert not bad, f"since values that are not version numbers: {bad}"


def test_a_floor_reaches_the_published_documentation():
    """The sentence an author reads is rendered from the enforced value.

    Written twice, the prose and the rule drift; the prose is what a driver
    author actually goes by, so the drift lands on them.
    """
    doc = spec.node_doc(spec.FIELDS["web_ui"])
    assert doc.endswith("Requires platform 0.24.0.")
    kind = spec.node_doc(spec.DEFS["actionEntry"]["fields"]["kind"])
    assert 'Value "link" requires platform 0.24.0.' in kind


# --- enhancement fields ------------------------------------------------------
#
# A field that only makes a driver better (an older platform ignores it and the
# driver still runs correctly) names the release that acts on it without
# raising the driver's floor, so adopting it keeps the driver installable on
# the releases before.

_THEN_QUERY = spec.DEFS["responseEntry"]["fields"]["then_query"]


def _walk_nodes(node, seen=frozenset()):
    if not isinstance(node, dict):
        return
    yield node
    if "ref" in node and node["ref"] not in seen:
        yield from _walk_nodes(spec.DEFS[node["ref"]], seen | {node["ref"]})
    for sub in (node.get("fields") or {}).values():
        yield from _walk_nodes(sub, seen)
    for key in ("items", "extra", "prop_names"):
        yield from _walk_nodes(node.get(key), seen)
    for combinator in ("one_of", "any_of", "all_of"):
        for branch in node.get(combinator, ()):
            yield from _walk_nodes(branch, seen)


def test_an_enhancement_field_does_not_raise_the_floor():
    definition = _d(
        responses=[{"match": "^CHG$", "set": {}, "then_query": ["PWR?\r"]}],
        polling={"queries": ["PWR?\r"]},
    )
    assert platform_requirements(definition) == []
    assert required_platform_version(definition) is None
    # Declaring the release before it is not an error.
    definition["min_platform_version"] = "0.37.2"
    assert platform_version_errors(definition, require_declaration=True) == []


def test_a_field_inside_an_enhancement_does_not_raise_the_floor_either():
    """A field in a then_query entry is acted on only by a platform that acts
    on then_query, so its own floor (page_size's, here) sets none."""
    entry = {"each_child": "output", "send": "Q{child_id}\r", "page_size": 4}
    definition = _d(
        responses=[{"match": "^CHG$", "set": {}, "then_query": ["PWR?\r", entry]}],
        polling={"queries": ["PWR?\r"]},
    )
    assert platform_requirements(definition) == []
    # The same entry in the poll, which every platform acts on, sets its floor.
    polled = _d(polling={"queries": ["PWR?\r", entry]})
    assert ("polling.queries[1].page_size", "0.37.0") in platform_requirements(polled)


def test_an_enhancement_reaches_the_published_documentation():
    assert "enhancement_since" in _THEN_QUERY and "since" not in _THEN_QUERY
    assert spec.node_doc(_THEN_QUERY).endswith(
        "Takes effect on platform 0.38.0; an older platform ignores it and "
        "still runs the driver, so it does not raise min_platform_version."
    )


def test_no_field_is_both_a_floor_and_an_enhancement():
    both = [
        node.get("doc", "")[:60]
        for field in spec.FIELDS.values()
        for node in _walk_nodes(field)
        if node.get("since") and node.get("enhancement_since")
    ]
    assert not both, f"a field carries both since and enhancement_since: {both}"


def test_no_value_has_a_floor_for_every_driver_and_one_for_yaml_only():
    """A value either needs the release in every format or in YAML only."""
    both = [
        value
        for field in spec.FIELDS.values()
        for node in _walk_nodes(field)
        for value in set(node.get("since_values") or {})
        & set(node.get("yaml_since_values") or {})
    ]
    assert not both, f"values in both since_values and yaml_since_values: {both}"


# --- the shipped corpus ------------------------------------------------------
#
# A contract-wide property, checked over every driver: raising a floor in the
# registry is exactly the change that can turn a correct declaration into a
# wrong one, and this says so in the same commit rather than in the community
# repo's CI a day later. Names no product and reads no per-driver fixture.

CORPUS = yaml_driver_files()


@gates.skipif_missing(
    gates.DRIVER_CORPUS,
    None if CORPUS else f"no community drivers found at {DRIVERS_ROOT}",
)
@pytest.mark.parametrize("driver_path", CORPUS, ids=lambda p: p.name)
def test_no_shipped_driver_under_declares_its_floor(driver_path: Path) -> None:
    definition = yaml.safe_load(driver_path.read_text(encoding="utf-8"))
    assert isinstance(definition, dict), f"{driver_path.name} is not a mapping"
    errors = platform_version_errors(definition, require_declaration=True)
    assert not errors, f"{driver_path.name}: {errors[0]}"


def test_the_published_floor_pattern_takes_only_versions_the_rule_reads():
    """The install gate reads a declared floor by the version rule and lets a
    floor it cannot read through, so the catalog's schema takes only a floor
    the rule reads: ``0.41.0+build7`` would otherwise publish as a floor no
    release ever enforces."""
    import json
    import re

    from openavc.utils.version_rule import read_version

    pattern = re.compile(spec.FIELDS["min_platform_version"]["pattern"])
    corpus = json.loads(
        (Path(__file__).parent / "fixtures" / "version_rule_cases.json").read_text(encoding="utf-8")
    )
    taken = [v for v in corpus["unreadable"] if isinstance(v, str) and pattern.match(v)]
    assert not taken, taken
    for floor in ("0.40.0", "12.0.3", "0.40.0-rc1", "0.40.0-rc.2", "0.40.0-beta.1", "0.40.0-dev1"):
        assert pattern.match(floor), floor
        assert read_version(floor) is not None, floor


# --- queries that report a property every child has ----------------------------


def _zones(declared: dict | None = None, **over) -> dict:
    """A driver whose queries ask each zone whether it is fitted, what it is
    called, and for the whole list of fitted zones."""
    return _d(**{
        "child_entity_types": {"zone": {
            "label": "Zone",
            "id_format": {"type": "integer", "min": 1, "max": 4},
            "instances": {"count": 4},
            "state_variables": {"level": {"type": "integer", "label": "Level"}, **(declared or {})},
        }},
        "on_connect": [{"send": "ZLIST?", "query_for": "zone.online"}],
        "polling": {"queries": [{"each_child": "zone", "send": "ZO{child_id}?", "query_for": "online"}]},
        "responses": [
            {"match": r"^ZL(\d+)=(\d+)$",
             "child_set": [{"type": "zone", "id": "$1", "state": {"level": "$2"}}],
             "then_query": [{"send": "ZN{child_id}?", "query_for": "label"}]},
            {"match": r"^ZO(\d+)=(\d)$",
             "child_set": [{"type": "zone", "id": "$1", "state": {"online": "$2"}}]},
            {"match": "^ZLIST (.+)$",
             "child_list": {"type": "zone", "element": r"(\d)", "separator": " ", "state": {"online": "$1"}}},
        ],
        **over,
    })


_OWN = {
    "online": {"type": "boolean", "label": "Fitted"},
    "label": {"type": "string", "label": "Zone name"},
}


def test_a_query_reporting_a_property_every_child_has_needs_the_release_that_loads_it():
    """Releases before 0.43.0 refuse the driver, a follow-up's read too."""
    assert validate_driver_definition(_zones(), strict=True) == []
    (message,) = platform_version_errors(_zones(min_platform_version="0.42.1"))
    for read in (
        "polling.queries[0] reads 'online'", "on_connect[0] reads 'online'",
        "responses[0].then_query[0] reads 'label'",
    ):
        assert read in message
    assert 'raise min_platform_version to "0.43.0"' in message
    assert platform_version_errors(_zones(min_platform_version="0.43.0")) == []
    (message,) = platform_version_errors(_zones(), require_declaration=True)
    assert 'add min_platform_version: "0.43.0"' in message


def test_a_type_that_declares_the_property_itself_keeps_its_floor():
    declared = _zones(_OWN, min_platform_version="0.41.0")
    assert validate_driver_definition(declared, strict=True) == []


def test_a_name_no_child_has_is_still_refused():
    queries = [{"each_child": "zone", "send": "Z{child_id}?", "query_for": "ghost"}]
    assert validate_driver_definition(_zones(polling={"queries": queries}), strict=True) == [
        "polling.queries[0]: query_for 'ghost' is not a state variable of child type 'zone'"
    ]


def test_a_child_type_the_driver_does_not_declare_has_no_properties():
    queries = [{"each_child": "room", "send": "R{child_id}?", "query_for": "online"}]
    definition = _zones(polling={"queries": queries}, on_connect=[], min_platform_version="0.43.0")
    said = validate_driver_definition(definition, strict=True)
    assert "polling.queries[0]: query_for 'online' is not a state variable of child type 'room'" in said


def test_a_child_property_on_a_query_sent_once_is_told_to_name_its_type():
    definition = _zones(polling={"queries": [{"send": "Z?", "query_for": "online"}]}, min_platform_version="0.43.0")
    definition["child_entity_types"][2] = definition["child_entity_types"]["zone"]
    said = validate_driver_definition(definition)
    assert any("name its child type too: '2.online'" in e for e in said), said


async def test_the_simulator_answers_each_child_s_property_from_its_own_state():
    from openavc.simulator.yaml_auto import YAMLAutoSimulator

    seeds = {"zone.1.online": True, "zone.2.online": False}
    simulator = YAMLAutoSimulator("w1", {}, driver_def=_zones(simulator={"initial_state": seeds}))
    asked = {n: simulator.handle_command(f"ZO{n}?".encode()) for n in (1, 2)}
    assert asked == {1: b"ZO1=1\r", 2: b"ZO2=0\r"}

