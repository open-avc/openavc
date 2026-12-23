"""
THE rule for which changes a slow state handler is handed: a script's
``@on_state_change`` handler (``core/script_engine.py``) and a plugin's
``state_subscribe`` callback (``core/plugin_api.py``).

A handler that takes longer than its key takes to change (a meter, a level, a
clock) used to get one queued run per change with no limit, so it reacted later
and later while the server's memory grew. Each handler has one
:class:`HandlerChanges`, which holds the changes waiting for it, key by key:

- **Less than** :data:`GRACE_SECONDS` **behind, a handler is handed every
  change**, in order. A button that reports pressed and released as a value and
  is tapped twice while the handler is busy counts twice.
- **Further behind, it is handed only the newest.** Once the oldest change to a
  key has waited longer than the grace, everything waiting for that key becomes
  one change, from the value before the first of them to the newest value. So
  what waits is bounded, and a handler always ends on the current value. A key
  is never skipped for another key's sake.
- **A handler that keeps skipping is reported once**, through the callable its
  owner gives, which names it where its author looks.

One change is one run: :meth:`~HandlerChanges.offer` answers the change its
caller starts a run for, or None when it joined one already waiting, and the
run asks :meth:`~HandlerChanges.take` for what to hand the handler at the
moment it can begin. What a run waits for is its own: a script's plain ``def``
waits for the script's worker thread (``core/script_runs.py``); an async one
waits for one of its handler's :data:`RUNS_AT_ONCE` turns
(:meth:`~HandlerChanges.turn`), which leaves an ordinary handler's runs beside
each other, as they always were.

Everything here runs on the event loop's thread. Pure stdlib.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import Callable
from typing import Any

#: How far behind a handler may be and still be handed every change.
GRACE_SECONDS = 1.0

#: How long a handler skips changes, or leaves one waiting, before it is
#: reported as one that cannot keep up. A fader dragged for a few seconds over
#: a slow device is skipped too, and is nobody's fault.
REPORT_AFTER_SECONDS = 10.0

#: How many runs of one async handler may be going at once. A trigger whose
#: overlap is ``allow`` stops at the same number.
RUNS_AT_ONCE = 25


class Change:
    """One change waiting for a handler, and the run that will hand it over."""

    __slots__ = ("key", "old", "new", "asked")

    def __init__(self, key: str, old: Any, new: Any, asked: float):
        self.key = key
        self.old = old
        self.new = new
        self.asked = asked


class HandlerChanges:
    """The changes waiting for one state handler."""

    def __init__(self, cannot_keep_up: Callable[[str], None]):
        """``cannot_keep_up`` is called once, with the key, when the handler
        has been skipping changes for :data:`REPORT_AFTER_SECONDS`."""
        self._cannot_keep_up = cannot_keep_up
        self._waiting: dict[str, deque[Change]] = {}
        self._turns: asyncio.Semaphore | None = None
        self._turns_loop: asyncio.AbstractEventLoop | None = None
        self._skipping_since = self._last_skip = float("-inf")
        self._reported = False

    def offer(self, key: str, old: Any, new: Any) -> Change | None:
        """A change the handler should hear of: the :class:`Change` to start a
        run for, or None when it joined one already waiting. With no event
        loop running there is nothing to run it on: None, and nothing waits."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return None
        change = Change(key, old, new, time.monotonic())
        waiting = self._waiting.setdefault(key, deque())
        waiting.append(change)
        if waiting[0] is not change and self._past_the_grace(waiting[0]):
            self._keep_the_newest(waiting)
            return None
        return change

    def take(self, change: Change) -> tuple[str, Any, Any] | None:
        """``(key, old, new)`` for the run of ``change`` that is beginning, or
        None when a newer change took its place and there is nothing to run."""
        waiting = self._waiting.get(change.key, ())
        if change not in waiting:
            return None
        if waiting[0] is change and self._past_the_grace(change):
            self._keep_the_newest(waiting)
        self.drop(change)
        return change.key, change.old, change.new

    def drop(self, change: Change) -> None:
        """The run of ``change`` is over. One that ended before it took its
        change (refused, or its script unloaded) leaves nothing waiting for a
        run that will never come."""
        waiting = self._waiting.get(change.key, ())
        if change in waiting:
            waiting.remove(change)
            if not waiting:
                del self._waiting[change.key]

    def turn(self) -> contextlib.AbstractAsyncContextManager:
        """One of the handler's :data:`RUNS_AT_ONCE` turns: an async run waits
        for it, takes its change, and holds it until the handler returns."""
        loop = asyncio.get_running_loop()
        if self._turns is None or self._turns_loop is not loop:
            self._turns, self._turns_loop = asyncio.Semaphore(RUNS_AT_ONCE), loop
        return self._turns

    @staticmethod
    def _past_the_grace(oldest: Change) -> bool:
        return time.monotonic() - oldest.asked > GRACE_SECONDS

    def _keep_the_newest(self, waiting: deque[Change]) -> None:
        """Make everything waiting for a key one change, in the first one's
        place so a busy script's other handlers cannot push it back for ever."""
        first, newest = waiting[0], waiting[-1]
        if newest is not first:
            # Back at the value it started from: the last step it really took,
            # never a change from a value to itself.
            first.old = newest.old if first.old == newest.new else first.old
            first.new = newest.new
            waiting.clear()
            waiting.append(first)
            self._skipped(first)

    def _skipped(self, change: Change) -> None:
        now = time.monotonic()
        if now - self._last_skip > REPORT_AFTER_SECONDS:
            self._skipping_since = now
        self._last_skip = now
        behind_since = min(self._skipping_since, change.asked)
        if not self._reported and now - behind_since >= REPORT_AFTER_SECONDS:
            self._reported = True
            self._cannot_keep_up(change.key)
