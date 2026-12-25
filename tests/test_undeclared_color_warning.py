"""A command that looks like it takes a color and does not say how draws a
warning, so a new driver's author learns of ``color_form`` where the driver is
written (``driver_warnings.undeclared_color_warnings``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from openavc.drivers.avcdriver_semantic import validate_driver_definition, validate_driver_warnings
from openavc.drivers.check import check_driver_file

BYTE = {"type": "integer", "label": "Level", "min": 0, "max": 255, "required": True}
LEVELS = {part: BYTE for part in ("red", "green", "blue")}


def _lamp(params: dict[str, Any], **sections: Any) -> dict[str, Any]:
    send = "T " + " ".join(f"{{{name}}}" for name in params)
    return {
        "id": "acme_lamp", "name": "Acme Lamp", "manufacturer": "Acme", "category": "lighting",
        "version": "1.0.0", "author": "Acme", "description": "A lamp.", "transport": "udp",
        "commands": {"tint": {"label": "Tint", "send": send, "params": params}}, **sections,
    }


def _drawn(definition: dict[str, Any]) -> list[tuple[str, str]]:
    assert validate_driver_definition(definition, strict=True) == []
    warnings = validate_driver_warnings(definition)
    return [(tag, text) for tag, text in zip(warnings.tags, warnings, strict=True) if "color" in text]


@pytest.mark.parametrize("name", ["color", "text_color", "BackgroundColour", "wall_rgb"])
def test_a_text_parameter_named_like_a_color_draws_it(name):
    text = {"type": "string", "label": "Tone", "required": True}
    assert _drawn(_lamp({name: text})) == [(
        f"commands.tint.params.{name}",
        f"Command 'tint' param '{name}' is named like a color but does not say how the device takes one, "
        "so a Color Picker cannot fill it in. If it takes a code such as FF8000, or 255,128,0, say which "
        "under Color (color_form in the file).",
    )]


def test_red_green_and_blue_draw_it_once_on_the_command():
    assert _drawn(_lamp(LEVELS)) == [(
        "commands.tint",
        "Command 'tint' takes red, green and blue but does not say they are one color, so a Color Picker "
        "cannot fill them in. If they are, say which part each is under Color (color_form in the file), with "
        "its min and max.",
    )]


@pytest.mark.parametrize("params", [
    {"color": {"type": "string", "color_form": "hex"}},
    {part: {**BYTE, "color_form": part} for part in LEVELS},
    {"color": {"type": "enum", "values": ["red", "green"]}},
    {"color": {"type": "string", "options_state": "tones"}},
    # Eight digits: a form of the device's own.
    {"color": {"type": "string", "pattern": "[0-9A-F]{8}"}},
    {"color": {"type": "integer", "min": 0, "max": 14}},
    {"color_order": {"type": "string"}},
    # A white balance: each level is changed on its own.
    {part: {**BYTE, "required": False, "default": 100} for part in LEVELS},
    {"red": BYTE, "green": BYTE},
])
def test_a_declared_color_a_choice_or_an_adjustment_draws_nothing(params):
    labeled = {name: {"label": "Tone", "required": True, **pdef} for name, pdef in params.items()}
    tones = {"tones": {"type": "string", "label": "Tones"}}
    assert _drawn(_lamp(labeled, state_variables=tones)) == []


def test_a_reading_and_an_action_draw_nothing():
    lamp = _lamp({"level": BYTE}, state_variables={"color": {"type": "string", "label": "Color"}})
    lamp["actions"] = [{"id": "tint", "label": "Tint", "params": {"color": {"type": "string", "label": "Color"}}}]
    assert _drawn(lamp) == []


def test_the_checker_draws_it_for_a_python_driver_and_skips_what_it_cannot_read(tmp_path: Path):
    path = tmp_path / "acme_lamp.py"
    path.write_text('''
from openavc.drivers.base import BaseDriver


def _tone():
    return {"type": "string"}


class AcmeLamp(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_lamp",
        "name": "Acme Lamp",
        "transport": "tcp",
        "commands": {
            "tint": {"label": "Tint", "params": {"color": {"type": "string", "label": "Color"}}},
            "wash": {"label": "Wash", "params": {"color": _tone()}},
        },
    }
''')
    drawn = [text for text in check_driver_file(path).warnings if "named like a color" in text]
    assert [text.split(" is ")[0] for text in drawn] == ["Command 'tint' param 'color'"]
