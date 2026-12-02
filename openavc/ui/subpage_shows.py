"""THE answer to which Sub-page Containers show which sub-pages in a project,
and where each container sits.

A sub-page is drawn only inside a Sub-page Container (``ui/page_rules.py``). A
container shows the sub-page it opens on (its ``default_page``) and any one a
``ui.subpage`` switches it to: a control's action, wherever an action nests
(``page_review.do_action_dicts``), or a macro's step, branches included
(``missing_pages.steps_of``). Two readers ask:

- the page review, for how large a sub-page is drawn (``ui/page_frame.py``);
- the reference check and the missing-page walk, for a container told to show
  a sub-page it is drawn inside (``chain_around``): the panel draws no
  sub-page inside itself (``web/panel/modules/subpage.js``), so that container
  shows nothing there.

Those are every way a container is switched: a script or an outside client has
no door of its own. Of two containers under one id the first is taken, pages in
order and then the master elements, as a press reaches it. The Builder's twin
is ``subpageShows.ts``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from openavc.ui.missing_pages import steps_of
from openavc.ui.page_review import do_action_dicts
from openavc.ui.page_rules import SUBPAGE_CONTAINER, is_subpage

#: The action and the macro step that switch a container.
SWITCH = "ui.subpage"


def _field(holder: Any, name: str) -> Any:
    if isinstance(holder, Mapping):
        return holder.get(name)
    return getattr(holder, name, None)


def _listed(holder: Any, name: str) -> list:
    value = _field(holder, name)
    return list(value) if isinstance(value, (list, tuple)) else []


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _dump(element: Any) -> Mapping[str, Any] | None:
    """An element as a mapping, a model's dump included; None for anything else."""
    if isinstance(element, Mapping):
        return element
    dump = getattr(element, "model_dump", None)
    return dump() if callable(dump) else None


@dataclass(frozen=True)
class Held:
    """One Sub-page Container and what holds it: ``page`` is the page it sits
    on, or None for one that is a master element."""

    element: Any
    page: Any = None


class SubpageShows:
    """Which containers show which sub-pages in one project."""

    def __init__(self, ui: Any, macros: Any = ()) -> None:
        self._pages = _listed(ui, "pages")
        self._masters = _listed(ui, "master_elements")
        self._macros = list(macros) if isinstance(macros, (list, tuple)) else []

    @cached_property
    def containers(self) -> dict[str, Held]:
        """Each Sub-page Container by id, with what holds it."""
        found: dict[str, Held] = {}
        for page in self._pages:
            for element in _listed(page, "elements"):
                _hold(found, element, page)
        for master in self._masters:
            _hold(found, master, None)
        return found

    @cached_property
    def _subpages(self) -> dict[str, Any]:
        return {
            page_id: page for page in self._pages
            if is_subpage(page) and (page_id := _text(_field(page, "id"))) is not None
        }

    @cached_property
    def _shows(self) -> dict[str, list[str]]:
        """Each sub-page's id with the ids of the containers that show it,
        each once and in text order."""
        shows: dict[str, set[str]] = {}
        for container, page in self._switches():
            if container in self.containers and page in self._subpages:
                shows.setdefault(page, set()).add(container)
        return {page: sorted(containers) for page, containers in shows.items()}

    def _switches(self) -> list[tuple[Any, Any]]:
        """Every (container, page) the project writes: each container's
        default, each control's ``ui.subpage`` action, each macro's step."""
        named = [*self._defaults(), *self._control_switches(), *self._macro_switches()]
        return [pair for pair in named if all(isinstance(name, str) for name in pair)]

    def _defaults(self) -> list[tuple[Any, Any]]:
        return [
            (container_id, _field(held.element, "default_page"))
            for container_id, held in self.containers.items()
        ]

    def _control_switches(self) -> list[tuple[Any, Any]]:
        elements = [el for page in self._pages for el in _listed(page, "elements")]
        dumps = [dump for dump in map(_dump, [*elements, *self._masters]) if dump is not None]
        return [pair for dump in dumps for pair in _named_by(do_action_dicts(dump))]

    def _macro_switches(self) -> list[tuple[Any, Any]]:
        return [
            pair for macro in self._macros
            for pair in _named_by(step for _path, step in steps_of(_field(macro, "steps")))
        ]

    def shown_in(self, page_id: Any) -> list[str]:
        """The ids of the containers that show sub-page ``page_id``."""
        return self._shows.get(page_id, []) if isinstance(page_id, str) else []

    def page_of(self, container_id: Any) -> Any:
        """The page container ``container_id`` sits on: None for one that is
        a master element, and for an id that is no container."""
        held = self.containers.get(container_id) if isinstance(container_id, str) else None
        return held.page if held else None

    def chain_around(self, container_id: Any, page_id: Any) -> list[tuple[str, str]] | None:
        """How sub-page ``page_id`` comes to be drawn around container
        ``container_id``, or None when it never is.

        Empty when the container sits on that sub-page. Otherwise each link
        from the sub-page inward, ``(container, the sub-page it shows)``: the
        first container sits on ``page_id``, each next one on the sub-page
        before it, and the last shows the sub-page ``container_id`` sits on.
        The shortest chain, and of two as short the one met first walking
        outward through each sub-page's containers in text order.
        """
        home = self._subpage_around(container_id)
        if home is None or not isinstance(page_id, str):
            return None
        inward = self._walk_outward(home, page_id)
        if page_id != home and page_id not in inward:
            return None
        chain: list[tuple[str, str]] = []
        cursor = page_id
        while cursor != home:
            chain.append(inward[cursor])
            cursor = inward[cursor][1]
        return chain

    def _subpage_around(self, container_id: Any) -> str | None:
        """The id of the sub-page container ``container_id`` sits on: None on
        any other page, for a master element, and for an id that is no
        container."""
        home = _text(_field(self.page_of(container_id), "id"))
        return home if home in self._subpages else None

    def _walk_outward(self, home: str, until: str) -> dict[str, tuple[str, str]]:
        """Each sub-page drawn around sub-page ``home``, with the link that
        leads inward from it, ``(container, the sub-page it shows)``: ring by
        ring outward, and no further than the ring that reaches ``until``."""
        inward: dict[str, tuple[str, str]] = {}
        reached, frontier = {home}, [home]
        while frontier and until not in reached:
            outer: list[str] = []
            for container, shown in self._shown_from(frontier):
                around = self._subpage_around(container)
                if around is None or around in reached:
                    continue
                reached.add(around)
                inward[around] = (container, shown)
                outer.append(around)
            frontier = outer
        return inward

    def _shown_from(self, subpages: list[str]) -> list[tuple[str, str]]:
        """Each (container, sub-page) that shows one of these sub-pages, in their order."""
        return [(container, shown) for shown in subpages for container in self.shown_in(shown)]


def _hold(found: dict[str, Held], element: Any, page: Any) -> None:
    """Note ``element`` when it is a Sub-page Container whose id is not held yet."""
    element_id = _text(_field(element, "id"))
    if element_id is not None and _field(element, "type") == SUBPAGE_CONTAINER:
        found.setdefault(element_id, Held(element, page))


def _named_by(actions: Any) -> list[tuple[Any, Any]]:
    """The (container, page) of each ``ui.subpage`` among these actions or steps."""
    return [
        (_field(action, "container"), _field(action, "page"))
        for action in actions if _field(action, "action") == SWITCH
    ]
