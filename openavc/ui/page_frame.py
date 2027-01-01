"""THE answer to how large a page is drawn: the box its controls' percentages
are shares of, in reference pixels, for the page review.

- **A regular page** fills the screen.
- **A dialog or a sidebar** draws in a box of its own, a share of the screen
  (``page_rules.overlay_box``).
- **A sub-page** is drawn inside a Sub-page Container, so it is as large as
  the container showing it, and a project may show one sub-page in several
  (``ui/subpage_shows.py``). The review measures the smallest by area, where a
  control is hardest to press, and names it; of two as small, the first by
  id. A container's box is its share of the page holding it as that page is
  drawn in turn (a container on a dialog or on another sub-page is smaller
  again), in the arrangement the panel picks for the way the screen is turned
  (``web/panel/modules/layout.js`` ``chosenLayout``); a master element's is
  its share of the screen. Under ``subpage_fit: contain`` the sub-page keeps
  the screen's shape inside the box, as the panel does
  (``web/panel/modules/subpage.js`` ``keepScreenShape``). The sub-page is
  drawn inside the container's own border and over its padding, so the
  border is taken off the box and the padding is not (measured in Chromium:
  ``tests/e2e/test_subpage_container.py``). The border is the one the panel
  draws: the container's own style's, over the one the theme of the page
  holding it gives every container (``theme_defaults``).

A sub-page no container shows, or shown only by containers that draw nothing
(hidden in the arrangement, no box, no size, or sitting on that same sub-page,
where the panel draws none), is measured against the screen, as the Builder's
canvas draws it. Two sub-pages that show each other are each measured in the
other's container with the other taken at the size of the screen: the walk
outward stops where it would come round.

``PageFrames(ui, macros, theme_defaults).of(page)`` is what ``page_review.review_page`` takes
as ``frame``; ``ui`` and ``page`` are a loaded project's. The Builder's twin is
``pageFrame.ts``; ``tests/test_ui_review_parity.py`` runs a project through
both, and ``tests/fixtures/page_frame_cases.json`` holds both to one set of
numbers.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from openavc.ui.control_minimums import reference_box
from openavc.ui.page_geometry import absolute_placements, first_by_id, layout_chain
from openavc.ui.page_review import PageFrame, _mapping, _style_measure, master_box, screen_frame
from openavc.ui.page_rules import SIDEBAR, SUBPAGE_CONTAINER, is_subpage, opens_over, overlay_box, page_type_of
from openavc.ui.subpage_shows import Held, SubpageShows

#: The fit that keeps the screen's shape inside the container's box.
KEEP_SCREEN_SHAPE = "contain"

#: The border styles that draw no line, so a border width takes up no room.
NO_LINE = frozenset({"none", "hidden"})


class PageFrames:
    """How large each page of one project is drawn.

    ``theme_defaults`` is what the theme a page is drawn in gives each control
    type, asked with the page or with None for what is on every page
    (``core/themes.ElementDefaults.of``), none when left out.
    """

    def __init__(
        self, ui: Any, macros: Any = (),
        theme_defaults: Callable[[Any], Mapping[str, Mapping[str, Any]]] = lambda _page: {},
    ) -> None:
        self._shows = SubpageShows(ui, macros)
        self._theme_defaults = theme_defaults

    def of(self, page: Any) -> Callable[[str], PageFrame]:
        """``page``'s frame for each way round the screen is turned."""
        return lambda orientation: self._frame(page, orientation, ())

    def _frame(self, page: Any, orientation: str, inside: tuple[Any, ...]) -> PageFrame:
        if is_subpage(page):
            return self._subpage_frame(page, orientation, inside)
        if opens_over(page):
            return _overlay_frame(page, orientation)
        return screen_frame(orientation)

    def _subpage_frame(self, page: Any, orientation: str, inside: tuple[Any, ...]) -> PageFrame:
        """The smallest box a container draws this sub-page in. ``inside`` is
        the sub-pages being measured around it, which no container on one of
        them draws it in again."""
        page_id = getattr(page, "id", None)
        boxes = []
        for container_id in self._shows.shown_in(page_id):
            box = self._container_box(container_id, orientation, (*inside, page_id))
            if box is not None:
                boxes.append((box[0] * box[1], container_id, box))
        if not boxes:
            return screen_frame(orientation)
        _area, container_id, (width, height) = min(boxes, key=lambda found: found[:2])
        return PageFrame(
            width, height,
            f" Measured at {width:.0f}x{height:.0f}px, as Sub-page Container '{container_id}' "
            f"draws this sub-page (the smallest box that shows it).",
        )

    def _container_box(
        self, container_id: str, orientation: str, inside: tuple[Any, ...],
    ) -> tuple[float, float] | None:
        """The box one container draws a sub-page in, in pixels, or None when
        it draws none."""
        held = self._shows.containers[container_id]
        outer = self._outer_box(held, container_id, orientation, inside)
        if outer is None:
            return None
        box, (outer_width, outer_height) = outer
        element = _mapping(held.element)
        border = border_px(element, self._theme_defaults(held.page).get(SUBPAGE_CONTAINER) or {})
        width = box["w"] / 100 * outer_width - 2 * border
        height = box["h"] / 100 * outer_height - 2 * border
        if not (width > 0 and height > 0):
            return None
        if element.get("subpage_fit") != KEEP_SCREEN_SHAPE:
            return width, height
        screen = reference_box(orientation)
        shape = screen[0] / screen[1]
        fitted = min(width, height * shape)
        return fitted, fitted / shape

    def _outer_box(
        self, held: Held, container_id: str, orientation: str, inside: tuple[Any, ...],
    ) -> tuple[Any, tuple[float, float]] | None:
        """A container's own box, in percentages, and the pixels they are
        shares of: the screen for a master element, else its page as drawn."""
        if held.page is None:
            master = _mapping(held.element)
            box = None if master.get("hidden") else master_box(master, orientation)
            return None if box is None else (box, reference_box(orientation))
        if getattr(held.page, "id", None) in inside:
            return None
        box = _box_on(held.page, container_id, orientation)
        if box is None:
            return None
        frame = self._frame(held.page, orientation, inside)
        return box, (frame.width_px, frame.height_px)


def border_px(element: Mapping[str, Any], defaults: Mapping[str, Any]) -> float:
    """The border the panel draws on each side of a container's box, in
    pixels: ``max(1px, border_width rem)`` where the style names a width and
    draws a line (``web/panel/modules/paint.js`` ``paintBorder``), else none.
    The style is the container's own over the theme's ``defaults`` for every
    container (``web/panel/modules/theme.js`` ``styleFor``)."""
    own = element.get("style")
    style = {**defaults, **(own if isinstance(own, Mapping) else {})}
    line = style.get("border_style")
    if isinstance(line, str) and line.strip().lower() in NO_LINE:
        return 0.0
    edge = _style_measure(style, "border_width")
    return 0.0 if edge is None else max(1.0, edge.px)


def _overlay_frame(page: Any, orientation: str) -> PageFrame:
    """A dialog's or a sidebar's own box."""
    screen = reference_box(orientation)
    box = overlay_box(page)
    width, height = box["width"] / 100 * screen[0], box["height"] / 100 * screen[1]
    kind = "sidebar" if page_type_of(page) == SIDEBAR else "dialog"
    return PageFrame(
        width, height,
        f" Measured at {width:.0f}x{height:.0f}px, the box this {kind} draws in.",
    )


def _box_on(page: Any, element_id: str, orientation: str) -> Any:
    """Where an element of ``page`` is drawn on a screen turned
    ``orientation``, in page percentages, or None when it is not: the
    arrangement the panel picks has no box for it, or hides it."""
    layout = _chosen_layout(page, orientation)
    if layout is None:
        return None
    hidden = {
        hidden_id
        for inherited in layout_chain(page, layout.id)
        for hidden_id in (getattr(inherited, "hidden", None) or ())
    }
    return None if element_id in hidden else absolute_placements(page, layout.id).get(element_id)


def _chosen_layout(page: Any, orientation: str) -> Any:
    """The arrangement the panel draws ``page`` in on a screen turned
    ``orientation``: the one of that orientation, else the primary, else the
    first."""
    layouts = list(first_by_id(getattr(page, "layouts", None) or ()).values())
    if not layouts:
        return None
    primary = next((layout for layout in layouts if getattr(layout, "primary", False)), layouts[0])
    return next(
        (layout for layout in layouts if getattr(layout, "orientation", None) == orientation),
        primary,
    )
