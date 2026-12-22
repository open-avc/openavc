"""``ui.failed.<element_id>``: a control was used and it did not work.

THE rule is ``core/failed_press.py``. Each way a use can fail is held here
through its own door: a press's own action, a step of the macro it started
(nested in another macro too), a matrix preset's or a custom control's macro,
and a command a custom control asks for. One use tells once, and a macro that
answers the event moves the panel that was used and sets nothing off itself.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from openavc.api import ws as ws_door
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project


class _Panel:
    """A panel's WebSocket: keeps what it is sent."""

    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def send_json(self, frame: dict) -> None:
        self.sent.append(frame)


def _button(element_id: str, *actions: dict) -> dict:
    return {"id": element_id, "type": "button", "label": element_id, "bindings": {"do": {"press": list(actions)}}}


FAILING = {"action": "device.command", "device": "amp", "command": "mute"}

PROJECT = {
    "openavc_version": "0.19.0",
    "project": {"id": "p", "name": "P"},
    "macros": [
        {"id": "inner", "name": "Inner", "steps": [FAILING, FAILING]},
        {"id": "outer", "name": "Outer", "steps": [{"action": "macro", "macro": "inner"}, FAILING]},
        {"id": "answer", "name": "Answer", "steps": [
            FAILING, {"action": "ui.navigate", "page": "sorry", "panels": "pressed"},
        ], "triggers": [{"id": "t", "type": "event", "event_pattern": "ui.failed.*", "overlap": "allow"}]},
    ],
    "ui": {"pages": [
        {"id": "main", "name": "Main", "elements": [
            _button("direct", FAILING, FAILING),
            _button("by_macro", {"action": "macro", "macro": "outer"}),
            _button("no_macro", {"action": "macro", "macro": "gone"}),
            _button("fine", {"action": "state.set", "key": "var.x", "value": 1}),
        ]},
        {"id": "sorry", "name": "Sorry", "page_type": "overlay", "elements": []},
    ]},
}


@pytest.fixture
async def rig(tmp_path, monkeypatch):
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(PROJECT), encoding="utf-8")
    engine = Engine(path)
    engine.project = load_project(path)
    engine.macros.load_macros([m.model_dump() for m in engine.project.macros])
    heard: list[dict] = []
    moved: list = []

    async def hear(event: str, payload: dict) -> None:
        heard.append({"event": event, **payload})

    async def move(message, choice, origin):
        moved.append((message["page_id"], choice.target, origin))
        return 1

    engine.events.on("ui.failed.*", hear)
    engine.macros._move_panels = move
    monkeypatch.setattr(ws_door, "get_engine_optional", lambda: engine)
    return engine, heard, moved


async def _settled(engine) -> None:
    for _ in range(200):
        await asyncio.sleep(0.005)
        if not any(engine.macros.is_macro_running(m) for m in ("inner", "outer", "answer")):
            return
    raise AssertionError("a macro never ended")


@pytest.mark.asyncio
@pytest.mark.parametrize("element_id, device", [("direct", "amp"), ("by_macro", "amp"), ("no_macro", None)])
async def test_a_use_that_fails_is_told_once_with_the_sentence_the_panel_shows(rig, element_id, device):
    engine, heard, _ = rig
    panel = _Panel()
    await ws_door._ui_event(panel, "ui.press", engine, "press", element_id)
    await _settled(engine)
    assert [(h["event"], h["element_id"], h["interaction"], h["device"]) for h in heard] == [
        (f"ui.failed.{element_id}", element_id, "press", device),
    ]
    assert isinstance(heard[0]["message"], str) and heard[0]["message"]
    shown = [f.get("message") or f.get("error") for f in panel.sent if f.get("type") == "error"]
    if shown:
        assert heard[0]["message"] in shown


@pytest.mark.asyncio
async def test_a_use_that_works_tells_nothing(rig):
    engine, heard, _ = rig
    await ws_door._ui_event(_Panel(), "ui.press", engine, "press", "fine")
    await _settled(engine)
    assert heard == []


@pytest.mark.asyncio
@pytest.mark.parametrize("macro_id", ["outer", "gone"])
async def test_a_control_that_runs_a_macro_itself_is_told_of_too(rig, macro_id):
    engine, heard, _ = rig
    await ws_door._handle_message(
        _Panel(), {"type": "macro.execute", "macro_id": macro_id, "element_id": "presets"}, "panel",
    )
    await _settled(engine)
    assert [(h["element_id"], h["interaction"]) for h in heard] == [("presets", "macro")]


@pytest.mark.asyncio
async def test_a_custom_controls_command_is_told_of_too(rig):
    engine, heard, _ = rig
    frame = {"type": "command", "device_id": "amp", "command": "mute", "element_id": "remote"}
    await ws_door._handle_message(_Panel(), frame, "panel")
    assert [(h["element_id"], h["interaction"], h["device"]) for h in heard] == [("remote", "command", "amp")]
    heard.clear()
    await ws_door._handle_message(_Panel(), frame, "programmer")
    assert heard == [], "the Programmer's own command is no control's"


@pytest.mark.asyncio
async def test_a_macro_that_answers_moves_the_panel_that_was_used_and_sets_nothing_off(rig):
    engine, heard, moved = rig
    panel = _Panel()

    async def answer(event: str, payload: dict) -> None:
        await engine.macros.execute("answer")

    engine.events.on("ui.failed.*", answer)
    await ws_door._ui_event(panel, "ui.press", engine, "press", "direct")
    await _settled(engine)
    assert len(heard) == 1, "the answer's own failed step is not told"
    assert [(page, target) for page, target, _ in moved] == [("sorry", "pressed")]
    assert moved[0][2].connection is panel


@pytest.mark.asyncio
async def test_a_macro_nobody_pressed_for_tells_nothing(rig):
    engine, heard, moved = rig
    await engine.macros.execute("outer")
    await engine.macros.execute("answer")
    assert heard == []
    assert moved == [] or moved[0][2] is None
