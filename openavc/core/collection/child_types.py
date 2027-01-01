"""Which type of child entity on another make of device stands for each type a
collection uses: a zone here can be a channel there.

One type there stands for each. What a person picked says which: the child
entity itself, or a command or a status that is about one. Before that it is
the only type there is, the one with a child entity of the same name, or the
one whose commands and statuses are the closest to what the collection does.
One that has a place for more of it goes before one that has a single command of
the same name: ``Set Output Level`` can be a zone's here and an output's there.
Where several are as close none is, and all of them are there to pick from.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass

from openavc.core.collection.alike import said
from openavc.core.collection.between import DOES, REPORTS, Between
from openavc.core.collection.choice import without_role
from openavc.core.collection.likely import NOT_ENOUGH, Near
from openavc.core.collection.names import CHILD
from openavc.core.collection.offer import Doing
from openavc.core.collection.there import Command
from openavc.core.collection.wants import Want
from openavc.core.collection.ways import sure
from openavc.ui.matrix_inference import is_source_param

#: How much closer than the next one a type has to be, of how close it is.
_CLEARLY = 1 / 3
#: What being called the same is worth, beside everything that is alike.
_SAME_NAME = 2.0


@dataclass(frozen=True)
class Types:
    """``answers`` is what a person picked, by a choice's key, in the order
    they did, and ``named`` finds the type of one by the name it had."""

    between: Between
    want: Want
    answers: Mapping[str, str]
    named: Callable[[str], str]

    def settle(self) -> None:
        """Set the type for each of the collection's that has one."""
        there = [*self.between.there.child_types]
        for type_ in self._used() if there else ():
            found = self._picked(type_) or (there[0] if len(there) == 1 else "") or self.named(type_) or self._closest(type_, there)
            if found:
                self.between.types.setdefault(type_, found)

    def _used(self) -> list[str]:
        """Each type the collection uses, not known yet."""
        used = [*self.between.role.children, *(type_ for use in self.want.does for _name, type_ in use.children)]
        read = [reading.partition(".*")[0] for reading in self.want.reads if ".*" in reading]
        return [type_ for type_ in dict.fromkeys([*used, *read]) if type_ not in self.between.types]

    # --- What a person picked ---

    def _picked(self, type_: str) -> str:
        return next((found for found in self._of_answers(type_) if found in self.between.there.child_types), "")

    def _of_answers(self, type_: str) -> Iterator[str]:
        """The type each answer about a child entity of one type is of: those
        that are chosen themselves come before the rest, by their ids, since
        the first is the one that can be of any type (``ChildrenThere``)."""
        given = {without_role(key): answer for key, answer in self.answers.items() if answer}
        yield from (given[key].partition(":")[0] for key in sorted(given) if key.startswith(f"{CHILD}:{type_}:"))
        does = {f"{DOES}:{doing.use.key}": doing for doing in self._does(type_)}
        for key, answer in given.items():
            if key in does:
                yield from _types_for(type_, does[key], self.between.there.command(answer.partition("?")[0]))
            elif key.startswith(f"{REPORTS}:{type_}.*"):
                yield answer.partition(".*")[0]

    def _does(self, type_: str) -> list[Doing]:
        """What the collection does to child entities of a type."""
        return [Doing.of(use, self.between.role) for use in self.want.does if type_ in dict(use.children).values()]

    # --- What is alike ---

    def _closest(self, type_: str, there: list[str]) -> str:
        doings = [*{doing.use.command: doing for doing in self._does(type_)}.values()]
        found = [*(self._by_command(type_, doing) for doing in doings), *map(self._by_reading, self._readings(type_))]
        most = _with_the_most(found, there)
        same = [(doing, offer.command) for doing in doings if (offer := sure(doing, self.between.there))]
        if known := [one for doing, command in same for one in _types_for(type_, doing, command) if one in most]:
            return known[0]
        return self._likeliest(type_, found, there, most) if self.between.suggests else ""

    def _likeliest(self, type_: str, found: list[_ByType], there: list[str], most: list[str]) -> str:
        """The one that all of it together is clearly the closest to, or is the
        closest to and has the most of it."""
        close = {one: _SAME_NAME * (said(one) == said(type_)) + sum(_near(each, one).much for each in found) for one in there}
        first, second, *_rest = sorted(close, key=lambda one: -close[one])
        return first if most == [first] or close[first] - close[second] > _CLEARLY * close[first] else ""

    def _readings(self, type_: str) -> list[str]:
        return [reading for reading in self.want.reads if reading.startswith(f"{type_}.*.")]

    def _by_command(self, type_: str, doing: Doing) -> _ByType:
        """How close the closest command about each type is to one."""
        return _closest_of(
            (one, self.between.likely.command(doing.command, command))
            for command in self.between.there.commands for one in _types_for(type_, doing, command)
        )

    def _by_reading(self, reading: str) -> _ByType:
        near = self.between.likely.readings(self.between.was(reading))
        return _closest_of((id_.partition(".*")[0], one) for id_, one in near.items() if ".*" in id_)


#: How close the closest thing about each type of child entity is to one the collection does or shows.
_ByType = Mapping[str, Near]


def _near(found: _ByType, type_: str) -> Near:
    return found.get(type_, Near())


def _closest_of(each: Iterable[tuple[str, Near]]) -> _ByType:
    found: dict[str, Near] = {}
    for type_, near in each:
        before = _near(found, type_)
        found[type_] = Near(max(before.much, near.much), max(before.says, near.says))
    return found


def _with_the_most(found: list[_ByType], there: list[str]) -> list[str]:
    """The types with a place for the most of what the collection does and shows."""
    has = {type_: sum(_near(each, type_).says > NOT_ENOUGH for each in found) for type_ in there}
    return [type_ for type_ in there if has[type_] == max(has.values())]


def _types_for(type_: str, doing: Doing, command: Command) -> list[str]:
    """The types of child entity a command is given. Of several, those that are
    a route's source where one of ``type_`` is in what is done, or not where it is not."""
    sides = {is_source_param(name) for name, one in doing.use.children if one == type_}
    there = [one for one in command.settings.values() if one.child_type]
    return [one.child_type for one in there if len(there) == 1 or is_source_param(one.id) in sides]
