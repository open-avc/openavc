"""THE forms a picked color is handed to an action in.

A Color Picker sends one value, the color as a ``#RRGGBB`` code. Lights take a
color in different ways, so an action can read the same color in the form its
command wants: the code itself (``$value``), the code without its ``#``, red,
green and blue as whole numbers from 0 to 255, the same three from 0 to 1, the
three numbers in one text (``255,128,0``), or the color's place on the CIE 1931
chart, x and y. ``core/control_event.py`` hands these to a control's actions
beside ``$value``, and ``value_resolver.FIRING_CONTEXTS`` lists them for a macro
the control runs and for the IDE's picker, which chooses the form a command
takes (``pickedColorParams.ts``).
"""

from __future__ import annotations

import re
from typing import Any

_CODE = re.compile(r"#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})")

CHANNELS = ("red", "green", "blue")

#: Every name a picked color is read by, beside ``value``.
COLOR_FIELDS = ("hex", *CHANNELS, *(f"{name}_fraction" for name in CHANNELS), "rgb", "cie_x", "cie_y")

#: Linear sRGB to CIE XYZ, for the D65 white sRGB is defined with.
_TO_XYZ = (
    (0.4124, 0.3576, 0.1805),
    (0.2126, 0.7152, 0.0722),
    (0.0193, 0.1192, 0.9505),
)
#: Where that white sits. Black has no place of its own, so it reads as white.
_WHITE_XY = (0.3127, 0.329)


def _linear(level: int) -> float:
    """An sRGB level, 0 to 255, as an amount of light, 0 to 1."""
    share = level / 255
    return share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4


def _chart_xy(levels: list[int]) -> tuple[float, float]:
    """A color's x and y on the CIE 1931 chart, which say its hue and strength
    and nothing of how bright it is."""
    light = [_linear(level) for level in levels]
    xyz = [sum(share * amount for share, amount in zip(row, light, strict=True)) for row in _TO_XYZ]
    total = sum(xyz)
    return (round(xyz[0] / total, 4), round(xyz[1] / total, 4)) if total else _WHITE_XY


def color_fields(value: Any) -> dict[str, Any]:
    """Each of ``COLOR_FIELDS`` for a control's value: None for every one when
    the value is no ``#RRGGBB`` code."""
    code = _CODE.fullmatch(value) if isinstance(value, str) else None
    if code is None:
        return dict.fromkeys(COLOR_FIELDS)
    levels = [int(pair, 16) for pair in code.groups()]
    return {
        "hex": "".join(code.groups()),
        **dict(zip(CHANNELS, levels, strict=True)),
        **{f"{name}_fraction": round(level / 255, 4) for name, level in zip(CHANNELS, levels, strict=True)},
        "rgb": ",".join(str(level) for level in levels),
        **dict(zip(("cie_x", "cie_y"), _chart_xy(levels), strict=True)),
    }
