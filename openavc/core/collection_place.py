"""Where a collection's controls land on a page, in every arrangement the page has.

The sizes in a collection are of the whole screen (``core/collection_page``),
so a control taken off a page and put on a dialog keeps its size, and one too
large for where it lands is made to fit, all of it together. An arrangement the
collection does not have is its own turned, each control the shape it was.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import chain
from math import floor
from typing import NamedTuple

from openavc.core.project_loader import Layout, Placement, UIPage
from openavc.ui.control_minimums import reference_box
from openavc.ui.page_geometry import PAGE_BOX, absolute_placements, primary_layout
from openavc.ui.page_rules import opens_over, overlay_box

ORIENTATIONS = ("landscape", "portrait")
_STEP = 2.5
_GAP = 1.0


@dataclass(frozen=True)
class Spot:
    """Where to put the controls: a page, and on it a container, or a place for
    the top left corner in percent of the page, chosen in the arrangement
    ``layout``, the main one where none is said. With neither they go where
    they were on their own page, or in the first open place, which is where
    they go in every other arrangement too (:func:`full_in`)."""

    page: str
    x: float | None = None
    y: float | None = None
    container: str = ""
    layout: str = ""


class Box(NamedTuple):
    x: float
    y: float
    w: float
    h: float

    def grown(self, by: float) -> Box:
        return Box(self.x - by, self.y - by, self.w + 2 * by, self.h + 2 * by)

    def meets(self, other: Box) -> bool:
        return (self.x < other.x + other.w and other.x < self.x + self.w
                and self.y < other.y + other.h and other.y < self.y + self.h)


def screen_share(page: UIPage) -> tuple[float, float]:
    """How much of the screen's width and height a page covers, 1 being all of it."""
    if not opens_over(page):
        return 1.0, 1.0
    box = overlay_box(page)
    return max(box["width"], 1.0) / 100, max(box["height"], 1.0) / 100


def spans(controls: UIPage) -> dict[str, dict[str, float]]:
    """The box round everything in a selection, each way round, in percent of the screen."""
    tops = _tops(controls)
    found: dict[str, dict[str, float]] = {}
    for orientation in ORIENTATIONS:
        placements = _arrangement(controls, orientation).placements
        whole = _around(Box(b.x, b.y, b.w, b.h) for id_, b in placements.items() if id_ in tops)
        if whole is not None:
            found[orientation] = whole._asdict()
    return found


def full_in(page: UIPage, controls: UIPage, spot: Spot) -> list[str]:
    """The ways round (``ORIENTATIONS``) in which the page has no place where
    they would cover nothing. A place that a person chose will do, whatever is
    there."""
    if spot.container:
        return []
    tops = _tops(controls)
    looked = {
        layout.orientation: _Landing(page, layout, tops, spot).look(_arrangement(controls, layout.orientation))
        for layout in _own_places(page)
    }
    return [orientation for orientation, found in looked.items() if found is not None and found.corner is None]


def place(page: UIPage, controls: UIPage, spot: Spot) -> None:
    """Give each control its box on the page. ``controls`` holds them under
    their new ids, and the page already has them among its elements."""
    tops = _tops(controls)
    for element in (element for element in page.elements if element.id in tops):
        element.parent = spot.container or None
    for layout in _own_places(page):
        _Landing(page, layout, tops, spot).take(_arrangement(controls, layout.orientation))


def _own_places(page: UIPage) -> list[Layout]:
    """The page's arrangements, but not one that takes its places from the main
    one and is for a screen the same way round."""
    primary = primary_layout(page)
    return [
        layout for layout in page.layouts
        if layout is primary or not layout.inherits or layout.orientation != primary.orientation
    ]


def _tops(controls: UIPage) -> set[str]:
    """The controls that are in no other of them."""
    held = {element.id for element in controls.elements}
    return {element.id for element in controls.elements if element.parent not in held}


def _arrangement(controls: UIPage, orientation: str) -> Layout:
    same = (layout for layout in controls.layouts if layout.orientation == orientation)
    return next(same, None) or _turned(primary_layout(controls), orientation, _tops(controls))


def _turned(layout: Layout, orientation: str, tops: set[str]) -> Layout:
    """An arrangement for the same screen the other way round, where the same
    share of its width is another size."""
    (was_wide, was_high), (wide, high) = reference_box(layout.orientation), reference_box(orientation)
    across, down = was_wide / wide, was_high / high
    return layout.model_copy(update={"placements": {
        id_: Placement(x=b.x * across, y=b.y * down, w=b.w * across, h=b.h * down) if id_ in tops else b
        for id_, b in layout.placements.items()
    }})


class _Found(NamedTuple):
    """The boxes to put on a page, the box round them, what they go in, and
    the corner that box goes to: None where every one covers something."""

    boxes: dict[str, Box]
    whole: Box
    inside: Box
    corner: tuple[float, float] | None


@dataclass(frozen=True)
class _Landing:
    """The controls going on a page in one of its arrangements. ``tops`` are
    those that are in no other of them."""

    page: UIPage
    layout: Layout
    tops: set[str]
    spot: Spot

    def look(self, source: Layout) -> _Found | None:
        drawn = absolute_placements(self.page, self.layout.id)
        inside = Box(**(drawn.get(self.spot.container) or PAGE_BOX))
        boxes = _to_fit(self._in_page(source), inside)
        whole = _around(boxes.values())
        if whole is None:
            return None
        taken = [Box(**box) for id_, box in drawn.items() if id_ != self.spot.container and id_ not in self.tops]
        return _Found(boxes, whole, inside, self._corner(list(boxes.values()), whole, inside, taken))

    def _corner(self, boxes: list[Box], whole: Box, inside: Box, taken: list[Box]) -> tuple[float, float] | None:
        """Where the top left of the whole goes: where it was dropped, where it
        was saved, or the first open place, looked for beside that first, then
        under it, and never off the edge. It keeps clear of what is there where
        that can be. None where there is none. Where it was saved, what is
        there already may be in between: it covers nothing there."""
        x, y = self._first(whole, inside)
        if self._is_where_it_was_dropped():
            return x, y
        if not any(_meets_any(box._replace(x=box.x + x - whole.x, y=box.y + y - whole.y), taken) for box in boxes):
            return x, y
        at = whole._replace(x=x, y=y)
        return next(chain(_open_places(at, inside, taken, _GAP), _open_places(at, inside, taken, 0)), None)

    def _first(self, whole: Box, inside: Box) -> tuple[float, float]:
        """The place it is for, before anything there is looked at."""
        x, y = self.spot.x, self.spot.y
        return _kept_in(whole, inside, whole.x if x is None else x, whole.y if y is None else y)

    def _is_where_it_was_dropped(self) -> bool:
        """Whether a person chose the place in this very arrangement."""
        shown = next((layout for layout in _own_places(self.page) if layout.id == self.spot.layout), primary_layout(self.page))
        return self.spot.x is not None and self.layout is shown

    def take(self, source: Layout) -> None:
        found = self.look(source)
        if found is None:
            return
        boxes, whole, inside, corner = found
        x, y = corner or self._first(whole, inside)
        for id_, box in boxes.items():
            moved = Box(box.x + x - whole.x, box.y + y - whole.y, box.w, box.h)
            self.layout.placements[id_] = _rounded(_within(moved, inside) if self.spot.container else moved)
        self.layout.placements |= {id_: b.model_copy() for id_, b in source.placements.items() if id_ not in self.tops}
        self.layout.hidden = [*self.layout.hidden, *source.hidden]

    def _in_page(self, source: Layout) -> dict[str, Box]:
        """The boxes in percent of this page, which may cover part of the screen."""
        wide, high = screen_share(self.page)
        return {
            id_: Box(box.x / wide, box.y / high, box.w / wide, box.h / high)
            for id_, box in source.placements.items() if id_ in self.tops
        }


def _around(boxes: Iterable[Box]) -> Box | None:
    held = list(boxes)
    if not held:
        return None
    x, y = min(b.x for b in held), min(b.y for b in held)
    return Box(x, y, max(b.x + b.w for b in held) - x, max(b.y + b.h for b in held) - y)


def _to_fit(boxes: dict[str, Box], inside: Box) -> dict[str, Box]:
    """The boxes as they are, or all made smaller together when they are larger
    than what they go in."""
    whole = _around(boxes.values())
    if whole is None:
        return boxes
    size = min(1.0, inside.w / max(whole.w, 1e-6), inside.h / max(whole.h, 1e-6))
    return {id_: Box(b.x * size, b.y * size, b.w * size, b.h * size) for id_, b in boxes.items()}


def _steps(start: float, end: float) -> Iterable[float]:
    return (start + i * _STEP for i in range(floor((end - start) / _STEP) + 1))


def _open_places(whole: Box, inside: Box, taken: list[Box], gap: float) -> Iterator[tuple[float, float]]:
    """Each place it covers nothing, with that gap round it: beside where it is, under it, then from the top left."""
    room = inside.grown(-gap)
    right, bottom = room.x + room.w - whole.w, room.y + room.h - whole.h
    places = chain(
        ((x, whole.y) for x in _steps(whole.x, right)),
        ((whole.x, y) for y in _steps(whole.y, bottom)),
        ((x, y) for y in _steps(room.y, bottom) for x in _steps(room.x, right)),
    )
    return (at for at in places if not _meets_any(whole._replace(x=at[0], y=at[1]).grown(gap), taken))


def _meets_any(box: Box, taken: list[Box]) -> bool:
    return any(box.meets(other) for other in taken)


def _kept_in(whole: Box, inside: Box, x: float, y: float) -> tuple[float, float]:
    return (min(max(x, inside.x), inside.x + inside.w - whole.w), min(max(y, inside.y), inside.y + inside.h - whole.h))


def _within(box: Box, inside: Box) -> Box:
    """A box of the page as percent of the container it is in."""
    return Box((box.x - inside.x) / inside.w * 100, (box.y - inside.y) / inside.h * 100,
               box.w / inside.w * 100, box.h / inside.h * 100)


def _rounded(box: Box) -> Placement:
    return Placement(**{side: round(value, 3) + 0.0 for side, value in box._asdict().items()})  # + 0.0: never "-0.0"
