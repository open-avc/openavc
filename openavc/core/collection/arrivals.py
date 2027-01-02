"""Settles the examples a driver's page waits with (``core/collection/examples``)
once their device says what it has.

Watched only while something waits. What a device lists comes in many pieces,
so what comes within :data:`TOGETHER_S` is taken together, in one change to the
project: two pages are on the same ones, in order, and not on whichever was
heard of first. A simulator's child entities settle nothing
(``Installed.own_children``): the page works on them meanwhile.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from openavc.core.collection.examples import Waiting, waiting_in
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

log = get_logger(__name__)

_CHANGED = "system.project.reloaded"
#: How long what a device lists has to come in, and the wait after a change that failed.
TOGETHER_S, AGAIN_S = 1.5, 30.0


class Arrivals:
    def __init__(self, engine: Any, settle: Callable[[], Awaitable[None]]) -> None:
        self._engine, self._settle = engine, settle
        #: The subscription to each type of child entity that is waited for.
        self._watched: dict[Waiting, str] = {}
        self._event = ""
        self._timer: asyncio.TimerHandle | None = None

    def start(self) -> None:
        self._event = self._engine.events.on(_CHANGED, self._on_project)
        self.follow()

    def stop(self) -> None:
        if self._event:
            self._engine.events.off(self._event)
            self._event = ""
        self._watch(set())
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    async def _on_project(self, event: str, payload: Any = None) -> None:
        self.follow()

    def follow(self) -> None:
        """Watch for what the project waits for now."""
        waiting = waiting_in(self._engine.project)
        if self._watch(waiting):
            self._look_in(TOGETHER_S)  # they may be there already

    def _watch(self, waiting: set[Waiting]) -> bool:
        """Whether there is one that was not watched for."""
        state = self._engine.state
        for gone in self._watched.keys() - waiting:
            state.unsubscribe(self._watched.pop(gone))
        new = waiting - self._watched.keys()
        self._watched |= {one: state.subscribe_children(*one, self._on_child) for one in new}
        return bool(new)

    def _on_child(self, key: str, old: Any, new: Any, source: Any = None) -> None:
        self._look_in(TOGETHER_S)

    def _look_in(self, seconds: float) -> None:
        if self._timer is None:
            self._timer = asyncio.get_running_loop().call_later(seconds, self._look)

    def _look(self) -> None:
        self._timer = None
        if self._watched:
            in_background(self._settle(), log, "The controls of an example page could not be put on what their device has", then=self._failed)

    def _failed(self, error: BaseException) -> None:
        if self._watched:
            self._look_in(AGAIN_S)
