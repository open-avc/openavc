"""Pins for what the AI tool handler's checks and dispatch answer today.

Each test records one observable: the exact sentence a binding, an action or
a variable is refused with (the sentence goes back to the cloud and into the
chat), the order the problems are joined in, what is only logged, which tools
exist and which of them run without the project lock, and what a tool that
raised is answered with. They pin present behaviour, so a restructure that
changes any of it fails here.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.cloud.ai_tool_handler import TOOL_FAILED, AIToolHandler, describe_tool_failure
from openavc.cloud.tool_declarations import TOOLS
from openavc.cloud.tools.macro_tools import _validate_variable
from openavc.cloud.tools.ui_bindings import normalize_bindings, validate_bindings
from openavc.core import condition_eval
from openavc.core.ui_events import DISPATCHED_ACTIONS
from openavc.ui import page_structure

FAILED = "Binding validation failed: "
INTERACTIONS = (
    "audio_mute_route, audio_route, brightness, change, hold, mute_route, press, release, "
    "route, select, submit"
)
OPS = "eq, ne, gt, lt, gte, lte, truthy, falsy"


def _refusal(*problems: str) -> str:
    return FAILED + "; ".join(problems)


def _validate_action(action: dict, path: str) -> str | None:
    """One action's first problem, as the sentence the door puts in its refusal."""
    issue = page_structure.action_issue(action, path)
    return None if issue is None else issue.message


# ===== a single action =====


class TestValidateAction:
    @pytest.mark.parametrize("action", [{}, {"action": ""}, {"action": None}])
    def test_no_action_name(self, action):
        assert _validate_action(action, "p") == "p: missing 'action' field"

    def test_an_action_nested_in_the_action_field_is_named(self):
        err = _validate_action({"action": {"action": "macro", "macro": "go"}}, "p")
        assert err == (
            "p: 'action' must be the action NAME, got dict. You nested a 'macro' "
            "action inside it. Write the fields flat on this object -- "
            "{\"action\": \"device.command\", \"device\": ..., \"command\": ...} "
            "-- not an action wrapped in another action."
        )

    @pytest.mark.parametrize("value, kind", [
        ({"macro": "go"}, "dict"), ({"action": 5}, "dict"), (["macro"], "list"), (7, "int"),
    ])
    def test_a_non_name_without_a_nested_name(self, value, kind):
        err = _validate_action({"action": value}, "p")
        assert err == (
            f"p: 'action' must be the action NAME, got {kind}. Write the fields "
            "flat on this object -- {\"action\": \"device.command\", \"device\": "
            "..., \"command\": ...} -- not an action wrapped in another action."
        )

    def test_an_unknown_action_lists_the_dispatched_ones(self):
        err = _validate_action({"action": "delay"}, "p")
        assert err == (
            "p: action type 'delay' is not valid. Use: "
            + ", ".join(sorted(DISPATCHED_ACTIONS))
        )

    @pytest.mark.parametrize("action, field", [
        ({"action": "macro"}, "macro"),
        ({"action": "macro", "macro": None}, "macro"),
        ({"action": "macro", "macro": ""}, "macro"),
        ({"action": "device.command"}, "device"),
        ({"action": "device.command", "device": "amp"}, "command"),
        ({"action": "device.command", "command": "on"}, "device"),
        ({"action": "state.set"}, "key"),
        ({"action": "ui.navigate", "page": ""}, "page"),
        ({"action": "script.call"}, "function"),
        ({"action": "event.emit", "event": None}, "event"),
        ({"action": "value_map"}, "map"),
    ])
    def test_the_first_blank_required_field_is_named(self, action, field):
        err = _validate_action(action, "p")
        assert err == f"p: {action['action']} action requires '{field}'; without it the action does nothing"

    @pytest.mark.parametrize("value", [0, False, [], "x"])
    def test_a_falsy_value_that_is_not_blank_is_present(self, value):
        assert _validate_action({"action": "ui.navigate", "page": value}, "p") is None

    def test_state_set_on_a_device_key_is_refused(self):
        err = _validate_action({"action": "state.set", "key": "device.amp.mute"}, "p")
        assert err == (
            "p: state.set cannot target a device key ('device.amp.mute'). Device "
            "state is read-only: drive the device with a device.command action "
            "using $value instead."
        )

    @pytest.mark.parametrize("key", ["var.mode", 5, ["device.x"]])
    def test_state_set_on_anything_else_passes(self, key):
        assert _validate_action({"action": "state.set", "key": key}, "p") is None

    @pytest.mark.parametrize("vmap", [["a"], "a", 3])
    def test_value_map_needs_an_object(self, vmap):
        err = _validate_action({"action": "value_map", "map": vmap}, "p")
        assert err == "p: value_map action requires 'map' to be an object"

    def test_value_map_checks_each_option_with_its_path(self):
        action = {"action": "value_map", "map": {
            "a": {"action": "macro", "macro": "go"},
            "b": {"action": "state.set"},
            "c": {"action": "bogus"},
        }}
        assert _validate_action(action, "p") == "p.map[b]: state.set action requires 'key'; without it the action does nothing"

    @pytest.mark.parametrize(("option", "held"), [
        ([{"action": "macro", "macro": "go"}], "a list of actions, and an option runs one"),
        ([], "a list of actions, and an option runs one"),
        ("macro", "no action"),
        (3, "no action"),
    ])
    def test_value_map_an_option_that_holds_no_action_is_refused(self, option, held):
        # An option runs one action, as the runtime runs it: anything else runs nothing.
        action = {"action": "value_map", "map": {"a": {"action": "macro", "macro": "go"}, "b": option}}
        assert _validate_action(action, "p") == (
            f"p.map[b]: the option 'b' holds {held}, so choosing it runs nothing. "
            "Write one action here; to run several, put them in a macro and run that."
        )

    def test_value_map_an_option_left_empty_is_no_option(self):
        assert _validate_action({"action": "value_map", "map": {"a": None}}, "p") is None

    def test_value_map_nests(self):
        inner = {"action": "value_map", "map": {"z": {"action": "state.set", "key": "device.d.p"}}}
        action = {"action": "value_map", "map": {"a": inner}}
        err = _validate_action(action, "p")
        assert err.startswith("p.map[a].map[z]: state.set cannot target a device key")

    def test_a_valid_action(self):
        assert _validate_action(
            {"action": "device.command", "device": "amp", "command": "on"}, "p"
        ) is None


# ===== the do half =====


class TestDoBindings:
    def test_retired_flat_keys_are_listed_sorted(self):
        err = validate_bindings({"value": {}, "press": [], "do": {}, "feedback": 1})
        assert err == (
            "Binding validation failed: bindings use the show/do model. Put "
            "interaction actions under 'do' (do.press, do.change, do.route, ...) "
            "and state reads under 'show' (show.value, show.look, show.label, show.visible_when, "
            "show.items). Remove top-level: feedback, press, value"
        )

    @pytest.mark.parametrize("key", [
        "press", "release", "hold", "change", "submit", "select", "route",
        "audio_route", "mute_route", "audio_mute_route", "value", "variable",
        "text", "feedback", "color", "items", "selected", "visible_when", "meter",
    ])
    def test_every_retired_key(self, key):
        err = validate_bindings({key: None})
        assert err.endswith(f"Remove top-level: {key}")

    @pytest.mark.parametrize("do, kind", [([], "list"), ("x", "str"), (0, "int")])
    def test_do_must_be_an_object(self, do, kind):
        assert validate_bindings({"do": do}) == _refusal(f"'do' must be an object, got {kind}")

    def test_do_none_is_absent(self):
        assert validate_bindings({"do": None, "show": None}) is None

    def test_an_unknown_interaction(self):
        assert validate_bindings({"do": {"tap": []}}) == _refusal(
            f"do.tap: not a valid interaction. Use: {INTERACTIONS}"
        )

    def test_an_unknown_interaction_is_not_checked_further(self):
        assert validate_bindings({"do": {"tap": "x", "hold": [{"action": "macro"}]}}) == _refusal(
            f"do.tap: not a valid interaction. Use: {INTERACTIONS}",
            "do.hold[0]: macro action requires 'macro'; without it the action does nothing",
        )

    @pytest.mark.parametrize("val, kind", [({"action": "macro"}, "dict"), ("x", "str"), (None, "NoneType")])
    def test_an_interaction_must_be_a_list(self, val, kind):
        assert validate_bindings({"do": {"change": val}}) == _refusal(
            f"do.change must be an array of action objects, got {kind}"
        )

    def test_each_item_must_be_an_action_object(self):
        assert validate_bindings({"do": {"submit": ["x", {"action": "macro"}]}}) == _refusal(
            "do.submit[0]: expected an action object, got str",
            "do.submit[1]: macro action requires 'macro'; without it the action does nothing",
        )

    def test_every_interaction_is_checked_in_order(self):
        do = {
            "press": [{"action": "macro"}],
            "bogus": [],
            "release": "x",
            "hold": [{"action": "state.set"}],
        }
        assert validate_bindings({"do": do}) == _refusal(
            "do.press[0]: macro action requires 'macro'; without it the action does nothing",
            f"do.bogus: not a valid interaction. Use: {INTERACTIONS}",
            "do.release must be an array of action objects, got str",
            "do.hold[0]: state.set action requires 'key'; without it the action does nothing",
        )

    def test_an_unknown_mode(self):
        b = {"do": {"press": [{"action": "macro", "macro": "go", "mode": "spin"}]}}
        assert validate_bindings(b) == _refusal(
            "do.press[0]: mode 'spin' is not valid. Use: tap, toggle, hold_repeat, tap_hold"
        )

    @pytest.mark.parametrize("mode", ["", None, "tap", "hold_repeat"])
    def test_modes_with_nothing_to_check(self, mode):
        b = {"do": {"press": [{"action": "macro", "macro": "go", "mode": mode}]}}
        assert validate_bindings(b) is None

    @pytest.mark.parametrize("mode", [[], {}, 0])
    def test_an_empty_mode_of_another_kind_has_nothing_to_check(self, mode):
        b = {"do": {"press": [{"action": "macro", "macro": "go", "mode": mode}]}}
        assert validate_bindings(b) is None

    @pytest.mark.parametrize("mode", [["toggle"], {"toggle": 1}])
    def test_a_list_or_object_mode_is_refused(self, mode):
        b = {"do": {"press": [{"action": "macro", "macro": "go", "mode": mode}]}}
        assert validate_bindings(b) == _refusal(
            f"do.press[0]: mode '{mode}' is not valid. Use: tap, toggle, hold_repeat, tap_hold"
        )

    def test_toggle_needs_a_key_and_an_off_action(self):
        b = {"do": {"press": [{"action": "macro", "macro": "go", "mode": "toggle"}]}}
        assert validate_bindings(b) == _refusal(
            "do.press[0]: toggle mode requires 'toggle_key' (the State key to watch); without it the button acts as a tap",
            "do.press[0]: toggle mode requires 'off_action' (the Off Action, an action object); without it a press while on does nothing",
        )

    @pytest.mark.parametrize("toggle_key", ["", None, 0])
    def test_toggle_key_must_be_filled(self, toggle_key):
        b = {"do": {"press": [{
            "action": "macro", "macro": "go", "mode": "toggle",
            "toggle_key": toggle_key, "off_action": {},
        }]}}
        assert validate_bindings(b) == _refusal("do.press[0]: toggle mode requires 'toggle_key' (the State key to watch); without it the button acts as a tap")

    @pytest.mark.parametrize("off_action", [None, [], "macro"])
    def test_toggle_off_action_must_be_an_object(self, off_action):
        b = {"do": {"press": [{
            "action": "macro", "macro": "go", "mode": "toggle",
            "toggle_key": "var.x", "off_action": off_action,
        }]}}
        assert validate_bindings(b) == _refusal(
            "do.press[0]: toggle mode requires 'off_action' (the Off Action, an action object); without it a press while on does nothing"
        )

    def test_an_empty_off_action_is_not_checked(self):
        b = {"do": {"press": [{
            "action": "macro", "macro": "go", "mode": "toggle",
            "toggle_key": "var.x", "off_action": {},
        }]}}
        assert validate_bindings(b) is None

    def test_a_valid_toggle_and_a_valid_tap_hold(self):
        for mode, field in (("toggle", "off_action"), ("tap_hold", "hold_action")):
            b = {"do": {"press": [{
                "action": "macro", "macro": "go", "mode": mode, "toggle_key": "var.x",
                field: {"action": "macro", "macro": "stop"},
            }]}}
            assert validate_bindings(b) is None

    def test_the_off_action_is_checked_as_an_action(self):
        b = {"do": {"press": [{
            "action": "macro", "macro": "go", "mode": "toggle",
            "toggle_key": "var.x", "off_action": {"action": "state.set"},
        }]}}
        assert validate_bindings(b) == _refusal(
            "do.press[0].off_action: state.set action requires 'key'; without it the action does nothing"
        )

    @pytest.mark.parametrize("hold_action", [None, ["x"], 1])
    def test_tap_hold_needs_a_hold_action_object(self, hold_action):
        first = {"action": "macro", "macro": "go", "mode": "tap_hold"}
        if hold_action is not None:
            first["hold_action"] = hold_action
        assert validate_bindings({"do": {"press": [first]}}) == _refusal(
            "do.press[0]: tap_hold mode requires 'hold_action' (the Long Press Action, an action object); without it a long press does nothing"
        )

    def test_the_hold_action_is_checked_as_an_action(self):
        b = {"do": {"press": [{
            "action": "macro", "macro": "go", "mode": "tap_hold",
            "hold_action": {"action": "nope"},
        }]}}
        assert validate_bindings(b) == _refusal(
            "do.press[0].hold_action: action type 'nope' is not valid. Use: "
            + ", ".join(sorted(DISPATCHED_ACTIONS))
        )

    def test_an_empty_hold_action_is_not_checked(self):
        b = {"do": {"press": [{
            "action": "macro", "macro": "go", "mode": "tap_hold", "hold_action": {},
        }]}}
        assert validate_bindings(b) is None

    def test_only_the_first_press_action_carries_the_mode(self):
        b = {"do": {"press": [
            {"action": "macro", "macro": "go"},
            {"action": "macro", "macro": "go", "mode": "spin"},
        ], "change": [{"action": "macro", "macro": "go", "mode": "spin"}]}}
        assert validate_bindings(b) is None

    def test_no_mode_check_when_the_first_press_is_not_an_object(self):
        b = {"do": {"press": ["x", {"action": "macro", "macro": "go", "mode": "spin"}]}}
        assert validate_bindings(b) == _refusal("do.press[0]: expected an action object, got str")

    def test_the_mode_problems_follow_every_interaction_problem(self):
        b = {"do": {
            "press": [{"action": "macro", "mode": "toggle"}],
            "change": [{"action": "state.set"}],
        }}
        assert validate_bindings(b) == _refusal(
            "do.press[0]: macro action requires 'macro'; without it the action does nothing",
            "do.change[0]: state.set action requires 'key'; without it the action does nothing",
            "do.press[0]: toggle mode requires 'toggle_key' (the State key to watch); without it the button acts as a tap",
            "do.press[0]: toggle mode requires 'off_action' (the Off Action, an action object); without it a press while on does nothing",
        )


# ===== the show half =====


def _show(**slots):
    return validate_bindings({"show": slots})


class TestShowBindings:
    @pytest.mark.parametrize("show, kind", [([], "list"), ("x", "str")])
    def test_show_must_be_an_object(self, show, kind):
        assert validate_bindings({"show": show}) == _refusal(f"'show' must be an object, got {kind}")

    @pytest.mark.parametrize("slot", ["value", "items", "look", "visible_when"])
    @pytest.mark.parametrize("val, kind", [("x", "str"), ([1], "list"), (3, "int")])
    def test_each_slot_must_be_an_object(self, slot, val, kind):
        assert _show(**{slot: val}) == _refusal(f"show.{slot} must be an object, got {kind}")

    def test_a_none_slot_is_absent(self):
        assert _show(value=None, items=None, look=None, visible_when=None) is None

    def test_macro_progress_needs_a_macro(self):
        assert _show(value={"source": "macro_progress"}) == _refusal(
            "show.value: macro_progress source requires 'macro'"
        )
        assert _show(value={"source": "macro_progress", "macro": "m"}) is None

    @pytest.mark.parametrize("source", [None, "state", "conditional", ""])
    def test_a_state_read_needs_a_key(self, source):
        val = {} if source is None else {"source": source}
        assert _show(value=val) == _refusal("show.value: requires 'key' (the state key to read)")

    def test_conditional_text_needs_both_texts(self):
        assert _show(value={"key": "var.x", "condition": {}}) == _refusal(
            "show.value: conditional text requires 'text_true'",
            "show.value: conditional text requires 'text_false'",
        )
        assert _show(value={"key": "var.x", "condition": {}, "text_true": ""}) == _refusal(
            "show.value: conditional text requires 'text_false'",
        )

    @pytest.mark.parametrize("key", ["device.amp.level", "", None, 5])
    def test_write_back_only_on_a_variable(self, key):
        val = {"write_back": True}
        if key is not None:
            val["key"] = key
        err = _show(value=val)
        expected = (
            "show.value: write_back (two-way) is only valid for var.* keys. "
            f"'{'' if key is None else key}' is read-only. To drive a device, add a do.change "
            "device.command using $value."
        )
        assert err.endswith(expected)

    def test_write_back_on_a_variable_passes(self):
        assert _show(value={"key": "var.level", "write_back": True}) is None
        assert _show(value={"key": "device.x.y", "write_back": False}) is None

    def test_a_brightness_reads_a_key_and_writes_back_only_a_variable(self):
        assert _show(brightness={"key": "var.level", "write_back": True}) is None
        assert _show(brightness={}) == _refusal("show.brightness: requires 'key' (the state key to read)")
        assert _show(brightness={"source": "macro_progress", "macro": "m"}) == _refusal(
            "show.brightness: source 'macro_progress' is not valid. Use: state"
        )
        assert _show(brightness={"key": "device.amp.level", "write_back": True}).endswith(
            "'device.amp.level' is read-only. To drive a device, add a do.brightness "
            "device.command using $value."
        )

    def test_the_value_problems_are_in_order(self):
        assert _show(value={"condition": {}, "write_back": 1}) == _refusal(
            "show.value: requires 'key' (the state key to read)",
            "show.value: conditional text requires 'text_true'",
            "show.value: conditional text requires 'text_false'",
            "show.value: write_back (two-way) is only valid for var.* keys. '' is "
            "read-only. To drive a device, add a do.change device.command using $value.",
        )

    @pytest.mark.parametrize("source", ["macro", "states", 0])
    def test_an_unknown_source(self, source):
        assert _show(value={"source": source, "key": "var.x"}) == _refusal(
            f"show.value: source '{source}' is not valid. Use: state, macro_progress"
        )

    def test_items_need_a_key_or_a_pattern(self):
        assert _show(items={}) == _refusal(
            "show.items: requires 'key' or 'key_pattern' (the state providing items)"
        )
        assert _show(items={"key": "", "key_pattern": ""}) == _refusal(
            "show.items: requires 'key' or 'key_pattern' (the state providing items)"
        )
        assert _show(items={"key_pattern": "device.x.*"}) is None
        assert _show(items={"key": "var.list"}) is None

    def test_look_needs_a_key(self):
        assert _show(look={}) == _refusal("show.look: missing 'key' (state key to watch)")

    def test_look_states_must_be_an_object(self):
        assert _show(look={"key": "k", "states": []}) == _refusal(
            "show.look.states must be an object mapping state values to style props"
        )

    def test_look_states_name_the_first_nested_style_only(self):
        states = {"on": {"bg_color": "#fff"}, "off": {"style": {}}, "idle": {"style": {}}, "x": "y"}
        assert _show(look={"key": "k", "states": states}) == _refusal(
            "show.look.states.off: properties (label, bg_color, etc.) must be flat, "
            "not nested inside 'style'"
        )

    def test_look_states_win_over_the_other_forms(self):
        assert _show(look={"key": "k", "states": [], "condition": 1, "map": 1, "style_map": 1}) == _refusal(
            "show.look.states must be an object mapping state values to style props"
        )
        assert _show(look={"key": "k", "states": {}, "condition": 1}) is None

    def test_look_condition_must_be_an_object(self):
        assert _show(look={"key": "k", "condition": "on", "map": 1}) == _refusal(
            "show.look.condition must be an object (e.g. {\"equals\": \"on\"})"
        )
        assert _show(look={"key": "k", "condition": {}, "map": 1}) is None

    def test_look_map_must_be_an_object(self):
        assert _show(look={"key": "k", "map": [], "style_map": 1}) == _refusal(
            "show.look.map must be an object mapping values to colors"
        )
        assert _show(look={"key": "k", "map": {}, "style_map": 1}) is None

    def test_look_style_map_must_be_an_object(self):
        assert _show(look={"key": "k", "style_map": "x"}) == _refusal(
            "show.look.style_map must be an object mapping option values to styles"
        )
        assert _show(look={"key": "k", "style_map": {}}) is None
        assert _show(look={"key": "k", "other": 1}) is None

    def test_look_key_and_form_problems_together(self):
        assert _show(look={"map": 1}) == _refusal(
            "show.look: missing 'key' (state key to watch)",
            "show.look.map must be an object mapping values to colors",
        )

    def test_a_single_visible_when_needs_a_key(self):
        assert _show(visible_when={}) == _refusal(
            "show.visible_when: missing 'key' (state key to evaluate)"
        )

    @pytest.mark.parametrize("op", ["is", "contains", "EQ", "Equals"])
    def test_a_single_visible_when_refuses_an_operator_nobody_knows(self, op):
        assert _show(visible_when={"key": "k", "operator": op}) == _refusal(
            f"show.visible_when: operator '{op}' is not valid, so the panel reads that condition as false. Use: {OPS}"
        )

    @pytest.mark.parametrize("op", [
        None, "", *condition_eval.OPERATORS, *condition_eval.OPERATOR_ALIASES,
    ])
    def test_a_single_visible_when_takes_every_spelling_the_panel_reads(self, op):
        """The operators and their other spellings (``==``, ``equals``), which
        the panel evaluates; a blank or null one reads as ``eq`` there."""
        assert _show(visible_when={"key": "k", "operator": op}) is None

    @pytest.mark.parametrize(("vw", "where", "op"), [
        ({"key": "k", "operator": ["eq"]}, "show.visible_when", ["eq"]),
        ({"any": [{"key": "k", "operator": {"eq": 1}}]}, "show.visible_when.any[0]", {"eq": 1}),
    ])
    def test_a_list_or_object_operator_is_refused(self, vw, where, op):
        assert _show(visible_when=vw) == _refusal(
            f"{where}: operator '{op}' is not valid, so the panel reads that condition as false. Use: {OPS}"
        )

    def test_the_sentences_list_exactly_what_is_accepted(self):
        assert OPS == page_structure.VISIBLE_WHEN_OPS_TEXT == ", ".join(condition_eval.OPERATORS)
        assert set(page_structure.PRESS_MODES_TEXT.split(", ")) == page_structure.PRESS_MODES

    def test_a_single_visible_when_key_and_operator_problems(self):
        assert _show(visible_when={"operator": "~"}) == _refusal(
            "show.visible_when: missing 'key' (state key to evaluate)",
            f"show.visible_when: operator '~' is not valid, so the panel reads that condition as false. Use: {OPS}",
        )

    @pytest.mark.parametrize("group", ["any", "all"])
    def test_a_group_checks_each_condition(self, group):
        conditions = [{"key": "a"}, "x", {"operator": "~"}, {"key": "b", "operator": "between"}]
        assert _show(visible_when={group: conditions}) == _refusal(
            f"show.visible_when.{group}[2]: missing 'key'",
            f"show.visible_when.{group}[2]: operator '~' is not valid, so the panel reads that condition as false. Use: {OPS}",
            f"show.visible_when.{group}[3]: operator 'between' is not valid, so the panel reads that condition as false. Use: {OPS}",
        )

    def test_both_groups_are_checked(self):
        """The panel reads every part of a block, so each group's conditions are checked."""
        assert _show(visible_when={"any": [{"key": "a"}], "all": [{}]}) == _refusal(
            "show.visible_when.all[0]: missing 'key'",
        )
        assert _show(visible_when={"all": [{"key": "a"}], "any": [{"operator": "~", "key": "b"}]}) == _refusal(
            f"show.visible_when.any[0]: operator '~' is not valid, so the panel reads that condition as false. Use: {OPS}",
        )
        assert _show(visible_when={"all": [], "any": []}) is None

    @pytest.mark.parametrize("conditions", [None, {"key": "a"}, "x", 0])
    def test_a_group_that_is_not_a_list_has_nothing_to_check(self, conditions):
        assert _show(visible_when={"any": conditions}) is None

    def test_a_key_beside_a_group_is_checked(self):
        """A block's own key is one of its parts; an operator with no key beside a group is none."""
        assert _show(visible_when={"all": [{"key": "a"}], "operator": "~"}) is None
        assert _show(visible_when={"all": [{"key": "a"}], "key": "k", "operator": "~"}) == _refusal(
            f"show.visible_when: operator '~' is not valid, so the panel reads that condition as false. Use: {OPS}",
        )

    def test_the_slots_are_checked_in_order(self):
        assert _show(
            visible_when={}, look={}, items={}, value={"source": "macro_progress"},
        ) == _refusal(
            "show.value: macro_progress source requires 'macro'",
            "show.items: requires 'key' or 'key_pattern' (the state providing items)",
            "show.look: missing 'key' (state key to watch)",
            "show.visible_when: missing 'key' (state key to evaluate)",
        )


# ===== the whole bindings dict =====


def _project(macros=(), devices=()):
    return SimpleNamespace(
        macros=[SimpleNamespace(id=m) for m in macros],
        devices=[SimpleNamespace(id=d) for d in devices],
    )


class TestWholeBindings:
    def test_do_problems_come_before_show_problems(self):
        b = {
            "show": {"value": {}, "visible_when": {"operator": "~"}},
            "do": {"press": [{"action": "macro", "mode": "tap_hold"}], "x": []},
        }
        assert validate_bindings(b) == _refusal(
            "do.press[0]: macro action requires 'macro'; without it the action does nothing",
            f"do.x: not a valid interaction. Use: {INTERACTIONS}",
            "do.press[0]: tap_hold mode requires 'hold_action' (the Long Press Action, an action object); without it a long press does nothing",
            "show.value: requires 'key' (the state key to read)",
            "show.visible_when: missing 'key' (state key to evaluate)",
            f"show.visible_when: operator '~' is not valid, so the panel reads that condition as false. Use: {OPS}",
        )

    def test_a_bad_do_and_a_bad_show_both_report(self):
        assert validate_bindings({"do": "x", "show": 1}) == _refusal(
            "'do' must be an object, got str", "'show' must be an object, got int",
        )

    def test_an_empty_bindings_dict(self):
        assert validate_bindings({}) is None

    def test_an_unknown_top_level_key_only_warns(self, caplog):
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings({"show": {}, "extra": 1, "more": 2}) is None
        assert [r.getMessage() for r in caplog.records] == [
            "Binding reference warnings: unknown top-level binding key 'extra' "
            "(expected 'show' or 'do'); unknown top-level binding key 'more' "
            "(expected 'show' or 'do')"
        ]

    def test_references_the_project_lacks_only_warn(self, caplog):
        b = {"extra": 1, "do": {
            "press": [
                {"action": "macro", "macro": "gone"},
                {"action": "device.command", "device": "amp", "command": "on"},
                {"action": "macro", "macro": "here"},
            ],
            "release": [{"action": "device.command", "device": "lost", "command": "off"}],
        }}
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings(b, _project(macros=["here"], devices=["amp"])) is None
        assert [r.getMessage() for r in caplog.records] == [
            "Binding reference warnings: unknown top-level binding key 'extra' "
            "(expected 'show' or 'do'); do.press[0]: macro 'gone' not found in project; "
            "do.release[0]: device 'lost' not found in project"
        ]

    def test_nested_references_are_not_checked(self, caplog):
        b = {"do": {"change": [{"action": "value_map", "map": {
            "a": {"action": "macro", "macro": "gone"},
        }}]}}
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings(b, _project()) is None
        assert caplog.records == []

    def test_no_warning_is_logged_beside_a_refusal(self, caplog):
        b = {"extra": 1, "do": {
            "press": [{"action": "macro", "macro": "gone"}],
            "change": [{"action": "state.set"}],
        }}
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings(b, _project()) == _refusal(
                "do.change[0]: state.set action requires 'key'; without it the action does nothing"
            )
        assert caplog.records == []

    @pytest.mark.parametrize("ref", [0, False])
    def test_a_falsy_reference_is_not_looked_up(self, caplog, ref):
        b = {"do": {"press": [
            {"action": "macro", "macro": ref},
            {"action": "device.command", "device": ref, "command": "on"},
        ]}}
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings(b, _project()) is None
        assert caplog.records == []

    def test_a_refusal_never_looks_the_references_up(self):
        # A macro reference that cannot be looked up (an object) would raise
        # in the reference check; a refusal is answered before it runs.
        b = {"do": {
            "press": [{"action": "macro", "macro": {"id": "m"}}],
            "change": [{"action": "state.set"}],
        }}
        assert validate_bindings(b, _project()) == _refusal(
            "do.change[0]: state.set action requires 'key'; without it the action does nothing"
        )

    def test_a_project_without_macros_or_devices_finds_nothing(self, caplog):
        b = {"do": {"press": [
            {"action": "macro", "macro": "m"},
            {"action": "device.command", "device": "d", "command": "c"},
        ]}}
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings(b, object()) is None
        assert [r.getMessage() for r in caplog.records] == [
            "Binding reference warnings: do.press[0]: macro 'm' not found in project; "
            "do.press[1]: device 'd' not found in project"
        ]

    def test_no_project_no_reference_check(self, caplog):
        b = {"do": {"press": [{"action": "macro", "macro": "m"}]}}
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings(b, None) is None
        assert caplog.records == []

    def test_a_show_only_binding_has_no_reference_check(self, caplog):
        with caplog.at_level(logging.WARNING, logger="openavc"):
            assert validate_bindings({"show": {"value": {"key": "var.x"}}}, _project()) is None
        assert caplog.records == []


# ===== normalization =====


class TestNormalizeBindings:
    def test_a_single_action_is_wrapped(self):
        action = {"action": "macro", "macro": "go"}
        b = {"do": {"press": action, "change": [action], "bogus": action, "submit": "x"}}
        out = normalize_bindings(b)
        assert out is b
        assert b["do"] == {"press": [action], "change": [action], "bogus": action, "submit": "x"}
        assert b["do"]["press"][0] is action

    @pytest.mark.parametrize("interaction", [
        "press", "release", "hold", "change", "submit", "select",
        "route", "audio_route", "mute_route", "audio_mute_route",
    ])
    def test_every_interaction_is_wrapped(self, interaction):
        b = {"do": {interaction: {"action": "macro"}}}
        assert normalize_bindings(b)["do"][interaction] == [{"action": "macro"}]

    @pytest.mark.parametrize("b", [{}, {"do": None}, {"do": [{"action": "macro"}]}, {"show": {"value": {}}}])
    def test_nothing_else_changes(self, b):
        before = repr(b)
        assert normalize_bindings(b) is b
        assert repr(b) == before


# ===== variables =====


class TestValidateVariable:
    @pytest.mark.parametrize("var_type", ["integer", "", "bool", None])
    def test_an_unknown_type(self, var_type):
        assert _validate_variable(var_type) == (
            f"Variable type '{var_type}' is not valid. Use: string, number, boolean"
        )

    @pytest.mark.parametrize("var_type, default, kind", [
        ("number", "5", "str"), ("number", [1], "list"),
        ("boolean", 1, "int"), ("boolean", "true", "str"),
        ("string", 5, "int"), ("string", False, "bool"),
    ])
    def test_a_default_of_the_wrong_kind(self, var_type, default, kind):
        assert _validate_variable(var_type, default) == (
            f"Variable type is '{var_type}' but default '{default}' is {kind}"
        )

    @pytest.mark.parametrize("var_type, default", [
        ("number", 5), ("number", 2.5), ("number", True),
        ("boolean", False), ("string", ""), ("string", None),
        ("number", None), ("boolean", None),
    ])
    def test_a_default_that_fits(self, var_type, default):
        # A boolean default passes as a number: bool is an int in Python.
        assert _validate_variable(var_type, default) is None

    def test_the_type_is_checked_first(self):
        assert _validate_variable("integer", "x").startswith("Variable type 'integer' is not valid")


# ===== what a tool that raised is answered with =====


class TestDescribeToolFailure:
    def test_a_wake_address_refusal_is_worded(self):
        from openavc.api.error_messages import friendly_error
        from openavc.drivers.base import WakeAddressError

        exc = WakeAddressError(field_label="MAC Address", value="zz")
        assert describe_tool_failure(exc) == friendly_error(exc)

    def test_a_device_manager_refusal_keeps_its_text(self):
        exc = ConnectionError("Device 'amp' is restarting")
        exc.device_id = "amp"
        assert describe_tool_failure(exc) == "Device 'amp' is restarting"

    def test_a_connection_error_from_elsewhere_is_not_repeated(self):
        assert describe_tool_failure(ConnectionError("10.0.0.5:23 reset")) == TOOL_FAILED

    def test_a_permission_error_is_worded(self):
        assert describe_tool_failure(PermissionError(13, "denied", "/secret")) == (
            "Permission denied. Check credentials, file permissions, or firewall rules."
        )

    @pytest.mark.parametrize("code", [errno.ENOSPC, errno.EROFS, errno.EHOSTUNREACH])
    def test_a_worded_errno(self, code):
        from openavc.api.error_messages import friendly_error

        exc = OSError(code, "x")
        assert describe_tool_failure(exc) == friendly_error(exc)
        assert "/" not in describe_tool_failure(OSError(code, "x", "/secret/path"))

    def test_another_errno_is_not_repeated(self):
        assert describe_tool_failure(OSError(errno.ENOENT, "gone", "/secret/path")) == TOOL_FAILED

    def test_a_typed_refusal_with_no_text(self):
        from openavc.drivers.base import UnknownCommandError

        assert describe_tool_failure(UnknownCommandError("  ")) == TOOL_FAILED
        assert describe_tool_failure(UnknownCommandError("No such command 'x'")) == "No such command 'x'"


# ===== which tools exist, and how each runs =====



READ_ONLY = {
    "get_project_summary", "get_project_state", "get_state_value",
    "get_state_history", "list_devices", "get_device_info",
    "list_drivers", "search_community_drivers", "get_community_driver_detail",
    "find_driver_for_device", "get_installed_drivers",
    "get_driver_definition", "get_script_source", "get_script_health",
    "get_logs", "list_triggers", "get_macro", "get_ui_page",
    "list_plugins", "browse_community_plugins", "get_plugin_config",
    "list_themes", "get_theme", "list_assets",
    "get_isc_status", "list_isc_peers",
    "get_device_settings", "check_references",
    "get_discovery_results", "wait",
    "list_ui_files", "read_ui_file", "get_project_stylesheet",
}

#: The tools that wait on a macro or a device and never change the project,
#: each with an input it runs on.
UNLOCKED_CALLS = {
    "execute_macro": {"macro_id": "m1"},
    "test_trigger": {"trigger_id": "t1"},
    "test_driver_command": {"host": "192.0.2.50", "command_string": "X"},
}
WAITS_UNLOCKED = set(UNLOCKED_CALLS)


def _handler(project_path=None):
    agent = MagicMock()
    agent.send_message = AsyncMock()
    return AIToolHandler(agent, MagicMock(), MagicMock(), project_path=project_path)


class TestToolTable:
    def test_every_tool(self):
        assert list(_handler()._tools) == list(TOOLS)

    def test_each_tool_is_the_method_of_its_name(self):
        handler = _handler()
        for name, method in handler._tools.items():
            assert method.__self__ is handler
            assert method.__func__ is getattr(AIToolHandler, f"_{name}"), name

    def test_the_read_only_tools(self):
        assert AIToolHandler._READ_ONLY_TOOLS == READ_ONLY

    def test_the_tools_that_run_without_the_lock(self):
        assert AIToolHandler._CONCURRENT_SAFE_TOOLS == READ_ONLY | WAITS_UNLOCKED
        assert _handler()._CONCURRENT_SAFE_TOOLS == READ_ONLY | WAITS_UNLOCKED

    def test_each_handler_has_its_own_table(self):
        a, b = _handler(), _handler()
        a._tools["wait"] = None
        assert b._tools["wait"] is not None

    @pytest.mark.asyncio
    async def test_a_read_tool_skips_the_lock_and_the_backup(self, tmp_path):
        handler = _handler(project_path=tmp_path / "project.avc")
        tool = AsyncMock(return_value={"ok": 1})
        with patch("openavc.core.backup_manager.create_backup") as backup:
            async with handler._project_lock:
                await asyncio.wait_for(handler._execute_tool("r", "get_logs", tool, {}), 1)
        backup.assert_not_called()
        tool.assert_awaited_once_with({})

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("name", "tool_input"), UNLOCKED_CALLS.items())
    async def test_a_tool_that_waits_and_changes_no_project_skips_the_lock(self, tmp_path, name, tool_input):
        """Another conversation's edit is not held up behind the wait, which
        the cloud would report as an edit that timed out."""
        handler = _handler(project_path=tmp_path / "project.avc")
        tool = AsyncMock(return_value={"ok": 1})
        with patch("openavc.core.backup_manager.create_backup") as backup:
            async with handler._project_lock:
                await asyncio.wait_for(handler._execute_tool("r", name, tool, tool_input), 1)
        backup.assert_not_called()
        tool.assert_awaited_once_with(tool_input)

    @pytest.mark.parametrize("name", TOOLS)
    def test_no_tool_that_says_it_waits_holds_the_lock(self, name):
        if TOOLS[name].answer_within_seconds is not None:
            assert name in AIToolHandler._CONCURRENT_SAFE_TOOLS

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("name", "tool_input"), [
        ("review_ui", {}), ("simulate_ui_action", {"action": "press"}),
        ("test_device_connection", {"device_id": "d1"}), ("not_listed", {}),
    ])
    async def test_every_other_tool_takes_the_lock_and_the_backup(self, tmp_path, name, tool_input):
        handler = _handler(project_path=tmp_path / "project.avc")
        seen = []

        async def tool(_input):
            seen.append(handler._project_lock.locked())
            return {}

        with patch("openavc.core.backup_manager.create_backup") as backup:
            await handler._execute_tool("r", name, tool, tool_input)
        assert seen == [True]
        backup.assert_called_once()


# ===== the one backup before the AI's first change =====


class TestPreAiBackup:
    @pytest.mark.asyncio
    async def test_a_long_pause_starts_a_new_conversation(self, tmp_path):
        handler = _handler(project_path=tmp_path / "project.avc")
        handler._ai_backup_created = True
        handler._ai_last_write_time = time.monotonic() - 301
        with patch("openavc.core.backup_manager.create_backup") as backup:
            await handler._maybe_create_pre_ai_backup()
        backup.assert_called_once()
        assert handler._ai_backup_created is True

    @pytest.mark.asyncio
    async def test_a_short_pause_is_the_same_conversation(self, tmp_path):
        handler = _handler(project_path=tmp_path / "project.avc")
        handler._ai_backup_created = True
        handler._ai_last_write_time = time.monotonic() - 299
        with patch("openavc.core.backup_manager.create_backup") as backup:
            await handler._maybe_create_pre_ai_backup()
        backup.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_project_path_no_backup(self):
        handler = _handler()
        with patch("openavc.core.backup_manager.create_backup") as backup:
            await handler._maybe_create_pre_ai_backup()
        backup.assert_not_called()
        assert handler._ai_backup_created is False
        assert handler._ai_last_write_time > 0


# ===== the helpers the tool mixins reach =====


class TestHelpers:
    def test_no_engine_when_the_rest_module_cannot_load(self):
        with patch.dict(sys.modules, {"openavc.api.rest": None}):
            assert _handler()._get_engine() is None

    def test_the_driver_folder(self):
        from openavc.system_config import DRIVER_REPO_DIR

        assert _handler()._get_driver_repo_dir() == DRIVER_REPO_DIR
