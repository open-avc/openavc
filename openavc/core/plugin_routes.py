"""A running plugin's HTTP routes: mounting the routers it registered, through
the app's hooks, and THE problem record those mounts leave for its card.

A plugin registers an authed router (``api.register_router``) and an open
guest router (``api.register_guest_router``) during ``start()``. The loader
(core/plugin_loader.py) asks :class:`PluginRoutes` to mount them once the
start has worked and to take them down at every end. The FastAPI app lives in
main.py, so the mounts are four hooks main.py hands over (``set_hooks``);
api/plugin_ext.py does the mounting.

A mount that does not fully work leaves the plugin running, so what went
wrong is kept as the plugin's problem record, subject -> sentence, which both
plugin listings serve as ``problems`` and its page shows whatever its status
(beside ``network_ports``, a port the plugin was refused, which
core/plugin_ports.py keeps):

* ``guest_alias``: its short guest address (PLUGIN_INFO ``guest_alias``) was
  not set up, because another running plugin or a route of the server's own
  already had it. The sentence is the guest mount's (api/plugin_ext.py).
* ``routes`` / ``guest_routes``: a mount that raised. The Log has the
  traceback; the card says where to look.

The record is set when the routes mount and dropped when they come down. The
registry's ``guest_alias_refused`` is set beside it, which
``PluginAPI.guest_path`` answers from (``PluginRegistry.guest_path``): the
path guests reach the plugin at, ``/<guest_alias>`` for a plugin that declares
a short address unless its mount refused it, else ``/api/plugins/<id>/guest``.
Inside ``start()`` it answers the short address, which is mounted right after
``start()`` returns; a plugin asks each time it shows the address (a display,
a QR code) rather than keeping it.

Everything here logs as the loader, which the plugin page's log filters on.
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.core.plugin_registry import PluginRegistry
from openavc.utils.logger import get_logger

log = get_logger("openavc.core.plugin_loader")

# What _call_hook answers for a hook that raised.
_HOOK_FAILED = object()

ROUTES_NOT_SET_UP = (
    "This plugin's own web addresses could not be set up. "
    "The Programmer's Log has the details."
)
GUEST_ROUTES_NOT_SET_UP = (
    "This plugin's guest addresses could not be set up. "
    "The Programmer's Log has the details."
)

# The subjects that leave a plugin on its long guest address.
_SHORT_ADDRESS_LOST = frozenset({"guest_alias", "guest_routes"})


def _call_hook(hook: Callable[..., Any], failure: str, *args: Any) -> Any:
    """Call one of the app's router hooks and answer what it returned, or
    ``_HOOK_FAILED``. A failure is logged, never raised: a mount must not
    abort a started plugin, nor an unmount block a stop."""
    try:
        return hook(*args)
    except Exception:  # The hook is the app's; isolate it like plugin code
        log.exception(failure)
        return _HOOK_FAILED


class PluginRoutes:
    """The app's router hooks and the problem record of each running plugin."""

    def __init__(self) -> None:
        self._mount_fn: Callable[..., Any] | None = None
        self._unmount_fn: Callable[..., Any] | None = None
        self._mount_guest_fn: Callable[..., Any] | None = None
        self._unmount_guest_fn: Callable[..., Any] | None = None
        self._problems: dict[str, dict[str, str]] = {}

    def set_hooks(self, mount_fn, unmount_fn, mount_guest_fn=None, unmount_guest_fn=None) -> None:
        """The four hooks, as ``PluginLoader.set_router_hooks`` describes them."""
        self._mount_fn = mount_fn
        self._unmount_fn = unmount_fn
        self._mount_guest_fn = mount_guest_fn
        self._unmount_guest_fn = unmount_guest_fn

    def mount(self, plugin_id: str, registry: PluginRegistry, guest_alias: str | None) -> None:
        """Mount the routers a plugin registered during start(). A mount that
        fails, or a short guest address that could not be set up, goes on the
        plugin's problem record, and the plugin stays started."""
        problems = {
            **self._mount_ext(plugin_id, registry),
            **self._mount_guest(plugin_id, registry, guest_alias),
        }
        registry.guest_alias_refused = bool(problems.keys() & _SHORT_ADDRESS_LOST)
        if problems:
            self._problems[plugin_id] = problems

    def unmount(self, plugin_id: str) -> None:
        """Take a plugin's routes down, on every end whether or not it mounted
        any, and drop the problem record their mount left. A failure is
        logged and the end goes on."""
        self._problems.pop(plugin_id, None)
        hooks = (
            (self._unmount_fn, "HTTP router"),
            (self._unmount_guest_fn, "guest HTTP router"),
        )
        for unmount, what in hooks:
            if unmount:
                _call_hook(unmount, f"Failed to unmount {what} for plugin '{plugin_id}'", plugin_id)

    def add_problems(self, plugin_id: str, entry: dict[str, Any]) -> None:
        """The plugin's problem record on a listing, as ``problems``, when it
        has one. Platform sentences only, so the cloud's listing carries it
        as written."""
        problems = self._problems.get(plugin_id)
        if problems:
            entry["problems"] = dict(problems)

    def _mount_ext(self, plugin_id: str, registry: PluginRegistry) -> dict[str, str]:
        """Mount the authed router, if any; its problem, if the mount raised."""
        if registry.http_router is None or not self._mount_fn:
            return {}
        mounted = _call_hook(
            self._mount_fn,
            f"Failed to mount HTTP router for plugin '{plugin_id}'",
            plugin_id,
            registry.http_router,
            registry.panel_ext_paths or None,
            registry.media_ext_paths or None,
        )
        return {"routes": ROUTES_NOT_SET_UP} if mounted is _HOOK_FAILED else {}

    def _mount_guest(
        self, plugin_id: str, registry: PluginRegistry, guest_alias: str | None
    ) -> dict[str, str]:
        """Mount the guest router, if any; its problem, if the mount raised
        or answered why the short address was not set up."""
        if registry.guest_router is None or not self._mount_guest_fn:
            return {}
        mounted = _call_hook(
            self._mount_guest_fn,
            f"Failed to mount guest HTTP router for plugin '{plugin_id}'",
            plugin_id, registry.guest_router, guest_alias,
        )
        if mounted is _HOOK_FAILED:
            return {"guest_routes": GUEST_ROUTES_NOT_SET_UP}
        return {"guest_alias": mounted} if isinstance(mounted, str) and mounted else {}
