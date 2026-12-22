"""
OpenAVC inbound TCP listener registry — shared dial-back sockets for driver
push notifications (``push: {type: tcp_listener}``).

Some devices (notably PTZ cameras) push state changes by dialing OUT to a
TCP port the controller registered with them, instead of sending frames on
the established control connection. Several device instances — and several
driver types — can share one inbound port, so listeners are shared:

- One TCP server per **port**, opened by the first subscriber and closed by
  the last (refcounted). Bound to all interfaces so the device can reach it
  on whichever address it recorded at registration. Port ``0`` binds an
  OS-assigned ephemeral port on IPv4 (never shared — each such subscription
  gets its own listener); the subscription's ``port`` reports the actual
  bound port.
- Incoming connections are demultiplexed by **source IP**: a subscription
  names its device's host and only receives data from connections that host
  opened, so two cameras dialing the same port each feed their own driver
  instance. A connection from an address no subscription claims is closed
  immediately. A subscription whose host is loopback (the simulator redirect
  points devices at 127.0.0.1) matches loopback plus any local interface
  address — the simulator's dial-outs may leave through a real interface.
- Each subscription owns a **frame parser factory**: devices in this shape
  typically push binary containers (see ``StructFrameParser``), and framing
  state is per-connection, so a fresh parser instance is created for every
  (connection, subscription) pairing. Without a factory, each read chunk is
  delivered as-is.
- A device may dial once and **hold the connection**, so what arrives goes to
  the subscriptions there are when it arrives, not those there were when the
  device dialed: a driver that reconnects subscribes again, and the device
  has no reason to dial again. That holds when the port's only subscriber
  reconnects too, which closes the server and opens another: closing a server
  leaves its connections up. Bytes that arrive with no subscription to take
  them are dropped and the connection is kept. On port ``0`` a new
  subscription has a port of its own, which the driver registers with the
  device again.

A port that can't be bound (in use by another process) is not fatal: the
driver stays connected and polling covers the device; the warning names the
gap. All calls must run on the event loop thread.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable

from openavc.core.device_traffic import RX, record_traffic
from openavc.transport.frame_parsers import FrameParser
from openavc.transport.handler_runs import HandlerRuns
from openavc.transport.multicast_listener import resolve_source_ips
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger

log = get_logger(__name__)

# Per-connection read chunk size. Dial-back notification frames are small
# (Panasonic caps payloads at 504 bytes); 4 KB keeps reads cheap.
_READ_CHUNK = 4096


_log_task_exception = failure_logger(log, "Unhandled exception in TCP push callback")


class TcpListenerSubscription:
    """Handle returned by :func:`subscribe`; ``close()`` detaches it."""

    def __init__(
        self,
        listener: "_PortListener",
        source_ips: set[str],
        callback: Callable[[bytes, tuple[str, int]], Any],
        frame_parser_factory: Callable[[], FrameParser | None] | None,
        name: str,
    ) -> None:
        self._listener = listener
        # The exact source addresses this subscription accepts.
        self._source_ips = source_ips
        self._callback = callback
        self._frame_parser_factory = frame_parser_factory
        self.name = name
        self._closed = False
        # This device's handler runs, one frame at a time in arrival order;
        # another device on the same port keeps its own (handler_runs).
        self._handler_runs = HandlerRuns(_log_task_exception)

    @property
    def port(self) -> int:
        """The actual bound port (resolves port-0 ephemeral binds)."""
        return self._listener.port

    def matches_source(self, src_ip: str) -> bool:
        # No accepted set means no accepted dialer. An unresolvable device
        # host must never read as "accept the whole segment".
        if not self._source_ips:
            return False
        if src_ip in self._source_ips:
            return True
        # A loopback-host subscription accepts the whole loopback net: the
        # exact source address of a local dial-out varies by OS.
        return "127.0.0.1" in self._source_ips and src_ip.startswith("127.")

    def new_parser(self) -> FrameParser | None:
        if self._frame_parser_factory is None:
            return None
        try:
            parser = self._frame_parser_factory()
        except Exception:
            log.exception("[%s] Push frame-parser factory failed", self.name)
            return None
        if parser is not None:
            # Attribute overflow warnings to this subscription (see TCPTransport).
            parser.device_label = self.name
        return parser

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # This device's handler runs still to come end with it.
        self._handler_runs.close()
        await _registry.unsubscribe(self)


#: One connection's parsers, by the subscription each frames for.
_Parsers = dict[TcpListenerSubscription, FrameParser | None]


class _PortListener:
    """One shared TCP server for a port, refcounted by subscription."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.server: asyncio.Server | None = None
        self.subscriptions: list[TcpListenerSubscription] = []

    async def open(self) -> None:
        # A fixed port is bound on every address family. Port 0 binds IPv4
        # only: the wildcard host opens one socket per family, each family
        # draws its own ephemeral port, and the sockets come back in no fixed
        # order, so the port read back below could be the IPv6 socket's and an
        # IPv4 device told to dial it would be refused. Nothing is lost by
        # leaving IPv6 out: resolve_source_ips resolves a device host as IPv4.
        host = "" if self.port else "0.0.0.0"
        self.server = await asyncio.start_server(
            self._handle_connection, host, self.port
        )
        if self.server.sockets:
            # Resolve an ephemeral bind (port 0) to the OS-assigned port.
            self.port = self.server.sockets[0].getsockname()[1]
        log.debug("TCP push listener opened on port %d", self.port)

    async def _handle_connection(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        peer = writer.get_extra_info("peername") or ("?", 0)
        src_ip = str(peer[0])
        if not _registry.subscribers(self.port, src_ip):
            log.debug(
                "TCP push connection from unmatched source %s on port %d "
                "closed",
                src_ip,
                self.port,
            )
            writer.close()
            return
        parsers: _Parsers = {}
        try:
            while True:
                data = await reader.read(_READ_CHUNK)
                if not data:
                    break
                parsers = self._feed(data, peer, parsers)
        except (ConnectionError, OSError) as exc:
            log.debug(
                "TCP push connection from %s on port %d dropped: %s",
                src_ip,
                self.port,
                exc,
            )
        finally:
            writer.close()

    def _feed(self, data: bytes, peer: tuple[str, int], parsers: _Parsers) -> _Parsers:
        """Hand what one connection sent to every subscription that takes it
        now, each through its own parser: framing state is per-connection and
        per-driver. Returns the parsers to read the connection's next bytes
        with, a closed subscription's left out."""
        current = {
            sub: parsers[sub] if sub in parsers else sub.new_parser()
            for sub in _registry.subscribers(self.port, str(peer[0]))
        }
        for sub, parser in current.items():
            for frame in parser.feed(data) if parser else [data]:
                self._dispatch(sub, frame, peer)
        return current

    def _dispatch(
        self,
        sub: TcpListenerSubscription,
        frame: bytes,
        addr: tuple[str, int],
    ) -> None:
        record_traffic(
            sub.name, RX, frame, channel="tcp_listener",
            meta={"peer": f"{addr[0]}:{addr[1]}", "port": self.port},
        )
        try:
            sub._handler_runs.run(sub._callback(frame, addr))
        except Exception:
            log.exception("[%s] Error in TCP push callback", sub.name)

    def remove(self, sub: TcpListenerSubscription) -> None:
        """Detach one subscription (registry lock held by the caller)."""
        if sub in self.subscriptions:
            self.subscriptions.remove(sub)

    def close_server(self) -> None:
        if self.server is not None:
            self.server.close()
            self.server = None
        log.debug("TCP push listener on port %d closed", self.port)


class _Registry:
    """Process-wide port-listener registry (single event loop)."""

    def __init__(self) -> None:
        self._listeners: dict[int, _PortListener] = {}
        self._lock = asyncio.Lock()

    async def subscribe(
        self,
        port: int,
        source_ip: str,
        callback: Callable[[bytes, tuple[str, int]], Any],
        name: str,
        frame_parser_factory: Callable[[], FrameParser | None] | None = None,
    ) -> TcpListenerSubscription:
        async with self._lock:
            # Port 0 is an ephemeral bind: always a fresh listener, keyed by
            # the port the OS actually assigned.
            listener = self._listeners.get(port) if port else None
            if listener is None or listener.server is None:
                listener = _PortListener(port)
                await listener.open()
                self._listeners[listener.port] = listener

            source_ips = await resolve_source_ips(source_ip, name)
            sub = TcpListenerSubscription(
                listener, source_ips, callback, frame_parser_factory, name
            )
            listener.subscriptions.append(sub)
            return sub

    async def unsubscribe(self, sub: TcpListenerSubscription) -> None:
        # Same lock as subscribe, so a teardown can't race a new subscription
        # onto a server that is being closed.
        async with self._lock:
            listener = sub._listener
            listener.remove(sub)
            if not listener.subscriptions:
                if self._listeners.get(listener.port) is listener:
                    del self._listeners[listener.port]
                listener.close_server()

    def subscribers(self, port: int, src_ip: str) -> list[TcpListenerSubscription]:
        """The subscriptions a connection from ``src_ip`` on ``port`` feeds
        now, whichever listener accepted it."""
        listener = self._listeners.get(port)
        if listener is None:
            return []
        return [
            sub for sub in listener.subscriptions
            if not sub._closed and sub.matches_source(src_ip)
        ]

    async def close_all(self) -> None:
        """Tear down every listener (tests / shutdown)."""
        async with self._lock:
            for listener in list(self._listeners.values()):
                for sub in list(listener.subscriptions):
                    sub._closed = True
                    sub._handler_runs.close()
                listener.subscriptions.clear()
                listener.close_server()
            self._listeners.clear()


_registry = _Registry()


async def subscribe(
    port: int,
    source_ip: str,
    callback: Callable[[bytes, tuple[str, int]], Any],
    name: str,
    frame_parser_factory: Callable[[], FrameParser | None] | None = None,
) -> TcpListenerSubscription:
    """Listen on ``port`` and deliver frames from connections ``source_ip`` opens.

    Returns a handle; ``await handle.close()`` detaches it (the shared server
    is closed when the last subscriber leaves). ``port=0`` binds an ephemeral
    port — read the actual one from ``handle.port``. Each connection's bytes
    run through a fresh parser from ``frame_parser_factory`` (or arrive as raw
    read chunks without one); the callback receives
    ``(frame, (src_ip, src_port))`` and may be sync or async.
    """
    return await _registry.subscribe(
        port, source_ip, callback, name, frame_parser_factory
    )


async def close_all() -> None:
    """Tear down every shared listener (used by tests and engine shutdown)."""
    await _registry.close_all()
