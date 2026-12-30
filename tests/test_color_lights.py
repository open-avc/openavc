"""What a Color Picker can set the color of, and how it connects to each.

``openavc/ui/color_lights.py`` reads it from what a driver declares, for the
Builder's "Device" list. Every driver here is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest, ws
from openavc.core.engine import Engine
from openavc.core.project_loader import ChildEntityConfig, DeviceConfig, ProjectConfig, ProjectMeta, save_project
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.main import app
from openavc.ui.color_lights import ColorDevice, color_lights, picked_params

CASES = json.loads((Path(__file__).parent / "fixtures" / "picked_params_cases.json").read_text(encoding="utf-8"))

COLOR = {"type": "string", "label": "Color", "required": True, "color_form": "code"}
LEVEL = {"type": "integer", "label": "Level", "required": True, "min": 0, "max": 100, "color_form": "brightness"}
COLOR_READING = {"type": "string", "label": "Color", "color_form": "code"}
LEVEL_READING = {"type": "integer", "label": "Intensity", "min": 0, "max": 100, "color_form": "brightness"}
LAMP = {"type": "child_id", "child_type": "lamp", "label": "Lamp", "required": True}


def _pixels(**changed: Any) -> dict[str, Any]:
    """A light with one color and a dimmer of its own."""
    return {
        "state_variables": {"color": COLOR_READING, "intensity": LEVEL_READING},
        "commands": {
            "blackout": {"label": "Blackout"},
            "show_color": {"label": "Show Color", "params": {"color": COLOR, "white": {"type": "integer"}}},
            "set_intensity": {"label": "Set Intensity", "params": {"level": LEVEL}, "sets": {"intensity": "{level}"}},
        },
        **changed,
    }


def _found(info: dict[str, Any], children: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    return color_lights([ColorDevice("wall", "Wall Pixels", info, children or {})])


def _lamp(number: int, label: str, **schema: Any) -> dict[str, Any]:
    return {"local_id": number, "padded": f"{number:02}", "label": label, "schema": schema}


@pytest.mark.parametrize("case", CASES, ids=[case["what"] for case in CASES])
def test_the_picked_color_fills_what_the_driver_marked(case: dict[str, Any]) -> None:
    """The Builder's ``pickedColorParams`` runs the same cases."""
    assert picked_params({"params": case["params"]}) == dict.fromkeys(case["filled"], "$value")


def test_a_light_is_connected_whole() -> None:
    assert _found(_pixels()) == {"waiting": [], "lights": [{
        "id": "device.wall:show_color",
        "device_id": "wall",
        "device_name": "Wall Pixels",
        "label": "Wall Pixels",
        "kind": "",
        "action": {"action": "device.command", "device": "wall", "command": "show_color", "params": {"color": "$value"}},
        "command_label": "Show Color",
        "reading": {"key": "device.wall.color", "label": "Color"},
        "needs": [],
        "dimmer": {
            "action": {"action": "device.command", "device": "wall", "command": "set_intensity", "params": {"level": "$value"}},
            "command_label": "Set Intensity",
            "reading": {"key": "device.wall.intensity", "label": "Intensity"},
            "min": 0,
            "max": 100,
            "needs": [],
        },
    }]}


def test_a_light_with_no_dimmer_says_so() -> None:
    commands = {"show_color": {"params": {"color": COLOR}}}
    [light] = _found(_pixels(commands=commands))["lights"]
    assert light["dimmer"] is None
    assert light["command_label"] == "show_color"


def test_a_device_that_declares_nothing_is_not_offered() -> None:
    commands = {"set_color": {"params": {"color": {"type": "string", "required": True}}}}
    assert _found({"commands": commands}) == {"lights": [], "waiting": []}
    assert _found({}) == {"lights": [], "waiting": []}


def test_a_dimmer_alone_is_no_color_light() -> None:
    assert _found({"commands": {"set_level": {"params": {"level": LEVEL}}}}) == {"lights": [], "waiting": []}


OPTIONAL = {**COLOR, "required": False}
SHOW_TEXT = {"label": "Show Text", "params": {"text": {"type": "string", "label": "Text", "required": True}, "color": OPTIONAL}}


def test_a_command_that_can_be_sent_without_its_color_is_a_row_by_its_own_name() -> None:
    """A display's text is no light, and its color can still be picked."""
    [row] = _found({"state_variables": {"color": COLOR_READING}, "commands": {"show_text": SHOW_TEXT}})["lights"]
    assert row["label"] == "Show Text"
    assert row["action"]["params"] == {"color": "$value"}
    assert [need["param"] for need in row["needs"]] == ["text"]
    # Nothing says the reading is the text's color.
    assert row["reading"] is None


def test_a_light_is_the_same_row_beside_a_command_with_an_optional_color() -> None:
    info = _pixels()
    [alone] = _found(info)["lights"]
    info["commands"] = {"run_test": {"label": "Run Test", "params": {"color": OPTIONAL}}, **info["commands"]}
    light, test = _found(info)["lights"]
    assert light == alone
    assert (test["label"], test["reading"], test["dimmer"]) == ("Run Test", None, None)


def test_a_lamp_keeps_its_name_beside_what_else_it_does_in_a_color() -> None:
    info = _bridge()
    info["commands"]["flash"] = {"label": "Flash", "params": {"lamp": LAMP, "color": OPTIONAL}}
    info["commands"]["show_text"] = SHOW_TEXT
    lamps = [_lamp(1, "Desk", color=COLOR_READING, level=LEVEL_READING), _lamp(2, "Hall", level=LEVEL_READING)]
    lights = _found(info, {"lamp": lamps})["lights"]
    assert [light["label"] for light in lights] == ["Desk", "Desk · Flash", "Show Text"]
    assert lights[1]["action"]["params"] == {"lamp": "1", "color": "$value"}


def test_a_devices_own_color_keeps_its_name_beside_its_childrens_optional_one() -> None:
    info = _pixels()
    info["commands"]["flash"] = {"label": "Flash", "params": {"lamp": LAMP, "color": OPTIONAL}}
    assert [light["label"] for light in _found(info, {"lamp": [_lamp(1, "Desk")]})["lights"]] == ["Wall Pixels", "Desk · Flash"]
    # Its lamps are still to come.
    assert [device["device_id"] for device in _found(info)["waiting"]] == ["wall"]


def test_what_only_the_author_knows_is_named() -> None:
    start = {"type": "integer", "label": "First Channel", "required": True, "max": 510}
    commands = {"set_color": {"params": {"start": start, "color": COLOR}}}
    [light] = _found({"commands": commands})["lights"]
    assert light["needs"] == [{"param": "start", "label": "First Channel", "def": start}]
    assert light["reading"] is None


def test_a_dimmer_that_needs_more_is_left_to_the_author() -> None:
    commands = {
        "show_color": {"params": {"color": COLOR}},
        "set_level": {"params": {"start": {"type": "integer", "required": True}, "level": LEVEL}},
    }
    assert _found({"commands": commands})["lights"][0]["dimmer"] is None


def _console(**level_params: Any) -> dict[str, Any]:
    """A lighting desk: each command says which channel it is for."""
    channel = {"type": "integer", "label": "Channel", "required": True}
    return {"commands": {
        "set_color": {"params": {"channel": channel, "color": COLOR}},
        "set_level": {"params": {"channel": channel, "level": LEVEL, **level_params}},
    }}


def test_a_dimmer_that_needs_what_the_color_does_is_connected_with_it() -> None:
    """The channel is typed once, and both commands get it."""
    [light] = _found(_console())["lights"]
    assert [need["param"] for need in light["needs"]] == ["channel"]
    assert light["dimmer"]["needs"] == ["channel"]
    assert light["dimmer"]["action"]["params"] == {"level": "$value"}


def test_a_dimmer_that_needs_one_thing_more_than_the_color_is_not() -> None:
    [light] = _found(_console(fader={"type": "integer", "required": True}))["lights"]
    assert light["dimmer"] is None


def test_a_reading_over_another_range_is_not_the_dimmers() -> None:
    """The bar has one range, so a reading in other units would draw it wrong."""
    variables = {"color": COLOR_READING, "intensity": {**LEVEL_READING, "max": 254}}
    [light] = _found(_pixels(state_variables=variables))["lights"]
    assert light["dimmer"]["reading"] is None
    assert light["dimmer"]["max"] == 100


def test_a_light_that_reports_zero_while_off_still_shows_its_level() -> None:
    """A bridge takes 1 to 100 and says 0 for a lamp that is off: one scale."""
    info = _pixels()
    info["commands"]["set_intensity"]["params"]["level"] = {**LEVEL, "min": 1}
    [light] = _found(info)["lights"]
    assert light["dimmer"]["reading"]["key"] == "device.wall.intensity"
    assert (light["dimmer"]["min"], light["dimmer"]["max"]) == (1, 100)


def _two_colors(**sets: dict[str, str]) -> dict[str, Any]:
    return {
        "state_variables": {"on_color": COLOR_READING, "off_color": COLOR_READING},
        "commands": {
            name: {"label": label, "params": {"color": COLOR}, **({"sets": sets[name]} if name in sets else {})}
            for name, label in (("set_on", "Set On Color"), ("set_off", "Set Off Color"))
        },
    }


def test_two_colors_on_one_device_are_two_rows_each_with_its_own_reading() -> None:
    lights = _found(_two_colors(set_on={"on_color": "{color}"}, set_off={"off_color": "{color}"}))["lights"]
    assert [(light["label"], light["reading"]["key"]) for light in lights] == [
        ("Set On Color", "device.wall.on_color"),
        ("Set Off Color", "device.wall.off_color"),
    ]


def test_two_readings_with_nothing_to_tell_them_apart_connect_neither() -> None:
    assert [light["reading"] for light in _found(_two_colors())["lights"]] == [None, None]


def _bridge() -> dict[str, Any]:
    parts = {part: {"type": "number", "min": 0, "max": 1, "required": True, "color_form": part} for part in ("red", "green", "blue")}
    return {
        "child_entity_types": {"lamp": {"label": "Lamp", "state_variables": {}}},
        "commands": {
            "set_lamp_rgb": {"label": "Set Lamp RGB", "params": {"lamp": LAMP, **parts}},
            "set_lamp_color": {"label": "Set Lamp Color", "params": {"lamp": LAMP, "color": COLOR}, "sets": {"color": "{color}"}},
            "set_lamp_level": {"label": "Set Lamp Level", "params": {"lamp": LAMP, "level": LEVEL}, "sets": {"level": "{level}"}},
        },
    }


def test_each_lamp_that_reports_a_color_is_a_row() -> None:
    lamps = [
        _lamp(1, "Desk", color=COLOR_READING, level=LEVEL_READING),
        _lamp(2, "Hall", level=LEVEL_READING),
        _lamp(3, "", color=COLOR_READING),
    ]
    desk, unnamed = _found(_bridge(), {"lamp": lamps})["lights"]
    assert (desk["label"], unnamed["label"]) == ("Desk", "Lamp 03")
    assert desk["kind"] == "Lamp"
    # One row: the command that takes the whole color, not its parts as well.
    assert desk["action"]["command"] == "set_lamp_color"
    assert desk["action"]["params"] == {"lamp": "1", "color": "$value"}
    assert desk["reading"]["key"] == "device.wall.lamp.01.color"
    assert desk["dimmer"]["action"]["params"] == {"lamp": "1", "level": "$value"}
    assert desk["dimmer"]["reading"]["key"] == "device.wall.lamp.01.level"
    assert unnamed["dimmer"] is None


def test_lamps_that_report_no_color_are_all_offered() -> None:
    lights = _found(_bridge(), {"lamp": [_lamp(1, "Desk"), _lamp(2, "Hall")]})["lights"]
    assert [light["label"] for light in lights] == ["Desk", "Hall"]
    assert [light["reading"] for light in lights] == [None, None]


def test_a_command_beside_a_devices_lights_is_not_named_as_the_device() -> None:
    """A device's own name over its lamps would read as all of them at once."""
    info = _bridge()
    info["commands"]["set_address"] = {
        "label": "Set Color by Address", "params": {"address": {"type": "integer", "required": True}, "color": COLOR},
    }
    found = _found(info, {"lamp": [_lamp(1, "Desk", color=COLOR_READING)]})
    assert [light["label"] for light in found["lights"]] == ["Desk", "Set Color by Address"]
    assert found["waiting"] == []
    # Before the lamps are in, the command beside them is not all there is.
    assert [device["device_id"] for device in _found(info)["waiting"]] == ["wall"]


def test_a_bridge_that_has_listed_nothing_yet_is_waited_for() -> None:
    assert _found(_bridge()) == {"lights": [], "waiting": [{"device_id": "wall", "device_name": "Wall Pixels"}]}


class _AcmeBridge(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {"id": "acme_bridge", "name": "Acme Bridge", "transport": "tcp", **_bridge()}
    DRIVER_INFO["child_entity_types"] = {"lamp": {
        "label": "Lamp", "id_format": {"type": "integer", "min": 1, "max": 9, "pad_width": 2}, "label_field": "name",
        "state_variables": {"name": {"type": "string"}, "color": COLOR_READING, "level": LEVEL_READING},
    }}

    async def connect(self) -> None:
        for number, name in ((1, "Desk"), (2, "Hall")):
            self.register_child("lamp", number, initial_state={"name": name})

    async def send_command(self, command: str, params: dict[str, Any] | None = None) -> None:
        return None


async def test_the_builder_is_told_what_the_running_bridge_has_listed(tmp_path: Path) -> None:
    register_driver(_AcmeBridge)
    engine = Engine(str(tmp_path / "project.avc"))
    running = DeviceConfig(
        id="lights", driver="acme_bridge", name="Lights",
        child_entities={"lamp": {"02": ChildEntityConfig(label="Hallway", config={})}},
    )
    stopped = DeviceConfig(id="spare", driver="acme_bridge", name="Spare", enabled=False)
    unknown = DeviceConfig(id="gone", driver="acme_not_installed", name="Gone")
    engine.project = ProjectConfig(project=ProjectMeta(id="p", name="P"), devices=[running, stopped, unknown])
    save_project(tmp_path / "project.avc", engine.project)
    await engine.devices.add_device(engine.resolved_device_config(running))
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        answer = TestClient(app).get("/api/ui/color-lights").json()
    finally:
        await engine.devices.disconnect_all()
        rest.set_engine(None)
        ws.set_engine(None)
        unregister_driver("acme_bridge")
    assert [(light["label"], light["reading"]["key"]) for light in answer["lights"]] == [
        ("Desk", "device.lights.lamp.01.color"), ("Hallway", "device.lights.lamp.02.color"),
    ]
    assert answer["waiting"] == [{"device_id": "spare", "device_name": "Spare"}]
