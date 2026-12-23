"""
Plugin loader: the running plugins' lifecycle, what is said about them, and error isolation.

One PluginLoader per Engine. It registers the plugin classes a scan of
plugin_repo/ finds, starts and stops plugins as the project's plugin config
says, and keeps what the Programmer and the cloud are told about each one:
running, stopped, missing, incompatible or in error, and why.

Its neighbours hold the rules it applies: core/plugin_import.py finds and
imports a plugin's code (the startup scan and an install both use it),
core/plugin_declarations.py what makes each declaration valid,
core/plugin_manifest.py whether an imported class may start on this machine,
and core/plugin_extensions.py what the panel and the IDE are served from a
plugin's EXTENSIONS. This module stays the import path for the class
registry, ``get_platform_id`` and the declaration validators, which
openavc-plugins and other modules import from here.

A plugin is third-party code, so every call into it (start, stop, health
check, config hook) runs under a timeout and its failure is contained: a
plugin that raises or hangs is marked in error and torn down, and never stops
the server starting, stopping or answering. The timeouts are read from this
module when each call is made, so a test can shorten them here.

A plugin ends through one teardown (``_teardown``), whatever ended it: its
reason (core/plugin_stop.py) comes with every end and is handed to the
plugin's own stop(), and ``stop_plugin`` is the door every end outside this
module comes through. A plugin that is not running when its project entry is
switched off is told on its class (``switched_off_while_stopped``).
"""

import asyncio
import functools
import platform
import threading
from pathlib import Path
from typing import Any, NamedTuple

from openavc.core import plugin_manifest, plugin_outcome
from openavc.core.plugin_api import PluginAPI, PluginRefusal
from openavc.core.plugin_config import with_plugin_defaults
from openavc.core.plugin_extensions import (
    collect_extensions,
    sandbox_permissions,
    served_surface_layout,
    validate_extensions as validate_extensions,
)
from openavc.core.plugin_import import make_deps_loadable, plugin_folders
from openavc.core.plugin_declarations import platform_supported
from openavc.core.plugin_extension_rules import plugin_namespace
from openavc.core.plugin_manifest import (
    validate_macro_actions as validate_macro_actions,
    validate_script_api as validate_script_api,
)
from openavc.core.plugin_ports import PluginPorts
from openavc.core.plugin_registry import PluginRegistry
from openavc.core.plugin_routes import PluginRoutes
from openavc.core.plugin_stop import (
    FAILURES,
    NOT_IN_PROJECT,
    REMOVED,
    SERVER_STOPPING,
    SETTINGS,
    START_FAILED,
    UPDATE,
    bounded_stop,
    bounded_tell_switched_off,
    reap_named_tasks,
)
from openavc.core.system_plugins import is_part_of_system
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import text_as

log = get_logger(__name__)


_log_task_exception = failure_logger(log)


# Global plugin class registry: plugin_id -> plugin_class
_PLUGIN_CLASS_REGISTRY: dict[str, type] = {}
_REGISTRY_LOCK = threading.Lock()

# Max consecutive callback failures before auto-disable
MAX_CALLBACK_FAILURES = 10

# Lifecycle-hook timeouts. Plugins are arbitrary third-party code, so a
# start()/stop()/health_check() that never returns must not hang startup,
# shutdown, or a REST request forever.
PLUGIN_START_TIMEOUT = 30.0
PLUGIN_STOP_TIMEOUT = 10.0
PLUGIN_HEALTH_TIMEOUT = 5.0
# Bound for a plugin's on_config_changed hook. apply_config runs under the
# per-plugin lifecycle lock (via restart_or_apply), so a hung hook would
# otherwise wedge every future stop/start of that plugin.
PLUGIN_APPLY_TIMEOUT = 10.0

# Cap on in-flight plugin-log → event tasks. A plugin logging in a tight loop
# can't spawn unbounded one-shot tasks on the shared event loop; past the cap
# the event mirror is dropped (the logger line is still written).
MAX_PENDING_LOG_EVENTS = 1000


# A (system, machine) pair with its own platform id, then each system's id
# for any other machine; a system in neither is "unknown".
_PLATFORM_BY_MACHINE = {
    ("linux", "aarch64"): "linux_arm64", ("linux", "arm64"): "linux_arm64",
    ("darwin", "arm64"): "mac_arm64", ("darwin", "x86_64"): "mac_x64",
}
_PLATFORM_BY_SYSTEM = {"windows": "win_x64", "linux": "linux_x64"}


def get_platform_id() -> str:
    """Detect the current platform identifier."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    by_machine = _PLATFORM_BY_MACHINE.get((system, machine))
    return by_machine or _PLATFORM_BY_SYSTEM.get(system, "unknown")


def get_plugin_registry() -> dict[str, type]:
    """Return the global plugin class registry."""
    return _PLUGIN_CLASS_REGISTRY


def register_plugin_class(plugin_class: type) -> None:
    """Register a plugin class in the global registry."""
    info = getattr(plugin_class, "PLUGIN_INFO", None)
    if info and "id" in info:
        plugin_id = info["id"]
        with _REGISTRY_LOCK:
            if plugin_id in _PLUGIN_CLASS_REGISTRY:
                existing = _PLUGIN_CLASS_REGISTRY[plugin_id]
                log.warning(
                    "Plugin ID '%s' already registered (%s), overwriting with %s",
                    plugin_id, existing.__module__, plugin_class.__module__,
                )
            _PLUGIN_CLASS_REGISTRY[plugin_id] = plugin_class
        log.debug(f"Registered plugin class: {plugin_id}")


def unregister_plugin_class(plugin_id: str) -> bool:
    """Unregister a plugin class. Returns True if found."""
    with _REGISTRY_LOCK:
        removed = _PLUGIN_CLASS_REGISTRY.pop(plugin_id, None) is not None
    if removed:
        log.info(f"Unregistered plugin class: {plugin_id}")
    return removed


class _Run(NamedTuple):
    """One run of a plugin: its instance (None when its constructor never
    returned) and what the platform built for it."""

    instance: Any
    registry: PluginRegistry | None
    api: PluginAPI | None


def _start_failure_text(plugin_id: str, error: Exception) -> str:
    """The error a failed start() stores, logged as it is stored."""
    if isinstance(error, asyncio.TimeoutError):
        msg = f"start() timed out after {PLUGIN_START_TIMEOUT}s"
        log.error(f"Plugin '{plugin_id}' {msg}")
        return msg
    msg = str(error)
    # The type and text in the message itself, not only the traceback: the Log
    # view shows a record's message, and the cloud's answer for an unmarked
    # failure sends the reader there.
    log.exception(f"Plugin '{plugin_id}' failed to start: {type(error).__name__}: {error}")
    return msg


def _as_written(_plugin_id: str, declared: Any) -> Any:
    return declared


def _without_handlers(_plugin_id: str, declared: dict) -> dict:
    """Each entry without its handler, a method name nothing outside the plugin needs."""
    return {
        name: {k: v for k, v in spec.items() if k != "handler"}
        for name, spec in declared.items()
    }


# The class-level declarations get_plugin_info hands on, in order, when the
# class has them: (result key, attribute, how it is shown). EXTENSIONS is not
# among them: its one exit is the served list (core/plugin_extensions.py),
# which holds each entry to the rule and the plugin's namespace. A
# SURFACE_LAYOUT is handed on as the start accepts it, held to the namespace
# only: the IDE draws what it can read of one, and validate.py refuses one it
# cannot.
_DESCRIBED = (
    ("config_schema", "CONFIG_SCHEMA", _as_written),
    ("surface_layout", "SURFACE_LAYOUT", served_surface_layout),
    ("macro_actions", "MACRO_ACTIONS", _without_handlers),
    ("script_api", "SCRIPT_API", _without_handlers),
)


def _described_declarations(plugin_id: str, plugin_class: type) -> dict[str, Any]:
    described = {}
    for key, attr, shown in _DESCRIBED:
        declared = getattr(plugin_class, attr, None)
        if declared:
            described[key] = shown(plugin_id, declared)
    return described


def _listed_missing(plugin_id: str, missing: dict) -> dict[str, Any]:
    """A plugin the project names that is not installed."""
    return {
        "plugin_id": plugin_id,
        "name": plugin_id,
        "status": "missing",
        "installed": False,
        "compatible": True,
        "missing_reason": missing.get("reason", ""),
    }


def _listed_incompatible(plugin_id: str, incompatible: dict) -> dict[str, Any]:
    """A plugin marked incompatible whose class is not registered (one that
    is registered is listed with the installed plugins)."""
    return {
        "plugin_id": plugin_id,
        "name": plugin_id,
        "status": "incompatible",
        "installed": True,
        "compatible": False,
        "supported_platforms": incompatible.get("supported_platforms", []),
    }


def _builder_action(plugin_id: str, plugin_name: str, action_type: str, spec: dict) -> dict[str, Any]:
    entry = {
        "action_type": action_type,
        "plugin_id": plugin_id,
        "plugin_name": plugin_name,
        "label": spec.get("label") or action_type,
        "params": spec.get("params", []),
    }
    for optional in ("description", "icon"):
        if spec.get(optional):
            entry[optional] = spec[optional]
    return entry


def _script_method(plugin_id: str, plugin_name: str, method_name: str, spec: dict) -> dict[str, Any]:
    entry = {
        "plugin_id": plugin_id,
        "plugin_name": plugin_name,
        "method": method_name,
        "sync": bool(spec.get("sync", False)),
    }
    if spec.get("doc"):
        entry["doc"] = spec["doc"]
    return entry


class PluginLoader:
    """
    Manages plugin discovery, validation, lifecycle, and error isolation.

    One PluginLoader instance per Engine. Plugins are loaded from plugin_repo/
    and started based on the project file's plugins configuration.
    """

    def __init__(self, state_store, event_bus, macro_engine, device_manager,
                 cloud_agent_provider=None):
        self._state = state_store
        self._events = event_bus
        self._macros = macro_engine
        self._devices = device_manager
        # A callable rather than the agent itself — the engine builds the agent
        # after the loader exists, and replaces it when cloud config changes.
        self._cloud_agent_provider = cloud_agent_provider
        self._platform_id = get_platform_id()

        # Running plugin instances: plugin_id -> instance
        self._instances: dict[str, Any] = {}
        # Plugin registries: plugin_id -> PluginRegistry
        self._registries: dict[str, PluginRegistry] = {}
        # Plugin APIs: plugin_id -> PluginAPI
        self._apis: dict[str, PluginAPI] = {}
        # Missing plugins: plugin_id -> info dict
        self._missing_plugins: dict[str, dict] = {}
        # Incompatible plugins: plugin_id -> info dict
        self._incompatible_plugins: dict[str, dict] = {}
        # The plugin folder the last scan read, whose outcome records the
        # lists read (core/plugin_outcome.py); None reads the system's.
        self._plugin_repo_dir: Path | None = None
        # Set once the whole process is stopping, so the declared-port file is
        # not rewritten to reflect a running set that is only empty because we
        # are exiting. Never cleared: a loader does not come back.
        self._shutting_down = False
        # What sync_declared_ports last acted on, so it can be called freely.
        # None rather than () so the first call always runs, including the one
        # that finds nothing and writes the empty list that closes stale rules.
        self._synced_ports: tuple | None = None
        # Plugin status: plugin_id -> status string
        self._status: dict[str, str] = {}
        # Error messages: plugin_id -> error string
        self._errors: dict[str, str] = {}
        # The plugins whose stored error is the text of an exception start()
        # raised that was not a PluginRefusal. The card shows it; nothing that
        # goes to the cloud does (see error_for_cloud). Kept by _set_error and
        # _clear_error alongside _errors.
        self._unmarked_errors: set[str] = set()
        # Callback failure counts: plugin_id -> count
        self._callback_failures: dict[str, int] = {}
        # Plugins with an auto-disable in flight (so repeated failures past the
        # threshold don't each spawn a duplicate _auto_disable_plugin task).
        self._auto_disabling: set[str] = set()
        # Strong refs for in-flight auto-disable tasks — asyncio only weakly
        # references tasks, and the _auto_disabling id-set above is intent
        # tracking, not a reference. Self-pruning via done-callback.
        self._auto_disable_tasks: set[asyncio.Task] = set()
        # Per-plugin lifecycle lock so start/stop/auto-disable on the same
        # plugin serialize and can't interleave (a restart can't be killed by a
        # stale queued auto-disable; a config change can't race an enable).
        self._locks: dict[str, asyncio.Lock] = {}
        # Monotonic instance epoch per plugin — incremented on every start so a
        # queued auto-disable can tell whether it targets the instance that
        # actually failed or a freshly-restarted one.
        self._instance_epoch: dict[str, int] = {}
        self._epoch_counter = 0
        # In-flight plugin-log → event tasks (bounded, self-pruning).
        self._log_tasks: set[asyncio.Task] = set()
        # Config save callback
        self._save_config_fn = None
        # What PluginAPI.add_device asks (core/plugin_devices.add, bound to
        # the engine). None in a loader with no engine (tests).
        self._add_device_fn = None
        # What a plugin is handed: its config with the logins saved on this
        # system filled in (core/device_logins.filled_plugin_config). None
        # hands the config as it is (tests, the plugin test harness).
        self._config_filler = None
        # The routers a running plugin registered, mounted through the hooks
        # main.py sets (it owns the app), and the problem record their mount
        # leaves for the plugin's card (core/plugin_routes.py).
        self._routes = PluginRoutes()
        # The sentence for a running plugin whose state callback cannot keep up
        # with the value it watches (core/handler_changes.py).
        self._behind: dict[str, str] = {}
        # The ports each running plugin was given, and the sentence for those
        # it was refused because something here already holds them
        # (core/plugin_ports.py).
        self._ports = PluginPorts()

    def set_device_ports_fn(self, fn) -> None:
        """Set ``fn() -> {(port, protocol): [device names]}``, the ports the
        project's devices send updates to, which a plugin starting is refused
        (core/plugin_ports.py). Unset in a loader with no engine."""
        self._ports.set_device_ports(fn)

    def sync_declared_ports(self) -> None:
        """Write out what the running plugins need open, and act on it.

        Called after any change to the running set. Cheap, idempotent, and
        never fatal: a firewall that could not be updated is a degraded system,
        not a broken one, and a plugin whose port stays shut still runs.

        Does nothing while the process is shutting down. On Linux the server
        cannot open a port itself -- it runs unprivileged, and
        `openavc.system.firewall.sync` returns without acting off Windows -- so
        the only thing that opens one is the root helper `ExecStartPre` runs
        BEFORE the server starts, reading the file this writes. That makes the
        file a message to the next boot, and stopping every plugin because the
        process is exiting says nothing about what the next boot needs. Left
        unguarded, every clean shutdown wrote an empty list and the port was
        never open on Linux on any boot.
        """
        if self._shutting_down:
            return

        from openavc.core.plugin_ports import write
        from openavc.system_config import get_data_dir

        try:
            entries = self._ports.entries()
            # Cheap when nothing moved, which is what lets this be called from
            # every lifecycle path without anyone having to reason about how
            # often it fires. Shelling out to a firewall per plugin at boot
            # would otherwise be the cost of that convenience.
            fingerprint = tuple((e["port"], e["protocol"]) for e in entries)
            if fingerprint == self._synced_ports:
                return
            self._synced_ports = fingerprint
            write(get_data_dir(), entries)
            from openavc.system import firewall

            firewall.sync(entries)
        except Exception:
            log.exception("Could not sync plugin-declared firewall ports")

    def set_save_config_fn(self, fn):
        """Set the callback for saving plugin config to the project file."""
        self._save_config_fn = fn

    def set_add_device_fn(self, fn):
        """Set the callback that adds a plugin's own device to the project."""
        self._add_device_fn = fn

    def set_config_filler(self, fn):
        """Set ``fn(plugin_id, config) -> config``, which turns a config as the
        project holds it (a login saved on this system as the marker) into
        the one the plugin is handed. Every config enters a plugin through
        ``_start_plugin_locked`` or ``apply_config``, which both ask it, so no
        caller can hand a plugin the marker."""
        self._config_filler = fn

    def filled_config(self, plugin_id: str, config: dict | None) -> dict:
        """``config`` as ``plugin_id`` would be handed it: each setting its
        installed version declares and the config holds no value for given
        its default (``plugin_config.with_plugin_defaults``, the same filled
        config the settings form draws), then the saved logins filled in.
        Nothing is written: the defaults reach the project at its next save."""
        config = config or {}
        try:
            config = with_plugin_defaults(plugin_id, config)
        except Exception:  # reading a declaration can run the plugin's own code
            # As it is: the start's judgement refuses the plugin, with the reason
            # on its card (plugin_manifest.start_refusal).
            pass
        if self._config_filler is None:
            return config
        try:
            return self._config_filler(plugin_id, config)
        except Exception:  # a plugin starts without its logins rather than not at all
            log.exception(f"Could not fill in the saved logins for plugin '{plugin_id}'")
            return config

    def config_differs(self, plugin_id: str, config: dict | None) -> bool:
        """Whether ``config`` (as the project holds it) would hand the running
        plugin anything other than what it runs with: the comparison a
        reconcile makes, filled against filled, so a marker standing for the
        login the plugin already has is no change."""
        return self.filled_config(plugin_id, config) != self.get_running_config(plugin_id)

    def set_router_hooks(self, mount_fn, unmount_fn, mount_guest_fn=None, unmount_guest_fn=None):
        """Set callbacks that mount/unmount a plugin's registered HTTP routers.

        mount_fn(plugin_id, router, panel_paths, media_paths) is called after a
        plugin that called api.register_router() starts (panel_paths is the
        plugin's panel-reachable pattern list or None, media_paths the routes
        it declared as media streams); unmount_fn(plugin_id) is called on stop.
        mount_guest_fn(plugin_id, router, alias)/unmount_guest_fn(plugin_id)
        are the same pair for the open guest router (api.register_guest_router);
        alias is the plugin's validated PLUGIN_INFO guest_alias or None, and
        mount_guest_fn answers None or the sentence saying why the alias was
        not set up, which the plugin's problem record keeps
        (core/plugin_routes.py). Wired by main.py because the FastAPI app
        lives there, not in the loader.
        """
        self._routes.set_hooks(mount_fn, unmount_fn, mount_guest_fn, unmount_guest_fn)

    # ──── Discovery ────

    def scan_plugins(self, plugin_repo_dir: Path | None = None) -> dict[str, type]:
        """
        Scan plugin_repo/ for plugin packages and register their classes,
        each folder's load recorded (core/plugin_outcome.py ``load_scanned``:
        why a folder gave no class, or no record once it did). A folder whose
        install is under way is left to its install. Every other declaration
        is judged when the plugin starts, where the refusal shows on its card.

        Returns dict of plugin_id -> plugin_class for all discovered plugins.
        """
        if plugin_repo_dir is None:
            from openavc.system_config import PLUGIN_REPO_DIR
            plugin_repo_dir = PLUGIN_REPO_DIR

        if not plugin_repo_dir.is_dir():
            log.debug(f"Plugin repo directory not found: {plugin_repo_dir}")
            return {}

        from openavc.core.plugin_installer import under_way

        self._plugin_repo_dir = plugin_repo_dir
        make_deps_loadable(plugin_repo_dir / ".deps")
        discovered = {}
        for entry in plugin_folders(plugin_repo_dir):
            if under_way(entry.name):
                continue
            try:
                plugin_class = plugin_outcome.load_scanned(entry)
                if plugin_class is not None:
                    register_plugin_class(plugin_class)
                    discovered[plugin_class.PLUGIN_INFO["id"]] = plugin_class
            except Exception:  # Catch-all: loading arbitrary plugin code can raise anything
                log.exception(f"Failed to load plugin from {entry.name}")

        log.info(f"Discovered {len(discovered)} plugins from {plugin_repo_dir}")
        return discovered

    # ──── Validation ────

    def validate_manifest(self, plugin_class: type) -> tuple[bool, str]:
        """Check a plugin's manifest and declarations on this platform
        (core/plugin_manifest.py). Returns (valid, error_message)."""
        return plugin_manifest.validate_manifest(plugin_class, self._platform_id)

    def is_platform_compatible(self, plugin_class: type) -> bool:
        """Check if a plugin is compatible with the current platform."""
        return platform_supported(getattr(plugin_class, "PLUGIN_INFO", {}), self._platform_id)

    # ──── Lifecycle ────

    async def start_plugins(self, plugins_config: dict[str, Any]) -> dict[str, bool]:
        """Take each of the project's plugin entries in ``plugins_config``, at
        a start and when a project change adds one or turns it on: THE rule
        for what the plugin then is. Missing when it is not installed and
        incompatible when it is not for this machine, whether or not the entry
        turns it on; otherwise started when it does. Returns each plugin it
        tried to start, by whether that start succeeded."""
        tried: dict[str, bool] = {}
        for plugin_id, plugin_entry in plugins_config.items():
            # Handle both PluginConfig objects and raw dicts
            if hasattr(plugin_entry, "enabled"):
                enabled = plugin_entry.enabled
                config = plugin_entry.config if hasattr(plugin_entry, "config") else {}
            else:
                enabled = plugin_entry.get("enabled", False)
                config = plugin_entry.get("config", {})

            plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)

            if plugin_class is None:
                await self._mark_not_registered(plugin_id, config)
                continue

            if not self.is_platform_compatible(plugin_class):
                self._mark_incompatible(plugin_id, plugin_class)
                continue

            if enabled:
                tried[plugin_id] = await self.start_plugin(plugin_id, config)

        # The running set is final for this sweep. Guarded, so the per-plugin
        # calls below have already collapsed into at most one firewall change.
        self.sync_declared_ports()
        return tried

    async def _mark_not_registered(self, plugin_id: str, config: dict) -> None:
        """A project's plugin with no class: installed but its code did not
        load (its folder's outcome record), or else missing."""
        if plugin_outcome.entry_for(plugin_id, self._plugin_repo_dir, for_cloud=True) is not None:
            self._clear_missing_state(plugin_id)
            self._status[plugin_id] = plugin_outcome.LOAD_FAILED
            log.warning(f"Plugin '{plugin_id}' is installed but its code did not load")
            return
        self._missing_plugins[plugin_id] = {
            "plugin_id": plugin_id,
            "config": config,
            "reason": f"Plugin '{plugin_id}' is not installed",
        }
        self._status[plugin_id] = "missing"
        self._state.set(f"{plugin_namespace(plugin_id)}missing", True, source="system")
        self._state.set(
            f"{plugin_namespace(plugin_id)}missing_reason",
            f"Plugin '{plugin_id}' is not installed",
            source="system",
        )
        await self._events.emit("plugin.missing", {"plugin_id": plugin_id})
        log.warning(f"Plugin '{plugin_id}' is not installed — marked as missing")

    def _get_lock(self, plugin_id: str) -> asyncio.Lock:
        """Return the per-plugin lifecycle lock, creating it on first use. Kept
        once made: a second one would let a start run beside whoever waits."""
        lock = self._locks.get(plugin_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[plugin_id] = lock
        return lock

    def _set_error(self, plugin_id: str, text: str, *, unmarked: bool = False) -> None:
        """Store the error the card shows, kept as the Programmer may carry it
        (its secrets are forgotten when they go, and the card is read again
        later). ``unmarked`` when it is the plugin's own exception text, which
        the cloud is never told."""
        self._errors[plugin_id] = text_as(Exit.PROGRAMMER, text)
        if unmarked:
            self._unmarked_errors.add(plugin_id)
        else:
            self._unmarked_errors.discard(plugin_id)

    def _clear_error(self, plugin_id: str) -> None:
        self._errors.pop(plugin_id, None)
        self._unmarked_errors.discard(plugin_id)

    def _mark_incompatible(self, plugin_id: str, plugin_class: type) -> None:
        """Record a plugin as platform-incompatible (distinct from 'error')."""
        info = getattr(plugin_class, "PLUGIN_INFO", {})
        self._incompatible_plugins[plugin_id] = {
            "plugin_id": plugin_id,
            "current_platform": self._platform_id,
            "supported_platforms": info.get("platforms", []),
        }
        self._status[plugin_id] = "incompatible"
        self._clear_error(plugin_id)
        self._state.set(f"{plugin_namespace(plugin_id)}incompatible", True, source="system")
        log.warning(
            f"Plugin '{plugin_id}' is not compatible with {self._platform_id}"
        )

    def _clear_missing_state(self, plugin_id: str) -> None:
        """Drop missing-plugin tracking and its broadcast state keys."""
        self._missing_plugins.pop(plugin_id, None)
        self._state.delete(f"{plugin_namespace(plugin_id)}missing")
        self._state.delete(f"{plugin_namespace(plugin_id)}missing_reason")

    def _clear_plugin_flags(self, plugin_id: str) -> None:
        """Drop incompatible/auto-disabled tracking and their state keys."""
        self._incompatible_plugins.pop(plugin_id, None)
        self._state.delete(f"{plugin_namespace(plugin_id)}incompatible")
        self._state.delete(f"{plugin_namespace(plugin_id)}auto_disabled")

    async def start_plugin(self, plugin_id: str, config: dict | None = None) -> bool:
        """Start a single plugin. Returns True on success.

        Serialized per-plugin so a concurrent enable / config-update /
        auto-disable on the same plugin can't interleave.
        """
        async with self._get_lock(plugin_id):
            return await self._start_plugin_locked(plugin_id, config)

    async def _start_plugin_locked(
        self, plugin_id: str, config: dict | None = None
    ) -> bool:
        if config is not None:
            config = self.filled_config(plugin_id, config)
        if plugin_id in self._instances:
            # Already running. Don't silently drop a differing config — restart
            # to apply it (config-update relies on the new config taking
            # effect); an identical or empty config is a genuine no-op.
            if config is None or config == self.get_running_config(plugin_id):
                return True
            log.info(
                f"Plugin '{plugin_id}' already running with a different config "
                f"— restarting to apply it"
            )
            await self._stop_plugin_locked(plugin_id, SETTINGS)

        plugin_class = self._startable_class(plugin_id)
        if plugin_class is None:
            return False
        info = plugin_class.PLUGIN_INFO
        if config is None:
            config = self.filled_config(plugin_id, None)
        registry = PluginRegistry(plugin_id, guest_alias=info.get("guest_alias"))
        api = self._new_api(plugin_id, info, config, registry)

        # `instance` is bound before the try so the failure path can tell "the
        # constructor never ran" from "start() did and left things open": only
        # the second has anything to tear down.
        instance = None
        try:
            instance = plugin_class()
            await asyncio.wait_for(instance.start(api), timeout=PLUGIN_START_TIMEOUT)
            self._register_macro_actions(plugin_id, instance)
            self._register_script_api(plugin_id, instance)
            self._instances[plugin_id] = instance
            self._registries[plugin_id] = registry
            self._apis[plugin_id] = api
            self._mark_running(plugin_id)
            self._routes.mount(plugin_id, registry, info.get("guest_alias"))
            self._ports.judge(plugin_id, plugin_class)
            await self._events.emit("plugin.started", {"plugin_id": plugin_id})
            log.info(f"Plugin '{plugin_id}' started (v{info.get('version', '?')})")
            # A plugin that bundles a sidecar may need a port open in the host
            # firewall. Guarded, so this is free unless the set actually moved.
            self.sync_declared_ports()
            return True
        except (Exception, asyncio.CancelledError) as e:  # start() runs arbitrary code
            await self._record_start_failure(plugin_id, e, _Run(instance, registry, api))
            return False

    def _startable_class(self, plugin_id: str) -> type | None:
        """The registered class, once it has passed the platform and manifest
        checks; None, with the reason recorded, when it may not start."""
        plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
        if plugin_class is None:
            log.error(f"Plugin '{plugin_id}' class not found in registry")
            return None
        # Platform first, so an incompatible plugin shows as 'incompatible'
        # (its own banner) and not as a generic 'error'.
        if not self.is_platform_compatible(plugin_class):
            self._mark_incompatible(plugin_id, plugin_class)
            return None
        refusal = plugin_manifest.start_refusal(plugin_class, self._platform_id)
        if refusal is not None:
            text, unmarked = refusal
            log.error(f"Plugin '{plugin_id}' was not started. {text}")
            self._status[plugin_id] = "error"
            self._set_error(plugin_id, text, unmarked=unmarked)
            return None
        return plugin_class

    def _new_api(
        self, plugin_id: str, info: dict, config: dict, registry: PluginRegistry
    ) -> PluginAPI:
        """The API a new instance is handed. Its callback failures count against
        a new instance epoch, so a queued auto-disable from an earlier instance
        can tell it no longer applies."""
        self._epoch_counter += 1
        epoch = self._epoch_counter
        self._instance_epoch[plugin_id] = epoch
        self._auto_disabling.discard(plugin_id)
        return PluginAPI(
            plugin_id=plugin_id,
            capabilities=info.get("capabilities", []),
            config=config,
            registry=registry,
            state_store=self._state,
            event_bus=self._events,
            macro_engine=self._macros,
            device_manager=self._devices,
            platform_id=self._platform_id,
            save_config_fn=self._save_config_fn,
            add_device_fn=self._add_device_fn,
            log_fn=self._plugin_log,
            failure_reporter=functools.partial(self._count_callback_failure, plugin_id, epoch),
            # A later instance of the plugin started: a save this one made
            # that has not reached the file yet is not written.
            superseded=lambda: self._instance_epoch.get(plugin_id, epoch) != epoch,
            success_reporter=functools.partial(self._reset_callback_failures, plugin_id),
            behind_reporter=functools.partial(self._behind.__setitem__, plugin_id),
            cloud_agent_provider=self._cloud_agent_provider,
        )

    def _count_callback_failure(self, plugin_id: str, epoch: int) -> None:
        """One more consecutive callback failure; at MAX_CALLBACK_FAILURES the
        instance of ``epoch`` is auto-disabled, once per failure streak."""
        if plugin_id in self._auto_disabling:
            return
        count = self._callback_failures.get(plugin_id, 0) + 1
        self._callback_failures[plugin_id] = count
        if count < MAX_CALLBACK_FAILURES:
            return
        log.error(
            f"Plugin '{plugin_id}' hit {count} consecutive callback failures "
            f"— auto-disabling"
        )
        self._auto_disabling.add(plugin_id)
        task = asyncio.create_task(self._auto_disable_plugin(plugin_id, epoch))
        self._auto_disable_tasks.add(task)
        task.add_done_callback(self._auto_disable_tasks.discard)
        task.add_done_callback(_log_task_exception)

    def _reset_callback_failures(self, plugin_id: str) -> None:
        """A callback that worked ends the streak, so transient errors don't add up."""
        self._callback_failures.pop(plugin_id, None)

    def _mark_running(self, plugin_id: str) -> None:
        """A started plugin: running, with no error, failure streak or flag
        (missing, incompatible, auto-disabled) left from an earlier run."""
        self._status[plugin_id] = "running"
        self._clear_error(plugin_id)
        self._callback_failures.pop(plugin_id, None)
        self._clear_missing_state(plugin_id)
        self._clear_plugin_flags(plugin_id)

    async def _record_start_failure(self, plugin_id: str, error: BaseException, run: _Run) -> None:
        """A start() that raised or timed out: the error the card shows, then
        the teardown. A child process, a socket, a serial port or a hardware
        handle start() opened is the plugin's to close, and its own teardown
        is what was interrupted; without its stop() the handle stays open
        with nothing referencing it until the server restarts. A stop() that
        trips over an attribute start() never assigned is an ordinary outcome
        here.

        A start cancelled part way (the server stopping, or the request that
        enabled the plugin ended) is taken back the same way and raised on."""
        if isinstance(error, asyncio.CancelledError):
            for running in (self._instances, self._registries, self._apis):
                running.pop(plugin_id, None)
            self._status[plugin_id] = "stopped"
            await self._teardown(plugin_id, START_FAILED, run)
            raise error
        msg = _start_failure_text(plugin_id, error)
        self._status[plugin_id] = "error"
        self._set_error(
            plugin_id, msg,
            unmarked=not isinstance(error, (asyncio.TimeoutError, PluginRefusal)),
        )
        await self._teardown(plugin_id, START_FAILED, run)
        await self._events.emit(
            "plugin.error", {"plugin_id": plugin_id, "error": msg}
        )

    async def _teardown(self, plugin_id: str, reason: str, run: _Run) -> None:
        """THE list of what is taken back when a plugin ends, in this order,
        whatever ended it (``reason``, core/plugin_stop.py): its dispatch
        first, so no macro or script in flight reaches a plugin that is
        half-way down; then the plugin's own stop(); then everything it
        registered, the tasks its API made, and any task still running under
        its name. Its ports are given back and its routes come down last; a
        plugin whose own start failed never had any routes mounted."""
        # A queued auto-disable for this run finds no epoch and does nothing.
        self._instance_epoch.pop(plugin_id, None)
        self._unregister_dispatch(plugin_id)
        if run.instance is not None:
            await bounded_stop(plugin_id, run.instance, reason, PLUGIN_STOP_TIMEOUT)
        if run.registry is not None:
            await run.registry.cleanup(self._state, self._events)
        if run.api is not None:
            run.api._cancel_all_tasks()
        reap_named_tasks(plugin_id)
        self._behind.pop(plugin_id, None)
        self._ports.release(plugin_id)
        if reason != START_FAILED:
            self._routes.unmount(plugin_id)

    async def stop_plugin(self, plugin_id: str, reason: str) -> bool:
        """End a plugin for ``reason`` (core/plugin_stop.py): THE door every
        end outside this module comes through. A running plugin is stopped
        and everything it registered taken back; one that is not running has
        nothing to stop. Then what the reason adds: a plugin that is leaving
        the project or the system is forgotten (``remove_plugin_tracking``),
        and so is what was kept about the version an update replaces. Returns
        whether it was running."""
        async with self._get_lock(plugin_id):
            was_running = plugin_id in self._instances
            if was_running:
                await self._stop_plugin_locked(plugin_id, reason)
        if reason in (NOT_IN_PROJECT, REMOVED):
            self.remove_plugin_tracking(plugin_id)
        elif reason == UPDATE and self._status.get(plugin_id) != "missing":
            # The version it replaces, loaded or not; a plugin not installed has none.
            self._forget_run(plugin_id)
        return was_running

    async def switched_off_while_stopped(self, plugin_id: str, config: dict | None) -> None:
        """A plugin that is not running had its project entry switched off:
        its class is told, through the optional hook core/plugin_stop.py
        names, handed the entry's config as a start would hand it. Bounded
        and isolated like every call into a plugin, and under the plugin's
        lock, so it never runs beside a start. A running plugin is told by
        its stop() instead, and is not told twice."""
        async with self._get_lock(plugin_id):
            if plugin_id not in self._instances:
                await bounded_tell_switched_off(
                    plugin_id, _PLUGIN_CLASS_REGISTRY.get(plugin_id),
                    self.filled_config(plugin_id, config), PLUGIN_STOP_TIMEOUT,
                )

    async def _stop_plugin_locked(self, plugin_id: str, reason: str) -> None:
        run = _Run(
            self._instances.pop(plugin_id, None),
            self._registries.pop(plugin_id, None),
            self._apis.pop(plugin_id, None),
        )
        await self._teardown(plugin_id, reason, run)
        self._mark_stopped(plugin_id)
        await self._events.emit("plugin.stopped", {"plugin_id": plugin_id})
        log.info(f"Plugin '{plugin_id}' stopped")
        # Close a rule nobody asks for any more. This is the half that makes
        # the declaration honest: a port that opened on install and stayed open
        # after uninstall would be worse than never opening it.
        self.sync_declared_ports()

    def _mark_stopped(self, plugin_id: str) -> None:
        self._status[plugin_id] = "stopped"
        self._clear_error(plugin_id)
        self._callback_failures.pop(plugin_id, None)
        self._auto_disabling.discard(plugin_id)
        # A normal stop clears the auto-disabled flag; auto-disable re-sets it
        # right after its own stop call, so the True it wants still survives.
        self._state.delete(f"{plugin_namespace(plugin_id)}auto_disabled")

    def _unregister_dispatch(self, plugin_id: str) -> None:
        """Take a plugin's macro actions and script API methods back."""
        self._macros.unregister_plugin_actions(plugin_id)
        self._unregister_script_api(plugin_id)

    async def stop_all(self) -> None:
        """Stop all running plugins, because the process is going away.

        Deliberately leaves the declared-port file alone -- see
        `sync_declared_ports`. Disabling a plugin and exiting the server both
        empty the running set, and only the first of them means the port
        should close.
        """
        self._shutting_down = True
        plugin_ids = list(self._instances.keys())
        for plugin_id in plugin_ids:
            await self.stop_plugin(plugin_id, SERVER_STOPPING)
        # Cancel any in-flight plugin-log → event tasks.
        for task in list(self._log_tasks):
            task.cancel()
        self._log_tasks.clear()

    # ──── Activate After Install ────

    async def activate_plugin(self, plugin_id: str, config: dict | None = None) -> dict:
        """Activate a previously-missing plugin after install."""
        plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
        if plugin_class is None:
            return {"activated": False, "reason": "Plugin still not found in registry"}

        # Clear missing state
        self._clear_missing_state(plugin_id)

        if config is None:
            config = {}

        success = await self.start_plugin(plugin_id, config)
        return {"activated": success}

    # ──── Health Checks ────

    async def get_health(self, plugin_id: str) -> dict:
        """Get a plugin's health check result."""
        instance = self._instances.get(plugin_id)
        if instance is None:
            status = self._status.get(plugin_id, "unknown")
            return {
                "status": status,
                "message": self._errors.get(plugin_id, f"Plugin is {status}"),
            }

        if hasattr(instance, "health_check"):
            try:
                return await asyncio.wait_for(
                    instance.health_check(), timeout=PLUGIN_HEALTH_TIMEOUT
                )
            except asyncio.TimeoutError:
                return {
                    "status": "error",
                    "message": f"Health check timed out after {PLUGIN_HEALTH_TIMEOUT}s",
                }
            except Exception as e:  # Catch-all: plugin health_check() runs arbitrary code
                return {"status": "error", "message": f"Health check failed: {e}"}

        return {"status": "ok", "message": "Running (no health check implemented)"}

    def is_running(self, plugin_id: str) -> bool:
        """Check if a plugin is currently running."""
        return plugin_id in self._instances

    async def apply_config(self, plugin_id: str, new_config: dict) -> bool:
        """Hot-apply new config to a running plugin, if it opts in.

        A plugin opts in by defining ``async def on_config_changed(self,
        new_config) -> bool``. The loader swaps the live ``api.config``
        first, then awaits the hook; a ``True`` return means the plugin
        handled the change and no restart is needed. ``False`` or any
        exception falls back to the normal stop/start restart (the caller's
        job — see ``restart_or_apply``), which is also the safety net for a
        buggy hook.
        """
        instance = self._instances.get(plugin_id)
        api = self._apis.get(plugin_id)
        hook = getattr(instance, "on_config_changed", None) if instance else None
        if instance is None or api is None or not callable(hook):
            return False
        new_config = self.filled_config(plugin_id, new_config)
        try:
            api._update_config(new_config)
            handled = await asyncio.wait_for(
                hook(dict(new_config)), timeout=PLUGIN_APPLY_TIMEOUT
            )
        except asyncio.TimeoutError:
            log.warning(
                f"Plugin '{plugin_id}' on_config_changed timed out after "
                f"{PLUGIN_APPLY_TIMEOUT}s; falling back to restart"
            )
            return False
        except Exception as e:  # Catch-all: hook runs arbitrary plugin code
            log.warning(
                f"Plugin '{plugin_id}' on_config_changed failed ({e}); "
                f"falling back to restart"
            )
            return False
        if handled is True:
            log.info(f"Plugin '{plugin_id}' hot-applied a config change")
            return True
        return False

    async def restart_or_apply(self, plugin_id: str, new_config: dict) -> str:
        """Apply new config to a running plugin: hot when the plugin opts in
        via ``on_config_changed``, otherwise stop/start. A project change's
        reconcile (``core/project_reconcile.py``) is its one caller, so every
        config write (the settings form, the AI's plugin tool, a whole-project
        save, a cloud push) reaches the plugin inside the change that saves
        it, and its outcome is that change's answer for the plugin.

        Holds the per-plugin lock across the whole check → hot-apply →
        stop → start sequence, so a start, a stop or an auto-disable of the
        same plugin made outside a project change (an update, too many
        failed callbacks) cannot land in the not-running window mid-restart.

        Returns the outcome: "hot_applied", "restarted", "not_running"
        (nothing to do), or "start_failed" — the restart's start step
        failed and the plugin is left stopped; callers must surface that
        instead of reporting a clean update."""
        async with self._get_lock(plugin_id):
            if not self.is_running(plugin_id):
                return "not_running"
            if await self.apply_config(plugin_id, new_config):
                return "hot_applied"
            await self._stop_plugin_locked(plugin_id, SETTINGS)
            if await self._start_plugin_locked(plugin_id, new_config):
                return "restarted"
            return "start_failed"

    def get_known_plugin_ids(self) -> set[str]:
        """Return IDs of all plugins that have been loaded, are missing, or have a status."""
        ids: set[str] = set()
        ids.update(self._instances.keys())
        ids.update(pid for pid, s in self._status.items()
                   if s in ("stopped", "missing", "incompatible", "error", plugin_outcome.LOAD_FAILED))
        return ids

    def remove_plugin_tracking(self, plugin_id: str) -> None:
        """Remove all internal tracking for a plugin and its broadcast state.

        What an end adds when the plugin leaves the project or is uninstalled
        (``stop_plugin``). Drops the in-memory trackers and deletes the
        ``plugin.<id>.*`` status keys so a stale incompatible/auto-disabled/
        missing flag isn't broadcast to every connecting panel forever.
        """
        self._forget_run(plugin_id)
        self._clear_missing_state(plugin_id)

    def _forget_run(self, plugin_id: str) -> None:
        """Forget what was kept about a plugin's last run: its status and
        error, its failure streak, and the incompatible and auto-disabled
        flags. All of it is about the version that ran, so an update forgets
        it too, and the next version is listed with none of it."""
        self._status.pop(plugin_id, None)
        self._clear_error(plugin_id)
        self._callback_failures.pop(plugin_id, None)
        self._auto_disabling.discard(plugin_id)
        self._instance_epoch.pop(plugin_id, None)
        self._clear_plugin_flags(plugin_id)

    def get_running_config(self, plugin_id: str) -> dict[str, Any]:
        """Return the config dict of a running plugin, or empty dict if not
        running: the platform's view (``core/plugin_own_save.py``)."""
        api = self._apis.get(plugin_id)
        return api._config if api else {}

    # ──── Info & Status ────

    def error_for_cloud(self, plugin_id: str) -> str | None:
        """The plugin's stored error when it may go to the cloud, else None.

        What the AI assistant answers is kept in the cloud chat history, so it
        carries a plugin's error only when someone wrote it for a reader: the
        platform's own sentences (a manifest problem, a start that timed out,
        an auto-disable) and a :class:`PluginRefusal` the plugin raised. None
        when there is no error, or when it is the text of anything else
        start() raised; the card still shows that, and the Log has it.
        """
        if plugin_id in self._unmarked_errors:
            return None
        return self._errors.get(plugin_id) or None

    def couldnt_start_sentence(self, plugin_id: str) -> str:
        """What the cloud is told about a start whose error it may not hear."""
        plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
        info = getattr(plugin_class, "PLUGIN_INFO", None) or {}
        name = info.get("name") or plugin_id
        return f"{name} couldn't start. The Programmer's Log has the details."

    def why_not_running(self, plugin_id: str, *, for_cloud: bool = True) -> tuple[str, str] | None:
        """Why a plugin the project turns on is not running: its status
        (``missing``, ``load_failed``, ``incompatible`` or ``error``) and a
        sentence any reader
        may be told, the cloud included (``error_for_cloud``); with
        ``for_cloud`` false, the error as the Programmer's card shows it.
        None while it runs."""
        if self.is_running(plugin_id):
            return None
        status = self._status.get(plugin_id)
        if status in ("missing", plugin_outcome.LOAD_FAILED):
            failed = plugin_outcome.entry_for(plugin_id, self._plugin_repo_dir, for_cloud=for_cloud)
            if failed is not None:
                return plugin_outcome.LOAD_FAILED, failed["error"]
        if status == "missing":
            return status, self._missing_plugins.get(plugin_id, {}).get("reason", "")
        if status == "incompatible":
            return status, f"Plugin '{plugin_id}' is not compatible with {self._platform_id}"
        return "error", self._listed_error(plugin_id, for_cloud) or self.couldnt_start_sentence(plugin_id)

    def list_plugins(self, *, for_cloud: bool = False) -> list[dict[str, Any]]:
        """List all known plugins with status information.

        ``for_cloud`` words each error as :meth:`error_for_cloud` allows, for
        the AI assistant's answers; the Programmer's list shows them as stored.
        Installed plugins first, then the project's missing ones, then any
        marked incompatible that never registered, then those installed whose
        code did not load (core/plugin_outcome.py): installed, so never
        missing, even when the project named the plugin before it arrived.
        """
        plugins = [
            self._listed(plugin_id, plugin_class, for_cloud)
            for plugin_id, plugin_class in _PLUGIN_CLASS_REGISTRY.items()
        ]
        seen = set(_PLUGIN_CLASS_REGISTRY)
        not_loaded = [
            entry for entry in plugin_outcome.entries(self._plugin_repo_dir, for_cloud=for_cloud)
            if entry["plugin_id"] not in seen
        ]
        seen.update(entry["plugin_id"] for entry in not_loaded)
        unregistered = (
            (self._missing_plugins, _listed_missing),
            (self._incompatible_plugins, _listed_incompatible),
        )
        for tracker, entry_for in unregistered:
            for plugin_id, tracked in tracker.items():
                if plugin_id not in seen:
                    seen.add(plugin_id)
                    plugins.append(entry_for(plugin_id, tracked))
        return plugins + not_loaded

    def _listed(self, plugin_id: str, plugin_class: type, for_cloud: bool) -> dict[str, Any]:
        info = plugin_class.PLUGIN_INFO
        status = self._status.get(plugin_id, "stopped")
        entry = {
            "plugin_id": plugin_id,
            "name": info.get("name", plugin_id),
            "version": info.get("version", ""),
            "author": info.get("author", ""),
            "description": info.get("description", ""),
            "category": info.get("category", ""),
            "status": status,
            "platforms": info.get("platforms", ["all"]),
            "capabilities": info.get("capabilities", []),
            "sandbox_permissions": sandbox_permissions(plugin_id, plugin_class),
            "guest_alias": info.get("guest_alias", ""),
            "installed": True,
            "compatible": self.is_platform_compatible(plugin_class),
        }
        if status == "error":
            entry["error"] = self._listed_error(plugin_id, for_cloud)
        self._add_problems(plugin_id, entry)
        if is_part_of_system(plugin_id):
            entry["part_of_system"] = True
        return entry

    def _add_problems(self, plugin_id: str, entry: dict[str, Any]) -> None:
        """The plugin's problems on a listing, as ``problems``: what its
        routes' mount left (core/plugin_routes.py), a port it was refused
        (core/plugin_ports.py), then a state callback that cannot keep up;
        and what its install left unmet, as ``needs_attention``
        (core/plugin_outcome.py)."""
        self._routes.add_problems(plugin_id, entry)
        self._ports.add_problems(plugin_id, entry)
        if plugin_id in self._behind:
            entry.setdefault("problems", {})["state_callbacks"] = self._behind[plugin_id]
        entry.update(plugin_outcome.attention_for(plugin_id, self._plugin_repo_dir))

    def _listed_error(self, plugin_id: str, for_cloud: bool) -> str:
        if for_cloud:
            return self.error_for_cloud(plugin_id) or self.couldnt_start_sentence(plugin_id)
        return self._errors.get(plugin_id, "")

    def get_plugin_info(self, plugin_id: str) -> dict[str, Any] | None:
        """Get detailed info for a specific plugin."""
        plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
        if plugin_class is None:
            failed = plugin_outcome.entry_for(plugin_id, self._plugin_repo_dir, for_cloud=False)
            missing = self._missing_plugins.get(plugin_id)
            if failed is not None or not missing:
                return failed
            return {"plugin_id": plugin_id, "status": "missing", "installed": False, **missing}

        info = plugin_class.PLUGIN_INFO
        status = self._status.get(plugin_id, "stopped")
        result = {
            "plugin_id": plugin_id,
            "name": info.get("name", plugin_id),
            "version": info.get("version", ""),
            "author": info.get("author", ""),
            "description": info.get("description", ""),
            "usage": info.get("usage", ""),
            "category": info.get("category", ""),
            "license": info.get("license", ""),
            "status": status,
            "platforms": info.get("platforms", ["all"]),
            "capabilities": info.get("capabilities", []),
            "sandbox_permissions": sandbox_permissions(plugin_id, plugin_class),
            "guest_alias": info.get("guest_alias", ""),
            "dependencies": info.get("dependencies", []),
            "installed": True,
            "compatible": self.is_platform_compatible(plugin_class),
            "has_config_schema": hasattr(plugin_class, "CONFIG_SCHEMA"),
            "has_surface_layout": hasattr(plugin_class, "SURFACE_LAYOUT"),
            "has_extensions": hasattr(plugin_class, "EXTENSIONS"),
            "has_macro_actions": bool(getattr(plugin_class, "MACRO_ACTIONS", None)),
            "has_script_api": bool(getattr(plugin_class, "SCRIPT_API", None)),
        }
        if status == "error":
            result["error"] = self._errors.get(plugin_id, "")
        self._add_problems(plugin_id, result)
        if is_part_of_system(plugin_id):
            result["part_of_system"] = True
        result.update(_described_declarations(plugin_id, plugin_class))
        return result

    def get_plugin_status(self, plugin_id: str) -> str:
        """Get the current status of a plugin."""
        return self._status.get(plugin_id, "unknown")

    def get_all_macro_actions(self) -> list[dict[str, Any]]:
        """Get all macro actions from running plugins.

        Returns a flat list, each entry shaped for the macro builder:
        ``{action_type, plugin_id, plugin_name, label, description?, icon?, params}``
        """
        return [
            _builder_action(plugin_id, plugin_name, action_type, spec)
            for plugin_id, plugin_name, actions in self._running_declarations("MACRO_ACTIONS")
            for action_type, spec in actions.items()
        ]

    def get_all_script_api(self) -> list[dict[str, Any]]:
        """Get all script API methods from running plugins.

        Returns a flat list, each entry shaped for the script editor
        autocomplete and hover docs:
        ``{plugin_id, plugin_name, method, doc?, sync}``
        """
        return [
            _script_method(plugin_id, plugin_name, method_name, spec)
            for plugin_id, plugin_name, methods in self._running_declarations("SCRIPT_API")
            for method_name, spec in methods.items()
        ]

    def _running_declarations(self, attr: str):
        """(plugin_id, plugin_name, declaration) for each running plugin whose
        class declares ``attr`` non-empty, in running order."""
        for plugin_id, instance in self._instances.items():
            plugin_class = type(instance)
            declared = getattr(plugin_class, attr, None)
            if declared:
                yield plugin_id, plugin_class.PLUGIN_INFO.get("name", plugin_id), declared

    def get_all_extensions(self) -> dict[str, Any]:
        """Every running plugin's extensions by type, as the panel and the IDE
        receive them (core/plugin_extensions.py)."""
        return collect_extensions(self._instances)

    # ──── Validation Endpoint Support ────

    def validate_plugins(self, plugins_config: dict[str, Any]) -> dict[str, Any]:
        """
        Validate all plugins referenced in the project.

        Returns dict with available, missing, and platform_warnings lists.
        """
        available = []
        missing = []
        platform_warnings = []

        for plugin_id in plugins_config:
            plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)

            if plugin_class is None:
                missing.append({
                    "plugin_id": plugin_id,
                    "affected_config": True,
                })
                continue

            info = plugin_class.PLUGIN_INFO

            if not self.is_platform_compatible(plugin_class):
                platform_warnings.append({
                    "plugin_id": plugin_id,
                    "current_platform": self._platform_id,
                    "supported_platforms": info.get("platforms", []),
                    "message": (
                        f"Plugin '{info.get('name', plugin_id)}' is not "
                        f"compatible with {self._platform_id}"
                    ),
                })
                continue

            available.append({
                "plugin_id": plugin_id,
                "plugin_name": info.get("name", ""),
                "version": info.get("version", ""),
                "status": self._status.get(plugin_id, "stopped"),
            })

        return {
            "available": available,
            "missing": missing,
            "platform_warnings": platform_warnings,
        }

    # ──── Auto-Disable ────

    async def _auto_disable_plugin(self, plugin_id: str, epoch: int) -> None:
        """Stop a plugin that has exceeded MAX_CALLBACK_FAILURES.

        Held under the per-plugin lock and gated on the instance epoch so a
        queued auto-disable can't kill a plugin that was already stopped or
        restarted in the meantime (the failures it counted belonged to a
        previous instance).
        """
        async with self._get_lock(plugin_id):
            self._auto_disabling.discard(plugin_id)
            if (
                plugin_id not in self._instances
                or self._instance_epoch.get(plugin_id) != epoch
            ):
                return
            await self._stop_plugin_locked(plugin_id, FAILURES)
            self._status[plugin_id] = "error"
            self._set_error(
                plugin_id,
                f"Auto-disabled after {MAX_CALLBACK_FAILURES} consecutive "
                f"callback failures",
            )
            self._state.set(
                f"{plugin_namespace(plugin_id)}auto_disabled", True, source="system"
            )
            await self._events.emit(
                "plugin.auto_disabled", {"plugin_id": plugin_id}
            )

    # ──── Internal ────

    def _register_macro_actions(self, plugin_id: str, instance: Any) -> None:
        """Register every MACRO_ACTIONS entry with the macro engine.

        Validation already ran in validate_manifest, so we only need to bind
        the handler method to the instance and pass it to the engine.
        """
        macro_actions = getattr(type(instance), "MACRO_ACTIONS", None)
        if not macro_actions:
            return
        for action_type, spec in macro_actions.items():
            handler = getattr(instance, spec["handler"])
            label = spec.get("label") or action_type
            self._macros.register_plugin_action(action_type, handler, plugin_id, label)

    def _register_script_api(self, plugin_id: str, instance: Any) -> None:
        """Register every SCRIPT_API entry with the openavc.plugins proxy."""
        script_api = getattr(type(instance), "SCRIPT_API", None)
        if not script_api:
            return
        # Late import to avoid pulling script_api at module load — keeps the
        # loader importable in test environments that mock the script engine.
        from openavc.core.script_api import plugins as plugins_proxy
        for method_name, spec in script_api.items():
            handler = getattr(instance, spec["handler"])
            plugins_proxy._register_method(plugin_id, method_name, handler)

    def _unregister_script_api(self, plugin_id: str) -> None:
        """Remove all script methods registered by a plugin."""
        from openavc.core.script_api import plugins as plugins_proxy
        plugins_proxy._unregister_plugin(plugin_id)

    def _plugin_log(self, plugin_id: str, message: str, level: str = "info") -> None:
        """Log a message from a plugin."""
        logger_fn = getattr(log, level, log.info)
        logger_fn(f"[Plugin:{plugin_id}] {message}")
        # Also emit as event for the IDE system log. The mirror task is tracked
        # and bounded — a plugin logging in a tight loop can't spawn unbounded
        # one-shot tasks on the shared event loop; past the cap the mirror is
        # dropped (the logger line above is already written).
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if len(self._log_tasks) >= MAX_PENDING_LOG_EVENTS:
            return
        task = loop.create_task(
            self._events.emit("log.plugin", {
                "plugin_id": plugin_id,
                "message": message,
                "level": level,
            })
        )
        self._log_tasks.add(task)
        task.add_done_callback(self._log_tasks.discard)
