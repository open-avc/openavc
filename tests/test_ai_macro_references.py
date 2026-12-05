"""The AI's reference check for a macro or a variable names what still uses it.

``check_references`` and the AI's ``delete_macro`` / ``delete_variable`` hand
back an impact before a delete. For a macro, the walk looked for trigger fields
no trigger has and never read another macro's steps, so a macro called from a
second macro, at the top level or inside a conditional branch, was reported as
used by nothing; and it never read a trigger at all, so another macro's event
trigger on ``macro.completed.<id>`` was missed, as was a matrix's preset button
and a matrix row's own route. For a variable, it read a trigger's ``key`` where
the field is ``state_key``, so a trigger watching the variable was missed too.
An empty impact reads as an all-clear, which is worse than no answer.

Every macro, variable and page here is invented.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from openavc.api import rest, ws
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.engine import Engine
from openavc.core.plugin_loader import register_plugin_class
from openavc.core.project_loader import PluginConfig, ProjectConfig, save_project


def _seed() -> dict:
    return {
        "project": {"id": "macro_refs", "name": "Macro References"},
        "variables": [
            {"id": "mode", "type": "string", "default": ""},
            {"id": "spare", "type": "string", "default": ""},
            {"id": "room_state", "type": "string", "default": ""},
            {"id": "wanted", "type": "string", "default": ""},
            {"id": "lamp", "type": "string", "default": ""},
        ],
        "macros": [
            {
                "id": "follow", "name": "Follow",
                "steps": [
                    {"action": "delay", "seconds": 1,
                     "skip_if": {"key": "device.acme.input", "operator": "eq", "value": "$var.wanted"}},
                ],
                "triggers": [
                    {"id": "t_guard", "type": "event", "event_pattern": "go",
                     "conditions": [{"key": "device.acme.power", "operator": "ne", "value": "$var.wanted"}]},
                    {"id": "t_state", "type": "state_change", "state_key": "device.acme.level",
                     "state_operator": "eq", "state_value": "$var.wanted"},
                ],
            },
            {"id": "lights_on", "name": "Lights On", "steps": [],
             # Its own trigger goes with it, so it is not a reference.
             "triggers": [{"id": "retry", "type": "event", "event_pattern": "macro.error.lights_on"}]},
            {
                "id": "after_lights", "name": "After Lights",
                "steps": [],
                "triggers": [
                    {"id": "after_done", "type": "event", "event_pattern": "macro.completed.lights_on"},
                    {"id": "after_failed", "type": "event", "event_pattern": "macro.error.lights_on"},
                    # Every macro's runs, and a macro whose id only starts the same.
                    {"id": "any_done", "type": "event", "event_pattern": "macro.completed.*"},
                    {"id": "lookalike", "type": "event", "event_pattern": "macro.completed.lights_on_late"},
                ],
            },
            # Named "completed": the event's own word in every pattern above.
            {"id": "completed", "name": "Completed", "steps": []},
            {
                "id": "start", "name": "Start Meeting",
                "steps": [
                    {"action": "conditional",
                     "condition": {"key": "var.mode", "operator": "eq", "value": "present"},
                     "then_steps": [{"action": "macro", "macro": "lights_on"}],
                     "else_steps": [{"action": "delay", "seconds": 1}]},
                ],
                "triggers": [
                    {"id": "on_mode", "type": "state_change", "state_key": "var.mode"},
                ],
            },
            {
                "id": "shutdown", "name": "Shut Down",
                "steps": [
                    {"action": "macro", "macro": "lights_on"},
                    {"action": "state.set", "key": "var.mode", "value": "off"},
                ],
            },
            {
                "id": "evening", "name": "Evening",
                "steps": [],
                "triggers": [
                    {"id": "dusk", "type": "schedule", "cron": "0 18 * * *",
                     "conditions": [{"key": "var.mode", "operator": "eq", "value": "present"}]},
                ],
            },
            {
                "id": "stuck", "name": "Stuck",
                "steps": [
                    {"action": "help.request", "message": "The room is stuck in $var.room_state."},
                ],
            },
        ],
        "scripts": [{"id": "evening_routine", "file": "evening_routine.py"}],
        "ui": {
            "pages": [{"id": "home", "name": "Home", "elements": [
                # The shape every control is saved in: show and do, each
                # holding its slots.
                {"id": "present", "type": "button", "label": "Present",
                 "bindings": {
                     "show": {"look": {"key": "var.mode", "condition": {"equals": "present"},
                                       "style_active": {"bg_color": "#4CAF50"}}},
                     "do": {"press": [{"action": "macro", "macro": "lights_on"}]},
                 }},
                {"id": "progress", "type": "label", "text": "",
                 "bindings": {"show": {"value": {"source": "macro_progress", "macro": "lights_on",
                                                 "idle_text": "Ready"}}}},
                {"id": "mode_text", "type": "label", "text": "",
                 "bindings": {"show": {"value": {"key": "var.mode", "format": "{value}"}}}},
                # A matrix_config left on a button runs nothing.
                {"id": "not_a_matrix", "type": "button", "label": "Not a Matrix",
                 "matrix_config": {"presets": [{"name": "All On", "macro": "lights_on"}]}},
                # A preset button and a row's own route run it from the matrix.
                {"id": "switcher", "type": "matrix", "label": "Switcher",
                 "matrix_config": {
                     "sources": [{"value": 1, "label": "Laptop"}],
                     "destinations": [{"value": 1, "label": "Screen",
                                       "route": [{"action": "macro", "macro": "lights_on"}]}],
                     "presets": [{"name": "All On", "macro": "lights_on"}],
                 }},
                # A custom control's own code runs it; another names it only
                # in comments.
                {"id": "room_map", "type": "custom", "label": "Room Map",
                 "custom_file": "room_map/index.html", "grant": {"macros": True, "variables": ["lamp"]}},
                {"id": "old_map", "type": "custom", "label": "Old Map",
                 "custom_file": "old_map.html", "grant": {"macros": True}},
            ]},
                # A page handed over to markup that runs it.
                {"id": "lobby", "name": "Lobby", "render_mode": "custom",
                 "custom_file": "lobby.html", "grant": {"macros": True, "variables": ["lamp"]}, "elements": []},
            ],
            "master_elements": [
                {"id": "all_on", "type": "button", "label": "All On", "pages": "*",
                 "bindings": {"do": {"press": [{"action": "macro", "macro": "lights_on"}]}}},
                {"id": "corner_map", "type": "custom", "label": "Corner Map", "pages": "*",
                 "custom_file": "room_map/index.html", "grant": {"macros": True, "variables": ["lamp"]}},
            ],
        },
    }


@pytest.fixture
async def handler(tmp_path):
    project_path = str(tmp_path / "project.avc")
    engine = Engine(project_path)
    engine.project = ProjectConfig.model_validate(_seed())
    save_project(project_path, engine.project)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "evening_routine.py").write_text(
        'from openavc import macros\n\nasync def go():\n    await macros.execute("lights_on")\n',
        encoding="utf-8",
    )
    ui = tmp_path / "ui"
    (ui / "room_map").mkdir(parents=True)
    (ui / "room_map" / "index.html").write_text(
        '<div id="map"></div><script src="map.js"></script>', encoding="utf-8",
    )
    (ui / "room_map" / "map.js").write_text(
        "document.getElementById('map').onclick = () => parent.postMessage("
        "{type: 'openavc:action', action: 'macro.run', macro: 'lights_on'}, '*');",
        encoding="utf-8",
    )
    (ui / "old_map.html").write_text(
        "<!-- ran lights_on once --><script>// lights_on moved to the lobby\n</script>",
        encoding="utf-8",
    )
    (ui / "lobby.html").write_text(
        "<button onclick=\"parent.postMessage({type: 'openavc:action', "
        "action: 'macro.run', macro: 'lights_on'}, '*')\">Lights</button>",
        encoding="utf-8",
    )

    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        yield AIToolHandler(MagicMock(), engine.devices, MagicMock())
    finally:
        rest.set_engine(None)
        ws.set_engine(None)


async def _refs(handler, ref_type: str, ref_id: str) -> dict:
    return (await handler._check_references({"type": ref_type, "id": ref_id}))["referenced_by"]


async def test_a_macro_called_from_another_macro_is_reported(handler) -> None:
    """One caller reaches it inside a conditional's then_steps, one at the top."""
    refs = await _refs(handler, "macro", "lights_on")
    assert [(m["macro_id"], m["steps"]) for m in refs["macros"]] == [
        ("start", 1), ("shutdown", 1),
    ]


async def test_a_control_running_the_macro_is_reported(handler) -> None:
    """A button's press, a label showing its progress, a matrix's row route
    and preset button, and a master element, which is on every page: one
    finding per control, naming the slots that carry it. The custom controls
    whose code names it come after them."""
    refs = await _refs(handler, "macro", "lights_on")
    bound = [b for b in refs["bindings"] if b["slots"] != ["custom_file"]]
    assert [(b.get("page_id"), b["element_id"], b["slots"]) for b in bound] == [
        ("home", "present", ["do.press"]),
        ("home", "progress", ["show.value"]),
        ("home", "switcher", ["matrix_config.destinations", "matrix_config.presets"]),
        (None, "all_on", ["do.press"]),
    ]
    assert [b["message"] for b in bound] == [
        'UI page "Home" element "Present"',
        'UI page "Home" element "progress"',
        'UI page "Home" element "Switcher"',
        'UI master element "All On"',
    ]
    assert refs["bindings"][len(bound):] == [b for b in refs["bindings"] if b not in bound]


async def test_a_custom_control_whose_code_runs_the_macro_is_reported(handler) -> None:
    """A control's own files (the entry and the script it loads) and a page
    handed over to markup are read for the macro's id; a control that names it
    only in comments is not reported."""
    refs = await _refs(handler, "macro", "lights_on")
    custom = [b for b in refs["bindings"] if b["slots"] == ["custom_file"]]
    assert [(b.get("page_id"), b.get("element_id"), b["message"]) for b in custom] == [
        ("home", "room_map", 'UI page "Home" element "Room Map"'),
        ("lobby", None, 'UI page "Lobby"'),
        (None, "corner_map", 'UI master element "Corner Map"'),
    ]


async def test_a_trigger_on_the_macros_run_is_reported(handler) -> None:
    """Another macro's event trigger on its completion or its error. Its own
    trigger, a glob over every macro and a longer id are not references."""
    refs = await _refs(handler, "macro", "lights_on")
    assert [(t["macro_id"], t["trigger_id"], t["value"]) for t in refs["triggers"]] == [
        ("after_lights", "after_done", "macro.completed.lights_on"),
        ("after_lights", "after_failed", "macro.error.lights_on"),
    ]
    assert [t["message"] for t in refs["triggers"]] == [
        'Macro "After Lights" trigger: macro.completed.lights_on',
        'Macro "After Lights" trigger: macro.error.lights_on',
    ]


class _AcmeSurface:
    """A control surface: a typed setting, and keys in its own layout."""

    PLUGIN_INFO = {"id": "acme_surface", "name": "Acme Surface", "version": "1.0.0"}
    CONFIG_SCHEMA = {"idle_macro": {"type": "macro_ref", "label": "Idle Macro"}}

    @classmethod
    def config_references(cls, config):
        return [
            {"type": "macro_ref", "value": key["macro"], "where": f"Key {i + 1}"}
            for i, key in enumerate(config.get("keys", []))
        ]


async def test_a_plugin_setting_naming_the_macro_is_reported(handler) -> None:
    """A typed setting and a key of the plugin's own layout, one finding each,
    whether or not the plugin is switched on."""
    register_plugin_class(_AcmeSurface)
    handler._get_engine().project.plugins["acme_surface"] = PluginConfig(
        enabled=False, config={"idle_macro": "lights_on", "keys": [{"macro": "evening"}, {"macro": "lights_on"}]},
    )
    refs = await _refs(handler, "macro", "lights_on")
    assert refs["plugins"] == [
        {"plugin_id": "acme_surface", "plugin_name": "Acme Surface", "place": "Idle Macro",
         "field": "idle_macro", "message": 'Plugin "Acme Surface": Idle Macro'},
        {"plugin_id": "acme_surface", "plugin_name": "Acme Surface", "place": "Key 2",
         "message": 'Plugin "Acme Surface": Key 2'},
    ]
    result = await handler._delete_macro({"macro_id": "lights_on"})
    assert [p["place"] for p in result["impact"]["plugins"]] == ["Idle Macro", "Key 2"]


async def test_a_macro_named_like_an_event_is_not_named_by_its_patterns(handler) -> None:
    """``macro.completed.lights_on`` names lights_on, not a macro called "completed"."""
    assert await _refs(handler, "macro", "completed") == {}


async def test_a_script_naming_the_macro_is_reported(handler) -> None:
    """A script is Python the platform does not parse: a text search, one
    finding per script, with its sentence."""
    refs = await _refs(handler, "macro", "lights_on")
    assert refs["scripts"] == [
        {"script_id": "evening_routine", "file": "evening_routine.py", "message": 'Script "evening_routine.py"'},
    ]


async def test_an_uncalled_macro_still_reports_nothing(handler) -> None:
    assert await _refs(handler, "macro", "evening") == {}


async def test_deleting_a_called_macro_carries_the_impact(handler) -> None:
    result = await handler._delete_macro({"macro_id": "lights_on"})
    assert result["status"] == "deleted"
    assert [m["macro_id"] for m in result["impact"]["macros"]] == ["start", "shutdown"]
    assert [t["trigger_id"] for t in result["impact"]["triggers"]] == ["after_done", "after_failed"]
    assert [b.get("element_id", b.get("page_id")) for b in result["impact"]["bindings"]] == [
        "present", "progress", "switcher", "all_on", "room_map", "lobby", "corner_map",
    ]


async def test_a_variable_watched_by_a_trigger_is_reported(handler) -> None:
    """The trigger's own key and a guard condition on another trigger."""
    refs = await _refs(handler, "variable", "mode")
    assert [(t["macro_id"], t["trigger_id"], t["field"]) for t in refs["triggers"]] == [
        ("start", "on_mode", "state_key"), ("evening", "dusk", "condition"),
    ]


async def test_a_variable_a_macro_reads_or_sets_is_reported(handler) -> None:
    refs = await _refs(handler, "variable", "mode")
    assert [(m["macro_id"], m["steps"]) for m in refs["macros"]] == [
        ("start", 1), ("shutdown", 1),
    ]


async def test_a_control_showing_the_variable_is_reported(handler) -> None:
    refs = await _refs(handler, "variable", "mode")
    assert [(b["element_id"], b["slot"]) for b in refs["bindings"]] == [
        ("present", "show.look"), ("mode_text", "show.value"),
    ]


async def test_a_variable_named_in_a_help_message_is_reported(handler) -> None:
    """The message resolves ``$var.x`` inside the sentence, so it is a use."""
    refs = await _refs(handler, "variable", "room_state")
    assert [(m["macro_id"], m["steps"]) for m in refs["macros"]] == [("stuck", 1)]


async def test_deleting_a_shown_variable_carries_the_impact(handler) -> None:
    result = await handler._delete_variable({"id": "mode"})
    assert result["status"] == "deleted"
    assert [b["element_id"] for b in result["impact"]["bindings"]] == ["present", "mode_text"]


async def test_a_variable_a_condition_compares_with_is_reported(handler) -> None:
    """A condition whose value names the variable (``$var.wanted``) reads it."""
    refs = await _refs(handler, "variable", "wanted")
    assert [(m["macro_id"], m["steps"]) for m in refs["macros"]] == [("follow", 1)]
    assert [(t["macro_id"], t["trigger_id"], t["field"]) for t in refs["triggers"]] == [
        ("follow", "t_guard", "condition_value"), ("follow", "t_state", "state_value"),
    ]


async def test_an_unused_variable_still_reports_nothing(handler) -> None:
    assert await _refs(handler, "variable", "spare") == {}


async def test_a_variable_granted_to_a_custom_control_is_reported(handler) -> None:
    """A custom page's, a custom control's and a custom master's grant lists
    the variables it may read and write, so each is a use of it."""
    refs = await _refs(handler, "variable", "lamp")
    assert refs["bindings"] == [
        {"page_id": "lobby", "slot": "grant.variables"},
        {"page_id": "home", "element_id": "room_map", "slot": "grant.variables"},
        {"element_id": "corner_map", "slot": "grant.variables"},
    ]
