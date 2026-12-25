"""THE page-review check for a Color Picker whose dimmer is connected to nothing
anybody can move.

A picker's brightness bar runs the light's own dimmer while
``show.brightness`` or ``do.brightness`` is set, and both do nothing without
the bar (``show_brightness``): the panel reads neither (``runsDimmer`` in
``web/panel/modules/color_picker.js``). A picker written that way looks
finished and cannot dim its light.

Mirrored by the Builder's ``reviewColorPicker.ts``, message for message
(``tests/test_ui_review_parity.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openavc.ui.review_finding import Finding

KIND = "brightness_bar_off"


def _connected(element: Mapping[str, Any]) -> list[str]:
    """The halves of the brightness bar's connection that are written."""
    bindings = element.get("bindings")
    halves = bindings if isinstance(bindings, Mapping) else {}
    written = []
    for half in ("show", "do"):
        slots = halves.get(half)
        if isinstance(slots, Mapping) and slots.get("brightness"):
            written.append(f"{half}.brightness")
    return written


def color_picker_findings(element: Mapping[str, Any]) -> list[Finding]:
    """A dimmer connected to a brightness bar the picker does not draw."""
    if element.get("type") != "color_picker" or element.get("show_brightness") is True:
        return []
    written = " and ".join(_connected(element))
    if not written:
        return []
    el_id = str(element.get("id", "?"))
    return [Finding(
        el_id, KIND,
        f"{el_id} (color_picker) has {written}, but its brightness bar is off, so nobody can see "
        f"or change the light's brightness on it. Set show_brightness to true, or remove {written}.",
    )]
