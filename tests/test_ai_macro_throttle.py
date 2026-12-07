"""The AI assistant's macro doors take a macro's own Overlap and Cooldown.

A macro's ``overlap`` and ``cooldown_seconds`` throttle every start of it,
whatever fires it. The assistant's ``add_macro`` and ``update_macro`` write
them as the macro editor does: a word the macro model declares and a number of
seconds at or above its floor, and a value outside them is refused in the
words a trigger's own overlap and cooldown are refused with.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.cloud import tool_declarations as decl
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.cloud.protocol import AI_TOOL_CALL, _now_iso
from openavc.cloud.tools.input_shapes import input_problem
from openavc.core.macro_validation import validate_macro
from openavc.core.project_changes import ApplyOutcome
from openavc.core.throttle_rule import macro_settings_refusal
from openavc.core.project_loader import (
    SECONDS_MIN,
    MacroConfig,
    ProjectConfig,
    ProjectMeta,
    choice_rule,
)

DOORS = ("add_macro", "update_macro")


def _tool_call(tool_name: str, tool_input: dict) -> dict:
    return {
        "type": AI_TOOL_CALL, "ts": _now_iso(), "seq": 1, "session": "test",
        "payload": {"request_id": "req-1", "tool_name": tool_name, "tool_input": tool_input},
    }


async def _drain() -> None:
    for _ in range(10):
        await asyncio.sleep(0)  # noqa: ASYNC110 — bounded drain, not a busy-wait
        others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
        if not others:
            return
        await asyncio.wait(others, timeout=2.0)


@pytest.fixture
def engine():
    engine = MagicMock()
    engine.project = ProjectConfig(
        project=ProjectMeta(id="room", name="Room"),
        macros=[{"id": "existing", "name": "Existing", "overlap": "queue", "cooldown_seconds": 10}],
    )
    engine._project_revision = 0

    async def _apply_edit(mutate):
        new_project = engine.project.model_copy(deep=True)
        mutate(new_project)
        engine.project = new_project
        engine._project_revision += 1
        return ApplyOutcome(str(engine._project_revision))

    engine.apply_project_edit = AsyncMock(side_effect=_apply_edit)
    return engine


async def _ask(engine, tool_name: str, tool_input: dict) -> dict:
    agent = MagicMock()
    agent.send_message = AsyncMock()
    events = MagicMock()
    events.emit = AsyncMock()
    handler = AIToolHandler(agent, MagicMock(), events)
    with patch.object(handler, "_get_engine", return_value=engine), \
            patch("openavc.core.project_loader.save_project"):
        await handler.handle(_tool_call(tool_name, tool_input))
        await _drain()
    return agent.send_message.call_args[0][1]


def _macro(engine, macro_id: str) -> MacroConfig:
    return next(m for m in engine.project.macros if m.id == macro_id)


# --- Written through the doors ---


@pytest.mark.asyncio
async def test_a_new_macro_takes_its_overlap_and_cooldown(engine):
    payload = await _ask(engine, "add_macro", {
        "id": "warm_up", "name": "Warm up", "overlap": "skip", "cooldown_seconds": 30,
    })
    assert payload["success"] is True, payload
    macro = _macro(engine, "warm_up")
    assert (macro.overlap, macro.cooldown_seconds) == ("skip", 30)


@pytest.mark.asyncio
async def test_a_new_macro_left_without_them_has_the_models(engine):
    payload = await _ask(engine, "add_macro", {"id": "warm_up", "name": "Warm up"})
    assert payload["success"] is True, payload
    macro = _macro(engine, "warm_up")
    assert macro.overlap == MacroConfig.model_fields["overlap"].default
    assert macro.cooldown_seconds == MacroConfig.model_fields["cooldown_seconds"].default


@pytest.mark.asyncio
async def test_a_changed_overlap_leaves_the_cooldown(engine):
    payload = await _ask(engine, "update_macro", {"macro_id": "existing", "overlap": "skip"})
    assert payload["success"] is True, payload
    macro = _macro(engine, "existing")
    assert (macro.overlap, macro.cooldown_seconds) == ("skip", 10)


@pytest.mark.asyncio
async def test_a_changed_cooldown_leaves_the_overlap(engine):
    payload = await _ask(engine, "update_macro", {"macro_id": "existing", "cooldown_seconds": 0})
    assert payload["success"] is True, payload
    macro = _macro(engine, "existing")
    assert (macro.overlap, macro.cooldown_seconds) == ("queue", 0)


# --- Refused in a trigger's words ---


@pytest.mark.asyncio
@pytest.mark.parametrize("cooldown", [-5, -0.5])
async def test_a_new_macro_with_a_cooldown_below_the_floor_is_refused(engine, cooldown):
    payload = await _ask(engine, "add_macro", {
        "id": "warm_up", "name": "Warm up", "cooldown_seconds": cooldown,
    })
    assert payload["success"] is False
    assert f"'cooldown_seconds' must be a number of seconds, {SECONDS_MIN} or more" in str(payload)
    assert [m.id for m in engine.project.macros] == ["existing"]


@pytest.mark.asyncio
async def test_a_changed_macro_with_an_overlap_it_does_not_know_is_refused(engine):
    payload = await _ask(engine, "update_macro", {"macro_id": "existing", "overlap": "sometimes"})
    assert payload["success"] is False
    words = ", ".join(choice_rule(MacroConfig, "overlap").words)
    assert f"overlap 'sometimes' is not valid. Use: {words}" in str(payload)
    assert _macro(engine, "existing").overlap == "queue"


@pytest.mark.asyncio
async def test_a_changed_macro_with_a_cooldown_below_the_floor_is_refused(engine):
    payload = await _ask(engine, "update_macro", {"macro_id": "existing", "cooldown_seconds": -1})
    assert payload["success"] is False
    assert "'cooldown_seconds' must be a number of seconds" in str(payload)
    assert _macro(engine, "existing").cooldown_seconds == 10


def test_the_refusal_names_each_setting_it_refuses():
    refusal = macro_settings_refusal({"overlap": "twice", "cooldown_seconds": -1})
    assert refusal == (
        "Macro validation failed: "
        "overlap 'twice' is not valid. Use: skip, queue, allow; "
        "'cooldown_seconds' must be a number of seconds, 0 or more"
    )
    assert macro_settings_refusal({"overlap": "queue", "cooldown_seconds": 2.5}) is None
    assert macro_settings_refusal({"name": "Anything else"}) is None


def test_a_trigger_is_refused_in_the_same_words():
    refusal = validate_macro([], [{"id": "t", "type": "startup", "overlap": "twice", "cooldown_seconds": -1}])
    assert refusal == (
        "Macro validation failed: "
        "triggers[0]: overlap 'twice' is not valid. Use: skip, queue, allow; "
        "triggers[0]: 'cooldown_seconds' must be a number of seconds, 0 or more"
    )


@pytest.mark.parametrize("door", DOORS)
def test_a_cooldown_that_is_not_a_number_is_refused_before_the_door(door):
    ids = {"add_macro": {"id": "m"}, "update_macro": {"macro_id": "m"}}[door]
    assert input_problem(door, {**ids, "cooldown_seconds": "30"}) is not None
    assert input_problem(door, {**ids, "cooldown_seconds": True}) is not None


# --- Declared as the model declares them ---


@pytest.mark.parametrize("door", DOORS)
def test_each_door_declares_the_models_words_and_floor(door):
    inputs = decl.TOOLS[door].inputs
    assert inputs["overlap"]["enum"] == list(choice_rule(MacroConfig, "overlap").words)
    assert inputs["cooldown_seconds"]["type"] == "number"
    assert inputs["cooldown_seconds"]["minimum"] == SECONDS_MIN


def test_a_new_macro_declares_the_models_defaults():
    inputs = decl.TOOLS["add_macro"].inputs
    for name in ("overlap", "cooldown_seconds"):
        assert inputs[name]["default"] == MacroConfig.model_fields[name].default, name


def test_a_changed_macro_declares_no_default():
    """An input update_macro is not sent leaves the macro's own value."""
    inputs = decl.TOOLS["update_macro"].inputs
    assert "default" not in inputs["overlap"]
    assert "default" not in inputs["cooldown_seconds"]
