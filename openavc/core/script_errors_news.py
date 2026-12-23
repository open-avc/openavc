"""THE announcement that what is failing in the scripts changed.

``script.errors.changed``, to every open Programmer: one message for the whole
of what ``GET /api/scripts/errors`` answers (a failure while running, a script
that did not load, a load that was given up on), sent by whatever changes any
of it. It carries nothing: the Scripts view asks the record again, which is
the only place a failure is read from.

It goes past the event bus, unlike ``script.error``. The bus drops an event at
its chain limit, so a script's own event dropped there could never be reported
on it, and a script that listens for ``script.error`` would hear it and start
the chain again. This one no script hears.

``ScriptEngine.install`` is handed ``changed``; ``Engine`` makes it over its
``broadcast_ws``.
"""

from __future__ import annotations

from typing import Any, Callable, Coroutine

from openavc.core import script_runs
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

log = get_logger(__name__)

ERRORS_CHANGED = "script.errors.changed"


class ScriptErrorsNews:
    """Sends the message over ``broadcast``, once for all that changed in one
    turn of the loop (a project whose five scripts fail to load is one)."""

    def __init__(self, broadcast: Callable[[dict[str, Any]], Coroutine[Any, Any, None]]) -> None:
        self._broadcast = broadcast
        self._owed = False

    def changed(self) -> None:
        """What is failing changed. From any thread: a state handler fails on
        the thread that wrote the key, and a load given up on ends on its own.
        With no loop running there is no Programmer to tell."""
        loop = script_runs.live_loop()
        if loop is None or self._owed:
            return
        self._owed = True
        loop.call_soon_threadsafe(self._send)

    def _send(self) -> None:
        self._owed = False
        in_background(
            self._broadcast({"type": ERRORS_CHANGED}), log,
            "Could not say that the script errors changed",
        )
