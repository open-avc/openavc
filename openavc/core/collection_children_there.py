"""Which child entity of another make of device each one a collection uses becomes.

It can be of any type there, so each is known by its type and its id
(``channel:3``). One called the same is the one, and so is the only one for the
only one used. Any other is asked, the next that nothing uses picked to be
looked at, and which type it is says what the rest of the collection's are.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property

from openavc.core.collection_alike import said
from openavc.core.collection_children import USED, Found, Settled, busy_in, child_words, children_of, free_first, kept_in, written_in
from openavc.core.collection_choice import Option
from openavc.core.collection_file import Children
from openavc.core.collection_room import Room
from openavc.core.not_connected import closed_name

#: Said of one while nothing says which type it is there, and the device has none to pick from.
CHOOSE_FIRST = "Choose what it does first."


@dataclass(frozen=True)
class ChildrenThere:
    """``type_`` is the type that stands for the one the collection uses,
    empty while nothing says which. The next free one is picked with ``suggests``."""

    room: Room
    device: str
    type_: str
    suggests: bool

    def found(self, uses: Children) -> dict[str, Found]:
        """What each one in ``uses`` becomes."""
        if not self._held:
            return {}
        if not any(self._held.values()):
            return self._not_said_yet(uses)
        busy, names = busy_in(self.room, self.device, self.type_, uses), sorted(uses.used)
        settled = self._settled(uses, busy)
        return {name: Found(self._options(busy, is_any=name == names[0] or not self.type_), settled[name]) for name in names}

    @cached_property
    def _held(self) -> dict[str, dict[str, str]]:
        """Every one the device has, by its type."""
        return {type_: children_of(self.room, self.device, type_) for type_ in self.room.shape(self.device).child_types}

    @property
    def _has(self) -> dict[str, str]:
        return self._held.get(self.type_, {})

    def _not_said_yet(self, uses: Children) -> dict[str, Found]:
        """A device that has not said which it has keeps those it was saved
        with, once it is known what they are there."""
        kept = kept_in(self.room, self.device, self.type_, {closed_name(name): name for name in uses.used})
        if not self.type_:
            return {name: Found([], Settled("", note=CHOOSE_FIRST)) for name in kept}
        typed = written_in(self.room.shape(self.device), self.type_, typed_id(self.type_, ""))
        return {name: Found([], one._replace(id=typed_id(self.type_, one.id)), typed) for name, one in kept.items()}

    def _settled(self, uses: Children, busy: set[str]) -> dict[str, Settled]:
        known = self._known(uses)
        free = iter([id_ for id_ in self._has if id_ not in busy and id_ not in known.values()])
        likely = {name: next(free, "") if self.suggests and not uses.fixed else "" for name in sorted(uses.used.keys() - known.keys())}
        return {
            name: Settled(typed_id(self.type_, id_) if id_ else "", ask=name in likely, note=uses.fixed)
            for name, id_ in {**known, **likely}.items()
        }

    def _known(self, uses: Children) -> dict[str, str]:
        """Those called the same there, and the only one for the only one."""
        if len(uses.used) == len(self._has) == sum(map(len, self._held.values())) == 1:
            return dict(zip(uses.used, self._has))
        return {name: id_ for name, called in uses.used.items() if (id_ := _by_name(called, self._has))}

    def _options(self, busy: set[str], is_any: bool) -> list[Option]:
        """Those of its type first, and with ``is_any`` every other after them."""
        others = [type_ for type_ in self._held if type_ != self.type_] if is_any else []
        return [
            *(self._option(self.type_, id_, USED if id_ in busy else "") for id_ in free_first(self._has, busy)),
            *(self._option(type_, id_) for type_ in others for id_ in self._held[type_]),
        ]

    def _option(self, type_: str, id_: str, note: str = "") -> Option:
        return Option(typed_id(type_, id_), child_words(type_, id_, self._held[type_][id_]), note)


def typed_id(child_type: str, id_: str) -> str:
    """A child entity with its type, as another make's is answered."""
    return f"{child_type}:{id_}"


def type_by_name(children: Callable[[str], Mapping[str, str]], types: Iterable[str], uses: Children | None) -> str:
    """The only type there with a child entity of the same name as one that is used."""
    names = {label for label in (uses.used.values() if uses else ()) if label}
    found = [type_ for type_ in (types if names else ()) if any(_by_name(name, children(type_)) for name in names)]
    return found[0] if len(found) == 1 else ""


def _by_name(label: str, has: Mapping[str, str]) -> str:
    """The only one called the same, empty for none or several."""
    found = [id_ for id_, called in has.items() if label and called and said(called) == said(label)]
    return found[0] if len(found) == 1 else ""
