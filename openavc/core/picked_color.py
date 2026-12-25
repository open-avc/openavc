"""Every form a picked color is handed to an action in.

A Color Picker sends one value, the color as a ``#RRGGBB`` code (``$value``),
and a command whose driver declares how it takes a color is handed it that way
(``color_form``, ``drivers/color_forms.py``). These are for everything else: a
command whose driver declares nothing, an event, a script function, or a macro
step that wants one part of the color. ``core/control_event.py`` hands them to
a control's actions beside ``$value``, and ``value_resolver.FIRING_CONTEXTS``
lists them for a macro the control runs and for the IDE's ``$`` list.
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.color_forms import chart_xy, color_levels, color_text
from openavc.drivers.spec import COLOR_CHART_FORMS

#: The parts of a color a picker counts from 0 to 255.
CHANNELS = ("red", "green", "blue")

#: Every name a picked color is read by, beside ``value``.
COLOR_FIELDS = ("hex", *CHANNELS, *(f"{name}_fraction" for name in CHANNELS), "rgb", *COLOR_CHART_FORMS)


def color_fields(value: Any) -> dict[str, Any]:
    """Each of ``COLOR_FIELDS`` for a control's value: None for every one when
    the value is no ``#RRGGBB`` code."""
    levels = color_levels(value)
    if levels is None:
        return dict.fromkeys(COLOR_FIELDS)
    return {
        "hex": color_text(levels, "hex"),
        **dict(zip(CHANNELS, levels, strict=True)),
        **{f"{name}_fraction": round(level / 255, 4) for name, level in zip(CHANNELS, levels, strict=True)},
        "rgb": color_text(levels, "rgb"),
        **dict(zip(COLOR_CHART_FORMS, chart_xy(levels), strict=True)),
    }
