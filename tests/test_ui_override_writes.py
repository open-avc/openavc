"""A ``ui.<element id>.<property>`` write is judged against the project's
controls and the override table (``ui/overrides.py``), at every door that
takes one and in both editors' lints.

The write always lands: a ``ui.`` key is also plain state an outside client
may keep. What changes is the answer. A key naming a control the project does
not have, or a property the panel does not draw on that control, comes back
with a warning that says which, so a script, a macro, a Node-RED flow or the
AI learns why nothing on the panel moved.

Every control and project here is invented.
"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from openavc.core.event_references import script_issues
from openavc.core.macro_validation import macro_issues, validate_macro
from openavc.core.project_loader import (
    MasterElement,
    ProjectConfig,
    ProjectMeta,
    UIConfig,
    UIElement,
    UIPage,
)
from openavc.core.state_store import StateStore
from openavc.ui.overrides import (
    OVERRIDE_PROPERTIES,
    drawn_on,
    override_key_note,
    override_notes,
    override_write_note,
    project_controls,
)

_REPO = Path(__file__).resolve().parents[1]

_EVERY_TYPE = tuple(p.name for p in OVERRIDE_PROPERTIES if not p.applies_to)


def _project() -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="p", name="P"),
        ui=UIConfig(
            pages=[
                UIPage(id="main", name="Main", elements=[
                    UIElement(id="acme_slider", type="slider"),
                    UIElement(id="acme_web", type="web"),
                ]),
                UIPage(id="extras", name="Extras", page_type="subpage", elements=[
                    UIElement(id="acme_button", type="button"),
                ]),
            ],
            master_elements=[MasterElement(id="lobby_banner", type="label")],
        ),
    )


# --- the rule -----------------------------------------------------------------


def test_the_controls_are_every_page_s_sub_page_s_and_master_s():
    assert project_controls(_project()) == {
        "acme_slider": "slider", "acme_web": "web",
        "acme_button": "button", "lobby_banner": "label",
    }


@pytest.mark.parametrize("element_type", ["slider", "button", "label", "web"])
def test_what_the_panel_draws_on_a_type_is_read_from_the_table(element_type):
    expected = tuple(
        p.name for p in OVERRIDE_PROPERTIES
        if not p.applies_to or element_type in p.applies_to
    )
    assert drawn_on(element_type) == expected
    assert set(_EVERY_TYPE) <= set(drawn_on(element_type))


@pytest.mark.parametrize("key", [
    "ui.acme_slider.label", "ui.acme_slider.visible", "ui.lobby_banner.bg_color",
    "ui.acme_button.opacity", "ui.acme_web.url", "ui.acme_web.text_color",
])
def test_a_property_the_panel_draws_on_the_control_is_said_nothing_of(key):
    assert override_key_note(key, project_controls(_project())) is None


def test_a_control_the_project_does_not_have_is_named():
    note = override_key_note("ui.vol_slider.label", project_controls(_project()))

    assert note is not None
    assert "'vol_slider'" in note
    assert "'ui.vol_slider.label'" in note


def test_a_property_the_panel_does_not_draw_names_the_ones_it_does():
    note = override_key_note("ui.acme_slider.value", project_controls(_project()))

    assert note is not None
    assert "'ui.acme_slider.value'" in note
    assert "'acme_slider'" in note
    for name in _EVERY_TYPE:
        assert name in note
    assert "url" not in note


def test_a_web_page_control_is_told_its_url_too():
    note = override_key_note("ui.acme_web.src", project_controls(_project()))

    assert note is not None and "url" in note


def test_a_url_on_a_control_that_is_not_a_web_page_is_named():
    note = override_key_note("ui.acme_button.url", project_controls(_project()))

    assert note is not None
    assert "'ui.acme_button.url'" in note


def test_a_key_with_no_property_is_named():
    note = override_key_note("ui.acme_button", project_controls(_project()))

    assert note is not None and "'ui.acme_button'" in note


@pytest.mark.parametrize("key", [
    "var.room_mode", "device.acme_widget.power", "plugin.acme.mode",
    "ui.*.value", "ui.acme_slider.*", "ui.$var.label",
])
def test_any_other_key_and_one_built_at_runtime_are_left_alone(key):
    assert override_key_note(key, project_controls(_project())) is None


def test_with_no_project_nothing_is_said():
    assert override_write_note("ui.vol_slider.value", None) is None
    assert override_notes(None)("ui.vol_slider.value") is None


# --- the doors ------------------------------------------------------------------


@pytest.fixture
def engine():
    engine = MagicMock()
    engine.state = StateStore()
    engine.project = _project()
    return engine


@pytest.fixture
def rest(engine, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openavc.api.rest import router, set_engine
    from openavc.core.event_bus import EventBus
    from openavc.core.macro_engine import MacroEngine

    engine.macros = MacroEngine(engine.state, EventBus(), MagicMock())
    engine.project_path = tmp_path / "project.avc"
    (tmp_path / "scripts").mkdir()
    app = FastAPI()
    app.include_router(router)
    set_engine(engine)
    yield TestClient(app, raise_server_exceptions=False)
    set_engine(None)


def test_rest_stores_the_write_and_answers_with_the_warning(rest, engine):
    reply = rest.put("/api/state/ui.acme_slider.value", json={"value": 40})

    assert reply.status_code == 200, reply.text
    assert engine.state.get("ui.acme_slider.value") == 40
    assert reply.json()["warning"] == override_write_note("ui.acme_slider.value", engine.project)


def test_rest_says_nothing_of_a_drawn_property(rest, engine):
    reply = rest.put("/api/state/ui.acme_slider.label", json={"value": "Volume"})

    assert reply.status_code == 200
    assert "warning" not in reply.json()


@pytest.mark.asyncio
async def test_the_websocket_acks_the_write_with_the_warning(engine):
    from openavc.api.ws import _handle_message
    from tests.test_websocket_protocol import FakeWS

    ws = FakeWS()
    with patch("openavc.api._engine._engine", engine):
        await _handle_message(
            ws, {"type": "state.set", "key": "ui.ghost.visible", "value": False}, "programmer",
        )

    assert engine.state.get("ui.ghost.visible") is False
    ack = ws.sent[-1]
    assert ack["type"] == "state.set.ack" and ack["success"] is True
    assert ack["warning"] == override_write_note("ui.ghost.visible", engine.project)


@pytest.mark.asyncio
async def test_the_websocket_ack_says_nothing_of_a_drawn_property(engine):
    from openavc.api.ws import _handle_message
    from tests.test_websocket_protocol import FakeWS

    ws = FakeWS()
    with patch("openavc.api._engine._engine", engine):
        await _handle_message(
            ws, {"type": "state.set", "key": "ui.acme_web.url", "value": "http://x"}, "programmer",
        )

    assert "warning" not in ws.sent[-1]


def _ai_tools(engine):
    from openavc.cloud.tools.macro_tools import MacroToolsMixin

    class _Tools(MacroToolsMixin):
        def __init__(self):
            self._agent = type("A", (), {"state": engine.state})()

        def _get_engine(self):
            return engine

    return _Tools()


@pytest.mark.asyncio
async def test_the_ai_s_result_carries_the_warning_so_it_can_correct_itself(engine):
    result = await _ai_tools(engine)._set_state_value({"key": "ui.acme_button.value", "value": 1})

    assert "error" not in result
    assert engine.state.get("ui.acme_button.value") == 1
    assert result["warning"] == override_write_note("ui.acme_button.value", engine.project)


@pytest.mark.asyncio
async def test_the_ai_s_result_says_nothing_of_a_drawn_property(engine):
    result = await _ai_tools(engine)._set_state_value({"key": "ui.lobby_banner.label", "value": "Hi"})

    assert result == {"key": "ui.lobby_banner.label", "value": "Hi"}


# --- the lints ------------------------------------------------------------------


def test_the_script_check_marks_the_line_with_the_same_sentence():
    source = textwrap.dedent("""\
        from openavc import state
        state.set("ui.acme_slider.value", 40)
        state.set("ui.acme_slider.label", "Volume")
        state.set("ui.ghost.visible", False)
    """)
    project = _project()
    issues = script_issues({"room": source}, project)["room"]

    assert [(i["kind"], i["line"], i["event"]) for i in issues] == [
        ("ui_key", 2, "ui.acme_slider.value"), ("ui_key", 4, "ui.ghost.visible"),
    ]
    assert issues[0]["message"] == override_write_note("ui.acme_slider.value", project)


def test_the_script_check_with_no_project_says_nothing():
    assert script_issues({"room": 'from openavc import state\nstate.set("ui.x.value", 1)\n'}) == {}


@pytest.mark.asyncio
async def test_the_ai_s_script_write_is_told_which_properties_the_panel_draws(tmp_path):
    from openavc.api import rest
    from openavc.cloud.ai_tool_handler import AIToolHandler
    from openavc.core.project_loader import ScriptConfig

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "room.py").write_text("x = 1\n", encoding="utf-8")
    engine = MagicMock()
    engine.project = _project()
    engine.project.scripts = [ScriptConfig(id="room", file="room.py")]
    engine.project_path = tmp_path / "project.avc"
    engine.scripts = None
    source = 'from openavc import state\nstate.set("ui.acme_slider.value", 40)\n'
    rest.set_engine(engine)
    try:
        handler = AIToolHandler(MagicMock(), MagicMock(), MagicMock())
        result = await handler._update_script_source({"script_id": "room", "source": source})
    finally:
        rest.set_engine(None)

    assert result["status"] == "saved"
    assert result["warnings"] == [override_write_note("ui.acme_slider.value", engine.project)]
    for prop in OVERRIDE_PROPERTIES:
        assert prop.name in result["warning_note"]
    assert "'web' control" in result["warning_note"]


def _step(key, value="on"):
    return {"action": "state.set", "key": key, "value": value}


def test_the_macro_lint_warns_with_the_same_sentence_and_nothing_refuses():
    project = _project()
    steps = [_step("ui.acme_slider.label"), _step("ui.acme_slider.value", 40)]
    issues = macro_issues(steps, [], override_note=override_notes(project))

    assert issues == [{
        "scope": "step", "index": 1, "path": "steps[1]",
        "message": override_write_note("ui.acme_slider.value", project),
        "action": "state.set", "warning": True,
    }]
    assert validate_macro(steps, [], project, override_note=override_notes(project)) is None


def test_the_macro_lint_finds_one_inside_a_branch():
    branch = {
        "action": "conditional",
        "condition": {"key": "var.room_mode", "operator": "eq", "value": "off"},
        "then_steps": [_step("ui.ghost.visible", False)],
    }
    issues = macro_issues([branch], [], override_note=override_notes(_project()))

    assert [(i["path"], i.get("warning")) for i in issues] == [("steps[0].then_steps[0]", True)]


def test_the_macro_editors_door_carries_the_warning(rest, engine):
    reply = rest.post("/api/macros/validate", json={"macros": [{
        "id": "room_on", "steps": [_step("ui.ghost.label", "Hi")], "triggers": [],
    }]})

    assert reply.status_code == 200, reply.text
    issues = reply.json()["macros"]["room_on"]["issues"]
    assert issues == [{
        "scope": "step", "index": 0, "path": "steps[0]",
        "message": override_write_note("ui.ghost.label", engine.project),
        "action": "state.set", "warning": True,
    }]


def test_the_script_editors_door_carries_the_warning(rest):
    source = 'from openavc import state\nstate.set("ui.acme_web.src", "x")\n'
    reply = rest.post("/api/scripts/validate", json={"scripts": [{"id": "room", "source": source}]})

    assert reply.status_code == 200, reply.text
    assert [(i["kind"], i["line"]) for i in reply.json()["scripts"]["room"]["issues"]] == [
        ("ui_key", 2),
    ]


# --- the examples ---------------------------------------------------------------

#: A ``ui.<id>.<property>`` key written as an example, not an event name.
_EXAMPLE_KEY = re.compile(r"\bui\.([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)\b")
_EVENT_WORDS = {"press", "release", "hold", "change", "submit", "page", "subpage", "toggle"}


@pytest.mark.parametrize("path", [
    "openavc/core/state_store.py", "docs/scripting-guide.md",
])
def test_every_example_key_names_a_property_the_panel_draws(path):
    drawn = {p.name for p in OVERRIDE_PROPERTIES}
    text = (_REPO / path).read_text(encoding="utf-8")
    examples = [
        (m.group(1), m.group(2)) for m in _EXAMPLE_KEY.finditer(text)
        if m.group(1) not in _EVENT_WORDS
    ]

    assert examples, path
    assert [e for e in examples if e[1] not in drawn] == []
