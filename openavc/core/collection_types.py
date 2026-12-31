"""Which type of child entity on another make of device stands for each type a
collection uses: a zone here can be a channel there.

One type there stands for each. What a person picked says which: the child
entity itself, or a command or a status that is about one. Before that it is
the only type there is, the one with a child entity of the same name, or the
one whose commands and statuses are the closest to what the collection does.
Where several are as close none is, and all of them are there to pick from.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from openavc.core.collection_alike import said
from openavc.core.collection_between import DOES, REPORTS, Between
from openavc.core.collection_choice import without_role
from openavc.core.collection_names import CHILD
from openavc.core.collection_offer import Doing
from openavc.core.collection_there import Command
from openavc.core.collection_told import Use
from openavc.core.collection_wants import Want
from openavc.core.collection_ways import sure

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
        uses = {f"{DOES}:{use.key}" for use in self._does(type_)}
        for key, answer in given.items():
            if key in uses:
                yield from _types_of(self.between.there.command(answer.partition("?")[0]))
            elif key.startswith(f"{REPORTS}:{type_}.*"):
                yield answer.partition(".*")[0]

    def _does(self, type_: str) -> list[Use]:
        """What the collection does to child entities of a type."""
        return [use for use in self.want.does if type_ in dict(use.children).values()]

    # --- What is alike ---

    def _closest(self, type_: str, there: list[str]) -> str:
        doings = [*{use.command: Doing.of(use, self.between.role) for use in self._does(type_)}.values()]
        same = [offer.command for doing in doings if (offer := sure(doing, self.between.there))]
        if known := [one for command in same for one in _types_of(command)]:
            return known[0]
        return self._likeliest(type_, doings, there) if self.between.suggests else ""

    def _likeliest(self, type_: str, doings: list[Doing], there: list[str]) -> str:
        """The one that all of it together is clearly the closest to."""
        found = [*map(self._by_command, doings), *map(self._by_reading, self._readings(type_))]
        close = {one: _SAME_NAME * (said(one) == said(type_)) + sum(each.get(one, 0) for each in found) for one in there}
        first, second, *_rest = sorted(close, key=lambda one: -close[one])
        return first if close[first] - close[second] > _CLEARLY * close[first] else ""

    def _readings(self, type_: str) -> list[str]:
        return [reading for reading in self.want.reads if reading.startswith(f"{type_}.*.")]

    def _by_command(self, doing: Doing) -> dict[str, float]:
        """How close the closest command about each type is to one."""
        found: dict[str, float] = {}
        for command in self.between.there.commands:
            for one in _types_of(command):
                found[one] = max(found.get(one, 0), self.between.likely.command(doing.command, command).much)
        return found

    def _by_reading(self, reading: str) -> dict[str, float]:
        found: dict[str, float] = {}
        for id_, near in self.between.likely.readings(self.between.was(reading)).items():
            one = id_.partition(".*")[0]
            found[one] = max(found.get(one, 0), near.much)
        return found


def _types_of(command: Command) -> list[str]:
    """The types of child entity a command is given."""
    return [one.child_type for one in command.settings.values() if one.child_type]
