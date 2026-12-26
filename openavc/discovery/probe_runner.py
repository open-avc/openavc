"""Driver-declared probe runners.

The discovery schema lets a driver declare a UDP broadcast probe or a
TCP active probe in YAML — port, send bytes, response_match, and
optional extract rules. This module is the runtime executor: given
a parsed ``CustomProbeSpec``, send the probe, listen for replies,
match them, and emit ``Evidence`` records the deterministic matcher
already understands (``KIND_BROADCAST`` / ``KIND_ACTIVE_PROBE``).

Network safety
--------------
Every socket binds to the configured ``source_ip`` (control adapter)
so on multi-homed hosts the probe leaves through the right NIC and
replies route back the same way. This is non-negotiable: the runner
refuses to send if it can't bind. The one exception is a UDP probe's
``reply_port`` listener, which must bind the wildcard address to hear a
broadcast at all (``_ReplyPortListener``) and so keeps only the replies
its scan's scope covers.

A ``RateLimiter`` paces the sends at 10 a second: the UDP broadcast
runner acquires before each ``sendto`` and the TCP active runner before
each connect. A scan hands every UDP probe one limiter, because a
broadcast reaches the whole subnet, and each device's TCP probes one of
their own, because a connection reaches only that device; how many ports
it probes at once is ``scan_budget.PROBE_PORTS_AT_ONCE``. The runner
does not retry — a missed reply is silently a missed reply, which is
the right behavior for a discovery probe.

Observations
------------
A scan keeps only the replies that matched, as ``Evidence``. The
``observe_*`` runners also return a ``ProbeObservation`` for every exchange,
matched or not: the bytes sent and received, the certificate subject, the
``then:`` step, the timing, and why nothing came back when nothing did. A
single-device check needs the misses as much as the matches (a probe that
nearly matched is how a driver's fingerprint gets corrected). The ``run_*``
runners the scan calls are thin wrappers that return only the evidence.
``observe_tcp_probe_on_greeting`` judges a probe that only listens on a
greeting the check already read, without connecting again.

One port at a time
------------------
A scan runs a port's TCP checks through ``observe_port_probes``: it holds the
port (``PortGuard.hold``) and reads what the port says when connected to,
judges every check that only listens on that greeting, and then runs the
checks that send, one after another. When the greeting asks for a login
(``port_guard.is_login_prompt``), a check that sends runs only if what it
looks for is that prompt (``expects_greeting``); the rest are recorded as not
sent. A port a connected project device holds gets nothing at all.
``port_probe_seconds`` is the longest that routine can take, for the budget.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import ssl
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from openavc.discovery.certificates import (
    certificate_match_text,
    discovery_tls_context,
    read_peer_certificate,
)
from openavc.discovery.hints import (
    CustomProbeSpec,
    ExtractRule,
    ProbeFollowUp,
    describe_response_match,
)
from openavc.drivers.discovery_hint import (
    RESERVED_EXTRACT_KEYS,
    ResponseMatch,
    extract_values,
    reply_matches,
)
from openavc.discovery import answer_ports
from openavc.discovery.multicast import set_shared_port_reuse
from openavc.discovery.port_guard import (
    HOW_CONNECTED,
    HOW_GREETING,
    HOW_IN_USE,
    HOW_LOGIN_PROMPT,
    PortCheck,
    PortGuard,
    is_login_prompt,
)
from openavc.discovery.port_scanner import PortGreeting, read_greeting
from openavc.discovery.result import Evidence
from openavc.discovery.telnet_options import OptionRefusal, strip_negotiation
from openavc.discovery.tier_matcher import (
    evidence_active_probe,
    evidence_broadcast,
)

log = logging.getLogger("discovery.probe_runner")


# Hard cap on bytes read from a probe response. UDP datagrams that
# exceed this get truncated; TCP responses past this byte count are
# discarded. Real AV discovery responses fit easily in 4096 bytes.
_MAX_RESPONSE_BYTES = 4096

# Flood guard for the UDP broadcast probe. A hostile peer on the subnet can
# answer a broadcast probe from spoofed source addresses, and every distinct
# matching source costs a results entry -> a DiscoveredDevice -> a WebSocket
# fan-out in phase 8. No real site answers a single probe from anywhere near
# this many hosts; past the cap, new sources are dropped (already-seen ones
# are deduped away anyway). Mirrors amx_ddp_scanner.MAX_BEACON_SOURCES.
_MAX_PROBE_RESPONDERS = 512

# Quiet-gap timeout for the TCP active-probe accumulation loop. A device
# may send its identifying banner in a later TCP segment than the first
# (telnet controllers emit IAC negotiation in its own segment ahead of the
# welcome line; SSH/banner protocols are similar). We keep reading while
# data is actively arriving and stop the first time the peer goes silent
# for this long — so a multi-segment banner lands, while a non-matching
# host that sends one chunk and waits is released promptly instead of
# sitting through the whole probe budget. 1.5s matches the validated
# inter-segment margin the Python banner-grab companions already use.
_PROBE_READ_QUIET_SECONDS = 1.5


# ``tls: true`` probes connect with discovery's permissive context: a device
# is not trusted yet and usually presents a self-signed certificate.
_PROBE_TLS_CONTEXT = discovery_tls_context()


def _bytes_view(data: bytes) -> dict[str, str]:
    """Raw bytes as both hex and text, the way a report shows them."""
    return {"hex": data.hex(), "text": data.decode("latin-1", errors="replace")}


def _connect_error(exc: BaseException) -> str:
    """A short, stable reason a probe never got to exchange anything."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "timeout"
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, ssl.SSLError):
        return f"tls: {exc}"
    return str(exc) or type(exc).__name__


# Why an exchange did not match (``ProbeObservation.miss``), in the order the
# runner checks: a later reason means the exchange got further.
MISS_NOT_SENT = "not_sent"          # a UDP probe could not be sent at all
MISS_CONNECT = "connect"            # the TCP connection failed; ``error`` says how
MISS_NO_REPLY = "no_reply"          # sent (or connected), and nothing came back
MISS_REPLY = "reply"                # a reply came back and the matcher rejected it
MISS_CERT_SUBJECT = "cert_subject"  # the certificate subject did not match
MISS_FOLLOW_UP = "follow_up"        # the first exchange matched and the ``then:`` step did not
MISS_LOGIN_PROMPT = "login_prompt"  # not sent: the port asked for a login (``observe_port_probes``)
MISS_IN_USE = "in_use"              # not sent: a connected project device holds the port


@dataclass
class ProbeObservation:
    """One probe exchange as it happened, whether or not it matched.

    ``target`` is the host a TCP probe connected to, or the host a UDP reply
    came from. ``sent_to`` lists every address a UDP probe went to (a
    directed broadcast, or unicast hosts); a UDP probe nothing answered is
    one observation with an empty ``target`` and ``error`` ``"no reply"``.
    ``error`` says why no exchange happened (``refused``, ``timeout``,
    ``tls: ...``) or why one broke off; the bytes read before a break are
    kept. ``miss`` is the runner's own reason an exchange did not match (one
    of the ``MISS_*`` values; empty on a match). Times are milliseconds from
    the connect or send.
    """

    probe_id: str
    kind: str                      # "tcp" or "udp"
    port: int
    target: str
    sent: bytes = b""
    sent_to: tuple[str, ...] = ()
    reply: bytes = b""
    error: str = ""
    tls: bool = False
    cert_subject: str = ""
    certificate: dict[str, Any] | None = None
    follow_up_sent: bytes = b""
    follow_up_reply: bytes = b""
    follow_up_ok: bool | None = None
    started_at: float = field(default_factory=time.time)
    connect_ms: float | None = None
    first_reply_ms: float | None = None
    elapsed_ms: float | None = None
    matched: bool = False
    miss: str = ""
    evidence: Evidence | None = None
    # Judged on a greeting already read from the port, with no connection of
    # its own (``observe_tcp_probe_on_greeting``).
    from_greeting: bool = False
    # A UDP probe with a ``reply_port`` that could not listen there (another
    # program holds the port), so it was never sent. ``error`` says the same
    # in a sentence; this is the reason alone, for the scan's warning.
    reply_port_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "probe_id": self.probe_id,
            "kind": self.kind,
            "port": self.port,
            "target": self.target,
            "sent": _bytes_view(self.sent),
            "reply": _bytes_view(self.reply),
            "error": self.error,
            "matched": self.matched,
            "miss": self.miss,
            "started_at": self.started_at,
            "connect_ms": self.connect_ms,
            "first_reply_ms": self.first_reply_ms,
            "elapsed_ms": self.elapsed_ms,
        }
        if self.sent_to:
            out["sent_to"] = list(self.sent_to)
        if self.from_greeting:
            out["from_greeting"] = True
        if self.tls:
            out["tls"] = True
            out["cert_subject"] = self.cert_subject
            out["certificate"] = self.certificate
        if self.follow_up_sent or self.follow_up_ok is not None:
            out["follow_up"] = {
                "sent": _bytes_view(self.follow_up_sent),
                "reply": _bytes_view(self.follow_up_reply),
                "ok": self.follow_up_ok,
            }
        return out


class RateLimiter:
    """Async token-bucket-style limiter, ``rate`` calls per second.

    One instance shared by every probe that reaches the same place (the
    subnet for UDP, one device for TCP) keeps the send rate there bounded
    even when many drivers contribute custom probes.
    """

    def __init__(self, rate_per_sec: float) -> None:
        if rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be positive")
        self._interval = 1.0 / rate_per_sec
        self._lock = asyncio.Lock()
        self._next_slot = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            loop = asyncio.get_event_loop()
            now = loop.time()
            wait = self._next_slot - now
            if wait > 0:
                await asyncio.sleep(wait)
                now = loop.time()
            self._next_slot = max(self._next_slot, now) + self._interval


# ---------------------------------------------------------------------------
# Match + extract helpers
# ---------------------------------------------------------------------------


def _driver_supplied(rules: tuple[ExtractRule, ...]) -> list[str] | None:
    """The reserved fields a rule sets to a literal (``extract_manufacturer``):
    the driver's word, not the device's. None when there are none."""
    keys = sorted({
        rule.field_name for rule in rules
        if rule.value is not None and rule.field_name in RESERVED_EXTRACT_KEYS
    })
    return keys or None


# ---------------------------------------------------------------------------
# UDP broadcast probe runner
# ---------------------------------------------------------------------------


class ReplyPortUnavailable(Exception):
    """A UDP probe's ``reply_port`` could not be listened on, so it never ran.

    Raised by ``run_udp_broadcast_probe`` (the scan's runner) so the scan can
    say which port and why; ``observe_udp_probe`` reports the same as an
    observation instead.
    """

    def __init__(self, port: int, reason: str) -> None:
        super().__init__(f"could not listen on UDP port {port}: {reason}")
        self.port = port
        self.reason = reason


# How many datagrams a reply-port subscriber may have waiting before more are
# dropped. Far above any real answer burst; it bounds a flood, the way
# _MAX_PROBE_RESPONDERS bounds the responders kept.
_REPLY_QUEUE_LIMIT = 4096


class _ReplyPortListener:
    """One socket on a fixed reply port, shared by every probe that names it.

    Some devices answer a discovery broadcast by broadcasting to a fixed port
    rather than to the port the probe came from, so the answer has to be
    heard on that port. The socket binds the WILDCARD address, not the
    control adapter's: Linux delivers no broadcast to a socket bound to a
    unicast address (the reason the mDNS, SSDP and DDP listeners bind
    ``("", port)`` too). A wildcard socket hears every network this computer
    is on, so each probe keeps only the replies its scan's scope covers
    (``accept_from``).

    Two probes naming one port share this socket and each gets every
    datagram: a second bind of the same port under SO_REUSEADDR splits or
    duplicates traffic differently on each OS. Opening it is synchronous, so
    two probes starting together cannot both open one.
    """

    def __init__(self, port: int, sock: socket.socket) -> None:
        self.port = port
        self.sock = sock
        self.subscribers: set[asyncio.Queue] = set()
        self.reader: asyncio.Task | None = None

    def _recv(self) -> tuple[bytes, Any]:
        self.sock.settimeout(0.5)
        return self.sock.recvfrom(_MAX_RESPONSE_BYTES)

    async def read(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            try:
                data, addr = await loop.run_in_executor(None, self._recv)
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return
            for queue in list(self.subscribers):
                try:
                    queue.put_nowait((bytes(data), addr[0]))
                except asyncio.QueueFull:
                    pass

    def close(self) -> None:
        if self.reader is not None:
            self.reader.cancel()
        # shutdown wakes the executor thread parked in recvfrom; close alone
        # does not (see AMXDDPScanner._close_socket).
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


_reply_listeners: dict[int, _ReplyPortListener] = {}


def _join_reply_port(port: int) -> asyncio.Queue:
    """Subscribe to ``port``'s shared listener, opening it if it is not open.

    Raises ``OSError`` when the port cannot be bound (another program holds
    it without sharing).
    """
    listener = _reply_listeners.get(port)
    if listener is None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            set_shared_port_reuse(sock)
            sock.bind(("", port))
        except OSError:
            sock.close()
            raise
        listener = _ReplyPortListener(port, sock)
        _reply_listeners[port] = listener
        listener.reader = asyncio.get_running_loop().create_task(listener.read())
    queue: asyncio.Queue = asyncio.Queue(maxsize=_REPLY_QUEUE_LIMIT)
    listener.subscribers.add(queue)
    return queue


def _leave_reply_port(port: int, queue: asyncio.Queue) -> None:
    """Unsubscribe; the last one out closes the port's socket."""
    listener = _reply_listeners.get(port)
    if listener is None:
        return
    listener.subscribers.discard(queue)
    if not listener.subscribers:
        del _reply_listeners[port]
        listener.close()


def _make_udp_socket(source_ip: str, *, broadcast: bool) -> socket.socket | None:
    """Create a UDP socket bound to ``source_ip`` on one of the scan's answer
    ports (``answer_ports.bind``), which a host firewall is opened for: an
    answer to a broadcast is let through only to a port opened for it.

    Source-IP binding is non-negotiable: without it the kernel may
    pick the wrong adapter on multi-homed hosts. Returns ``None`` if
    the socket can't be bound; the caller logs and skips the probe.
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        if broadcast:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        answer_ports.bind(sock, source_ip)
        sock.setblocking(False)
        return sock
    except OSError as exc:
        log.warning(
            "probe_runner: could not create UDP socket bound to %r: %s",
            source_ip, exc,
        )
        return None


async def run_udp_broadcast_probe(
    spec: CustomProbeSpec,
    *,
    targets: Sequence[str],
    source_ip: str,
    rate_limiter: RateLimiter,
    accept_from: Callable[[str], bool] | None = None,
) -> dict[str, Evidence]:
    """Send ``spec.send`` to each target, collect matching replies.

    Returns a dict keyed by responder IP -> ``Evidence``. Targets
    typically include the directed broadcast addresses for each
    subnet, but unicast IPs are also valid (some firmware ignores
    broadcast and only answers per-host probes).

    The runner binds to ``source_ip`` and acquires from
    ``rate_limiter`` before each send. ``observe_udp_probe`` is the same
    run with every reply kept. Raises ``ReplyPortUnavailable`` when the
    probe's ``reply_port`` could not be listened on, so it never ran.
    """
    observations = await observe_udp_probe(
        spec, targets=targets, source_ip=source_ip, rate_limiter=rate_limiter,
        accept_from=accept_from,
    )
    for obs in observations:
        if obs.reply_port_error and spec.reply_port is not None:
            raise ReplyPortUnavailable(spec.reply_port, obs.reply_port_error)
    return {
        obs.target: obs.evidence
        for obs in observations
        if obs.evidence is not None
    }


async def observe_udp_probe(
    spec: CustomProbeSpec,
    *,
    targets: Sequence[str],
    source_ip: str,
    rate_limiter: RateLimiter,
    accept_from: Callable[[str], bool] | None = None,
) -> list[ProbeObservation]:
    """``run_udp_broadcast_probe``, returning every reply as an observation.

    One observation per datagram received, matched or not, with its raw
    bytes and arrival time. The first matching datagram from each responder
    carries the ``Evidence`` a scan keeps (one record per device per probe,
    as a scan has always kept). A probe nothing answered comes back as one
    observation with ``error`` ``"no reply"`` (or why it could not be sent).

    With a ``reply_port`` the answer is read from that port's shared
    listener (``_ReplyPortListener``), opened before anything is sent, and
    the probe is not sent at all when the port cannot be listened on.
    ``accept_from`` is asked of each reply's sender (a scan's
    ``ScanScope.covers``): a reply it refuses is dropped unseen.
    """
    if spec.kind != "udp":
        raise ValueError(f"run_udp_broadcast_probe got non-udp spec: {spec.kind!r}")
    if not targets:
        return []

    sent_to = tuple(targets)
    observations: list[ProbeObservation] = []

    def _nothing(error: str, miss: str) -> list[ProbeObservation]:
        return [ProbeObservation(
            probe_id=spec.probe_id, kind="udp", port=spec.port, target="",
            sent=spec.send if miss != MISS_NOT_SENT else b"", sent_to=sent_to,
            error=error, miss=miss,
        )]

    replies: asyncio.Queue | None = None
    if spec.reply_port is not None:
        # Listening first: a device on the same switch can answer in well
        # under a millisecond.
        try:
            replies = _join_reply_port(spec.reply_port)
        except OSError as exc:
            reason = str(exc) or type(exc).__name__
            log.warning(
                "probe_runner: %s could not listen on UDP port %d: %s",
                spec.probe_id, spec.reply_port, reason,
            )
            [nothing] = _nothing(
                f"could not listen on UDP port {spec.reply_port} for the answer: {reason}",
                MISS_NOT_SENT,
            )
            nothing.reply_port_error = reason
            return [nothing]

    sock = _make_udp_socket(source_ip, broadcast=True)
    if sock is None:
        if replies is not None and spec.reply_port is not None:
            _leave_reply_port(spec.reply_port, replies)
        return _nothing(
            f"could not bind a socket to {source_ip or 'any address'}", MISS_NOT_SENT,
        )

    matched_from: set[str] = set()
    cap_warned = False
    obs_cap_warned = False
    send_errors: list[str] = []
    loop = asyncio.get_event_loop()
    timeout_seconds = spec.timeout_ms / 1000.0
    started_at = time.time()
    sent_mono = loop.time()

    try:
        for target in targets:
            await rate_limiter.acquire()
            try:
                await loop.run_in_executor(
                    None,
                    lambda t=target: sock.sendto(spec.send, (t, spec.port)),
                )
                log.debug(
                    "probe_runner: %s sent to %s:%d (%d bytes)",
                    spec.probe_id, target, spec.port, len(spec.send),
                )
            except OSError as exc:
                send_errors.append(f"{target}: {exc}")
                log.debug(
                    "probe_runner: %s send to %s failed: %s",
                    spec.probe_id, target, exc,
                )
        # Reply times count from the last send.
        sent_mono = loop.time()

        end = loop.time() + timeout_seconds

        async def _next_reply() -> tuple[bytes, str] | None:
            """The next datagram inside the window, or None once it closes."""
            while True:
                remaining = end - loop.time()
                if remaining <= 0:
                    return None
                if replies is not None:
                    try:
                        return await asyncio.wait_for(replies.get(), remaining)
                    except (TimeoutError, asyncio.TimeoutError):
                        return None
                try:
                    sock.settimeout(min(remaining, 0.5))
                    data, addr = await loop.run_in_executor(
                        None, lambda: sock.recvfrom(_MAX_RESPONSE_BYTES),
                    )
                except (socket.timeout, TimeoutError):
                    continue
                except OSError as exc:
                    log.debug("probe_runner: %s recv error: %s", spec.probe_id, exc)
                    return None
                return bytes(data), addr[0]

        while True:
            got = await _next_reply()
            if got is None:
                break
            data, sender_ip = got
            if accept_from is not None and not accept_from(sender_ip):
                log.debug(
                    "probe_runner: %s ignored a reply from %s, outside the "
                    "networks scanned", spec.probe_id, sender_ip,
                )
                continue
            arrived_ms = round((loop.time() - sent_mono) * 1000.0, 1)
            obs: ProbeObservation | None = None
            if len(observations) < _MAX_PROBE_RESPONDERS:
                obs = ProbeObservation(
                    probe_id=spec.probe_id, kind="udp", port=spec.port,
                    target=sender_ip, sent=spec.send, sent_to=sent_to,
                    reply=bytes(data), started_at=started_at,
                    first_reply_ms=arrived_ms, elapsed_ms=arrived_ms,
                )
                observations.append(obs)
            elif not obs_cap_warned:
                obs_cap_warned = True
                log.warning(
                    "probe_runner: %s kept %d replies; not recording more "
                    "for the rest of this probe window",
                    spec.probe_id, _MAX_PROBE_RESPONDERS,
                )

            if not reply_matches(data, spec.response_match):
                if obs is not None:
                    obs.miss = MISS_REPLY
                continue
            if obs is not None:
                obs.matched = True
            if sender_ip in matched_from:
                continue  # one evidence record per device per probe
            if len(matched_from) >= _MAX_PROBE_RESPONDERS:
                # Flood guard: a spoofed-source responder storm would otherwise
                # accumulate an unbounded results dict (each entry becomes a
                # device + WS broadcast downstream). Drop new sources past the
                # cap; keep listening so the already-matched set stays stable.
                if not cap_warned:
                    cap_warned = True
                    log.warning(
                        "probe_runner: %s hit the %d distinct-responder cap; "
                        "ignoring new sources for the rest of this probe window",
                        spec.probe_id, _MAX_PROBE_RESPONDERS,
                    )
                continue

            reserved, extracted = extract_values(data, spec.extract)
            # UDP txt is flat — every extracted field is a top-level key,
            # which puts manufacturer/make exactly where
            # extract_vendor_strings looks for them.
            txt: dict[str, str] = {**reserved, **extracted}
            evidence = evidence_broadcast(
                probe_id=spec.probe_id,
                response={"ip": sender_ip},
                txt=txt or None,
                port=spec.port,
                matched_pattern=describe_response_match(spec.response_match) or None,
                driver_supplied=_driver_supplied(spec.extract),
                supplied_by=spec.driver_id,
            )
            matched_from.add(sender_ip)
            if obs is None:
                # Past the observation cap, a match still reaches the scan.
                obs = ProbeObservation(
                    probe_id=spec.probe_id, kind="udp", port=spec.port,
                    target=sender_ip, sent=spec.send, sent_to=sent_to,
                    reply=bytes(data), started_at=started_at,
                    first_reply_ms=arrived_ms, elapsed_ms=arrived_ms,
                    matched=True,
                )
                observations.append(obs)
            obs.evidence = evidence
            log.debug(
                "probe_runner: %s match from %s reserved=%s extracted=%s",
                spec.probe_id, sender_ip, reserved, extracted,
            )
    finally:
        try:
            sock.close()
        except OSError:
            pass
        if replies is not None and spec.reply_port is not None:
            _leave_reply_port(spec.reply_port, replies)

    if not observations:
        if send_errors and len(send_errors) == len(targets):
            return _nothing("could not send: " + "; ".join(send_errors), MISS_NOT_SENT)
        return _nothing("no reply", MISS_NO_REPLY)
    return observations


# ---------------------------------------------------------------------------
# TCP active probe runner
# ---------------------------------------------------------------------------


@dataclass
class _Stream:
    """A TCP check's connection: its two ends, the bytes written on it and
    read from it (``sent`` and ``received``, which the caller points at the
    record of the exchange under way), when the first byte arrived, and the
    Telnet refusals it owes on a probe that declares ``telnet``."""

    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    refusal: OptionRefusal | None = None
    sent: bytearray = field(default_factory=bytearray)
    received: bytearray = field(default_factory=bytearray)
    first_at: float | None = None

    def said(self, received: bytes | bytearray) -> bytes:
        """What the device said: every byte read, less the Telnet
        negotiation on a probe that answers it."""
        data = bytes(received)
        return strip_negotiation(data) if self.refusal is not None else data

    async def send(self, data: bytes, timeout: float) -> None:
        self.writer.write(data)
        self.sent += data
        try:
            await asyncio.wait_for(self.writer.drain(), timeout=timeout)
        except (TimeoutError, asyncio.TimeoutError):
            pass

    async def read(self, limit: int, timeout: float) -> bytes:
        chunk = await asyncio.wait_for(self.reader.read(limit), timeout=timeout)
        if chunk and self.first_at is None:
            self.first_at = asyncio.get_running_loop().time()
        return chunk

    async def answer(self, chunk: bytes, timeout: float) -> None:
        """Send the refusals owed for a chunk just read, on a telnet probe."""
        if self.refusal is None:
            return
        owed = self.refusal.owed(chunk)
        if owed:
            await self.send(owed, timeout)


async def _read_until(
    stream: _Stream,
    deadline: float,
    enough: Callable[[bytes], bool],
    *,
    whole_window: bool = False,
) -> None:
    """Read into ``stream.received`` until ``enough`` holds for what the
    device said, the peer closes, the byte cap is reached, or the deadline
    passes.

    Reads accumulate rather than stop at the first: a device may send what
    identifies it in a later segment than the first. Until the device has
    said something the read waits out the deadline (a device can be slow to
    start, and Telnet negotiation alone is not the device saying anything);
    once it has, a quiet gap of ``_PROBE_READ_QUIET_SECONDS`` ends the read,
    so a host that sent one chunk and went silent is released promptly.
    ``whole_window`` waits out the deadline regardless (a silence step).
    """
    loop = asyncio.get_running_loop()
    acc = stream.received
    while loop.time() < deadline and len(acc) < _MAX_RESPONSE_BYTES:
        remaining = deadline - loop.time()
        if not whole_window and stream.said(acc):
            remaining = min(_PROBE_READ_QUIET_SECONDS, remaining)
        try:
            chunk = await stream.read(_MAX_RESPONSE_BYTES - len(acc), remaining)
        except (TimeoutError, asyncio.TimeoutError):
            return
        if not chunk:
            return  # the peer closed the connection
        acc += chunk
        await stream.answer(chunk, max(0.0, deadline - loop.time()))
        if enough(stream.said(acc)):
            return


async def _run_follow_up(
    step: "ProbeFollowUp",
    stream: _Stream,
    probe_id: str,
    target: str,
    port: int,
) -> tuple[bool, bytes]:
    """Run a probe's second exchange on the established connection.

    Returns whether the step's expectation held, and the bytes it read.

    For ``expect_silence`` the whole timeout is spent proving a negative, so it
    cannot short-circuit the way a matcher can: the device gets the full window
    to answer, and only saying nothing counts as a pass. That is the price of
    identifying by absence, and it is why the step carries its own (usually
    shorter) ``timeout_ms``.
    """
    timeout = step.timeout_ms / 1000.0
    await stream.send(step.send, timeout)
    deadline = asyncio.get_running_loop().time() + timeout
    if step.expect_silence:
        # It spoke; that is the answer, no need to read more.
        await _read_until(stream, deadline, bool, whole_window=True)
        ok = not stream.said(stream.received)
        log.debug(
            "probe_runner: %s follow-up silence check on %s:%d -> %s (%d bytes)",
            probe_id, target, port, "silent" if ok else "answered", len(stream.received),
        )
        return ok, bytes(stream.received)

    def matched(said: bytes) -> bool:
        return reply_matches(said, step.response_match)

    await _read_until(stream, deadline, matched)
    return matched(stream.said(stream.received)), bytes(stream.received)


async def run_tcp_active_probe(
    spec: CustomProbeSpec,
    *,
    target: str,
    source_ip: str,
    stagger_ms: float = 0.0,
    rate_limiter: RateLimiter | None = None,
    guard: PortGuard | None = None,
) -> Evidence | None:
    """Connect to ``target:spec.port``, send, read, match, extract.

    Returns one ``Evidence`` record on a successful match, or
    ``None`` on connect failure / timeout / non-match. The caller is
    expected to invoke this against every host whose port-scan
    results include ``spec.port``.

    ``stagger_ms`` is a pre-connection delay (port_scanner pattern):
    the engine spreads a batch of probes by passing increasing
    stagger values so embedded AV devices aren't hit with a SYN
    burst. ``rate_limiter``, when supplied, is the device's own: this
    runner acquires a slot from it immediately before connecting, so the
    documented 10/sec cap bounds the TCP SYNs one device gets, however
    many drivers probe it.

    ``observe_tcp_active_probe`` is the same run with the whole exchange
    kept, matched or not; ``guard`` is as it describes.
    """
    observation = await observe_tcp_active_probe(
        spec, target=target, source_ip=source_ip,
        stagger_ms=stagger_ms, rate_limiter=rate_limiter, guard=guard,
    )
    return observation.evidence


def _not_sent(spec: CustomProbeSpec, target: str, miss: str, error: str) -> ProbeObservation:
    """A TCP check that opened no connection, and why."""
    return ProbeObservation(
        probe_id=spec.probe_id, kind="tcp", port=spec.port, target=target,
        tls=bool(spec.tls), error=error, miss=miss, elapsed_ms=0.0,
    )


async def observe_tcp_active_probe(
    spec: CustomProbeSpec,
    *,
    target: str,
    source_ip: str,
    stagger_ms: float = 0.0,
    rate_limiter: RateLimiter | None = None,
    guard: PortGuard | None = None,
) -> ProbeObservation:
    """``run_tcp_active_probe``, returning the exchange as an observation.

    The observation holds what was sent, every byte read (up to the cap),
    the certificate subject on a TLS probe, the ``then:`` step's bytes and
    verdict, the connect and first-reply times, and why the exchange failed
    when it did. ``evidence`` is set exactly when ``run_tcp_active_probe``
    would return it.

    With a ``guard``, the connection holds its port from connect to close, so
    no other check here opens it meanwhile, and a port a connected project
    device holds is not opened at all (``MISS_IN_USE``).
    """
    if spec.kind != "tcp":
        raise ValueError(f"run_tcp_active_probe got non-tcp spec: {spec.kind!r}")

    if guard is not None:
        holder = guard.held_by(target, spec.port)
        if holder is not None:
            guard.note_in_use(target, spec.port)
            return _not_sent(spec, target, MISS_IN_USE, f"in use by {holder}")

    if stagger_ms > 0:
        await asyncio.sleep(stagger_ms / 1000.0)

    if guard is None:
        return await _exchange(spec, target, source_ip, rate_limiter)
    async with guard.hold(target, spec.port):
        return await _exchange(spec, target, source_ip, rate_limiter)


@dataclass
class _Heard:
    """What a TCP check heard, as its matcher reads it: the reply and the
    ``then:`` step's reply (the Telnet negotiation left out on a probe that
    answers it), the certificate subject when the check reads it, and the
    step's verdict (None when no step ran)."""

    reply: bytes = b""
    follow_up: bytes = b""
    cert_subject: str = ""
    follow_up_ok: bool | None = None


def _declares_matcher(match: ResponseMatch) -> bool:
    return (
        match.starts_with is not None
        or match.contains is not None
        or match.regex is not None
    )


async def _connect(
    spec: CustomProbeSpec, target: str, source_ip: str, timeout: float,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open the check's connection, bound to ``source_ip``. For a tls probe,
    hand asyncio a permissive context so the handshake runs before send/read.
    A plain-TCP host on this port fails the handshake with ssl.SSLError (an
    OSError subclass) and is dropped like any other miss."""
    tls_ctx = _PROBE_TLS_CONTEXT if spec.tls else None
    return await asyncio.wait_for(
        asyncio.open_connection(
            target, spec.port, local_addr=(source_ip, 0) if source_ip else None,
            ssl=tls_ctx, server_hostname=target if tls_ctx else None,
        ),
        timeout=timeout,
    )


def _read_certificate(spec: CustomProbeSpec, obs: ProbeObservation, writer: asyncio.StreamWriter) -> str:
    """Self-signed identity certs carry the model (NVX: CN=DM-NVX-E20-<mac>).
    The observation reads it on every TLS probe; the evidence uses it only
    when the probe matches on the cert or extracts from it."""
    if not spec.tls:
        return ""
    obs.certificate = read_peer_certificate(writer)
    obs.cert_subject = certificate_match_text(obs.certificate)
    if spec.cert_subject is not None or spec.extract:
        return obs.cert_subject
    return ""


async def _first_exchange(spec: CustomProbeSpec, stream: _Stream, deadline: float) -> None:
    """Send the probe's bytes and read until its matcher finds the reply.

    A cert-only probe (identified by the cert subject, with no send and no
    payload matcher) reads nothing: HTTPS gear like NVX only speaks after a
    request, so reading would just burn the whole timeout. A connect-only
    probe (no matcher) returns as soon as the device says anything.
    """
    has_matcher = _declares_matcher(spec.response_match)
    if _identified_by_certificate_alone(spec, has_matcher):
        return
    if spec.send:
        await stream.send(spec.send, spec.timeout_ms / 1000.0)

    def enough(said: bytes) -> bool:
        return reply_matches(said, spec.response_match) if has_matcher else bool(said)

    await _read_until(stream, deadline, enough)


def _identified_by_certificate_alone(spec: CustomProbeSpec, has_matcher: bool) -> bool:
    """A probe that matches the certificate subject and nothing else: it
    sends nothing and declares no reply matcher."""
    if spec.cert_subject is None or spec.send:
        return False
    return not has_matcher


async def _exchange(
    spec: CustomProbeSpec,
    target: str,
    source_ip: str,
    rate_limiter: RateLimiter | None,
) -> ProbeObservation:
    """One TCP check's connection: connect, send, read, judge, close."""
    # Send-rate cap: acquire a slot before the SYN, so a device many drivers
    # probe is not sent their connections faster than its limit.
    if rate_limiter is not None:
        await rate_limiter.acquire()

    obs = ProbeObservation(
        probe_id=spec.probe_id, kind="tcp", port=spec.port, target=target,
        tls=bool(spec.tls),
    )
    loop = asyncio.get_running_loop()
    began = loop.time()

    def _ms_since(moment: float) -> float:
        return round((moment - began) * 1000.0, 1)

    timeout = spec.timeout_ms / 1000.0
    try:
        reader, writer = await _connect(spec, target, source_ip, timeout)
    except (TimeoutError, asyncio.TimeoutError, ConnectionRefusedError, OSError) as exc:
        log.debug(
            "probe_runner: %s connect to %s:%d failed: %s",
            spec.probe_id, target, spec.port, exc,
        )
        obs.error = _connect_error(exc)
        obs.miss = MISS_CONNECT
        obs.elapsed_ms = _ms_since(loop.time())
        return obs
    obs.connect_ms = _ms_since(loop.time())

    stream = _Stream(reader, writer, OptionRefusal() if spec.telnet else None)
    heard = await _converse(spec, stream, obs, loop.time() + timeout)

    if stream.first_at is not None:
        obs.first_reply_ms = _ms_since(stream.first_at)
    obs.elapsed_ms = _ms_since(loop.time())
    return _judge(spec, obs, heard, target)


async def _converse(
    spec: CustomProbeSpec, stream: _Stream, obs: ProbeObservation, deadline: float,
) -> _Heard:
    """Everything said on one open connection, then close it. ``obs`` keeps
    every byte written and read, the bytes read before a break included."""
    heard = _Heard()
    first_sent, then_sent = stream.sent, bytearray()
    acc = stream.received
    try:
        heard.cert_subject = _read_certificate(spec, obs, stream.writer)
        await _first_exchange(spec, stream, deadline)
        heard.reply = stream.said(acc)
        # Follow-up step, on the SAME connection. Only worth running when the
        # first exchange already matched -- otherwise this is not the device.
        if spec.follow_up is not None and reply_matches(heard.reply, spec.response_match):
            stream.sent, stream.received = then_sent, bytearray()
            heard.follow_up_ok, obs.follow_up_reply = await _run_follow_up(
                spec.follow_up, stream, spec.probe_id, obs.target, spec.port,
            )
            heard.follow_up = stream.said(obs.follow_up_reply)
    except (ConnectionResetError, BrokenPipeError, OSError) as exc:
        log.debug(
            "probe_runner: %s read from %s:%d failed: %s",
            spec.probe_id, obs.target, spec.port, exc,
        )
        obs.error = _connect_error(exc)
        heard.reply = heard.reply or stream.said(acc)
    finally:
        stream.writer.close()
        try:
            await stream.writer.wait_closed()
        except (OSError, ConnectionResetError):
            pass
    obs.sent = bytes(first_sent)
    obs.follow_up_sent = bytes(then_sent)
    obs.reply = bytes(acc)
    obs.follow_up_ok = heard.follow_up_ok
    return heard


def expects_greeting(spec: CustomProbeSpec, greeting: bytes) -> bool:
    """Whether a check was written for what this port says when connected to.

    True when the check declares a reply matcher and that matcher already
    finds the greeting: a driver whose check looks for a device's login
    prompt expects to meet one. A check with no matcher (connect-only, or
    identified by its certificate alone) expects nothing in particular.
    """
    match = spec.response_match
    return _declares_matcher(match) and bool(greeting) and reply_matches(greeting, match)


def answered_by_greeting(spec: CustomProbeSpec) -> bool:
    """Whether a greeting already read from the port can stand in for this probe.

    A plain-TCP probe that sends nothing and has no second exchange reads
    exactly what a connect-and-listen read of the port reads: what the device
    says when it is connected to. A TLS probe, one that sends, one that answers
    Telnet negotiation (the read answers nothing) and one with a ``then:``
    step all need a connection of their own.
    """
    return (
        spec.kind == "tcp" and not spec.send and not spec.tls and not spec.telnet
        and spec.follow_up is None
    )


def observe_tcp_probe_on_greeting(
    spec: CustomProbeSpec,
    *,
    target: str,
    greeting: bytes,
    first_byte_ms: float | None = None,
) -> ProbeObservation:
    """Judge a probe that only listens on what the port already said.

    A single-device check reads every open port's greeting before it runs
    the driver probes. A device that takes one session at a time does not
    always greet the next connection (a telnet port went silent on some of a
    run of back-to-back connections), so the probe is matched against the
    greeting read instead of opening one more. The observation says so
    (``from_greeting``), sent nothing, and has no connect time. Only for a
    probe ``answered_by_greeting`` accepts; an empty greeting is the caller's
    cue to run the probe on its own connection instead.
    """
    if not answered_by_greeting(spec):
        raise ValueError(f"{spec.probe_id} needs a connection of its own")
    obs = ProbeObservation(
        probe_id=spec.probe_id, kind="tcp", port=spec.port, target=target,
        from_greeting=True,
    )
    payload = bytes(greeting[:_MAX_RESPONSE_BYTES])
    obs.reply = payload
    obs.first_reply_ms = first_byte_ms
    return _judge(spec, obs, _Heard(reply=payload), target)


def _judge(
    spec: CustomProbeSpec,
    obs: ProbeObservation,
    heard: _Heard,
    target: str,
) -> ProbeObservation:
    """Match a TCP probe's reply and, on a match, build its evidence."""
    payload, cert_subject_str = heard.reply, heard.cert_subject
    # Cert gate: a declared cert_subject must match, and stands in for the
    # payload requirement (a matched cert is signal enough on its own).
    if spec.cert_subject is not None:
        if not cert_subject_str or not spec.cert_subject.search(cert_subject_str):
            obs.miss = MISS_CERT_SUBJECT
            return obs
    elif not payload:
        obs.miss = MISS_NO_REPLY
        return obs
    # The payload matcher (if any) must still pass; an empty matcher passes.
    if not reply_matches(payload, spec.response_match):
        obs.miss = MISS_REPLY if payload else MISS_NO_REPLY
        return obs
    if spec.follow_up is not None and heard.follow_up_ok is not True:
        log.debug(
            "probe_runner: %s follow-up not satisfied for %s:%d",
            spec.probe_id, target, spec.port,
        )
        obs.miss = MISS_FOLLOW_UP
        return obs

    reserved, extracted = extract_values(payload, spec.extract)
    if cert_subject_str:
        # Extract from the cert subject too (e.g. the model out of the CN); the
        # payload takes precedence, the cert fills in what it didn't provide.
        c_reserved, c_extracted = extract_values(cert_subject_str.encode("utf-8"), spec.extract)
        for k, v in c_reserved.items():
            reserved.setdefault(k, v)
        for k, v in c_extracted.items():
            extracted.setdefault(k, v)
    if spec.follow_up is not None and heard.follow_up:
        # The second exchange's reply, when the first only opens the protocol
        # (an upgrade answered, a session started) and the second is the one
        # that names the device. It fills in what neither of the above did.
        f_reserved, f_extracted = extract_values(heard.follow_up, spec.extract)
        for k, v in f_reserved.items():
            reserved.setdefault(k, v)
        for k, v in f_extracted.items():
            extracted.setdefault(k, v)

    response: dict[str, object] = {
        "text": payload.decode("latin-1", errors="replace") or cert_subject_str,
    }
    # Lift manufacturer/make to top of response so extract_vendor_strings
    # finds them; everything else lands under "extracted".
    response.update(reserved)
    if extracted:
        response["extracted"] = extracted
    if cert_subject_str:
        response["cert_subject"] = cert_subject_str

    matched_pattern = describe_response_match(spec.response_match) or None
    if spec.cert_subject is not None:
        cert_desc = f"cert:{spec.cert_subject_source}"
        matched_pattern = f"{matched_pattern}, {cert_desc}" if matched_pattern else cert_desc

    log.debug(
        "probe_runner: %s match from %s reserved=%s extracted=%s cert=%r",
        spec.probe_id, target, reserved, extracted, cert_subject_str,
    )
    obs.matched = True
    obs.evidence = evidence_active_probe(
        spec.probe_id,
        response=response,
        port=spec.port,
        matched_pattern=matched_pattern,
        driver_supplied=_driver_supplied(spec.extract),
        supplied_by=spec.driver_id,
    )
    return obs


# ---------------------------------------------------------------------------
# All of one port's checks, one at a time
# ---------------------------------------------------------------------------


# The shortest a port is listened to before its checks run, when no check on
# it only listens (those set the window with their own timeout). A telnet
# login prompt arrives in milliseconds; this is the same allowance a probe's
# read gives a device that has gone quiet.
GREETING_MIN_SECONDS = _PROBE_READ_QUIET_SECONDS
# Connect allowance for that read; the port answered the port scan moments ago.
GREETING_CONNECT_SECONDS = 2.0


def _greeting_window(specs: Sequence[CustomProbeSpec]) -> float:
    """How long a port is listened to: the longest a check that only listens
    would have waited for its first byte, and never less than the minimum."""
    listeners = [s.timeout_ms / 1000.0 for s in specs if answered_by_greeting(s)]
    return max([GREETING_MIN_SECONDS, *listeners])


async def _read_port_greeting(
    host: str,
    port: int,
    wait: float,
    source_ip: str,
    guard: PortGuard,
    rate_limiter: RateLimiter | None,
) -> PortGreeting:
    async with guard.hold(host, port):
        if rate_limiter is not None:
            await rate_limiter.acquire()
        return await read_greeting(
            host, port, wait=wait, source_ip=source_ip,
            connect_timeout=GREETING_CONNECT_SECONDS, quiet=_PROBE_READ_QUIET_SECONDS,
        )


async def observe_port_probes(
    host: str,
    port: int,
    specs: Sequence[CustomProbeSpec],
    *,
    source_ip: str,
    guard: PortGuard,
    rate_limiter: RateLimiter | None = None,
    greeting: PortGreeting | None = None,
    on_observation: Callable[[int, ProbeObservation], None] | None = None,
) -> list[ProbeObservation]:
    """Run every TCP check on ``host:port``, one at a time. One observation
    per spec, in ``specs`` order; ``on_observation(index, obs)`` hears each as
    it finishes, so a caller cut short keeps the ones that answered.

    1. A port a connected project device holds gets nothing (``MISS_IN_USE``).
    2. The port is listened to once (``greeting``, when the caller already
       read it, stands in for that read). A port that said nothing is
       listened to once more when a check on it only listens: a device that
       serves one session at a time does not always greet the next one. A
       port whose checks all speak TLS is not listened to: a TLS server says
       nothing before the handshake, so there is no greeting to read.
    3. Every check that only listens is judged on that greeting, with no
       connection of its own (``answered_by_greeting``).
    4. When the greeting asks for a login, a check that sends runs only if
       it expects that prompt (``expects_greeting``); the rest are not sent
       (``MISS_LOGIN_PROMPT``).
    5. The checks left run one after another, each holding the port.

    Every check is noted in ``guard``'s record, with how it reached the port.
    """
    out: list[ProbeObservation | None] = [None] * len(specs)

    def finished(index: int, obs: ProbeObservation, how: str) -> None:
        out[index] = obs
        spec = specs[index]
        guard.note(host, port, PortCheck(spec.probe_id, spec.driver_id, how, obs.matched))
        if on_observation is not None:
            on_observation(index, obs)

    holder = guard.held_by(host, port)
    if holder is not None:
        guard.note_in_use(host, port)
        for i, spec in enumerate(specs):
            finished(i, _not_sent(spec, host, MISS_IN_USE, f"in use by {holder}"), HOW_IN_USE)
        return [obs for obs in out if obs is not None]

    window = _greeting_window(specs)
    if _all_tls(specs):
        greeting = PortGreeting(port=port)
    else:
        if greeting is None:
            greeting = await _read_port_greeting(host, port, window, source_ip, guard, rate_limiter)
        if not greeting.data and any(answered_by_greeting(s) for s in specs):
            greeting = await _read_port_greeting(host, port, window, source_ip, guard, rate_limiter)
        guard.note_greeting(host, port, greeting.data)
    said = greeting.data
    login = is_login_prompt(said)

    for i, spec in enumerate(specs):
        if answered_by_greeting(spec):
            finished(i, observe_tcp_probe_on_greeting(
                spec, target=host, greeting=said, first_byte_ms=greeting.first_byte_ms,
            ), HOW_GREETING)

    for i, spec in enumerate(specs):
        if out[i] is not None:
            continue
        if login and not expects_greeting(spec, said):
            finished(i, _not_sent(
                spec, host, MISS_LOGIN_PROMPT, "the port asked for a login",
            ), HOW_LOGIN_PROMPT)
            continue
        try:
            obs = await observe_tcp_active_probe(
                spec, target=host, source_ip=source_ip,
                rate_limiter=rate_limiter, guard=guard,
            )
        except Exception as exc:  # one check's fault never costs the port's others
            log.debug("probe_runner: %s on %s:%d failed", spec.probe_id, host, port, exc_info=True)
            obs = _not_sent(spec, host, MISS_CONNECT, str(exc) or type(exc).__name__)
        finished(i, obs, HOW_CONNECTED)

    return [obs for obs in out if obs is not None]


def _all_tls(specs: Sequence[CustomProbeSpec]) -> bool:
    return bool(specs) and all(spec.tls for spec in specs)


def port_probe_seconds(specs: Sequence[CustomProbeSpec]) -> float:
    """How long ``observe_port_probes`` takes on one port, read from the
    checks it will run there: the greeting read (twice when a check only
    listens, none when every check speaks TLS), then each check that opens a
    connection of its own, one after another, at its reply allowance and its
    ``then:`` step.

    One connect allowance for the whole port, not one per connection: the
    port answered the port scan moments before, so its connects are quick,
    and charging each check a connect timeout over-counts a port with many
    checks several times over (measured: a 76 s grant for 13 s of work on a
    home network), which a tight scan would pay for by dropping probes.
    """
    reads = 0 if _all_tls(specs) else 2 if any(answered_by_greeting(s) for s in specs) else 1
    seconds = GREETING_CONNECT_SECONDS + reads * _greeting_window(specs)
    for spec in specs:
        if answered_by_greeting(spec):
            continue
        then_ms = spec.follow_up.timeout_ms if spec.follow_up is not None else 0
        seconds += (spec.timeout_ms + then_ms) / 1000.0
    return seconds
