"""``POST /api/macros/{id}/references``: what still names a macro, for the
IDE's delete dialog.

The dialog posts the macros and the UI it is holding, unsaved, and lists the
sentences that come back, in the walk's order (``core/macro_references``),
the project's custom-control code and scripts included. A part it leaves out
is read from the saved project. A body that is no project's macros or UI is
refused, so the dialog can say it could not check rather than show nothing.

Every macro, page and script here is invented.
"""

from __future__ import annotations

import json

import httpx
import pytest

from openavc.api import rest, ws
from openavc.core.engine import Engine
from openavc.core.plugin_loader import register_plugin_class
from openavc.core.project_loader import ProjectConfig, save_project
from openavc.main import app

pytestmark = pytest.mark.asyncio


def _seed() -> dict:
    return {
        "project": {"id": "macro_route", "name": "Macro Route"},
        "macros": [
            {"id": "lights_on", "name": "Lights On", "steps": [],
             # Its own trigger goes with it.
             "triggers": [{"id": "retry", "type": "event", "event_pattern": "macro.error.lights_on"}]},
            {"id": "start", "name": "Start Meeting", "steps": [
                {"action": "conditional",
                 "condition": {"key": "var.mode", "operator": "eq", "value": "present"},
                 "then_steps": [{"action": "macro", "macro": "lights_on"}]},
            ]},
            {"id": "after", "name": "After Lights", "steps": [], "triggers": [
                {"id": "done", "type": "event", "event_pattern": "macro.completed.lights_on"},
                {"id": "every", "type": "event", "event_pattern": "macro.completed.*"},
            ]},
            {"id": "evening", "name": "Evening", "steps": []},
        ],
        "ui": {
            "pages": [{"id": "home", "name": "Home", "elements": [
                {"id": "present", "type": "button", "label": "Present",
                 "bindings": {"do": {"press": [{"action": "macro", "macro": "lights_on"}]}}},
                {"id": "room_map", "type": "custom", "label": "Room Map", "custom_file": "room_map.html"},
            ]}],
            "master_elements": [],
        },
        "scripts": [
            {"id": "evening_routine", "file": "evening_routine.py"},
            {"id": "unrelated", "file": "unrelated.py"},
        ],
        # Switched off: its settings still name the macro, and switching it
        # back on runs them.
        "plugins": {"acme_bridge": {"enabled": False, "config": {
            "inbound": [{"action": "run_macro", "macro_id": "lights_on"}],
        }}},
    }


class _AcmeBridge:
    PLUGIN_INFO = {"id": "acme_bridge", "name": "Acme Bridge", "version": "1.0.0"}
    CONFIG_SCHEMA = {"inbound": {"type": "mapping_list", "label": "Inbound", "item_schema": {
        "action": {"type": "select", "label": "Action"},
        "macro_id": {"type": "macro_ref", "label": "Macro", "visible_when": {"action": "run_macro"}},
    }}}


@pytest.fixture
def engine(tmp_path):
    project_path = tmp_path / "project.avc"
    engine = Engine(str(project_path))
    engine.project = ProjectConfig.model_validate(_seed())
    save_project(str(project_path), engine.project)
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "evening_routine.py").write_text(
        'from openavc import macros\n\nasync def go():\n    await macros.execute("lights_on")\n',
        encoding="utf-8",
    )
    (scripts / "unrelated.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "room_map.html").write_text(
        "<button onclick=\"parent.postMessage({type: 'openavc:action', "
        "action: 'macro.run', macro: 'lights_on'}, '*')\">Lights</button>",
        encoding="utf-8",
    )
    register_plugin_class(_AcmeBridge)
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        yield engine
    finally:
        rest.set_engine(None)
        ws.set_engine(None)


async def _post(macro_id: str, body: object) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        return await http.post(
            f"/api/macros/{macro_id}/references",
            content=json.dumps(body),
            headers={"content-type": "application/json"},
        )


def _messages(reply: httpx.Response) -> list[str]:
    assert reply.status_code == 200, reply.text
    return [ref["message"] for ref in reply.json()["references"]]


async def test_everything_that_names_the_macro_in_the_walks_order(engine) -> None:
    """Another macro's step, inside a branch; another macro's trigger on its
    run; a control's press; a custom control's own code; a plugin's setting;
    a script. Its own trigger and a glob over every macro are not
    references."""
    reply = await _post("lights_on", {})
    assert _messages(reply) == [
        'Macro "Start Meeting": 1 step(s)',
        'Macro "After Lights" trigger: macro.completed.lights_on',
        'UI page "Home" element "Present"',
        'UI page "Home" element "Room Map"',
        'Plugin "Acme Bridge": Inbound, row 1, Macro',
        'Script "evening_routine.py"',
    ]
    assert [ref["kind"] for ref in reply.json()["references"]] == [
        "macro", "trigger", "binding", "binding", "plugin", "script",
    ]


async def test_each_reference_carries_the_ids_to_go_and_fix_it(engine) -> None:
    refs = (await _post("lights_on", {})).json()["references"]
    assert refs[0]["macro_id"] == "start" and refs[0]["steps"] == 1
    assert refs[1]["trigger_id"] == "done"
    assert (refs[2]["page_id"], refs[2]["element_id"], refs[2]["slots"]) == ("home", "present", ["do.press"])
    assert refs[3]["slots"] == ["custom_file"]
    assert (refs[4]["plugin_id"], refs[4]["field"]) == ("acme_bridge", "inbound[0].macro_id")
    assert (refs[5]["script_id"], refs[5]["file"]) == ("evening_routine", "evening_routine.py")


async def test_the_posted_macros_and_ui_are_read_instead_of_the_saved_ones(engine) -> None:
    """The IDE holds edits it has not saved yet: a step added a moment ago
    names the macro, and a control removed a moment ago no longer does."""
    held = engine.project.model_dump(mode="json")
    held["macros"][3]["steps"] = [{"action": "macro", "macro": "lights_on"}]
    held["ui"]["pages"][0]["elements"] = held["ui"]["pages"][0]["elements"][1:]
    messages = _messages(await _post("lights_on", {"macros": held["macros"], "ui": held["ui"]}))
    assert 'Macro "Evening": 1 step(s)' in messages
    assert 'UI page "Home" element "Present"' not in messages
    assert 'UI page "Home" element "Room Map"' in messages


async def test_an_unused_macro_has_none(engine) -> None:
    assert _messages(await _post("evening", {})) == []


@pytest.mark.parametrize("body", [
    {"macros": {"id": "start"}},
    {"ui": []},
    {"macros": [{"name": "No Id"}]},
    {"ui": {"pages": [{"id": "home"}]}},
    ["macros"],
])
async def test_a_body_that_is_no_projects_macros_or_ui_is_refused(engine, body) -> None:
    reply = await _post("lights_on", body)
    assert reply.status_code == 422, reply.text


async def test_a_request_with_no_body_reads_the_saved_project(engine) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        reply = await http.post("/api/macros/lights_on/references")
    assert _messages(reply)[0] == 'Macro "Start Meeting": 1 step(s)'


async def test_without_a_project_there_is_nothing_to_ask(engine) -> None:
    engine.project = None
    assert (await _post("lights_on", {})).status_code == 404
