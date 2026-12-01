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
``on_switched_off_while_stopped`` (``tell_switched_off``). The loader bounds
and isolates both calls; the plugin test harness makes the same two, so a
plugin's tests see what the platform sends.

Whether an entry going off is a switch-off at all is ``is_switch_off``: a
door that turns an entry off only to record a start that failed says so
(``not_a_switch_off``), and its plugin is not told anyone switched it off.
"""

from __future__ import annotations

import copy
import inspect
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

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
