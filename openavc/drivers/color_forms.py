"""THE conversion of a color into the form a device takes it in.

A color is one value everywhere in the platform: a ``#RRGGBB`` code, whether a
Color Picker sends it, a macro or a variable holds it, or a script, the REST
API or the AI assistant gives it. Lights take a color in different ways, so a
driver says how with ``color_form`` on the command parameter
(``spec.COLOR_FORMS``), and :func:`declared_color` hands the parameter the
color in that form. The one gate every command passes
(``param_validation.normalize_and_validate_command_params``) asks it before it
checks the value, so no caller, and no driver, converts a color itself, and a
driver that changes its form breaks no project.

A value that is no code is left as it was given: a level typed as a number, or
text in the device's own form, still goes through as it always has.

Pure: standard library, the ``spec`` table and the usable-number rule only.
"""

from __future__ import annotations

import colorsys
import re
from typing import Any

from openavc.drivers.spec import COLOR_CHART_FORMS, COLOR_LEVEL_FORMS, COLOR_TEXT_FORMS
from openavc.drivers.usable_number import number_value

_CODE = re.compile(r"#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})")

#: Linear sRGB to CIE XYZ, for the D65 white sRGB is defined with.
_TO_XYZ = (
    (0.4124, 0.3576, 0.1805),
    (0.2126, 0.7152, 0.0722),
    (0.0193, 0.1192, 0.9505),
)
#: Where that white sits. Black has no place of its own, so it reads as white.
_WHITE_XY = (0.3127, 0.329)

Levels = tuple[int, int, int]


def color_levels(value: Any) -> Levels | None:
    """A ``#RRGGBB`` code's red, green and blue, 0 to 255; None for anything else."""
    code = _CODE.fullmatch(value) if isinstance(value, str) else None
    if code is None:
        return None
    red, green, blue = (int(pair, 16) for pair in code.groups())
    return red, green, blue


def _linear(level: int) -> float:
    """An sRGB level, 0 to 255, as an amount of light, 0 to 1."""
    share = level / 255
    return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4


def chart_xy(levels: Levels) -> tuple[float, float]:
    """A color's x and y on the CIE 1931 chart, which say its hue and strength
    and nothing of how bright it is."""
    light = [_linear(level) for level in levels]
    xyz = [sum(share * amount for share, amount in zip(row, light, strict=True)) for row in _TO_XYZ]
    total = sum(xyz)
    return (round(xyz[0] / total, 4), round(xyz[1] / total, 4)) if total else _WHITE_XY


def _shares(levels: Levels) -> dict[str, float]:
    """How much of each part the color has, 0 to 1. A gray has no hue, so it
    reads as red's, and no saturation."""
    red, green, blue = (level / 255 for level in levels)
    parts = (red, green, blue, *colorsys.rgb_to_hsv(red, green, blue))
    return dict(zip(COLOR_LEVEL_FORMS, parts, strict=True))


def _placed(share: float, pdef: dict[str, Any]) -> int | float | None:
    """A share, 0 to 1, as the level at that place between the parameter's
    ``min`` and ``max``: half is 128 on 0 to 255, 50 on 0 to 100, 0.5 on 0 to 1.
    None without both: the driver check refuses that, but a file written by
    hand can still load."""
    low, high = number_value(pdef.get("min")), number_value(pdef.get("max"))
    if low is None or high is None:
        return None
    level = low + share * (high - low)
    return round(level) if pdef.get("type") == "integer" else round(level, 4)


def color_text(levels: Levels, form: str) -> str:
    """The color as text: ``#FF8000`` (``code``), ``FF8000`` (``hex``) or
    ``255,128,0`` (``rgb``)."""
    if form == "rgb":
        return ",".join(map(str, levels))
    code = "".join(f"{level:02X}" for level in levels)
    return f"#{code}" if form == "code" else code


def declared_color(pdef: dict[str, Any], value: Any) -> Any:
    """``value`` as the parameter takes a color, when the parameter declares a
    ``color_form`` and the value is a ``#RRGGBB`` code; else ``value`` as given."""
    form = pdef.get("color_form")
    levels = color_levels(value) if isinstance(form, str) else None
    if levels is None:
        return value
    if form in COLOR_LEVEL_FORMS:
        placed = _placed(_shares(levels)[form], pdef)
        return value if placed is None else placed
    if form in COLOR_CHART_FORMS:
        return chart_xy(levels)[COLOR_CHART_FORMS.index(form)]
    return color_text(levels, form) if form in COLOR_TEXT_FORMS else value
