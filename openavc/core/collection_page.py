"""Controls lifted off a page as a page of their own, in every arrangement it has:
the ones picked, everything inside a picked container, each where it was drawn.
Their sizes are of the whole screen, also when the page is a dialog that covers
part of it (``core/collection_place`` puts them on a page again)."""

from __future__ import annotations

from typing import Any

from openavc.core.collection_file import SELECTION_PAGE
from openavc.core.collection_place import screen_share
from openavc.core.project_loader import Layout, Placement, UIPage
from openavc.ui.page_geometry import absolute_placements, layout_chain, resolved_placements


def with_contents(page: UIPage, picked: set[str]) -> set[str]:
    """The picked controls and every control inside one of them."""
    inside: dict[str | None, list[str]] = {}
    for element in page.elements:
        inside.setdefault(element.parent, []).append(element.id)
    found = {element.id for element in page.elements if element.id in picked}
    todo = list(found)
    while todo:
        more = [id_ for id_ in inside.get(todo.pop(), []) if id_ not in found]
        found.update(more)
        todo += more
    return found


def lifted(page: UIPage, picked: set[str]) -> UIPage:
    """The picked controls on a page of their own. A control taken out of its
    container keeps the place on the screen it had."""
    held = with_contents(page, picked)
    elements = [element.model_copy(deep=True) for element in page.elements if element.id in held]
    tops = {element.id for element in elements if element.parent not in held}
    for element in elements:
        if element.id in tops:
            element.parent = None
    return UIPage(
        id=SELECTION_PAGE, name="Controls", elements=elements,
        layouts=[_arranged(page, layout, held, tops) for layout in page.layouts],
    )


def _arranged(page: UIPage, layout: Layout, held: set[str], tops: set[str]) -> Layout:
    drawn, own = absolute_placements(page, layout.id), resolved_placements(page, layout.id)
    placements: dict[str, Any] = {id_: box for id_, box in own.items() if id_ in held}
    placements |= {id_: _of_screen(page, drawn[id_]) for id_ in tops if id_ in drawn}
    hidden = {id_ for step in layout_chain(page, layout.id) for id_ in step.hidden if id_ in held}
    return Layout(
        id=layout.id, orientation=layout.orientation, primary=layout.primary,
        placements={id_: _placement(box) for id_, box in placements.items()}, hidden=sorted(hidden),
    )


def _of_screen(page: UIPage, box: dict[str, float]) -> dict[str, float]:
    wide, high = screen_share(page)
    return {"x": box["x"] * wide, "y": box["y"] * high, "w": box["w"] * wide, "h": box["h"] * high}


def _placement(box: Any) -> Placement:
    """A box of either form: a control's own, or one worked out for the page."""
    return box.model_copy() if isinstance(box, Placement) else Placement(**box)


def without(page: UIPage, dropped: set[str]) -> UIPage:
    """The page with some controls gone, and no arrangement naming them: the
    page itself when it has none of them."""
    named = {element.id for element in page.elements}
    if dropped.isdisjoint(named.union(*(layout.placements.keys() | set(layout.hidden) for layout in page.layouts))):
        return page
    page = page.model_copy(deep=True)
    page.elements = [element for element in page.elements if element.id not in dropped]
    for layout in page.layouts:
        layout.placements = {id_: box for id_, box in layout.placements.items() if id_ not in dropped}
        layout.hidden = [id_ for id_ in layout.hidden if id_ not in dropped]
    return page
