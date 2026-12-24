"""The generated driver-contract artifacts must match the registry.

The field registry in ``openavc/drivers/spec.py`` is the single source of
the .avcdriver contract. ``python -m openavc.drivers.contract_gen`` renders
it into four committed artifacts: the published JSON Schema, its
Python-driver variant, the Programmer IDE's generated types and the
Simulator UI's control types. These
tests re-render each artifact and compare byte-for-byte, so editing the
registry without regenerating (or hand-editing a generated file) fails CI
instead of drifting the surfaces apart.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.api.models import DriverDefinitionRequest
from openavc.drivers import spec
from openavc.drivers.contract_gen import artifacts, build_schema

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "rel_path",
    [
        "openavc/drivers/avcdriver.schema.json",
        "openavc/drivers/pythondriver.schema.json",
        "openavc/web/programmer/src/api/types.gen.ts",
        "openavc/web/simulator/src/store/controls.gen.ts",
    ],
)
def test_committed_artifact_matches_registry(rel_path: str) -> None:
    rendered = artifacts(REPO_ROOT)
    path = REPO_ROOT / rel_path
    assert path.is_file(), f"{rel_path} is missing — run the generator"
    committed = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert committed == rendered[path], (
        f"{rel_path} does not match the registry — regenerate with "
        f"'python -m openavc.drivers.contract_gen' (never edit it by hand)"
    )


def _state_yaml_discovery_floors_as_python(schema: dict) -> None:
    """A discovery key that floors a YAML driver only (spec.yaml_discovery_floor)
    is stated without a floor in the Python schema."""
    floors = [
        (def_name, key, field)
        for def_name, definition in spec.DEFS.items()
        for key, field in (definition.get("fields") or {}).items()
        if spec.yaml_discovery_floor(field.get("discovery_since"))
    ]
    for def_name, key, field in floors:
        schema["$defs"][def_name]["properties"][key]["description"] = spec.node_doc(field, tier="python")


def test_python_variant_differs_only_in_the_python_tier() -> None:
    """The Python-driver schema is the YAML schema plus exactly the
    Python-tier widenings: the Python-only transports (the one it uses and
    the ones it lists), kind:"setup" actions,
    the Python-only param types ("file"), the platform floors that belong
    to a Python-only value, and a YAML-only floor (``yaml_since_values``),
    which the Python schema states as an enhancement, as it does a discovery
    key that floors a YAML driver only. And one YAML-only
    reading: a definition's top-level field left null is absent, and so is a
    simulator setting left null, while a DRIVER_INFO is read as written."""
    from openavc.drivers.contract_gen import _node_to_schema

    yaml_schema = build_schema("yaml")
    python_schema = build_schema("python")
    for name, node in spec.FIELDS.items():
        yaml_schema["properties"][name] = _node_to_schema(node, "yaml")
    yaml_schema["allOf"] = [dict(rule) for rule in spec.CROSS_FIELD_RULES]

    t = yaml_schema["properties"]["transport"]
    t["enum"] = t["enum"] + list(spec.PYTHON_ONLY_TRANSPORTS)
    # A since_values floor is rendered only for a value the surface publishes,
    # so the widened enum carries floors the YAML schema must not mention.
    t["description"] = spec.node_doc(spec.FIELDS["transport"], t["enum"])
    listed = yaml_schema["properties"]["transports"]["items"]
    listed["enum"] = listed["enum"] + list(spec.PYTHON_ONLY_TRANSPORTS)
    kind = yaml_schema["$defs"]["actionEntry"]["properties"]["kind"]
    kind["enum"] = list(spec.ACTION_KINDS)
    for entry in ("paramEntry", "actionParamEntry"):
        ptype = yaml_schema["$defs"][entry]["properties"]["type"]
        ptype["enum"] = ptype["enum"] + list(spec.PYTHON_ONLY_PARAM_TYPES)
        ptype["description"] = spec.node_doc(
            spec.DEFS[entry]["fields"]["type"], ptype["enum"],
        )
    push_type = yaml_schema["$defs"]["pushBlock"]["properties"]["type"]
    push_type["description"] = spec.node_doc(
        spec.DEFS["pushBlock"]["fields"]["type"], push_type["enum"], "python",
    )
    _state_yaml_discovery_floors_as_python(yaml_schema)
    # A YAML driver reads a null as absent for each simulator setting
    # (spec.NULL_AS_ABSENT_WITHIN); a DRIVER_INFO is read as written.
    for name in spec.NULL_AS_ABSENT_WITHIN.values():
        for node in yaml_schema["$defs"][name]["properties"].values():
            _take_back_the_null(node)
    yaml_schema["$id"] = python_schema["$id"]
    yaml_schema["title"] = python_schema["title"]
    yaml_schema["description"] = python_schema["description"]

    assert yaml_schema == python_schema


def _take_back_the_null(node: dict) -> None:
    """A schema node as it read before it took a null."""
    node["type"] = [kind for kind in node["type"] if kind != "null"]
    if len(node["type"]) == 1:
        node["type"] = node["type"][0]
    if "enum" in node:
        node["enum"] = [value for value in node["enum"] if value is not None]


def test_a_floor_is_only_rendered_for_a_value_the_surface_publishes() -> None:
    """A value floor belongs to the enum it is a member of.

    `transport` is the field where the two tiers differ: "snmp" is a
    Python-only transport with a platform floor, and a `.avcdriver` author
    reading "Value \"snmp\" requires platform 0.34.0" would take it as
    something they could declare on that release, which they cannot.
    """
    node = spec.FIELDS["transport"]
    assert node.get("since_values"), "this test needs a field with value floors"
    floored = next(iter(node["since_values"]))

    yaml_doc = spec.node_doc(node, node["enum"])
    python_doc = spec.node_doc(node, node["python_enum"])

    assert floored not in node["enum"] and floored in node["python_enum"]
    assert f'Value "{floored}"' not in (yaml_doc or "")
    assert f'Value "{floored}"' in (python_doc or "")
    # Unscoped stays as it was: every floor, for a caller that knows no enum.
    assert f'Value "{floored}"' in (spec.node_doc(node) or "")


def test_yaml_schema_required_matches_the_tier_tables() -> None:
    schema = build_schema("yaml")
    assert set(spec.REQUIRED_FIELDS) | set(spec.CATALOG_REQUIRED_FIELDS) == set(
        schema["required"]
    )
    # Platform-required fields are exactly the loader's REQUIRED_FIELDS.
    platform = [n for n, node in spec.FIELDS.items() if node.get("req") == "platform"]
    assert tuple(platform) == spec.REQUIRED_FIELDS


def test_push_tables_agree() -> None:
    assert set(spec.PUSH_TYPE_KEYS) == set(spec.PUSH_TYPE_REQUIRED_KEYS)
    for ptype, required in spec.PUSH_TYPE_REQUIRED_KEYS.items():
        assert set(required) <= spec.PUSH_TYPE_KEYS[ptype], ptype


def test_schema_is_valid_json_and_declares_every_registry_field() -> None:
    doc = json.loads(
        (REPO_ROOT / "openavc/drivers/avcdriver.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert set(doc["properties"]) == set(spec.FIELDS)
    assert set(doc["$defs"]) == set(spec.DEFS)


def test_api_model_declares_only_registry_fields() -> None:
    """Every explicit field on the driver-save request model must exist in
    the registry (no phantom or renamed fields), and the model must allow
    extras so undeclared registry fields survive the round-trip to disk."""
    declared = set(DriverDefinitionRequest.model_fields)
    unknown = declared - set(spec.FIELDS)
    assert not unknown, f"model fields not in the contract registry: {sorted(unknown)}"
    assert DriverDefinitionRequest.model_config.get("extra") == "allow"
