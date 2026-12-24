"""Lightweight mDNS/DNS-SD scanner for device discovery.

Custom implementation using raw UDP multicast sockets + DNS wire format.
No dependency on zeroconf (LGPL). Only uses stdlib: asyncio, socket, struct.

References:
  - RFC 6762: Multicast DNS
  - RFC 6763: DNS-Based Service Discovery
  - RFC 1035: DNS wire format
"""

from __future__ import annotations

import asyncio
import logging
import socket
import struct
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from openavc.discovery.multicast import (
    join_group_on_interfaces,
    send_per_interface,
    set_shared_port_reuse,
)
from openavc.discovery.result import mdns_txt_identity

log = logging.getLogger("discovery.mdns")

# mDNS constants
MDNS_ADDR = "224.0.0.251"
MDNS_PORT = 5353

# DNS record types
DNS_TYPE_A = 1       # IPv4 address
DNS_TYPE_PTR = 12    # Domain name pointer (service discovery)
DNS_TYPE_TXT = 16    # Text records (key=value metadata)
DNS_TYPE_SRV = 33    # Service location (host + port)
DNS_TYPE_AAAA = 28   # IPv6 address (parsed but not used for discovery)
# Record types by name, for a caller's view of one message (``on_message``).
_RECORD_NAMES = {
    DNS_TYPE_A: "A", DNS_TYPE_PTR: "PTR", DNS_TYPE_TXT: "TXT", DNS_TYPE_SRV: "SRV",
    DNS_TYPE_AAAA: "AAAA",
}

DNS_CLASS_IN = 1

# AV-relevant mDNS service types are contributed at runtime by each
# loaded driver's ``mdns:`` fingerprint. Core ships no curated list of
# vendor-specific service types — the matcher resolves those through
# the SignalIndex, with the driver's own registry entry providing the
# protocol/category labels that surface in the UI.
#
# The DNS-SD meta-query enumerates every service type advertised on
# the network. Always included regardless of which drivers are loaded
# so unknown service types surface to the user for catalog growth.
DNS_SD_META_QUERY = "_services._dns-sd._udp.local."

# Generic web UIs and consumer endpoints that have no specific driver
# but enrich already-identified devices. The engine includes these in
# the browse list as a baseline alongside whatever the loaded drivers
# declare in their ``mdns_services:`` blocks.
BASELINE_SERVICE_TYPES = (
    "_http._tcp.local.",
    "_https._tcp.local.",
    "_airplay._tcp.local.",
    "_googlecast._tcp.local.",
    "_raop._tcp.local.",
    "_roku._tcp.local.",
)


# --- DNS Wire Format ---


def encode_dns_name(name: str) -> bytes:
    """Encode a DNS name as wire format labels.

    Example: 'example.local.' -> b'\\x07example\\x05local\\x00'
    """
    result = b""
    # Strip trailing dot if present
    if name.endswith("."):
        name = name[:-1]
    for label in name.split("."):
        encoded = label.encode("utf-8")
        result += struct.pack("B", len(encoded)) + encoded
    result += b"\x00"  # Root label
    return result


def decode_dns_name(
    data: bytes, offset: int, end: int | None = None
) -> tuple[str, int]:
    """Decode a DNS wire format name, handling compression pointers.

    Returns (name_string, new_offset) where new_offset points past the name
    in the original data (after the compression pointer if one was used).

    ``end`` bounds the initial (uncompressed) reading of the name's own
    label bytes. Pass it when the name lives inside a resource record's
    rdata window (``offset + rdlength``) so a short/forged rdlength can't
    let the name bleed into the following record. Compression pointers
    inside the name may still legally jump anywhere earlier in the
    message, so the bound is only enforced until the first pointer is
    followed. Callers decoding a record's own (self-delimiting) owner name
    leave ``end`` unset.
    """
    labels: list[str] = []
    # return_offset tracks where to resume in the original data stream.
    # It's set the first time we encounter a compression pointer.
    return_offset: int | None = None
    # Two separate bounds against malformed packets: pointers followed, and
    # labels read. A name is at most 255 bytes, so at most 127 labels; an
    # IPv6 reverse-address name alone has 34, so labels must not count
    # against the pointer limit.
    max_jumps = 20
    max_labels = 127
    jumps = 0
    visited: set[int] = set()  # Track visited pointer offsets to detect cycles

    while len(labels) < max_labels:
        if offset >= len(data):
            break
        # While still reading the name's own bytes (before any compression
        # pointer), keep them inside the rdata window when one was given.
        if end is not None and return_offset is None and offset >= end:
            break

        length = data[offset]

        if length == 0:
            # End of name
            if return_offset is None:
                return_offset = offset + 1
            break
        elif (length & 0xC0) == 0xC0:
            # Compression pointer (2 bytes)
            if offset + 1 >= len(data):
                break
            if end is not None and return_offset is None and offset + 2 > end:
                break  # Pointer straddles the rdata boundary — reject
            if return_offset is None:
                # Save where to continue reading after this name
                return_offset = offset + 2
            pointer = struct.unpack("!H", data[offset:offset + 2])[0] & 0x3FFF
            if pointer in visited or jumps >= max_jumps:
                break  # Cycle or runaway chain — return what we have
            visited.add(pointer)
            jumps += 1
            offset = pointer
        else:
            # Normal label
            offset += 1
            if offset + length > len(data):
                break
            if end is not None and return_offset is None and offset + length > end:
                break  # Label body spills past the rdata boundary — reject
            label = data[offset:offset + length].decode("utf-8", errors="replace")
            labels.append(label)
            offset += length

    name = ".".join(labels)
    return name, return_offset if return_offset is not None else offset


def build_dns_query(name: str, qtype: int = DNS_TYPE_PTR) -> bytes:
    """Build a DNS query packet for a service type.

    Args:
        name: The DNS name to query (e.g., '_http._tcp.local.')
        qtype: Query type (default: PTR for service discovery)

    Returns:
        Complete DNS packet bytes ready to send.
    """
    # Header: ID=0 (mDNS), flags=0 (standard query), 1 question, 0 answers
    header = struct.pack("!HHHHHH",
                         0,      # Transaction ID (0 for mDNS)
                         0,      # Flags: standard query
                         1,      # Questions count
                         0,      # Answer count
                         0,      # Authority count
                         0)      # Additional count

    # Question section
    qname = encode_dns_name(name)
    question = qname + struct.pack("!HH", qtype, DNS_CLASS_IN)

    return header + question


@dataclass
class DNSRecord:
    """A parsed DNS resource record."""
    name: str
    rtype: int
    rclass: int
    ttl: int
    rdata: bytes
    # Parsed fields (set based on rtype)
    ip: str | None = None          # A record
    target: str | None = None      # PTR or SRV target
    port: int | None = None        # SRV port
    priority: int | None = None    # SRV priority
    weight: int | None = None      # SRV weight
    txt: dict[str, str] = field(default_factory=dict)  # TXT key=value pairs


def parse_dns_packet(data: bytes) -> tuple[list[DNSRecord], list[DNSRecord]]:
    """Parse a DNS response packet.

    Returns (questions_skipped, resource_records).
    Resource records include answers, authority, and additional sections.
    """
    if len(data) < 12:
        return [], []

    # Parse header
    (tx_id, flags, qdcount, ancount, nscount, arcount) = struct.unpack(
        "!HHHHHH", data[:12]
    )

    offset = 12
    records: list[DNSRecord] = []

    # Skip question section
    for _ in range(qdcount):
        if offset >= len(data):
            break
        _name, offset = decode_dns_name(data, offset)
        offset += 4  # Skip QTYPE + QCLASS

    # Parse all resource record sections (answer + authority + additional)
    total_rr = ancount + nscount + arcount
    for _ in range(total_rr):
        if offset >= len(data):
            break

        name, offset = decode_dns_name(data, offset)

        if offset + 10 > len(data):
            break

        rtype, rclass, ttl, rdlength = struct.unpack(
            "!HHIH", data[offset:offset + 10]
        )
        offset += 10

        if offset + rdlength > len(data):
            break

        rdata = data[offset:offset + rdlength]
        record = DNSRecord(
            name=name, rtype=rtype, rclass=rclass & 0x7FFF,
            ttl=ttl, rdata=rdata,
        )

        # Parse rdata based on type. PTR/SRV target names must live inside
        # this record's rdata window; bound the decode to offset+rdlength so
        # a short/forged rdlength can't attribute the next record's name.
        if rtype == DNS_TYPE_A and rdlength == 4:
            record.ip = socket.inet_ntoa(rdata)
        elif rtype == DNS_TYPE_PTR:
            record.target, _ = decode_dns_name(data, offset, end=offset + rdlength)
        elif rtype == DNS_TYPE_SRV and rdlength >= 6:
            record.priority, record.weight, record.port = struct.unpack(
                "!HHH", rdata[:6]
            )
            record.target, _ = decode_dns_name(
                data, offset + 6, end=offset + rdlength
            )
        elif rtype == DNS_TYPE_TXT:
            record.txt = _parse_txt_rdata(rdata)

        records.append(record)
        offset += rdlength

    return [], records


def _parse_txt_rdata(rdata: bytes) -> dict[str, str]:
    """Parse TXT record rdata into key=value pairs.

    TXT records are a series of length-prefixed strings.
    Each string is typically 'key=value' format.
    """
    result: dict[str, str] = {}
    pos = 0
    while pos < len(rdata):
        length = rdata[pos]
        pos += 1
        if pos + length > len(rdata):
            break
        text = rdata[pos:pos + length].decode("utf-8", errors="replace")
        pos += length
        if "=" in text:
            key, _, value = text.partition("=")
            result[key] = value
        elif text:
            result[text] = ""
    return result


# --- mDNS Result ---


@dataclass
class MDNSService:
    """One service instance a device advertises (a PTR/SRV/TXT set)."""
    service_type: str | None = None       # e.g., "_http._tcp.local"
    instance_name: str | None = None      # readable part, e.g., "<vendor> <model>"
    port: int | None = None               # from the SRV record
    target: str | None = None             # SRV target hostname, as sent
    txt_records: dict[str, str] = field(default_factory=dict)


@dataclass
class MDNSResult:
    """A device discovered via mDNS/DNS-SD.

    ``services`` holds every service instance the device advertised, keyed
    by the instance's full DNS name (lowercased), in the order first heard.
    A device commonly advertises a generic type (``_http._tcp``) beside the
    vendor type that identifies it, and both must survive.

    The single-service fields (``service_type``, ``instance_name``,
    ``port``, and ``txt_records``, which is every service's TXT merged) are
    the most recently resolved service, kept for callers that read one
    service per host, such as the plugin API's ``mdns_browse``. Discovery
    reads ``services``.

    ``address_name`` is the host name the device gave in a reverse-address
    record (``9.0.77.10.in-addr.arpa. PTR widget.local.``). That record
    names a host, not a service, so it never becomes one; it stands in for
    the device name and host name when no service supplied them.
    """
    ip: str
    hostname: str | None = None
    port: int | None = None
    service_type: str | None = None       # e.g., "_http._tcp.local."
    instance_name: str | None = None      # e.g., "<vendor> <model>"
    txt_records: dict[str, str] = field(default_factory=dict)
    services: dict[str, MDNSService] = field(default_factory=dict)
    address_name: str | None = None       # e.g., "widget.local", from a reverse-address PTR

    def service_list(self) -> list[MDNSService]:
        """Every advertised service, first heard first.

        A result built directly with the single-service fields and no
        ``services`` (older callers, tests) reads as that one service.
        """
        if self.services:
            return list(self.services.values())
        if any((self.service_type, self.port, self.txt_records, self.instance_name)):
            return [MDNSService(
                service_type=self.service_type,
                instance_name=self.instance_name,
                port=self.port,
                txt_records=dict(self.txt_records),
            )]
        return []

    def to_device_info(self) -> dict[str, Any]:
        """Convert to a dict suitable for merge_device_info().

        What the device says it is comes from one service's own record per
        field: the first, by service type, that gives it. One device's
        services can disagree (a product code on one, a board code on
        another), and the answer must not depend on which was heard last.
        The model a device identified through one of these services shows is
        that service's (``result.identity_of``).
        """
        info: dict[str, Any] = {}
        if self.hostname:
            info["hostname"] = self.hostname
        elif self.address_name:
            info["hostname"] = _display_hostname(self.address_name)

        services = self.service_list()
        said = _said_of_itself(services)
        if self.address_name:
            said.setdefault("device_name", self.address_name)
        info.update(said)

        # Record every raw mDNS service type seen on the wire. Protocol
        # / category labels come from the matched driver's registry
        # entry once the matcher runs in finalize, so core does not
        # ship a service-type → protocol / category dispatch.
        types: list[str] = []
        ports: list[int] = []
        for svc in services:
            if svc.service_type and svc.service_type not in types:
                types.append(svc.service_type)
            # Advertised ports count as open, bar the web defaults the
            # port scan always covers.
            if svc.port and svc.port not in (80, 443) and svc.port not in ports:
                ports.append(svc.port)
        if types:
            info["mdns_services"] = types
        if ports:
            info["open_ports"] = ports

        return info

    def to_evidence(self):
        """Emit a passive_listener Evidence record for the deterministic matcher.

        Returns ``None`` if this MDNSResult does not carry a service type
        (e.g. an A-record-only resolution). The caller should drop those.
        One record for the single-service view; discovery uses
        ``to_evidence_records`` so no advertised service is lost.

        Imports happen locally to avoid a circular import: ``tier_matcher``
        imports from ``result``, and ``result`` is imported by everything.
        """
        if not self.service_type:
            return None
        from openavc.discovery.tier_matcher import evidence_mdns

        return evidence_mdns(
            service_type=self.service_type,
            txt=self.txt_records or None,
            instance_name=self.instance_name,
            port=self.port,
        )

    def to_evidence_records(self) -> list:
        """One passive_listener Evidence record per advertised service.

        Each record carries that service's own TXT and instance name, so a
        driver's TXT filter is checked against the instance it belongs to.
        Services heard only through SRV/TXT, with no PTR naming their type,
        emit nothing (their type is unknown).
        """
        from openavc.discovery.tier_matcher import evidence_mdns

        return [
            evidence_mdns(
                service_type=svc.service_type,
                txt=svc.txt_records or None,
                instance_name=svc.instance_name,
                port=svc.port,
            )
            for svc in self.service_list()
            if svc.service_type
        ]


# Service-type → protocol and service-type → category dispatch tables
# used to live here. They were removed in the discovery rewrite — core
# carries zero vendor-specific service-type knowledge. Drivers
# contribute the same data implicitly: a driver that claims a service
# type as a fingerprint also declares its protocol/category in its
# registry entry, and the matcher pulls both together when it
# identifies a device.


# --- mDNS Scanner ---

# The wait before each time a listener asks for its service types again. A
# question and its answer are multicast, with nothing to say one was lost, and
# on Wi-Fi a few in a hundred are: asked once, a device that offers several
# services is found without one of them. The first wait is over a second
# because a device does not repeat an answer within a second of giving it;
# each later one is twice the last, which keeps the traffic down and still
# reaches a device that sleeps between listens.
REASK_GAPS = (1.5, 3.0, 6.0, 12.0)

# Between two questions, so that a list of them is not sent as one burst.
QUESTION_SPACING = 0.05

# How often the asking looks for a type to ask for that a device just listed.
QUEUE_CHECK_SECONDS = 0.25

# Flood guards, mirroring amx_ddp_scanner.MAX_BEACON_SOURCES and
# ssdp_scanner.MAX_SSDP_SOURCES: every accumulator here can be grown by
# hostile multicast traffic, and unlike the sibling listeners a SINGLE
# source can inflate most of them — fabricated A records mint result IPs,
# fabricated PTR/SRV/TXT names mint pending entries and hostname mappings,
# and DNS-SD enumeration responses mint unknown service types. Past each
# cap, new keys are dropped; existing entries keep updating.
MAX_MDNS_SOURCES = 512
MAX_PENDING_ENTRIES = 1024
MAX_HOSTNAME_ENTRIES = 1024
MAX_ADDRESSES_PER_HOSTNAME = 8
MAX_UNKNOWN_SERVICE_TYPES = 256


class MDNSScanner:
    """Lightweight mDNS/DNS-SD listener for device discovery.

    Listens for multicast DNS advertisements and sends targeted queries
    for AV-relevant service types. Uses only stdlib (socket, struct, asyncio).
    """

    def __init__(
        self,
        control_ip: str = "",
        service_types: list[str] | None = None,
        query_enumerated_types: bool = False,
        enumerated_from: Iterable[str] = (),
        on_message: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        """``control_ip``: bind multicast group join to this interface IP.
        Empty string means INADDR_ANY (default route, all interfaces).
        Required for the multi-NIC AV scenario where the control VLAN
        is not the default route.

        ``service_types``: the list of mDNS service types to PTR-query.
        The engine populates this from the union of every loaded
        driver's ``mdns_services:`` block plus a small baseline of
        consumer-AV types. ``None`` falls back to baseline + DNS-SD
        meta-query, matching the pre-Phase-9 behavior for callers
        that haven't been threaded through.

        ``query_enumerated_types``: also PTR-query every service type a
        device lists in answer to the DNS-SD enumeration, so the device's
        instances of types no driver declares come back with their SRV and
        TXT. Off in normal scans (it multiplies the queries by whatever the
        network enumerates); a single-device check turns it on.

        ``enumerated_from``: with ``query_enumerated_types``, query only the
        types these addresses list, so a single-device check chases the
        device's own types and not every type the network offers. Empty
        means every source.

        ``on_message``: called with the sender's address and what one
        message said, for every message this listener accepts, before it is
        folded into the results (which keep the latest only). For a check
        that needs to know when a device said something (the device audit's
        power cycle hears a device announce itself as it boots). A failing
        callback is logged and ignored.
        """
        self._on_message = on_message
        self._sock: socket.socket | None = None
        self._running = False
        self._results: dict[str, MDNSResult] = {}  # keyed by IP
        # Interface IPs the multicast group join succeeded on (queries are
        # sent once per entry; responses dedup by source IP via _results).
        self._joined_ips: list[str] = []
        # Environment failure that kept the listener from working at all
        # (no socket / no joinable interface). Surfaced as a scan warning
        # so "zero devices" is distinguishable from "listener never ran".
        self.env_error: str | None = None
        # Hostname -> every address its A records listed, most recent last.
        # A device can list a link-local address beside its real one, so the
        # last record heard is not the address to use (see _address_for).
        self._hostname_to_ips: dict[str, list[str]] = {}
        # Instance -> partial data (before we have IP)
        self._pending: dict[str, dict[str, Any]] = {}
        # Service types observed via _services._dns-sd._udp.local.
        # enumeration that no loaded driver claims. Surfaced for
        # catalog-growth telemetry and the unknown-state UI.
        self._unknown_service_types: set[str] = set()
        # Every type each source listed in answer to the DNS-SD
        # enumeration (claimed or not), keyed by the sender's IP.
        self._enumerated_types: dict[str, set[str]] = {}
        self._query_enumerated = query_enumerated_types
        self._enumerated_from = frozenset(enumerated_from)
        # Enumerated types waiting for their own PTR query, and every type
        # ever queued, so each is queued once and asked for again with the
        # rest (only used when query_enumerated_types is on).
        self._query_queue: list[str] = []
        self._queued_types: set[str] = set()
        self._cap_warned = False
        self._pending_cap_warned = False
        self._control_ip = control_ip
        if service_types is None:
            self._service_types: list[str] = list(BASELINE_SERVICE_TYPES) + [DNS_SD_META_QUERY]
        else:
            # Always include the DNS-SD meta-query so unknown types
            # surface for catalog growth even when drivers aren't yet
            # declaring much.
            seen: set[str] = set()
            ordered: list[str] = []
            for st in list(service_types) + [DNS_SD_META_QUERY]:
                norm = st.strip()
                if not norm:
                    continue
                if not norm.endswith("."):
                    norm = norm + "."
                key = norm.lower()
                if key in seen:
                    continue
                seen.add(key)
                ordered.append(norm)
            self._service_types = ordered
        self._known_service_types_lower: frozenset[str] = frozenset(
            s.lower() for s in self._service_types
        )

    @property
    def results(self) -> dict[str, MDNSResult]:
        return dict(self._results)

    async def start(self, duration: float = 10.0) -> dict[str, MDNSResult]:
        """Run mDNS discovery for the specified duration.

        1. Creates UDP multicast socket on 224.0.0.251:5353
        2. Sends PTR queries for each AV service type, and again after each
           of ``REASK_GAPS`` while it listens
        3. Listens for responses, parsing DNS records
        4. Returns discovered devices keyed by IP

        Args:
            duration: How long to listen in seconds, once every service type
                has been asked for the first time.

        Returns:
            Dict of IP -> MDNSResult for discovered devices. A cancelled
            scan raises the cancel once its socket is closed; what it heard
            stays on ``results``.
        """
        self._results.clear()
        self._hostname_to_ips.clear()
        self._pending.clear()
        self._enumerated_types.clear()
        self._query_queue.clear()
        self._queued_types.clear()
        self._running = True
        self._cap_warned = False
        self._pending_cap_warned = False
        self.env_error = None

        try:
            self._sock, self._joined_ips = _create_mdns_socket(
                control_ip=self._control_ip,
            )
        except OSError as e:
            log.warning("Could not create mDNS socket: %s", e)
            self.env_error = f"mDNS listener unavailable: {e}"
            return {}

        # Asked beside the listening, so an answer is read as it comes.
        asking = asyncio.create_task(self._ask())
        try:
            await self._listen(duration + len(self._service_types) * QUESTION_SPACING)
        except asyncio.CancelledError:
            # The cancel goes on to the caller once the socket is closed: a
            # task awaiting a lookup (a driver's reconnect at a stop) ends
            # there, rather than taking the results and carrying on. What
            # was heard stays on ``results`` for a caller that reads it.
            log.debug("mDNS scan cancelled")
            raise
        except Exception:
            log.warning("mDNS scan error", exc_info=True)
        finally:
            self._running = False
            asking.cancel()
            self._close_socket()

        log.info("mDNS scan found %d devices", len(self._results))
        return dict(self._results)

    async def stop(self) -> None:
        """Stop the mDNS listener."""
        self._running = False
        self._close_socket()

    async def _ask(self) -> None:
        """Ask for every service type, again after each of ``REASK_GAPS``,
        and for each type a device lists as it is queued.

        The one place that sends: a question is sent with the socket pinned
        to one interface at a time, so two senders would send each other's
        questions out of the wrong one.
        """
        loop = asyncio.get_running_loop()
        try:
            await self._send_queries()
            for gap in REASK_GAPS:
                due = loop.time() + gap
                while (left := due - loop.time()) > 0:
                    await self._send_queued_queries()
                    await asyncio.sleep(min(left, QUEUE_CHECK_SECONDS))
                await self._send_queries()
            while self._query_enumerated and self._running:
                await self._send_queued_queries()
                await asyncio.sleep(QUEUE_CHECK_SECONDS)
        except Exception:
            log.warning("mDNS queries stopped", exc_info=True)

    async def _send_queries(self) -> None:
        """Send PTR queries for every configured service type, and every type
        a device listed that was queued for a query of its own.

        Each query goes out once per joined interface (IP_MULTICAST_IF
        pinned per send) so it reaches every attached network even when
        the routing table has no multicast route. Responses dedup by
        source IP via ``_results``.
        """
        if not self._sock:
            return

        self._query_queue.clear()
        for service_type in [*self._service_types, *sorted(self._queued_types)]:
            await self._send_query(service_type)
            await asyncio.sleep(QUESTION_SPACING)

    async def _send_query(self, service_type: str) -> None:
        """PTR-query one service type on every joined interface."""
        if not self._sock:
            return
        loop = asyncio.get_event_loop()
        try:
            packet = build_dns_query(service_type, DNS_TYPE_PTR)
            sent = await loop.run_in_executor(
                None, send_per_interface,
                self._sock, packet, (MDNS_ADDR, MDNS_PORT), self._joined_ips,
            )
            if sent == 0:
                log.debug(
                    "mDNS query for %s could not be sent on any interface",
                    service_type,
                )
        except OSError as e:
            log.debug("Failed to send mDNS query for %s: %s", service_type, e)

    async def _send_queued_queries(self) -> None:
        """Query the enumerated types queued since the last pass."""
        while self._query_queue and self._running:
            await self._send_query(self._query_queue.pop(0))
            await asyncio.sleep(QUESTION_SPACING)

    async def _listen(self, duration: float) -> None:
        """Listen for mDNS responses for the specified duration."""
        if not self._sock:
            return

        loop = asyncio.get_event_loop()
        end_time = loop.time() + duration

        while self._running and loop.time() < end_time:
            remaining = end_time - loop.time()
            if remaining <= 0:
                break

            try:
                # Use a short timeout so we can check _running flag
                self._sock.settimeout(min(remaining, 0.5))
                data, addr = await loop.run_in_executor(
                    None, lambda: self._sock.recvfrom(4096)
                )
                self._process_response(data, addr[0])
            except socket.timeout:
                continue
            except OSError:
                if self._running:
                    log.debug("mDNS socket error during listen", exc_info=True)
                break

    def _process_response(self, data: bytes, sender_ip: str) -> None:
        """Process a received mDNS response packet."""
        # A query is what the sender wants to know, not what it is. Its
        # answer section lists records it has already heard from OTHER
        # devices (known-answer suppression), so reading them as the
        # sender's own would put another device's name on its card.
        if not _is_response(data):
            return
        try:
            _, records = parse_dns_packet(data)
        except Exception:
            log.debug("Failed to parse mDNS packet from %s", sender_ip)
            return

        if not records:
            return

        if self._on_message is not None:
            try:
                self._on_message(sender_ip, {
                    "records": [
                        {"type": _RECORD_NAMES.get(rec.rtype, str(rec.rtype)), "name": rec.name}
                        for rec in records[:20]
                    ],
                })
            except Exception:
                log.debug("mDNS message callback failed", exc_info=True)

        # First pass: collect A records for hostname resolution. New
        # hostnames are dropped past the cap; known ones keep updating.
        named: set[str] = set()
        for rec in records:
            if rec.rtype == DNS_TYPE_A and rec.ip and self._remember_address(rec.name, rec.ip):
                named.add(_host_key(rec.name))
        for host in named:
            self._rehome_link_local(host)

        # Second pass: process service records
        touched: set[str] = set()  # Keys modified by this packet
        for rec in records:
            if rec.rtype == DNS_TYPE_PTR and rec.target:
                # PTR: service_type -> instance_name
                service_type = rec.name
                instance_name = rec.target

                # Catch-all enumeration: responses to
                # _services._dns-sd._udp.local. carry advertised service
                # types in the PTR target. Capture unknowns for catalog
                # growth, but don't create a pending entry for them.
                if service_type.lower().rstrip(".").endswith(
                    "_services._dns-sd._udp.local"
                ):
                    self._track_unknown_service_type(instance_name)
                    self._track_enumerated_type(sender_ip, instance_name)
                    continue

                # Reverse-address record (an address's name, as a device
                # announces its own): a host name, never a service. It goes
                # through the pending path like any record from this packet,
                # so the device is found at the same address as before.
                if _is_reverse_address_name(service_type):
                    key = instance_name.lower()
                    entry = self._pending_entry(key)
                    if entry is None:
                        continue
                    touched.add(key)
                    entry["address_name"] = instance_name.rstrip(".")
                    continue

                # Extract human-readable name (everything before the service type)
                readable = _extract_instance_name(instance_name, service_type)

                key = instance_name.lower()
                entry = self._pending_entry(key)
                if entry is None:
                    continue
                touched.add(key)
                entry["service_type"] = service_type
                if readable:
                    entry["instance_name"] = readable

            elif rec.rtype == DNS_TYPE_SRV and rec.target:
                # SRV: instance_name -> hostname + port
                key = rec.name.lower()
                entry = self._pending_entry(key)
                if entry is None:
                    continue
                touched.add(key)
                entry["hostname"] = rec.target
                entry["port"] = rec.port

            elif rec.rtype == DNS_TYPE_TXT and rec.txt:
                key = rec.name.lower()
                entry = self._pending_entry(key)
                if entry is None:
                    continue
                touched.add(key)
                entry.setdefault("txt_records", {}).update(rec.txt)

        # Resolve pending entries into results where we have IPs: a
        # hostname resolves through its A records, this packet's or an
        # earlier one's. Entries from this packet that can't resolve via
        # hostname fall back to the sender's IP (in mDNS, devices respond
        # about themselves from their own address).
        self._resolve_pending(sender_ip, touched)

    def _remember_address(self, hostname: str, ip: str) -> bool:
        """Record that ``hostname``'s A record listed ``ip``.

        Returns False when a cap dropped it: a new hostname past
        MAX_HOSTNAME_ENTRIES, or a new address past
        MAX_ADDRESSES_PER_HOSTNAME. An address heard again moves to the end,
        so the list stays most recent last.
        """
        key = _host_key(hostname)
        listed = self._hostname_to_ips.get(key)
        if listed is None:
            if len(self._hostname_to_ips) >= MAX_HOSTNAME_ENTRIES:
                return False
            listed = self._hostname_to_ips[key] = []
        if ip in listed:
            listed.remove(ip)
        elif len(listed) >= MAX_ADDRESSES_PER_HOSTNAME:
            return False
        listed.append(ip)
        return True

    def _address_for(self, hostname: str, sender_ip: str | None = None) -> str | None:
        """The address ``hostname``'s records belong at, or None if no A record named it.

        A device can list more than one address for its name, and a camera on
        DHCP commonly lists a 169.254 link-local address beside its real one.
        The result belongs where the device can be reached: a routable
        address it listed (the one it sent from, if it listed several, else
        the most recent), then the address it sent from when that is
        routable, and a link-local address only when there is nothing else (a
        device on 169.254 and nowhere else). ``sender_ip`` is passed only for
        records that came in the sender's own packet.
        """
        listed = self._hostname_to_ips.get(_host_key(hostname))
        if not listed:
            return None
        routable = [ip for ip in listed if not _is_link_local(ip)]
        if routable:
            return sender_ip if sender_ip in routable else routable[-1]
        if sender_ip and not _is_link_local(sender_ip):
            return sender_ip
        return listed[-1]

    def _rehome_link_local(self, host_key: str) -> None:
        """Move a result filed at ``host_key``'s link-local address to its routable one.

        A packet that listed only the link-local address files the device's
        services there; once its name also lists a routable address, that
        result moves (merged into any result already at the routable
        address), so the device is one result at an address the scan can
        reach.
        """
        target = self._address_for(host_key)
        if target is None or _is_link_local(target):
            return
        display = _display_hostname(host_key)
        for ip in self._hostname_to_ips.get(host_key, []):
            if not _is_link_local(ip):
                continue
            stranded = self._results.get(ip)
            if stranded is None or (stranded.hostname or "").lower() != display:
                continue
            del self._results[ip]
            kept = self._results.get(target)
            if kept is None:
                stranded.ip = target
                self._results[target] = stranded
            else:
                _fold_result(kept, stranded)

    def _pending_entry(self, key: str) -> dict[str, Any] | None:
        """Get or create the pending entry for ``key``, subject to the cap.

        Returns None once the pending dict holds MAX_PENDING_ENTRIES
        distinct keys — a single hostile responder can mint unlimited
        instance names, so unlike the per-source result cap this one can
        trip without any source spoofing. Existing keys keep updating.
        """
        entry = self._pending.get(key)
        if entry is None:
            if len(self._pending) >= MAX_PENDING_ENTRIES:
                if not self._pending_cap_warned:
                    self._pending_cap_warned = True
                    log.warning(
                        "mDNS listener hit the %d pending-record cap; "
                        "ignoring new instance names for the rest of the "
                        "scan window",
                        MAX_PENDING_ENTRIES,
                    )
                return None
            entry = {}
            self._pending[key] = entry
        return entry

    def _resolve_pending(
        self, sender_ip: str, touched: set[str] | None = None,
    ) -> None:
        """Try to resolve pending entries into MDNSResult objects."""
        resolved_keys: list[str] = []

        for key, pending in self._pending.items():
            in_packet = bool(touched) and key in touched
            ip = None
            hostname = pending.get("hostname", "")
            if isinstance(hostname, str) and hostname:
                ip = self._address_for(hostname, sender_ip if in_packet else None)
            if not ip and in_packet:
                # In mDNS, devices respond about themselves from their
                # own IP. Use the sender's address for entries that
                # were part of this packet but couldn't be resolved.
                ip = sender_ip
            if not ip:
                continue

            # Create or update result. Distinct result IPs are capped per
            # scan window (spoofed sources / fabricated A records); a
            # pending entry whose IP can't be created is dropped rather
            # than left to accumulate.
            if ip not in self._results:
                if len(self._results) >= MAX_MDNS_SOURCES:
                    if not self._cap_warned:
                        self._cap_warned = True
                        log.warning(
                            "mDNS listener hit the %d distinct-source cap; "
                            "ignoring new sources for the rest of the scan "
                            "window",
                            MAX_MDNS_SOURCES,
                        )
                    resolved_keys.append(key)
                    continue
                self._results[ip] = MDNSResult(ip=ip)

            result = self._results[ip]
            address_name = pending.get("address_name")
            if isinstance(address_name, str) and address_name:
                # A device can name itself once per address (IPv4, each
                # IPv6); the first name heard stands.
                if not result.address_name:
                    result.address_name = address_name
                if not any(k != "address_name" for k in pending):
                    # Nothing but the name: no service slot to fill.
                    resolved_keys.append(key)
                    continue
            if pending.get("hostname"):
                hostname_str = pending["hostname"]
                if isinstance(hostname_str, str):
                    result.hostname = _display_hostname(hostname_str)
            if pending.get("port"):
                result.port = pending["port"]
            if pending.get("service_type"):
                result.service_type = pending["service_type"]
            if pending.get("instance_name"):
                result.instance_name = pending["instance_name"]
            if pending.get("txt_records"):
                result.txt_records.update(pending["txt_records"])

            # The same instance in its own slot, so a device's second
            # service never overwrites its first. Pending entries are keyed
            # by instance name, and a later packet about the same instance
            # updates the same slot.
            svc = result.services.get(key)
            if svc is None:
                svc = result.services[key] = MDNSService()
            if pending.get("service_type"):
                svc.service_type = pending["service_type"]
            if pending.get("instance_name"):
                svc.instance_name = pending["instance_name"]
            if pending.get("port"):
                svc.port = pending["port"]
            target = pending.get("hostname")
            if isinstance(target, str) and target:
                svc.target = target
            if pending.get("txt_records"):
                svc.txt_records.update(pending["txt_records"])

            resolved_keys.append(key)

        # Remove resolved entries
        for key in resolved_keys:
            del self._pending[key]

    def _close_socket(self) -> None:
        """Safely close the multicast socket.

        ``shutdown`` before ``close``: the listen loop runs ``recvfrom`` in
        the default executor, and closing the socket from another thread
        does not wake a thread blocked in ``recvfrom`` on Linux/Windows —
        only ``shutdown`` does. Without it, a cancel/stop leaves that pool
        thread parked until its socket timeout, briefly starving the shared
        executor when many scanners cancel at once. ``shutdown`` raises on
        an unconnected socket (harmless), so its error is ignored.
        """
        if self._sock:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _track_unknown_service_type(self, service_type: str) -> None:
        """Record a service type from `_services._dns-sd._udp.` enumeration.

        Filters out hardcoded types we already query so the unknown set
        only contains genuinely new advertisements that may be worth
        adding to the driver catalog.
        """
        normalized = service_type.lower().rstrip(".") + "."
        if normalized in self._known_service_types_lower:
            return
        if normalized in self._unknown_service_types:
            return
        if len(self._unknown_service_types) >= MAX_UNKNOWN_SERVICE_TYPES:
            return
        self._unknown_service_types.add(normalized)
        log.debug("mDNS enumeration discovered unknown service type: %s", normalized)

    def _track_enumerated_type(self, sender_ip: str, service_type: str) -> None:
        """Record a type ``sender_ip`` listed in the DNS-SD enumeration.

        Every type is kept per source, claimed or not, so a single-device
        check can say what the device offers. With
        ``query_enumerated_types`` on, a type nobody has queried yet is
        queued for its own PTR query. Bounded like the other accumulators:
        new sources past the result cap and new types past the unknown-type
        cap are dropped.
        """
        normalized = service_type.lower().rstrip(".") + "."
        types = self._enumerated_types.get(sender_ip)
        if types is None:
            if len(self._enumerated_types) >= MAX_MDNS_SOURCES:
                return
            types = self._enumerated_types[sender_ip] = set()
        if normalized in types or len(types) >= MAX_UNKNOWN_SERVICE_TYPES:
            return
        types.add(normalized)
        if not self._query_enumerated:
            return
        if self._enumerated_from and sender_ip not in self._enumerated_from:
            return
        if (
            normalized in self._known_service_types_lower
            or normalized in self._queued_types
        ):
            return
        self._queued_types.add(normalized)
        self._query_queue.append(normalized)

    @property
    def enumerated_service_types(self) -> dict[str, set[str]]:
        """Types each source listed in the DNS-SD enumeration, by sender IP.

        Caller receives a copy.
        """
        return {ip: set(types) for ip, types in self._enumerated_types.items()}

    @property
    def unknown_service_types(self) -> set[str]:
        """Service types observed via DNS-SD enumeration that we don't query.

        Surfaced for catalog-growth telemetry and the unknown-state UI.
        Caller receives a copy.
        """
        return set(self._unknown_service_types)


def _create_mdns_socket(control_ip: str = "") -> tuple[socket.socket, list[str]]:
    """Create a UDP socket configured for mDNS multicast reception.

    Cross-platform: works on both Windows and Linux. When ``control_ip``
    is set, the multicast group join binds to that interface only,
    so on a multi-homed host (corporate / AV / control VLANs all on one
    machine) we only receive announcements from the chosen network.
    Otherwise the group is joined once per interface IP, with INADDR_ANY
    only as a fallback (see ``discovery.multicast``).

    Returns ``(socket, joined_interface_ips)``. Raises OSError when the
    group could not be joined on any interface — listening on a socket
    that will never hear the group would just masquerade as an empty
    network.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)

    # Allow multiple processes to bind the same port (incl. macOS mDNSResponder)
    set_shared_port_reuse(sock)

    try:
        sock.bind(("", MDNS_PORT))

        joined = join_group_on_interfaces(sock, MDNS_ADDR, control_ip=control_ip)
        if not joined:
            raise OSError(f"could not join {MDNS_ADDR} on any interface")

        # Set TTL for multicast packets (mDNS uses TTL=255)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)

        # Non-blocking for asyncio compatibility
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise

    return sock, joined


def _is_response(data: bytes) -> bool:
    """Is ``data`` a DNS response (QR bit set), not a query?"""
    return len(data) >= 12 and bool(data[2] & 0x80)


def _is_reverse_address_name(name: str) -> bool:
    """Is ``name`` a reverse-address name (``...in-addr.arpa``, ``...ip6.arpa``)?"""
    lowered = name.lower().rstrip(".")
    return lowered.endswith(".in-addr.arpa") or lowered.endswith(".ip6.arpa")


def _display_hostname(name: str) -> str:
    """A host name without its trailing dot or ``.local`` suffix."""
    clean = name.rstrip(".")
    if clean.endswith(".local"):
        clean = clean[:-6]
    return clean


def _host_key(name: str) -> str:
    """The key a host name's A records are kept under: lowercase, no trailing dot."""
    return name.lower().rstrip(".")


def _is_link_local(ip: str) -> bool:
    """Is ``ip`` an IPv4 link-local (169.254/16) address?"""
    return ip.startswith("169.254.")


def _said_of_itself(services: list[MDNSService]) -> dict[str, str]:
    """What a device's services say it is (the name it gave, its maker,
    model, firmware and serial), each field from the first service that gives
    it: by service type, then instance name, a service of unknown type last."""
    info: dict[str, str] = {}
    for svc in sorted(services, key=_service_order):
        if svc.instance_name:
            info.setdefault("device_name", svc.instance_name)
        for key, value in mdns_txt_identity(svc.txt_records, svc.service_type).items():
            info.setdefault(key, value)
    return info


def _service_order(svc: MDNSService) -> tuple[bool, str, str]:
    """The order ``_said_of_itself`` reads a device's services in."""
    return (svc.service_type is None, (svc.service_type or "").lower(),
            svc.instance_name or "")


def _fold_result(kept: MDNSResult, stranded: MDNSResult) -> None:
    """Merge ``stranded`` into ``kept``, the same device's result at another address.

    What ``kept`` already says stands; ``stranded`` fills what it lacks and
    adds the services it does not have.
    """
    for name, svc in stranded.services.items():
        kept.services.setdefault(name, svc)
    for k, v in stranded.txt_records.items():
        kept.txt_records.setdefault(k, v)
    for attr in ("hostname", "port", "service_type", "instance_name", "address_name"):
        if not getattr(kept, attr) and getattr(stranded, attr):
            setattr(kept, attr, getattr(stranded, attr))


def _extract_instance_name(full_name: str, service_type: str) -> str | None:
    """Extract the human-readable instance name from a PTR target.

    Example:
        full_name='Acme Foo._example._tcp.local.'
        service_type='_example._tcp.local.'
        returns='Acme Foo'
    """
    # Normalize: strip trailing dots
    full = full_name.rstrip(".")
    stype = service_type.rstrip(".")

    if full.lower().endswith("." + stype.lower()):
        prefix = full[:-(len(stype) + 1)]
        return prefix if prefix else None
    return full if full != stype else None
