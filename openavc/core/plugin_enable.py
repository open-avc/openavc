"""Turning a plugin on: THE order both enable doors keep.

The Programmer's Enable (api/plugins.py) and the assistant's enable_plugin
(cloud/tools/plugin_tools.py) turn a plugin on the same way, in two steps.

First the project change. The plugin's entry is turned on, and made with its
schema's defaults when the project has none (``turn_on``), and the reconcile
of that change starts the plugin (core/project_reconcile.py). A plugin's
``start()`` therefore runs inside the change, with its entry in the project:
a config it saves there waits behind the change and lands in the entry, a
device it adds waits as it does when a project load starts the plugin, and a
change that is refused or not saved leaves nothing running.

Then what the change left (``started``). An entry that was on already, with
its plugin not running, gave the change nothing to follow, so that plugin is
started now by the reconcile's own step, under the same lock
(``Engine.start_plugin_left_stopped``). And a start that failed is recorded:
the entry is saved turned off, so the next start of the server does not try
it again. Nothing runs for that save to reconcile, so it is a bookkeeping
change, and no plugin is told it was switched off: nobody switched it off.

An update keeps the same record (``UpdateRun``, the engine's half of
core/plugin_update.py): a plugin that runs neither its
new version nor its previous one again has its entry saved turned off.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

from openavc.core.plugin_stop import UPDATE
from openavc.core.project_loader import PluginConfig, ProjectConfig, build_default_plugin_config


def with_switch(project: ProjectConfig | None, listed: dict[str, Any]) -> dict[str, Any]:
    """A listed plugin (``PluginLoader.list_plugins``, ``get_plugin_info``)
    with ``enabled``: whether ``project`` turns it on, which a plugin that is
    not running cannot say by its status. Both lists ask it: the
    Programmer's and the AI assistant's."""
    entry = project.plugins.get(listed["plugin_id"]) if project is not None else None
    return {**listed, "enabled": bool(entry is not None and entry.enabled)}


def turn_on(plugin_id: str, plugin_class: type) -> Callable[[ProjectConfig], None]:
    """The edit that turns ``plugin_id`` on: its entry enabled, and made with
    the defaults of ``plugin_class``'s ``CONFIG_SCHEMA`` when the project has
    none."""
    defaults = build_default_plugin_config(getattr(plugin_class, "CONFIG_SCHEMA", {}) or {})
    return functools.partial(_turn_on, plugin_id, defaults)


def _turn_on(plugin_id: str, defaults: dict[str, Any], project: ProjectConfig) -> None:
    entry = project.plugins.get(plugin_id)
    if entry is None:
        project.plugins[plugin_id] = PluginConfig(enabled=True, config=defaults)
    else:
        entry.enabled = True


def _turn_off(plugin_id: str, project: ProjectConfig) -> None:
    entry = project.plugins.get(plugin_id)
    if entry is not None:
        entry.enabled = False


async def started(engine, plugin_id: str, outcome) -> bool:
    """Whether ``plugin_id`` runs, once the change that turned it on is
    applied (``outcome``, its ``ApplyOutcome``). A plugin that change left
    alone and that is not running is started first. One that still does not
    run has its entry saved turned off before this answers; its settings
    stay."""
    loader = engine.plugin_loader
    if outcome.plugin_move(plugin_id) is None and not loader.is_running(plugin_id):
        await engine.start_plugin_left_stopped(plugin_id)
    if loader.is_running(plugin_id):
        return True
    await engine.persist_bookkeeping_change(functools.partial(_turn_off, plugin_id))
    return False


def entry_config(engine, plugin_id: str) -> dict[str, Any]:
    """The settings the project holds for ``plugin_id``, which both doors
    answer an enable with."""
    entry = engine.project.plugins.get(plugin_id) if engine.project else None
    return entry.config if entry is not None else {}


class UpdateRun:
    """What an update does to the running plugin, for a door that holds the
    engine (core/plugin_update.py ``PluginRun``): stopped for the update,
    started again with its entry's settings in whichever version the update
    leaves, and saved turned off when neither starts. Why a start failed is
    answered as the Programmer's card shows it, which can be the plugin's
    own exception text, or, ``for_cloud``, as the AI assistant may be told
    it (``PluginLoader.why_not_running``)."""

    def __init__(self, engine, plugin_id: str, *, for_cloud: bool = False) -> None:
        self._engine = engine
        self._plugin_id = plugin_id
        self.for_cloud = for_cloud

    async def stop(self) -> bool:
        was_running = await self._engine.plugin_loader.stop_plugin(self._plugin_id, UPDATE)
        project = self._engine.project
        return was_running and project is not None and self._plugin_id in project.plugins

    async def start(self) -> str | None:
        loader = self._engine.plugin_loader
        await loader.start_plugin(self._plugin_id, entry_config(self._engine, self._plugin_id))
        why = loader.why_not_running(self._plugin_id, for_cloud=self.for_cloud)
        return None if why is None else why[1]

    async def turn_off(self) -> None:
        await self._engine.persist_bookkeeping_change(functools.partial(_turn_off, self._plugin_id))
