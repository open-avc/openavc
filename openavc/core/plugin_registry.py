"""
Plugin registration tracking and automatic cleanup.

Every PluginAPI call that creates a registration (subscription, state key,
background task) is recorded here. On plugin stop or uninstall, all
registrations are cleaned up automatically — plugin authors never manage this.
"""

import asyncio

from openavc.utils.logger import get_logger

log = get_logger(__name__)


class PluginRegistry:
    """Tracks all registrations made by a single plugin instance."""

    def __init__(self, plugin_id: str, guest_alias: str | None = None):
        self.plugin_id = plugin_id
        self.state_subscriptions: list[str] = []
        self.event_subscriptions: list[str] = []
        self.state_keys_set: set[str] = set()
        # var.* keys this plugin CREATED (the key didn't exist when first
        # written), so they can be removed on stop/uninstall. Declared /
        # pre-existing user variables are never tracked here, so writing to a
        # shared room-logic variable never causes it to be deleted.
        self.variable_keys_set: set[str] = set()
        self.managed_tasks: list[asyncio.Task] = []
        self.periodic_task_ids: list[str] = []
        # FastAPI APIRouter the plugin registered via api.register_router().
        # Mounted under /api/plugins/<id>/ext/* by the engine after start;
        # unmounted on stop. Route teardown is handled by the loader's
        # router hooks, not registry.cleanup().
        self.http_router = None
        # Panel-reachable ext path patterns from register_router(panel_paths=)
        # — routes a standalone panel's token may reach on a claimed instance.
        self.panel_ext_paths: list[str] = []
        self.media_ext_paths: list[str] = []
        # FastAPI APIRouter registered via api.register_guest_router().
        # Mounted under /api/plugins/<id>/guest/* with NO platform auth —
        # the plugin gates these routes itself. Same lifecycle as http_router.
        self.guest_router = None
        # The plugin's declared PLUGIN_INFO guest_alias, and whether the
        # mount refused it (another running plugin or a server route held
        # it, core/plugin_routes.py): what api.guest_path() answers from.
        self.guest_alias: str | None = guest_alias or None
        self.guest_alias_refused = False

    def guest_path(self) -> str:
        """Where guests reach the plugin's guest routes (PluginAPI.guest_path):
        ``/<guest_alias>`` unless its mount was refused, else the long
        ``/api/plugins/<id>/guest``."""
        if self.guest_alias and not self.guest_alias_refused:
            return f"/{self.guest_alias}"
        return f"/api/plugins/{self.plugin_id}/guest"

    def track_state_subscription(self, sub_id: str) -> None:
        self.state_subscriptions.append(sub_id)

    def track_event_subscription(self, handler_id: str) -> None:
        self.event_subscriptions.append(handler_id)

    def track_state_key(self, key: str) -> None:
        self.state_keys_set.add(key)

    def track_variable_key(self, key: str) -> None:
        self.variable_keys_set.add(key)

    def track_task(self, task: asyncio.Task) -> None:
        self.managed_tasks.append(task)

    def untrack_task(self, task: asyncio.Task) -> None:
        try:
            self.managed_tasks.remove(task)
        except ValueError:
            pass

    def track_periodic_task(self, task_id: str) -> None:
        self.periodic_task_ids.append(task_id)

    async def cleanup(self, state_store, event_bus) -> None:
        """Remove all tracked registrations. Called on plugin stop/uninstall."""
        log.debug(f"Cleaning up plugin '{self.plugin_id}': "
                  f"{len(self.state_subscriptions)} state subs, "
                  f"{len(self.event_subscriptions)} event subs, "
                  f"{len(self.state_keys_set)} state keys, "
                  f"{len(self.variable_keys_set)} variable keys, "
                  f"{len(self.managed_tasks)} tasks")

        for sub_id in self.state_subscriptions:
            try:
                state_store.unsubscribe(sub_id)
            except (KeyError, ValueError):
                log.debug(f"Failed to unsubscribe state sub {sub_id}")
        self.state_subscriptions.clear()

        for handler_id in self.event_subscriptions:
            try:
                event_bus.off(handler_id)
            except (KeyError, ValueError):
                log.debug(f"Failed to remove event handler {handler_id}")
        self.event_subscriptions.clear()

        for key in list(self.state_keys_set):
            try:
                state_store.delete(key)
            except (KeyError, ValueError):
                log.debug(f"Failed to clear state key {key}")
        self.state_keys_set.clear()

        # Remove only the user variables this plugin created (never declared
        # ones), so an uninstalled plugin doesn't leave orphaned var.* keys
        # still broadcasting to panels and satisfying triggers/conditions.
        for key in list(self.variable_keys_set):
            try:
                state_store.delete(key)
            except (KeyError, ValueError):
                log.debug(f"Failed to clear variable key {key}")
        self.variable_keys_set.clear()

        for task in self.managed_tasks:
            if not task.done():
                task.cancel()
                try:
                    await asyncio.wait_for(task, timeout=2.0)
                except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                    pass
        self.managed_tasks.clear()
        self.periodic_task_ids.clear()

        log.info(f"Plugin '{self.plugin_id}' cleanup complete")
