"""
OpenAVC HTTP Client Transport — async HTTP/REST client for device APIs.

Unlike TCP/Serial/UDP, HTTP is stateless request/response. There is no
persistent connection or streaming data callback. Instead, drivers call
request methods (get, post, put, delete) and get responses back directly.

Designed for modern AV devices that expose REST APIs: Panasonic PTZ cameras
(CGI), Sony Bravia displays, Crestron DM NVX, Barco ClickShare, Zoom Rooms,
QSC Q-SYS, and many more.

Auth methods supported:
    - none: Open API (no authentication)
    - basic: HTTP Basic Auth (username/password)
    - digest: HTTP Digest Auth (username/password)
    - bearer: Bearer token in Authorization header
    - api_key: Custom header (e.g., X-API-Key)

TLS:
    - HTTPS with trusted certs (verify_ssl=True)
    - HTTPS with self-signed certs (verify_ssl=False) — critical because
      almost every AV device with HTTPS uses self-signed certs

Traffic: every request and response is recorded for the device
(``core/device_traffic.py``, channel ``http``) by hooks on the client itself
(:func:`traffic_event_hooks`), which see what leaves: the sign-in added to a
request, both requests of a challenge sign-in, an event stream's request. The
one exception is the connect check (:meth:`HTTPClientTransport.verify`),
recorded only once the device answers it. A Python driver that opens its own
``httpx.AsyncClient`` is recorded the same way with nothing in the driver:
:func:`capture_driver_clients` attaches the hooks to a client created by a
driver's code, so both kinds of HTTP driver read alike in a device's traffic.

Reach devices through: the same hook gives a driver's own client the adapter
Settings chose for device traffic (:class:`ReachDevicesTransport`), as the
platform's transport binds its own, again with nothing in the driver.

Proxy: equipment at a local address is never reached through a proxy
(``utils/outbound.py``). With a proxy in the environment, the platform's
transport and a driver's own client both connect to a local destination
directly and follow the environment for anything else (a cloud service); with
none, both are exactly the clients httpx builds.
"""

from __future__ import annotations

import asyncio
import inspect
import json as json_module
import re
import time
import weakref
import zlib
from collections.abc import AsyncIterator, Awaitable, Iterable
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from openavc.core.device_traffic import (
    BODY_LIMIT,
    RX,
    TX,
    body_part,
    header_pairs,
    record_traffic,
)
from openavc.core.supervision import Fault, Schedule, Supervisor
from openavc.utils.background import in_background
from openavc.utils.logger import get_logger
from openavc.utils.outbound import device_transport, env_proxy_for, environment_has_proxy
from openavc.transport.http_line import HttpLine, body_parts, read_http_line, rooted
from openavc.transport.pacing import sleep_at_least

log = get_logger(__name__)

# The wait before an event stream that dropped or was refused opens again
# (core/supervision.py): 1 s, doubling to 30 s, from the start once data flows.
# Each wait moves by up to a fifth either way, as a device's reconnect does, so
# a rack of devices whose streams dropped together does not reopen in lockstep.
STREAM_RECONNECT = Schedule(first=1, factor=2, cap=30, jitter=0.2)


# ---------------------------------------------------------------------------
# Recording a request and its response (the transport and the hooks share it)
# ---------------------------------------------------------------------------


def request_target(req: httpx.Request, fallback: str = "") -> str:
    """The request target as it goes on the wire (path and query)."""
    try:
        return req.url.raw_path.decode("ascii", "replace")
    except Exception:
        return fallback


def record_http_request(
    name: str,
    req: httpx.Request,
    target: str,
    credential_headers: Iterable[str] = (),
    *,
    at: float | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Record ``req`` under ``name`` as it is sent (or as sent ``at`` a time
    before): method, target, headers (credentials masked,
    ``credential_headers`` too) and the body, up to ``BODY_LIMIT``."""
    try:
        content = bytes(req.content)
    except Exception:  # a streamed body not read yet
        content = b""
    data, cut = body_part(content)
    meta: dict[str, Any] = {
        "method": req.method,
        "target": target,
        "headers": header_pairs(req.headers, credential_headers),
        **(extra or {}),
    }
    if cut:
        meta["truncated"] = True
    record_traffic(name, TX, data, channel="http", meta=meta, at=at)


def record_http_response(
    name: str,
    method: str,
    target: str,
    response: httpx.Response,
    body: bytes,
    *,
    cut: bool = False,
    extra: dict[str, Any] | None = None,
) -> None:
    """Record ``response`` to ``method target`` under ``name``, with its body."""
    data, over = body_part(body)
    meta: dict[str, Any] = {
        "method": method,
        "target": target,
        "status": response.status_code,
        "reason": response.reason_phrase,
        "headers": header_pairs(response.headers),
    }
    if cut or over:
        meta["truncated"] = True
    if extra:
        meta.update(extra)
    record_traffic(name, RX, data, channel="http", meta=meta)


def _decode_body(raw: bytes, encoding: str) -> bytes | None:
    """``raw`` as the reader of the response gets it, for the encodings the
    standard library decodes (a part is enough); None for any other."""
    enc = encoding.strip().lower()
    if enc in ("", "identity"):
        return raw
    try:
        if enc in ("gzip", "x-gzip"):
            return zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(raw)
        if enc == "deflate":
            try:
                return zlib.decompressobj().decompress(raw)
            except zlib.error:
                return zlib.decompressobj(-zlib.MAX_WBITS).decompress(raw)
    except zlib.error:
        return None
    return None


class _RecordedBody(httpx.AsyncByteStream):
    """A response body that records itself once, as it is read.

    Wrapping the stream (rather than reading the body in the hook) leaves a
    streamed response streamed: the caller reads it at its own pace, and the
    record is written when the body ends or is closed, or as soon as the
    recorded part reaches ``BODY_LIMIT`` (a stream that never ends is still
    recorded).
    """

    def __init__(
        self,
        inner: httpx.AsyncByteStream,
        on_done: Callable[[bytes, bool], None],
    ) -> None:
        self._inner = inner
        self._on_done = on_done
        self._kept = bytearray()
        self._done = False

    def _finish(self, cut: bool) -> None:
        if not self._done:
            self._done = True
            self._on_done(bytes(self._kept), cut)

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._inner:
            if not self._done:
                self._kept.extend(chunk)
                if len(self._kept) >= BODY_LIMIT:
                    self._finish(True)
            yield chunk
        self._finish(False)

    async def aclose(self) -> None:
        try:
            await self._inner.aclose()
        finally:
            self._finish(False)


# What a request the platform makes for itself is, in its ``extensions``: the
# connect check, recorded only once the device answers it, and an event
# stream's request, whose events are recorded one by one as they come.
_KIND = "openavc_kind"
_CONNECT_CHECK = "connect_check"
_EVENT_STREAM = "event_stream"


class _ClientRecorder:
    """The two hooks that record one ``httpx.AsyncClient``'s traffic."""

    def __init__(self, name: str, credential_headers: Iterable[str]) -> None:
        self._name = name
        self._credential_headers = tuple(credential_headers)
        # When each request still waiting for its last answer was sent.
        self._sent: weakref.WeakKeyDictionary[httpx.Request, float] = weakref.WeakKeyDictionary()

    async def on_request(self, request: httpx.Request) -> None:
        try:
            # The same request once more, after a 401: the client signs it
            # with what the device asked for.
            again = request in self._sent
            self._sent[request] = time.time()
            if request.extensions.get(_KIND) != _CONNECT_CHECK:
                self._record_request(request, {"signed_again": True} if again else None)
        except Exception:  # recording must never cost a request
            log.debug("HTTP request record failed", exc_info=True)

    async def on_response(self, response: httpx.Response) -> None:
        try:
            request = response.request
            kind = request.extensions.get(_KIND)
            extra = {"check": True} if kind == _CONNECT_CHECK else {}
            if extra:
                self._record_request(request, extra, at=self._sent.get(request))
            if response.status_code != 401:
                self._sent.pop(request, None)
            if kind == _EVENT_STREAM and response.is_success:
                self._record_response(response, b"")
            else:
                self._record_with_body(response, extra)
        except Exception:
            log.debug("HTTP response record failed", exc_info=True)

    on_request.records_traffic = True  # type: ignore[attr-defined]
    on_response.records_traffic = True  # type: ignore[attr-defined]

    def _record_request(
        self, request: httpx.Request, extra: dict[str, Any] | None, *, at: float | None = None,
    ) -> None:
        record_http_request(
            self._name, request, request_target(request, request.url.path),
            self._credential_headers, at=at, extra=extra,
        )

    def _record_response(
        self, response: httpx.Response, body: bytes, *,
        cut: bool = False, extra: dict[str, Any] | None = None,
    ) -> None:
        request = response.request
        record_http_response(
            self._name, request.method, request_target(request, request.url.path),
            response, body, cut=cut, extra=extra,
        )

    def _record_with_body(self, response: httpx.Response, extra: dict[str, Any]) -> None:
        """Record the response once its body has been read, or now when that
        has already happened."""
        encoding = response.headers.get("content-encoding", "")

        def done(raw: bytes, cut: bool) -> None:
            decoded = _decode_body(raw, encoding)
            if decoded is None:
                self._record_response(
                    response, raw, cut=cut, extra={**extra, "content_encoding": encoding},
                )
            else:
                self._record_response(response, decoded, cut=cut, extra=extra)

        if response.is_stream_consumed:
            # Already read (a response built from bytes): the content is there.
            try:
                body = response.content
            except httpx.ResponseNotRead:
                body = b""
            self._record_response(response, body, extra=extra)
        elif isinstance(response.stream, httpx.AsyncByteStream):
            response.stream = _RecordedBody(response.stream, done)
        else:
            self._record_response(response, b"", extra=extra)


def traffic_event_hooks(
    name: str, credential_headers: Iterable[str] = (),
) -> dict[str, list[Callable[..., Awaitable[None]]]]:
    """``event_hooks`` for an ``httpx.AsyncClient`` that record its traffic
    under ``name``: a driver's own client, and :class:`HTTPClientTransport`'s.

    Each request is recorded as it is sent, with the sign-in the client added
    to it (``credential_headers`` masked as Authorization is); a challenge
    sign-in's two requests are both recorded, and so is the refusal between
    them. Each response is recorded once its body has been read (or closed
    unread), with the body decoded for ``gzip`` and ``deflate``; any other
    content encoding is recorded as received and says so. A request that got
    no response at all raises in the caller before any response hook runs, so
    these record it as sent only.
    """
    recorder = _ClientRecorder(name, credential_headers)
    return {"request": [recorder.on_request], "response": [recorder.on_response]}


# ---------------------------------------------------------------------------
# A driver's own httpx client, recorded with nothing in the driver
# ---------------------------------------------------------------------------

# How far up the call stack a new client looks for the driver that made it: a
# driver's method, a helper it calls, a client class the helper builds.
_OWNER_SEARCH_DEPTH = 12

_original_client_init: Callable[..., None] | None = None


def _owning_driver(frame: Any) -> Any:
    """The driver creating a client, from the calling frames, or None.

    The nearest ``self`` that is a driver is the owner. A client the
    platform's own HTTP transport creates is left alone (the transport
    records its traffic and binds its connections itself), and so is one
    nothing driver-shaped created (a route, the updater, the cloud agent, a
    plugin).
    """
    from openavc.drivers.base import BaseDriver

    for _ in range(_OWNER_SEARCH_DEPTH):
        if frame is None:
            return None
        owner = frame.f_locals.get("self")
        if isinstance(owner, HTTPClientTransport):
            return None
        if isinstance(owner, BaseDriver):
            return owner
        frame = frame.f_back
    return None


def _already_recording(hooks: Any) -> bool:
    if not isinstance(hooks, dict):
        return False
    return any(
        getattr(fn, "records_traffic", False)
        for fns in hooks.values() for fn in (fns or [])
    )


#: The client settings httpx builds its own transport from. A client handed a
#: ``transport=`` ignores all of them, so :class:`ReachDevicesTransport` builds
#: its connections from exactly these, as the driver passed them.
_TRANSPORT_SETTINGS = ("verify", "cert", "trust_env", "http1", "http2", "limits")


class ReachDevicesTransport(httpx.AsyncBaseTransport):
    """The transport a driver's own client gets while Settings > Network >
    Reach devices through pins device traffic to one adapter.

    Each request leaves from ``control_bind_address(<the request's host>)``
    (``transport/endpoint.py``), asked when the request is made: a host on
    this computer is never bound, a driver that talks to more than one device
    binds each, and a DHCP renewal or a changed choice reaches the next
    connection without the driver rebuilding its client. One connection pool
    per local address, built with the TLS and pool settings the driver gave
    its client (``verify``, ``cert``, ``trust_env``, ``http1``, ``http2``,
    ``limits``), so a self-signed device the driver trusts with
    ``verify=False`` still connects and ``verify=True`` still verifies.

    Also the transport a driver's own client gets, with nothing pinned, while
    the environment names a proxy: then a request that leaves unbound goes to
    a local destination directly and through the environment's proxy to
    anything else (``utils/outbound.py`` ``env_proxy_for``), unless the
    driver built its client with ``trust_env=False``. Pinned traffic goes to
    the device, never through a proxy, exactly as the platform's own HTTP
    transport does when pinned.
    """

    def __init__(self, settings: dict[str, Any] | None = None) -> None:
        self._settings = dict(settings or {})
        self._pools: dict[tuple[str | None, str | None], httpx.AsyncHTTPTransport] = {}

    def pool_for(self, host: str, url: str | None = None) -> httpx.AsyncHTTPTransport:
        """The connection pool a request to ``host`` (at ``url``) goes through now."""
        from openavc.transport.endpoint import control_bind_address

        address = control_bind_address(host)
        proxy = None
        if address is None and url is not None and self._settings.get("trust_env", True):
            proxy = env_proxy_for(url)
        pool = self._pools.get((address, proxy))
        if pool is None:
            pool = httpx.AsyncHTTPTransport(local_address=address, proxy=proxy, **self._settings)
            self._pools[(address, proxy)] = pool
        return pool

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        from openavc.transport.endpoint import learn_name

        await learn_name(request.url.host)
        try:
            pool = self.pool_for(request.url.host, str(request.url))
        except ConnectionError as exc:
            # The chosen adapter has no address: refused as httpx refuses a
            # connection, so a driver's own handling of one sees it, with the
            # sentence that names the adapter.
            raise httpx.ConnectError(str(exc), request=request) from exc
        return await pool.handle_async_request(request)

    async def aclose(self) -> None:
        pools, self._pools = list(self._pools.values()), {}
        for pool in pools:
            await pool.aclose()


def _reach_devices_transport(driver: Any, kwargs: dict[str, Any]) -> ReachDevicesTransport | None:
    """The transport for a client ``driver`` is building, or None to leave
    the client as httpx builds it.

    None when the driver chose its own way out (``transport=``, ``mounts=`` or
    ``proxy=``: a test's ``MockTransport``, a proxy someone configured) and
    when this device's own traffic is not bound (nothing pinned, or a device
    on this computer) and the environment names no proxy, so with nothing
    pinned and no proxy a driver's client is exactly the one it asked for.
    Unbound with a proxy in the environment, the transport keeps local
    destinations off the proxy (:class:`ReachDevicesTransport`).
    """
    if any(kwargs.get(name) is not None for name in ("transport", "mounts", "proxy")):
        return None
    try:
        bind = driver.local_address()
    except ConnectionError:
        # An adapter chosen with no address: the transport refuses each
        # request (pool_for), where an unbound client would leave through
        # another adapter.
        bind = ""
    if bind is None and (kwargs.get("trust_env") is False or not environment_has_proxy()):
        return None
    return ReachDevicesTransport(
        {name: kwargs[name] for name in _TRANSPORT_SETTINGS if name in kwargs}
    )


def capture_driver_clients() -> None:
    """Record every ``httpx.AsyncClient`` a driver creates, under its device,
    and send it out through the adapter Reach devices through chose.

    Most Python HTTP drivers own their client (for a login session, cookies,
    their own retries), which none of the platform's recording or binding
    code sits in the path of. Rather than ask each driver to pass hooks and a
    transport, the client's constructor adds :func:`traffic_event_hooks` and,
    while device traffic is pinned to one adapter,
    :class:`ReachDevicesTransport`, when a driver's code is creating it, found
    from the calling frames (:func:`_owning_driver`). A client that already
    records is left as it is, and so is one given its own transport. Idempotent;
    called once when the driver base class is imported.
    """
    global _original_client_init
    if _original_client_init is not None:
        return
    _original_client_init = httpx.AsyncClient.__init__

    def init(client: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        frame = inspect.currentframe()
        try:
            driver = _owning_driver(frame.f_back if frame is not None else None)
        except Exception:
            log.debug("Could not find the driver creating a client", exc_info=True)
            driver = None
        finally:
            frame = None
        if driver is not None:
            try:
                hooks = kwargs.get("event_hooks")
                if driver.device_id and not _already_recording(hooks):
                    merged = {kind: list(fns or []) for kind, fns in (hooks or {}).items()}
                    for kind, fns in traffic_event_hooks(driver.device_id).items():
                        merged.setdefault(kind, []).extend(fns)
                    kwargs["event_hooks"] = merged
            except Exception:  # recording must never cost a client
                log.debug("Could not attach traffic recording to a client", exc_info=True)
            try:
                transport = _reach_devices_transport(driver, kwargs)
                if transport is not None:
                    kwargs["transport"] = transport
            except Exception:  # never cost a client; say the pin was missed
                log.warning(
                    f"[{driver.device_id}] Could not send this driver's own HTTP "
                    f"client through the Reach devices through adapter",
                    exc_info=True,
                )
        _original_client_init(client, *args, **kwargs)

    init.__wrapped__ = _original_client_init  # type: ignore[attr-defined]
    httpx.AsyncClient.__init__ = init  # type: ignore[method-assign]


_original_ws_connect_init: Any = None


def capture_driver_websockets() -> None:
    """Keep a WebSocket a driver opens itself off the environment's proxy
    when it goes to equipment at a local address.

    ``websockets.connect`` uses the environment's proxy by default, the HTTPS
    one for ``ws://`` too, so with ``HTTPS_PROXY`` set a driver's connection
    to a display on the AV network went to the proxy. When a driver's code
    opens a connection (:func:`_owning_driver`) without choosing ``proxy=``
    itself, to a local destination (``utils/outbound.py``), the proxy is
    turned off for it. Anything else is left as websockets builds it.
    Idempotent; called once when the driver base class is imported.
    """
    global _original_ws_connect_init
    if _original_ws_connect_init is not None:
        return
    from urllib.parse import urlsplit

    from websockets.asyncio.client import connect

    from openavc.utils.outbound import is_local_destination

    _original_ws_connect_init = connect.__init__

    def init(conn: Any, uri: str, *args: Any, **kwargs: Any) -> None:
        if "proxy" not in kwargs:
            frame = inspect.currentframe()
            try:
                driver = _owning_driver(frame.f_back if frame is not None else None)
                if driver is not None and is_local_destination(urlsplit(str(uri)).hostname):
                    kwargs["proxy"] = None
            except Exception:  # never cost a connection
                log.debug("Could not check a driver's WebSocket for a proxy", exc_info=True)
            finally:
                frame = None
        _original_ws_connect_init(conn, uri, *args, **kwargs)

    init.__wrapped__ = _original_ws_connect_init  # type: ignore[attr-defined]
    connect.__init__ = init  # type: ignore[method-assign]


@dataclass(frozen=True)
class StreamOwner:
    """What an event stream tells its owner besides the events:
    ``on_session`` gets the device session's id on every (re)open and None
    when it is gone; ``on_answer`` gets each answer's status and returns True
    when that settles a refused login, which ends the stream."""

    on_session: Callable[[str | None], Any] | None = None
    on_answer: Callable[[int], bool] | None = None


def _sse_field(line: str) -> tuple[str, str]:
    """One event-stream line's field and value; a ":" line (a comment or
    keepalive) is no field. id and retry carry no data and are ignored."""
    if line.startswith(":"):
        return "", ""
    field, _, value = line.partition(":")
    return field, value[1:] if value.startswith(" ") else value


class SSEEventStream:
    """One persistent Server-Sent-Events subscription (``push: {type: sse}``).

    Holds a GET request open with ``Accept: text/event-stream`` and delivers
    each event's assembled data block to the callback. The stream owns its
    own reconnect loop, run on a supervisor (core/supervision.py): a dropped
    or rejected connection is retried on STREAM_RECONNECT (reset once data
    flows), so a device reboot or transient network cut re-establishes the
    subscription without tearing the driver down — polling covers the gap.
    The one permanent fault, whose give-up ends it, is a refused login its
    owner settles (``on_answer``), since every retry would be one more failed
    login on the device.

    ``idle_timeout`` (seconds) bounds the silence between received lines;
    when the device promises periodic keepalives, setting it slightly above
    the keepalive interval lets a half-open TCP connection (device power
    cut, NAT expiry) be detected and reconnected. 0 waits forever.

    ``session`` (``push.session`` in the driver) makes the stream a device
    session with a handshake: the device names the session in a response
    header (``header``) or in the data of a typed opening event (``event`` +
    ``key``), an optional ``pattern`` picks the id out of that value, and the
    owner's ``on_session`` runs with the id once per (re)open -- that is
    where the driver arms the subscription. A ``close_event`` ends the
    session from the device side, so the stream reopens at once instead of
    holding a dead connection. The opening and closing events are session
    plumbing and never reach ``callback``; ``on_session(None)`` says the
    session is gone. Without ``session`` every event's data is delivered,
    whatever its type.
    """

    def __init__(
        self,
        client: httpx.AsyncClient,
        path: str,
        callback: Callable[[bytes], Any],
        idle_timeout: float = 0.0,
        connect_timeout: float = 10.0,
        name: str | None = None,
        session: dict[str, Any] | None = None,
        owner: StreamOwner | None = None,
    ) -> None:
        self.path = path
        self._client = client
        self._callback = callback
        self._owner = owner or StreamOwner()
        self._idle_timeout = idle_timeout
        self._connect_timeout = connect_timeout
        self._name = name or path
        # The device id events are recorded under (core/device_traffic.py).
        self._traffic_name = name or ""
        self._closed = False
        self._session = session if isinstance(session, dict) else None
        self.session_id: str | None = None
        # First failure logs at warning; repeats drop to debug until a
        # connection succeeds again, so an unreachable device doesn't flood
        # the log at the retry cadence.
        self._warned = False
        self._retry = Supervisor(STREAM_RECONNECT)
        self._task: asyncio.Task | None = in_background(
            self._run(), log, "Event stream: its loop stopped",
        )

    async def close(self) -> None:
        """Stop the stream and its reconnect loop (idempotent)."""
        self._closed = True
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def _run(self) -> None:
        headers = {"Accept": "text/event-stream"}
        timeout = httpx.Timeout(
            connect=self._connect_timeout,
            read=self._idle_timeout if self._idle_timeout > 0 else None,
            write=self._connect_timeout,
            pool=self._connect_timeout,
        )
        while not self._closed:
            try:
                async with self._client.stream(
                    "GET", self.path, headers=headers, timeout=timeout,
                    extensions={_KIND: _EVENT_STREAM},
                ) as response:
                    if await self._ended_by(response):
                        # A refused login: the one permanent fault, so the
                        # supervisor gives up and the stream ends here.
                        self._retry.failed(Fault.PERMANENT)
                        return
                    log.info(
                        f"[{self._name}] Event stream open: {self.path}"
                    )
                    self._warned = False
                    session = self._session
                    if session is not None:
                        # The device names the session in the reply headers
                        # (the SSCv2 Content-Location); the opening event is
                        # the fallback when it does not.
                        header = session.get("header")
                        if header:
                            await self._open_session(
                                response.headers.get(str(header), "")
                            )
                    closed_by_device = await self._read_events(response)
                if closed_by_device:
                    log.info(
                        f"[{self._name}] Event stream {self.path}: the "
                        f"device closed the session; reopening"
                    )
                else:
                    log.debug(
                        f"[{self._name}] Event stream {self.path} ended; "
                        f"reconnecting"
                    )
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self._closed:
                    return
                wait = self._retry.failed(e)
                self._say_failed(e, wait)
            else:
                wait = self._retry.failed(Fault.TRANSIENT)  # the stream ended
            await self._end_session()
            if self._closed:
                return
            await asyncio.sleep(wait)

    async def _read_events(self, response: httpx.Response) -> bool:
        """Read the open stream until it ends, delivering each event: True
        when the device closed the session."""
        data_lines: list[str] = []
        event_type = ""
        async for line in self._lines(response):
            if line == "":
                # Blank line ends an event.
                if await self._deliver(event_type, data_lines) == "close":
                    return True
                data_lines, event_type = [], ""
                continue
            field, value = _sse_field(line)
            if field == "data":
                data_lines.append(value)
            elif field == "event":
                event_type = value.strip()
        # Server closed the stream cleanly; fall through to retry.
        if data_lines:
            await self._deliver(event_type, data_lines)
        return False

    async def _lines(self, response: httpx.Response) -> AsyncIterator[str]:
        """The open stream's lines. The first is data flowing, which starts
        the supervisor's schedule again."""
        flowing = False
        async for line in response.aiter_lines():
            if not flowing:
                self._retry.succeeded()
                flowing = True
            yield line

    async def _deliver(self, event_type: str, data_lines: list[str]) -> str | None:
        """An event ended: the session takes its opening and closing events
        (``_session_event``'s answer is returned, ``"close"`` when the device
        closed the session) and the callback every other event's data."""
        if not (data_lines or event_type):
            return None
        data = "\n".join(data_lines)
        kind = await self._session_event(event_type, data)
        if kind is None and data_lines:
            await self._dispatch(data)
        return kind

    def _say_failed(self, error: Exception, wait: float) -> None:
        """The log line for a stream that failed: a warning the first time,
        then quiet until a connection works again."""
        msg = (
            f"[{self._name}] Event stream {self.path} failed "
            f"({str(error) or type(error).__name__}); retrying in {wait:.0f}s"
        )
        if self._warned:
            log.debug(msg)
        else:
            log.warning(msg)
            self._warned = True

    async def _ended_by(self, response: httpx.Response) -> bool:
        """The answer, read before the stream opens: True when the owner's
        credential check settled a refused login (the stream ends for good);
        any other answer but 200 raises, for the loop to retry."""
        status = response.status_code
        on_answer = self._owner.on_answer
        if on_answer is not None and on_answer(status):
            self._closed = True
            return True
        if status != 200:
            await response.aread()
            raise ConnectionError(f"event stream rejected with HTTP {status}")
        return False

    async def _session_event(self, event_type: str, data: str) -> str | None:
        """Consume a session event: ``"close"`` when the device ended the
        session (the caller drops the connection and reopens), ``"open"``
        for the opening event (it supplies the session id when the header
        did not), None for anything else. Both session kinds are swallowed,
        since neither is device state."""
        session = self._session
        if session is None or not event_type:
            return None
        close_event = session.get("close_event")
        if close_event and event_type == str(close_event):
            await self._end_session()
            return "close"
        open_event = session.get("event")
        if open_event and event_type == str(open_event):
            if self.session_id is None:
                key = session.get("key")
                value = ""
                if key:
                    try:
                        payload = json_module.loads(data)
                    except (ValueError, TypeError):
                        payload = None
                    if isinstance(payload, dict) and payload.get(key) is not None:
                        value = str(payload[key])
                await self._open_session(value)
            return "open"
        return None

    def _extract_session_id(self, value: str) -> str:
        """Pick the session id out of a header or event value: ``pattern``'s
        first group when it has one, else its whole match, else the value."""
        value = (value or "").strip()
        if not value:
            return ""
        pattern = (self._session or {}).get("pattern")
        if not pattern:
            return value
        try:
            m = re.search(str(pattern), value)
        except re.error:
            return value
        if not m:
            return ""
        return m.group(1) if m.groups() else m.group(0)

    async def _open_session(self, raw_value: str) -> None:
        """Record the session id and tell the owner once per (re)open. A
        value the pattern cannot read is logged and the stream stays open:
        events still flow, only the arming step is skipped."""
        session_id = self._extract_session_id(raw_value)
        if not session_id:
            if raw_value:
                log.warning(
                    f"[{self._name}] Event stream {self.path}: could not read "
                    f"a session id out of {raw_value!r}"
                )
            return
        if self.session_id is not None:
            return
        self.session_id = session_id
        log.debug(f"[{self._name}] Event stream session {session_id}")
        if self._owner.on_session is not None:
            try:
                result = self._owner.on_session(session_id)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                log.exception(
                    f"[{self._name}] Error in event-stream session callback"
                )

    async def _end_session(self) -> None:
        if self.session_id is None:
            return
        self.session_id = None
        if self._owner.on_session is not None:
            try:
                result = self._owner.on_session(None)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                log.exception(
                    f"[{self._name}] Error in event-stream session callback"
                )

    async def _dispatch(self, data: str) -> None:
        """Hand one event's data to the callback; a callback error must not
        kill the stream (the next event may parse fine)."""
        payload = data.encode("utf-8")
        record_traffic(
            self._traffic_name, RX, payload, channel="sse", meta={"path": self.path},
        )
        try:
            result = self._callback(payload)
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            log.exception(
                f"[{self._name}] Error in event-stream callback"
            )


@dataclass
class HTTPResponse:
    """Lightweight wrapper around an HTTP response."""

    status_code: int
    headers: dict[str, str]
    text: str
    json_data: Any = None
    ok: bool = True

    def __repr__(self) -> str:
        return (
            f"HTTPResponse(status={self.status_code}, ok={self.ok}, "
            f"length={len(self.text)})"
        )


# Default ceiling on a response body. Device responses are untrusted network
# data; without a bound, one huge or runaway response materializes fully in
# memory and can take down the control server. 32 MB clears any realistic
# device API payload (JSON/XML status, EDID dumps, camera snapshots). A driver
# whose device legitimately returns a larger body (a firmware or log export)
# raises it via the ``max_response_bytes`` config key (see BaseDriver.connect).
DEFAULT_MAX_RESPONSE_BYTES = 32 * 1024 * 1024


class HTTPClientTransport:
    """
    Async HTTP/REST client transport for device APIs.

    Provides both high-level methods (get, post, put, delete) and
    compatibility methods (send, send_and_wait) so it works with the
    BaseDriver/ConfigurableDriver transport interface.
    """

    def __init__(
        self,
        base_url: str,
        auth_type: str = "none",
        credentials: dict[str, str] | None = None,
        verify_ssl: bool = True,
        default_headers: dict[str, str] | None = None,
        timeout: float = 10.0,
        name: str | None = None,
        local_address: str | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        inter_command_delay: float = 0.0,
    ):
        """
        Args:
            base_url: Base URL including scheme and port
                      (e.g., "http://192.168.1.100:80" or "https://10.0.0.5").
            auth_type: Authentication method — "none", "basic", "digest",
                       "bearer", or "api_key".
            credentials: Auth credentials dict. Keys depend on auth_type:
                - basic/digest: {"username": "...", "password": "..."}
                - bearer: {"token": "..."}
                - api_key: {"header": "X-API-Key", "key": "..."}
            verify_ssl: Whether to verify SSL certificates. Set to False
                        for self-signed certs (common on AV devices).
            default_headers: Headers sent with every request.
            timeout: Default request timeout in seconds.
            local_address: Optional IP to bind outgoing connections to a
                           specific network adapter.
            max_response_bytes: Ceiling on response body size. Device
                responses are untrusted network data; without a bound, one
                huge or runaway response materializes fully in memory and
                can take down the whole control server. 32 MB clears any
                realistic device API payload (JSON/XML status, EDID dumps,
                camera snapshots) while keeping memory bounded.
            inter_command_delay: Seconds between one request's response and
                the next request. Above 0, requests go one at a time, each
                waiting this long after the previous one finished, as the
                byte-stream transports wait after each write: a device whose
                manual asks for a gap between commands gets it from the end
                of one exchange to the start of the next.
        """
        self.base_url = base_url.rstrip("/")
        self._inter_command_delay = max(float(inter_command_delay or 0), 0.0)
        # Serializes requests while a delay is set; unused at 0, where
        # requests may overlap as they always have.
        self._pace_lock = asyncio.Lock()
        self.auth_type = auth_type
        self.credentials = credentials or {}
        self.verify_ssl = verify_ssl
        self.default_headers = default_headers or {}
        self.timeout = timeout
        self._name = name or base_url
        # The device id requests are recorded under (core/device_traffic.py);
        # an unnamed client records nothing.
        self._traffic_name = name or ""
        self._local_address = local_address
        self.max_response_bytes = max_response_bytes

        self._client: httpx.AsyncClient | None = None
        self._last_response: HTTPResponse | None = None
        self.last_data_received: float = 0.0
        # Last request error string, for the connection-fault classifier.
        self._last_error = ""
        # The exception behind the last failed verify() (see verify_error).
        self._verify_error: BaseException | None = None
        self._verify_status: int | None = None
        # Open event-stream subscriptions (push: {type: sse}); closed with
        # the client so a stream's reconnect loop never runs against a
        # closed session.
        self._event_streams: list[SSEEventStream] = []

    def request_deadline(self) -> float:
        """The longest one request waits for the device before it fails:
        the timeout every request carries (connecting, sending, reading)."""
        return float(self.timeout)

    async def open(self) -> None:
        """Create the httpx.AsyncClient session with configured auth and TLS."""
        if self._client is not None:
            return  # Already open
        self._client = self._new_client()
        log.info(
            f"HTTP client opened: {self.base_url} "
            f"(auth={self.auth_type}, ssl_verify={self.verify_ssl})"
        )

    def _new_client(self) -> httpx.AsyncClient:
        """The session every request goes through: the sign-in, the headers
        every request carries, the certificate check and the timeout, over
        :meth:`_wire`."""
        return httpx.AsyncClient(
            base_url=self.base_url,
            auth=self._build_auth(),
            headers=self._session_headers(),
            verify=self.verify_ssl,
            timeout=httpx.Timeout(self.timeout),
            transport=self._wire(),
            event_hooks=self._traffic_hooks(),
        )

    def _traffic_hooks(self) -> dict[str, list[Callable[..., Awaitable[None]]]]:
        """What records the session's traffic; nothing for an unnamed client."""
        if not self._traffic_name:
            return {}
        return traffic_event_hooks(self._traffic_name, self.credential_headers)

    def _session_headers(self) -> dict[str, str]:
        """The default headers, with an api_key's header or a bearer token's
        Authorization (basic and digest sign in through ``_build_auth``)."""
        headers = dict(self.default_headers)
        for header_name in self.credential_headers:
            headers[header_name] = self.credentials.get("key", "")
        if self.auth_type == "bearer":
            headers["Authorization"] = f"Bearer {self.credentials.get('token', '')}"
        return headers

    @property
    def credential_headers(self) -> tuple[str, ...]:
        """The header an API key goes in, which the traffic view masks by name
        as it masks Authorization; none for any other sign-in."""
        if self.auth_type == "api_key":
            return (self.credentials.get("header", "X-API-Key"),)
        return ()

    def _wire(self) -> httpx.AsyncBaseTransport | None:
        """Where the session's requests go: out through the chosen adapter,
        or past the environment's proxy to a device at a local address; None
        for httpx's own way out."""
        if self._local_address or environment_has_proxy():
            # The rule for both is device_transport's. httpx ignores the
            # client's own `verify` once it is handed a transport, so the
            # transport has to carry it.
            return device_transport(
                self.base_url, local_address=self._local_address, verify=self.verify_ssl,
            )
        return None

    async def close(self) -> None:
        """Close the HTTP session (and any open event streams)."""
        if await self._end_session():
            log.info(f"HTTP client closed: {self.base_url}")

    async def _end_session(self) -> bool:
        """Close the event streams and the session; whether one was open."""
        for stream in list(self._event_streams):
            await stream.close()
        self._event_streams.clear()
        if self._client is None:
            return False
        await self._client.aclose()
        self._client = None
        return True

    def open_event_stream(
        self,
        path: str,
        callback: Callable[[bytes], Any],
        idle_timeout: float = 0.0,
        name: str | None = None,
        session: dict[str, Any] | None = None,
        owner: StreamOwner | None = None,
    ) -> SSEEventStream:
        """Subscribe to a Server-Sent-Events endpoint (``push: {type: sse}``).

        Holds ``GET path`` open with ``Accept: text/event-stream`` on this
        client session (so auth headers/TLS settings apply) and delivers each
        event's data block to ``callback(bytes)`` (sync or async). The stream
        reconnects on its own with exponential backoff; ``await
        handle.close()`` (or closing this transport) stops it. ``session`` is
        the device-session handshake and ``owner`` what the stream tells its
        owner (:class:`SSEEventStream`, :class:`StreamOwner`).

        Raises:
            ConnectionError: If the client is not open.
        """
        if self._client is None:
            raise ConnectionError("HTTP client not open — call open() first")
        # Prune subscriptions closed by their owner so repeated
        # subscribe/unsubscribe cycles on one session don't accumulate.
        self._event_streams = [s for s in self._event_streams if not s._closed]
        stream = SSEEventStream(
            client=self._client,
            path=path,
            callback=callback,
            idle_timeout=idle_timeout,
            connect_timeout=self.timeout,
            name=name or self._name,
            session=session,
            owner=owner,
        )
        self._event_streams.append(stream)
        return stream

    async def verify(self, timeout: float = 5.0) -> bool:
        """Verify the remote HTTP device is reachable with a HEAD request.

        Any answer means reachable, a refusal included. What a refusal says
        about the login is the driver's credential check to decide, so the
        answer's status is kept for it (:attr:`verify_status`).

        The check has a connection of its own, closed with its answer. Some
        devices answer it with an error and close without saying so, and a
        request sent in that moment on the same connection failed as "Server
        disconnected without sending a response.", though the device answers
        it on another. Sending such a request again is not the way out: the
        device may have acted on the first one, and a toggle would go twice.

        The device's traffic shows the check and its answer; a check nothing
        answers adds nothing to it."""
        self._verify_error = None
        self._verify_status = None
        if self._client is None:
            return False
        try:
            response = await self._client.head(
                "/", timeout=timeout, headers={"Connection": "close"},
                extensions={_KIND: _CONNECT_CHECK},
            )
            self._verify_status = response.status_code
            return True
        except Exception as e:
            # Keep the underlying cause so the connection-fault classifier can
            # tell "refused" / "unreachable" apart from a generic verify miss.
            self._last_error = str(e) or type(e).__name__
            self._verify_error = e
            return False

    @property
    def connected(self) -> bool:
        """HTTP is 'connected' if the client session exists."""
        return self._client is not None

    @property
    def last_error(self) -> str:
        """Last request error string (for the connection-fault classifier)."""
        return self._last_error

    @property
    def verify_error(self) -> BaseException | None:
        """The exception behind the last failed :meth:`verify`, or None.

        Its text is not enough: httpx says "All connection attempts failed"
        for a refused port, and the refusal itself is only in the exception's
        cause chain, which is what the classifier reads.
        """
        return self._verify_error

    @property
    def verify_status(self) -> int | None:
        """The status the last :meth:`verify` was answered with, or None."""
        return self._verify_status

    @property
    def last_response(self) -> HTTPResponse | None:
        """The most recent response from send() or send_and_wait()."""
        return self._last_response

    # --- High-level request methods ---

    async def get(
        self, path: str, params: dict[str, Any] | None = None
    ) -> HTTPResponse:
        """HTTP GET request."""
        return await self.request("GET", path, params=params)

    async def post(
        self,
        path: str,
        body: Any = None,
        form_data: dict[str, str] | None = None,
    ) -> HTTPResponse:
        """HTTP POST with JSON body or form-encoded data."""
        return await self.request(
            "POST", path, json_body=body, form_data=form_data
        )

    async def put(self, path: str, body: Any = None) -> HTTPResponse:
        """HTTP PUT with JSON body."""
        return await self.request("PUT", path, json_body=body)

    async def delete(self, path: str) -> HTTPResponse:
        """HTTP DELETE request."""
        return await self.request("DELETE", path)

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        form_data: dict[str, str] | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | float | None = None,
    ) -> HTTPResponse:
        """
        Generic HTTP request.

        Args:
            method: HTTP method (GET, POST, PUT, DELETE, PATCH, etc.).
            path: URL path relative to base_url (e.g., "/api/status").
            params: Query parameters.
            json_body: JSON-serializable body (sets Content-Type: application/json).
            form_data: Form-encoded body (sets Content-Type: application/x-www-form-urlencoded).
            content: Raw bytes body.
            headers: Additional headers for this request only.
            timeout: Per-request timeout override; None uses the client default.

        Returns:
            HTTPResponse with status, headers, text, and parsed JSON if applicable.

        Raises:
            ConnectionError: If the client is not open.
            httpx.TimeoutException: If the request times out.
            httpx.ConnectError: If connection to the device fails.
            ValueError: If the response body exceeds max_response_bytes.

        With an ``inter_command_delay``, requests go one at a time and the
        next starts that long after this one finished, failed or not; a
        command sent meanwhile waits behind at most the one in flight.
        """
        args = (method, path, params, json_body, form_data, content, headers, timeout)
        delay = self._inter_command_delay
        if delay <= 0:
            return await self._exchange(*args)
        async with self._pace_lock:
            try:
                result = await self._exchange(*args)
            except asyncio.CancelledError:
                raise
            except BaseException:
                await sleep_at_least(delay)
                raise
            await sleep_at_least(delay)
            return result

    async def _exchange(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None,
        json_body: Any,
        form_data: dict[str, str] | None,
        content: bytes | None,
        headers: dict[str, str] | None,
        timeout: httpx.Timeout | float | None,
    ) -> HTTPResponse:
        """One request and its response, unpaced (see request())."""
        if self._client is None:
            raise ConnectionError("HTTP client not open — call open() first")

        method = method.upper()
        path = target = rooted(path)

        try:
            # Stream the response so the body can be bounded: device
            # responses are untrusted, and a non-streaming read would
            # materialize an arbitrarily large body before we could check.
            req = self._client.build_request(
                method,
                path,
                params=params,
                json=json_body,
                data=form_data,
                content=content,
                headers=headers,
                **({"timeout": timeout} if timeout is not None else {}),
            )
            target = request_target(req, path)
            response = await self._client.send(req, stream=True)
            try:
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > self.max_response_bytes:
                    msg = (
                        f"Response from {path} too large: {declared} bytes "
                        f"(limit {self.max_response_bytes})"
                    )
                    self._last_error = msg
                    raise ValueError(msg)
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > self.max_response_bytes:
                        msg = (
                            f"Response from {path} too large: exceeded "
                            f"{self.max_response_bytes} bytes"
                        )
                        self._last_error = msg
                        raise ValueError(msg)
                    chunks.append(chunk)
                body = b"".join(chunks)
            finally:
                await response.aclose()

            try:
                text = body.decode(response.encoding or "utf-8", errors="replace")
            except LookupError:
                # Device sent a bogus charset in Content-Type
                text = body.decode("utf-8", errors="replace")

            # Parse JSON if content type indicates it
            json_data = None
            content_type = response.headers.get("content-type", "")
            if "json" in content_type or "javascript" in content_type:
                try:
                    json_data = json_module.loads(text)
                except (json_module.JSONDecodeError, ValueError):
                    pass

            result = HTTPResponse(
                status_code=response.status_code,
                headers=dict(response.headers),
                text=text,
                json_data=json_data,
                ok=response.is_success,
            )

            self.last_data_received = time.monotonic()
            # Debug, like a TCP device's TX and RX: a device that polls makes
            # several requests every interval, and at info they filled the
            # system log and the Dashboard's Recent Activity. Every exchange
            # is in the device's traffic recording (_traffic_hooks).
            log.debug(
                f"[{self._name}] {method} {path} -> {result.status_code}"
            )
            return result

        except httpx.TimeoutException as e:
            # ConnectTimeout/ReadTimeout often stringify empty; fall back to the
            # class name so the classifier still sees a "timeout" signal.
            self._last_error = str(e) or type(e).__name__
            log.warning(f"HTTP {method} {path} timeout: {e}")
            self._record_failure(method, target, self._last_error)
            raise
        except httpx.ConnectError as e:
            self._last_error = str(e) or type(e).__name__
            log.error(f"HTTP {method} {path} connection error: {e}")
            self._record_failure(method, target, self._last_error)
            raise ConnectionError(
                f"Failed to connect to {self.base_url}{path}: {e}"
            ) from e
        except httpx.HTTPError as e:
            self._last_error = str(e) or type(e).__name__
            log.error(f"HTTP {method} {path} error: {e}")
            self._record_failure(method, target, self._last_error)
            raise
        except ValueError as e:
            # The response-size ceiling above.
            self._record_failure(method, target, str(e))
            raise

    def _record_failure(self, method: str, target: str, error: str) -> None:
        """A request that failed: an empty entry saying why."""
        record_traffic(
            self._traffic_name, RX, b"", channel="http",
            meta={"method": method, "target": target, "error": error},
        )

    # --- Compatibility with BaseDriver/ConfigurableDriver transport interface ---

    async def send(
        self, data: bytes, *, timeout: httpx.Timeout | float | None = None
    ) -> HTTPResponse:
        """
        Compatibility method for the transport interface.

        Sends ``data`` as one HTTP text line (``"GET /path"``,
        ``"POST /path {json_body}"``, ``"/path"`` for a GET), read by
        ``transport/http_line``, the one reading of a line.

        Returns the response (also kept in the last_response property).
        """
        line = read_http_line(data.decode("utf-8", errors="replace"))
        result = await self.send_request(line, timeout=timeout)
        self._last_response = result
        return result

    async def send_request(
        self, line: HttpLine, *, timeout: httpx.Timeout | float | None = None
    ) -> HTTPResponse:
        """A request already read (``HttpLine``): its method, path and body,
        the body as JSON when it parses, else as its text; the response."""
        json_body, content = body_parts(line.body) if line.body else (None, None)
        return await self.request(
            line.method, line.path, json_body=json_body, content=content, timeout=timeout,
        )

    async def send_and_wait(self, data: bytes, timeout: float = 5.0) -> bytes:
        """
        Send a request and return the response body as bytes.

        For HTTP, every request is inherently a send-and-wait, so this
        is straightforward — send the request and return the response text.

        The timeout rides the request as a per-call argument rather than
        shared transport state, so overlapping calls on one device (a poll
        racing a command) can't leak one call's timeout into the other's
        request.
        """
        req_timeout = httpx.Timeout(timeout) if timeout != self.timeout else None
        result = await self.send(data, timeout=req_timeout)
        return result.text.encode("utf-8")

    # --- Internal helpers ---

    def _build_auth(self) -> httpx.Auth | None:
        """Build httpx auth object from auth_type and credentials."""
        if self.auth_type == "basic":
            username = self.credentials.get("username", "")
            password = self.credentials.get("password", "")
            return httpx.BasicAuth(username, password)
        elif self.auth_type == "digest":
            username = self.credentials.get("username", "")
            password = self.credentials.get("password", "")
            return httpx.DigestAuth(username, password)
        # bearer and api_key are handled via headers in open()
        return None
