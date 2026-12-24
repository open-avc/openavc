"""How a pattern is matched (``pattern_index.matches``), the same on every
system and in every reader, and the index the state store and the event bus
find their listeners in: it answers what ``matches`` answers for every
pattern, and keeps the order the bus has always called its handlers in."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from openavc.cloud.alert_rule_shapes import matches_key_prefix
from openavc.core.connection_hold import watches
from openavc.core.event_bus import EventBus
from openavc.core.event_references import is_emitted
from openavc.core.pattern_index import GLOB_CHARS, PatternIndex, matches
from openavc.core.state_store import StateStore
from openavc.core.ws_hub import bus_push_type
from openavc.drivers import child_type_checks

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


CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "glob_pattern_cases.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: f"{c['pattern']} against {c['name'][:30]}")
def test_a_pattern_is_read_as_the_shared_cases_say(case):
    """The Programmer's copy runs the same list (globPattern.test.ts)."""
    assert matches(case["name"], case["pattern"]) is case["matches"]


def test_the_index_finds_what_matching_every_pattern_finds():
    index: PatternIndex[str] = PatternIndex()
    for pattern in PATTERNS:
        index.add(pattern, pattern)

    for name in NAMES:
        found = [*index.everything, *index.matching(name)]
        assert sorted(found) == sorted(p for p in PATTERNS if matches(name, p)), name


def test_a_pattern_taken_out_is_found_no_more_and_the_rest_still_are():
    index: PatternIndex[str] = PatternIndex()
    for pattern in PATTERNS:
        index.add(pattern, f"{pattern} 1")
        index.add(pattern, f"{pattern} 2")
    for pattern in PATTERNS:
        index.remove(pattern, f"{pattern} 1")
        index.remove(pattern, "never added")

    for name in NAMES:
        found = [*index.everything, *index.matching(name)]
        assert sorted(found) == sorted(f"{p} 2" for p in PATTERNS if matches(name, p)), name

    for pattern in PATTERNS:
        index.remove(pattern, f"{pattern} 2")
    assert not any([*index.everything, *index.matching(name)] for name in NAMES)


@pytest.fixture
def on_windows(monkeypatch):
    """The case folding ``fnmatch.fnmatch`` does on Windows, on any system."""
    monkeypatch.setattr(os.path, "normcase", lambda text: text.replace("/", "\\").lower())


async def test_a_key_in_other_capitals_is_not_heard_on_windows_either(on_windows):
    """Every reader of a pattern hears one thing on every system."""
    store, bus = StateStore(), EventBus()
    heard: list[str] = []
    store.subscribe("device.*.power", lambda key, *_: heard.append(key))
    bus.on("custom.*.go", lambda event, _payload: heard.append(event))
    store.set("DEVICE.P1.POWER", True)
    await bus.emit("CUSTOM.A.GO")
    assert heard == []
    assert store.get_matching("device.p1.*") == {}

    key, pattern = "DEVICE.P1.POWER", "device.p1.*"
    assert not matches_key_prefix(key, pattern)
    assert not watches({"type": "state_change", "state_key": pattern}, key)
    assert not is_emitted("custom.*", ["CUSTOM.A"])
    assert bus_push_type("Macro.Started.acme") is None


def test_the_same_key_as_written_is_heard_on_windows(on_windows):
    assert matches_key_prefix("device.p1.power", "device.p1.*")
    assert watches({"type": "state_change", "state_key": "device.p1.*"}, "device.p1.power")
    assert is_emitted("custom.*", ["custom.a"])
    assert bus_push_type("macro.started.acme") == "macro.started"


def test_the_driver_contract_s_wildcard_characters_are_the_platform_s():
    """The contract is vendored and imports nothing of the platform's, so its
    copy is written out."""
    assert child_type_checks._GLOB_CHARACTERS == GLOB_CHARS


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
