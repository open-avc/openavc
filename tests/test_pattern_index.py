"""The index the state store and the event bus find their listeners in: it
answers what ``fnmatch`` answers for every pattern, and keeps the order the
bus has always called its handlers in."""

from __future__ import annotations

import os
from fnmatch import fnmatch, fnmatchcase

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.pattern_index import PatternIndex

PATTERNS = [
    "*", "**", "*.*", "?", ".*", "", "device", "device.", "device.*", "device.**", "device.*.*",
    "device.acme.*", "device.acme.power", "device.acme.pow?r", "device.*.power", "*.power",
    "device.[ab]cme.*", "device.[ab]cme.power", "device.a[cme.power", "Device.Acme.*",
    "Device.Acme.Power", "DEVICE.*.POWER", "device.acme.zone.01.*", "state.changed",
    "state.changed.*", "state.changed.device.*", "custom.a/b", "custom.a/*", "device.acme.]*",
]
NAMES = [
    "", ".", "..", "device", "device.", "device..", "device.acme", "device.acme.", "device.acme.power",
    "device.acme.powxr", "device.bcme.power", "device.a[cme.power", "Device.Acme.Power",
    "device.acme.zone.01.mute", "device.acme.zone.01.", "state.changed", "state.changed.device.acme.power",
    "custom.a/b", "custom.a\\b", "power", "x.power", "device.acme.line\nbreak", "device.acme.]x",
]


def _lower(text: str) -> str:
    """What ``os.path.normcase`` does on Windows, for either system to run."""
    return text.replace("/", "\\").lower()


@pytest.mark.parametrize("fold,matches", [
    (None, fnmatchcase),
    (os.path.normcase, fnmatch),
    (_lower, lambda name, pattern: fnmatchcase(_lower(name), _lower(pattern))),
], ids=["as written", "as this system folds", "as Windows folds"])
def test_it_finds_what_matching_every_pattern_finds(fold, matches):
    if fold is None and os.path.normcase("A") != "A":
        pytest.skip("a glob is folded here whatever the index is asked")
    index: PatternIndex[str] = PatternIndex(fold)
    for pattern in PATTERNS:
        index.add(pattern, pattern)

    for name in NAMES:
        found = [*index.everything, *index.matching(name)]
        assert sorted(found) == sorted(p for p in PATTERNS if matches(name, p)), name


def test_a_pattern_taken_out_is_found_no_more_and_the_rest_still_are():
    # Folded, so that every system matches a glob alike.
    index: PatternIndex[str] = PatternIndex(_lower)
    for pattern in PATTERNS:
        index.add(pattern, f"{pattern} 1")
        index.add(pattern, f"{pattern} 2")
    for pattern in PATTERNS:
        index.remove(pattern, f"{pattern} 1")
        index.remove(pattern, "never added")

    for name in NAMES:
        found = [*index.everything, *index.matching(name)]
        assert sorted(found) == sorted(
            f"{p} 2" for p in PATTERNS if fnmatchcase(_lower(name), _lower(p))
        ), name

    for pattern in PATTERNS:
        index.remove(pattern, f"{pattern} 2")
    assert not any([*index.everything, *index.matching(name)] for name in NAMES)


async def test_the_bus_calls_its_handlers_pattern_by_pattern_in_the_order_first_registered():
    bus = EventBus()
    called: list[str] = []
    for label, pattern in [
        ("glob", "custom.*.go"), ("all", "*"), ("prefix", "custom.*"),
        ("exact", "custom.a.go"), ("glob again", "custom.*.go"),
    ]:
        bus.on(pattern, lambda _e, _p, label=label: called.append(label))

    await bus.emit("custom.a.go")

    assert called == ["glob", "glob again", "all", "prefix", "exact"]


async def test_a_pattern_registered_again_after_it_emptied_goes_last():
    bus = EventBus()
    called: list[str] = []
    first = bus.on("custom.a", lambda *_: called.append("gone"))
    bus.on("custom.*", lambda *_: called.append("prefix"))
    bus.off(first)
    bus.on("custom.a", lambda *_: called.append("exact"))

    await bus.emit("custom.a")

    assert called == ["prefix", "exact"]
    assert bus.handler_count() == 2
