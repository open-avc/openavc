"""One place collections are kept, and what can be done with those in it: this
system's own (``core/collection_library``) and each driver's
(``core/driver_collections``) are the same to whoever asks for one.

No two in a place have the same name, whatever its case: a second one replaces
the first or takes the next free name, as the person says (:class:`NameTaken`).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Container
from dataclasses import dataclass
from threading import RLock
from uuid import uuid4

from openavc.core.collection_choice import Check
from openavc.core.collection_file import Collection, CollectionUnusable, write_file

REPLACE, KEEP_BOTH = "replace", "keep_both"

_NAME_MOST = 100


class NoSuchCollection(LookupError):
    """No collection has this id."""


class NameTaken(ValueError):
    """Another collection has the name. ``id`` is the one that has it."""

    def __init__(self, id_: str, name: str, whose: str = "You already have") -> None:
        super().__init__(f"{whose} a collection called {name}.")
        self.id = id_


@dataclass(frozen=True)
class Kept:
    """One collection. ``version`` changes whenever its content does,
    ``unread`` is whether its scripts came from elsewhere and are not read yet,
    and ``misfits`` are what it uses that the driver it is in does not have."""

    collection: Collection
    version: str
    changed: float
    unread: bool = False
    misfits: tuple[Check, ...] = ()


@dataclass(frozen=True)
class Broken:
    """One that cannot be used, and why. ``name`` is the collection's, empty
    when its file does not say."""

    id: str
    name: str
    why: str


class Shelf(ABC):
    #: Who has the one a name is taken by.
    whose = "You already have"

    def __init__(self) -> None:
        #: Held while a name is found free and taken, so that two asked for at once are two.
        self._changing = RLock()

    # --- What each place does its own way ---

    @abstractmethod
    def all(self) -> tuple[list[Kept], list[Broken]]:
        """Every collection by name, and each that cannot be used."""

    @abstractmethod
    def _held(self, id_: str) -> Kept | Broken:
        """One by its id. :class:`NoSuchCollection` when there is none."""

    @abstractmethod
    def read(self, id_: str) -> None:
        """Somebody has been shown the scripts of one that came from elsewhere."""

    @abstractmethod
    def remove(self, id_: str) -> None: ...

    @abstractmethod
    def _write(self, collection: Collection, unread: bool) -> Kept:
        """Keep one under its id, in the place of any other that has it."""

    def _new_id(self) -> str:
        return uuid4().hex

    # --- What they all do ---

    def get(self, id_: str) -> Kept:
        """One collection. A ``CollectionUnusable`` when it cannot be used."""
        entry = self._held(id_)
        if isinstance(entry, Broken):
            raise CollectionUnusable(entry.why)
        return entry

    def file(self, id_: str) -> bytes:
        """The file of one, for a download."""
        return write_file([self.get(id_).collection])

    def keep(self, collection: Collection, clash: str = "", *, unread: bool = False) -> Kept:
        """Save one that is not here yet. ``clash`` is what to do about another
        of its name: ``REPLACE`` it or ``KEEP_BOTH``; without it, that raises
        :class:`NameTaken`."""
        with self._changing:
            other = self._named(collection.name)
            if other is None:
                id_ = self._new_id()
            elif clash == REPLACE:
                id_ = other.id
            elif clash == KEEP_BOTH:
                taken = {kept.collection.name.casefold() for kept in self.all()[0]}
                id_, collection = self._new_id(), collection.model_copy(update={"name": free_name(collection.name, taken)})
            else:
                raise NameTaken(other.id, other.name, self.whose)
            return self._write(collection.model_copy(update={"id": id_}), unread)

    def put(self, id_: str, collection: Collection, clash: str = "") -> Kept:
        """One that was changed, in the place of the one it was, under the name
        and description that has now. It is kept as a new one when that was
        deleted since, or to ``KEEP_BOTH``."""
        with self._changing:
            try:
                now = self.get(id_).collection
            except NoSuchCollection:
                return self.keep(collection, KEEP_BOTH)
            if clash == KEEP_BOTH:
                return self.keep(collection.model_copy(update={"name": now.name, "description": now.description}), KEEP_BOTH)
            return self._write(collection.model_copy(update={"id": id_, "name": now.name, "description": now.description}), False)

    def describe(self, id_: str, name: str | None = None, description: str | None = None) -> Kept:
        """Give one another name or description."""
        with self._changing:
            kept = self.get(id_)
            name = kept.collection.name if name is None else name
            other = self._named(name)
            if other is not None and other.id != id_:
                raise NameTaken(other.id, other.name, self.whose)
            given = {"name": name} | ({} if description is None else {"description": description})
            collection = Collection.model_validate({**kept.collection.model_dump(exclude={"id"}), **given})
            return self._write(collection.model_copy(update={"id": id_}), kept.unread)

    def _named(self, name: str) -> Collection | None:
        return next((k.collection for k in self.all()[0] if k.collection.name.casefold() == name.casefold()), None)


def free_name(name: str, taken: Container[str]) -> str:
    """``name``, or with the first number after it that makes it one not
    ``taken``, which has names in small letters."""
    numbered, number = name, 1
    while numbered.casefold() in taken:
        number += 1
        numbered = f"{name[:_NAME_MOST - len(str(number)) - 1]} {number}"
    return numbered


def by_name(kept: list[Kept]) -> list[Kept]:
    return sorted(kept, key=lambda entry: entry.collection.name.casefold())
