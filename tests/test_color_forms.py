"""A color a driver declares (``color_form``) reaches the device in the form it
takes, whoever sends the command (``drivers/color_forms.py``)."""

from __future__ import annotations

from typing import Any

import pytest

from openavc.core.command_gates import validate_command_params
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.avcdriver_semantic import validate_driver_definition
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.param_validation import CommandParamError, normalize_and_validate_command_params
from openavc.drivers.spec import COLOR_FORMS, COLOR_TEXT_FORMS

BYTE = {"type": "integer", "min": 0, "max": 255}
PERCENT = {"type": "integer", "min": 0, "max": 100}
SHARE = {"type": "number", "min": 0, "max": 1}
WIDE = {"type": "integer", "min": 0, "max": 65535}


def _sent(param: dict[str, Any], value: Any) -> Any:
    return normalize_and_validate_command_params("tint", {"p": param}, {"p": value})["p"]


@pytest.mark.parametrize(("form", "param", "orange"), [
    ("code", {}, "#FF8000"),
    ("hex", {}, "FF8000"),
    ("rgb", {}, "255,128,0"),
    ("red", BYTE, 255),
    ("green", BYTE, 128),
    ("blue", BYTE, 0),
    ("green", PERCENT, 50),
    ("green", SHARE, 0.502),
    ("green", WIDE, 32896),
    ("green", {"type": "integer", "min": 100, "max": 200}, 150),
    ("hue", {"type": "integer", "min": 0, "max": 360}, 30),
    ("saturation", PERCENT, 100),
    ("brightness", PERCENT, 100),
    ("cie_x", {"type": "number"}, 0.543),
    ("cie_y", {"type": "number", "min": 0, "max": 1}, 0.407),
])
def test_orange_is_sent_in_the_form_the_driver_declares(form, param, orange):
    value = _sent({"type": "string", **param, "color_form": form}, " #ff8000 ")
    assert (value, type(value)) == (orange, type(orange))


def test_every_form_is_covered_above():
    marks = test_orange_is_sent_in_the_form_the_driver_declares.pytestmark
    assert {row[0] for row in marks[0].args[1]} == set(COLOR_FORMS)


@pytest.mark.parametrize(("code", "hue", "saturation", "brightness"), [
    ("#000000", 0, 0, 0), ("#FFFFFF", 0, 0, 100), ("#808080", 0, 0, 50),
    ("#0000FF", 240, 100, 100), ("#800040", 330, 100, 50),
])
def test_hue_saturation_and_brightness(code, hue, saturation, brightness):
    turn = {"type": "integer", "min": 0, "max": 360}
    assert _sent({**turn, "color_form": "hue"}, code) == hue
    assert _sent({**PERCENT, "color_form": "saturation"}, code) == saturation
    assert _sent({**PERCENT, "color_form": "brightness"}, code) == brightness


@pytest.mark.parametrize(("param", "value"), [
    ({**BYTE, "color_form": "red"}, 200),
    ({**BYTE, "color_form": "red"}, 0),
    ({"type": "string", "color_form": "rgb"}, "1,2,3"),
    ({"type": "string", "color_form": "code"}, "warm white"),
    ({"type": "string"}, "#ff8000"),
])
def test_what_is_no_code_or_no_declared_color_is_sent_as_given(param, value):
    assert _sent(param, value) == value


def test_a_code_for_a_number_that_declares_no_color_is_still_refused():
    with pytest.raises(CommandParamError, match="must be a whole number"):
        _sent(BYTE, "#FF8000")


def _lamp(**params: Any) -> dict[str, Any]:
    return {
        "id": "acme_lamp", "name": "Acme Lamp", "transport": "tcp", "version": "1.0.0",
        "state_variables": {"tone": {"type": "string", "label": "Tone", "color_form": "code"}},
        "commands": {"tint": {
            "label": "Tint", "send": "T " + ",".join(f"{{{name}}}" for name in params) + "\\r",
            "params": params,
        }},
    }


@pytest.mark.parametrize("param", [
    {"color_form": "red"},
    {"color_form": "red", "min": 0},
    {"color_form": "red", "min": "low", "max": "high"},
    {"color_form": "purple"},
    {"color_form": ["red"]},
])
def test_a_declaration_the_check_refuses_still_answers_plainly_when_it_runs(param):
    with pytest.raises(CommandParamError, match="must be a whole number, got '#FF8000'"):
        _sent({"type": "integer", **param}, "#FF8000")


def test_one_code_fills_every_part_of_a_command_on_the_wire():
    levels = _lamp(**{
        part[0]: {**PERCENT, "required": True, "color_form": part} for part in ("red", "green", "blue")
    })
    assert validate_driver_definition(levels) == []
    driver = create_configurable_driver_class(levels)("lamp", {}, StateStore(), EventBus())
    params = validate_command_params(driver, "tint", dict.fromkeys("rgb", "#FF8000"))
    assert params == {"r": 100, "g": 50, "b": 0}
    assert driver.build_wire("tint", params) == b"T 100,50,0\r"


@pytest.mark.parametrize(("param", "says"), [
    ({"type": "string", "color_form": "purple"}, "color_form must be one of"),
    ({"type": "string", "color_form": ["code"]}, "color_form must be one of"),
    ({"type": "integer", "color_form": "code"}, "needs type: string"),
    ({"type": "string", "color_form": "red"}, "needs type: integer or number"),
    ({"type": "integer", "color_form": "red", "max": 255}, "needs min and max"),
    ({"type": "integer", "color_form": "cie_x"}, "needs type: number"),
    ({"type": "string", "color_form": "code", "pattern": "[0-9A-F]{6}"}, "sends a color as #FF8000, which its pattern refuses"),
])
def test_a_declaration_that_could_not_work_is_refused_when_the_driver_is_checked(param, says):
    errors = validate_driver_definition(_lamp(p=param))
    assert any("param 'p'" in error and says in error for error in errors), errors


@pytest.mark.parametrize("written", COLOR_TEXT_FORMS)
def test_a_format_that_takes_the_declared_form_is_fine(written):
    pattern = {"code": "#[0-9A-F]{6}", "hex": "[0-9A-Fa-f]{6}", "rgb": r"\d{1,3},\d{1,3},\d{1,3}"}[written]
    assert validate_driver_definition(_lamp(p={"type": "string", "pattern": pattern, "color_form": written})) == []


@pytest.mark.parametrize(("variable", "says"), [
    ({"type": "string", "color_form": "red"}, "color_form must be one of"),
    ({"type": "integer", "color_form": "code"}, "needs type: string"),
    ({"type": "string", "color_form": "brightness"}, "needs type: integer or number"),
    ({"type": "integer", "color_form": "brightness", "max": 100}, "needs min and max"),
    ({"type": "number", "color_form": "brightness", "min": 100, "max": 0}, "needs min and max"),
])
def test_a_reading_declares_a_whole_color_as_text_or_a_brightness_between_two(variable, says):
    lamp = _lamp(p={"type": "string"})
    lamp["state_variables"]["tone"] = {"label": "Tone", **variable}
    lamp["child_entity_types"] = {"spot": {"label": "Spot", "state_variables": {"tone": variable}}}
    errors = [error for error in validate_driver_definition(lamp) if says in error]
    assert any("State variable 'tone'" in error for error in errors), errors
    assert any("child_entity_types.spot" in error for error in errors), errors


@pytest.mark.parametrize("kind", ["integer", "number"])
def test_a_reading_may_be_how_bright_the_light_is(kind):
    lamp = _lamp(p={"type": "string"})
    level = {"label": "Level", "type": kind, "min": 1, "max": 254, "color_form": "brightness"}
    lamp["state_variables"]["level"] = level
    lamp["child_entity_types"] = {"spot": {"label": "Spot", "state_variables": {"level": level}}}
    assert validate_driver_definition(lamp) == []
