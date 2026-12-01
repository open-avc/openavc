"""Why a plugin ends, and how the plugin is told: THE reasons the platform
ends one for, and the two calls that hand one over.

Each reason is a word. The loader (core/plugin_loader.py) is given one with
every end and decides from it what the end adds to the stop: a plugin that is
leaving the project or the system is forgotten, and one whose own start
failed has nothing mounted to take down. Every door that ends a plugin names
its reason from here, so no two doors spell one differently.

A plugin hears it in one of two ways, both optional to it. One that is
running is told through its ``stop()``, when that declares a ``reason``
parameter (``call_stop``); a ``stop()`` that takes none is called as it
always was. One that is not running has no instance to tell, so when its
project entry is switched off its class is told instead, through
``on_switched_off_while_stopped`` (``tell_switched_off``). The loader makes
both through their bounded forms here (``bounded_stop``,
``bounded_tell_switched_off``): under the timeout it names, every failure
logged and none raised, so a plugin that hangs or raises never stops the
platform's own teardown. The plugin test harness makes the same two calls
unbounded, so a plugin's tests see what the platform sends. What a teardown
takes back that nothing else held, the tasks still running under the plugin's
name, is ``reap_named_tasks``.

Everything here logs as the loader, which the plugin page's log filters on.

Whether an entry going off is a switch-off at all is ``is_switch_off``: a
door that turns an entry off only to record a start that failed says so
(``not_a_switch_off``), and its plugin is not told anyone switched it off.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from openavc.core.plugin_extension_rules import plugin_namespace
from openavc.utils.logger import get_logger

log = get_logger("openavc.core.plugin_loader")

# The project's entry for the plugin was turned off: in the Programmer, by
# the AI assistant, or by a project that was loaded with it turned off.
SWITCHED_OFF = "switched_off"
# The project no longer lists the plugin: its entry was removed, or a project
# was loaded that has none.
NOT_IN_PROJECT = "not_in_project"
# The plugin is being uninstalled.
REMOVED = "removed"
# The plugin is restarted to take new settings; its start follows.
SETTINGS = "settings"
# A new version of the plugin is being installed.
UPDATE = "update"
# The server is stopping or restarting.
SERVER_STOPPING = "server_stopping"
# The plugin's callbacks failed too many times in a row.
FAILURES = "failures"
# The plugin's own start raised or timed out.
START_FAILED = "start_failed"

STOP_REASONS = (
    SWITCHED_OFF,
    NOT_IN_PROJECT,
    REMOVED,
    SETTINGS,
    UPDATE,
    SERVER_STOPPING,
    FAILURES,
    START_FAILED,
)

# The class hook a plugin that is not running is told through.
SWITCHED_OFF_HOOK = "on_switched_off_while_stopped"


def _takes_reason(stop: Any) -> bool:
    """Whether a plugin's ``stop`` declares a parameter named ``reason``.
    One that only takes ``**kwargs`` does not, and neither does one whose
    signature cannot be read."""
    try:
        parameter = inspect.signature(stop).parameters.get("reason")
    except (TypeError, ValueError):
        return False
    return parameter is not None and parameter.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY,
    )


async def call_stop(instance: Any, reason: str | None) -> None:
    """Await a plugin's ``stop()``, handing it ``reason`` by keyword when it
    declares that parameter. ``None`` calls it with nothing, as a release
    that gave no reason did."""
    stop = instance.stop
    if reason is not None and _takes_reason(stop):
        await stop(reason=reason)
    else:
        await stop()


async def tell_switched_off(plugin_class: Any, config: dict | None) -> bool:
    """Tell a plugin that is not running that its project entry was switched
    off: its class's ``on_switched_off_while_stopped``, handed a copy of the
    entry's config. Returns whether the class has the hook. One that is not
    an ``async def`` raises ``TypeError`` and is not called."""
    hook = getattr(plugin_class, SWITCHED_OFF_HOOK, None)
    if not callable(hook):
        return False
    if not inspect.iscoroutinefunction(hook):
        raise TypeError(f"{SWITCHED_OFF_HOOK} must be an async method")
    await hook(copy.deepcopy(config or {}))
    return True


# What a bounded stop() logs: (after the timeout, when it raised), for a stop
# and for the one that cleans up after the plugin's own failed start.
_STOP_WORDING = (" — continuing teardown", "raised an exception")
_FAILED_START_WORDING = (
    " while cleaning up a failed start", "raised while cleaning up a failed start",
)


async def bounded_stop(plugin_id: str, instance: Any, reason: str, timeout: float) -> None:
    """Call a plugin's stop() under ``timeout``, handing it ``reason`` when
    it takes one, every exception logged and swallowed."""
    timed_out, raised = _FAILED_START_WORDING if reason == START_FAILED else _STOP_WORDING
    try:
        await asyncio.wait_for(call_stop(instance, reason), timeout=timeout)
    except asyncio.TimeoutError:
        log.error(f"Plugin '{plugin_id}' stop() timed out after {timeout}s{timed_out}")
    except Exception:  # Catch-all: plugin stop() runs arbitrary code
        log.exception(f"Plugin '{plugin_id}' stop() {raised}")


async def bounded_tell_switched_off(
    plugin_id: str, plugin_class: Any, config: dict | None, timeout: float,
) -> None:
    """``tell_switched_off`` under ``timeout``, every exception logged and
    swallowed."""
    try:
        await asyncio.wait_for(tell_switched_off(plugin_class, config), timeout=timeout)
    except asyncio.TimeoutError:
        log.error(f"Plugin '{plugin_id}' {SWITCHED_OFF_HOOK}() timed out after {timeout}s")
    except Exception:  # Catch-all: the hook runs arbitrary plugin code
        log.exception(f"Plugin '{plugin_id}' {SWITCHED_OFF_HOOK}() raised an exception")


def reap_named_tasks(plugin_id: str) -> None:
    """Cancel every task still running under the plugin's name.

    Every task a PluginAPI creates is named ``plugin.<id>.<name>``, so this
    catches anything the registry didn't hold. A periodic task that escapes
    tracking keeps executing actions after the plugin is gone (seen in the
    field: a leaked hold-repeat drove a volume macro four times a second
    through a stop, an uninstall and a reinstall). Nothing named for the plugin
    survives a teardown.
    """
    prefix = plugin_namespace(plugin_id)
    for task in asyncio.all_tasks():
        name = task.get_name() or ""
        if name.startswith(prefix) and not task.done():
            log.warning(
                f"Reaping orphaned task '{name}' that outlived plugin "
                f"'{plugin_id}' teardown"
            )
            task.cancel()


# The plugins whose entry the change now running turns off without anyone
# having switched them off.
_recording_a_failed_start: ContextVar[frozenset[str]] = ContextVar(
    "openavc_plugin_failed_start_recorded", default=frozenset(),
)


@contextmanager
def not_a_switch_off(plugin_id: str) -> Iterator[None]:
    """Around the project change a door makes to record how a start it just
    tried went. When the start failed, the entry is saved turned off so the
    next boot does not try it again; nobody switched the plugin off, so the
    change is not one that tells it so (``is_switch_off``)."""
    token = _recording_a_failed_start.set(_recording_a_failed_start.get() | {plugin_id})
    try:
        yield
    finally:
        _recording_a_failed_start.reset(token)


def is_switch_off(plugin_id: str) -> bool:
    """Whether the change now running, when it turns ``plugin_id``'s entry
    off, is somebody switching the plugin off."""
    return plugin_id not in _recording_a_failed_start.get()
