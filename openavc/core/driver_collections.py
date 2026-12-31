"""THE collections a driver has: those in the file beside it
(``<driver file>_collections.json``), which goes wherever the driver goes.

One is asked for as ``<driver id>.<its id in the file>`` wherever one kept on
this system is asked for by its id, and all that can be done with one is what
can be done with any (``core/collection_shelf``). It is on the driver's own
device: its file says so whatever the driver was called where it was made, so
a customized copy and a renamed driver have theirs as well
(``core/collection_fit``). What one uses that the driver does not have any
more is listed with it.

A driver that comes with OpenAVC or with a plugin is read and not changed. A
file that cannot be used, or something in it, stops neither the driver nor the
rest of it.

Where all of it is in the driver folder is ``drivers/collections_beside``'s, and
what becomes of it when the driver comes in again ``core/collection_brought``'s.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from openavc.core.checked_names import checked_driver_file_stem
from openavc.core.collection_brought import bring
from openavc.core.collection_choice import Check
from openavc.core.collection_file import Collection, CollectionUnusable, open_file, write_file
from openavc.core.collection_fit import NotForDriver, misfits, refuse_other_devices
from openavc.core.collection_shelf import Broken, Kept, NoSuchCollection, Shelf, by_name
from openavc.drivers.collections_beside import KINDS, driver_of, file_beside, read_marks
from openavc.drivers.driver_file_kind import COLLECTIONS_SUFFIX
from openavc.drivers.driver_loader import driver_id_from_file, serving_file
from openavc.drivers.registry import is_reserved_driver
from openavc.utils.fileio import atomic_write_bytes, private_dir

#: The last part of the address of what cannot be used in a driver's file, all of it.
UNUSABLE = "unusable"


class NoSuchDriver(NoSuchCollection):
    """No driver here has this id."""


class CannotChange(ValueError):
    """A driver whose collections are not this system's to change."""


def in_a_driver(id_: str) -> str:
    """The driver a collection's address names, empty for one kept here."""
    return id_.rpartition(".")[0]


class DriverShelf(Shelf):
    """The collections of one driver. ``info`` is what its driver declares,
    empty for one that did not load."""

    whose = "This driver already has"

    def __init__(self, driver_id: str, main: Path, info: Mapping[str, Any], can_change: bool) -> None:
        super().__init__()
        self.driver, self.main, self.info, self.can_change = driver_id, main, info, can_change
        self.path = file_beside(main)
        self._opened: tuple[_Files, list[Kept], list[Broken]] | None = None

    @property
    def name(self) -> str:
        return str(self.info.get("name") or self.driver)

    # --- Reading ---

    def all(self) -> tuple[list[Kept], list[Broken]]:
        """As the files are now, opened again only when they have changed."""
        files, held = _Files(_bytes(self.path), _bytes(read_marks(self.main)) or b""), self._opened
        if held is None or held[0] != files:
            held = self._opened = (files, *self._read_file(files))
        return held[1], held[2]

    def _read_file(self, files: _Files) -> tuple[list[Kept], list[Broken]]:
        if files.collections is None:
            return [], []
        try:
            opened = open_file(files.collections)
        except CollectionUnusable as error:
            return [], [Broken(self._address(UNUSABLE), f"The collections of {self.name}", str(error))]
        changed, read = self.path.stat().st_mtime, set(files.read.decode().split())
        kept = [self._kept(collection, changed, read) for collection in opened.collections]
        return by_name(kept), [Broken(self._address(UNUSABLE), name, why) for name, why in opened.unusable]

    def _kept(self, collection: Collection, changed: float, read: set[str]) -> Kept:
        version = hashlib.sha256(self.driver.encode() + write_file([collection])).hexdigest()
        own = self._its_own(collection.model_copy(update={"id": self._address(collection.id)}))
        return Kept(own, version, changed, version not in read, self._misfits(own))

    def _its_own(self, collection: Collection) -> Collection:
        """On this driver, whatever it was called where the collection was made."""
        about = {"driver": self.driver, "driver_name": self.name, "category": str(self.info.get("category") or "")}
        devices = {id_: role.model_copy(update=about) for id_, role in collection.devices.items()}
        return collection.model_copy(update={"devices": devices})

    def _misfits(self, collection: Collection) -> tuple[Check, ...]:
        return misfits(collection, self.name, self.info) if self.info else ()

    def _address(self, id_: str) -> str:
        return f"{self.driver}.{id_}"

    def _held(self, id_: str) -> Kept | Broken:
        kept, broken = self.all()
        found = next((entry for entry in kept if entry.collection.id == id_), None)
        found = found or next((entry for entry in broken if entry.id == id_), None)
        if found is None:
            raise NoSuchCollection(f"{self.name} does not have that collection any more.")
        return found

    # --- Changing ---

    def refuse_change(self) -> None:
        """:class:`CannotChange` for a driver that is not this system's own."""
        if not self.can_change:
            raise CannotChange(
                f"{self.name} comes with OpenAVC or a plugin, so its collections cannot be changed. "
                "Save the collection to your own, or customize a copy of the driver."
            )

    def keep(self, collection: Collection, clash: str = "", *, unread: bool = False) -> Kept:
        """:class:`NotForDriver` for one that is not for this driver, with why."""
        self.refuse_change()
        refuse_other_devices(collection, self.driver)
        if not self.info:
            raise NotForDriver(f"{self.name} is not running here, so OpenAVC cannot tell what works with it.")
        wrong = self._misfits(collection)
        if wrong:
            raise NotForDriver(f"This collection does not work with {self.name}.", wrong)
        return super().keep(collection, clash, unread=unread)

    def read(self, id_: str) -> None:
        marks = read_marks(self.main)
        read = {*(_bytes(marks) or b"").decode().split(), self.get(id_).version}
        private_dir(marks.parent)
        atomic_write_bytes(marks, "\n".join(sorted(read)).encode())

    def remove(self, id_: str) -> None:
        """Take one out, or everything that cannot be used."""
        with self._changing:
            self.refuse_change()
            self._held(id_)
            others = [entry.collection for entry in self.all()[0] if entry.collection.id != id_]
            self._save(others, drop_unusable=id_ == self._address(UNUSABLE))

    def _new_id(self) -> str:
        return self._address(super()._new_id())

    def _write(self, collection: Collection, unread: bool) -> Kept:
        self.refuse_change()
        refuse_other_devices(collection, self.driver)
        others = [entry.collection for entry in self.all()[0] if entry.collection.id != collection.id]
        self._save([*others, self._its_own(collection)])
        if not unread:
            self.read(collection.id)
        return self.get(collection.id)

    def _save(self, collections: list[Collection], drop_unusable: bool = False) -> None:
        broken = self.all()[1]
        if broken and not drop_unusable:
            raise CollectionUnusable(f"{broken[0].name} cannot be used, and has to be removed from this driver first. {broken[0].why}")
        plain = [one.model_copy(update={"id": one.id.rpartition(".")[2]}) for one in collections]
        if plain:
            atomic_write_bytes(self.path, write_file(sorted(plain, key=lambda one: one.name.casefold())))
        else:
            self.path.unlink(missing_ok=True)


class _Files(NamedTuple):
    """What one was read from: the collections, None for no file, and which were read."""

    collections: bytes | None
    read: bytes


def _bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


class DriverCollections:
    """The collections of every installed driver. ``folders`` are those that
    driver files are in, the one that is this system's to change last, and
    ``info`` what a driver declares, empty for one that did not load."""

    def __init__(self, folders: Callable[[], list[Path]], info: Callable[[str], Mapping[str, Any]]) -> None:
        self._folders, self._info = folders, info
        self._shelves: dict[str, DriverShelf] = {}
        self._ids: dict[Path, tuple[tuple[int, int], str]] = {}

    def all(self) -> list[DriverShelf]:
        """Each driver that has any, by its name. Only the driver files beside
        one are read, however many drivers there are."""
        beside = [path for folder in self._folders() for path in sorted(folder.glob(f"*{COLLECTIONS_SUFFIX}"))]
        mains = [main for path in beside if (main := driver_of(path)) is not None]
        shelves = [self.of(id_) for id_ in dict.fromkeys(self._id_in(main) for main in mains)]
        return sorted((shelf for shelf in shelves if shelf.path.is_file()), key=lambda shelf: shelf.name.casefold())

    def of(self, driver_id: str) -> DriverShelf:
        """The one there is while the driver is the one it was, which keeps what it has read."""
        main, info, known = self._file_of(driver_id), self._info(driver_id), self._shelves.get(driver_id)
        if known is None or known.info is not info or known.main != main:
            can_change = main.parent == self._folders()[-1] and not is_reserved_driver(driver_id)
            known = self._shelves[driver_id] = DriverShelf(driver_id, main, info, can_change)
        return known

    def copy_all(self, driver_id: str, to: str) -> None:
        """Have the driver ``to``, made from ``driver_id``, start with its collections."""
        bring(self.of(to).main, _bytes(self.of(driver_id).path), from_library=False)

    # --- Which file a driver is ---

    def _file_of(self, driver_id: str) -> Path:
        """The file that serves it (``driver_loader.serving_file``), asked of
        the whole library only when none is named for it."""
        stem = checked_driver_file_stem(driver_id)
        named = [folder / f"{stem}{kind}" for kind in KINDS for folder in reversed(self._folders())] if stem else []
        found = next((path for path in named if path.is_file() and self._id_in(path) == driver_id), None)
        found = found or serving_file(self._folders(), driver_id, refused_too=True)
        if found is None:
            raise NoSuchDriver("That driver is no longer installed.")
        return found

    def _id_in(self, main: Path) -> str:
        """The id a driver file declares, read again only when the file has changed."""
        about = main.stat()
        stamp = (about.st_mtime_ns, about.st_size)
        if self._ids.get(main, (None,))[0] != stamp:
            self._ids[main] = (stamp, driver_id_from_file(main) or main.stem)
        return self._ids[main][1]
