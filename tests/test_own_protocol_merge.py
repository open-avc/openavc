"""A device's own protocol (the commands, replies, state variables and IR
codes its config authors) merged over its YAML driver's file once, by
``drivers/inline_merge``, and read by both the running driver and the
generated simulator.

What the merge keeps is pinned through both doors, the driver a device runs
and the simulator built for it, so the two cannot drift apart again:

* A variable the file or the device declares keeps its declaration (its
  label, its type, an enum's values) whatever reply rule writes it.
* A variable only the device's own reply rules write is declared for it, so
  it is seeded before the first reply.
* A variable only the file's rules write is left as the file leaves it, as on
  a device that authors nothing of its own.

Invented devices ("acme_*") and synthetic payloads throughout.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.simulator.yaml_auto import YAMLAutoSimulator

POWER = {"type": "enum", "label": "Power", "values": ["off", "on"]}
LEVEL = {"type": "integer", "label": "Level"}

WIDGET: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "video",
    "transport": "tcp",
    "delimiter": "\r",
    "default_config": {"host": "", "port": 23},
    "state_variables": {"power": POWER, "level": LEVEL},
    "commands": {"hello": {"label": "Hello", "send": "HELLO"}},
    "responses": [
        {"match": r"^PWR=(\w+)$", "set": {"power": "$1"}},
        {"match": r"^LEVEL=(\d+)$", "set": {"level": "$1"}},
        # A variable the file's own rule writes and the file never declares.
        {"match": r"^TEMP=(\d+)$", "set": {"temp": "$1"}},
    ],
}

ONE_COMMAND = {"commands": {"ping": {"send": "PING"}}}


def _driver(definition: dict[str, Any], **config: Any):
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    cls = create_configurable_driver_class(copy.deepcopy(definition))
    base = {"host": "127.0.0.1", "port": 9000, **definition.get("default_config", {})}
    return cls("dev1", {**base, **config}, state, events)


def _sim(definition: dict[str, Any], **config: Any) -> YAMLAutoSimulator:
    return YAMLAutoSimulator("dev1", config, driver_def=copy.deepcopy(definition))


# ── a declared variable keeps its declaration ──


def test_a_declared_variable_keeps_its_label_and_values_when_the_device_adds_a_command() -> None:
    drv = _driver(WIDGET, **ONE_COMMAND)
    assert drv.DRIVER_INFO["state_variables"]["power"] == POWER
    assert drv.DRIVER_INFO["state_variables"]["level"] == LEVEL


async def test_a_reply_is_stored_as_the_declared_type_when_the_device_adds_a_command() -> None:
    drv = _driver(WIDGET, **ONE_COMMAND)
    await drv.on_data_received(b"LEVEL=5\r")
    assert drv.state.get("device.dev1.level") == 5


@pytest.mark.parametrize("door", ["driver", "simulator"])
def test_a_device_rule_writing_a_declared_variable_keeps_the_declaration(door: str) -> None:
    own = {"responses": [{"match": r"P(\w+)", "state": "power", "group": 1}]}
    held = _state_variables(door, WIDGET, **own)
    assert held["power"] == POWER


@pytest.mark.parametrize("door", ["driver", "simulator"])
def test_the_devices_own_declaration_wins_over_the_files(door: str) -> None:
    mine = {"type": "string", "label": "Mine"}
    held = _state_variables(door, WIDGET, state_variables={"power": mine}, **ONE_COMMAND)
    assert held["power"] == mine


# ── which variables a reply rule declares ──


@pytest.mark.parametrize("door", ["driver", "simulator"])
def test_a_variable_only_the_devices_rule_writes_is_declared_after_the_files(door: str) -> None:
    own = {"responses": [{"mode": "prefix_text", "prefix": "IN ", "state": "input"}]}
    held = _state_variables(door, WIDGET, **own)
    assert list(held) == ["power", "level", "input"]
    assert held["input"] == {"type": "string"}


def test_a_variable_only_the_devices_rule_writes_is_seeded_before_the_first_reply() -> None:
    drv = _driver(WIDGET, responses=[{"mode": "prefix_text", "prefix": "IN ", "state": "input"}])
    assert "device.dev1.input" in drv.state.snapshot()


@pytest.mark.parametrize("door", ["driver", "simulator"])
def test_a_variable_only_the_files_rule_writes_is_left_as_the_file_leaves_it(door: str) -> None:
    assert "temp" not in _state_variables(door, WIDGET)
    assert "temp" not in _state_variables(door, WIDGET, **ONE_COMMAND)


# ── one merge, read by both doors ──


OWN_PROTOCOLS = {
    "a_command": ONE_COMMAND,
    "a_reply_over_a_declared_variable": {
        "responses": [{"match": r"P(\w+)", "state": "power", "group": 1}],
    },
    "a_set_shorthand_reply": {"responses": [{"match": r"MODE (\w+)", "set": {"mode": "$1"}}]},
    "replies_and_variables": {
        "commands": {
            "vol": {"label": "Volume", "send": "VOL {level}"},
            "status": {"label": "Status", "send": "ST?", "poll": True},
        },
        "responses": [
            {"mode": "contains", "text": "BUSY", "state": "busy", "value": "yes"},
            {"mode": "prefix_number", "prefix": "VOL ", "state": "volume"},
        ],
        "state_variables": {"spare": "integer"},
    },
}


@pytest.mark.parametrize("own", OWN_PROTOCOLS.values(), ids=list(OWN_PROTOCOLS))
def test_the_driver_and_the_simulator_hold_one_merge(own: dict[str, Any]) -> None:
    held = _driver(WIDGET, **own)._definition
    sim = _sim(WIDGET, **own)._driver_def
    for section in ("state_variables", "commands", "responses", "polling"):
        assert sim.get(section) == held.get(section), section
    assert list(sim["state_variables"]) == list(held["state_variables"])


# ── the simulator plays the device's own replies as the driver reads them ──


def test_the_simulator_applies_a_devices_set_shorthand_reply() -> None:
    sim = _sim(
        {"id": "acme_generic", "name": "Acme Generic", "transport": "tcp",
         "state_variables": {}, "commands": {}, "responses": []},
        delimiter="\r", responses=[{"match": r"PWR (\d)", "set": {"power": "$1"}}],
    )
    assert sim.handle_command(b"PWR 1") == b"PWR 1\r"
    assert sim._state["power"] == "1"


def _state_variables(door: str, definition: dict[str, Any], **config: Any) -> dict[str, Any]:
    if door == "driver":
        return _driver(definition, **config).DRIVER_INFO["state_variables"]
    return _sim(definition, **config)._driver_def["state_variables"]
