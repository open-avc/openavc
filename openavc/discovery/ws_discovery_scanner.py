"""WS-Discovery scanner: asks the network for the types drivers name, and
keeps what each device answers.

IP cameras and video encoders (ONVIF) answer a WS-Discovery Probe on UDP
3702 with a ProbeMatch: the types they offer, their scopes (``onvif://
www.onvif.org/<category>/<value>`` URIs naming the hardware, the name the
device was given, sometimes the manufacturer), the addresses of their
services (XAddrs) and a stable endpoint id.

The rules worth knowing before changing anything here:

* The scan asks only for the types the loaded drivers name
  (``DiscoveryEngine.ws_discovery_types``), one Probe per type, each with a
  fresh MessageID, since strict firmware drops a repeat. With no type named,
  nothing is sent.
* Where a Probe goes is the scan scope's rule
  (``ScanScope.ws_discovery_targets``): the multicast group through each
  interface on a scanned subnet, else each scanned address directly.
* A device is matched on each type's local name, never the prefix in front
  of it, which is the device's own choice (``dn:``, ``tdn:``, ``tds:``).
* Nothing is fetched from an XAddr: what a device answers is all a scan
  reads of it.
* A device that answers from outside the scanned subnets is listed from its
  answer, as a listener's is, and nothing more is sent to it.
* ``results`` outlives a cancelled task, so a scan cut short still merges
  what was heard.

Replies are parsed with defusedxml (no entity expansion, no external
references), and bounded: senders, types, scopes and addresses per device.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import struct
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from urllib.parse import unquote
from xml.sax.saxutils import escape, quoteattr

from defusedxml.ElementTree import ParseError as _XMLParseError
from defusedxml.ElementTree import fromstring as _safe_fromstring

from openavc.discovery import answer_ports
from openavc.discovery.multicast import ANY_INTERFACE, readable, run_then_close

log = logging.getLogger("discovery.ws_discovery")

WSD_GROUP = "239.255.255.250"
WSD_PORT = 3702

# Multicast hop limit: the specification's 1 does not leave a routed AV
# VLAN's edge switch on some networks; 4 still stays on the site.
MULTICAST_TTL = 4

# Distinct senders kept per scan, as the SSDP and AMX DDP listeners cap
# theirs, so a flood of spoofed answers cannot grow the results.
MAX_WSD_SOURCES = 512
# What one device's answers may add up to.
MAX_TYPES_PER_DEVICE = 16
MAX_SCOPES_PER_DEVICE = 64
MAX_XADDRS_PER_DEVICE = 8
# The largest datagram read; a ProbeMatch is a few kilobytes.
MAX_DATAGRAM = 16384

_NS_ENVELOPE = "http://www.w3.org/2003/05/soap-envelope"
_NS_ADDRESSING = "http://schemas.xmlsoap.org/ws/2004/08/addressing"
_NS_DISCOVERY = "http://schemas.xmlsoap.org/ws/2005/04/discovery"
_TO_DISCOVERY = "urn:schemas-xmlsoap-org:ws:2005:04:discovery"
_ACTION_PROBE = "http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe"

_ONVIF_SCOPE = "onvif://www.onvif.org/"

# The scope categories a driver's entry may filter on
# (``WS_DISCOVERY_FILTER_KEYS``).
_FILTER_SCOPES = ("manufacturer", "hardware", "name")
# The evidence keys read from scopes, each with its category.
_EVIDENCE_SCOPES = (
    ("manufacturer", "manufacturer"),
    ("model", "hardware"),
    ("serial_number", "SerialNumber"),
    ("mac_address", "MacAddress"),
)


@dataclass(frozen=True)
class ProbeType:
    """One type a scan asks for: its namespace and its local name."""

    namespace: str
    name: str


def probe_envelope(probe_type: ProbeType) -> bytes:
    """A WS-Discovery Probe for one type, with a fresh MessageID."""
    message_id = f"urn:uuid:{uuid.uuid4()}"
    envelope = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<e:Envelope xmlns:e="{_NS_ENVELOPE}" xmlns:w="{_NS_ADDRESSING}" '
        f'xmlns:d="{_NS_DISCOVERY}" xmlns:t={quoteattr(probe_type.namespace)}>'
        "<e:Header>"
        f"<w:MessageID>{message_id}</w:MessageID>"
        f'<w:To e:mustUnderstand="true">{_TO_DISCOVERY}</w:To>'
        f'<w:Action e:mustUnderstand="true">{_ACTION_PROBE}</w:Action>'
        "</e:Header>"
        "<e:Body><d:Probe>"
        f"<d:Types>t:{escape(probe_type.name)}</d:Types>"
        "</d:Probe></e:Body>"
        "</e:Envelope>"
    )
    return envelope.encode("utf-8")


@dataclass
class ProbeMatch:
    """What one ProbeMatch element says."""

    types: list[str] = field(default_factory=list)
    scopes: list[str] = field(default_factory=list)
    xaddrs: list[str] = field(default_factory=list)
    endpoint_reference: str = ""


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(elem: Any, localname: str) -> Any:
    for child in elem:
        if _localname(child.tag) == localname:
            return child
    return None


def _words(elem: Any) -> list[str]:
    return elem.text.split() if elem is not None and elem.text else []


def type_local_name(qname: str) -> str:
    """A type as a scan matches it: the name after any prefix."""
    return qname.rsplit(":", 1)[-1]


def _envelope_body(data: bytes) -> Any:
    """The SOAP Body of a reply, or None for anything that is not one."""
    try:
        root = _safe_fromstring(data.decode("utf-8", errors="replace"))
    except (_XMLParseError, ValueError):
        return None
    except Exception:  # Catch-all: defusedxml refuses a hostile document with its own errors
        log.debug("WS-Discovery reply refused", exc_info=True)
        return None
    if _localname(root.tag) != "Envelope":
        return None
    return _child(root, "Body")


def _probe_match_elements(body: Any) -> list[Any]:
    """The ProbeMatch elements, in a ProbeMatches or (as some firmware
    writes them) straight under the Body."""
    holder = _child(body, "ProbeMatches")
    within = body if holder is None else holder
    return [el for el in within if _localname(el.tag) == "ProbeMatch"]


def _endpoint_address(element: Any) -> str:
    endpoint = _child(element, "EndpointReference")
    address = _child(endpoint, "Address") if endpoint is not None else None
    return (address.text or "").strip() if address is not None else ""


def _read_probe_match(element: Any) -> ProbeMatch:
    return ProbeMatch(
        types=[type_local_name(t) for t in _words(_child(element, "Types"))],
        scopes=_words(_child(element, "Scopes")),
        xaddrs=_words(_child(element, "XAddrs")),
        endpoint_reference=_endpoint_address(element),
    )


def parse_probe_matches(data: bytes) -> list[ProbeMatch]:
    """Every ProbeMatch in one reply that says something. Empty for anything
    else heard on the port (a Probe, a Hello, a fault, something that is not
    XML)."""
    body = _envelope_body(data)
    if body is None:
        return []
    matches = (_read_probe_match(element) for element in _probe_match_elements(body))
    return [match for match in matches if match.types or match.scopes]


def _append_new(into: list[str], values: Iterable[str], limit: int) -> None:
    for value in values:
        if len(into) >= limit:
            return
        if value and value not in into:
            into.append(value)


@dataclass
class WSDiscoveryResult:
    """A device that answered a WS-Discovery Probe: everything its answers
    said, gathered across the types it answered for."""

    ip: str
    types: list[str] = field(default_factory=list)
    scopes: list[str] = field(default_factory=list)
    xaddrs: list[str] = field(default_factory=list)
    endpoint_reference: str = ""
    # The namespace of each type the scan asked for, by local name: a type
    # the device answered for that was asked carries it in its evidence, so
    # a hint can be written from the record alone.
    asked: dict[str, str] = field(default_factory=dict)

    def add(self, match: ProbeMatch) -> None:
        """Fold one ProbeMatch in, within the per-device bounds."""
        _append_new(self.types, match.types, MAX_TYPES_PER_DEVICE)
        _append_new(self.scopes, match.scopes, MAX_SCOPES_PER_DEVICE)
        _append_new(self.xaddrs, match.xaddrs, MAX_XADDRS_PER_DEVICE)
        if match.endpoint_reference and not self.endpoint_reference:
            self.endpoint_reference = match.endpoint_reference

    def scope_value(self, category: str) -> str | None:
        """The first ``onvif://www.onvif.org/<category>/<value>`` scope's
        value, percent-decoded (a space in a name arrives as ``%20``)."""
        prefix = f"{_ONVIF_SCOPE}{category}/".lower()
        for scope in self.scopes:
            if scope.lower().startswith(prefix):
                value = unquote(scope[len(prefix):]).strip()
                if value:
                    return value
        return None

    def scope_fields(self) -> dict[str, str]:
        """The scopes a driver's entry filters on, by category."""
        found = {}
        for category in _FILTER_SCOPES:
            value = self.scope_value(category)
            if value:
                found[category] = value
        return found

    def to_device_info(self) -> dict[str, Any]:
        """What the answer says of the device, for ``merge_device_info``:
        the name it was given, its hardware as the model, and the maker and
        serial number when it names them."""
        info: dict[str, Any] = {}
        for key, category in (
            ("device_name", "name"),
            ("model", "hardware"),
            ("manufacturer", "manufacturer"),
            ("serial_number", "SerialNumber"),
        ):
            value = self.scope_value(category)
            if value:
                info[key] = value
        return info

    def to_evidence_records(self) -> list:
        """One record per type the device answered for, since a driver
        names one type of the several a device offers."""
        from openavc.discovery.result import Evidence, SignalTier
        from openavc.discovery.tier_matcher import KIND_WS_DISCOVERY

        heard = self._evidence_data()
        return [
            Evidence(
                tier=SignalTier.PASSIVE_LISTENER,
                source=f"{KIND_WS_DISCOVERY}:{type_name}",
                data={"kind": KIND_WS_DISCOVERY, "source_id": type_name,
                      **self._namespace_of(type_name), **heard},
            )
            for type_name in self.types
        ]

    def _namespace_of(self, type_name: str) -> dict[str, str]:
        namespace = self.asked.get(type_name)
        return {"namespace": namespace} if namespace else {}

    def _evidence_data(self) -> dict[str, Any]:
        """What every record of this answer carries: the filter scopes as
        ``txt`` (what a driver's entry is matched against), the maker and
        hardware (as the model), the serial number and MAC address the
        device names, and its scopes, service addresses and endpoint
        reference as heard."""
        heard: dict[str, Any] = {
            "txt": self.scope_fields(),
            **{key: self.scope_value(category) for key, category in _EVIDENCE_SCOPES},
            "scopes": list(self.scopes),
            "xaddrs": list(self.xaddrs),
            "endpoint_reference": self.endpoint_reference,
        }
        return {key: value for key, value in heard.items() if value}


@dataclass(frozen=True)
class ProbeTargets:
    """Where a scan's Probes go: the multicast group through each of
    ``multicast_via`` (an interface address, or ``ANY_INTERFACE`` for the
    system's choice), and each of ``unicast`` directly, on ``port``."""

    multicast_via: tuple[str, ...] = ()
    unicast: tuple[str, ...] = ()
    port: int = WSD_PORT

    def destinations(self) -> list[tuple[str | None, tuple[str, int]]]:
        """Each send as (the interface to pin, or None, and the address)."""
        sends: list[tuple[str | None, tuple[str, int]]] = [
            (via, (WSD_GROUP, self.port)) for via in self.multicast_via
        ]
        sends.extend((None, (host, self.port)) for host in self.unicast)
        return sends


def _create_probe_socket(bind_ip: str) -> socket.socket:
    """The socket the Probes leave from and the answers come back to: one of
    the scan's answer ports (``answer_ports.bind``) on ``bind_ip`` (all
    addresses when empty), which a host firewall is opened for."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        answer_ports.bind(sock, bind_ip)
        sock.setsockopt(
            socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, struct.pack("b", MULTICAST_TTL),
        )
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise
    return sock


def _send(sock: socket.socket, via: str | None, payload: bytes, dest: tuple[str, int]) -> None:
    """One send, through ``via`` when it names an interface. Blocking: run
    in an executor."""
    if via and via != ANY_INTERFACE:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(via))
    sock.sendto(payload, dest)


class WSDiscoveryScanner:
    """Sends a scan's WS-Discovery Probes and keeps the ProbeMatches."""

    def __init__(
        self,
        probe_types: Iterable[ProbeType],
        targets: ProbeTargets,
        control_ip: str = "",
        on_message: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        """``control_ip``: the address the Probes leave from, which the
        answers come back to (empty: the system's choice).

        ``on_message``: called with the sender's address and the types and
        scopes of each ProbeMatch kept, for a check that needs to know when
        a device answered. A failing callback is logged and ignored.
        """
        self._probe_types = tuple(dict.fromkeys(probe_types))
        self._asked = {probe_type.name: probe_type.namespace for probe_type in self._probe_types}
        self._targets = targets
        self._control_ip = control_ip
        self._on_message = on_message
        self._sock: socket.socket | None = None
        self._running = False
        self._results: dict[str, WSDiscoveryResult] = {}
        self._cap_warned = False
        # Environment failure that kept the scanner from asking at all: a
        # scan warning (as the other listeners' ``env_error``).
        self.env_error: str | None = None

    @property
    def results(self) -> dict[str, WSDiscoveryResult]:
        return dict(self._results)

    @property
    def asks(self) -> bool:
        """Whether there is anything to ask, and anywhere to ask it."""
        return bool(self._probe_types and self._targets.destinations())

    async def scan(self, timeout: float = 4.0) -> dict[str, WSDiscoveryResult]:
        """Send every Probe, then keep the answers for ``timeout`` seconds or
        until stopped."""
        self._results.clear()
        self._cap_warned = False
        self.env_error = None
        if not self.asks:
            return {}
        try:
            self._sock = _create_probe_socket(self._control_ip)
        except OSError as exc:
            log.warning("Could not create the WS-Discovery socket: %s", exc)
            self.env_error = f"WS-Discovery scanner unavailable: {exc}"
            return {}
        self._running = True
        await run_then_close(self._ask(timeout), log, "WS-Discovery scan", self._finish)
        log.info("WS-Discovery scan found %d devices", len(self._results))
        return dict(self._results)

    async def stop(self) -> None:
        self._finish()

    def _finish(self) -> None:
        self._running = False
        self._close_socket()

    async def _ask(self, timeout: float) -> None:
        if await self._send_probes():
            await self._listen(timeout)

    async def _send_probes(self) -> bool:
        """One Probe per type to every destination, each with its own
        MessageID. False, and an ``env_error``, when not one could be sent."""
        loop = asyncio.get_running_loop()
        sent = 0
        for probe_type in self._probe_types:
            for via, dest in self._targets.destinations():
                if self._sock is None:
                    return False
                try:
                    await loop.run_in_executor(
                        None, _send, self._sock, via, probe_envelope(probe_type), dest,
                    )
                    sent += 1
                except OSError as exc:
                    log.debug("WS-Discovery Probe to %s failed: %s", dest[0], exc)
        if not sent:
            self.env_error = "WS-Discovery Probe could not be sent on any interface"
            log.warning(self.env_error)
        return bool(sent)

    async def _listen(self, timeout: float) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while self._running and self._sock is not None:
            remaining = end - loop.time()
            if remaining <= 0:
                return
            sock = self._sock
            try:
                ready = await loop.run_in_executor(None, readable, [sock], min(remaining, 0.5))
                if not ready:
                    continue
                data, addr = sock.recvfrom(MAX_DATAGRAM)
            except (BlockingIOError, socket.timeout):
                continue
            except (OSError, ValueError):
                if self._running:
                    log.debug("WS-Discovery socket error during listen", exc_info=True)
                return
            self.process_reply(data, addr[0])

    def process_reply(self, data: bytes, sender_ip: str) -> None:
        """Fold one datagram from ``sender_ip`` into the results."""
        matches = parse_probe_matches(data)
        if not matches:
            return
        result = self._result_for(sender_ip)
        if result is None:
            return
        for match in matches:
            result.add(match)
            self._tell(sender_ip, match)

    def _result_for(self, sender_ip: str) -> WSDiscoveryResult | None:
        result = self._results.get(sender_ip)
        if result is not None:
            return result
        if len(self._results) >= MAX_WSD_SOURCES:
            if not self._cap_warned:
                self._cap_warned = True
                log.warning(
                    "WS-Discovery scanner hit the %d distinct-source cap; "
                    "ignoring new sources for the rest of the scan",
                    MAX_WSD_SOURCES,
                )
            return None
        result = self._results[sender_ip] = WSDiscoveryResult(ip=sender_ip, asked=self._asked)
        return result

    def _tell(self, sender_ip: str, match: ProbeMatch) -> None:
        if self._on_message is None:
            return
        try:
            self._on_message(sender_ip, {"types": list(match.types), "scopes": list(match.scopes)})
        except Exception:  # Catch-all: a caller's callback must not end the scan
            log.debug("WS-Discovery message callback failed", exc_info=True)

    def _close_socket(self) -> None:
        """Close the socket; ``shutdown`` first wakes an executor thread
        waiting on it (see ``SSDPScanner._close_socket``)."""
        sock, self._sock = self._sock, None
        if sock is None:
            return
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
