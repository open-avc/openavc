"""THE Color Picker's layout: which parts one draws, how its swatches are laid
out, and the smallest box that holds them.

A Color Picker is a header (its label and the color it shows) over up to three
parts: the color area, the brightness bar and the swatches. Each part keeps a
size of its own, so the smallest box depends on which are drawn and on the
box's shape: a box at least ``WIDE_FROM`` times wider than it is tall draws its
swatches beside the color area, any other draws them under it.

The swatches are always one line of up to four, or two lines (``swatch_grid``):
a function of how many there are and never of the room they have, because a
row that wrapped to its width would have no one smallest box.

Mirrored in two places, held to one corpus
(``tests/fixtures/color_picker_layout_cases.json``): the panel, which draws it
(``web/panel/modules/color_picker.js`` ``pickerParts`` and ``swatchGrid``), and
the Builder, which warns with it (``ui-builder/colorPickerLayout.ts``). The
numbers go to both through ``project_values_gen``. They are the sizes
``panel-elements.css`` gives the parts, and ``tests/e2e/test_control_minimums.py``
holds the sum to what a browser draws.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any, NamedTuple

#: The swatches a picker with none written draws, and a new one starts with.
DEFAULT_SWATCHES = (
    "#ff0000", "#ff8000", "#ffd000", "#00ff00", "#00ffff", "#0000ff", "#c000ff", "#ffffff",
)

#: The most swatches the Builder adds. A project holding more draws them all.
MOST_SWATCHES = 16

#: A box this many times wider than tall, inside its padding, is a wide one.
WIDE_FROM = 1.5

#: Up to this many swatches are one line; more are two.
ONE_LINE_OF = 4

PADDING_WIDTH_PX = 24.0
PADDING_HEIGHT_PX = 16.0
GAP_PX = 8.0
#: The label's line and the chip beside it: 1.2em and 2.2em of the control's text.
HEADER_HEIGHT_PX = 34.0
HEADER_WIDTH_PX = 62.0
AREA_PX = 160.0
BAR_PX = 44.0
SWATCH_PX = 44.0


class PickerParts(NamedTuple):
    """What one Color Picker draws under its header."""

    area: bool
    brightness: bool
    swatches: int
    """How many, 0 for a picker that draws none."""


def picker_parts(element: Mapping[str, Any]) -> PickerParts:
    """The parts this picker draws. One with neither swatches nor a color area
    draws the color area: there would be nothing to choose with."""
    written = element.get("swatches")
    count = len(written) if isinstance(written, list) else len(DEFAULT_SWATCHES)
    swatches = 0 if element.get("show_swatches") is False else count
    return PickerParts(
        area=element.get("show_color_area") is not False or not swatches,
        brightness=element.get("show_brightness") is True,
        swatches=swatches,
    )


def swatch_grid(parts: PickerParts, wide: bool) -> tuple[int, int]:
    """How many columns and rows the swatches are drawn in. Under a color area
    they run across, beside one they run down, and with no color area they run
    the long way of the box."""
    if not parts.swatches:
        return 0, 0
    lines = 1 if parts.swatches <= ONE_LINE_OF else 2
    along = math.ceil(parts.swatches / lines)
    across = parts.area != wide
    return (along, lines) if across else (lines, along)


def _run(count: int, size: float) -> float:
    """The length of ``count`` parts of ``size`` in a line, with the gaps between them."""
    return count * size + max(count - 1, 0) * GAP_PX


def is_wide(box_px: tuple[float, float] | None) -> bool:
    """Whether a box this size (padding included) is drawn as a wide one."""
    if box_px is None:
        return False
    width, height = box_px[0] - PADDING_WIDTH_PX, box_px[1] - PADDING_HEIGHT_PX
    return height > 0 and width / height >= WIDE_FROM


def picker_floor(parts: PickerParts, wide: bool) -> tuple[float, float]:
    """The smallest box, width and height in px, that holds these parts laid
    out as a box of this shape lays them out. A wide floor is itself wide, so a
    control given it is not laid out another way."""
    columns, rows = swatch_grid(parts, wide)
    grid = (_run(columns, SWATCH_PX), _run(rows, SWATCH_PX))
    body = [(AREA_PX, AREA_PX)] * parts.area + [(0.0, BAR_PX)] * parts.brightness
    beside = wide and parts.area and parts.swatches > 0
    if parts.swatches and not beside:
        body.append(grid)
    width = max(part[0] for part in body)
    height = sum(part[1] for part in body) + GAP_PX * (len(body) - 1)
    if beside:
        width += GAP_PX + grid[0]
        height = max(height, grid[1])
    height += HEADER_HEIGHT_PX + GAP_PX
    width = max(width, HEADER_WIDTH_PX, height * WIDE_FROM if wide else 0.0)
    return width + PADDING_WIDTH_PX, height + PADDING_HEIGHT_PX


def color_picker_table() -> dict[str, Any]:
    """The numbers the panel and the Builder read, for ``project_values_gen``."""
    return {
        "default_swatches": list(DEFAULT_SWATCHES),
        "most_swatches": MOST_SWATCHES,
        "wide_from": WIDE_FROM,
        "one_line_of": ONE_LINE_OF,
        "padding_width_px": PADDING_WIDTH_PX,
        "padding_height_px": PADDING_HEIGHT_PX,
        "gap_px": GAP_PX,
        "header_height_px": HEADER_HEIGHT_PX,
        "header_width_px": HEADER_WIDTH_PX,
        "area_px": AREA_PX,
        "bar_px": BAR_PX,
        "swatch_px": SWATCH_PX,
    }
