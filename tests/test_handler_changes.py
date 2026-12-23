"""Which changes a state handler slower than its key is handed: every one while
it is less than a second behind, then only the newest, and never fewer runs
than the current value needs."""

import types

import pytest

from openavc.core import handler_changes
from openavc.core.handler_changes import (
    GRACE_SECONDS,
    REPORT_AFTER_SECONDS,
    HandlerChanges,
)


@pytest.fixture
def clock(monkeypatch):
    now = types.SimpleNamespace(seconds=100.0)
    monkeypatch.setattr(
        handler_changes, "time", types.SimpleNamespace(monotonic=lambda: now.seconds),
    )
    return now


@pytest.fixture
def behind():
    """The keys the handler was reported for."""
    return []


@pytest.fixture
def changes(behind):
    return HandlerChanges(behind.append)


def _taken(changes, runs):
    """What the handler is handed as each run begins, in order."""
    return [given for run in runs if (given := changes.take(run)) is not None]


async def test_every_change_is_handed_over_within_the_grace(clock, changes):
    """Two quick taps of a button that reports pressed and released."""
    runs = [changes.offer("var.button", not down, down) for down in (True, False, True, False)]
    clock.seconds += GRACE_SECONDS
    assert _taken(changes, runs) == [
        ("var.button", False, True), ("var.button", True, False),
        ("var.button", False, True), ("var.button", True, False),
    ]


async def test_past_the_grace_only_the_newest_waits(clock, changes):
    runs = [changes.offer("var.level", n, n + 1) for n in range(3)]
    clock.seconds += GRACE_SECONDS + 0.1
    # Each joins the one already waiting: no run is started for it.
    assert [changes.offer("var.level", n, n + 1) for n in range(3, 50)] == [None] * 47
    assert _taken(changes, runs) == [("var.level", 0, 50)]


async def test_a_run_that_begins_late_skips_to_the_newest(clock, changes):
    """No later change is needed: the run itself sees how long it waited."""
    runs = [changes.offer("var.level", n, n + 1) for n in range(5)]
    clock.seconds += GRACE_SECONDS + 0.1
    assert _taken(changes, runs) == [("var.level", 0, 5)]


async def test_a_value_back_where_it_started_is_still_a_change(clock, changes):
    runs = [changes.offer("var.mute", False, True), changes.offer("var.mute", True, False)]
    clock.seconds += GRACE_SECONDS + 0.1
    assert _taken(changes, runs) == [("var.mute", True, False)]


async def test_one_key_is_never_skipped_for_another(clock, changes):
    """A handler watching ``device.*.power`` hears of every device."""
    runs = [changes.offer(f"device.d{n}.power", "off", "on") for n in range(40)]
    clock.seconds += GRACE_SECONDS + 5
    assert _taken(changes, runs) == [(f"device.d{n}.power", "off", "on") for n in range(40)]


async def test_a_handler_that_catches_up_is_handed_every_change_again(clock, changes):
    late = [changes.offer("var.level", n, n + 1) for n in range(3)]
    clock.seconds += GRACE_SECONDS + 0.1
    _taken(changes, late)
    runs = [changes.offer("var.level", 3, 4), changes.offer("var.level", 4, 5)]
    assert _taken(changes, runs) == [("var.level", 3, 4), ("var.level", 4, 5)]


async def test_a_run_that_ends_before_it_begins_leaves_nothing_waiting(clock, changes):
    """Otherwise every later change would join a run that never comes."""
    changes.drop(changes.offer("var.level", 0, 1))
    clock.seconds += GRACE_SECONDS + 0.1
    run = changes.offer("var.level", 1, 2)
    assert _taken(changes, [run]) == [("var.level", 1, 2)]


def test_with_no_event_loop_nothing_waits(changes):
    assert changes.offer("var.level", 0, 1) is None
    assert changes._waiting == {}


# --- Reporting a handler that cannot keep up ---


def _skip(clock, changes, key="var.level"):
    """One run that waited past the grace with two changes for it."""
    runs = [changes.offer(key, 0, 1), changes.offer(key, 1, 2)]
    clock.seconds += GRACE_SECONDS + 0.1
    _taken(changes, runs)


async def test_a_handler_that_keeps_skipping_is_reported_once(clock, changes, behind):
    for _ in range(40):
        _skip(clock, changes)
    assert behind == ["var.level"]


async def test_a_few_seconds_of_skipping_is_not_reported(clock, changes, behind):
    """A fader dragged now and then over a slow device."""
    for _ in range(5):
        _skip(clock, changes)
        _skip(clock, changes)
        clock.seconds += REPORT_AFTER_SECONDS + 1
    assert behind == []


async def test_a_change_left_waiting_is_reported(clock, changes, behind):
    """A callback that never returns, on a key that changes now and then."""
    changes.offer("var.level", 0, 1)
    clock.seconds += REPORT_AFTER_SECONDS + 1
    changes.offer("var.level", 1, 2)
    assert behind == ["var.level"]
