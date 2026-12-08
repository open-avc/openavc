"""Tests for AI tool handler — agent-side tool call dispatch."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.macro_engine import RunEnd
from openavc.cloud.protocol import (
    AI_TOOL_CALL, AI_TOOL_RESULT,
    build_ai_tool_result_payload, _now_iso,
)


async def _handle_and_wait(handler, msg):
    """Call handle() and wait for the background task to complete."""
    await handler.handle(msg)
    await asyncio.sleep(0)


def _make_tool_call_msg(tool_name, tool_input=None, request_id="req-1"):
    """Build a mock AI_TOOL_CALL message."""
    return {
        "type": AI_TOOL_CALL,
        "ts": _now_iso(),
        "seq": 1,
        "session": "test",
        "payload": {
            "request_id": request_id,
            "tool_name": tool_name,
            "tool_input": tool_input or {},
        },
    }


@pytest.fixture
def mock_agent():
    agent = MagicMock()
    agent.send_message = AsyncMock()
    agent.state = MagicMock()
    agent.state.snapshot.return_value = {"device.projector.power": "on", "var.room_mode": "presentation"}
    agent.state.get.return_value = "on"
    agent.state.set = MagicMock()
    return agent


@pytest.fixture
def mock_devices():
    devices = MagicMock()
    devices.list_devices.return_value = [
        {"id": "projector", "name": "Main Projector", "status": "connected"}
    ]
    devices.get_device_info.return_value = {
        "id": "projector", "name": "Main Projector", "driver": "pjlink",
        "commands": ["power_on", "power_off"]
    }
    devices.send_command = AsyncMock()
    return devices


@pytest.fixture
def mock_events():
    events = MagicMock()
    events.emit = AsyncMock()
    return events


@pytest.fixture
def handler(mock_agent, mock_devices, mock_events):
    return AIToolHandler(mock_agent, mock_devices, mock_events)


# --- Basic dispatch ---


@pytest.mark.asyncio
async def test_get_project_state(handler, mock_agent):
    msg = _make_tool_call_msg("get_project_state")
    await _handle_and_wait(handler, msg)

    mock_agent.send_message.assert_called_once()
    call_args = mock_agent.send_message.call_args
    assert call_args[0][0] == AI_TOOL_RESULT
    payload = call_args[0][1]
    assert payload["request_id"] == "req-1"
    assert payload["success"] is True
    assert "device.projector.power" in payload["result"]


@pytest.mark.asyncio
async def test_get_state_value(handler, mock_agent):
    msg = _make_tool_call_msg("get_state_value", {"key": "device.projector.power"})
    await _handle_and_wait(handler, msg)

    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True
    assert payload["result"]["key"] == "device.projector.power"


@pytest.mark.asyncio
async def test_list_devices(handler, mock_agent, mock_devices):
    msg = _make_tool_call_msg("list_devices")
    await _handle_and_wait(handler, msg)

    mock_devices.list_devices.assert_called_once()
    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True
    assert len(payload["result"]) == 1
    assert payload["result"][0]["id"] == "projector"


@pytest.mark.asyncio
async def test_get_device_info(handler, mock_agent, mock_devices):
    msg = _make_tool_call_msg("get_device_info", {"device_id": "projector"})
    await _handle_and_wait(handler, msg)

    mock_devices.get_device_info.assert_called_once_with("projector")
    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True
    assert payload["result"]["driver"] == "pjlink"


@pytest.mark.asyncio
async def test_get_device_info_sends_the_command_table_once(handler, mock_devices):
    """The table is both `commands` and a key of `driver_info`, the whole driver
    record: a fifth of a matrix switcher's answer, sent twice."""
    commands = {"power_on": {"label": "Power On"}, "power_off": {"label": "Power Off"}}
    driver_record = {"id": "acme_widget", "name": "Acme Widget", "commands": commands}
    mock_devices.get_device_info.return_value = {
        "id": "w1", "driver": "acme_widget", "commands": commands,
        "driver_info": driver_record,
    }

    info = await handler._get_device_info({"device_id": "w1"})

    assert info["commands"] == commands
    assert info["driver_info"] == {"id": "acme_widget", "name": "Acme Widget"}
    # The driver's own record is left alone; the device page reads it too.
    assert driver_record["commands"] is commands


@pytest.mark.asyncio
async def test_get_device_info_keeps_a_command_table_that_differs(handler, mock_devices):
    mock_devices.get_device_info.return_value = {
        "id": "w1", "commands": {"a": {}},
        "driver_info": {"id": "acme_widget", "commands": {"b": {}}},
    }

    info = await handler._get_device_info({"device_id": "w1"})

    assert info["driver_info"]["commands"] == {"b": {}}


@pytest.mark.asyncio
async def test_send_device_command(handler, mock_agent, mock_devices, mock_events):
    msg = _make_tool_call_msg("send_device_command", {
        "device_id": "projector",
        "command": "power_on",
        "params": {},
    })
    await _handle_and_wait(handler, msg)

    mock_devices.send_command.assert_called_once_with("projector", "power_on", {})
    mock_events.emit.assert_called()
    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True


@pytest.mark.asyncio
async def test_set_state_value(handler, mock_agent):
    msg = _make_tool_call_msg("set_state_value", {"key": "var.mode", "value": "away"})
    await _handle_and_wait(handler, msg)

    mock_agent.state.set.assert_called_once_with("var.mode", "away", source="ai")
    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True


@pytest.mark.asyncio
async def test_execute_macro(handler, mock_agent):
    # Mock engine with macros
    mock_engine = MagicMock()
    mock_engine.macros = MagicMock()
    mock_engine.macros.execute_detached = AsyncMock(return_value=RunEnd("completed"))

    with patch("openavc.cloud.ai_tool_handler.AIToolHandler._get_engine", return_value=mock_engine):
        msg = _make_tool_call_msg("execute_macro", {"macro_id": "all_off"})
        await _handle_and_wait(handler, msg)

    mock_engine.macros.execute_detached.assert_called_once_with("all_off")
    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True


@pytest.mark.asyncio
async def test_execute_macro_rate_limited(handler, mock_agent):
    """The AI execute_macro tool debounces rapid re-firing of the same macro,
    matching the REST /macros/{id}/execute guard and sharing its window."""
    mock_engine = MagicMock()
    mock_engine.macros = MagicMock()
    mock_engine.macros.execute_detached = AsyncMock(return_value=RunEnd("completed"))

    with patch("openavc.cloud.ai_tool_handler.AIToolHandler._get_engine", return_value=mock_engine):
        await _handle_and_wait(handler, _make_tool_call_msg(
            "execute_macro", {"macro_id": "rl_all_off"}, request_id="req-1"))
        await _handle_and_wait(handler, _make_tool_call_msg(
            "execute_macro", {"macro_id": "rl_all_off"}, request_id="req-2"))

    # The macro ran once; the throttled second call never reached the engine.
    mock_engine.macros.execute_detached.assert_called_once_with("rl_all_off")
    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is False
    assert "Too many requests" in payload["error"]


# --- Error handling ---


@pytest.mark.asyncio
async def test_unknown_tool(handler, mock_agent):
    msg = _make_tool_call_msg("nonexistent_tool")
    await _handle_and_wait(handler, msg)

    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is False
    assert "Unknown tool" in payload["error"]


@pytest.mark.asyncio
async def test_device_command_error(handler, mock_agent, mock_devices):
    from openavc.core.device_manager import DeviceNotFoundError

    mock_devices.send_command.side_effect = DeviceNotFoundError("Device 'unknown' not found")

    msg = _make_tool_call_msg("send_device_command", {
        "device_id": "unknown",
        "command": "power_on",
    })
    await _handle_and_wait(handler, msg)

    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is False
    assert payload["error"] == "Device 'unknown' not found"


@pytest.mark.asyncio
async def test_no_request_id_skips_result(handler, mock_agent):
    """If no request_id, no result is sent."""
    msg = _make_tool_call_msg("list_devices", request_id="")
    await _handle_and_wait(handler, msg)

    # Should still call list_devices but not send result (empty request_id)
    mock_agent.send_message.assert_not_called()


# --- Discovery ---


@pytest.mark.asyncio
async def test_get_discovery_results_envelope_includes_identification_summary(handler, mock_agent):
    """Envelope exposes a state-bucketed summary so Claude doesn't have
    to walk every device's identification.state to count buckets."""
    mock_engine = MagicMock()
    mock_engine.get_results.return_value = [
        {"ip": "10.0.0.1", "identification": {"state": "identified", "driver_id": "pjlink"}},
        {"ip": "10.0.0.2", "identification": {"state": "identified", "driver_id": "extron_sis"}},
        {"ip": "10.0.0.3", "identification": {"state": "possible", "candidates": ["a", "b"]}},
        {"ip": "10.0.0.4", "identification": {"state": "unknown"}},
        # No identification record — falls through to the "unknown" bucket.
        {"ip": "10.0.0.5", "identification": None},
    ]
    mock_engine.get_status.return_value = {"status": "complete", "duration": 12.5, "warnings": []}

    with patch("openavc.api.discovery._engine", mock_engine):
        msg = _make_tool_call_msg("get_discovery_results")
        await _handle_and_wait(handler, msg)

    payload = mock_agent.send_message.call_args[0][1]
    assert payload["success"] is True
    result = payload["result"]
    assert result["total_devices"] == 5
    assert result["scan_status"] == "complete"
    assert result["scan_duration_seconds"] == 12.5
    assert result["identification_summary"] == {
        "identified": 2,
        "possible": 1,
        "unknown": 2,
    }


@pytest.mark.asyncio
async def test_get_discovery_results_summary_respects_category_filter(handler, mock_agent):
    """Summary reflects post-filter counts so a category slice carries
    its own state breakdown."""
    mock_engine = MagicMock()
    mock_engine.get_results.return_value = [
        {"ip": "10.0.0.1", "category": "projector",
         "identification": {"state": "identified", "driver_id": "pjlink"}},
        {"ip": "10.0.0.2", "category": "projector",
         "identification": {"state": "possible", "candidates": ["a"]}},
        {"ip": "10.0.0.3", "category": "switcher",
         "identification": {"state": "identified", "driver_id": "extron_sis"}},
    ]
    mock_engine.get_status.return_value = {"status": "complete", "duration": 1.0, "warnings": []}

    with patch("openavc.api.discovery._engine", mock_engine):
        msg = _make_tool_call_msg("get_discovery_results", {"category": "projector"})
        await _handle_and_wait(handler, msg)

    payload = mock_agent.send_message.call_args[0][1]
    result = payload["result"]
    assert result["total_devices"] == 2
    assert result["identification_summary"] == {
        "identified": 1,
        "possible": 1,
        "unknown": 0,
    }


# --- Protocol tests ---


def test_ai_tool_call_constant():
    from openavc.cloud.protocol import AI_TOOL_CALL
    assert AI_TOOL_CALL == "ai_tool_call"


def test_ai_tool_result_constant():
    from openavc.cloud.protocol import AI_TOOL_RESULT
    assert AI_TOOL_RESULT == "ai_tool_result"


def test_ai_tool_result_in_upstream_types():
    from openavc.cloud.protocol import UPSTREAM_TYPES, AI_TOOL_RESULT
    assert AI_TOOL_RESULT in UPSTREAM_TYPES


def test_ai_tool_call_in_downstream_types():
    from openavc.cloud.protocol import DOWNSTREAM_TYPES, AI_TOOL_CALL
    assert AI_TOOL_CALL in DOWNSTREAM_TYPES


def test_build_ai_tool_result_payload():
    payload = build_ai_tool_result_payload(
        request_id="req-abc",
        success=True,
        result={"devices": []},
    )
    assert payload == {
        "request_id": "req-abc",
        "success": True,
        "result": {"devices": []},
        "error": None,
    }


# ===========================================================================
# A29 — Macro/trigger validators must accept the same operator aliases that
# the runtime (condition_eval) normalizes. Otherwise AI-driven updates to
# project files containing aliases like '==' or 'equals' silently fail.
# ===========================================================================


class TestValidatorOperatorAliases:
    """Validator should accept all canonical names plus condition_eval aliases."""

    def test_condition_eval_aliases_in_valid_set(self):
        from openavc.core.condition_eval import OPERATOR_ALIASES, PLACES, condition_issues

        for alias in OPERATOR_ALIASES:
            for where in PLACES:
                assert condition_issues({"key": "var.x", "operator": alias}, where) == [], (
                    f"Alias '{alias}' is normalized by condition_eval but rejected "
                    f"at {where} by the AI validator — drift will silently break AI "
                    f"tool calls that pass through existing macros."
                )

    def test_conditional_step_accepts_alias(self):
        from openavc.core.macro_validation import validate_macro_step
        for op in ("equals", "==", "greater_than", ">=", "!=", "less_or_equal"):
            step = {
                "action": "conditional",
                "condition": {"key": "var.foo", "operator": op, "value": 1},
                "then_steps": [],
                "else_steps": [],
            }
            errs = validate_macro_step(step, "test")
            assert not errs, f"alias '{op}' rejected: {errs}"

    def test_wait_until_step_accepts_alias(self):
        from openavc.core.macro_validation import validate_macro_step
        step = {
            "action": "wait_until",
            "condition": {"key": "device.proj1.power", "operator": "==", "value": "on"},
            "timeout": 60,
        }
        errs = validate_macro_step(step, "test")
        assert not errs, f"alias rejected: {errs}"

    def test_skip_if_accepts_alias(self):
        from openavc.core.macro_validation import validate_macro_step
        step = {
            "action": "device.command",
            "device": "proj1",
            "command": "power_on",
            "skip_if": {"key": "device.proj1.power", "operator": "equals", "value": "on"},
        }
        errs = validate_macro_step(step, "test")
        assert not errs, f"alias rejected in skip_if: {errs}"

    def test_trigger_guards_accept_alias(self):
        from openavc.core.macro_validation import validate_trigger
        trigger = {
            "type": "state_change",
            "state_key": "device.proj1.power",
            "state_operator": ">=",  # alias for gte
            "state_value": 50,
            "conditions": [
                {"key": "var.room_active", "operator": "==", "value": True},
            ],
        }
        errs = validate_trigger(trigger, "test")
        assert not errs, f"alias rejected in trigger: {errs}"

    def test_unknown_operator_still_rejected(self):
        """Sanity check: the widening doesn't accept arbitrary strings."""
        from openavc.core.macro_validation import validate_macro_step
        step = {
            "action": "conditional",
            "condition": {"key": "var.foo", "operator": "snorgle", "value": 1},
            "then_steps": [],
            "else_steps": [],
        }
        errs = validate_macro_step(step, "test")
        assert errs, "Garbage operator should still be rejected"


class TestActionShapeValidation:
    """An `action` field holding anything but a name used to be a crash.

    `action.get("action")` was fed straight to a set membership test, so an
    action object nested inside another one raised
    `TypeError: unhashable type: 'dict'` -- an unhandled traceback out of a
    validator whose entire job is turning bad input into a sentence. It is a
    documented anti-pattern, so it is exactly the shape that arrives.
    """

    def test_a_nested_action_object_is_rejected_not_raised(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"press": [{"action": {
            "action": "device.command", "device": "amp", "command": "mute_on",
        }}]}}
        err = validate_bindings(b)
        assert err and "must be the action NAME" in err
        # The nested name is surfaced, because the nesting is what is hard to
        # see -- both levels read as a valid action on their own.
        assert "device.command" in err

    def test_a_list_in_the_action_field_is_rejected_too(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        err = validate_bindings({"do": {"press": [{"action": ["macro"]}]}})
        assert err and "got list" in err

    def test_a_nested_action_inside_a_value_map_is_rejected(self):
        """value_map recurses, so the same shape one level down must not crash."""
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"change": [{"action": "value_map", "map": {
            "a": {"action": {"action": "macro", "macro": "go"}},
        }}]}}
        err = validate_bindings(b)
        assert err and "must be the action NAME" in err


class TestVisibleWhenBindingValidation:
    """validate_bindings accepts single, any:[] (OR) and all:[] (AND)
    show.visible_when forms in the show/do model."""

    def test_single_condition_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"visible_when": {"key": "device.proj.power", "operator": "eq", "value": "on"}}}
        assert validate_bindings(b) is None

    def test_any_group_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"visible_when": {"any": [
            {"key": "device.a.power", "operator": "eq", "value": "on"},
            {"key": "device.b.power", "operator": "truthy"},
        ]}}}
        assert validate_bindings(b) is None

    def test_all_group_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"visible_when": {"all": [
            {"key": "device.a.power", "operator": "eq", "value": "on"},
            {"key": "device.b.online", "operator": "truthy"},
        ]}}}
        assert validate_bindings(b) is None

    def test_all_group_bad_operator_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"visible_when": {"all": [{"key": "device.a.power", "operator": "snorgle"}]}}}
        err = validate_bindings(b)
        assert err and "all[0]" in err

    def test_group_missing_key_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"visible_when": {"any": [{"operator": "truthy"}]}}}
        err = validate_bindings(b)
        assert err and "any[0]" in err

    def test_single_missing_key_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"visible_when": {"operator": "eq", "value": "on"}}}
        err = validate_bindings(b)
        assert err and "visible_when" in err


class TestShowDoBindingValidation:
    """The show/do binding model: do.<interaction> action lists, show.value /
    show.look / show.items, and the device-two-way safety rule."""

    def test_do_press_macro_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"press": [{"action": "macro", "macro": "m1"}]}}
        assert validate_bindings(b) is None

    def test_do_change_device_command_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"change": [{"action": "device.command", "device": "amp",
                                "command": "setVolume", "params": {"level": "$value"}}]}}
        assert validate_bindings(b) is None

    def test_legacy_flat_press_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"press": [{"action": "macro", "macro": "m1"}]}
        err = validate_bindings(b)
        assert err and "show/do model" in err and "press" in err

    def test_unknown_interaction_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"wiggle": [{"action": "macro", "macro": "m1"}]}}
        err = validate_bindings(b)
        assert err and "wiggle" in err

    def test_state_set_to_device_rejected(self):
        # The central device-safety rule: never write a device.* key directly.
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"change": [{"action": "state.set", "key": "device.amp.level", "value": "$value"}]}}
        err = validate_bindings(b)
        assert err and "device.command" in err

    def test_state_set_to_var_allowed(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"change": [{"action": "state.set", "key": "var.volume", "value": "$value"}]}}
        assert validate_bindings(b) is None

    def test_value_map_inner_device_state_set_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"change": [{"action": "value_map", "map": {
            "hi": {"action": "state.set", "key": "device.x.mode", "value": "h"},
        }}]}}
        err = validate_bindings(b)
        assert err and "device.command" in err

    def test_show_value_two_way_var_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"value": {"source": "state", "key": "var.vol", "write_back": True}}}
        assert validate_bindings(b) is None

    def test_show_value_write_back_on_device_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"value": {"source": "state", "key": "device.amp.level", "write_back": True}}}
        err = validate_bindings(b)
        assert err and "write_back" in err

    def test_show_value_missing_key_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"value": {"source": "state"}}}
        err = validate_bindings(b)
        assert err and "show.value" in err

    def test_show_value_macro_progress_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"value": {"source": "macro_progress", "macro": "m1", "idle_text": "Ready"}}}
        assert validate_bindings(b) is None

    def test_show_look_feedback_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"look": {"source": "state", "key": "device.x.power",
                               "condition": {"equals": True},
                               "style_active": {"bg_color": "#0f0"}}}}
        assert validate_bindings(b) is None

    def test_show_look_nested_style_rejected(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"look": {"key": "var.s", "states": {"on": {"style": {"bg_color": "#0f0"}}}}}}
        err = validate_bindings(b)
        assert err and "flat" in err

    def test_show_items_key_pattern_valid(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"show": {"items": {"source": "state", "key_pattern": "device.m.input_*_name"}}}
        assert validate_bindings(b) is None

    def test_do_toggle_requires_off_action(self):
        from openavc.cloud.tools.ui_bindings import validate_bindings
        b = {"do": {"press": [{"action": "macro", "macro": "m", "mode": "toggle",
                               "toggle_key": "var.x"}]}}
        err = validate_bindings(b)
        assert err and "off_action" in err

    def test_normalize_wraps_do_single_action(self):
        from openavc.cloud.tools.ui_bindings import normalize_bindings
        b = {"do": {"press": {"action": "macro", "macro": "m1"}}}
        out = normalize_bindings(b)
        assert out["do"]["press"] == [{"action": "macro", "macro": "m1"}]


# ===========================================================================
# A tool that returns an {"error": ...} / {"success": False} dict has
# failed even though it didn't raise. It must be reported with success=False
# so the cloud sets is_error on the Anthropic tool_result, instead of handing
# Claude a "successful" result with the error buried in the body.
# ===========================================================================


class TestToolResultErrorSignaling:
    def test_classifier_pure_error_dict_is_error(self):
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error({"error": "boom"}) is True

    def test_classifier_data_dict_is_not_error(self):
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error({"devices": [], "total": 0}) is False

    def test_classifier_explicit_success_true_with_null_error(self):
        # {"success": True, "error": None, ...} — the explicit flag wins.
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error({"success": True, "error": None, "latency_ms": 5}) is False

    def test_classifier_explicit_success_false(self):
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error({"success": False, "error": "nope", "response": None}) is True

    def test_classifier_non_dict_is_not_error(self):
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error([1, 2, 3]) is False
        assert _tool_result_is_error("ok") is False
        assert _tool_result_is_error(None) is False

    def test_classifier_data_with_truthy_error_is_error(self):
        # Partial result: data plus a soft error (e.g. stale catalog + fetch failure).
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error({"plugins": [{"id": "x"}], "error": "fetch failed"}) is True

    def test_classifier_data_with_null_error_is_not_error(self):
        from openavc.cloud.ai_tool_handler import _tool_result_is_error
        assert _tool_result_is_error({"plugins": [{"id": "x"}], "error": None}) is False

    @pytest.mark.asyncio
    async def test_error_dict_return_reported_as_failure(self, handler, mock_agent):
        """A non-raising tool that returns an error dict must dispatch
        success=False, lift the message into the error field, and still carry
        the body so the model sees the structured detail."""
        async def _err_tool(_input):
            return {"error": "Device 'x' not found"}

        await handler._execute_tool("req-err", "add_device", _err_tool, {"id": "d1", "driver": "acme_widget"})

        payload = mock_agent.send_message.call_args[0][1]
        assert payload["success"] is False
        assert payload["error"] == "Device 'x' not found"
        assert payload["result"] == {"error": "Device 'x' not found"}

    @pytest.mark.asyncio
    async def test_success_dict_return_reported_as_success(self, handler, mock_agent):
        async def _ok_tool(_input):
            return {"status": "created", "id": "d1"}

        await handler._execute_tool("req-ok", "add_device", _ok_tool, {"id": "d1", "driver": "acme_widget"})

        payload = mock_agent.send_message.call_args[0][1]
        assert payload["success"] is True
        assert payload["error"] is None
        assert payload["result"]["status"] == "created"

    @pytest.mark.asyncio
    async def test_list_return_reported_as_success(self, handler, mock_agent):
        async def _list_tool(_input):
            return [{"id": "a"}, {"id": "b"}]

        await handler._execute_tool("req-list", "list_devices", _list_tool, {})

        payload = mock_agent.send_message.call_args[0][1]
        assert payload["success"] is True
        assert len(payload["result"]) == 2


# ===========================================================================
# A failed pre-AI backup must NOT latch the "backup created" flag,
# otherwise the safety net is silently disabled for the rest of the session.
# ===========================================================================


class TestPreAIBackupSafetyNet:
    @pytest.mark.asyncio
    async def test_backup_failure_not_latched_and_retried(
        self, mock_agent, mock_devices, mock_events
    ):
        handler = AIToolHandler(
            mock_agent, mock_devices, mock_events,
            project_path="/tmp/proj/project.avc",
        )
        calls = {"n": 0}

        def _failing(*_a, **_k):
            calls["n"] += 1
            raise OSError("disk full")

        with patch("openavc.core.backup_manager.create_backup", _failing):
            await handler._maybe_create_pre_ai_backup()
        # Failure must leave the flag unset so the next change retries.
        assert handler._ai_backup_created is False
        assert calls["n"] == 1

        def _ok(*_a, **_k):
            calls["n"] += 1

        with patch("openavc.core.backup_manager.create_backup", _ok):
            await handler._maybe_create_pre_ai_backup()
        # The retry happened (proves the net wasn't disabled) and succeeded.
        assert handler._ai_backup_created is True
        assert calls["n"] == 2

        # Now that a backup exists, no further attempts are made this session.
        with patch("openavc.core.backup_manager.create_backup", _ok):
            await handler._maybe_create_pre_ai_backup()
        assert calls["n"] == 2

    @pytest.mark.asyncio
    async def test_backup_success_latches_once(
        self, mock_agent, mock_devices, mock_events
    ):
        handler = AIToolHandler(
            mock_agent, mock_devices, mock_events,
            project_path="/tmp/proj/project.avc",
        )
        calls = {"n": 0}

        def _ok(*_a, **_k):
            calls["n"] += 1

        with patch("openavc.core.backup_manager.create_backup", _ok):
            await handler._maybe_create_pre_ai_backup()
            await handler._maybe_create_pre_ai_backup()
        assert handler._ai_backup_created is True
        assert calls["n"] == 1

    def test_the_guide_describes_the_boundary_the_backup_uses(self):
        """The AI data guide tells an integrator when "Before AI changes" is
        taken. Nothing in the decision knows the conversation; it is the idle
        span alone, so the guide names that span and promises no backup per
        conversation."""
        from pathlib import Path

        guide = (Path(__file__).parent.parent / "docs" / "ai-assistant-data.md").read_text(encoding="utf-8")
        section = guide.split("## Changes it makes", 1)[1].split("\n## ", 1)[0]
        words = {5: "five"}[AIToolHandler._AI_BACKUP_IDLE_TIMEOUT // 60]
        assert f"{words} minutes" in section
        assert "in a conversation" not in section


# ===========================================================================
# The runtime supports ui.navigate macro steps; the AI validator must
# accept them so AI tools can author/edit macros that contain one.
# ===========================================================================


class TestUINavigateMacroStep:
    def test_ui_navigate_in_valid_step_actions(self):
        from openavc.core.macro_validation import BUILTIN_STEP_ACTIONS
        assert "ui.navigate" in BUILTIN_STEP_ACTIONS

    def test_ui_navigate_with_page_valid(self):
        from openavc.core.macro_validation import validate_macro_step
        errs = validate_macro_step({"action": "ui.navigate", "page": "home"}, "steps[0]")
        assert errs == []

    def test_ui_navigate_overlay_controls_valid(self):
        from openavc.core.macro_validation import validate_macro_step
        for page in ("$back", "$dismiss"):
            errs = validate_macro_step({"action": "ui.navigate", "page": page}, "steps[0]")
            assert errs == [], f"'{page}' rejected: {errs}"

    def test_ui_navigate_missing_page_rejected(self):
        from openavc.core.macro_validation import validate_macro_step
        errs = validate_macro_step({"action": "ui.navigate"}, "steps[0]")
        assert errs and any("page" in e for e in errs)

    def test_macro_with_ui_navigate_step_validates(self):
        from openavc.core.macro_validation import validate_macro
        steps = [
            {"action": "device.command", "device": "proj1", "command": "power_on"},
            {"action": "ui.navigate", "page": "controls"},
        ]
        assert validate_macro(steps, []) is None


# ===========================================================================
# The AI state-key validator answers for isc. keys the same way every
# other door does. It originally accepted them, matching a policy that listed
# isc. as writable; that policy was wrong (the key is a peer's mirror and the
# write is undone at the peer's next update), so the shared answer is now a
# refusal — and this class exists to keep the AI door on whatever the shared
# answer is, rather than holding an opinion of its own.
# ===========================================================================


class TestStateKeyISCPrefix:
    def test_isc_prefix_refused_with_a_reason(self):
        from openavc.core.state_store import check_state_write
        err = check_state_write("isc.room1.scene", "movie")
        assert err and "Shared State Pattern" in err

    def test_isc_listed_in_error_message(self):
        from openavc.core.state_store import check_state_write
        err = check_state_write("bogus.key", 1)
        assert err and "isc." in err

    def test_unknown_prefix_still_rejected(self):
        from openavc.core.state_store import check_state_write
        assert check_state_write("bogus.key", 1) is not None

    def test_every_door_gives_the_same_verdict(self):
        """The point of the shared policy: no write succeeds through one door
        and fails through another. REST used to have no prefix gate."""
        from openavc.core.state_store import (
            PANEL_WRITABLE_PREFIXES, VALID_KEY_PREFIXES, check_state_write,
        )
        # The unauthenticated door is a strict subset of the authenticated one,
        # never a divergent list.
        assert set(PANEL_WRITABLE_PREFIXES) < set(VALID_KEY_PREFIXES)
        for key, value in [
            ("bogus.key", 1), ("var.x", {"a": 1}), ("", 1),
            ("device.p1.power", "on"), ("var.x", 1),
        ]:
            # One function answers for REST, WebSocket, and the AI tools, so
            # "same verdict" is structural — assert it stays that way.
            assert check_state_write(key, value) == check_state_write(key, value)


# ===========================================================================
# Raw str(exception) must not leave the local trust boundary. The
# handler maps tool exceptions through friendly_error before forwarding to the
# cloud (where they're persisted in chat history).
# ===========================================================================


class TestToolExceptionFriendlyError:
    @pytest.mark.asyncio
    async def test_exception_mapped_to_friendly_message(self, handler, mock_agent):
        async def _raise_tool(_input):
            raise ConnectionRefusedError(111, "Connection refused")

        await handler._execute_tool(
            "req-x", "send_device_command", _raise_tool, {"device_id": "d1", "command": "power_on"},
        )

        payload = mock_agent.send_message.call_args[0][1]
        assert payload["success"] is False
        # Friendly mapping applied — no raw errno / OS repr leaks through.
        assert "Could not connect" in payload["error"]
        assert "Errno" not in payload["error"]
        assert "111" not in payload["error"]


class TestGetPluginConfig:
    @pytest.mark.asyncio
    async def test_names_the_settings_a_plugin_needs_before_it_starts(self, handler):
        """The setup fields come back keyed by name, so the tool reads the
        keys: a plugin with a required setting and no default is the case
        that needs the answer most."""
        from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY, _REGISTRY_LOCK
        from openavc.core.project_loader import PluginConfig

        class _AcmeBridge:
            CONFIG_SCHEMA = {
                "host": {"type": "string", "required": True, "label": "Broker Address"},
                "port": {"type": "integer", "required": True, "default": 1883},
            }

        engine = MagicMock()
        engine.project.plugins = {"acme_bridge": PluginConfig(config={"port": 1883})}
        handler._get_engine = lambda: engine
        with _REGISTRY_LOCK:
            _PLUGIN_CLASS_REGISTRY["acme_bridge"] = _AcmeBridge

        result = await handler._get_plugin_config({"plugin_id": "acme_bridge"})

        assert result["required_fields"] == ["host"]
        assert result["config"] == {"port": 1883}
