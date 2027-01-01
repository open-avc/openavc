"""Taking out what one add of a collection brought: THE rule Undo and Remove share.

A part goes when nothing that stays uses it and nobody has changed it since,
or when a person asks for those to go too.
What stays keeps what it uses, and of the same add what it sets off (the macro a
button's press starts), and so on to the end. A page that came whole goes or
stays with everything on it. Each part that stays is said, with why.

One that was open to be changed goes with all that was made for it
(``core/collection/belongs``). What stays of it is an add from then on.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from itertools import chain
from typing import Any, NamedTuple
from uuid import uuid4

from openavc.core.asset_references import asset_users
from openavc.core.collection.elsewhere import Elsewhere, elsewhere
from openavc.core.collection.record import Part, content, drop, is_changed, mark, parts_of, set_in, words
from openavc.core.collection.names import CONTROL, EVENT, IMAGE, LISTEN, MACRO, PAGE, SCRIPT, THEME, VARIABLE, Ref, in_words
from openavc.core.collection.refs import References
from openavc.core.collection.room import Room
from openavc.core.collection.script import words_in
from openavc.core.project_loader import AddedCollection


class Stays(NamedTuple):
    name: str
    why: str
    kind: str = ""


@dataclass
class TakeOut:
    """What goes, and what stays."""

    goes: list[Part] = field(default_factory=list)
    stays: list[Stays] = field(default_factory=list)
    #: What each part that goes is called.
    names: dict[Part, str] = field(default_factory=dict)
    #: How many of the parts somebody has changed since they came in.
    changed: int = 0
    #: What undoing it is asked with (``core/collection/undo``), empty when it cannot be.
    undo: str = ""

    def ids(self, kind: str) -> list[str]:
        """What goes of one kind."""
        return [part.id for part in self.goes if part.kind == kind]


def plan(room: Room, record: AddedCollection, with_changed: bool = False) -> TakeOut:
    """What taking an add out would do, with nothing changed. What somebody
    has changed since goes only ``with_changed``."""
    here = [part for part in parts_of(record) if content(room, part) is not None]
    changed = [part for part in here if is_changed(room, record, part)]
    why = {} if with_changed else dict.fromkeys(changed, "It has been changed since it was added.")
    everything = _everything(room, record)
    going = set(here) - why.keys()
    while kept := _kept(everything, going, why):
        why |= kept
        going -= kept.keys()
    goes = [part for part in here if part in going]
    return TakeOut(goes, [Stays(words(room, part), why[part], part.kind) for part in here if part in why],
                   {part: words(room, part) for part in goes}, len(changed))


def _everything(room: Room, record: AddedCollection) -> list[Owner]:
    """What the project holds, as it bears on taking this one out."""
    held = list(owners(room, set(record.parts.get(PAGE, ()))))
    if record.editing is None:
        return held
    # The scripts the project had can have no name in them that this one was given since.
    return [replace(owner, may_use=set()) for owner in held]


def _kept(everything: list[Owner], going: set[Part], why: Mapping[Part, str]) -> dict[Part, str]:
    """Each part still going that something staying needs, with what needs it."""
    kept: dict[Part, str] = {}
    for owner in (owner for owner in everything if owner.part not in going):
        kept |= {part: f"{owner.name} may use it." for part in owner.may_use & going}
        kept |= {part: f"{owner.name} uses it." for part in _needed(owner, everything, owner.part in why) & going}
    return kept


def _needed(owner: Owner, everything: list[Owner], came_with_it: bool) -> set[Part]:
    """What has to stay for ``owner`` to go on working."""
    woken = {other.part for other in everything if other.part and other.hears & owner.sets_off} if came_with_it else set()
    return owner.uses | woken


def take_out(room: Room, record: AddedCollection, with_changed: bool = False) -> TakeOut:
    """Take an add out of the room's project, its record too. The files that
    go with it are the caller's to remove (its SCRIPT, IMAGE and THEME parts)."""
    done, project = plan(room, record, with_changed), room.project
    went = set(done.goes)
    on_pages = {Part(CONTROL, element.id) for page in project.ui.pages if Part(PAGE, page.id) in went for element in page.elements}
    drop(project, went)
    project.added_collections = [
        *(held for held in project.added_collections if held.id != record.id and not _went_with_it(room, held, went | on_pages)),
        *_left_of(room, record, went),
    ]
    themes = {id_: theme for id_, theme in room.files.themes().items() if Part(THEME, id_) not in went}
    done.goes = [part for part in done.goes if part.kind != IMAGE or not asset_users(project, part.id, themes=themes)]
    return done


def _went_with_it(room: Room, held: AddedCollection, went: set[Part]) -> bool:
    """Whether the last of another add went with this one, as of one put on a page that was open."""
    parts = set(parts_of(held))
    return held.editing is None and not parts.isdisjoint(went) and not any(content(room, part) is not None for part in parts - went)


def _left_of(room: Room, record: AddedCollection, went: set[Part]) -> list[AddedCollection]:
    """What stays of one that was open, as an add of its own, to be taken out like any other."""
    stays = [part for part in parts_of(record) if part not in went and content(room, part) is not None]
    if record.editing is None or not stays:
        return []
    parts: dict[str, dict[str, str]] = {}
    for part in stays:
        parts.setdefault(part.kind, {})[part.id] = mark(set_in(room, part))
    return [record.model_copy(update={"id": uuid4().hex, "parts": parts, "editing": None})]


@dataclass
class Owner:
    """Something in the project with what it names: a part, or None for what
    can never go. ``hears`` is what sets it off, an event, a control, a
    macro or a page, and ``sets_off`` the events it sends and those that are
    it. ``may_use`` are the words of a script that may be a part's name."""

    part: Part | None
    name: str
    uses: set[Part] = field(default_factory=set)
    hears: set[Part] = field(default_factory=set)
    sets_off: set[Part] = field(default_factory=set)
    may_use: set[Part] = field(default_factory=set)

    def read(self, room: Room, walk: Callable[[References], Any]) -> Owner:
        walk(room.walk(self._visit))
        return self

    def _visit(self, ref: Ref, where: str) -> str:
        part = Part(ref.kind, ref.name)
        self.uses.add(part)
        if ref.use == LISTEN:
            self.hears.add(part)
        elif ref.kind == EVENT:
            self.sets_off.add(part)
        return ref.name


def owners(room: Room, whole: set[str]) -> Iterator[Owner]:
    """Everything in the project. ``whole`` are the pages that came whole."""
    pages = room.project.ui.pages
    on_whole = {Part(CONTROL, element.id): Part(PAGE, page.id) for page in pages if page.id in whole for element in page.elements}
    on_pages = (owner for page in pages for owner in _on_page(room, page.model_dump(mode="json"), page.id in whole))
    for owner in chain(on_pages, _off_pages(room)):
        owner.uses |= {on_whole[used] for used in owner.uses if used in on_whole}
        yield owner


def _on_page(room: Room, page: dict[str, Any], whole: bool) -> Iterator[Owner]:
    here = Part(PAGE, page["id"])
    yield Owner(here, page["name"], sets_off={here}).read(room, lambda walk: walk.page({**page, "elements": []}))
    for element in page["elements"]:
        own = Part(CONTROL, element["id"])
        owner = Owner(here, page["name"]) if whole else Owner(own, in_words(element), {here})
        owner.sets_off.add(own)
        if element.get("parent"):
            owner.uses.add(Part(CONTROL, element["parent"]))
        yield owner.read(room, lambda walk, held=element: walk.control(held))


def _off_pages(room: Room) -> Iterator[Owner]:
    project = room.project
    for other in elsewhere(room):
        yield Owner(None, other.name, _named_in(other)).read(room, other.read)
    for macro in project.macros:
        held = macro.model_dump(mode="json")
        own = Part(MACRO, macro.id)
        yield Owner(own, macro.name, sets_off={own}).read(room, lambda walk, held=held: walk.macro(held))
    for variable in project.variables:
        held = variable.model_dump(mode="json")
        yield Owner(Part(VARIABLE, variable.id), variable.label or variable.id).read(room, lambda walk, held=held: walk.variable(held))
    for script in project.scripts:
        own = Owner(Part(SCRIPT, script.id), f"{script.id}.py", may_use=_parts_called(words_in(room.source(script.id))))
        yield own.read(room, lambda walk, id_=script.id: room.read_script(id_, walk))
    for id_, theme in room.files.themes().items():
        yield Owner(Part(THEME, id_), f"The theme {theme.get('name') or id_}").read(room, lambda walk, held=theme: walk.theme(deepcopy(held)))


def _named_in(other: Elsewhere) -> set[Part]:
    return _parts_called(other.words) | {Part(PAGE, id_) for id_ in other.pages}


def _parts_called(words: Iterable[str]) -> set[Part]:
    """Whatever has one of these words for its id."""
    return {Part(kind, word) for kind in (PAGE, CONTROL, MACRO, VARIABLE) for word in words}
