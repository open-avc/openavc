"""THE collections kept on this system: a file each in the data folder's
``collections/``, in the format every collection has (``core/collection_file``),
so a download is the file as it is.

What can be done with one is what can be done with any (``core/collection_shelf``).
One that came in as a file is marked, with an empty ``<id>.unread`` beside it,
until somebody here has been shown the scripts it would run.

A file that cannot be used (a newer release wrote it, or it is damaged) is
listed with why, and stops none of the others.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from openavc.core.collection_file import Collection, CollectionUnusable, name_in, open_one, write_file
from openavc.core.collection_shelf import Broken, Kept, NoSuchCollection, Shelf, by_name
from openavc.utils.fileio import atomic_write_bytes, private_dir

FOLDER = "collections"

_ID = re.compile(r"[0-9a-f]{32}")


class Library(Shelf):
    def __init__(self, data_dir: Path) -> None:
        super().__init__()
        self.folder = data_dir / FOLDER
        self._read: dict[Path, tuple[tuple[int, int], Kept | Broken]] = {}

    # --- Reading ---

    def all(self) -> tuple[list[Kept], list[Broken]]:
        held = [self._at(path) for path in sorted(self.folder.glob("*.json")) if _ID.fullmatch(path.stem)]
        kept = [entry for entry in held if isinstance(entry, Kept)]
        return by_name(kept), [entry for entry in held if isinstance(entry, Broken)]

    def _held(self, id_: str) -> Kept | Broken:
        return self._at(self._path(id_))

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

    def read(self, id_: str) -> None:
        path = self._path(id_)
        _mark(path).unlink(missing_ok=True)
        self._read.pop(path, None)

    def remove(self, id_: str) -> None:
        path = self._path(id_)
        path.unlink(missing_ok=True)
        _mark(path).unlink(missing_ok=True)
        self._read.pop(path, None)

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
