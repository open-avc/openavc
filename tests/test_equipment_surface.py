"""The equipment surface in drivers/spec.py: what a product's served model may
declare, and the floor every release that speaks the equipment protocol
reads it at."""

from openavc.core.condition_eval import OPERATOR_ALIASES
from openavc.drivers.equipment_protocol import PROTOCOL
from openavc.drivers.spec import (
    DEFS,
    EQUIPMENT_BUILD_COMMAND_FIELDS,
    EQUIPMENT_BUILD_FIELDS,
    EQUIPMENT_PRODUCT_COMMAND_FIELDS,
    EQUIPMENT_PRODUCT_FIELDS,
    EQUIPMENT_SINCE,
    FIELDS,
    TRANSPORT_TRAITS,
    equipment_floor_problems,
    parse_version,
)

_TOP = EQUIPMENT_PRODUCT_FIELDS + EQUIPMENT_BUILD_FIELDS
_COMMAND = EQUIPMENT_PRODUCT_COMMAND_FIELDS + EQUIPMENT_BUILD_COMMAND_FIELDS
_COMMAND_ENTRY = DEFS["commandEntry"]["fields"]


def test_every_name_in_the_surface_is_a_contract_field():
    assert set(_TOP) <= set(FIELDS)
    assert set(_COMMAND) <= set(_COMMAND_ENTRY)


def test_a_product_never_declares_what_the_build_adds():
    assert not set(EQUIPMENT_PRODUCT_FIELDS) & set(EQUIPMENT_BUILD_FIELDS)
    assert not set(EQUIPMENT_PRODUCT_COMMAND_FIELDS) & set(EQUIPMENT_BUILD_COMMAND_FIELDS)


def test_the_floor_is_the_first_release_of_this_protocol():
    """A new protocol comes with its own floor: change both together."""
    assert (PROTOCOL, EQUIPMENT_SINCE) == ("openavc-device-1", "0.37.0")


def _newer_than_the_floor():
    """Every place the surface admits whose field needs a release newer than
    the floor."""
    floor = parse_version(EQUIPMENT_SINCE)
    found = set()

    def walk(node, where, refs):
        if not isinstance(node, dict):
            return
        if "ref" in node:
            if node["ref"] not in refs:
                walk(DEFS[node["ref"]], where, refs | {node["ref"]})
            return
        if node.get("since") and parse_version(node["since"]) > floor:
            found.add(where)
        for value, version in (node.get("since_values") or {}).items():
            if parse_version(version) > floor:
                found.add(f"{where}={value}")
        fields = node.get("fields") or {}
        if where.endswith("commands.*"):
            fields = {key: sub for key, sub in fields.items() if key in _COMMAND}
        for key, sub in fields.items():
            walk(sub, f"{where}.{key}", refs)
        for key in ("extra", "items"):
            walk(node.get(key), f"{where}.*", refs)
        for combinator in ("one_of", "any_of", "all_of"):
            for branch in node.get(combinator, ()):
                walk(branch, where, refs)

    for name in _TOP:
        walk(FIELDS[name], name, frozenset())
    return found


# A YAML driver's setting write field no product carries: a product's write
# runs one of its own commands (equipment.py reads the write's body as that
# command and its params), so an HTTP write's query parameters are never a
# product's, and equipment_floor_problems names one a model carries.
_YAML_WRITE_ONLY = {"device_settings.*.write.query_params"}

# The transport is the SDK's build's to write (EQUIPMENT_BUILD_FIELDS), and it
# writes http, so a transport a later release adds (gpio, the server's own
# pins) never reaches a model; equipment_floor_problems names one a model
# carries.
_NOT_A_BUILDS_TRANSPORT = {f"transport={name}" for name in TRANSPORT_TRAITS if name != "http"}


# A condition's operator has a short name the floor release reads ("gt"), and
# longer spellings a later one added ("greater_than"). equipment_floor_problems
# names a model that writes one of those, and the short name says the same.
_SPELLING_OF_AN_OPERATOR = tuple(f".operator={alias}" for alias in OPERATOR_ALIASES)


def test_nothing_in_the_surface_is_newer_than_its_floor_but_the_file_forms():
    """A field the floor release does not read would be dropped by every
    release before it, so it joins the surface with a new protocol. A file
    parameter is the one exception: equipment refuses it at connect. A YAML
    write's own HTTP field is not one a product writes."""
    newer = _newer_than_the_floor() - _YAML_WRITE_ONLY - _NOT_A_BUILDS_TRANSPORT
    newer = {place for place in newer if not place.endswith(_SPELLING_OF_AN_OPERATOR)}
    assert newer, "the walk reached nothing"
    assert all(".params.*." in place for place in newer), sorted(newer)
    assert {place.rsplit(".", 1)[-1] for place in newer} == {"accept", "max_bytes", "type=file"}


def test_a_model_spelling_an_operator_a_later_way_is_named_and_the_short_name_is_not():
    condition = {"key": "device.$id.level", "operator": "greater_than", "value": 5}
    action = {"id": "reset", "kind": "command", "command": "reset", "visible_when": condition}
    model = {"id": "acme_widget", "transport": "http", "commands": {"reset": {}}, "actions": [action]}
    assert equipment_floor_problems(model) == [
        "actions[0].visible_when.operator: greater_than needs OpenAVC 0.43.0; a product works "
        "with every release from 0.37.0, so describe it without this",
    ]
    condition["operator"] = OPERATOR_ALIASES["greater_than"]
    assert equipment_floor_problems(model) == []


def test_a_model_using_a_field_past_the_floor_is_named():
    model = {
        "id": "acme_widget", "name": "Widget", "transport": "http",
        "commands": {"load": {"params": {"show": {"type": "file", "accept": [".show"]}}}},
    }
    assert equipment_floor_problems(model) == [
        "commands.load.params.show.accept needs OpenAVC 0.37.2; a product works with every "
        "release from 0.37.0, so describe it without this",
        "commands.load.params.show.type: file needs OpenAVC 0.37.2; a product works with every "
        "release from 0.37.0, so describe it without this",
    ]
    del model["commands"]["load"]["params"]
    assert equipment_floor_problems(model) == []


def test_a_model_naming_a_later_transport_is_named():
    model = {"id": "acme_widget", "name": "Widget", "transport": "gpio"}
    assert equipment_floor_problems(model) == [
        "transport: gpio needs OpenAVC 0.42.1; a product works with every "
        "release from 0.37.0, so describe it without this",
    ]

