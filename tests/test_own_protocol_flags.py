"""A device's own protocol on a driver that does not take it.

A driver takes a device's own commands, replies and state variables when it
sets ``inline_protocol: true`` (the Generic drivers), and a device's own IR
codes when it sets ``ir_codes: true`` (the IR driver). What each door does
with one the driver does not take:

* The merge (the running driver and the simulator alike) runs it as it runs
  one the driver takes, so a project that already holds one keeps working,
  and names the sections the driver does not take.
* The device page says which of the driver's commands and state values the
  device's own replace and which it adds (``own_protocol_notes``).
* The AI's device tools refuse one the edit brings, naming the flag and the
  two ways on: a copy of the driver, or a Generic driver. An edit that leaves
  one the device already holds as it is goes through.

Invented devices ("acme_*") and synthetic payloads throughout.
"""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest, ws
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.engine import Engine
from openavc.core.event_bus import EventBus
from openavc.core.project_loader import (
    DeviceConfig,
    ProjectConfig,
    ProjectMeta,
    load_project,
    save_project,
)
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.inline_merge import own_protocol, sections_not_taken
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.main import app
from openavc.simulator.yaml_auto import YAMLAutoSimulator

WIDGET: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "video",
    "transport": "tcp",
    "delimiter": "\r",
    "default_config": {"host": "", "port": 23},
    "state_variables": {"power": {"type": "enum", "label": "Power", "values": ["off", "on"]}},
    "commands": {
        "power_on": {"label": "Power On", "send": "PWR1"},
        "power_off": {"label": "Power Off", "send": "PWR0"},
    },
    "responses": [{"match": r"^PWR=(\w+)$", "set": {"power": "$1"}}],
}
# The same device's driver, as one that takes a protocol of the device's own.
WIDGET_GENERIC = {**WIDGET, "id": "acme_widget_generic", "inline_protocol": True}
WIDGET_IR = {**WIDGET, "id": "acme_widget_ir", "transport": "bridge", "ir_codes": True}

OWN_POWER_ON = {"commands": {"power_on": {"label": "On", "send": "ON!"}}}
AN_IR_CODE = {"ir_codes": {"mute": {"label": "Mute", "pronto": "0000 006C 0000 0002 0015 0040 0015 0E7C"}}}


def _driver(definition: dict[str, Any], **config: Any):
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    cls = create_configurable_driver_class(copy.deepcopy(definition))
    base = {"host": "127.0.0.1", "port": 9000, **definition.get("default_config", {})}
    return cls("dev1", {**base, **config}, state, events)


# ── the merge runs it, and names it ──


def test_a_device_on_a_driver_that_does_not_take_its_commands_still_sends_its_own() -> None:
    drv = _driver(WIDGET, **OWN_POWER_ON)
    assert drv._definition["commands"]["power_on"]["send"] == "ON!\r"
    assert drv._definition["commands"]["power_off"]["send"] == "PWR0"


def test_the_simulator_merges_it_as_the_driver_does() -> None:
    sim = YAMLAutoSimulator("dev1", dict(OWN_POWER_ON), driver_def=copy.deepcopy(WIDGET))
    assert sim._driver_def["commands"] == _driver(WIDGET, **OWN_POWER_ON)._definition["commands"]


@pytest.mark.parametrize(
    "definition, config, not_taken",
    [
        (WIDGET, OWN_POWER_ON, ("commands",)),
        (WIDGET, {**OWN_POWER_ON, **AN_IR_CODE,
                  "responses": [{"match": "X", "state": "x"}], "state_variables": {"x": "string"}},
         ("commands", "responses", "state_variables", "ir_codes")),
        (WIDGET_GENERIC, OWN_POWER_ON, ()),
        (WIDGET_GENERIC, {**OWN_POWER_ON, **AN_IR_CODE}, ("ir_codes",)),
        (WIDGET_IR, AN_IR_CODE, ()),
        (WIDGET_IR, {**OWN_POWER_ON, **AN_IR_CODE}, ("commands",)),
        # A flag is set only by true, as the device page reads it.
        ({**WIDGET, "inline_protocol": "yes"}, OWN_POWER_ON, ("commands",)),
        # A section that authors nothing is not one.
        (WIDGET, {"commands": {}, "ir_codes": {"mute": {"label": "no code"}}}, ()),
    ],
    ids=["commands", "every_section", "generic", "ir_on_generic", "ir", "commands_on_ir",
         "flag_not_true", "authors_nothing"],
)
def test_the_sections_a_driver_does_not_take(definition, config, not_taken) -> None:
    assert sections_not_taken(definition, config) == not_taken
    own = own_protocol(definition, config)
    assert (own.not_taken if own else ()) == not_taken


# ── the device page says what it overrides ──


def test_the_device_says_which_of_its_drivers_commands_it_replaces_and_adds() -> None:
    drv = _driver(WIDGET, commands={
        "power_on": {"label": "On", "send": "ON!"},
        "reset": {"label": "Reset", "send": "RST"},
    })
    assert drv.own_protocol_notes == (
        "This device's own commands replace its driver's Power On, and add Reset.",
        "Its driver does not take a device's own commands, so this page can only remove them.",
    )


def test_the_device_names_its_state_values_ir_codes_and_replies() -> None:
    drv = _driver(
        WIDGET,
        **AN_IR_CODE,
        responses=[{"match": r"^T=(\d+)$", "state": "temp", "type": "integer"}],
        state_variables={"power": {"type": "string"}, "temp": {"type": "integer", "label": "Temperature"}},
    )
    assert drv.own_protocol_notes == (
        "This device also has responses of its own, read after its driver's.",
        "This device's own state values replace its driver's Power, and add Temperature.",
        "This device's own IR codes add Mute.",
        "Its driver does not take a device's own responses, state values and IR codes, "
        "so this page can only remove them.",
    )


@pytest.mark.parametrize("definition, config, notes", [
    (WIDGET_GENERIC, {**OWN_POWER_ON, **AN_IR_CODE}, (
        "This device's own IR codes add Mute.",
        "Its driver does not take a device's own IR codes, so this page can only remove them.",
    )),
    (WIDGET_IR, {**OWN_POWER_ON, **AN_IR_CODE}, (
        "This device's own commands replace its driver's Power On.",
        "Its driver does not take a device's own commands, so this page can only remove them.",
    )),
], ids=["ir_codes_on_a_generic_driver", "commands_on_an_ir_driver"])
def test_a_driver_that_takes_one_section_is_named_for_the_other_only(definition, config, notes) -> None:
    assert _driver(definition, **config).own_protocol_notes == notes


def test_a_long_list_is_counted_past_five_names() -> None:
    drv = _driver(WIDGET, commands={f"c{n}": {"send": f"C{n}"} for n in range(8)})
    assert drv.own_protocol_notes[0] == "This device's own commands add c0, c1, c2, c3, c4 and 3 more."


@pytest.mark.parametrize("definition, config", [
    (WIDGET_GENERIC, OWN_POWER_ON),
    (WIDGET_IR, AN_IR_CODE),
    (WIDGET, {}),
], ids=["generic", "ir", "authors_nothing"])
def test_the_device_says_nothing_when_its_driver_takes_all_it_authors(definition, config) -> None:
    assert _driver(definition, **config).own_protocol_notes == ()


# ── the AI's device tools refuse one the edit brings ──


def _seed_project() -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="proj1", name="Test Project"),
        devices=[
            # Saved before the rule, its own command on a driver that does not take one.
            DeviceConfig(id="held", driver="acme_widget", name="Held", config=dict(OWN_POWER_ON)),
            DeviceConfig(id="plain", driver="acme_widget", name="Plain", config={}),
            DeviceConfig(id="gen", driver="acme_widget_generic", name="Generic", config=dict(OWN_POWER_ON)),
        ],
        # A closed local port: each device is refused at once rather than waiting out a dial.
        connections={d: {"host": "127.0.0.1", "port": 1} for d in ("held", "plain", "gen")},
    )


@pytest.fixture
async def ai(tmp_path):
    classes = [create_configurable_driver_class(copy.deepcopy(d)) for d in (WIDGET, WIDGET_GENERIC, WIDGET_IR)]
    for cls in classes:
        register_driver(cls)
    engine = Engine(str(tmp_path / "project.avc"))
    engine.project = _seed_project()
    save_project(engine.project_path, engine.project)
    for device in engine.project.devices:
        await engine.devices.add_device(engine.resolved_device_config(device))
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        yield AIToolHandler(MagicMock(), engine.devices, MagicMock()), engine
    finally:
        await engine.devices.disconnect_all()
        rest.set_engine(None)
        ws.set_engine(None)
        for definition in (WIDGET, WIDGET_GENERIC, WIDGET_IR):
            unregister_driver(definition["id"])


def _saved(engine, device_id: str) -> DeviceConfig:
    return next(d for d in load_project(engine.project_path).devices if d.id == device_id)


COPY_ROUTE = (
    "To add to what the driver does, copy it and change the copy: get_driver_definition "
    "'acme_widget', create_driver_definition with a new id and your change, then update_device "
    "with the copy as the device's driver. In the Programmer, the Driver Builder's copy button "
    "makes the same copy."
)


async def test_add_device_refuses_a_command_its_driver_does_not_take(ai):
    handler, engine = ai
    result = await handler._add_device({"id": "new", "driver": "acme_widget", "config": dict(OWN_POWER_ON)})
    assert result == {
        "error": (
            "Driver 'acme_widget' does not take a device's own commands (it does not set "
            f"inline_protocol). {COPY_ROUTE} A device with no driver of its own takes commands on "
            "a Generic driver (generic_tcp, generic_serial or generic_http)."
        ),
        "refused_config": ["commands"],
    }
    assert all(d.id != "new" for d in load_project(engine.project_path).devices)


async def test_add_device_names_each_flag_it_refuses_under(ai):
    handler, _engine = ai
    result = await handler._add_device({
        "id": "new", "driver": "acme_widget",
        "config": {**OWN_POWER_ON, **AN_IR_CODE, "state_variables": {"x": "string"}},
    })
    assert result["refused_config"] == ["commands", "state_variables", "ir_codes"]
    assert result["error"].startswith(
        "Driver 'acme_widget' does not take a device's own commands and state_variables (it does "
        "not set inline_protocol). Driver 'acme_widget' does not take a device's own ir_codes (it "
        "does not set ir_codes)."
    )
    assert result["error"].endswith(
        "A device with no driver of its own takes commands and state_variables on a Generic driver "
        "(generic_tcp, generic_serial or generic_http). A device with no driver of its own takes "
        "ir_codes on generic_ir."
    )


async def test_add_device_takes_one_its_driver_takes(ai):
    handler, engine = ai
    result = await handler._add_device(
        {"id": "new", "driver": "acme_widget_generic", "config": {"host": "10.0.0.9", **OWN_POWER_ON}},
    )
    assert result["status"] == "created"
    assert _saved(engine, "new").config == OWN_POWER_ON


class _AcmeRelay(BaseDriver):
    """A Python driver: it merges nothing of a device's own."""

    DRIVER_INFO = {
        "id": "acme_relay", "name": "Acme Relay", "manufacturer": "Acme", "category": "power",
        "transport": "tcp", "default_config": {"host": "", "port": 23},
        "commands": {"open": {"label": "Open", "params": {}}},
    }

    async def send_command(self, command, params=None):
        return None


async def test_add_device_refuses_a_command_a_python_driver_would_never_send(ai):
    handler, engine = ai
    register_driver(_AcmeRelay)
    try:
        result = await handler._add_device({"id": "new", "driver": "acme_relay", "config": dict(OWN_POWER_ON)})
        # A device holding none of the four moves to it as before.
        update = await handler._update_device({"device_id": "plain", "driver": "acme_relay"})
    finally:
        unregister_driver("acme_relay")
    assert result == {
        "error": (
            "Driver 'acme_relay' does not take a device's own commands (it does not set "
            "inline_protocol). It is a Python driver: what it sends is in its code. A device with "
            "no driver of its own takes commands on a Generic driver (generic_tcp, generic_serial "
            "or generic_http)."
        ),
        "refused_config": ["commands"],
    }
    assert all(d.id != "new" for d in load_project(engine.project_path).devices)
    assert update["status"] == "updated", update


async def test_add_device_on_a_driver_this_system_does_not_have_is_not_judged(ai):
    handler, _engine = ai
    result = await handler._add_device({"id": "new", "driver": "acme_unknown", "config": dict(OWN_POWER_ON)})
    assert result["status"] == "created"


async def test_update_device_refuses_a_command_the_edit_brings(ai):
    handler, engine = ai
    result = await handler._update_device({"device_id": "plain", "config": dict(OWN_POWER_ON)})
    assert result["refused_config"] == ["commands"]
    assert _saved(engine, "plain").config == {}


async def test_update_device_refuses_a_change_to_one_the_device_holds(ai):
    handler, engine = ai
    result = await handler._update_device(
        {"device_id": "held", "config": {"commands": {"power_on": {"send": "ON?"}}}},
    )
    assert result["refused_config"] == ["commands"]
    assert _saved(engine, "held").config == OWN_POWER_ON


@pytest.mark.parametrize("edit", [
    {"config": {"host": "10.0.0.60"}},
    {"name": "Lectern Display"},
    {"config": {**OWN_POWER_ON, "port": 24}},
], ids=["new_address", "rename", "sent_back_as_held"])
async def test_update_device_leaves_one_the_device_holds_working(ai, edit):
    handler, engine = ai
    result = await handler._update_device({"device_id": "held", **edit})
    assert result["status"] == "updated", result
    assert _saved(engine, "held").config["commands"] == OWN_POWER_ON["commands"]


async def test_update_device_removes_one_the_device_holds(ai):
    handler, engine = ai
    result = await handler._update_device({"device_id": "held", "config": {"commands": None}})
    assert result["status"] == "updated", result
    assert "commands" not in _saved(engine, "held").config
    # The running device goes back to its driver's own, and its page says nothing.
    info = engine.devices.get_device_info("held")
    assert "own_protocol_notes" not in info
    assert engine.devices._devices["held"]._definition["commands"]["power_on"]["send"] == "PWR1"


# Sections written wrong: a string, a list, rows that are not mappings.
MALFORMED = [
    {"commands": "PWR ON"},
    {"commands": ["PWR ON"]},
    {"commands": {"power_on": "PWR ON", "x": None, "y": 3}},
    {"responses": "PWR=(\\w+)"},
    {"responses": [None, 3, "x", {"match": None}]},
    {"state_variables": ["power"]},
    {"state_variables": {"a": None, "b": 3}},
    {"ir_codes": "0000 006C"},
    {"ir_codes": {"mute": "0000 006C", "x": None}},
]


@pytest.mark.parametrize("driver", ["acme_widget", "acme_widget_generic", "acme_widget_ir"])
@pytest.mark.parametrize("config", MALFORMED, ids=[f"malformed{n}" for n in range(len(MALFORMED))])
async def test_a_section_written_wrong_is_answered_not_raised(ai, driver, config):
    handler, _engine = ai
    result = await handler._add_device({"id": "new", "driver": driver, "config": config})
    assert "status" in result or "error" in result, result


STARTERS = ["advanced_av_suite", "conference_room"]


@pytest.mark.parametrize("starter", STARTERS)
def test_every_starter_device_is_on_a_driver_that_takes_what_it_authors(starter):
    """The shipped starters hold commands and responses of their devices'
    own, each on a Generic driver: the AI's door and the device page find
    nothing to say about any of them."""
    import json
    from pathlib import Path

    from openavc.drivers.driver_loader import load_driver_file

    project = json.loads((Path("openavc/templates") / f"{starter}.avc").read_text())
    held = [d for d in project["devices"] if set(d.get("config") or {}) & {"commands", "responses"}]
    assert held
    for device in held:
        definition = load_driver_file(Path("openavc/drivers/definitions") / f"{device['driver']}.avcdriver")
        assert sections_not_taken(definition, device["config"]) == (), device["id"]


async def test_update_device_moving_a_device_to_a_driver_that_does_not_take_its_commands(ai):
    handler, engine = ai
    result = await handler._update_device({"device_id": "gen", "driver": "acme_widget"})
    assert result["refused_config"] == ["commands"]
    assert result["error"].endswith(
        "To keep the device on 'acme_widget' without them, send commands as null in config."
    )
    assert _saved(engine, "gen").driver == "acme_widget_generic"

    result = await handler._update_device(
        {"device_id": "gen", "driver": "acme_widget", "config": {"commands": None}},
    )
    assert result["status"] == "updated", result
    assert _saved(engine, "gen").driver == "acme_widget"


async def test_the_device_details_carry_the_notes(ai):
    _handler, engine = ai
    info = engine.devices.get_device_info("held")
    assert info["own_protocol_notes"][0] == "This device's own commands replace its driver's Power On."
    # What the page's Remove takes out of the device's settings.
    assert info["own_protocol_sections"] == ["commands"]
    for quiet in ("gen", "plain"):
        assert {"own_protocol_notes", "own_protocol_sections"}.isdisjoint(engine.devices.get_device_info(quiet))


async def test_the_pages_remove_takes_them_out_through_the_device_route(ai):
    """What the note's Remove sends: the device's settings less the sections
    it names, through PATCH /api/devices/{id}, as the page's editors save."""
    _handler, engine = ai
    named = engine.devices.get_device_info("held")["own_protocol_sections"]
    kept = {k: v for k, v in _saved(engine, "held").config.items() if k not in named}
    response = TestClient(app).patch("/api/devices/held", json={"config": kept})
    assert response.status_code == 200, response.text
    assert "commands" not in _saved(engine, "held").config
    info = TestClient(app).get("/api/devices/held").json()
    assert "own_protocol_notes" not in info and "own_protocol_sections" not in info
    assert load_project(engine.project_path).connections["held"] == {"host": "127.0.0.1", "port": 1}

