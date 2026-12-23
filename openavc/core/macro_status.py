"""THE state keys that say how a macro is running.

``system.macro.<macro_id>.running`` (true while any run of it is going),
``.progress`` (0 to 100, how far through its steps it is) and ``.step`` (the
step it is on, in the words the panel's progress label shows). Every macro in
the project has all three from the moment it is loaded, so a control bound to
one draws before the macro first runs; with nothing running they read false, 0
and an empty text. A run that reaches its end leaves ``.progress`` at 100 for a
moment first (``FULL_SECONDS``), so a bar is seen to fill.

How far: each step of a list is an equal share of it, and a conditional's
branch shares out its own step's (``StepWindow``). A Delay moves the number
through its share while it waits, twice a second, so a bar follows a long one; a
Wait Until has no length to follow and holds at the start of its share.

Two runs of one macro at once share the keys. They follow the run started last
until it ends, and stay true until every run has.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import Counter
from collections.abc import AsyncIterator, Iterable, Iterator
from typing import Any, NamedTuple

PREFIX = "system.macro."
#: What each key reads while its macro is not running.
IDLE: dict[str, Any] = {"running": False, "progress": 0, "step": ""}

#: How often a Delay moves the number.
TICK_SECONDS = 0.5
#: How long the number stays at 100 once a run has reached its end.
FULL_SECONDS = 1.0


def status_key(macro_id: str, name: str) -> str:
    return f"{PREFIX}{macro_id}.{name}"


class StepWindow(NamedTuple):
    """The part of a run, in percent, that a list of steps or one step covers."""

    start: float = 0.0
    span: float = 100.0

    def share(self, index: int, total: int) -> StepWindow:
        """The part of this one that step ``index`` of ``total`` covers."""
        each = self.span / max(1, total)
        return StepWindow(self.start + each * index, each)

    def at(self, fraction: float) -> int:
        """How far the run is, that much of the way through this part."""
        return round(self.start + self.span * min(1.0, max(0.0, fraction)))


class RunStatus:
    """One run's hand on its macro's keys: what it writes counts while it is
    the run started last."""

    def __init__(self, owner: MacroStatus, macro_id: str) -> None:
        self._owner = owner
        self._macro_id = macro_id

    def step(self, window: StepWindow, words: str) -> None:
        self._owner.write(self, self._macro_id, {"progress": window.at(0), "step": words})

    @contextlib.asynccontextmanager
    async def during(self, window: StepWindow, seconds: float) -> AsyncIterator[None]:
        """Move the number through ``window`` for as long as the wait inside
        lasts. The wait keeps its own time: this only reports it."""
        if seconds <= TICK_SECONDS:
            yield
            return
        ticking = asyncio.create_task(self._tick(window, seconds))
        try:
            yield
        finally:
            ticking.cancel()

    async def _tick(self, window: StepWindow, seconds: float) -> None:
        began = time.monotonic()
        while True:
            await asyncio.sleep(TICK_SECONDS)
            fraction = (time.monotonic() - began) / seconds
            self._owner.write(self, self._macro_id, {"progress": window.at(fraction)})


class MacroStatus:
    """Every macro's three keys, for the macro engine to keep."""

    def __init__(self, state: Any) -> None:
        self._state = state
        self._declared: set[str] = set()
        self._latest: dict[str, RunStatus] = {}
        self._going: Counter[str] = Counter()

    def declare(self, macro_ids: Iterable[str]) -> None:
        """The project's macros: a new one's keys read idle, a removed one's go."""
        wanted = set(macro_ids)
        for macro_id in self._declared - wanted:
            self._latest.pop(macro_id, None)
            self._state.delete_batch([status_key(macro_id, name) for name in IDLE], source="system")
        fresh = {
            status_key(macro_id, name): value
            for macro_id in wanted - self._declared for name, value in IDLE.items()
        }
        if fresh:
            self._state.set_batch(fresh, source="system")
        self._declared = wanted

    @contextlib.contextmanager
    def running(self, macro_id: str) -> Iterator[RunStatus]:
        """One run of the macro, from its start to its end, however it ends."""
        run = RunStatus(self, macro_id)
        self._latest[macro_id] = run
        self._going[macro_id] += 1
        self.write(run, macro_id, {**IDLE, "running": True})
        finished = False
        try:
            yield run
            finished = True
        finally:
            self._going[macro_id] -= 1
            if not self._going[macro_id]:
                self._idle(macro_id, finished)

    def _idle(self, macro_id: str, finished: bool) -> None:
        """The last run going has ended, at its last step or before it."""
        del self._going[macro_id]
        if self._latest.pop(macro_id, None) is None or macro_id not in self._declared:
            return
        try:
            loop = asyncio.get_running_loop() if finished else None
        except RuntimeError:  # nothing to bring it back to 0 later
            loop = None
        if loop is None:
            self._put(macro_id, IDLE)
            return
        self._put(macro_id, {**IDLE, "progress": 100})
        loop.call_later(FULL_SECONDS, self._empty, macro_id)

    def _empty(self, macro_id: str) -> None:
        """Back to 0, unless the macro is running again or is gone."""
        if macro_id not in self._going and macro_id in self._declared:
            self._put(macro_id, {"progress": IDLE["progress"]})

    def write(self, run: RunStatus, macro_id: str, values: dict[str, Any]) -> None:
        if self._latest.get(macro_id) is run and macro_id in self._declared:
            self._put(macro_id, values)

    def _put(self, macro_id: str, values: dict[str, Any]) -> None:
        self._state.set_batch(
            {status_key(macro_id, name): value for name, value in values.items()}, source="system",
        )
