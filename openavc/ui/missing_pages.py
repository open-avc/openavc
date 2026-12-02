"""THE answer to which pages a project names outside its pages' controls that
it does not have: the idle page, a master element's ``pages``, and a macro
step's ``ui.navigate`` and ``ui.subpage``.

A control's page move (a Page Nav's target, a ``ui.navigate`` action) and its
sub-page switch (a ``ui.subpage`` action, a Sub-page Container's default) are
``ui/page_references.py``'s; a macro's are held to the same rule and end their
sentences the same way, since both ask it here: ``PageNames`` is what a
project's moves and switches may name, ``wrong_move`` what is wrong with a page
move (a page that is not there, or a sub-page, which no move lands on),
``no_such_subpage`` and ``no_such_container`` what is wrong with a switch, and
``opens_inside_itself`` and ``switch_inside_itself`` what is wrong with a
sub-page shown in a container it is drawn around, which the panel never draws
(``PageNames.around``, answered by ``ui/subpage_shows.py``). The
macro save's log lines read the same ``PageNames``
(``core/macro_validation.py``). The idle page
and a master's pages name a page and nothing else, so ``$back`` and
``$dismiss``, the panel's own moves, are no page there. An idle page that is
not there is not a page the panel cannot reach: it returns to the page standing
in for it (``page_rules.fallback_page``), which the sentence names.

Both reports give this answer, so they say the same sentence of the same
project: the Builder's Validate, which posts the UI and macros it holds,
unsaved, to ``POST /api/ui/page-issues`` and lists it (it judges none of the
three itself), and the AI's ``review_ui``. A sentence names the macro and not
the step, which the record places (``step``): Validate names the step in its
own words. Nothing refuses on it: the project save takes all three, and a macro
may be written before the page it opens.

Duck-typed, as ``page_rules.py``: a project's UI, a page, a master, a macro or
a step is a mapping or anything with attributes, and any JSON is answered
without raising, since a report is asked of whatever a client posts. A value
that is no name says nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any, Callable

from openavc.ui.page_rules import fallback_page, reaches, subpage_container_ids, subpage_ids

IDLE_PAGE_MISSING = "idle_page_missing"
MASTER_PAGE_MISSING = "master_page_missing"
MACRO_PAGE_MISSING = "macro_page_missing"


@dataclass(frozen=True)
class MissingPage:
    """One place outside a page's controls that names a page the project does
    not have: what (``code``), the whole of it in one sentence (``message``),
    and where. ``element`` is the master and ``macro`` the macro it is in,
    ``step`` the step's path in that macro (``steps[2].then_steps[0]``), each
    None when it is about none; the idle page is about none of them."""

    code: str
    message: str
    element: str | None = None
    macro: str | None = None
    step: str | None = None


@dataclass(frozen=True)
class PageNames:
    """What a project's page moves and sub-page switches may name: every page,
    the sub-pages among them, and the Sub-page Containers. ``around`` answers
    how a sub-page comes to be drawn around a container
    (``subpage_shows.SubpageShows.chain_around``). ``subpages``, ``containers``
    or ``around`` of None is no opinion (a caller that cannot say), which
    never warns."""

    pages: Collection[str]
    subpages: Collection[str] | None = None
    containers: Collection[str] | None = None
    around: Callable[[str, str], list[tuple[str, str]] | None] | None = None

    @classmethod
    def of(cls, ui: Any) -> PageNames:
        """The names in a project's ``ui``, a model or any JSON."""
        pages = _named_pages(ui)
        containers = subpage_container_ids(pages, _listed_of(ui, "master_elements"))
        return cls(
            pages=frozenset(_field(page, "id") for page in pages),
            subpages=frozenset(subpage_ids(pages)),
            containers=frozenset(c for c in containers if _named(c) is not None),
        )

    def is_subpage(self, target: str) -> bool:
        return target in (self.subpages or ())

    @property
    def destinations(self) -> list[str]:
        """The pages a move lands on: every page that is no sub-page."""
        return [page for page in self.pages if not self.is_subpage(page)]


def _named_pages(ui: Any) -> list:
    return [page for page in _listed_of(ui, "pages") if _named(_field(page, "id")) is not None]


def missing_pages(ui: Any, macros: Any = ()) -> list[MissingPage]:
    """Every page the project names outside its pages' controls that it does
    not have: the idle page, then each master's ``pages`` in turn, then each
    macro's page moves and sub-page switches, steps in order and each before
    its own branches."""
    # Imported here: the walk it answers from reads the page review, which
    # reads the macro rules that read this module.
    from openavc.ui.subpage_shows import SubpageShows

    pages = _named_pages(ui)
    names = replace(PageNames.of(ui), around=SubpageShows(ui, macros).chain_around)
    return [
        *_idle_page_missing(ui, pages, names),
        *_master_pages_missing(_listed_of(ui, "master_elements"), set(names.pages)),
        *_macro_pages_missing(macros, names),
    ]


def no_such_page(target: str, page_ids: Iterable[str]) -> str:
    """The end of every sentence about a page that is not there: the page,
    then the pages that are."""
    return f"page '{target}', which does not exist. The pages are: {_pages_listed(page_ids)}."


def wrong_move(target: str, names: PageNames) -> str | None:
    """The end of the sentence about a page move to ``target`` that cannot
    land, or None when it lands (``page_rules.reaches``): a sub-page is no
    destination, and a page that is not there ends as ``no_such_page``."""
    if names.is_subpage(target):
        return (
            f"page '{target}', which is a sub-page. A sub-page is shown in a "
            f"Sub-page Container, by a Show Sub-page action."
        )
    return None if reaches(target, names.pages) else no_such_page(target, names.destinations)


def no_such_subpage(target: str, names: PageNames) -> str | None:
    """The end of the sentence about a Sub-page Container shown ``target``,
    or None when it is one of the sub-pages: a page of another type, said as
    that, else a sub-page that is not there."""
    if names.subpages is None or target in names.subpages:
        return None
    listed = f"The sub-pages are: {_pages_listed(names.subpages)}."
    if target in names.pages:
        return f"page '{target}', which is not a sub-page. {listed}"
    return f"sub-page '{target}', which does not exist. {listed}"


def no_such_container(target: str, names: PageNames) -> str | None:
    """The end of the sentence about a switch of ``target``, or None when it
    is one of the Sub-page Containers."""
    if names.containers is None or target in names.containers:
        return None
    return (
        f"'{target}', which is not a Sub-page Container. "
        f"The Sub-page Containers are: {_pages_listed(names.containers)}."
    )


#: Why a sub-page shown in a container it is drawn around shows nothing.
_NOT_INSIDE_ITSELF = "A sub-page is not drawn inside itself"


def _chain_around(container: str, target: str, names: PageNames) -> list[tuple[str, str]] | None:
    """How sub-page ``target`` comes to be drawn around ``container``, or None
    when it never is or the caller cannot say."""
    return names.around(container, target) if names.around else None


def _links_said(target: str, chain: list[tuple[str, str]], container: str) -> str:
    """The chain from sub-page ``target`` in to ``container``, link by link."""
    said, outer = [], target
    for holder, shown in chain:
        said.append(f"'{outer}' can show '{shown}' in '{holder}'")
        outer = shown
    return ", ".join(said) + f", and '{container}' is on '{outer}'"


def opens_inside_itself(container: str, target: str, names: PageNames) -> str | None:
    """The end of the sentence about Sub-page Container ``container`` opening
    with ``target``, a sub-page it is drawn inside, or None when it is not."""
    chain = _chain_around(container, target, names)
    if chain is None:
        return None
    if not chain:
        return (
            f"sub-page '{target}', which it is on. {_NOT_INSIDE_ITSELF}, "
            f"so '{container}' opens empty."
        )
    return (
        f"sub-page '{target}', which it can be drawn inside: "
        f"{_links_said(target, chain, container)}. {_NOT_INSIDE_ITSELF}, "
        f"so '{container}' opens empty there."
    )


def switch_inside_itself(container: str, target: str, names: PageNames) -> str | None:
    """The end of the sentence about a switch that shows ``target`` in
    ``container``, a container that sub-page is drawn around, or None when it
    is not."""
    chain = _chain_around(container, target, names)
    if chain is None:
        return None
    if not chain:
        return (
            f"sub-page '{target}' in '{container}', which is on '{target}'. "
            f"{_NOT_INSIDE_ITSELF}, so the switch does nothing."
        )
    return (
        f"sub-page '{target}' in '{container}', which can be drawn inside '{target}': "
        f"{_links_said(target, chain, container)}. {_NOT_INSIDE_ITSELF}, "
        f"so the switch does nothing there."
    )


def _pages_listed(page_ids: Iterable[str]) -> str:
    """The pages, named in order; none says so rather than trailing off."""
    return ", ".join(sorted(page_ids)) or "none"


def _idle_page_missing(ui: Any, pages: list, names: PageNames) -> list[MissingPage]:
    """The idle page, when a panel cannot return to it (a page that is not
    there, or a sub-page), with the page the panel returns to instead."""
    idle = _named(_field(_field(ui, "settings"), "idle_page"))
    if idle is None or idle in names.destinations:
        return []
    stand_in = fallback_page(pages)
    instead = f", so an idle panel returns to '{_field(stand_in, 'id')}' instead" if stand_in else ""
    listed = f"The pages are: {_pages_listed(names.destinations)}."
    wrong = "is a sub-page" if names.is_subpage(idle) else "does not exist"
    return [MissingPage(IDLE_PAGE_MISSING, f"The idle page '{idle}' {wrong}{instead}. {listed}")]


def _master_pages_missing(masters: list, page_ids: set[str]) -> list[MissingPage]:
    """Each page a master's ``pages`` lists that is not there. ``*`` lists
    none: it is every page."""
    found = []
    for master in masters:
        shown = _field(master, "pages")
        master_id = _said_id(_field(master, "id"))
        for target in shown if isinstance(shown, list) else []:
            target = _named(target)
            if target is not None and target not in page_ids:
                found.append(MissingPage(
                    MASTER_PAGE_MISSING,
                    f"Master element '{master_id}' shows on {no_such_page(target, page_ids)}",
                    element=master_id,
                ))
    return found


def _macro_pages_missing(macros: Any, names: PageNames) -> list[MissingPage]:
    """Each macro step's ``ui.navigate`` that cannot land, and each
    ``ui.subpage`` naming a container or a sub-page that is not there."""
    found = []
    for macro in macros if isinstance(macros, (list, tuple)) else []:
        macro_id = _said_id(_field(macro, "id"))
        for path, step in steps_of(_field(macro, "steps")):
            found.extend(
                MissingPage(MACRO_PAGE_MISSING, f"Macro '{macro_id}' {said}", macro=macro_id, step=path)
                for said in _step_says(step, names)
            )
    return found


def _step_says(step: Any, names: PageNames) -> list[str]:
    """What is wrong with the pages one step names, each as the rest of its
    sentence; none for a step of another kind."""
    action = _field(step, "action")
    says = _STEP_SAYS.get(action) if isinstance(action, str) else None
    return says(step, names) if says else []


def _navigate_says(step: Any, names: PageNames) -> list[str]:
    target = _named(_field(step, "page"))
    wrong = None if target is None else wrong_move(target, names)
    return [f"navigates to {wrong}"] if wrong else []


def _switch_says(step: Any, names: PageNames) -> list[str]:
    """A ``ui.subpage`` step: its container, then the sub-page it shows, then
    a sub-page shown inside itself."""
    container = _named(_field(step, "container"))
    target = _named(_field(step, "page"))
    no_container = None if container is None else no_such_container(container, names)
    no_subpage = None if target is None else no_such_subpage(target, names)
    inside = None if None in (container, target) else switch_inside_itself(container, target, names)
    return [
        *([f"switches {no_container}"] if no_container else []),
        *([f"shows {no_subpage}"] if no_subpage else []),
        *([f"shows {inside}"] if inside else []),
    ]


#: The steps that name a page, each with what says what is wrong with it.
_STEP_SAYS: dict[str, Callable[[Any, PageNames], list[str]]] = {
    "ui.navigate": _navigate_says,
    "ui.subpage": _switch_says,
}


def steps_of(steps: Any) -> Iterator[tuple[str, Any]]:
    """Each step and every step its branches hold, with its path, each before
    its own branches and ``then_steps`` before ``else_steps`` (the order the
    Builder's ``placedSteps`` walks). A stack rather than recursion, so a
    macro nested past Python's own limit is walked too."""
    stack = _indexed("steps", steps)[::-1]
    while stack:
        path, step = stack.pop()
        yield path, step
        branches = [
            *_indexed(f"{path}.then_steps", _field(step, "then_steps")),
            *_indexed(f"{path}.else_steps", _field(step, "else_steps")),
        ]
        stack.extend(branches[::-1])


def _indexed(prefix: str, steps: Any) -> list[tuple[str, Any]]:
    """The steps of a list, each with its path under ``prefix``; anything else, none."""
    return [(f"{prefix}[{i}]", step) for i, step in enumerate(steps)] if isinstance(steps, list) else []


def _field(holder: Any, name: str) -> Any:
    """``holder``'s ``name``, a mapping's key or a model's attribute, else
    None. No name read here is an attribute of a JSON value that is not an
    object, so a string, number or list holds none of them."""
    if isinstance(holder, Mapping):
        return holder.get(name)
    return getattr(holder, name, None)


def _listed_of(holder: Any, name: str) -> list:
    """``holder``'s ``name`` when it is a list, else none."""
    value = _field(holder, name)
    return list(value) if isinstance(value, (list, tuple)) else []


def _named(value: Any) -> str | None:
    """The name ``value`` gives, or None: only a non-empty string names anything."""
    return value if isinstance(value, str) and value else None


def _said_id(value: Any) -> str:
    """An id as a sentence names it: itself, or its text when it is no string."""
    return value if isinstance(value, str) else "?" if value is None else str(value)
