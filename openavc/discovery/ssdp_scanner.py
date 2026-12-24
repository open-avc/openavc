"""SSDP/UPnP scanner for device discovery.

Sends M-SEARCH multicast on 239.255.255.250:1900 and collects responses.
Optionally fetches UPnP device description XML for rich identification.
Uses only stdlib: asyncio, socket, http, xml.

References:
  - UPnP Device Architecture 1.0 (SSDP section)
  - HTTP/1.1 (RFC 2616) — SSDP response format
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
import struct
from dataclasses import dataclass, field as dataclass_field
from typing import Any, Callable

from openavc.discovery.multicast import (
    ANY_INTERFACE,
    join_group_on_interfaces,
    readable,
    send_per_interface,
    set_shared_port_reuse,
)
from openavc.discovery import answer_ports
from openavc.discovery.http_fetch import http_get
from openavc.discovery.network_scanner import get_interface_ips
from openavc.discovery.result import Evidence, SignalTier
from openavc.discovery.upnp_description import (
    SAID_FIELDS,
    UPnPDescription,
    description_order,
    location_order,
    parse_description,
    port_in,
    upnp_model,
)

log = logging.getLogger("discovery.ssdp")

# SSDP constants
SSDP_ADDR = "239.255.255.250"
SSDP_PORT = 1900

# M-SEARCH request template
M_SEARCH_TEMPLATE = (
    "M-SEARCH * HTTP/1.1\r\n"
    "HOST: 239.255.255.250:1900\r\n"
    'MAN: "ssdp:discover"\r\n'
    "ST: {search_target}\r\n"
    "MX: 3\r\n"
    "\r\n"
)

# Search targets — general + AV-relevant types
SEARCH_TARGETS = [
    "ssdp:all",
    "urn:schemas-upnp-org:device:MediaRenderer:1",
    "urn:schemas-upnp-org:device:MediaServer:1",
    "urn:schemas-upnp-org:device:Basic:1",
]

# A device answering ``ssdp:all`` sends one response per advertised type
# (rootdevice, embedded devices, services) — bound how many distinct types
# one IP may accumulate so a chatty or hostile stack can't grow the record
# without limit.
MAX_DEVICE_TYPES_PER_IP = 32

# Cap on distinct sender IPs recorded per scan window — mirrors
# amx_ddp_scanner.MAX_BEACON_SOURCES. A spoofed responder can emit an
# endless stream of distinct source IPs; without this the ``_results`` dict
# (and the description fan-out below) would grow without limit.
MAX_SSDP_SOURCES = 512

# A device can serve several root descriptions (a TV's media renderer on one
# port and its remote control on another), each announced with its own
# LOCATION. Every one is read, up to this many per address.
MAX_DESCRIPTIONS_PER_IP = 8

# UPnP description fetches run concurrently but capped. A scan window can
# accumulate hundreds of responders and — unlike a bounded ping/port sweep —
# each fetch opens an outbound TCP connection, so an uncapped gather would be
# a connection-flood / internal-port-scan amplifier.
MAX_DESCRIPTION_FETCHES = 10

# Capture mode bounds: header sets kept per device (one per response or
# NOTIFY; an ssdp:all responder sends one per type), and the description
# document's size.
MAX_CAPTURED_HEADER_SETS = 64
CAPTURE_DESCRIPTION_BYTES = 256 * 1024


def _named(**values: str | None) -> dict[str, Any]:
    """The values that say something, by name."""
    return {name: value for name, value in values.items() if value}


@dataclass
class SSDPResult:
    """A device discovered via SSDP/UPnP.

    ``locations`` is every description address it announced and
    ``descriptions`` the ones read, by address. ``location``, ``port`` and the
    description fields below are one description's, chosen by a fixed order
    (``description_order``); before any is read, ``location`` is the first in
    ``location_order``.
    """
    ip: str
    port: int | None = None
    usn: str | None = None         # Unique Service Name
    st: str | None = None          # Search Target (most recent response)
    location: str | None = None    # URL to UPnP device description XML
    server: str | None = None      # Server header (often has manufacturer info)
    # Every distinct UPnP type observed for this IP, in arrival order:
    # response ST headers, USN suffixes (uuid:X::<type>), and the
    # devdesc.xml <deviceType>. A device answering ssdp:all responds once
    # per advertised type, and drivers fingerprint the family device-type
    # URN — which is NOT necessarily the last response to arrive, so a
    # single last-writer-wins ``st`` cannot carry the match.
    device_types: list[str] = dataclass_field(default_factory=list)
    locations: list[str] = dataclass_field(default_factory=list)
    descriptions: dict[str, UPnPDescription] = dataclass_field(default_factory=dict)
    # Where each type was announced: the description address its message gave,
    # None for a message that gave none. Empty for a type heard only with an
    # address past the cap.
    _heard_at: dict[str, set[str | None]] = dataclass_field(default_factory=dict, repr=False)
    # Fields populated from the chosen UPnP XML description
    friendly_name: str | None = None
    manufacturer: str | None = None
    model_name: str | None = None
    model_number: str | None = None
    serial_number: str | None = None
    udn: str | None = None         # Unique Device Name
    # Capture mode only (SSDPScanner(capture=True)): every header set this
    # device sent, and its description document as fetched.
    raw_headers: list[dict[str, str]] = dataclass_field(default_factory=list)
    description_head: str | None = None
    description_xml: str | None = None

    def __post_init__(self) -> None:
        if self.location and not self.locations:
            self.locations = [self.location]

    def note_location(self, location: str | None) -> None:
        """Record one description address the device announced, deduplicated
        and capped (``MAX_DESCRIPTIONS_PER_IP``)."""
        if not location:
            return
        if location not in self.locations and len(self.locations) < MAX_DESCRIPTIONS_PER_IP:
            self.locations.append(location)
        if not self.descriptions:
            self._point_at(self.locations_in_order()[0])

    def locations_in_order(self) -> list[str]:
        """The description addresses, in the order they are fetched."""
        return sorted(self.locations, key=location_order)

    def web_ports(self) -> dict[int, str]:
        """The port each announced description names, with its scheme."""
        return {
            port: "https" if location.lower().startswith("https:") else "http"
            for location in self.locations_in_order()
            if (port := port_in(location))
        }

    def _point_at(self, location: str) -> None:
        self.location = location
        self.port = port_in(location) or self.port

    def add_description(self, description: UPnPDescription) -> None:
        """Keep one description read, and show the device's fields from the
        one that leads (``description_order``)."""
        if description.location not in self.locations:
            self.locations.append(description.location)
        self.descriptions[description.location] = description
        self.note_device_type(description.device_type, description.location)
        lead = self.descriptions_in_order()[0]
        self._point_at(lead.location)
        for name in SAID_FIELDS:
            setattr(self, name, getattr(lead, name))

    def descriptions_in_order(self) -> list[UPnPDescription]:
        """The descriptions read, the one the device's fields come from first."""
        return sorted(self.descriptions.values(), key=description_order)

    def types_at(self, description: UPnPDescription) -> list[str]:
        """The types the device announced with ``description``'s address, and,
        for the one that leads, those it announced with no address at all."""
        leads = description.location == (self.location or "")
        return [t for t in self._types() if self._heard_with(t, description.location, leads)]

    def _heard_with(self, device_type: str, location: str, leads: bool) -> bool:
        heard = self._heard_at.get(device_type, {None})
        return location in heard or (leads and heard == {None})

    def note_device_type(self, value: str | None, location: str | None = None) -> None:
        """Record one observed UPnP type identifier, deduplicated, and the
        description address its message gave (``location``).

        Per-unit ``uuid:*`` identifiers are skipped — no driver rule can
        meaningfully claim one. ``upnp:rootdevice`` is kept: paired with a
        description filter it is a legitimate fingerprint for devices that
        advertise nothing more specific.
        """
        if not value:
            return
        v = value.strip()
        if not v or v.lower().startswith("uuid:"):
            return
        if v not in self.device_types:
            if len(self.device_types) >= MAX_DEVICE_TYPES_PER_IP:
                return
            self.device_types.append(v)
        heard = self._heard_at.setdefault(v, set())
        if location is None or location in self.locations:
            heard.add(location)

    def to_device_info(self, *, join_model_number: bool = True) -> dict[str, Any]:
        """Convert to a dict suitable for merge_device_info().

        ``model`` is the description's modelName with its modelNumber after
        it, a label for a Discovery card. ``join_model_number=False`` keeps
        modelName alone (the device audit, which reports the two apart:
        a driver's SSDP ``model:`` filter reads modelName only).
        """
        info: dict[str, Any] = {}

        if self.friendly_name:
            info["device_name"] = self.friendly_name
        if self.manufacturer:
            info["manufacturer"] = self.manufacturer

        model = upnp_model(self.model_name, self.model_number if join_model_number else None)
        if model or self.model_number:
            info["model"] = model or self.model_number

        if self.serial_number:
            info["serial_number"] = self.serial_number

        # Build ssdp_info dict for the device record
        ssdp_info: dict[str, Any] = {}
        if self.usn:
            ssdp_info["usn"] = self.usn
        if self.st:
            ssdp_info["st"] = self.st
        if self.server:
            ssdp_info["server"] = self.server
        if self.location:
            ssdp_info["location"] = self.location
        if self.udn:
            ssdp_info["udn"] = self.udn
        if ssdp_info:
            info["ssdp_info"] = ssdp_info

        # No category: a UPnP device type is too broad to say one (a speaker
        # is a MediaRenderer too), so it comes from the identifying driver.
        return info

    def to_evidence_records(self) -> list[Evidence]:
        """Emit one passive_listener Evidence record per observed UPnP type
        and description it was announced with.

        A driver's ``ssdp:`` fingerprint names the family device-type URN,
        which is just one of the several types a device advertises — every
        distinct observed type gets a record so the matcher can find the
        claimed one regardless of response arrival order. A type announced
        with two descriptions gets a record for each, with what that one says,
        so a driver's ``model:`` filter finds its own whichever was heard
        last; two that say the same are one. The records run in the
        descriptions' fixed order, a type whose description was not read last.
        Empty when no type was observed at all (e.g. a response with only
        USN/Location).
        """
        records: list[Evidence] = []
        for device_type, said in self._announced():
            data = self._evidence_data(device_type, said)
            if not any(record.data == data for record in records):
                records.append(Evidence(
                    tier=SignalTier.PASSIVE_LISTENER,
                    source=f"ssdp:{device_type}",
                    data=data,
                ))
        return records

    def _announced(self) -> list[tuple[str, UPnPDescription]]:
        """Each type observed, with the description that says what it is (one
        that names nothing when it was not read)."""
        said = [(t, d) for d in self._said() for t in self.types_at(d)]
        described = {t for t, _ in said}
        unread = UPnPDescription("")
        return [*said, *((t, unread) for t in self._types() if t not in described)]

    # A result built directly (tests, companions) may set ``st`` and the
    # description fields without note_device_type and add_description: its
    # one type is ``st``, and its one description is its own fields.

    def _types(self) -> list[str]:
        return self.device_types or [t for t in (self.st,) if t]

    def _said(self) -> list[UPnPDescription]:
        return self.descriptions_in_order() or [UPnPDescription(
            self.location or "", **{name: getattr(self, name) for name in SAID_FIELDS},
        )]

    def _evidence_data(self, device_type: str, said: UPnPDescription) -> dict[str, Any]:
        """One record's data: the type, and what its description says.

        The description's fields double as the matcher's observed-field map
        (``txt``), so ssdp rules can filter on model/manufacturer the way
        mdns rules filter on TXT records.
        """
        from openavc.discovery.tier_matcher import KIND_SSDP

        txt = _named(
            manufacturer=said.manufacturer, model=said.model_name, friendly_name=said.friendly_name,
        )
        return {
            "kind": KIND_SSDP,
            "source_id": device_type,
            **txt,
            **_named(model_number=said.model_number, server=self.server),
            **({"txt": txt} if txt else {}),
        }


class SSDPScanner:
    """SSDP/UPnP device scanner.

    Sends M-SEARCH multicast and collects responses. Optionally fetches
    UPnP device description XML for rich device identification.
    Uses only stdlib (socket, asyncio, xml).
    """

    def __init__(
        self,
        control_ip: str = "",
        capture: bool = False,
        on_message: Callable[[str, dict[str, Any]], None] | None = None,
        fetch_scope: Callable[[str], bool] | None = None,
    ) -> None:
        """``control_ip``: bind outbound multicast to this interface IP.
        Empty = OS default route. Required for the multi-NIC AV scenario
        where the control VLAN is not the default route.

        ``fetch_scope``: the addresses whose UPnP description this scanner
        may fetch (None: every device it hears). A scan passes the subnets
        it was asked to scan: a device heard outside them is listed from its
        announcement and nothing is sent to it.

        ``capture``: keep every header set each device sent and its whole
        description document (status line and headers included, up to
        ``CAPTURE_DESCRIPTION_BYTES``), for a single-device check. Off in
        normal scans, which keep only what they parse.

        ``on_message``: called with the sender's address and what one
        message said, for every message this listener accepts, before it is
        folded into the results (which keep the latest only). For a check
        that needs to know when a device said something (the device audit's
        power cycle hears a device announce itself as it boots). A failing
        callback is logged and ignored. A byebye is passed on too: it is
        what a device says as it leaves.
        """
        self._capture = capture
        self._on_message = on_message
        self._fetch_scope = fetch_scope
        # Two sockets with distinct jobs. ``_search_sock`` is bound to an
        # ephemeral port: it sends the M-SEARCH and receives the unicast
        # replies. ``_sock`` is bound to the well-known SSDP port 1900 and
        # joined to the group purely to hear passive NOTIFY beacons. They are
        # split because a socket bound to 1900 does NOT reliably receive the
        # unicast M-SEARCH replies on BSD-derived stacks (macOS): the reply,
        # addressed to the querier's source port, is delivered elsewhere, so a
        # single 1900-bound socket sees the NOTIFY beacons but misses the
        # M-SEARCH answers — which is where the identifying device-type URNs
        # live. An ephemeral source port receives them every time.
        self._sock: socket.socket | None = None
        self._search_sock: socket.socket | None = None
        self._running = False
        self._results: dict[str, SSDPResult] = {}  # keyed by IP
        self._cap_warned = False
        self._control_ip = control_ip
        # Interface IPs M-SEARCH goes out on (one send per entry; responses
        # come back unicast to the bound port regardless of interface).
        self._send_ifaces: list[str] = []
        # Environment failure that kept the scanner from working at all —
        # surfaced as a scan warning (see MDNSScanner.env_error).
        self.env_error: str | None = None

    @property
    def results(self) -> dict[str, SSDPResult]:
        return dict(self._results)

    async def scan(
        self,
        timeout: float = 5.0,
        fetch_descriptions: bool = True,
    ) -> dict[str, SSDPResult]:
        """Send M-SEARCH and collect responses.

        Args:
            timeout: How long to listen for responses.
            fetch_descriptions: Whether to fetch UPnP XML descriptions.

        Returns:
            Dict of IP -> SSDPResult for discovered devices.
        """
        self._results.clear()
        self._cap_warned = False
        self._running = True
        self.env_error = None

        # The search socket carries the M-SEARCH and its replies — it is the
        # one the scan cannot work without.
        try:
            self._search_sock = _create_search_socket(control_ip=self._control_ip)
        except OSError as e:
            log.warning("Could not create SSDP search socket: %s", e)
            self.env_error = f"SSDP scanner unavailable: {e}"
            return {}

        # The NOTIFY-listen socket (bound to 1900, joined to the group) is
        # best-effort: passive beacons are a bonus on top of the active
        # M-SEARCH, and binding 1900 can fail (another SSDP stack holds it, or
        # the group join fails). Losing it must not sink the whole scan.
        try:
            self._sock = _create_ssdp_socket(control_ip=self._control_ip)
        except OSError as e:
            log.debug("SSDP NOTIFY-listen socket unavailable (M-SEARCH still runs): %s", e)
            self._sock = None

        # M-SEARCH goes out once per interface so it reaches every attached
        # network even without a multicast route in the main table. With a
        # control interface configured, that one interface is the list.
        if self._control_ip:
            self._send_ifaces = [self._control_ip]
        else:
            self._send_ifaces = get_interface_ips() or [ANY_INTERFACE]

        try:
            await self._search_and_listen(timeout, fetch_descriptions)
        except asyncio.CancelledError:
            # As the mDNS scan's: the cancel goes on once the socket is
            # closed, and what was heard stays on ``results``.
            log.debug("SSDP scan cancelled")
            raise
        except Exception:
            log.warning("SSDP scan error", exc_info=True)
        finally:
            self._running = False
            self._close_socket()

        log.info("SSDP scan found %d devices", len(self._results))
        return dict(self._results)

    async def _search_and_listen(self, timeout: float, fetch_descriptions: bool) -> None:
        """Send M-SEARCH for each search target, listen for the responses,
        then optionally fetch each device's UPnP description XML."""
        await self._send_searches()
        await self._listen(timeout)
        if fetch_descriptions:
            await self._fetch_descriptions()

    async def stop(self) -> None:
        """Stop the SSDP scanner."""
        self._running = False
        self._close_socket()

    async def fetch_description(self, ip: str) -> bool:
        """Fetch the UPnP descriptions of the device at ``ip`` now, one at a
        time.

        For a listener that keeps running (a device audit's), where the fetch
        a scan makes when its listen window closes never comes. Same guard as
        a scan's fetch: only the address the device itself announced. True
        when a description was read.
        """
        result = self._results.get(ip)
        if result is None:
            return False
        for location in result.locations_in_order():
            await self._fetch_single_description(result, location)
        return bool(result.description_xml or result.friendly_name or result.model_name)

    async def _send_searches(self) -> None:
        """Send M-SEARCH for each search target, once per interface.

        Sent from the ephemeral search socket so the unicast replies come
        back to a port that reliably receives them (see ``__init__``).
        """
        if not self._search_sock:
            return

        total_sent = 0
        loop = asyncio.get_event_loop()
        for target in SEARCH_TARGETS:
            try:
                message = M_SEARCH_TEMPLATE.format(search_target=target)
                total_sent += await loop.run_in_executor(
                    None, send_per_interface,
                    self._search_sock, message.encode("utf-8"),
                    (SSDP_ADDR, SSDP_PORT), self._send_ifaces,
                )
            except OSError as e:
                log.debug("Failed to send M-SEARCH for %s: %s", target, e)

            await asyncio.sleep(0.1)

        if total_sent == 0:
            # Every send on every interface failed — devices were never
            # asked, so an empty result set is an environment problem.
            self.env_error = "SSDP M-SEARCH could not be sent on any interface"
            log.warning(self.env_error)

    async def _listen(self, timeout: float) -> None:
        """Listen for SSDP responses on both sockets.

        The ephemeral search socket carries the unicast M-SEARCH replies; the
        1900-bound socket (when available) carries passive NOTIFY beacons.
        Both are polled together (``readable``) so one blocking recv never
        starves the other.
        """
        socks = [s for s in (self._search_sock, self._sock) if s is not None]
        if not socks:
            return

        loop = asyncio.get_event_loop()
        end_time = loop.time() + timeout

        while self._running and loop.time() < end_time:
            remaining = end_time - loop.time()
            if remaining <= 0:
                break

            try:
                ready = await loop.run_in_executor(
                    None, readable, socks, min(remaining, 0.5)
                )
                for sock in ready:
                    try:
                        data, addr = sock.recvfrom(4096)
                    except (BlockingIOError, socket.timeout):
                        continue
                    self._process_response(data, addr[0])
            except OSError:
                if self._running:
                    log.debug("SSDP socket error during listen", exc_info=True)
                break

    def _process_response(self, data: bytes, sender_ip: str) -> None:
        """Parse an SSDP response."""
        try:
            text = data.decode("utf-8", errors="replace")
        except (UnicodeDecodeError, LookupError):
            return

        headers = parse_ssdp_response(text)
        if not headers:
            return

        # Skip if this is our own M-SEARCH being echoed back
        if text.startswith("M-SEARCH"):
            return

        if self._on_message is not None:
            try:
                self._on_message(sender_ip, {
                    "kind": "notify" if text.startswith("NOTIFY") else "response",
                    **{k: headers[k] for k in ("nts", "nt", "st", "usn", "location") if k in headers},
                })
            except Exception:
                log.debug("SSDP message callback failed", exc_info=True)

        # Unsolicited NOTIFY beacons carry the advertised type in NT (not ST,
        # which only M-SEARCH replies use) and announce departures via NTS.
        # An ssdp:byebye means the device is leaving — drop any record for it.
        if headers.get("nts") == "ssdp:byebye":
            self._results.pop(sender_ip, None)
            return

        # Create or update result for this IP, subject to the distinct-source
        # cap so a spoofed responder can't grow the dict without limit.
        if sender_ip not in self._results:
            if len(self._results) >= MAX_SSDP_SOURCES:
                if not self._cap_warned:
                    self._cap_warned = True
                    log.warning(
                        "SSDP scanner hit the %d distinct-source cap; "
                        "ignoring new sources for the rest of the scan window",
                        MAX_SSDP_SOURCES,
                    )
                return
            self._results[sender_ip] = SSDPResult(ip=sender_ip)

        result = self._results[sender_ip]
        location = headers.get("location") or None
        result.note_location(location)
        if self._capture and len(result.raw_headers) < MAX_CAPTURED_HEADER_SETS:
            result.raw_headers.append(dict(headers))
        result.usn = headers.get("usn", result.usn)
        # ST is present on M-SEARCH replies; NT carries the type on NOTIFY.
        type_urn = headers.get("st") or headers.get("nt")
        if type_urn:
            result.st = type_urn
        result.server = headers.get("server", result.server)

        # Accumulate every advertised type — an ssdp:all responder sends
        # one response per type, and the family device-type URN a driver
        # fingerprints is rarely the last to arrive.
        result.note_device_type(type_urn, location)
        usn = headers.get("usn") or ""
        if "::" in usn:
            result.note_device_type(usn.split("::", 1)[1], location)

    async def _fetch_descriptions(self) -> None:
        """Fetch every UPnP description each discovered device announced, each
        device's first before any device's second, so one that announces
        several never keeps another's from being read.

        Concurrency-capped: a scan window can accumulate many responders and
        each fetch opens an outbound TCP connection, so an uncapped gather
        would be a connection-flood amplifier. The per-fetch SSRF guard (only
        the responder's own LOCATION is honored) lives in
        ``_fetch_single_description``.
        """
        sem = asyncio.Semaphore(MAX_DESCRIPTION_FETCHES)

        async def fetch_guarded(result: SSDPResult, location: str) -> None:
            async with sem:
                await self._fetch_single_description(result, location)

        wanted = [
            (turn, result, location)
            for result in self._results.values()
            if self._fetch_scope is None or self._fetch_scope(result.ip)
            for turn, location in enumerate(result.locations_in_order())
        ]
        wanted.sort(key=lambda fetch: fetch[0])
        if wanted:
            await asyncio.gather(
                *(fetch_guarded(result, location) for _, result, location in wanted),
                return_exceptions=True,
            )

    async def _fetch_single_description(self, result: SSDPResult, location: str) -> None:
        """Fetch and parse the description at ``location``, one of ``result``'s.

        A UPnP device serves its own description, so a legitimate LOCATION
        host is the responder's own IP. A spoofed SSDP responder can put any
        host:port in LOCATION — honoring an arbitrary host would turn
        discovery into a request-forgery / internal-port-scan primitive — so
        the fetch only proceeds when the LOCATION host is an IP literal equal
        to the sender IP.
        """
        if not _location_host_is_sender(location, result.ip):
            log.debug(
                "Skipping UPnP description fetch for %s: LOCATION host in %s "
                "is not the responder's own IP (possible SSRF attempt)",
                result.ip, location,
            )
            return

        try:
            description = await self._read_description(location)
        except Exception:
            log.debug(
                "Failed to fetch UPnP description from %s",
                location, exc_info=True,
            )
            return
        if description is not None:
            result.add_description(description)

    async def _read_description(self, location: str) -> UPnPDescription | None:
        """The description at ``location``, or None when nothing readable came
        back. In capture mode a document that is no description is kept too,
        naming nothing."""
        if not self._capture:
            xml_text = await _http_get(location, timeout=3.0, source_ip=self._control_ip)
            return parse_description(location, xml_text) if xml_text else None
        fetched = await _http_fetch(
            location, timeout=3.0, source_ip=self._control_ip,
            max_bytes=CAPTURE_DESCRIPTION_BYTES, read_to_end=True,
        )
        if not fetched:
            return None
        head, xml_text = fetched
        description = parse_description(location, xml_text) or UPnPDescription(location)
        description.description_head, description.description_xml = head, xml_text
        return description

    def _close_socket(self) -> None:
        """Safely close both sockets.

        ``shutdown`` before ``close``: the listen loop waits (``readable``) and
        calls ``recvfrom`` in the default executor, and closing the socket from
        another thread does not wake a thread blocked on it on Linux/Windows
        — only ``shutdown`` does. Without it, a cancel/stop leaves that pool
        thread parked until its socket timeout, briefly starving the shared
        executor when many scanners cancel at once. ``shutdown`` raises on
        an unconnected socket (harmless), so its error is ignored.
        """
        for attr in ("_sock", "_search_sock"):
            sock = getattr(self, attr)
            if sock:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    sock.close()
                except OSError:
                    pass
                setattr(self, attr, None)


# --- SSDP Response Parsing ---


def parse_ssdp_response(text: str) -> dict[str, str] | None:
    """Parse an SSDP HTTP-like response into headers dict.

    SSDP responses look like:
        HTTP/1.1 200 OK
        CACHE-CONTROL: max-age=1800
        LOCATION: http://192.168.1.50:49152/description.xml
        SERVER: Linux/3.0, UPnP/1.0, ExampleVendor/1.0
        ST: urn:schemas-upnp-org:device:MediaRenderer:1
        USN: uuid:abc123::urn:schemas-upnp-org:device:MediaRenderer:1

    Also handles NOTIFY messages:
        NOTIFY * HTTP/1.1
        HOST: 239.255.255.250:1900
        ...

    Returns header dict with lowercase keys, or None if not parseable.
    """
    lines = text.strip().split("\r\n")
    if not lines:
        return None

    # First line should be HTTP response or NOTIFY
    first = lines[0]
    if not (first.startswith("HTTP/") or first.startswith("NOTIFY")):
        return None

    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            key, _, value = line.partition(":")
            headers[key.strip().lower()] = value.strip()

    return headers if headers else None


def _location_host_is_sender(location: str, sender_ip: str) -> bool:
    """True only when the LOCATION URL host is an IP literal equal to sender_ip.

    UPnP devices serve their own description, so a legitimate LOCATION host is
    the responder's own address. Rejecting anything else — a different IP, or
    a hostname that would have to be resolved (a DNS-rebinding vector) — keeps
    the description fetch from being pointed at arbitrary internal hosts by a
    spoofed responder.
    """
    match = re.match(r"https?://([^/:]+)", location)
    if not match:
        return False
    try:
        return ipaddress.ip_address(match.group(1)) == ipaddress.ip_address(sender_ip)
    except ValueError:
        return False


# --- UPnP XML Parsing ---


# --- HTTP Fetch ---


async def _http_get(
    url: str, timeout: float = 3.0, source_ip: str = "",
) -> str | None:
    """Minimal HTTP GET using raw sockets. No external dependencies.

    Only supports http:// (not https) — UPnP descriptions are always HTTP.
    ``source_ip`` binds the connection to that local address (the control
    interface); empty lets the OS pick. Returns the body of the first read.
    """
    fetched = await _http_fetch(url, timeout=timeout, source_ip=source_ip)
    return fetched[1] if fetched else None


async def _http_fetch(
    url: str,
    timeout: float = 3.0,
    source_ip: str = "",
    max_bytes: int = 16384,
    read_to_end: bool = False,
) -> tuple[str, str] | None:
    """``_http_get`` returning (status line and headers, body).

    A scan takes the first read of up to 16 KB. ``read_to_end`` keeps
    reading until the server closes, ``max_bytes``, or the timeout, for a
    capture that wants the whole document. The GET itself is discovery's one
    (``http_fetch.http_get``); UPnP descriptions are plain HTTP, so an
    ``https://`` location is not fetched.
    """
    if not url.lower().startswith("http://"):
        return None
    exchange = await http_get(
        url, timeout=timeout, source_ip=source_ip,
        max_bytes=max_bytes, read_to_end=read_to_end,
    )
    if exchange is None or exchange.error:
        return None
    return exchange.head, exchange.body.decode("utf-8", errors="replace")


# --- Socket Creation ---


def _create_ssdp_socket(control_ip: str = "") -> socket.socket:
    """Create the passive-NOTIFY listen socket (bound to SSDP port 1900).

    Binding to the well-known SSDP port and joining 239.255.255.250 lets the
    socket receive unsolicited NOTIFY (ssdp:alive / ssdp:byebye) announcements
    — matching the mDNS and AMX DDP listeners (without the group join, devices
    that only beacon and never answer M-SEARCH for the queried STs are missed).
    The M-SEARCH itself goes out on a separate ephemeral socket
    (``_create_search_socket``) because a 1900-bound socket does not reliably
    receive the unicast M-SEARCH replies on BSD-derived stacks. When
    ``control_ip`` is set the group is joined via that interface only;
    otherwise once per interface with INADDR_ANY as the fallback (see
    ``discovery.multicast``). Raises OSError when the group could not be joined
    on any interface.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    set_shared_port_reuse(sock)

    try:
        # Bind to the well-known port so multicast NOTIFY beacons are heard.
        sock.bind(("", SSDP_PORT))

        joined = join_group_on_interfaces(sock, SSDP_ADDR, control_ip=control_ip)
        if not joined:
            raise OSError(f"could not join {SSDP_ADDR} on any interface")

        sock.setblocking(False)
    except OSError:
        sock.close()
        raise

    return sock


def _create_search_socket(control_ip: str = "") -> socket.socket:
    """Create the M-SEARCH socket (send request + receive replies), on one of
    the scan's answer ports (``answer_ports.bind``) so a host firewall opened
    for them lets the unicast answers in.

    Unlike the NOTIFY-listen socket, this one is NOT bound to port 1900 and
    does NOT join the multicast group: it sends the M-SEARCH from its own
    port and the device's unicast reply comes straight back to it. That
    matters on BSD-derived stacks (macOS), where a socket bound to 1900
    receives the group's NOTIFY traffic but not the unicast M-SEARCH answers —
    so the identifying device-type URNs (which only ride the answers) would be
    lost if the scan listened only on 1900. The outbound multicast interface
    and TTL are pinned per send (see ``send_per_interface``). Raises OSError if
    the socket cannot be created.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        # Not shared: another socket on this port would take its answers.
        answer_ports.bind(sock)
        # TTL for outbound M-SEARCH multicast (per-send IP_MULTICAST_IF is set
        # by send_per_interface).
        sock.setsockopt(
            socket.IPPROTO_IP, socket.IP_MULTICAST_TTL,
            struct.pack("b", 4),
        )
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise

    return sock
