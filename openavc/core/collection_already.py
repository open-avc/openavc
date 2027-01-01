"""What a project has already of what a collection does.

A collection added again is for the next device or child entity, and another
one is for the same: the presets of the camera whose arrows were just added. So
one is passed over when most of what the collection does is there for it, and
not because something else in the project uses it. What a collection does with
child entities says nothing of the device while that has one left.

On another make of device the names are others, so what is there is known by
what the collections added to it did with their own (``MadeFor``).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from functools import cached_property

from openavc.core.collection_children import busy_in, children_of
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_names import CHILD
from openavc.core.collection_room import Room
from openavc.core.collection_told import Use
from openavc.core.collection_wants import Want
from openavc.core.not_connected import closed_name
from openavc.core.project_loader import MadeFor


@dataclass(frozen=True)
class Already:
    """What is there on one device of what a collection does with ``role``."""

    room: Room
    device: str
    role: DeviceRole
    want: Want

    def has_it(self) -> bool:
        """Whether the device has it, or has no child entity left without it."""
        own = self.want.its_own
        if own:
            return _is_most(own, self.room.asks(self.device).its_own) if self._is_same else _is_most(_names(own), self._done_here)
        return any(self._has_none_left(type_) for type_ in self.role.children)

    def children(self, child_type: str, type_there: str) -> set[str]:
        """The child entities of ``type_there`` that have what the collection
        does with one of ``child_type``. One that is used in a way nobody can
        read, given to a script, counts as well."""
        done = self._done_to(child_type, type_there) if self._is_same else self._made_to(type_there)
        used = busy_in(self.room, self.device, type_there, self.role.children[child_type])
        return {name for name in used if done.get(name, True)}

    @property
    def _is_same(self) -> bool:
        return self.room.devices[self.device].driver == self.role.driver

    def _has_none_left(self, child_type: str) -> bool:
        type_there = child_type if self._is_same else next((one.types[child_type] for one in self._made if child_type in one.types), "")
        uses = self.role.children[child_type]
        needed = {closed_name(name) for name in uses.used if name not in uses.picked}
        there = children_of(self.room, self.device, type_there).keys() or needed
        return bool(type_there) and len(there - self.children(child_type, type_there)) < len(needed)

    def _done_to(self, child_type: str, type_there: str) -> dict[str, bool]:
        """Whether it is there for each that something is done with."""
        picked = self.role.children[child_type].picked
        wanted = [done for (type_, name), done in self.want.on.items() if type_ == child_type and name not in picked]
        there = {name: done for (type_, name), done in self.room.asks(self.device).on.items() if type_ == type_there}
        return {name: any(_is_most(one, done) for one in wanted) for name, done in there.items() if wanted}

    # --- On another make ---

    @cached_property
    def _made(self) -> list[MadeFor]:
        """What the collections added to the device are there."""
        return [one.made_for[self.device] for one in self.room.project.added_collections if self.device in one.made_for]

    @property
    def _done_here(self) -> set[str]:
        its = self.room.asks(self.device)
        named = {*its.commands, *its.reads}
        return named and named.union(*map(_kept, self._made))

    def _made_to(self, type_there: str) -> dict[str, bool]:
        """Whether it is there for each that a collection was added for."""
        found: dict[str, bool] = {}
        wanted = {*self.role.commands, *self.role.readings}
        for one in self._made:
            for name in _added_for(one, type_there):
                found[name] = found.get(name, False) or _is_most(wanted, _kept(one))
        return found


def _names(done: Collection[Use | str]) -> set[str]:
    return {one.command if isinstance(one, Use) else one for one in done}


def _added_for(made: MadeFor, type_there: str) -> set[str]:
    """The child entities of one type that a collection was added for."""
    typed = [answer.partition(":") for key, answer in made.answers.items() if key.startswith(f"{CHILD}:")]
    return {name for type_, _, name in typed if type_ == type_there}


def _kept(made: MadeFor) -> set[str]:
    return {*made.role.get("commands", ()), *made.role.get("readings", ())}


def _is_most(wanted: Collection[object], there: Collection[object]) -> bool:
    return 2 * len(set(wanted).intersection(there)) > len(wanted)
