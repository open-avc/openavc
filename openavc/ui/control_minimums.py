"""The smallest box each control can be drawn in, and what breaks below it.

A panel element's geometry is a percentage of its parent. A percentage box can
be arbitrarily small, but several controls contain parts that are a fixed
number of pixels and do not shrink -- a status LED's dot is 20px whatever the
box says. Give one 3% of a 1280px page and the dot has 38px to live in with
8px of gap; give it 2% and the caption has negative room. Nothing anywhere
recorded that, so nothing could warn about it.

This module records it once. `minimum_box` answers "how small can this get",
`fixed_internals` answers "and what is it that doesn't fit", so a warning can
name the part rather than just assert a number.

Where the numbers come from
---------------------------
Measured, not derived. Each one is the smallest box in which the named parts
still hold their size, found by binary search against a real browser rendering
the real ``panel.js`` with the real stylesheets. Arithmetic from the CSS was
tried first and is not trustworthy on its own: padding, gaps and flex
behaviour compose in ways that do not add up by hand, and three of the numbers
below live in ``panel.js`` rather than in any stylesheet.

``tests/e2e/test_control_minimums.py`` re-measures every entry and fails if a
box no longer holds, and also fails if a box comfortably smaller still holds --
a pixel less on height, a few on width (the tolerances are at the end of the
next section) -- which is what keeps these tight rather than merely safe as the
panel styling changes. Without that second half they would rot into round
numbers nobody trusts.

When two machines disagree
--------------------------
Several of these floors are text-driven: a keypad key is as wide as the glyph
on it needs, and a glyph is not the same width in every font. So the same
control can measure differently on macOS, on Linux and on Windows, and there
is no single true answer to record.

**The number here is the largest of the machines it has been measured on.** A
panel is drawn on whatever the room has -- an iPad as readily as the Linux box
the browser suite happens to run on -- and one project opens on all of them, so
a floor that is only true on the machine that recorded it is not a floor. Being
two pixels generous makes the review refuse a layout that would have rendered,
and it says which control and by how much; being two pixels short draws a broken
control on the device it was short for and says nothing at all. So where they
disagree the larger wins.

That disagreement is about WIDTH, never height. Every line of text on the
panel has a numeric line height (``line-height: 1.2`` on the panel's body in
panel.css, which its buttons, dropdowns and text boxes inherit), so a line box
is the same height whatever font draws the text in it, and so is every height
below. Each was measured in five places and came out the same to the pixel in
all of them, as did every matrix the browser suite checks: macOS with its
default face, and with Hiragino Sans and with PingFang SC forced (two CJK
faces); and the Playwright Linux image with DejaVu Sans installed, which
reproduces the ubuntu runner the suite runs on in CI, and bare, where the only
face is WenQuanYi Zen Hei, a CJK one. A line used to be ``normal``, which takes
its height from the font's own metrics, so the heights here carried a pixel or
two of allowance for the machines whose default face drew a taller line, and a
CJK default needed 5 to 13px more than any of them. Those allowances are gone:
every height below is the measured one, and none is marked.

The widths still differ, because a glyph is as wide as its font draws it.
``fader``'s 88 is two over what all five of those need; it dates from when the
panel's text default moved and the floors were re-measured on a Windows box,
and only the keypad's width has been measured there since. ``keypad``'s 101 is
the C key's glyph in the panel's own face: 101 to the whole pixel on Windows,
99.25 on macOS's default (in Chromium and in WebKit) and with DejaVu Sans,
99.75 in PingFang SC, 95 in WenQuanYi Zen Hei. It is short for one, Hiragino
Sans forced on macOS, whose C needs 104. Its keys drew in the browser's face
for a form control (Arial, Liberation Sans on Linux) until panel.css set them
to inherit the panel's, which is why the keypad moved and its neighbours did
not, and why it now follows a theme's font family too. Re-measuring a width
locally and tightening it to what came back is how it goes short again -- the
machine that needs the extra pixel is not the one you are on, and it will not
be the one that notices.

What stops "largest" from sliding into "add ten and stop thinking" is the
tightness half of the e2e test, which has one tolerance per axis.
``WIDTH_TIGHTNESS_SLACK_PX`` covers the width disagreement actually measured
between machines and fails on anything wider. ``HEIGHT_TIGHTNESS_SLACK_PX`` is
one pixel, and covers no machine at all: the matrix's check compares scroll
sizes, which are whole pixels, so it lets a box under a pixel short pass. That
is also why raising one of these numbers does not need every platform
re-measured by hand -- the suite's other half will say so on whichever machine
runs it.

What is deliberately NOT here
-----------------------------
Intrinsic content -- how wide a caption is, whether a button's label wraps.
That depends on the string and the theme's font, it is unbounded, and no
minimum box can express it. A control too small for its TEXT degrades (the
caption drops, the scale hides); a control too small for its FIXED INTERNALS
is simply broken. Only the second is a minimum.

Two kinds of number live here, and the difference matters when one changes:

  * declared    the size is a constant in the stylesheet or the renderer:
                the 20px dot, the 44px fader handle, the 2px meter segment. These move only when someone edits
                that constant.
  * font-driven the size falls out of the panel's text default plus padding:
                a keypad key, a select's native control, a fader's scale
                column, a matrix tile. That default is one token,
                ``--panel-font-size`` in panel-elements.css, and every text
                inside a control is em of it, so there is no declared floor
                for these: the value below is what the default produces at the
                panel's line height, in the default theme's font family. They
                are still here -- a keypad is the second-largest trap on the
                list and leaving it out would be worse -- but an element's own
                ``font_size``, a change to the token or to the line height, or
                (on width only) a theme's font family moves them, and the test
                is what catches that rather than a promise in a comment.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.project_loader import style_is_blank
from openavc.ui.color_picker import (
    AREA_PX,
    BAR_PX,
    SWATCH_PX,
    PickerParts,
    is_wide,
    picker_floor,
    picker_parts,
)
from openavc.ui.live_names import live_name_key
from openavc.ui.matrix_model import axis_count, whole_count

# The panel's rem base: `style` measurements are px / 14 (project format 0.8.0).
REM_BASE_PX = 14.0

# Half a pixel: two sizes this close draw as the same size. A box this close
# under its floor is not short of it, and a floor or a measurement this close
# over its container still fits. The floor test here and the page review's
# container blame, remedy and font-size check read this one number, on both
# sides: the Builder gets it through minimums_gen.
PIXEL_SLACK = 0.5

# The screen every percentage is reasoned about against. Matches TOUCH_REFERENCE
# in the Builder (openavc/web/programmer/src/components/ui-builder/touchTarget.ts),
# measured against real panel diagonals rather than chosen.
REFERENCE_WIDTH_PX = 1280
REFERENCE_HEIGHT_PX = 800

# The same screen, turned. A portrait layout is not a different panel -- it is
# this glass on its side -- so the pixels are the landscape pair swapped rather
# than a second measurement. The Builder's canvas already reasons this way
# (`presetForOrientation`), and what does NOT swap is the density: rotating a
# tablet does not change its DPI, so TOUCH_PX_PER_INCH stays as it is and the
# finger rule means the same thing either way round.
PORTRAIT_WIDTH_PX = REFERENCE_HEIGHT_PX
PORTRAIT_HEIGHT_PX = REFERENCE_WIDTH_PX


def reference_box(orientation: str = "landscape") -> tuple[int, int]:
    """The screen a percentage is measured against, this way round.

    Everything that turns a percentage into pixels asks here. It exists because
    the review used to measure a portrait page against 1280x800 unconditionally
    -- 60% too generous on width and correspondingly too strict on height, and
    it failed toward ACCEPTING, so a control genuinely too narrow to touch came
    back clean on every surface at once.
    """
    if str(orientation).lower() == "portrait":
        return PORTRAIT_WIDTH_PX, PORTRAIT_HEIGHT_PX
    return REFERENCE_WIDTH_PX, REFERENCE_HEIGHT_PX


@dataclass(frozen=True)
class FixedInternal:
    """A part of a control that does not shrink when the box does."""

    part: str
    """The rendered class, so a warning can say which piece is being crushed."""

    width_px: float | None
    height_px: float | None
    origin: str
    """`declared` or `font-driven` -- see the module docstring."""

    source: str
    """Where the number actually lives, so the next reader can go check it."""


@dataclass(frozen=True)
class MinimumBox:
    width_px: float
    height_px: float
    internals: tuple[FixedInternal, ...]

    def short_axes(self, width_px: float, height_px: float) -> list[tuple[str, float, float]]:
        """Each axis a box this size is drawn short of the floor on, as ``(axis, needs_px, has_px)``.

        Width first. ``PIXEL_SLACK`` of slack, so a box that rounds to its floor
        is not short. The reasons below, and the page review's container blame and
        remedy, all read the shortfall from here.
        """
        drawn = (("width", self.width_px, width_px), ("height", self.height_px, height_px))
        return [(axis, needs, has) for axis, needs, has in drawn if has + PIXEL_SLACK < needs]

    def starves(self, width_px: float, height_px: float) -> list[str]:
        """Why this box is too small. Empty when it fits.

        Reported per axis with the numbers in it, because "too small" on its
        own is not something an author or a model can act on.
        """
        return [
            f"{has:.0f}px {_EXTENT[axis]}, needs {needs:.0f}px{_blame(self.internals, axis)}"
            for axis, needs, has in self.short_axes(width_px, height_px)
        ]


#: How a sentence says a size on each axis.
_EXTENT = {"width": "wide", "height": "tall"}


def _blame(internals: tuple[FixedInternal, ...], axis: str) -> str:
    parts = [
        f"{i.part} is {getattr(i, f'{axis}_px'):.0f}px"
        for i in internals
        if getattr(i, f"{axis}_px")
    ]
    return f" ({', '.join(parts)})" if parts else ""


# --- The internals, one entry per part that does not shrink -----------------

_DOT = FixedInternal("led-dot", 20, 20, "declared", "panel-elements.css .led-dot 1.4286rem")
_HANDLE = FixedInternal("fader-handle", 44, 44, "declared", "panel-elements.css .fader-handle 3.1429rem")
_SCALE = FixedInternal("fader-scale", 42, None, "font-driven", "panel-elements.css .fader-scale 1.5em of the fader's text")
_SCALE_ROW = FixedInternal("fader-scale", None, 35, "font-driven", "panel-elements.css .panel-fader.horizontal .fader-scale 1.25em of the fader's text")
_SEGMENT = FixedInternal("meter-segment", None, 2, "declared", "panel-elements.css .meter-segment min-height")
_SEGMENT_ACROSS = FixedInternal("meter-segment", 2, None, "declared", "panel-elements.css .meter-segment min-width")
_KEY = FixedInternal("keypad-key", None, 36, "font-driven", "panel-elements.css .keypad-key min-height 2.5714rem; its text is 1.2857em of the keypad's")
_CONTROL = FixedInternal("native control", None, 47.6, "font-driven", "panel-elements.css select/input padding + one line of the element's text")


def _picker_internals(parts: PickerParts) -> tuple[FixedInternal, ...]:
    """The parts of a Color Picker that keep their size, of those it draws."""
    source = "panel-elements.css .panel-color-picker, ui/color_picker.py"
    drawn = (
        (parts.area, "color area", AREA_PX, AREA_PX),
        (parts.brightness, "brightness bar", None, BAR_PX),
        (parts.swatches > 0, "swatch", SWATCH_PX, SWATCH_PX),
    )
    return tuple(
        FixedInternal(part, width, height, "declared", source)
        for shown, part, width, height in drawn if shown
    )


def _has_caption(element: Mapping[str, Any]) -> bool:
    """Whether this element draws text beside its control.

    Its ``label`` does, and so does a live name (``show.label``), whose caption
    comes up once there is a name: its room counts before there is one, so
    nothing moves or is cut off when it arrives. Nothing else does, which is
    what ``HONORED_SHOW_SLOTS`` records (a status LED renders ``show.look``,
    not ``show.value``).

    This used to count a bound ``show.value`` too, on the reasoning that the
    caption "is rendered either way". It is not: the review would widen the
    floor by 9px to hold text the renderer never draws, while separately warning
    that the very same binding is inert. It also honoured ``show.text``, which
    is not a slot in the binding model at all (``value``, ``look``, ``items``,
    ``visible_when``) -- a guard on a field the schema cannot express.
    """
    return bool((element.get("label") or "").strip() or live_name_key(element.get("bindings")))


@dataclass(frozen=True)
class RepeatedInternal:
    """A part drawn once per item the element's config asks for.

    The matrix is the type this exists for: a crosspoint grid is one column per
    source by one row per destination, of a cell that does not shrink, so its
    floor is a line rather than a point. Measured slope is exactly
    ``size_px + gap_px`` on both axes across 2, 3, 4, 5, 6, 8, 12 and 16, and it
    stays exact when the cell is authored to another size.
    """

    part: str
    size_px: float
    gap_px: float
    """The gap after each item. Slope is size + gap, not size."""

    count_key: str
    count_in: str
    """The element property the count is read from (``matrix_config``).

    ``count_key`` names either a number or a LIST of the things being counted.
    A matrix says it the second way -- ``sources`` and ``destinations`` are the
    entries themselves, written out or generated -- so the count is however many
    that resolves to, which is what makes a subset of a frame's ports sizeable.
    """

    default_count: int
    axis: str
    """``width`` or ``height``."""

    size_property: str = ""
    """A key in ``element.style`` (in rem) that overrides ``size_px``."""

    origin: str = "declared"
    source: str = ""

    layout: str = "linear"
    """How the count becomes a number of parts along this axis.

    ``linear`` is one part per item: a crosspoint grid's columns are its
    sources and its rows are its destinations, and a list's rows are its
    destinations. Two axes, each counting its own list.

    ``grid_columns`` / ``grid_rows`` are the tiles style, where ONE list fills
    BOTH axes -- eight destinations are four across and two down. The shape has
    to be a function of the count rather than of the box, because a floor is a
    rectangle: a wall that reflowed to whatever width it was given would have no
    single smallest box, and publishing the one-column corner of that curve
    would tell an author their eight tiles need 576px of height when they draw
    perfectly in 179. So the renderer commits to the same shape this does.
    """


#: Every condition a ConditionalPart may name. A closed set on purpose: each one
#: is mirrored in TypeScript (``partIsPresent`` in the Builder's
#: controlMinimums.ts), so it is four cases in two languages rather than an
#: expression language in either.
CONDITIONS = ("label", "presets", "lock_column", "mute_column")

#: Every layout a RepeatedInternal may name, closed for the same reason.
LAYOUTS = ("linear", "grid_columns", "grid_rows")


def tile_grid_shape(count: int, orientation: str = "landscape") -> tuple[int, int]:
    """How many columns and rows a wall of ``count`` tiles is drawn in.

    From the square root, so the wall matches the shape of the screen it is on:
    wider than it is tall in landscape, taller than it is wide in portrait.
    Eight tiles are four across and two down on a landscape panel, and two
    across and four down on a portrait one; sixteen are four and four either
    way; seven are four and two with a gap, or two and four with a gap.

    The rule reads as "wide" but has never been about width. It is about a
    destination's name being readable across a room, and matching the box is
    what achieves that -- on an 800px-wide portrait panel, eight tiles four
    across is 200px a tile where two across is 400px, so keeping the landscape
    shape there produces the exact outcome this rule exists to prevent.

    The load-bearing property is unchanged: the shape is still a PURE FUNCTION,
    of (count, orientation) rather than of (count), and still never of the box.
    A wall that reflowed to whatever width it was given would have no single
    smallest box, so no floor could be stated for it -- and the one-column
    corner of that curve, the only rectangle publishable for one, tells an
    author their eight tiles need 576px of height when they draw perfectly in
    179. Orientation is knowable without measuring the box, which is what keeps
    the floor from depending on the box it is judging.

    Mirrored in the panel's ``modules/matrix.js`` (which draws it) and in the Builder's
    ``controlMinimums.ts`` (which mirrors this file). All three have to agree
    or the floor is for a shape nothing renders.
    """
    if count <= 0:
        return 0, 0
    root = max(1, int(math.isqrt(count)))
    if str(orientation).lower() == "portrait":
        return root, math.ceil(count / root)
    return math.ceil(count / root), root


@dataclass(frozen=True)
class ConditionalPart:
    """Chrome that is there or not, depending on how the element is configured.

    Not an internal being crushed -- a part that either takes room or does not,
    so it moves the floor without ever being what a starvation warning blames.
    The lock column is the one that matters most: it is on by default and costs
    a whole cell's width, so a floor that ignored it overstated every matrix
    that turns it off by 45px.
    """

    part: str
    axis: str
    size_px: float
    when: str
    """One of ``CONDITIONS``."""

    origin: str = "declared"
    source: str = ""


@dataclass(frozen=True)
class ScalingInternal:
    """An internal whose size is authored rather than fixed.

    Three of these exist. Each defaults to 44px and is overridable per element
    (and, for the thumb, per theme), so the floor is a function rather than a
    number. The coefficients are measured: slope was exactly 1.0 on both axes
    for the slider and on height only for the list, across 44 / 66 / 88.
    """

    part: str
    property: str
    default_px: float
    width_coefficient: float
    height_coefficient: float
    source: str
    from_theme: bool = False


@dataclass(frozen=True)
class MinimumRule:
    """How one type's floor is computed. The single source both sides read."""

    base_width_px: float
    base_height_px: float
    internals: tuple[FixedInternal, ...] = ()
    scales_with: ScalingInternal | None = None
    caption_width_bonus_px: float = 0.0
    repeated: tuple[RepeatedInternal, ...] = ()
    conditionals: tuple[ConditionalPart, ...] = ()
    style_property: str = ""
    """An element property that picks a different rule -- ``matrix_style``, or
    the ``orientation`` of a control that can be turned.

    The rule carrying this IS the default style, so a matrix that says nothing
    gets the crosspoint numbers, exactly as the panel's matrix (``modules/matrix.js``) does. ``styles``
    holds only the alternatives.
    """

    styles: Mapping[str, MinimumRule] = field(default_factory=dict)
    style_default: str = ""
    """What the style this rule IS is called, for anything that has to name it."""

    note: str = ""


# --- The matrix, whose floor is the one that is a line rather than a point ---
#
# It used to be recorded as a constant 278x236 for every matrix ever authored,
# with a note saying the constant was deliberate: .matrix-scroll scrolls, so a
# 16x16 in a 278px box "held" in the sense that nothing was crushed -- it just
# showed a corner of itself. That reading made the floor useless for the thing
# a floor is for. An 8x8 needs 432x429 and a 16x16 needs 792x789, and the
# editor silently accepted either in a quarter of the room.
#
# Both styles measure exactly linear in their counts (2, 3, 4, 5, 6, 8, 12, 16
# each, plus the off-diagonal 8x2, 2x8 and 16x4 to prove the axes are
# independent), and stay exact when the cell is authored to another size.
#
# What the floor holds is every crosspoint, at the finger rule, visible without
# scrolling -- which is what nothing anywhere could say before -- plus enough of
# the destination-name column and the column-number row to read them.
#
# What it does NOT hold is the WHOLE of a destination name. That column keeps a
# declared 80px and grows to the longest name when there is room; past 80px the
# name ellipsises. A floor that held any name anyone typed would be a floor
# whose value is whatever somebody typed, and this module does not size text.
# The legend's source names are the same bargain on the other axis: the strip
# is one row tall whatever the names are, and scrolls sideways.
_MATRIX_LIST = MinimumRule(
    148, 9,
    # A row is its dropdown: one line of 0.9em of the matrix's text at the
    # panel's 1.2 line height, plus padding and border, 44.24 at the default
    # text size. Recorded as the 44.25 the floors measure rather than rounded:
    # at 44, sixteen rows come out 3.75px short and the last one is cut.
    (FixedInternal("matrix-list-row", None, 44.25, "font-driven",
                   "panel-elements.css .matrix-list-select padding + one line of 0.9em of the matrix's text"),),
    repeated=(
        RepeatedInternal(
            "matrix-list-row", 44.25, 6, "destinations", "matrix_config", 0, "height",
            origin="font-driven",
            source="panel-elements.css .matrix-list gap 0.4286rem + row height",
        ),
    ),
    conditionals=(
        ConditionalPart("matrix-label", "height", 40, "label", "font-driven",
                        "panel-elements.css .panel-matrix gap + .matrix-label line box"),
        ConditionalPart("matrix-presets", "height", 50, "presets", "font-driven",
                        "panel-elements.css .matrix-presets padding + .matrix-preset-btn"),
        ConditionalPart("matrix-lock-btn", "width", 49, "lock_column", "font-driven",
                        "panel-elements.css .matrix-lock-btn + .matrix-list-row gap"),
        ConditionalPart("matrix-mute-btn", "width", 37, "mute_column", "font-driven",
                        "panel-elements.css .matrix-mute-btn + .matrix-list-row gap"),
    ),
    note="A list matrix is one dropdown per destination, so its width does not "
         "move with the input count at all -- sixteen sources are sixteen "
         "options, not sixteen columns. Recording the crosspoint floor for both "
         "styles is what the old constant did, and it told a 16-input list it "
         "needed 792px when it needs 180. The lock and mute buttons differ in "
         "width here because they are glyphs rather than grid tracks, and an "
         "unlock glyph is wider than an M.",
)

_MATRIX_TILES = MinimumRule(
    # 16 of each axis is the element's own padding, less the one gap the slope
    # over-counts: n tiles have n-1 gaps between them and the slope below is
    # (tile + gap) per tile, exactly as the crosspoint rule's 95 and 63 absorb
    # the same off-by-one. Everything else is tiles -- the lock and mute live
    # INSIDE a tile as glyphs rather than taking a column, so neither is a
    # conditional here.
    10, 10,
    # A tile's floor is em of the matrix's text (modules/matrix.js), because a tile is
    # two lines of that text: 4.2857em by 3.25em, which at the default text
    # size is the 120x91 recorded here.
    (FixedInternal("matrix-tile", 120, 91, "font-driven",
                   "modules/matrix.js MATRIX_TILE_MIN_W_EM / MATRIX_TILE_MIN_H_EM at the default text size"),),
    repeated=(
        RepeatedInternal(
            "matrix-tile", 120, 6, "destinations", "matrix_config", 0, "width",
            origin="font-driven",
            source="modules/matrix.js MATRIX_TILE_MIN_W_EM + .matrix-tiles gap",
            layout="grid_columns",
        ),
        RepeatedInternal(
            "matrix-tile", 91, 6, "destinations", "matrix_config", 0, "height",
            origin="font-driven",
            source="modules/matrix.js MATRIX_TILE_MIN_H_EM + .matrix-tiles gap",
            layout="grid_rows",
        ),
    ),
    conditionals=(
        ConditionalPart("matrix-label", "height", 40, "label", "font-driven",
                        "panel-elements.css .panel-matrix gap + .matrix-label line box"),
        ConditionalPart("matrix-presets", "height", 50, "presets", "font-driven",
                        "panel-elements.css .matrix-presets padding + .matrix-preset-btn"),
    ),
    note="ONE list across both axes: a tile per destination, and the sources "
         "are not on the wall at all -- they are the chooser a tile opens, "
         "which is drawn over the panel and so has no floor here. The shape is "
         "a function of the count (tile_grid_shape), not of the box, because a "
         "floor is a rectangle and a wall that reflowed to any width would have "
         "no smallest one. What the tile holds is its destination's name, the "
         "name of what is routed to it in large type, and room for a finger; "
         "what it does not hold is the WHOLE of either name, for the same "
         "reason nothing else here sizes text.",
)

_MATRIX_CROSSPOINT = MinimumRule(
    # 95 of that width is the element's padding, the grid gaps and the 80px
    # destination-name column (modules/matrix.js MATRIX_LABEL_MIN_PX); 84 of the height
    # is padding, gaps, the column-number row and the one-line source legend.
    # The name column and the number row's floor are DECLARED rather than left
    # to their content, and for the same reason: .matrix-header sets
    # `overflow: hidden`, which makes a grid track's min-content ZERO. The name
    # column started at its 12px of padding and then took an equal share of the
    # spare room alongside eight cell tracks -- so "Main LCD" drew as "M" even
    # in a box with room to spare -- and the number row compressed to 8px and
    # cut the digits in half at exactly the size this file calls the minimum.
    # The number row (min-height max(1.7857rem, 1.25em), 30px at the default
    # text) and the legend (33px at it) are what the text default moves.
    95, 84,
    (FixedInternal("matrix-cell", 44, 44, "declared", "modules/matrix.js MATRIX_CELL_MIN_PX"),),
    repeated=(
        RepeatedInternal(
            "matrix-cell", 44, 1, "sources", "matrix_config", 0, "width",
            size_property="cell_size",
            source="modules/matrix.js MATRIX_CELL_MIN_PX + .matrix-grid gap 1px",
        ),
        RepeatedInternal(
            "matrix-cell", 44, 1, "destinations", "matrix_config", 0, "height",
            size_property="cell_size",
            source="modules/matrix.js MATRIX_CELL_MIN_PX + .matrix-grid gap 1px",
        ),
    ),
    conditionals=(
        ConditionalPart("matrix-label", "height", 40, "label", "font-driven",
                        "panel-elements.css .panel-matrix gap + .matrix-label line box"),
        ConditionalPart("matrix-presets", "height", 50, "presets", "font-driven",
                        "panel-elements.css .matrix-presets padding + .matrix-preset-btn"),
        ConditionalPart("lock column", "width", 45, "lock_column", "declared",
                        "modules/matrix.js sizeGrid extraColDefs + .matrix-grid gap"),
        ConditionalPart("mute column", "width", 45, "mute_column", "declared",
                        "modules/matrix.js sizeGrid extraColDefs + .matrix-grid gap"),
    ),
    style_property="matrix_style",
    styles={"list": _MATRIX_LIST, "tiles": _MATRIX_TILES},
    style_default="crosspoint",
    note="A function of the counts, which is the whole point of it: 95 + "
         "sources x (cell + 1) wide, 84 + destinations x (cell + 1) tall, plus "
         "the lock and mute columns and the element's own label row. The cell is "
         "44 -- the touch floor it will not go below, whatever room it is "
         "given -- unless style.cell_size authors another size, in which case "
         "the slope moves with it and stays exact. Everything that is TEXT is "
         "declared rather than measured from the text: the name column keeps "
         "80px and ellipsises past it, the source legend is one strip that "
         "scrolls sideways rather than a block that wraps, and so is the preset "
         "bar. Otherwise every one of them would put somebody's typing in this "
         "number.",
)

_THUMB = ScalingInternal(
    "slider thumb", "thumb_size", 44.0, 1.0, 1.0,
    "panel.js:1696 / --thumb-size (a ::-webkit-slider-thumb pseudo-element)",
    from_theme=True,
)

# The whole table. Everything below is interpretation of these rows, and the
# generated TypeScript is a serialisation of them, so the two surfaces cannot
# hold different numbers.
RULES: dict[str, MinimumRule] = {
    "status_led": MinimumRule(
        20, 20, (_DOT,),
        caption_width_bonus_px=9,
        note="Dot is 20 and never shrinks. A caption adds an 8px gap plus a "
             "sliver of text, so a labelled LED needs 29 before any of the "
             "caption is legible; how much more is content, not a minimum.",
    ),
    "fader": MinimumRule(
        88, 175, (_HANDLE, _SCALE),
        style_property="orientation",
        styles={"horizontal": MinimumRule(96, 166, (_HANDLE, _SCALE_ROW))},
        style_default="vertical",
    ),
    # Upright, nothing but the thumb needs width; lying down, the thumb needs
    # travel beside it.
    "slider": MinimumRule(
        24, 54,
        scales_with=_THUMB,
        style_property="orientation",
        styles={"vertical": MinimumRule(0, 54, scales_with=_THUMB)},
        style_default="horizontal",
    ),
    "list": MinimumRule(
        28, 50,
        scales_with=ScalingInternal(
            "list-item", "item_height", 44.0, 0.0, 1.0, "panel.js:2099 item_height",
        ),
        note="Row height does not change how wide a list has to be.",
    ),
    "matrix": _MATRIX_CROSSPOINT,
    "level_meter": MinimumRule(
        13, 97, (_SEGMENT,),
        style_property="orientation",
        styles={"horizontal": MinimumRule(59, 13, (_SEGMENT_ACROSS,), caption_width_bonus_px=20)},
        style_default="vertical",
    ),
    "keypad": MinimumRule(
        101, 268, (_KEY,),
        note="101 wide, which is what Windows needs; macOS and the ubuntu CI "
             "runner need 100. The columns are the C key's glyph, a digit's, "
             "and the enter key's arrow, an icon of fixed em size. The arrow "
             "used to be a font's return symbol, which few fonts carry, so "
             "each machine drew a different stand-in at a different width and "
             "this floor ran from 98 to 110. 268 tall "
             "on every machine measured: the label and the display are a line "
             "each, and a line is the panel's 1.2 whatever the font.",
    ),
    # The picker nothing was written for, in a box that is not wide. What it
    # needs moves with the parts it draws and the shape of its box, so
    # minimum_box asks ui/color_picker.py rather than adding these up.
    "color_picker": MinimumRule(
        *picker_floor(picker_parts({}), wide=False),
        _picker_internals(picker_parts({})),
        note="A wide box draws its swatches beside the color area, so it needs "
             "less height and more width.",
    ),
    "select": MinimumRule(44, 86, (_CONTROL,)),
    "text_input": MinimumRule(44, 86, (_CONTROL,)),
}


def _scaled_px(
    scale: ScalingInternal,
    element: Mapping[str, Any],
    theme: Mapping[str, Any] | None,
) -> float:
    """Resolve an authored internal: element wins, then theme, then the default."""
    value = element.get(scale.property)
    if value is None and scale.from_theme and theme:
        value = theme.get(scale.property)
    return float(value) * REM_BASE_PX if value is not None else scale.default_px


def _config(element: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = element.get(name)
    return value if isinstance(value, Mapping) else {}


def _style_px(element: Mapping[str, Any], key: str) -> float | None:
    """An authored measurement out of ``element.style``, in px, or None where
    the control draws its own: none written, a blank one (``style_is_blank``,
    the project schema's rule: a crosspoint cell of 0), or no number at all
    (a boolean included).

    Style measurements are rem (project format 0.8.0), so this is the one place
    that multiplies back up.
    """
    if not key:
        return None
    value = _config(element, "style").get(key)
    if style_is_blank(key, value) or not _is_measurement(value):
        return None
    return float(value) * REM_BASE_PX


def _is_measurement(value: Any) -> bool:
    """A number, never a boolean (Python counts True as 1)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def part_is_present(when: str, element: Mapping[str, Any]) -> bool:
    """Whether a ConditionalPart is drawn. Mirrored in the Builder's controlMinimums.ts.

    Each case is the panel matrix's own test (``modules/matrix.js``), written the same way round: the
    lock column is drawn only when it is asked for, and the mute column
    additionally needs a mute_route binding, because without one the button
    sends a command the engine has no action for and the panel declines
    to draw it.

    The lock used to be on unless turned off, which cost every matrix ever
    authored a whole cell's width for a button that sent nothing (F10). It is
    opt-in now, so ``show_lock`` is read the way every other flag is.
    """
    config = _config(element, "matrix_config")
    if when == "label":
        return _has_caption(element)
    if when == "presets":
        presets = config.get("presets")
        return isinstance(presets, list) and len(presets) > 0
    if when == "lock_column":
        return config.get("show_lock") is True
    if when == "mute_column":
        return (
            config.get("show_mute") is not False
            and bool(_config(_config(element, "bindings"), "do").get("mute_route"))
        )
    return False


def _count(
    repeated: RepeatedInternal,
    element: Mapping[str, Any],
    orientation: str = "landscape",
) -> int:
    """How many of this part the element draws along this axis.

    Two spellings, because two things say a count. A number says it outright.
    A LIST of the things being counted says it by being that long -- a matrix's
    sources are entries now rather than a tally, and half of them may be written
    out while the other half is generated, so the only honest count is the
    resolved one.

    Then the layout decides how that count lands on an axis. Usually one part
    per item; for a tile wall the one list fills both axes, so each axis asks
    for its own half of ``tile_grid_shape`` -- which is why the orientation has
    to reach this far down: the same eight destinations are four columns of two
    on a landscape panel and two columns of four on a portrait one.
    """
    config = _config(element, repeated.count_in)
    value = config.get(repeated.count_key)
    if isinstance(value, Mapping | list):
        count = axis_count(config, repeated.count_key)
    else:
        count = whole_count(value)
        if count <= 0:
            count = repeated.default_count
    if repeated.layout == "linear":
        return count
    columns, rows = tile_grid_shape(count, orientation)
    return columns if repeated.layout == "grid_columns" else rows


def rule_for(element: Mapping[str, Any]) -> MinimumRule | None:
    """The rule this element is measured against, style variant resolved."""
    rule = RULES.get(str(element.get("type")))
    if rule is None or not rule.style_property:
        return rule
    style = str(element.get(rule.style_property) or "")
    return rule.styles.get(style, rule)


def _repeated_size(repeated: RepeatedInternal, element: Mapping[str, Any]) -> float:
    """How big one of a repeated part is: the element's own size, or the declared one."""
    authored = _style_px(element, repeated.size_property)
    return repeated.size_px if authored is None else authored


def _repeated_spans(
    rule: MinimumRule, element: Mapping[str, Any], orientation: str,
) -> list[tuple[float, str]]:
    """How much each repeated part takes up, all of them together, and on which axis."""
    return [
        (_count(part, element, orientation) * (_repeated_size(part, element) + part.gap_px), part.axis)
        for part in rule.repeated
    ]


def _resolved_internals(rule: MinimumRule, element: Mapping[str, Any]) -> tuple[FixedInternal, ...]:
    """The rule's fixed parts, with each repeated part at the size this element draws.

    The resolved cell replaces the declared one, so a warning blames the size
    this matrix actually draws rather than the default it does not. A crosspoint
    declares the same part on both axes, so they are merged into one internal
    rather than reported twice with a hole in each.
    """
    resolved: dict[str, dict[str, Any]] = {}
    for repeated in rule.repeated:
        part = resolved.setdefault(
            repeated.part,
            {"width": None, "height": None,
             "origin": repeated.origin, "source": repeated.source},
        )
        part[repeated.axis] = _repeated_size(repeated, element)
    return tuple(i for i in rule.internals if i.part not in resolved) + tuple(
        FixedInternal(name, p["width"], p["height"], p["origin"], p["source"])
        for name, p in resolved.items()
    )


def minimum_box(
    element: Mapping[str, Any],
    theme: Mapping[str, Any] | None = None,
    orientation: str = "landscape",
    box_px: tuple[float, float] | None = None,
) -> MinimumBox | None:
    """The smallest box this element can be drawn in, or None when unbounded.

    None means the type has no fixed internals at all -- a button, a label, an
    image. Those are limited by their text, which is not a minimum box.

    One type answers this differently depending on which way the screen is
    turned: a tile wall, whose grid follows the shape of the panel, so eight
    destinations want a wide short box in landscape and a narrow tall one in
    portrait. Every other floor is the same number either way round, which is
    why the default is landscape rather than a required argument.

    One more answers it by the box it is in now (``box_px``): a Color Picker
    lays its swatches out by the box's shape. Without a box, the answer is for
    one that is not wide.
    """
    rule = rule_for(element)
    if rule is None:
        return None
    if element.get("type") == "color_picker":
        parts = picker_parts(element)
        return MinimumBox(*picker_floor(parts, is_wide(box_px)), _picker_internals(parts))

    width = rule.base_width_px
    height = rule.base_height_px
    for span, axis in _repeated_spans(rule, element, orientation):
        if axis == "width":
            width += span
        else:
            height += span
    internals = _resolved_internals(rule, element)

    for part in rule.conditionals:
        if not part_is_present(part.when, element):
            continue
        if part.axis == "width":
            width += part.size_px
        else:
            height += part.size_px

    if rule.scales_with:
        size = _scaled_px(rule.scales_with, element, theme)
        width += rule.scales_with.width_coefficient * size
        height += rule.scales_with.height_coefficient * size
        internals = internals + (
            FixedInternal(
                rule.scales_with.part,
                size if rule.scales_with.width_coefficient else None,
                size if rule.scales_with.height_coefficient else None,
                "declared",
                rule.scales_with.source,
            ),
        )

    if rule.caption_width_bonus_px and _has_caption(element):
        width += rule.caption_width_bonus_px

    return MinimumBox(width, height, internals)


def minimum_percent(
    element: Mapping[str, Any],
    parent_width_px: float = REFERENCE_WIDTH_PX,
    parent_height_px: float = REFERENCE_HEIGHT_PX,
    theme: Mapping[str, Any] | None = None,
    orientation: str = "landscape",
) -> tuple[float, float] | None:
    """The same floor as a percentage of the box it sits in.

    This is the form the authoring surfaces need: geometry is percentages, so
    a minimum in pixels only becomes actionable once it is divided by whatever
    the element's parent actually is.
    """
    box = minimum_box(element, theme, orientation)
    if box is None:
        return None
    return (
        box.width_px / parent_width_px * 100.0,
        box.height_px / parent_height_px * 100.0,
    )


# Every type this module has an opinion about, for the surfaces that enumerate.
TYPES_WITH_MINIMUMS = tuple(RULES)
