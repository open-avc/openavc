"""Which listeners a name reaches, without asking every pattern in turn.

THE index both of the platform's dispatchers look a name up in: the state
store's subscriptions (``core/state_store.py``) and the event bus's handlers
(``core/event_bus.py``). A changed state key asks it three times (the store's
own listeners, then ``state.changed`` and ``state.changed.<key>`` on the bus),
and a project adds a pattern for each event trigger it has, so matching every
pattern was most of what a changed key cost. A pattern is
sorted by its shape when it is added:

    "*"                  -> everything; the caller reads ``everything``
    "device.proj1.*"     -> found by its prefix, "device.proj1."
    "var.room_active"    -> found by the name itself
    "device.*.power"     -> matched with ``matches``, one by one

The answer is ``matches``'s for every pattern: THE rule for whether a state
key, an event or a path matches a pattern, which every other reader of one
asks. A name and a pattern are compared as written on every system, so a
project hears the same things on Windows as on Linux. (``fnmatch.fnmatch``
folds case on Windows, so nothing here calls it.) The IDE's copy is
``components/shared/globPattern.ts``; both run
``tests/fixtures/glob_pattern_cases.json``. A driver's OSC address pattern is
OSC's own grammar and is not read here.
"""

from __future__ import annotations

from collections.abc import Iterator
from fnmatch import fnmatchcase
from typing import Generic, TypeVar

# The characters that make a pattern a glob rather than one name or a
# "prefix.*" namespace. Anything that has to be one concrete state key (a
# variable's source_key, a config id that becomes part of a key) is checked
# against this set.
GLOB_CHARS = "*?["

T = TypeVar("T")


def is_glob(text: str) -> bool:
    return any(c in text for c in GLOB_CHARS)


def matches(name: str, pattern: str) -> bool:
    """Whether ``name`` is one ``pattern`` names, case as written: ``*`` any
    run of characters, dots included, ``?`` any one, ``[ab]`` one of those
    listed, ``[!ab]`` one that is not."""
    return fnmatchcase(name, pattern)


class PatternIndex(Generic[T]):
    """Items kept under glob patterns, found by a name the pattern matches."""

    def __init__(self) -> None:
        #: The items under ``"*"``, which match every name: a caller handles
        #: them once, so ``matching`` leaves them out.
        self.everything: list[T] = []
        self._exact: dict[str, list[T]] = {}
        self._prefix: dict[str, list[T]] = {}  # "<prefix>." -> the items under "<prefix>.*"
        self._glob: list[tuple[str, T]] = []

    def add(self, pattern: str, item: T) -> None:
        """Keep ``item`` under ``pattern``, after any already there."""
        if pattern == "*":
            self.everything.append(item)
        elif not is_glob(pattern):
            self._exact.setdefault(pattern, []).append(item)
        elif _is_prefix(pattern):
            self._prefix.setdefault(pattern[:-1], []).append(item)  # its trailing dot kept
        else:
            self._glob.append((pattern, item))

    def remove(self, pattern: str, item: T) -> None:
        """Take ``item`` out from under ``pattern``. Each list is replaced,
        never changed, so a name being matched meanwhile is matched against
        the items there when it was asked."""
        if pattern == "*":
            self.everything = _without(self.everything, item)
        elif not is_glob(pattern):
            _take_out(self._exact, pattern, item)
        elif _is_prefix(pattern):
            _take_out(self._prefix, pattern[:-1], item)
        else:
            self._glob = [entry for entry in self._glob if entry != (pattern, item)]

    def matching(self, name: str) -> Iterator[T]:
        """Each item whose pattern matches ``name``, those under ``"*"`` left
        out: by the name itself, by its prefixes from the shortest, then by
        each remaining glob, in the order added within each."""
        yield from self._exact.get(name, ())
        # One lookup per dot in the name (six at most for a state key), however
        # many prefixes are registered.
        for prefix in _prefixes(name) if self._prefix else ():
            yield from self._prefix.get(prefix, ())
        for pattern, item in self._glob:
            if matches(name, pattern):
                yield item


def _prefixes(name: str) -> Iterator[str]:
    """``name`` up to each of its dots, the dot kept, from the shortest."""
    end = name.find(".")
    while end >= 0:
        yield name[: end + 1]
        end = name.find(".", end + 1)


def _is_prefix(pattern: str) -> bool:
    return pattern.endswith(".*") and not is_glob(pattern[:-2])


def _without(items: list[T], item: T) -> list[T]:
    return [kept for kept in items if kept != item]


def _take_out(bucket: dict[str, list[T]], key: str, item: T) -> None:
    left = _without(bucket.get(key, []), item)
    if left:
        bucket[key] = left
    else:
        bucket.pop(key, None)
