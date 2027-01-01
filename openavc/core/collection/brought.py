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

from openavc.core.collection.file import Collection, CollectionUnusable, open_file, write_file
from openavc.core.collection.shelf import free_name
from openavc.drivers.collections_beside import file_beside, imported_copy, library_copy
from openavc.utils.fileio import atomic_write_bytes, private_dir
from openavc.utils.logger import get_logger

log = get_logger(__name__)


class Arrived(NamedTuple):
    """The collections that ``stayed`` as they are here where the driver
    brought another, by name, why those it brought are not in, and those that
    are ``new``: here now, and not before or not like this."""

    stayed: tuple[str, ...] = ()
    problem: str = ""
    new: tuple[str, ...] = ()

    def answer(self) -> dict[str, object]:
        return {"stayed": list(self.stayed), "problem": self.problem, "new": list(self.new)}


class Known(NamedTuple):
    """What there is to go by: the file here now, the one that came in last,
    whether what is in that and not in this one was dropped, whether what
    comes in wins, and whether a person brought it: they are told what stayed
    though it brings nothing that did not come before."""

    mine: bytes | None
    before: bytes | None = None
    drops: bool = False
    replace: bool = False
    by_hand: bool = True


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
    known = Known(_read(file_beside(main)), _read(was), from_library and was == library, replace, not from_library)
    file, arrived, came = brought(theirs, known)
    try:
        _write(file_beside(main), file)
        if came:
            _write(library, theirs if from_library else None)
            _write(imported, None if from_library else theirs)
    except OSError as error:
        log.warning("The collections of %s could not be saved: %s", main.name, error)
        return Arrived((), "The driver's collections could not be saved. The driver works without them.")
    return arrived._replace(new=_new_in(file, known.mine))


def _new_in(file: bytes | None, mine: bytes | None) -> tuple[str, ...]:
    here = _readable(mine)
    return tuple(one.name for id_, one in _readable(file).items() if not _alike(one, here.get(id_)))


def as_it_came(main: Path) -> bytes | None:
    """The file as it last came in with the driver ``main``, None when none did."""
    return _read(library_copy(main)) or _read(imported_copy(main))


def changed_since(main: Path) -> dict[str, str]:
    """Each collection that came in with the driver and was changed or removed
    here since, by its id, with the name it came with: what can be put back."""
    came = _readable(as_it_came(main))
    here = _readable(_read(file_beside(main)))
    return {id_: collection.name for id_, collection in came.items() if not _alike(collection, here.get(id_))}


def put_back(main: Path) -> Arrived:
    """Take each collection as it came in with the driver again, over what was
    changed or removed here since. One that was added here stays."""
    library = library_copy(main).is_file()
    return bring(main, as_it_came(main), from_library=library, replace=True)


def put_one_back(main: Path, id_: str) -> Arrived:
    """The same for one of them, the rest as they are. ``KeyError`` for one
    the driver did not come with."""
    came = _readable(as_it_came(main))[id_]
    here = _by_id(_read(file_beside(main)))
    _write(file_beside(main), write_file(_named_apart({**here, id_: came}.values(), [id_])))
    return Arrived(new=(came.name,))


def brought(theirs: bytes | None, known: Known) -> Brought:
    mine, before = known.mine, known.before
    is_untouched = mine == before and (known.drops or mine is None)
    if theirs == mine or is_untouched:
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
        return _put_together(theirs, _Sides(its, own, _readable(before), known))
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


class _Sides(NamedTuple):
    """The collections the driver brings, those here now and those that came in
    last, each by its id."""

    theirs: dict[str, Collection]
    mine: dict[str, Collection]
    before: dict[str, Collection]
    known: Known

    def is_kept(self, id_: str) -> bool:
        """Whether what is here of this one stays, which may be that it was removed."""
        if self.known.replace and id_ in self.theirs:
            return False
        is_dropped = id_ in self.theirs or self.known.drops
        return not is_dropped or not _alike(self.mine.get(id_), self.before.get(id_))

    def stayed(self, id_: str) -> bool:
        """Whether one is here where the driver brought another, that a person
        would want to know of."""
        if id_ not in self.mine or id_ not in self.theirs or not self.is_kept(id_):
            return False
        is_news = self.known.by_hand or not _alike(self.theirs[id_], self.before.get(id_))
        return is_news and not _alike(self.mine[id_], self.theirs[id_])


def _put_together(file: bytes | None, sides: _Sides) -> Brought:
    theirs, mine = sides.theirs, sides.mine
    chosen = {id_: (mine if sides.is_kept(id_) else theirs).get(id_) for id_ in dict.fromkeys([*theirs, *mine])}
    kept = {id_: collection for id_, collection in chosen.items() if collection is not None}
    if kept.keys() == theirs.keys() and all(_alike(kept[id_], theirs[id_]) for id_ in kept):
        return Brought(file)
    stayed = tuple(mine[id_].name for id_ in kept if sides.stayed(id_))
    return Brought(write_file(_named_apart(kept.values(), theirs)) if kept else None, Arrived(stayed))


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
