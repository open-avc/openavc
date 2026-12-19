"""Deleting a device lists the plugin settings that name it.

A plugin's settings reach a device as surely as a macro step does: a message
bridge's row that sends it a command on a message, a row that publishes one
of its state keys, a control surface's key that sends it a command on a
press. Deleting the device leaves each of them sending to nothing, as quietly
as a button. ``plugin_config.config_references`` reads what a saved config
names (the typed fields the settings form shows, then the plugin's own
``config_references`` hook), ``plugin_config.project_config_references``
lists it plugin by plugin for the project, and the device walk reports each
setting that names the device: one typed as a device whose value is its id,
or one typed as a state key on one of its keys.

``GET /api/devices/plugin-references`` serves the same list to the Programmer, whose
delete warning runs its own copy of the device walk on unsaved project state
(``test_device_references_parity.py`` holds the two together).

Every plugin, device and macro here is invented.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest, ws
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.device_references import as_reference_report, find_device_references
from openavc.core.engine import Engine
from openavc.core.macro_references import find_macro_references
from openavc.core.plugin_config import project_config_references
from openavc.core.plugin_loader import register_plugin_class
from openavc.core.project_loader import ProjectConfig, save_project
from openavc.main import app


class _AcmeBridge:
    PLUGIN_INFO = {"id": "acme_bridge", "name": "Acme Bridge", "version": "1.0.0"}
    CONFIG_SCHEMA = {
        "outbound": {
            "type": "mapping_list",
            "label": "Outbound",
            "item_schema": {
                "state_key": {"type": "state_key", "label": "State Key"},
                "topic": {"type": "string", "label": "Topic"},
            },
        },
        "inbound": {
            "type": "mapping_list",
            "label": "Inbound",
            "item_schema": {
                "action": {"type": "select", "label": "Action"},
                "device_id": {"type": "device_ref", "label": "Device",
                              "visible_when": {"action": "device_command"}},
                "command": {"type": "command_ref", "label": "Command",
                            "visible_when": {"action": "device_command"}},
                "macro_id": {"type": "macro_ref", "label": "Macro",
                             "visible_when": {"action": "run_macro"}},
            },
        },
        "connection": {
            "type": "group",
            "label": "Connection",
            "fields": {"watch_device": {"type": "device_ref", "label": "Watch"}},
        },
    }


class _AcmeKeypad:
    """A layout no schema describes: each key names what it sends to, and
    one key names the same device twice."""

    PLUGIN_INFO = {"id": "acme_keypad", "name": "Acme Keypad", "version": "1.0.0"}
    CONFIG_SCHEMA: dict[str, Any] = {}

    @staticmethod
    def config_references(config):
        refs = []
        for i, key in enumerate(config.get("keys", [])):
            for device in key.get("devices", []):
                refs.append({"type": "device_ref", "value": device, "where": f"Key {i + 1}"})
            if key.get("shows"):
                refs.append({"type": "state_key", "value": key["shows"], "where": f"Key {i + 1}"})
            if key.get("macro"):
                refs.append({"type": "macro_ref", "value": key["macro"], "where": f"Key {i + 1}"})
        return refs


def _plugins() -> dict:
    return {
        "acme_bridge": {"enabled": True, "config": {
            "outbound": [
                {"state_key": "device.widget.power", "topic": "room/power"},
                {"state_key": "device.widget10.power"},
                {"state_key": "var.mode"},
            ],
            "inbound": [
                {"action": "device_command", "device_id": "widget", "command": "power_on"},
                {"action": "run_macro", "device_id": "widget", "macro_id": "lights_on"},
                {"action": "device_command", "device_id": "widget10", "command": "power_on"},
            ],
            "connection": {"watch_device": "widget"},
        }},
        # Switched off: switching it on runs these settings, so they are read.
        "acme_keypad": {"enabled": False, "config": {"keys": [
            {"devices": ["spare"]},
            {"devices": ["widget", "widget"], "shows": "device.widget.input", "macro": "lights_on"},
        ]}},
        # Not installed: nothing says how to read its settings.
        "acme_missing": {"enabled": True, "config": {"device_id": "widget"}},
    }


def _project(**sections) -> ProjectConfig:
    return ProjectConfig.model_validate({"project": {"id": "p", "name": "P"}, **sections})


@pytest.fixture
def installed():
    register_plugin_class(_AcmeBridge)
    register_plugin_class(_AcmeKeypad)


def test_each_plugin_setting_that_names_the_device_is_listed_where_a_person_finds_it(installed) -> None:
    """A device field whose value is its id, a state key on one of its keys,
    a field in a group, a key the plugin's own hook places. Not a sibling's
    id, not a column its row hides, not a plugin that is not installed."""
    refs = find_device_references(_project(plugins=_plugins()), "widget")
    assert [ref.message for ref in refs] == [
        'Plugin "Acme Bridge": Outbound, row 1, State Key',
        'Plugin "Acme Bridge": Inbound, row 1, Device',
        'Plugin "Acme Bridge": Connection, Watch',
        'Plugin "Acme Keypad": Key 2',
    ]


def test_a_plugin_setting_is_reported_with_the_ids_to_go_and_fix_it(installed) -> None:
    report = as_reference_report(find_device_references(_project(plugins=_plugins()), "widget"))
    assert report["plugins"][0] == {
        "plugin_id": "acme_bridge", "plugin_name": "Acme Bridge",
        "place": "Outbound, row 1, State Key", "field": "outbound[0].state_key",
        "message": 'Plugin "Acme Bridge": Outbound, row 1, State Key',
    }
    # A place the plugin named itself has no path in the saved config.
    assert report["plugins"][-1] == {
        "plugin_id": "acme_keypad", "plugin_name": "Acme Keypad", "place": "Key 2",
        "message": 'Plugin "Acme Keypad": Key 2',
    }


def test_plugin_settings_come_after_the_ui(installed) -> None:
    project = _project(
        plugins={"acme_bridge": {"config": {"connection": {"watch_device": "widget"}}}},
        device_groups=[{"id": "wall", "name": "Video Wall", "device_ids": ["widget"]}],
        ui={"pages": [{"id": "home", "name": "Home", "elements": [
            {"id": "vol", "type": "slider", "label": "Volume",
             "bindings": {"show.value": {"key": "device.widget.volume"}}},
        ]}]},
    )
    assert [ref.message for ref in find_device_references(project, "widget")] == [
        'Device group "Video Wall"',
        'UI page "Home" element "Volume"',
        'Plugin "Acme Bridge": Connection, Watch',
    ]


def test_a_command_names_no_device_and_a_macro_names_none_either(installed) -> None:
    """A command field holds a command's name; the device beside it is the
    reference. A macro is the macro walk's."""
    project = _project(plugins={"acme_bridge": {"config": {"inbound": [
        {"action": "device_command", "command": "widget"},
        {"action": "run_macro", "macro_id": "widget"},
    ]}}})
    assert find_device_references(project, "widget") == []


def test_the_project_list_is_every_installed_plugins_references_in_order(installed) -> None:
    settings = project_config_references(_project(plugins=_plugins()).plugins)
    assert [(s["plugin_id"], s["type"], s["value"], s["place"]) for s in settings][:3] == [
        ("acme_bridge", "state_key", "device.widget.power", "Outbound, row 1, State Key"),
        ("acme_bridge", "state_key", "device.widget10.power", "Outbound, row 2, State Key"),
        ("acme_bridge", "state_key", "var.mode", "Outbound, row 3, State Key"),
    ]
    assert {s["plugin_id"] for s in settings} == {"acme_bridge", "acme_keypad"}
    assert settings[-1] == {
        "plugin_id": "acme_keypad", "plugin_name": "Acme Keypad",
        "type": "macro_ref", "value": "lights_on", "place": "Key 2",
    }


def test_the_macro_walk_reads_the_same_list(installed) -> None:
    refs = find_macro_references(_project(plugins=_plugins()), "lights_on")
    assert [ref.message for ref in refs] == [
        'Plugin "Acme Bridge": Inbound, row 2, Macro',
        'Plugin "Acme Keypad": Key 2',
    ]


# --- The doors --------------------------------------------------------------


@pytest.fixture
def engine(tmp_path, installed):
    project_path = str(tmp_path / "project.avc")
    engine = Engine(project_path)
    engine.project = _project(
        devices=[{"id": "widget", "driver": "acme_widget_none", "name": "Widget", "config": {}}],
        plugins=_plugins(),
    )
    save_project(project_path, engine.project)
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        yield engine
    finally:
        rest.set_engine(None)
        ws.set_engine(None)


def test_the_programmer_is_served_every_plugins_references(engine) -> None:
    reply = TestClient(app).get("/api/devices/plugin-references")
    assert reply.status_code == 200, reply.text
    assert reply.json() == {"references": project_config_references(engine.project.plugins)}


def test_the_ai_is_told_of_the_plugin_settings_too(engine) -> None:
    handler = AIToolHandler(MagicMock(), engine.devices, MagicMock())
    impact = handler._find_references("device", "widget")
    assert [ref["message"] for ref in impact["plugins"]] == [
        'Plugin "Acme Bridge": Outbound, row 1, State Key',
        'Plugin "Acme Bridge": Inbound, row 1, Device',
        'Plugin "Acme Bridge": Connection, Watch',
        'Plugin "Acme Keypad": Key 2',
    ]


# --- A variable ---------------------------------------------------------------


def test_a_variable_a_plugin_setting_names_is_reported_to_the_ai(engine) -> None:
    """A state key setting on ``var.<name>`` reads the variable, as one on a
    device's key reads the device: the AI is told before it deletes it."""
    engine.project = _project(plugins={
        **_plugins(),
        "acme_keypad": {"config": {"keys": [{"shows": "var.mode"}, {"shows": "var.mode_2"}]}},
    })
    handler = AIToolHandler(MagicMock(), engine.devices, MagicMock())
    impact = handler._find_references("variable", "mode")
    assert impact["plugins"] == [
        {"plugin_id": "acme_bridge", "plugin_name": "Acme Bridge",
         "place": "Outbound, row 3, State Key", "field": "outbound[2].state_key",
         "message": 'Plugin "Acme Bridge": Outbound, row 3, State Key'},
        {"plugin_id": "acme_keypad", "plugin_name": "Acme Keypad", "place": "Key 1",
         "message": 'Plugin "Acme Keypad": Key 1'},
    ]


def test_a_variable_no_plugin_setting_names_has_no_plugins_in_its_report(engine) -> None:
    handler = AIToolHandler(MagicMock(), engine.devices, MagicMock())
    assert "plugins" not in handler._find_references("variable", "spare")
