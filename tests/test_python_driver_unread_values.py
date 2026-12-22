"""A value a Python driver builds in code is never reported as a wrong value.

The checker reads ``DRIVER_INFO`` from the source without running it, so a value
taken from a table or a call reaches it as a placeholder. Judging the placeholder
refuses a working driver ("'label' must be a string"). This puts the placeholder
in every spot of a valid ``DRIVER_INFO`` in turn, as the value and as a merged-in
mapping, and expects no complaint that was not there before.

Invented device (``acme_widget``) throughout.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any

import pytest

from openavc.drivers.python_info import (
    UNEVALUATED,
    UNEVALUATED_KEY,
    python_driver_info_issues,
    python_driver_reference_skips,
)

INFO: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "version": "1.0.0",
    "transport": "tcp",
    "min_platform_version": "0.42.0",
    "default_config": {"host": "", "port": 23, "baudrate": 9600, "parity": "N"},
    "config_schema": {
        "host": {"type": "string", "label": "Host", "required": True},
        "model": {"type": "string", "label": "Model", "learned_from": "model"},
        "mode": {"type": "enum", "label": "Mode", "values": ["a", "b"]},
    },
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "model": {"type": "string", "label": "Model"},
        "source": {"type": "enum", "label": "Source", "values": ["a", "b"]},
    },
    "child_entity_types": {
        "output": {
            "label": "Output",
            "label_plural": "Outputs",
            "id_format": {"type": "integer", "min": 1, "max": 8},
            "state_variables": {"input": {"type": "integer", "label": "Input"}},
        },
    },
    "commands": {
        "on": {"label": "On", "params": {}, "sets": {"power": True}},
        "route": {
            "label": "Route",
            "confirm": True,
            "params": {
                "output": {"type": "child_id", "child_type": "output", "label": "Output"},
                "input": {"type": "integer", "label": "Input", "min": 1, "max": 8},
            },
        },
        "upload": {
            "label": "Upload",
            "params": {
                "data": {"type": "file", "label": "Data", "accept": [".bin"], "max_bytes": 100},
            },
        },
    },
    "device_settings": {
        "name": {"type": "string", "label": "Name", "state_key": "model"},
        "input": {"type": "enum", "label": "Input", "state_key": "source", "values": ["a", "b"]},
    },
    "quick_actions": ["on"],
    "actions": [
        {
            "id": "on", "kind": "command", "label": "On", "icon": "power",
            "availability": "online", "confirm": True,
        },
        {
            "id": "web", "kind": "link", "label": "Web page", "url": "http://{host}",
            "visible_when": {"key": "device.power", "operator": "eq", "value": True},
        },
        {
            "id": "provision", "kind": "setup", "label": "Set up",
            "params": {"address": {"type": "string", "label": "Address"}},
        },
        {"id": "wake", "command": "on"},
    ],
}


def _places(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[Any, ...]]:
    if path:
        yield path
    if isinstance(value, dict):
        for key in value:
            yield from _places(value[key], (*path, key))
    elif isinstance(value, list):
        for index in range(len(value)):
            yield from _places(value[index], (*path, index))


def _at(info: dict[str, Any], path: tuple[Any, ...]) -> Any:
    for key in path:
        info = info[key]
    return info


def _built_in_code(path: tuple[Any, ...]) -> dict[str, Any]:
    """The driver with the value at ``path`` built in code."""
    info = copy.deepcopy(INFO)
    _at(info, path[:-1])[path[-1]] = UNEVALUATED
    return info


def _merged_in(path: tuple[Any, ...]) -> dict[str, Any]:
    """The driver with a mapping built in code merged into the one at ``path``."""
    info = copy.deepcopy(INFO)
    _at(info, path)[UNEVALUATED_KEY] = UNEVALUATED
    return info


def test_the_driver_is_valid_as_written() -> None:
    assert python_driver_info_issues(INFO) == []
    assert python_driver_reference_skips(INFO) == []


@pytest.mark.parametrize("path", list(_places(INFO)), ids=lambda p: ".".join(map(str, p)))
def test_a_value_built_in_code_is_not_judged(path: tuple[Any, ...]) -> None:
    assert python_driver_info_issues(_built_in_code(path)) == []


@pytest.mark.parametrize(
    "path",
    [p for p in _places(INFO) if isinstance(_at(INFO, p), dict)],
    ids=lambda p: ".".join(map(str, p)),
)
def test_a_mapping_merged_in_is_not_judged(path: tuple[Any, ...]) -> None:
    assert python_driver_info_issues(_merged_in(path)) == []


@pytest.mark.parametrize("path", [
    ("actions", 0, "label"),
    ("actions", 0, "kind"),
    ("actions", 3),
    ("quick_actions", 0),
    ("device_settings",),
    ("device_settings", "name"),
    ("device_settings", "name", "state_key"),
    ("config_schema", "model", "learned_from"),
    ("min_platform_version",),
], ids=lambda p: ".".join(map(str, p)))
def test_what_was_not_checked_is_named(path: tuple[Any, ...]) -> None:
    place = "".join(f"[{key}]" if isinstance(key, int) else f".{key}" for key in path)[1:]
    skips = python_driver_reference_skips(_built_in_code(path))
    assert any(place in skip for skip in skips), skips


def test_the_values_beside_one_built_in_code_are_still_judged() -> None:
    info = _built_in_code(("actions", 0, "label"))
    info["actions"][0]["availability"] = "sometimes"
    info["device_settings"]["name"] = {"type": UNEVALUATED, "state_key": "missing"}
    assert python_driver_info_issues(info) == [
        "actions[0]: 'availability' must be one of ['online', 'offline', 'always']",
        "Device setting 'name': state_key 'missing' is not a declared state variable, "
        "so the setting would never read back",
    ]
