"""
OpenAVC HTTP push-listener registry — inbound HTTP callbacks for driver push
notifications (``push: {type: http_listener}``).

Some devices deliver notifications by dialing OUT to an HTTP server the
controller registers with them (Cisco codec HttpFeedback webhooks, UPnP GENA
NOTIFY callbacks). The platform's existing web listener is that server: each
subscribed device gets a callback path under ``/api/push/`` routed here, and
the API layer hands every request body on that path to the matching
subscription's callback.

- **Path is the demux key**: one subscription per (device_id, label). The
  default path is ``/api/push/<device_id>``; a driver that needs several
  distinct callbacks (e.g. one per subscribed service) passes a ``label``
  and gets ``/api/push/<device_id>/<label>``.
- **Source-IP gate**: a request is delivered only when it comes from the
  subscribed device's host (loopback subscriptions accept any local address,
  same as the multicast listener — the simulator redirect points devices at
  127.0.0.1 while the simulator POSTs from a real interface). The gate is a
  sanity check, not authentication — the trust model is the AV VLAN, same
  as UDP device control (documented in the IT network guide).
- **The web port**: requests arrive on the normal web port(s). When HTTPS
  is enabled with the HTTP->HTTPS redirect, the redirect listener passes
  ``/api/push/`` through to this registry instead of redirecting — devices
  POST plain HTTP and don't follow redirects or trust our self-signed
  certificate. When Settings > Network > Accept connections from leaves out
  the address a device reaches us on, ``subscribe`` has
  ``listen_sockets.push_listeners`` listen on that address for pushes only.
  Every one of these answers a push from this registry whatever the server
  is doing, its start included (middleware/startup_splash.py lets
  ``PUSH_PREFIX`` through): a device subscribes as it connects, before the
  start has finished, and its first event is delivered, not refused.

A subscription's callback runs one request at a time, in the order they
arrived, and ends when the subscription closes (transport/handler_runs.py);
the device gets its answer once its own request's run has ended.

``callback_url()`` builds the URL a driver registers with its device: the
server address **as seen from that device** (honoring the
Reach devices through adapter), on the plain-HTTP web port whenever one
is reachable. All calls run on the event loop thread.
"""

from __future__ import annotations

import asyncio
import socket
from dataclasses import dataclass, field
from typing import Any, Callable

from openavc.core.device_traffic import RX, body_part, header_pairs, record_traffic
from openavc.transport import device_names
from openavc.transport.handler_runs import HandlerRuns
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger

log = get_logger(__name__)

_log_task_exception = failure_logger(log, "[{name}] Error in push callback")

# Where every push callback path starts, on every listener that serves one.
PUSH_PREFIX = "/api/push/"


@dataclass
class HTTPPushRequest:
    """One inbound push request, as handed to a subscription callback."""

    body: bytes
    method: str = "POST"
    headers: dict[str, str] = field(default_factory=dict)
    source_ip: str = ""
    label: str = ""


class HTTPListenerSubscription:
    """Handle returned by :func:`subscribe`; ``close()`` detaches it."""

    def __init__(
        self,
        device_id: str,
        label: str,
        source_ips: set[str],
        callback: Callable[[HTTPPushRequest], Any],
        name: str,
    ) -> None:
        self.device_id = device_id
        self.label = label
        # The exact source addresses this subscription accepts.
        self._source_ips = source_ips
        self._callback = callback
        self.name = name
        self._closed = False
        # This subscription's callback runs, one request at a time.
        self._handler_runs = HandlerRuns(_log_task_exception, name=name)

    @property
    def path(self) -> str:
        """URL path (no scheme/host) the device must deliver to."""
        base = f"{PUSH_PREFIX}{self.device_id}"
        return f"{base}/{self.label}" if self.label else base

    def matches_source(self, src_ip: str) -> bool:
        # No accepted set means no accepted sender. An unresolvable device
        # host must never read as "accept anything on the network".
        if not self._source_ips:
            return False
        if src_ip in self._source_ips:
            return True
        # A loopback-host subscription accepts the whole loopback net: the
        # exact source of a looped-back request varies by OS.
        return "127.0.0.1" in self._source_ips and src_ip.startswith("127.")

    async def close(self) -> None:
        if self._closed:
            return
        self.end()
        _registry.unsubscribe(self)

    def end(self) -> None:
        """Take no more requests, and end the callback runs still to come."""
        self._closed = True
        self._handler_runs.close()


class _Registry:
    """Process-wide subscription registry (single event loop)."""

    def __init__(self) -> None:
        self._subs: dict[tuple[str, str], HTTPListenerSubscription] = {}

    def add(self, sub: HTTPListenerSubscription) -> None:
        key = (sub.device_id, sub.label)
        old = self._subs.get(key)
        if old is not None:
            # A reconnect can re-subscribe before the previous handle's async
            # close ran; last-in wins so a fresh connection never loses its
            # callback to stale teardown.
            old.end()
        self._subs[key] = sub

    def unsubscribe(self, sub: HTTPListenerSubscription) -> None:
        key = (sub.device_id, sub.label)
        if self._subs.get(key) is sub:
            del self._subs[key]

    def get(self, device_id: str, label: str) -> HTTPListenerSubscription | None:
        return self._subs.get((device_id, label))

    def for_device(self, device_id: str) -> list[HTTPListenerSubscription]:
        return [sub for (dev, _), sub in self._subs.items() if dev == device_id]

    def close_all(self) -> None:
        """Drop every subscription (tests / shutdown)."""
        for sub in self._subs.values():
            sub.end()
        self._subs.clear()


_registry = _Registry()


async def subscribe(
    device_id: str,
    source_ip: str,
    callback: Callable[[HTTPPushRequest], Any],
    name: str,
    label: str = "",
) -> HTTPListenerSubscription:
    """Register an inbound push callback for ``device_id``.

    Returns a handle whose ``path`` is the URL path the device must deliver
    to; ``await handle.close()`` detaches it. Requests are delivered only
    from ``source_ip`` (the device's host; loopback accepts any local
    source). The callback receives an :class:`HTTPPushRequest` and may be
    sync or async. ``label`` distinguishes multiple callbacks for one device.
    """
    from openavc.transport.multicast_listener import resolve_source_ips

    source_ips = await resolve_source_ips(source_ip, name)
    sub = HTTPListenerSubscription(device_id, label, source_ips, callback, name)
    _registry.add(sub)
    log.debug("[%s] Push listener registered at %s", name, sub.path)
    # The callback names the address the device reaches us on; when Accept
    # connections from leaves that address out, listen there for pushes only.
    from openavc.listen_sockets import push_listeners

    try:
        if push_listeners.enabled:
            # A device named by hostname is looked up here; off the loop.
            host = await asyncio.to_thread(_local_ip_for, source_ip)
            await push_listeners.ensure(host)
    except Exception:  # never fail a driver's subscription over it
        log.exception("[%s] Could not listen for device updates", name)
    return sub


async def dispatch(
    device_id: str,
    label: str,
    request: HTTPPushRequest,
) -> int:
    """Deliver one inbound request to its subscription.

    Returns the HTTP status the web layer should answer with: 200 delivered,
    404 no subscription on this path (device unknown / disconnected), 403
    source address does not match the subscribed device (kept distinct from
    404 so a misconfigured device points at itself in the server log).
    """
    sub = _registry.get(device_id, label)
    if sub is None:
        log.debug(
            "Push request for unknown path /api/push/%s%s from %s dropped "
            "(%d bytes)",
            device_id,
            f"/{label}" if label else "",
            request.source_ip,
            len(request.body),
        )
        return 404
    if not sub.matches_source(request.source_ip):
        log.warning(
            "[%s] Push request from unmatched source %s dropped — the "
            "subscription accepts only the device's own host",
            sub.name,
            request.source_ip,
        )
        return 403
    data, cut = body_part(request.body)
    meta = {
        "method": request.method,
        "label": label,
        "peer": request.source_ip,
        "headers": header_pairs(request.headers),
    }
    if cut:
        meta["truncated"] = True
    # Under the device, not the log name: a driver with one subscription per
    # service names each one for its log lines ("<device>:<service>").
    record_traffic(sub.device_id, RX, data, channel="http_listener", meta=meta)
    try:
        run = sub._handler_runs.run(sub._callback(request))
        if run is not None:
            await asyncio.wait({run})
    except Exception:
        log.exception("[%s] Error in push callback", sub.name)
    return 200


def callback_url(device_host: str, path: str) -> str:
    """Build the callback URL a driver registers with its device.

    The host part is the server address **as the device sees it**: the
    Reach devices through adapter when one is chosen (its own 169.254
    address for a device at a 169.254 address, when it holds one, the
    address that device's connections leave from), otherwise the local
    address the OS would route toward ``device_host`` (a loopback device —
    the simulator redirect — gets a loopback URL). Scheme and port follow
    where a device can actually deliver: the plain-HTTP web port whenever it
    is reachable (directly, or via the redirect listener's push
    pass-through); only an HTTPS-only server (TLS on, redirect listener off)
    yields an https URL — most devices then need their certificate checks
    relaxed, which the driver's help text must call out.
    """
    from openavc import listen

    scheme, port = listen.running().plain_endpoint()
    return f"{scheme}://{_local_ip_for(device_host)}:{port}{path}"


#: An address on the wider network: which of this computer's addresses routes
#: there is the answer for a device whose own address is not known.
_WIDER_NETWORK = "8.8.8.8"


def _address_of(device_host: str) -> str:
    """The device's address, trimmed: a name's IPv4 address as it was last
    looked up (``transport/device_names.py``), never the name itself, which a
    socket would look up while the server waits."""
    host = (device_host or "").strip()
    if host == "localhost" or not device_names.is_name(host):
        return host
    return device_names.of_kind(device_names.known(host), ipv6=False) or _WIDER_NETWORK


def _local_ip_for(device_host: str) -> str:
    """The local address a device at ``device_host`` can reach us on. The
    caller looks a name up first."""
    from openavc import reach_devices
    from openavc.transport.endpoint import is_link_local

    pinned = reach_devices.address().strip()
    host = _address_of(device_host)
    if pinned:
        # The address its connections leave from (transport/endpoint.py): a
        # device that has only a 169.254 address has no route to the other.
        if is_link_local(host):
            return reach_devices.link_local_address() or pinned
        return pinned
    if not host or host == "localhost" or host.startswith("127."):
        return "127.0.0.1"
    # UDP connect assigns the outgoing interface without sending a packet —
    # the standard trick for "which of my addresses routes to this host".
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((host, 9))
            return s.getsockname()[0]
    except OSError:
        pass
    # Nothing routes to the device's own address: fall back to the address
    # that routes toward the wider network.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((_WIDER_NETWORK, 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def close_all() -> None:
    """Drop every subscription (used by tests and engine shutdown)."""
    _registry.close_all()


async def _push_endpoint(request: Any) -> Any:
    """Serve one inbound push request outside the main app.

    Devices delivering push callbacks (webhooks, GENA NOTIFY) speak plain
    HTTP, don't follow redirects, and won't trust the self-signed certificate
    a redirect would send them to, so the HTTP-port redirect listener serves
    the registry in-process instead of redirecting, and so does the push-only
    listener ``openavc/listen_sockets.py`` opens on a device-facing address.
    """
    from starlette.responses import Response

    device_id = request.path_params["device_id"]
    label = request.path_params.get("label") or ""
    body = await request.body()
    status = await dispatch(
        device_id,
        label,
        HTTPPushRequest(
            body=body,
            method=request.method,
            headers={k.lower(): v for k, v in request.headers.items()},
            source_ip=request.client.host if request.client else "",
            label=label,
        ),
    )
    return Response(status_code=status)


def push_routes() -> list[Any]:
    """The two ``/api/push/`` routes, for a listener other than the main app,
    with the main app's limit on what is read before anyone is known."""
    from starlette.routing import Route, request_response

    from openavc.api.open_route_body import OPEN_BODY_MOST, capped

    endpoint = capped(request_response(_push_endpoint), OPEN_BODY_MOST)
    return [
        Route(PUSH_PREFIX + "{device_id}", endpoint, methods=["POST", "NOTIFY"]),
        Route(PUSH_PREFIX + "{device_id}/{label}", endpoint, methods=["POST", "NOTIFY"]),
    ]


def push_only_app() -> Any:
    """An app that answers ``/api/push/`` and nothing else (404)."""
    from starlette.applications import Starlette

    return Starlette(routes=push_routes())


def callback_urls_for(device_id: str, device_host: str) -> list[str]:
    """The callback URL of every subscription ``device_id`` holds now, as
    :func:`callback_url` builds it (a device audit reports where the device
    was asked to send its events)."""
    return [callback_url(device_host, sub.path) for sub in _registry.for_device(device_id)]
