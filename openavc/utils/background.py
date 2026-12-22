"""THE end of a task nobody awaits: what happens when an asyncio task that
was set off to run by itself (a service's loop, a receive handler's run, an
event emitted on the side) ends by raising.

Nothing reads such a task's result, so without a done-callback its failure
is lost, or reaches the log much later as asyncio's bare "Task exception was
never retrieved". :func:`failure_logger` is that callback, and
:func:`in_background` starts a task with it already attached. Either way a
cancelled task is left alone, and a failed one is logged at ERROR with its
traceback.

The line goes out through the caller's own logger, in the caller's own words
(``says``). utils/log_buffer.py sorts log lines into the device, script and
system categories by logger name, so one logger here would move a device's
failures off its own log page.

A task whose end stops a service hands ``then`` as well: it is called with
the exception once the line is written, and tells the service's record that
it has stopped (core/supervision.py ``stopped_until_restart``).

Standard library only.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any, Callable, Coroutine

#: What a task that names nothing else says when it fails: ``{name}`` is the
#: task's name.
BACKGROUND_TASK = "Background task {name!r} failed"

#: Told the exception that ended a task, once it is logged.
Then = Callable[[BaseException], None]


def failure_logger(
    log: logging.Logger, says: str = BACKGROUND_TASK, *, then: Then | None = None,
) -> Callable[[asyncio.Task], None]:
    """The done-callback for a task nobody awaits: a failure is logged on
    ``log`` at ERROR as ``"<says>: <the exception>"`` with its traceback,
    then handed to ``then``. ``says`` may name the task as ``{name}``."""

    def ended(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None:
            return
        log.error(f"{says.format(name=task.get_name())}: {exc}", exc_info=exc)
        if then is not None:
            then(exc)

    return ended


def in_background(
    coro: Coroutine[Any, Any, Any],
    log: logging.Logger,
    says: str = BACKGROUND_TASK,
    *,
    then: Then | None = None,
    name: str | None = None,
) -> asyncio.Task:
    """Start ``coro`` as a task whose failure is logged, not lost
    (:func:`failure_logger`)."""
    task = asyncio.create_task(coro, name=name)
    task.add_done_callback(failure_logger(log, says, then=then))
    return task


async def see_through(coro: Coroutine[Any, Any, Any]) -> None:
    """Await ``coro``, a write in a thread that cannot be called back, until
    it is over whatever happens. A CancelledError from here says the write was
    made; one that failed raises its own error instead."""
    writing = asyncio.ensure_future(coro)
    try:
        await asyncio.shield(writing)
    except asyncio.CancelledError:
        while not writing.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait({writing})
        writing.result()
        raise
