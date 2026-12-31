"""THE memory of what a driver file's bytes say: each reading of them is
worked out once, however many readers ask (``remembered``).

Parsing a driver file is slow work, and one question about the library (which
file serves an id, what the Installed list shows, whether a save takes an id
another driver has) asks it of every file there. Asked fresh each time on the
server's event loop, that is seconds in which no press reaches a device.

**A reading is kept by the bytes it was made from** (their SHA-256), never by
the file's name, date or size. A file edited by any hand is read again, however
quickly and to whatever length; one that is staged, moved into place or renamed
is not.

**Only what the bytes alone decide belongs here.** What the folder decides (a
discovery file beside a definition), what the last load came to
(``refused_files``) and what is registered are asked each time.

A kept reading is one object that every reader shares, on any thread, so a
``read`` gives something nobody changes, and a reader that hands one out to be
changed copies it first.

``driver_loader`` has the readings themselves, and the walk over the library
(``read_library_ahead``) that makes them on this module's own thread
(``off_the_loop``). That walk is a ``library_pass``, which also forgets: a
reading no file in the library has had for two passes running goes, so the text
of an upload that was refused, or a draft saved over, is not held for good.

Stdlib only.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypeVar

_T = TypeVar("_T")


@dataclass
class _Kept:
    """One reading, and the library pass that last asked for it."""

    value: Any
    asked_in: int


class _Memory:
    """The readings kept, by the reader that made each and the bytes it read."""

    def __init__(self) -> None:
        self.kept: dict[tuple[Callable[[bytes], Any], bytes], _Kept] = {}
        self.passes = 0


_memory = _Memory()

# One thread, so two walks asked for together are one after the other and the
# second finds the readings made, and so a long first walk takes none of the
# threads the rest of the server shares.
_reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="driver-readings")


def remembered(read: Callable[[bytes], _T], data: bytes) -> _T:
    """What ``read`` makes of a driver file's bytes, made once and kept while
    a file in the library has those bytes. ``read`` depends on nothing but
    ``data``; one that raises keeps nothing and is asked again next time."""
    key = (read, hashlib.sha256(data).digest())
    kept = _memory.kept.get(key)
    if kept is None:
        # Read outside any lock: a second thread asking meanwhile makes the
        # same reading, and the first one kept is the one both answer.
        kept = _memory.kept.setdefault(key, _Kept(read(data), _memory.passes))
    kept.asked_in = _memory.passes
    return kept.value


@contextmanager
def library_pass() -> Iterator[None]:
    """Around one walk that asks every reading of every file in the library.
    As it ends, each reading that neither this pass nor the one before asked
    for is forgotten; a walk that broke off forgets nothing."""
    _memory.passes += 1
    yield
    for key, kept in list(_memory.kept.items()):
        if kept.asked_in < _memory.passes - 1:
            _memory.kept.pop(key, None)


async def off_the_loop(read: Callable[..., None], *args: Any) -> None:
    """Run ``read``, which makes readings, on the thread kept for it, while
    the event loop goes on with the room. After whatever that thread was
    already given."""
    await asyncio.get_running_loop().run_in_executor(_reader, read, *args)


def forget_all() -> None:
    """Drop every reading (tests)."""
    _memory.kept.clear()
