"""mDNS service advertiser for OpenAVC.

Advertises this OpenAVC instance as _openavc._tcp.local. using multicast DNS
so mobile panel apps can auto-discover the server on the LAN.

Custom implementation using the same stdlib-only DNS wire format as mdns_scanner.py.
No dependency on zeroconf (LGPL).

With no adapter chosen, the adapters' addresses are looked at again every
ADDRESS_CHECK_INTERVAL, and a change joins the group on the new ones, so a
computer moved to another network is still found there.

References:
  - RFC 6762: Multicast DNS
  - RFC 6763: DNS-Based Service Discovery
  - RFC 1035: DNS wire format
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
import struct
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from openavc.core.supervision import RUNNING, Fault, Listener, Schedule, Supervisor
from openavc.discovery.mdns_scanner import (
    DNS_CLASS_IN,
    DNS_TYPE_A,
    DNS_TYPE_AAAA,
    DNS_TYPE_PTR,
    DNS_TYPE_SRV,
    DNS_TYPE_TXT,
    MDNS_ADDR,
    MDNS_PORT,
    decode_dns_name,
    encode_dns_name,
)
from openavc.discovery.multicast import (
    ANY_INTERFACE,
    join_group_on_interfaces,
    set_shared_port_reuse,
)
from openavc.discovery.network_scanner import get_interface_ips
from openavc.utils.hostnames import named_by_id, sanitize_label
from openavc.utils.logger import get_logger

log = get_logger(__name__)

# Service type for OpenAVC panel discovery
SERVICE_TYPE = "_openavc._tcp.local."

# RFC 6762 Section 8.3: send multiple initial announcements
ANNOUNCEMENT_COUNT = 3
ANNOUNCEMENT_INTERVAL = 1.0  # seconds between initial announcements

# Periodic re-announcement interval
RE_ANNOUNCE_INTERVAL = 60.0  # seconds

# How often the adapters' addresses are looked at again: a computer moved to
# another network has other addresses there (_follow_address_change).
ADDRESS_CHECK_INTERVAL = 10.0  # seconds

# RFC 6762 section 6: a responder multicasts a record on an adapter at most
# once a second. A query that arrives sooner after the last record set is
# answered when the second has passed, and every query that arrives while that
# answer waits shares it.
QUERY_ANSWER_INTERVAL = 1.0  # seconds

# Default TTL for mDNS records (75 minutes)
DEFAULT_TTL = 4500

# "This name has these record types and no other" (DNS's NSEC record, RFC 6762
# section 6.1), and how long a client may hold that: shorter than the
# other records, since another responder on this computer may start later.
DNS_TYPE_NSEC = 47
NO_OTHER_ADDRESS_TTL = 120

# Linux's lists of open UDP sockets (_only_responder_here).
_UDP_TABLES = (Path("/proc/net/udp"), Path("/proc/net/udp6"))

# The wait before the advertiser tries to start again when it could not (no
# network yet — WiFi often associates after boot), core/supervision.py's: 5 s,
# doubling to 60 s, then every 60 s forever, since the network may appear
# minutes later. No jitter: nothing but this computer waits on it.
RETRY = Schedule(first=5, factor=2, cap=60)

# Why a start did not work, for whoever is told how the announcement is (its
# service record, core/runtime_services.py): the network not ready, or any
# other error.
NO_NETWORK_YET = "No network connection is ready for the announcement yet."
STOPPED_ON_AN_ERROR = "The announcement stopped on an error. The server log has the details."


# --- Helpers ---


def _get_local_ip() -> str:
    """Detect the primary local IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def _sanitize_instance_name(name: str) -> str:
    """Sanitize a project name for use as a DNS service instance name.

    Replaces spaces with hyphens, strips invalid characters,
    and truncates to the 63-byte DNS label limit.
    """
    sanitized = name.replace(" ", "-")
    sanitized = re.sub(r"[^a-zA-Z0-9\-_]", "", sanitized)
    sanitized = sanitized.strip("-")
    # Truncate to 63 bytes (DNS label limit per RFC 1035)
    encoded = sanitized.encode("utf-8")[:63]
    sanitized = encoded.decode("utf-8", errors="ignore").strip("-")
    return sanitized or "OpenAVC"


def _sanitize_hostname(name: str) -> str:
    """Sanitize a hostname into the single DNS label this responder answers for.

    The character rule lives in ``utils.hostnames.sanitize_label``; this is a
    label, so dots go. That is deliberately NOT a general hostname sanitizer,
    and a caller that wants a name to print or to put in a certificate wants
    ``utils.hostnames.resolvable_hostname`` / ``cert_hostnames`` instead.

    On a host whose OS hostname is already dotted (macOS, an FQDN Linux box)
    the label this produces is a name nobody queries -- and that is left
    alone on purpose. Such a host always has a native mDNS responder
    (mDNSResponder, avahi) that already owns and answers its real name;
    announcing the same name from here would be a second claimant to it, and
    RFC 6762 conflict resolution can rename the host. The deployments where
    this advertiser is the ONLY responder have a bare hostname (the Pi image)
    or none, where the name is made from the instance's id
    (``utils.hostnames.named_by_id``, appliance hardware), and there a label
    and a hostname are the same string.
    """
    return sanitize_label(name)


# --- DNS Wire Format ---


def encode_txt_rdata(pairs: dict[str, str]) -> bytes:
    """Encode key=value pairs as DNS TXT record rdata.

    Inverse of ``_parse_txt_rdata`` in mdns_scanner.py.
    Each pair becomes a length-prefixed UTF-8 string.
    """
    result = b""
    for key, value in pairs.items():
        entry = f"{key}={value}".encode("utf-8")
        if len(entry) > 255:
            entry = entry[:255]
        result += struct.pack("B", len(entry)) + entry
    if not result:
        # RFC 6763 Section 6.1: empty TXT must have single zero byte
        result = b"\x00"
    return result


def _build_resource_record(
    name: str, rtype: int, rclass: int, ttl: int, rdata: bytes
) -> bytes:
    """Build a single DNS resource record in wire format."""
    name_bytes = encode_dns_name(name)
    return name_bytes + struct.pack("!HHIH", rtype, rclass, ttl, len(rdata)) + rdata


def build_announcement_records(
    instance_name: str,
    service_type: str,
    hostname: str,
    ip: str,
    port: int,
    txt_pairs: dict[str, str],
    ttl: int = DEFAULT_TTL,
) -> list[bytes]:
    """Build the full DNS-SD record set for service announcement.

    Returns a list of 4 resource records (PTR, SRV, TXT, A).
    """
    instance_fqdn = f"{instance_name}.{service_type}"
    hostname_fqdn = f"{hostname}.local."

    # PTR: _openavc._tcp.local. -> <instance>._openavc._tcp.local.
    ptr_rdata = encode_dns_name(instance_fqdn)
    ptr_record = _build_resource_record(
        service_type, DNS_TYPE_PTR, DNS_CLASS_IN, ttl, ptr_rdata
    )

    # SRV: <instance>._openavc._tcp.local. -> <hostname>.local. port <port>
    srv_rdata = struct.pack("!HHH", 0, 0, port) + encode_dns_name(hostname_fqdn)
    srv_record = _build_resource_record(
        instance_fqdn, DNS_TYPE_SRV, DNS_CLASS_IN, ttl, srv_rdata
    )

    # TXT: <instance>._openavc._tcp.local. -> key=value metadata
    txt_rdata = encode_txt_rdata(txt_pairs)
    txt_record = _build_resource_record(
        instance_fqdn, DNS_TYPE_TXT, DNS_CLASS_IN, ttl, txt_rdata
    )

    # A: <hostname>.local. -> IPv4 address
    a_rdata = socket.inet_aton(ip)
    a_record = _build_resource_record(
        hostname_fqdn, DNS_TYPE_A, DNS_CLASS_IN, ttl, a_rdata
    )

    return [ptr_record, srv_record, txt_record, a_record]


def no_other_address_record(hostname: str, ttl: int) -> bytes:
    """The record saying ``hostname`` has an IPv4 address and no IPv6 one.

    A computer looking a name up asks for both, and one told nothing about
    the second waits out its timeout (macOS: five seconds, at every lookup)
    before it uses the first."""
    fqdn = f"{hostname}.local."
    window, length = 0, DNS_TYPE_A // 8 + 1
    only_a = 0x80 >> DNS_TYPE_A % 8
    rdata = encode_dns_name(fqdn) + struct.pack("BBB", window, length, only_a)
    return _build_resource_record(fqdn, DNS_TYPE_NSEC, DNS_CLASS_IN, ttl, rdata)


def build_dns_response(records: list[bytes]) -> bytes:
    """Build a complete mDNS response packet from resource records.

    Sets QR=1 (response) and AA=1 (authoritative) in flags.
    """
    header = struct.pack(
        "!HHHHHH",
        0,             # Transaction ID (0 for mDNS)
        0x8400,        # Flags: QR=1, AA=1
        0,             # Question count
        len(records),  # Answer count
        0,             # Authority count
        0,             # Additional count
    )
    return header + b"".join(records)


def _parse_query_questions(data: bytes) -> list[tuple[str, int]]:
    """Parse questions from a DNS query packet.

    Returns list of (name, qtype) tuples.
    Only returns results for standard queries (QR bit = 0).
    """
    if len(data) < 12:
        return []

    flags = struct.unpack("!H", data[2:4])[0]
    if flags & 0x8000:  # QR bit set = response, not query
        return []

    qdcount = struct.unpack("!H", data[4:6])[0]
    offset = 12
    questions: list[tuple[str, int]] = []

    for _ in range(qdcount):
        if offset >= len(data):
            break
        try:
            name, offset = decode_dns_name(data, offset)
        except Exception:
            break
        if offset + 4 > len(data):
            break
        qtype, _qclass = struct.unpack("!HH", data[offset : offset + 4])
        offset += 4
        questions.append((name, qtype))

    return questions


# --- Socket ---


def _only_responder_here(sock: socket.socket) -> bool:
    """Whether ``sock`` is the only socket on this computer that can answer an
    mDNS question. Read from Linux's own list; False wherever that is not to
    be read, which on Windows and macOS is right: the system answers there."""
    port = f":{MDNS_PORT:04X}"
    holders = set()
    for table in _UDP_TABLES:
        try:
            rows = [line.split() for line in table.read_text(encoding="ascii").splitlines()[1:]]
        except (OSError, ValueError):
            if table == _UDP_TABLES[0]:
                return False
            continue  # no IPv6 on this computer
        holders.update(row[9] for row in rows if len(row) > 9 and row[1].endswith(port))
    return holders == {str(os.fstat(sock.fileno()).st_ino)}


def _create_advertiser_socket(
    interface_ips: list[str] | None = None,
) -> tuple[socket.socket, list[str]]:
    """Create a UDP socket for mDNS advertisement.

    Similar to _create_mdns_socket() in mdns_scanner.py but with
    IP_MULTICAST_LOOP disabled to avoid receiving own announcements.
    The group is joined once per interface IP with INADDR_ANY as the
    fallback (see ``discovery.multicast``).

    ``interface_ips`` limits the joins to those addresses, with no
    INADDR_ANY fallback: Settings > Network > Accept connections from named
    one adapter, and the others must not be told this server exists.

    Returns ``(socket, joined_interface_ips)``. Raises OSError when the
    group could not be joined on any interface (e.g. no network yet).
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    set_shared_port_reuse(sock)

    try:
        sock.bind(("", MDNS_PORT))

        # Join multicast group (required to receive queries)
        joined = join_group_on_interfaces(
            sock,
            MDNS_ADDR,
            interface_ips=interface_ips,
            allow_any=interface_ips is None,
        )
        if not joined:
            raise OSError(f"could not join {MDNS_ADDR} on any interface")

        # mDNS uses TTL=255
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)

        # Disable loopback so we don't receive our own packets
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)

        sock.setblocking(False)
    except OSError:
        sock.close()
        raise

    return sock, joined


# --- Advertiser ---


class MDNSAdvertiser:
    """Advertises this OpenAVC instance via mDNS/DNS-SD.

    Broadcasts ``_openavc._tcp.local.`` so mobile panel apps can
    auto-discover the server on the LAN.
    """

    def __init__(
        self,
        instance_name: str,
        instance_id: str,
        http_port: int,
        version: str,
        *,
        tls_enabled: bool = False,
        tls_port: int = 0,
        interface_ips: list[str] | None = None,
        tell: Listener | None = None,
    ):
        # The DNS label is sanitised (no spaces, ASCII only); the TXT `name`
        # keeps the project's own name, which is what a panel app displays.
        self._display_name = instance_name.strip() or "OpenAVC"
        self._instance_name = _sanitize_instance_name(instance_name)
        self._instance_id = instance_id
        self._http_port = http_port
        self._version = version
        self._tls_enabled = tls_enabled
        self._tls_port = tls_port
        # None: every adapter. A list: only those (one adapter chosen).
        self._interface_ips = list(interface_ips) if interface_ips is not None else None

        self._sock: socket.socket | None = None
        self._running = False
        # Who hears how the announcement is: running, or retrying its start
        # with why the last try did not work (``_trouble``).
        self._tell = tell
        self._trouble = ""
        self._responder_task: asyncio.Task | None = None
        self._retry_task: asyncio.Task | None = None
        self._announce_tasks: set[asyncio.Task] = set()
        # When the record set last started out (loop time). Every set goes out
        # on every joined adapter, so this is each adapter's clock too.
        self._last_announced: float | None = None
        # The query answer waiting for QUERY_ANSWER_INTERVAL to pass, if any.
        self._held_answer: asyncio.Task | None = None
        self._joined_ips: list[str] = []
        # The adapters' addresses when the group was last joined, with no
        # adapter chosen: what _follow_address_change compares against.
        self._seen_ips: list[str] = []
        # When the responder next looks at the addresses, and next announces
        # (loop time; _timed_work).
        self._next_address_check = 0.0
        self._next_announce = 0.0
        self._local_ip: str = ""
        self._hostname: str = ""
        # Whether the host name is one made from the instance's id
        # (hostnames.named_by_id): no other responder can hold it.
        self._name_is_made = False

    @property
    def _service_port(self) -> int:
        """Port to advertise in the SRV record.

        When TLS is on, panel apps must reach the HTTPS listener directly —
        hitting the HTTP redirect listener over TLS would fail the handshake.
        """
        return self._tls_port if self._tls_enabled else self._http_port

    async def start(self) -> None:
        """Start advertising the service via mDNS.

        Never raises: when the environment isn't ready (no network yet —
        WiFi often associates after boot), the advertiser degrades to a
        background retry loop with backoff instead of leaving panel-app
        pairing dead for the life of the process.
        """
        self._running = True
        if await self._try_start():
            if self._tell is not None:
                self._tell(RUNNING, "")
            return
        self._retry_task = asyncio.create_task(self._retry_loop())
        self._retry_task.add_done_callback(self._on_task_done)

    async def _try_start(self) -> bool:
        """One startup attempt. False when it did not start, whatever the
        reason, with any socket it opened closed again: the retry goes on."""
        try:
            await self._open_and_announce()
        except OSError as exc:
            log.warning("mDNS advertiser: cannot start yet (%s) — will retry", exc)
            self._trouble = NO_NETWORK_YET
        except Exception:
            log.exception("mDNS advertiser: could not start — will retry")
            self._trouble = STOPPED_ON_AN_ERROR
        else:
            return True
        self._close_socket()
        return False

    async def _open_and_announce(self) -> None:
        """Open the socket, announce, and start the responder."""
        given = named_by_id(socket.gethostname(), "")
        self._name_is_made = not given
        self._hostname = _sanitize_hostname(given or named_by_id("", self._instance_id))
        self._seen_ips = get_interface_ips() if self._interface_ips is None else []
        self._sock, self._joined_ips = _create_advertiser_socket(self._interface_ips)
        if self._joined_ips and self._joined_ips[0] != ANY_INTERFACE:
            self._local_ip = self._joined_ips[0]
        else:
            self._local_ip = _get_local_ip()

        # Send initial announcements (RFC 6762 Section 8.3)
        for i in range(ANNOUNCEMENT_COUNT):
            await self._send_announcement()
            if i < ANNOUNCEMENT_COUNT - 1:
                await asyncio.sleep(ANNOUNCEMENT_INTERVAL)

        # Start the responder loop
        self._responder_task = asyncio.create_task(self._responder_loop())
        self._responder_task.add_done_callback(self._on_task_done)

        log.info(
            "mDNS: Advertising %s.%s on %s:%d (%s)",
            self._instance_name,
            SERVICE_TYPE,
            self._local_ip,
            self._service_port,
            "https" if self._tls_enabled else "http",
        )

    async def _retry_loop(self) -> None:
        """Try to start again on a supervisor until it does: every failure
        is waited out (the default fault class), never given up on."""
        supervisor = Supervisor(RETRY, tell=self._tell)
        while self._running:
            # The try before this one (start's, or the last here) failed.
            await asyncio.sleep(supervisor.failed(Fault.TRANSIENT, self._trouble))
            if not self._running:
                return
            if await self._try_start():
                supervisor.succeeded()
                return

    async def stop(self) -> None:
        """Stop advertising and send goodbye packets."""
        self._running = False

        # Cancel a pending startup retry
        if self._retry_task and not self._retry_task.done():
            self._retry_task.cancel()
            try:
                await self._retry_task
            except asyncio.CancelledError:
                pass

        # Send goodbye packets (TTL=0) twice for redundancy
        if self._sock:
            for i in range(2):
                await self._send_goodbye()
                if i == 0:
                    await asyncio.sleep(0.25)

        # Cancel responder task
        if self._responder_task and not self._responder_task.done():
            self._responder_task.cancel()
            try:
                await self._responder_task
            except asyncio.CancelledError:
                pass

        # Drain any in-flight query-triggered announcements before closing the
        # socket. The responder is stopped now, so no new ones can be spawned;
        # cancel + await the survivors so none races a send against a torn-down
        # socket.
        if self._announce_tasks:
            for task in list(self._announce_tasks):
                task.cancel()
            await asyncio.gather(*self._announce_tasks, return_exceptions=True)
            self._announce_tasks.clear()

        self._close_socket()
        log.info("mDNS: Stopped advertising")

    def _close_socket(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def update_name(self, new_name: str) -> None:
        """Update the advertised instance name (e.g., after project rename)."""
        self._display_name = new_name.strip() or "OpenAVC"
        self._instance_name = _sanitize_instance_name(new_name)

    async def _follow_address_change(self) -> None:
        """Join the group again when the adapters' addresses changed, and
        announce from the new ones at once.

        A laptop carried to another network has other addresses there: the
        record sets went out through the old ones and failed, so the panel
        app stopped finding the system until OpenAVC restarted. Only with no
        adapter chosen; one chosen under Accept connections from keeps the
        addresses the server started with. A join that fails (no network
        yet) keeps the old socket, and the next look tries again."""
        if self._interface_ips is not None:
            return
        loop = asyncio.get_running_loop()
        now_ips = await loop.run_in_executor(None, get_interface_ips)
        if sorted(now_ips) == sorted(self._seen_ips):
            return
        try:
            sock, joined = _create_advertiser_socket(None)
        except OSError as exc:
            log.debug("mDNS advertiser: the addresses changed and the group could not be joined yet (%s)", exc)
            return
        old, self._sock = self._sock, sock
        self._joined_ips, self._seen_ips = joined, now_ips
        if old is not None:
            try:
                old.close()
            except OSError:
                pass
        log.info("mDNS: this computer's addresses changed; advertising on %s", ", ".join(joined))
        await self._send_announcement()

    async def _timed_work(self, loop: asyncio.AbstractEventLoop) -> None:
        """The responder's work on its clock, between queries: the adapters'
        addresses looked at again, and the record set announced again."""
        if loop.time() >= self._next_address_check:
            self._next_address_check = loop.time() + ADDRESS_CHECK_INTERVAL
            await self._follow_address_change()
        if loop.time() >= self._next_announce:
            await self._send_announcement()
            self._next_announce = loop.time() + RE_ANNOUNCE_INTERVAL

    async def _responder_loop(self) -> None:
        """Listen for mDNS queries and respond; periodically re-announce, and
        look at the adapters' addresses again (_follow_address_change). A
        query or announcement that fails for any reason is logged (the first
        with its traceback) and the responder goes on: one that ended left
        panels unable to find this system until a restart."""
        loop = asyncio.get_running_loop()
        self._next_announce = loop.time() + RE_ANNOUNCE_INTERVAL
        self._next_address_check = loop.time() + ADDRESS_CHECK_INTERVAL
        failed_before = False

        while self._running:
            # Listen for incoming queries. Executor + timeout recvfrom, NOT
            # loop.sock_recvfrom — uvloop doesn't implement it (same reason
            # as the send path). socket.timeout is an OSError subclass, so
            # it must be caught first.
            try:
                await self._timed_work(loop)
                self._sock.settimeout(min(5.0, RE_ANNOUNCE_INTERVAL, ADDRESS_CHECK_INTERVAL))
                data, addr = await loop.run_in_executor(
                    None, self._sock.recvfrom, 4096,
                )
                self._handle_query(data, addr)
            except socket.timeout:
                continue
            except asyncio.CancelledError:
                return
            except OSError:
                if self._running:
                    log.debug("mDNS advertiser: socket error", exc_info=True)
                    await asyncio.sleep(1.0)
            except Exception:
                log.log(
                    logging.DEBUG if failed_before else logging.WARNING,
                    "mDNS advertiser: a query or announcement failed",
                    exc_info=not failed_before,
                )
                failed_before = True
                await asyncio.sleep(1.0)

    def _handle_query(self, data: bytes, addr: tuple) -> None:
        """Check if an incoming query matches our service and schedule a response."""
        if any(self._is_ours_to_answer(name.rstrip(".").lower(), qtype)
               for name, qtype in _parse_query_questions(data)):
            self._answer_query()

    def _is_ours_to_answer(self, name: str, qtype: int) -> bool:
        """Whether the record set answers a question for ``name`` (lower case,
        no last dot).

        An address question for "<hostname>.local" is what a device sends when
        someone types the hostname URL from the setup screen or Panel Access
        card. Hosts with a native mDNS responder (Windows, avahi) answer it
        themselves, but appliance deployments have no other responder, so it
        is answered here: with the A record, and, asked for an IPv6 address,
        that there is none, where that is this advertiser's to say.
        """
        if name == f"{self._hostname}.local".lower():
            return qtype == DNS_TYPE_A or (qtype == DNS_TYPE_AAAA and self._holds_the_name_alone())
        if name == f"{self._instance_name}.{SERVICE_TYPE}".rstrip(".").lower():
            return True
        return qtype == DNS_TYPE_PTR and name == SERVICE_TYPE.rstrip(".").lower()

    def _holds_the_name_alone(self) -> bool:
        """Whether nothing else on this computer answers for its host name, so
        saying which addresses it does not have cannot deny one that another
        responder gives out."""
        return self._name_is_made or (self._sock is not None and _only_responder_here(self._sock))

    def _answer_query(self) -> None:
        """Answer a query that names this instance: at once, or, inside a
        second of the last record set, once that second has passed
        (``QUERY_ANSWER_INTERVAL``). A query that arrives while an answer waits
        is answered by it, so a burst of queries sends at most one record set
        per adapter per second. The startup announcements, the periodic one and
        the goodbye are never held.
        """
        if self._held_answer is not None:
            return
        loop = asyncio.get_running_loop()
        hold = 0.0
        if self._last_announced is not None:
            hold = self._last_announced + QUERY_ANSWER_INTERVAL - loop.time()
        if hold <= 0:
            self._last_announced = loop.time()
            self._spawn(self._send_announcement())
        else:
            self._held_answer = self._spawn(self._answer_after(hold))

    async def _answer_after(self, hold: float) -> None:
        """The held query answer: sent when ``hold`` seconds have passed,
        unless the advertiser stopped meanwhile (its goodbye already said the
        records are gone)."""
        try:
            await asyncio.sleep(hold)
        finally:
            self._held_answer = None
        if self._running:
            await self._send_announcement()

    def _spawn(self, coro: Coroutine[Any, Any, None]) -> asyncio.Task:
        """Run a query answer as a tracked task.

        Tracked (not a detached ``create_task``) so ``stop()`` can cancel and
        await it before closing the socket. Otherwise a query that arrives
        during shutdown races its send against a torn-down socket.
        """
        task = asyncio.create_task(coro)
        self._announce_tasks.add(task)
        task.add_done_callback(self._announce_tasks.discard)
        task.add_done_callback(self._on_task_done)
        return task

    async def _send_record_set(self, ttl: int) -> None:
        """Send the full record set once per joined interface.

        Each interface's announcement carries that interface's own IP in
        the A record, so a panel app on any attached network resolves an
        address it can actually reach (multi-NIC hosts: corporate / AV /
        control VLANs each hear their own).
        """
        if not self._sock:
            return
        loop = asyncio.get_running_loop()
        if ttl:
            self._last_announced = loop.time()
        alone = self._holds_the_name_alone()
        for iface in self._joined_ips or [ANY_INTERFACE]:
            # The INADDR_ANY fallback can't know its interface; re-detect
            # the primary IP each time (handles interface changes).
            ip = iface if iface != ANY_INTERFACE else _get_local_ip()
            records = build_announcement_records(
                instance_name=self._instance_name,
                service_type=SERVICE_TYPE,
                hostname=self._hostname,
                ip=ip,
                port=self._service_port,
                txt_pairs=self._build_txt_pairs(),
                ttl=ttl,
            )
            if alone:
                records.append(no_other_address_record(self._hostname, min(ttl, NO_OTHER_ADDRESS_TTL)))
            packet = build_dns_response(records)
            try:
                if iface != ANY_INTERFACE:
                    self._sock.setsockopt(
                        socket.IPPROTO_IP,
                        socket.IP_MULTICAST_IF,
                        socket.inet_aton(iface),
                    )
                # Executor + plain sendto, NOT loop.sock_sendto: uvloop (the
                # event loop on Linux deployments) does not implement
                # sock_sendto and raises NotImplementedError, which killed
                # the advertiser at startup on every Linux install.
                await loop.run_in_executor(
                    None, self._sock.sendto, packet, (MDNS_ADDR, MDNS_PORT),
                )
            except OSError as e:
                log.debug("mDNS: Failed to send via %s: %s", iface, e)

    async def _send_announcement(self) -> None:
        """Send a full mDNS announcement with current state."""
        await self._send_record_set(DEFAULT_TTL)

    async def _send_goodbye(self) -> None:
        """Send goodbye packet (TTL=0) to flush caches."""
        await self._send_record_set(0)

    def _build_txt_pairs(self) -> dict[str, str]:
        """Build TXT record key=value pairs.

        ``scheme`` is included only when TLS is enabled. Readers that don't
        see the key should default to ``"http"`` — keeps older panel apps
        working through the HTTP-to-HTTPS redirect listener.
        """
        pairs = {
            "name": self._display_name,
            "id": self._instance_id,
            "version": self._version,
            "path": "/panel",
        }
        if self._tls_enabled:
            pairs["scheme"] = "https"
        return pairs

    @staticmethod
    def _on_task_done(task: asyncio.Task) -> None:
        """Log unhandled exceptions from a background task (responder/announce)."""
        if task.cancelled():
            return
        exc = task.exception()
        if exc:
            log.error("mDNS responder task failed: %s", exc, exc_info=exc)
