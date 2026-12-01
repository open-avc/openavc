"""
Scoped Plugin API — the plugin's only interface to the OpenAVC runtime.

Each plugin instance receives its own PluginAPI with:
- Capability enforcement (undeclared capabilities raise PluginPermissionError)
- Namespace isolation (state writes restricted to plugin.<id>.*)
- Event auto-prefixing (emitted events prefixed with plugin.<id>.)
- Automatic registration tracking for cleanup
- Two views of its config while its own save is on its way to the project
  file (``core/plugin_own_save.py``)
"""

import asyncio
import math
import uuid
from pathlib import Path
from typing import Any, Callable, Coroutine

from openavc.core.plugin_extension_rules import plugin_namespace
from openavc.core.plugin_own_save import OwnSave
from openavc.core.state_store import is_flat_primitive
from openavc.utils.logger import get_logger
from openavc.utils.net_safety import assert_safe_outbound_url

log = get_logger(__name__)

# Sentinel for "key absent" so variable_set can tell a missing key apart from
# one explicitly set to None.
_MISSING = object()

# Hop-by-hop headers that must not be forwarded across a proxy boundary
# (RFC 7230 §6.1). Stripped in both directions by PluginAPI.proxy_to.
_HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
})

# The three answers `viewer_access` gives. Plain strings because a plugin
# imports nothing from `openavc` — it compares the value it gets back.
VIEWER_LOCAL = "local"
VIEWER_REMOTE = "remote"
VIEWER_REMOTE_BLOCKED = "remote_blocked"


class PluginPermissionError(Exception):
    """Raised when a plugin attempts an action it hasn't declared."""


class PluginRefusal(RuntimeError):
    """Raise from ``start()`` with a sentence for the integrator setting up the plugin.

    The plugin's card in the Programmer shows the sentence, and the AI
    assistant answers with it as written, so word it for the person who has
    to act: what is missing and where to put it right ("Enter the API key in
    this plugin's settings."). Anything else ``start()`` raises still shows on
    the card, but the assistant is told only that the plugin couldn't start
    and that the Programmer's Log has the details: the assistant's answers are
    kept in the cloud chat history, and an exception's own text is not
    written for a reader and may carry a local path or an address.

    A RuntimeError, so code that catches one still catches it, and so the
    fallback a plugin that also runs on earlier releases imports it with
    behaves the same there, where the card shows the sentence as before::

        try:
            from openavc.core.plugin_api import PluginRefusal
        except ImportError:  # OpenAVC before 0.38.0
            PluginRefusal = RuntimeError
    """


def _is_seconds_above_zero(value: Any) -> bool:
    """True for a finite number above 0 (a bool is not one)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return 0 < value < math.inf


class PluginAPI:
    """
    Scoped API provided to each plugin instance.

    Method calls are gated by declared capabilities.
    All registrations (subscriptions, state keys, tasks) are tracked
    and automatically cleaned up on stop/uninstall.
    """

    def __init__(
        self,
        plugin_id: str,
        capabilities: list[str],
        config: dict[str, Any],
        registry,  # PluginRegistry
        state_store,  # StateStore
        event_bus,  # EventBus
        macro_engine,  # MacroEngine
        device_manager,  # DeviceManager
        platform_id: str,
        save_config_fn: Callable | None = None,
        log_fn: Callable | None = None,
        add_device_fn: Callable | None = None,
        failure_reporter: Callable | None = None,
        success_reporter: Callable | None = None,
        cloud_agent_provider: Callable[[], Any] | None = None,
        superseded: Callable[[], bool] | None = None,
    ):
        self._plugin_id = plugin_id
        self._capabilities = set(capabilities)
        # The platform's view of the config (saved or handed), and the
        # plugin's own save still on its way to the file (OwnSave).
        self._config = dict(config)
        self._unsaved: dict | None = None
        self._handed = 0  # configs the platform handed it since it started
        self._saves = 0  # its own saves, numbered in the order asked
        self._saved = 0  # the number of the last one the file holds
        # Whether a later instance of the plugin has started (OwnSave).
        self._superseded = superseded or (lambda: False)
        self._registry = registry
        self._state = state_store
        self._events = event_bus
        self._macros = macro_engine
        self._devices = device_manager
        self._platform_id = platform_id
        self._save_config_fn = save_config_fn
        self._add_device_fn = add_device_fn
        self._log_fn = log_fn
        self._failure_reporter = failure_reporter
        self._success_reporter = success_reporter
        # Called, not stored: the agent is built after plugins may already be
        # running, is replaced on a cloud reconfigure, and its capabilities
        # change mid-session on a plan change. A snapshot would be stale in all
        # three cases.
        self._cloud_agent_provider = cloud_agent_provider
        self._periodic_tasks: dict[str, asyncio.Task] = {}
        self._data_dir: Path | None = None

    def _require(self, capability: str) -> None:
        if capability not in self._capabilities:
            raise PluginPermissionError(
                f"Plugin '{self._plugin_id}' requires capability '{capability}' "
                f"but only declared: {sorted(self._capabilities)}"
            )

    # ──── State ────

    async def state_get(self, key: str) -> Any:
        """Read any state key. Requires: state_read."""
        self._require("state_read")
        return self._state.get(key)

    async def state_get_pattern(self, pattern: str) -> dict[str, Any]:
        """Read all state keys matching a glob pattern. Requires: state_read."""
        self._require("state_read")
        return self._state.get_matching(pattern)

    async def state_set(self, key: str, value: Any) -> None:
        """Set a state key. Requires: state_write.

        Plugins can ONLY set keys in: plugin.<plugin_id>.*
        Values must be flat primitives (str, int, float, bool, None).
        """
        self._require("state_write")

        # Namespace enforcement — auto-prefix if bare key given
        prefix = plugin_namespace(self._plugin_id)
        if not key.startswith(prefix):
            key = f"{prefix}{key}"

        # Flat primitive enforcement (shared definition, see state_store)
        if not is_flat_primitive(value):
            raise PluginPermissionError(
                f"Plugin state values must be flat primitives, got {type(value).__name__}"
            )

        self._state.set(key, value, source=f"plugin.{self._plugin_id}")
        self._registry.track_state_key(key)

    async def variable_set(self, variable_id: str, value: Any) -> None:
        """Set a user-defined variable value. Requires: variable_write.

        Writes to var.<variable_id> in the state store. User variables are
        shared room-logic state, so writing to them is gated by a separate
        capability from plugin-namespace state_write.

        A var.* key the plugin *creates* (one that doesn't already exist —
        declared user variables are seeded at startup before plugins run) is
        tracked so it's removed on stop/uninstall. Writing to a pre-existing /
        declared user variable does not track it, so a shared variable is never
        deleted out from under the project.
        """
        self._require("variable_write")
        if not is_flat_primitive(value):
            raise PluginPermissionError(
                f"Variable values must be flat primitives, got {type(value).__name__}"
            )
        key = f"var.{variable_id}"
        created = self._state.get(key, _MISSING) is _MISSING
        self._state.set(key, value, source=f"plugin.{self._plugin_id}")
        if created:
            self._registry.track_variable_key(key)

    async def state_subscribe(self, pattern: str, callback: Callable) -> str:
        """Subscribe to state changes matching a glob pattern. Requires: state_read.

        Callback: async (key: str, value: Any, old_value: Any) -> None
        Returns subscription ID. Automatically unsubscribed on stop.
        """
        self._require("state_read")

        # Wrap to match internal StateStore signature (key, old_value, new_value, source)
        # and provide the plugin-facing signature (key, value, old_value)
        failure_reporter = self._failure_reporter
        success_reporter = self._success_reporter

        async def _wrapper(key: str, old_value: Any, new_value: Any, source: str) -> None:
            try:
                result = callback(key, new_value, old_value)
                if asyncio.iscoroutine(result):
                    await result
                if success_reporter:
                    success_reporter()
            except Exception:  # Catch-all: isolates plugin callback errors from engine
                log.exception(
                    f"Plugin '{self._plugin_id}' state callback error for key '{key}'"
                )
                if failure_reporter:
                    failure_reporter()

        # Named for the plugin, which a stop that cuts the callback off logs.
        _wrapper.__qualname__ = f"plugin {self._plugin_id}"
        sub_id = self._state.subscribe(pattern, _wrapper)
        self._registry.track_state_subscription(sub_id)
        return sub_id

    async def state_unsubscribe(self, subscription_id: str) -> None:
        """Remove a state subscription."""
        self._state.unsubscribe(subscription_id)
        try:
            self._registry.state_subscriptions.remove(subscription_id)
        except ValueError:
            pass

    # ──── Events ────

    async def event_emit(self, event_name: str, payload: dict | None = None) -> None:
        """Emit an event. Requires: event_emit.

        Auto-prefixed: plugin.<plugin_id>.<event_name>
        """
        self._require("event_emit")
        full_event = f"{plugin_namespace(self._plugin_id)}{event_name}"
        await self._events.emit(full_event, payload)

    async def event_subscribe(self, pattern: str, callback: Callable) -> str:
        """Subscribe to events matching a glob. Requires: event_subscribe.

        Callback: async (event_name: str, payload: dict) -> None
        Can subscribe to ANY event (not just plugin events).
        Automatically unsubscribed on stop.
        """
        self._require("event_subscribe")

        failure_reporter = self._failure_reporter
        success_reporter = self._success_reporter

        async def _wrapper(event_name: str, payload: dict[str, Any] | None) -> None:
            try:
                result = callback(event_name, payload or {})
                if asyncio.iscoroutine(result):
                    await result
                if success_reporter:
                    success_reporter()
            except Exception:  # Catch-all: isolates plugin callback errors from engine
                log.exception(
                    f"Plugin '{self._plugin_id}' event callback error for '{event_name}'"
                )
                if failure_reporter:
                    failure_reporter()

        handler_id = self._events.on(pattern, _wrapper)
        self._registry.track_event_subscription(handler_id)
        return handler_id

    async def event_unsubscribe(self, subscription_id: str) -> None:
        """Remove an event subscription."""
        self._events.off(subscription_id)
        try:
            self._registry.event_subscriptions.remove(subscription_id)
        except ValueError:
            pass

    # ──── Actions ────

    async def macro_execute(self, macro_id: str) -> str:
        """Execute a macro by ID and return how it ended: ``completed``,
        ``failed``, ``cancelled`` or ``skipped`` (``MacroEngine.execute``).
        Requires: macro_execute."""
        self._require("macro_execute")
        return await self._macros.execute(macro_id)

    async def device_command(
        self, device_id: str, command: str, params: dict | None = None
    ) -> Any:
        """Send a command to a device. Requires: device_command."""
        self._require("device_command")
        return await self._devices.send_command(device_id, command, params)

    async def add_device(
        self, driver_id: str, device_id: str, name: str = "", config: dict | None = None,
    ) -> None:
        """Add a device of one of this plugin's own drivers to the project.

        ``driver_id`` is a driver in the plugin's ``drivers`` folder; any
        other raises ``PluginPermissionError``. ``name`` is what the device
        is called in the Programmer (its id when left out) and ``config`` its
        settings, as Add Device would save them. The device is a project
        change like one made in the Programmer: from then on the integrator
        can rename it, edit it and delete it.

        Added before this returns, unless the call is made while the
        platform is applying a project change or stopping (from ``start()``,
        ``on_config_changed()``, ``stop()`` or an event handler it runs
        then): that device is added right after the change, and a refusal
        shows only in the log. A device with that id already in the project
        is a ``ValueError``.
        """
        from openavc.drivers.registry import plugin_carrying

        if plugin_carrying(driver_id) != self._plugin_id:
            raise PluginPermissionError(
                f"Plugin '{self._plugin_id}' can add a device only of a driver in its own "
                f"drivers folder, and '{driver_id}' is not one"
            )
        if not self._add_device_fn:
            raise PluginPermissionError("No project is running to add a device to")
        await self._add_device_fn(self._plugin_id, driver_id, device_id, name, dict(config or {}))

    # ──── Network Discovery ────

    async def mdns_browse(
        self, service_types: list[str], duration: float = 5.0
    ) -> list[dict]:
        """Browse the local network for mDNS/DNS-SD services. Requires: network_listen.

        Sends PTR queries for the given service types (e.g.
        ``["_elg._tcp.local."]``) and listens for ``duration`` seconds.
        Returns a list of dicts, one per responding host::

            {
                "ip": "192.168.1.40",
                "port": 5343,                  # from the SRV record, may be None
                "hostname": "device.local.",   # may be None
                "instance_name": "My Device",  # may be None
                "service_type": "_elg._tcp.local.",
                "txt": {"sn": "ABC123", ...},  # TXT records
            }

        Uses the platform's stdlib mDNS listener (one shared implementation
        for discovery, advertising, and plugins). Multicast does not cross
        Docker bridge networks, NAT, or VLANs — callers should always offer
        a manual fallback alongside browse results.
        """
        self._require("network_listen")
        from openavc.discovery.mdns_scanner import MDNSScanner

        if not service_types or not all(
            isinstance(s, str) and s.strip() for s in service_types
        ):
            raise ValueError("service_types must be a non-empty list of strings")
        duration = max(1.0, min(float(duration), 60.0))
        scanner = MDNSScanner(service_types=list(service_types))
        results = await scanner.start(duration=duration)
        out = []
        for r in results.values():
            out.append({
                "ip": r.ip,
                "port": r.port,
                "hostname": r.hostname,
                "instance_name": r.instance_name,
                "service_type": r.service_type,
                "txt": dict(r.txt_records),
            })
        out.sort(key=lambda d: d["ip"])
        return out

    def local_address(self, host: str) -> str | None:
        """The local IP a connection this plugin opens to a device at ``host``
        leaves from, or None to let the operating system choose.

        Settings > Network > Reach devices through can pin device traffic to
        one network adapter. A connection to AV equipment asks here and binds
        to the answer::

            ip = api.local_address(host)
            local_addr = (ip, 0) if ip else None
            await asyncio.open_connection(host, port, local_addr=local_addr)
            socket.create_connection((host, port), source_address=local_addr)
            httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(local_address=ip))

        None when no adapter is chosen, and for a host on this computer (a
        sidecar, a local service), which a socket bound to an adapter cannot
        reach. A host at a 169.254 address gets the adapter's own 169.254
        address when it holds one. Not for a service on the internet: the
        chosen adapter may have no route there. Raises ``ConnectionError``
        while the chosen adapter has no address at all, with a sentence that
        names it; treat it as a connection that failed. The same rule as
        ``BaseDriver.local_address``. Needs no capability: it grants nothing,
        it answers where to leave from.
        """
        from openavc.transport.endpoint import control_bind_address

        return control_bind_address(host)

    # ──── HTTP Endpoints ────

    def register_router(
        self,
        router,
        panel_paths: list[str] | None = None,
        media_paths: list[str] | None = None,
    ) -> None:
        """Mount a FastAPI ``APIRouter`` under ``/api/plugins/<id>/ext/*``.

        Requires: http_endpoints.

        Call this from ``start()``. The engine mounts the router after the
        plugin starts and removes it on stop. Routes are reachable from the
        authenticated Programmer IDE (HTTP Basic / X-API-Key) and from this
        plugin's own sandboxed panel iframe. The iframe cannot attach
        programmer credentials, so the platform mints a plugin-scoped token,
        injects it into the iframe as ``openavc:init.ext_token``, and the
        iframe presents it in the ``X-OpenAVC-Plugin-Token`` header. Both
        paths are accepted automatically; the plugin author writes ordinary
        route handlers.

        ``panel_paths`` additionally marks specific routes reachable from a
        **standalone room panel** (wall tablet, kiosk — unauthenticated by
        design) on a claimed instance. Without it, panel elements that call
        ``/ext/*`` only work where the panel is embedded in the authenticated
        Programmer IDE. Each entry is a path glob relative to the mount
        point, optionally method-scoped: ``"/whep/*"`` (any method),
        ``"GET /streams"`` (that method only). ``*`` crosses ``/``. Declare
        only what panel elements actually need — typically read-only media
        and signaling paths — because a matching route becomes reachable by
        anything that can load the panel. Keep configuration CRUD routes
        undeclared; they stay programmer-only.

        ``media_paths`` marks routes that carry a continuous media stream,
        putting them on the rate limiter's media budget instead of its
        standard one. Same pattern shape as ``panel_paths``. Declare it for
        anything a player pulls repeatedly — an HLS playlist and its
        segments, an MJPEG frame stream — because the standard tier is
        sized for a person clicking, and one video tile spends it in
        seconds. It is not a way to get a bigger budget for ordinary calls:
        the media tier is large but finite, and nothing about declaring a
        route here changes who may reach it.

        Define routes relative to the mount point — a handler decorated
        ``@router.post("/whep/{stream_id}")`` is served at
        ``/api/plugins/<id>/ext/whep/{stream_id}``.
        """
        self._require("http_endpoints")
        from fastapi import APIRouter

        from openavc.api.plugin_ext import parse_panel_paths

        if not isinstance(router, APIRouter):
            raise TypeError(
                "register_router expects a fastapi.APIRouter, "
                f"got {type(router).__name__}"
            )
        # Validate eagerly so a malformed pattern fails the plugin's start()
        # with a clear error instead of surfacing at mount time.
        if panel_paths is not None:
            parse_panel_paths(panel_paths)
        if media_paths is not None:
            parse_panel_paths(media_paths)
        self._registry.http_router = router
        self._registry.panel_ext_paths = list(panel_paths or [])
        self._registry.media_ext_paths = list(media_paths or [])

    def register_guest_router(self, router) -> None:
        """Mount a FastAPI ``APIRouter`` under ``/api/plugins/<id>/guest/*``.

        Requires: guest_endpoints.

        Unlike ``register_router``, these routes carry **no platform
        authentication** — they are reachable by any device that can reach
        the OpenAVC HTTP port, including on a claimed instance. Use them for
        surfaces that must work without an OpenAVC login (a guest's own
        laptop, an unattended receiver box). The plugin is responsible for
        gating every guest route itself (a shared key, a PIN exchange, or an
        explicit decision to serve openly) and should return 401 for a bad
        credential — the platform's rate limiter counts 401 responses toward
        its brute-force throttle.

        Call this from ``start()``; the engine mounts the router after the
        plugin starts and removes it on stop. Routes are defined relative to
        the mount point, same as ``register_router``.
        """
        self._require("guest_endpoints")
        from fastapi import APIRouter

        if not isinstance(router, APIRouter):
            raise TypeError(
                "register_guest_router expects a fastapi.APIRouter, "
                f"got {type(router).__name__}"
            )
        self._registry.guest_router = router

    def mint_guest_token(self, scope: str, ttl: int = 3600) -> tuple[str, int]:
        """Mint a short-lived token bound to (this plugin, ``scope``).

        Requires: guest_endpoints.

        The guest-token half of a credential exchange on a guest route: the
        plugin checks its own credential (a join code, a PIN), then mints a
        token the guest presents on subsequent guest calls, verified with
        :meth:`verify_guest_token`. The ``scope`` string is the plugin's to
        define — bind it to whatever the token should be allowed to do (a
        session, a resource, a claimed name) so one guest's token can't act
        as another's. Tokens are HMAC-signed with an in-memory per-process
        secret: nothing lands on disk, and every token dies on server
        restart. Returns ``(token, expires_at_unix)``.
        """
        self._require("guest_endpoints")
        from openavc.api import plugin_ext

        return plugin_ext.mint_guest_token(self._plugin_id, scope, ttl)

    def verify_guest_token(self, token: str, scope: str) -> bool:
        """Check a guest token's signature, (plugin, scope) binding, and expiry.

        Requires: guest_endpoints.

        Counterpart of :meth:`mint_guest_token`; the ``scope`` must match the
        one the token was minted with. Return 401 from the route on ``False``
        so the platform's brute-force accounting sees the failure.
        """
        self._require("guest_endpoints")
        from openavc.api import plugin_ext

        return plugin_ext.verify_guest_token(token, self._plugin_id, scope)

    async def proxy_to(
        self, url: str, request, *, timeout: float = 30.0, allow_internal: bool = False
    ):
        """Proxy an incoming request to ``url`` and return the upstream response.

        Requires: http_endpoints.

        Buffered pass-through (httpx) sized for small request/response bodies
        such as WHEP SDP signaling — forwards the method, query string, body,
        and headers (minus host / hop-by-hop). Not for streaming media.

        SSRF guard: the upstream host must be public and the scheme http(s).
        Loopback, RFC1918, link-local (incl. cloud metadata 169.254.169.254),
        and other reserved address space are refused. A plugin proxying to its
        own localhost sidecar must pass ``allow_internal=True`` (an explicit,
        auditable opt-in) — a ``ValueError`` is raised otherwise.
        """
        self._require("http_endpoints")
        import httpx
        from starlette.responses import Response

        await assert_safe_outbound_url(url, allow_internal=allow_internal)

        body = await request.body()
        fwd_headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in _HOP_BY_HOP and k.lower() not in ("host", "content-length")
        }
        # An internet service: the OS certificate store and the environment's
        # proxy. A sidecar on this computer or the local network: directly.
        from urllib.parse import urlsplit

        from openavc.utils.outbound import internet_client, is_local_destination

        client_cm = (
            httpx.AsyncClient(timeout=timeout, trust_env=False)
            if is_local_destination(urlsplit(url).hostname)
            else internet_client(timeout=timeout)
        )
        async with client_cm as client:
            upstream = await client.request(
                request.method,
                url,
                content=body,
                headers=fwd_headers,
                params=dict(request.query_params),
            )
        resp_headers = {
            k: v
            for k, v in upstream.headers.items()
            if k.lower() not in _HOP_BY_HOP
            and k.lower() not in ("content-length", "content-encoding")
        }
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=resp_headers,
        )

    def viewer_access(self, request, capability: str) -> str:
        """Where this viewer is, and whether a cloud-gated feature may reach them.

        Requires: http_endpoints.

        Answers one of three strings:

        - ``"local"`` — the caller is on the LAN (or the box itself). **The
          capability is not consulted to reach this answer**, so an entitlement
          that is missing, stale, or plain wrong cannot take down a panel on
          the customer's own network. That is the whole reason this is one
          method rather than two booleans a caller has to combine correctly.
        - ``"remote"`` — the caller came in over the cloud remote-UI tunnel and
          the account's plan grants ``capability`` for this space.
        - ``"remote_blocked"`` — tunnelled, but the capability is not granted.
          Say so and offer what still works locally; do not fail the request
          silently, and do not leave the panel spinning.

        Tunnelled is decided by ``openavc.utils.request_origin``, which is the
        one authority on it — a plugin reading the header itself would be
        duplicating a rule the platform owns and would drift the day it
        changes.

        ``capability`` must be a name the platform knows
        (``cloud.agent.DEFAULT_CAPABILITIES``); a typo raises rather than
        quietly blocking every remote viewer forever.
        """
        self._require("http_endpoints")
        from openavc.cloud.agent import DEFAULT_CAPABILITIES
        from openavc.utils.request_origin import is_tunneled_request

        if capability not in DEFAULT_CAPABILITIES:
            raise ValueError(
                f"Unknown capability '{capability}'. Known capabilities: "
                f"{', '.join(sorted(DEFAULT_CAPABILITIES))}"
            )

        if not is_tunneled_request(request):
            return VIEWER_LOCAL

        agent = self._cloud_agent_provider() if self._cloud_agent_provider else None
        # No agent means no tunnel, so in practice this is unreachable — but a
        # request that says it is tunnelled while the agent is gone is not
        # evidence of a grant, and "blocked" is the answer that fails safe.
        if agent is None or not agent.has_capability(capability):
            return VIEWER_REMOTE_BLOCKED
        return VIEWER_REMOTE

    # ──── Background Tasks ────

    def create_task(self, coro: Coroutine, name: str | None = None) -> asyncio.Task:
        """Create a managed background task. Automatically cancelled on stop."""
        task_name = f"{plugin_namespace(self._plugin_id)}{name or 'task'}"

        async def _safe_wrapper():
            try:
                await coro
            except asyncio.CancelledError:
                raise
            except Exception:  # Catch-all: isolates plugin task errors from engine
                log.exception(f"Plugin '{self._plugin_id}' task '{task_name}' failed")

        task = asyncio.create_task(_safe_wrapper(), name=task_name)
        self._registry.track_task(task)

        def _on_done(t: asyncio.Task):
            self._registry.untrack_task(t)

        task.add_done_callback(_on_done)
        return task

    def create_periodic_task(
        self, coro_fn: Callable, interval_seconds: float, name: str | None = None
    ) -> str:
        """Create a repeating background task. Calls coro_fn() every interval.

        Automatically cancelled on stop. Returns task ID. An interval that is
        no number of seconds above 0 (0, a negative one, words, a bool, NaN,
        infinity) raises ValueError and starts nothing: 0 would call coro_fn
        again at once, for ever, and take every turn of the event loop.
        """
        if not _is_seconds_above_zero(interval_seconds):
            raise ValueError(
                f"interval_seconds must be a number of seconds above 0, not {interval_seconds!r}"
            )
        task_id = f"periodic_{uuid.uuid4().hex[:8]}"

        async def _periodic_loop():
            while True:
                try:
                    result = coro_fn()
                    if asyncio.iscoroutine(result):
                        await result
                except asyncio.CancelledError:
                    raise
                except Exception:  # Catch-all: isolates plugin periodic task errors
                    log.exception(
                        f"Plugin '{self._plugin_id}' periodic task '{name or task_id}' error"
                    )
                await asyncio.sleep(interval_seconds)

        task = asyncio.create_task(
            _periodic_loop(),
            name=f"{plugin_namespace(self._plugin_id)}{name or task_id}",
        )
        self._registry.track_task(task)
        self._registry.track_periodic_task(task_id)
        self._periodic_tasks[task_id] = task

        def _on_done(t: asyncio.Task):
            self._registry.untrack_task(t)
            self._periodic_tasks.pop(task_id, None)

        task.add_done_callback(_on_done)
        return task_id

    def cancel_task(self, task_id: str) -> None:
        """Cancel a managed periodic task by ID."""
        task = self._periodic_tasks.pop(task_id, None)
        if task and not task.done():
            task.cancel()

    def _cancel_all_tasks(self) -> None:
        """Cancel every periodic task this API created (loader stop path).

        Defense in depth alongside the registry: a periodic task that keeps
        firing after its plugin stops executes actions from beyond the grave
        (a leaked hold-repeat once drove a volume macro 4x/second for over
        half an hour). The loader also reaps by task name as the final
        backstop.
        """
        for task in self._periodic_tasks.values():
            if not task.done():
                task.cancel()
        self._periodic_tasks.clear()

    # ──── Configuration ────

    @property
    def config(self) -> dict:
        """This plugin's configuration, as saved in the project file, or as
        the plugin last saved it while that save is on its way there. Read-only."""
        return dict(self._unsaved if self._unsaved is not None else self._config)

    def _update_config(self, new_config: dict) -> None:
        """Hand the plugin a config (loader-internal, used by hot config apply).

        Called by the plugin loader right before invoking a plugin's
        ``on_config_changed`` hook, so ``api.config`` already reflects the
        new values when the hook runs. A save of its own still on its way to
        the file is older than this, and is not written (``OwnSave``).
        """
        self._config = dict(new_config)
        self._unsaved = None
        self._handed += 1

    async def save_config(self, config: dict) -> None:
        """Save updated configuration to the project file.

        ``config`` must be a JSON-serializable dict (the project file is JSON).
        A non-serializable or self-referential value is rejected here, before
        it is written into the engine's in-memory project — otherwise it would
        poison the shared project model and block every subsequent save for the
        rest of the session.

        Saved before this returns, after any project change being saved at
        that moment, unless it is made inside one (``on_start``,
        ``on_config_changed``, ``stop`` and the handlers the platform runs
        while it applies a change or stops): then the save lands right after
        that change. Either way ``config`` holds what was saved at once, so a
        save built on it keeps this one; the platform takes it once the file
        holds it. A save that fails or is cancelled while it waits leaves
        ``config`` as it was, and one made inside a change fails only in the
        log.
        """
        if not isinstance(config, dict):
            raise PluginPermissionError(
                f"Plugin config must be a dict, got {type(config).__name__}"
            )
        import json
        try:
            json.dumps(config)
        except (TypeError, ValueError, RecursionError) as e:
            raise PluginPermissionError(
                f"Plugin config must be JSON-serializable: {e}"
            )
        config = dict(config)
        if not self._save_config_fn:
            self._config = config
            return
        save = OwnSave(self, config)
        self._unsaved = config
        try:
            await self._save_config_fn(self._plugin_id, config, save)
        except BaseException:
            # Cancelled too: a plugin's task stopped while its save waits.
            save.dropped()
            raise

    # ──── Identity & Logging ────

    @property
    def plugin_id(self) -> str:
        """This plugin's unique ID."""
        return self._plugin_id

    @property
    def platform(self) -> str:
        """Current platform identifier (win_x64, linux_x64, linux_arm64, etc.)."""
        return self._platform_id

    @property
    def data_dir(self) -> Path:
        """Per-plugin persistent data directory. Created on first access.

        Use for sidecar binaries, downloaded models, cached state, certs,
        recorded segments — anything that should outlive plugin updates and
        (by default) plugin uninstall. The user can opt to discard this
        directory at uninstall time; otherwise it persists across
        install/update/reinstall cycles so the plugin doesn't need to
        re-download large assets.

        Distinct from the plugin's code directory (managed by the installer)
        and from `config` (per-project, lives in the .avc project file).
        """
        if self._data_dir is None:
            from openavc.system_config import PLUGIN_DATA_DIR
            path = PLUGIN_DATA_DIR / self._plugin_id
            path.mkdir(parents=True, exist_ok=True)
            self._data_dir = path
        return self._data_dir

    _VALID_LOG_LEVELS = {"debug", "info", "warning", "error", "critical"}

    def log(self, message: str, level: str = "info") -> None:
        """Log a message. Appears in System Log with plugin name as source."""
        if level not in self._VALID_LOG_LEVELS:
            level = "info"
        if self._log_fn:
            self._log_fn(self._plugin_id, message, level)
        else:
            getattr(log, level, log.info)(f"[Plugin:{self._plugin_id}] {message}")
