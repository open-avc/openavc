"""THE forms a picked color is handed to an action in.

A Color Picker sends one value, the color as a ``#RRGGBB`` code. Lights take a
color in different ways, so an action can read the same color in the form its
command wants: the code itself (``$value``), red, green and blue as whole
numbers from 0 to 255, the same three from 0 to 1, or the three numbers in one
text (``255,128,0``). ``core/control_event.py`` hands these to a control's actions
beside ``$value``, and ``value_resolver.FIRING_CONTEXTS`` lists them for a macro
the control runs and for the IDE's picker.
"""

from __future__ import annotations

import re
from typing import Any

_CODE = re.compile(r"#([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})([0-9A-Fa-f]{2})")

CHANNELS = ("red", "green", "blue")

#: Every name a picked color is read by, beside ``value``.
COLOR_FIELDS = (*CHANNELS, *(f"{name}_fraction" for name in CHANNELS), "rgb")


def color_fields(value: Any) -> dict[str, Any]:
    """Each of ``COLOR_FIELDS`` for a control's value: None for every one when
    the value is no ``#RRGGBB`` code."""
    code = _CODE.fullmatch(value) if isinstance(value, str) else None
    if code is None:
        return dict.fromkeys(COLOR_FIELDS)
    levels = [int(pair, 16) for pair in code.groups()]
    return {
        **dict(zip(CHANNELS, levels, strict=True)),
        **{f"{name}_fraction": round(level / 255, 4) for name, level in zip(CHANNELS, levels, strict=True)},
        "rgb": ",".join(str(level) for level in levels),
    }
