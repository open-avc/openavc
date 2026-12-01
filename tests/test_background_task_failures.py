"""A task nobody awaits that ends by raising is logged at ERROR with its
traceback, through its own module's logger and in its own words
(openavc/utils/background.py), and a cancelled one says nothing.

Each module that sets such tasks off keeps the line it has always written:
the logger name decides which log page a line reaches (utils/log_buffer.py),
so every one is held here, word for word.
"""

from __future__ import annotations

import asyncio
import importlib
import logging

import pytest

from openavc.utils.background import BACKGROUND_TASK, failure_logger, in_background


async def _ended_by(exc: BaseException, name: str = "pinned") -> asyncio.Task:
    async def fails():
        raise exc

    task = asyncio.get_running_loop().create_task(fails(), name=name)
    with pytest.raises(type(exc)):
        await task
    return task


async def _cancelled() -> asyncio.Task:
    task = asyncio.get_running_loop().create_task(asyncio.sleep(10))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    return task


def _error_lines(caplog, logger: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == logger and r.levelno >= logging.ERROR]


# --- the helper --------------------------------------------------------------


async def test_a_failed_task_is_logged_with_its_traceback_and_its_name(caplog):
    log = logging.getLogger("openavc.test.background")
    boom = RuntimeError("boom")
    task = await _ended_by(boom, name="the loop")
    with caplog.at_level(logging.DEBUG, logger=log.name):
        failure_logger(log)(task)
    [line] = _error_lines(caplog, log.name)
    assert line.getMessage() == "Background task 'the loop' failed: boom"
    assert line.exc_info[1] is boom
    assert BACKGROUND_TASK == "Background task {name!r} failed"


async def test_then_hears_the_exception_after_the_line_is_written(caplog):
    log = logging.getLogger("openavc.test.background")
    heard = []

    def then(exc):
        heard.append((exc, len(_error_lines(caplog, log.name))))

    boom = ValueError("bad")
    task = await _ended_by(boom)
    with caplog.at_level(logging.DEBUG, logger=log.name):
        failure_logger(log, "The thing stopped", then=then)(task)
    assert heard == [(boom, 1)]
    assert _error_lines(caplog, log.name)[0].getMessage() == "The thing stopped: bad"


async def test_a_cancelled_or_finished_task_says_nothing(caplog):
    log = logging.getLogger("openavc.test.background")
    heard = []
    done = asyncio.get_running_loop().create_task(asyncio.sleep(0))
    await done
    with caplog.at_level(logging.DEBUG, logger=log.name):
        for task in (await _cancelled(), done):
            failure_logger(log, then=heard.append)(task)
    assert _error_lines(caplog, log.name) == []
    assert heard == []


async def test_in_background_attaches_the_logger(caplog):
    log = logging.getLogger("openavc.test.background")
    heard = []

    async def fails():
        raise OSError("gone")

    with caplog.at_level(logging.DEBUG, logger=log.name):
        task = in_background(fails(), log, "Watcher failed", then=heard.append, name="w")
        with pytest.raises(OSError):
            await task
        await asyncio.sleep(0)  # the done-callbacks run on the next turn
    assert task.get_name() == "w"
    [line] = _error_lines(caplog, log.name)
    assert line.getMessage() == "Watcher failed: gone"
    assert [type(e) for e in heard] == [OSError]


# --- every module's line, as it has always been written -----------------------

# (module, the callback's name there, the logger it writes on, the line for
# RuntimeError("boom") in a task named "pinned")
MODULE_LINES = [
    ("openavc.api.routes.events", "_log_task_exception", "openavc.api.routes.events",
     "Event emit failed: boom"),
    ("openavc.core.device_reconnect", "_log_task_exception", "openavc.core.device_manager",
     "Unhandled exception in background task: boom"),
    ("openavc.core.device_web_ui", "_log_task_exception", "openavc.core.device_manager",
     "Unhandled exception in background task: boom"),
    ("openavc.core.pending_settings", "_log_task_exception", "openavc.core.device_manager",
     "Unhandled exception in background task: boom"),
    ("openavc.core.plugin_loader", "_log_task_exception", "openavc.core.plugin_loader",
     "Background task 'pinned' failed: boom"),
    ("openavc.core.trigger_engine", "_log_task_exception", "openavc.core.trigger_engine",
     "Background task 'pinned' failed: boom"),
    ("openavc.core.ui_events", "_log_task_exception", "openavc.core.ui_events",
     "Background task failed: boom"),
    ("openavc.core.ws_hub", "_log_task_exception", "openavc.core.ws_hub",
     "Background task failed: boom"),
    ("openavc.core.macro_engine", "_log_detached_failure", "openavc.core.macro_engine",
     "Macro task failed with nobody waiting on it: boom"),
    ("openavc.transport.multicast_listener", "_log_task_exception",
     "openavc.transport.multicast_listener",
     "Unhandled exception in multicast push callback: boom"),
    ("openavc.transport.osc", "_log_task_exception", "openavc.transport.osc",
     "Unhandled exception in OSC on_data task: boom"),
    ("openavc.transport.serial_transport", "_log_task_exception",
     "openavc.transport.serial_transport", "Unhandled exception in serial on_data task: boom"),
    ("openavc.transport.ssh", "_log_task_exception", "openavc.transport.ssh",
     "Unhandled exception in SSH on_data task: boom"),
    ("openavc.transport.tcp_listener", "_log_task_exception", "openavc.transport.tcp_listener",
     "Unhandled exception in TCP push callback: boom"),
    ("openavc.transport.tcp", "_log_task_exception", "openavc.transport.tcp",
     "Unhandled exception in TCP on_data task: boom"),
    ("openavc.transport.udp_listener", "_log_task_exception", "openavc.transport.udp_listener",
     "Unhandled exception in UDP push callback: boom"),
    ("openavc.transport.udp", "_log_task_exception", "openavc.transport.udp",
     "Unhandled exception in UDP on_data task: boom"),
]


@pytest.mark.parametrize(
    "module, callback, logger, says", MODULE_LINES, ids=[m[0] for m in MODULE_LINES],
)
async def test_each_module_keeps_its_own_line(caplog, module, callback, logger, says):
    ended = getattr(importlib.import_module(module), callback)
    boom = RuntimeError("boom")
    task = await _ended_by(boom)
    with caplog.at_level(logging.DEBUG, logger=logger):
        ended(task)
        ended(await _cancelled())
    [line] = _error_lines(caplog, logger)
    assert line.getMessage() == says
    assert line.exc_info[1] is boom


async def test_the_state_persisters_flush_keeps_its_line(caplog):
    from openavc.core.state_persister import StatePersister

    boom = RuntimeError("boom")
    task = await _ended_by(boom)
    with caplog.at_level(logging.DEBUG, logger="openavc.core.state_persister"):
        StatePersister._on_flush_done(task)
    [line] = _error_lines(caplog, "openavc.core.state_persister")
    assert line.getMessage() == "State persister flush task failed: boom"
    assert line.exc_info[1] is boom


async def test_a_state_listener_that_fails_is_logged_with_its_traceback(caplog):
    """The store's own tasks (a write's events, an async listener) were the
    one copy that left the traceback out."""
    from openavc.core.state_store import StateStore

    store = StateStore()
    boom = RuntimeError("boom")

    async def listener(*_args):
        raise boom

    store.subscribe("var.x", listener)
    with caplog.at_level(logging.DEBUG, logger="openavc.core.state_store"):
        store.set("var.x", 1)
        await store.flush_pending_events()
    [line] = _error_lines(caplog, "openavc.core.state_store")
    assert line.getMessage() == "State callback error: boom"
    assert line.exc_info[1] is boom
    assert not store._pending_tasks


async def test_the_engines_own_background_tasks_keep_their_line(caplog):
    """The engine's tasks (core/engine_lifecycle.py, core/runtime_services.py)
    are set off by in_background on the engine's logger, in its default words."""
    from openavc.core import engine_lifecycle, runtime_services

    assert engine_lifecycle.log is runtime_services.log
    boom = RuntimeError("boom")

    async def fails():
        raise boom

    with caplog.at_level(logging.DEBUG, logger="openavc.core.engine"):
        task = in_background(fails(), engine_lifecycle.log, name="pinned")
        with pytest.raises(RuntimeError):
            await task
        await asyncio.sleep(0)
    [line] = _error_lines(caplog, "openavc.core.engine")
    assert line.getMessage() == "Background task 'pinned' failed: boom"
    assert line.exc_info[1] is boom
