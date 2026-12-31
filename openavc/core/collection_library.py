"""THE collections kept on this system: a file each in the data folder's
``collections/``, in the format every collection has (``core/collection_file``),
so a download is the file as it is.

No two have the same name, whatever its case: a second one replaces the first
or takes the next free name, as the person says (:class:`NameTaken`). One that
came in as a file is marked, with an empty ``<id>.unread`` beside it, until
somebody here has been shown the scripts it would run.

A file that cannot be used (a newer release wrote it, or it is damaged) is
listed with why, and stops none of the others.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from uuid import uuid4

from openavc.core.collection_file import Collection, CollectionUnusable, name_in, open_one, write_file
from openavc.utils.fileio import atomic_write_bytes, private_dir

FOLDER = "collections"
REPLACE, KEEP_BOTH = "replace", "keep_both"

_ID = re.compile(r"[0-9a-f]{32}")
_NAME_MOST = 100


class NoSuchCollection(LookupError):
    """No collection has this id."""


class NameTaken(ValueError):
    """Another collection has the name. ``id`` is the one that has it."""

    def __init__(self, id_: str, name: str) -> None:
        super().__init__(f"You already have a collection called {name}.")
        self.id = id_


@dataclass(frozen=True)
class Kept:
    """One collection. ``version`` changes whenever its content does, and
    ``unread`` is whether its scripts came from elsewhere and are not read yet."""

    collection: Collection
    version: str
    changed: float
    unread: bool = False


@dataclass(frozen=True)
class Broken:
    """A file here that cannot be used, and why. ``name`` is the collection's,
    empty when the file does not say."""

    id: str
    name: str
    why: str


class Library:
    def __init__(self, data_dir: Path) -> None:
        self.folder = data_dir / FOLDER
        self._read: dict[Path, tuple[tuple[int, int], Kept | Broken]] = {}
        #: Held while a name is found free and taken, so that two asked for at once are two.
        self._changing = RLock()

    # --- Reading ---

    def all(self) -> tuple[list[Kept], list[Broken]]:
        """Every collection by name, and each file that cannot be used."""
        held = [self._at(path) for path in sorted(self.folder.glob("*.json")) if _ID.fullmatch(path.stem)]
        kept = [entry for entry in held if isinstance(entry, Kept)]
        kept.sort(key=lambda entry: entry.collection.name.casefold())
        return kept, [entry for entry in held if isinstance(entry, Broken)]

    def get(self, id_: str) -> Kept:
        """One collection. A ``CollectionUnusable`` when its file cannot be used."""
        entry = self._at(self._path(id_))
        if isinstance(entry, Broken):
            raise CollectionUnusable(entry.why)
        return entry

    def file(self, id_: str) -> bytes:
        """The file, for a download."""
        return write_file([self.get(id_).collection])

    def _path(self, id_: str) -> Path:
        path = self.folder / f"{id_}.json"
        if not _ID.fullmatch(id_) or not path.is_file():
            raise NoSuchCollection("That collection is no longer here.")
        return path

    def _at(self, path: Path) -> Kept | Broken:
        """A file as it is on disk now, read again only when it has changed."""
        about = path.stat()
        stamp = (about.st_mtime_ns, about.st_size)
        if self._read.get(path, (None,))[0] != stamp:
            self._read[path] = (stamp, self._opened(path, about.st_mtime))
        return self._read[path][1]

    def _opened(self, path: Path, changed: float) -> Kept | Broken:
        raw = path.read_bytes()
        try:
            collection = open_one(raw)
        except CollectionUnusable as error:
            return Broken(path.stem, name_in(raw), str(error))
        collection.id = path.stem
        return Kept(collection, hashlib.sha256(raw).hexdigest(), changed, _mark(path).exists())

    # --- Changing ---

    def keep(self, collection: Collection, clash: str = "", *, unread: bool = False) -> Kept:
        """Save one that is not here yet. ``clash`` is what to do about another
        of its name: ``REPLACE`` it or ``KEEP_BOTH``; without it, that raises
        :class:`NameTaken`."""
        with self._changing:
            other = self._named(collection.name)
            if other is None:
                id_ = uuid4().hex
            elif clash == REPLACE:
                id_ = other.id
            elif clash == KEEP_BOTH:
                id_, collection = uuid4().hex, collection.model_copy(update={"name": self._free(collection.name)})
            else:
                raise NameTaken(other.id, other.name)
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
                raise NameTaken(other.id, other.name)
            given = {"name": name} | ({} if description is None else {"description": description})
            collection = Collection.model_validate({**kept.collection.model_dump(), **given})
            return self._write(collection, kept.unread)

    def read(self, id_: str) -> None:
        """Somebody has been shown the scripts of one that came from elsewhere."""
        path = self._path(id_)
        _mark(path).unlink(missing_ok=True)
        self._read.pop(path, None)

    def remove(self, id_: str) -> None:
        path = self._path(id_)
        path.unlink(missing_ok=True)
        _mark(path).unlink(missing_ok=True)
        self._read.pop(path, None)

    def _named(self, name: str) -> Collection | None:
        return next((k.collection for k in self.all()[0] if k.collection.name.casefold() == name.casefold()), None)

    def _free(self, name: str) -> str:
        number = 2
        while True:
            numbered = f"{name[:_NAME_MOST - len(str(number)) - 1]} {number}"
            if self._named(numbered) is None:
                return numbered
            number += 1

    def _write(self, collection: Collection, unread: bool) -> Kept:
        raw, path = write_file([collection]), private_dir(self.folder) / f"{collection.id}.json"
        if unread:
            _mark(path).touch()
        atomic_write_bytes(path, raw)
        if not unread:
            _mark(path).unlink(missing_ok=True)
        self._read.pop(path, None)
        return self.get(collection.id)


def _mark(path: Path) -> Path:
    return path.with_suffix(".unread")
