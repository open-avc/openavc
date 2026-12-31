"""What becomes of a driver's collections when the driver comes in again with
its own: an update from the driver library, a driver file imported over it.

What a person changed, added or removed here since is theirs and stays, known
by comparing with what came in the last time. The rest follows the driver: a
new one is added, and a changed one takes the place of the old. One the driver
library had and dropped goes; one that a file from somebody had is not dropped
for not being in another. ``replace`` takes what the driver brings where both
changed, once a person has said so.

They are put in once the driver itself is in, and stop nothing: a file that
cannot be used or written is said (:class:`Arrived`), and the driver runs.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

from openavc.core.collection_file import Collection, CollectionUnusable, open_file, write_file
from openavc.core.collection_shelf import free_name
from openavc.drivers.collections_beside import file_beside, imported_copy, library_copy
from openavc.utils.fileio import atomic_write_bytes, private_dir
from openavc.utils.logger import get_logger

log = get_logger(__name__)


class Arrived(NamedTuple):
    """The collections that ``stayed`` as they are here where the driver
    brought another, by name, and why those it brought are not in."""

    stayed: tuple[str, ...] = ()
    problem: str = ""

    def answer(self) -> dict[str, object]:
        return {"stayed": list(self.stayed), "problem": self.problem}


class Known(NamedTuple):
    """What there is to go by: the file here now, the one that came in last,
    whether what is in that and not in this one was dropped, and whether what
    comes in wins."""

    mine: bytes | None
    before: bytes | None = None
    drops: bool = False
    replace: bool = False


class Brought(NamedTuple):
    """The file to keep, None for none. ``came`` is off when what the driver
    brought cannot be used, and nothing of it was looked at."""

    file: bytes | None
    arrived: Arrived = Arrived()
    came: bool = True


def bring(main: Path, theirs: bytes | None, *, from_library: bool, replace: bool = False) -> Arrived:
    """Put what came in with the driver ``main`` beside it, ``theirs`` None for
    nothing, which is an answer only from the library: a file from somebody
    may just not have them."""
    if theirs is None and not from_library:
        return Arrived()
    library, imported = library_copy(main), imported_copy(main)
    was = library if library.is_file() else imported
    known = Known(_read(file_beside(main)), _read(was), from_library and was == library, replace)
    file, arrived, came = brought(theirs, known)
    try:
        _write(file_beside(main), file)
        if came:
            _write(library, theirs if from_library else None)
            _write(imported, None if from_library else theirs)
    except OSError as error:
        log.warning("The collections of %s could not be saved: %s", main.name, error)
        return Arrived((), "The driver's collections could not be saved. The driver works without them.")
    return arrived


def as_it_came(main: Path) -> bytes | None:
    """The file as it last came in with the driver ``main``, None when none did."""
    return _read(library_copy(main)) or _read(imported_copy(main))


def is_as_it_came(main: Path) -> bool:
    """Whether every collection that came in with the driver is here as it
    came, so that there is nothing to put back."""
    came = _readable(as_it_came(main))
    here = _readable(_read(file_beside(main)))
    return all(_alike(collection, here.get(id_)) for id_, collection in came.items())


def put_back(main: Path) -> Arrived:
    """Take each collection as it came in with the driver again, over what was
    changed or removed here since. One that was added here stays."""
    library = library_copy(main).is_file()
    return bring(main, as_it_came(main), from_library=library, replace=True)


def brought(theirs: bytes | None, known: Known) -> Brought:
    mine, before = known.mine, known.before
    if theirs == mine or mine is None and before is None or mine == before and known.drops:
        return _instead(theirs, mine)
    try:
        its = _by_id(theirs)
    except CollectionUnusable as error:
        return _left_out(mine, error)
    try:
        own = _by_id(mine)
    except CollectionUnusable as error:
        why = f"The collections that are here cannot be used, and were left as they are. {error}"
        return Brought(theirs) if known.replace else Brought(mine, Arrived((), why))
    try:
        return _put_together(theirs, its, own, _readable(before), known)
    except CollectionUnusable as error:
        return _left_out(mine, error)


def _left_out(mine: bytes | None, error: CollectionUnusable) -> Brought:
    return Brought(mine, Arrived((), f"The collections that came with it were left out. {error}"), came=False)


def _instead(theirs: bytes | None, mine: bytes | None) -> Brought:
    """``theirs`` whole, unless only ``mine`` can be used."""
    try:
        _by_id(theirs)
    except CollectionUnusable as error:
        if mine is not None and mine != theirs:
            return _left_out(mine, error)
    return Brought(theirs)


def _put_together(
    file: bytes | None, theirs: dict[str, Collection], mine: dict[str, Collection], before: dict[str, Collection], known: Known,
) -> Brought:
    kept, stayed = dict[str, Collection](), []
    for id_ in dict.fromkeys([*theirs, *mine]):
        its, own, was = theirs.get(id_), mine.get(id_), before.get(id_)
        is_changed_here = not _alike(own, was)
        takes_its = its is not None and (known.replace or not is_changed_here)
        if takes_its or own is None and not is_changed_here:
            kept |= {id_: its} if its is not None else {}
        elif own is not None and (is_changed_here or not known.drops):
            kept[id_] = own
            stayed += [own.name] if its is not None and not _alike(own, its) else []
    if kept.keys() == theirs.keys() and all(_alike(kept[id_], theirs[id_]) for id_ in kept):
        return Brought(file)
    return Brought(write_file(_named_apart(kept.values(), theirs)) if kept else None, Arrived(tuple(stayed)))


def _alike(one: Collection | None, other: Collection | None) -> bool:
    """Whether they are the same, whatever the driver is called in each."""
    return _plain(one) == _plain(other)


def _plain(collection: Collection | None) -> Collection | None:
    if collection is None:
        return None
    nameless = {"driver": "", "driver_name": "", "category": ""}
    return collection.model_copy(update={"devices": {id_: role.model_copy(update=nameless) for id_, role in collection.devices.items()}})


def _named_apart(kept: Iterable[Collection], theirs: Iterable[str]) -> list[Collection]:
    """No two with one name: what came keeps its own, and the other gets the next free one."""
    done, taken, first = [], set[str](), set(theirs)
    for collection in sorted(kept, key=lambda one: one.id not in first):
        name = free_name(collection.name, taken)
        taken.add(name.casefold())
        done.append(collection if name == collection.name else collection.model_copy(update={"name": name}))
    return done


def _by_id(file: bytes | None) -> dict[str, Collection]:
    """The collections in a file. ``CollectionUnusable`` when any cannot be used."""
    if file is None:
        return {}
    opened = open_file(file)
    if opened.unusable:
        raise CollectionUnusable(opened.unusable[0][1])
    return {collection.id: collection for collection in opened.collections}


def _readable(file: bytes | None) -> dict[str, Collection]:
    try:
        return _by_id(file)
    except CollectionUnusable:
        return {}


def _read(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _write(path: Path, data: bytes | None) -> None:
    if data is None:
        path.unlink(missing_ok=True)
    else:
        if path.parent.name.startswith("."):
            private_dir(path.parent)
        atomic_write_bytes(path, data)
