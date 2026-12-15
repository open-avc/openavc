"""What a discovery scan may contact: the addresses inside the subnets it
covers, decided once when it starts.

The rules worth knowing before changing anything here:

* ``ScanScope`` is the one place a scan's subnets are checked, and what every
  phase asks before it contacts an address (``covers``,
  ``udp_probe_targets``, ``network_edges``); no phase is handed a list of
  subnets. ``DiscoveryEngine.start_scan`` builds it from the ``ScanRequest`` a
  door hands over as it was asked (the Discovery tab's POST
  /api/discovery/scan, the assistant's ``start_discovery_scan``), neither door
  checking a subnet itself, and holds it as the running scan's ``_scope``.
  A request is refused whole, before any Discovery setting is stored, when it
  asks for more than ``MAX_SUBNETS`` subnets, for one that is not an IPv4
  range, or for one larger than the Max subnet size setting.
* A subnet this computer is on that is larger than the limit is skipped, not
  refused: the scan still lists the devices that announce themselves, and its
  warnings name the subnet in the same sentence a refusal gives
  (``too_large``). The scope's subnets leave it out, so no phase after the
  sweep reaches an address inside it.
* The passive listeners hear devices anywhere on the attached networks, and
  those are listed from what they announced, but nothing is sent to them: no
  port scan, no driver probe, no UPnP description fetch. Without that, a scan
  aimed at one address would probe every device that announced itself while
  it listened, and a device that serves one control connection at a time
  would lose its controller's. The same test keeps a community Python
  discovery companion from fabricating a device record for an address outside
  the scanned ranges (discovery/probe_phase.py).
* A /31 or /32 has no network or broadcast address: its addresses are hosts
  (a /32 is a single-device scan), which is why a sweep counts every address
  and a UDP probe goes to each one unicast.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

# The most subnets one scan may be asked for.
MAX_SUBNETS = 10
# The most addresses a scan asks a WS-Discovery question one by one, where
# it covers no network this computer is on. A wider range is left to the
# scan's other signals.
MAX_WS_DISCOVERY_UNICAST = 256
# What a send through no particular interface is written as: the copy of
# ``discovery.multicast.ANY_INTERFACE`` this module keeps, since the network
# code imports this module (tests/test_discovery_ws_discovery.py holds the two
# equal).
_ANY_INTERFACE = "0.0.0.0"
# Max subnet size is a prefix length: the largest subnet a scan sweeps. It is
# held between /8 and /24, and is /20 (about 4,000 addresses) by default.
DEFAULT_LIMIT = 20
_LARGEST_LIMIT = 8
_SMALLEST_LIMIT = 24

_NOT_A_LIST = 'subnets must be a list of CIDR strings (e.g. ["192.168.1.0/24"])'


class ScopeRefused(ValueError):
    """A scan was asked for something it may not contact. The message is the
    sentence the person, or the assistant, reads."""


def too_large(cidr: str, limit: int) -> str:
    """What a scan says about a subnet larger than its limit, refused or
    skipped."""
    return (
        f"{cidr} is larger than the limit (/{limit}) and was not scanned. "
        "Enter a smaller range, or raise the limit in Discovery Settings."
    )


def size_limit(prefix: int) -> int:
    """The Max subnet size setting held to the prefixes it may be: /8 to /24."""
    return max(_LARGEST_LIMIT, min(_SMALLEST_LIMIT, prefix))


def settings_to_store(stored: Mapping[str, Any], sent: Mapping[str, Any]) -> dict[str, Any]:
    """The Discovery settings in ``sent`` to store over ``stored``: each one
    ``stored`` already has, Max subnet size held to ``size_limit``. A value
    of None keeps the stored one: GET /config never returns the SNMP
    community, so a client echoing the settings back sends none.
    """
    kept = {key: value for key, value in sent.items() if key in stored and value is not None}
    if "max_subnet_size" in kept:
        kept["max_subnet_size"] = size_limit(kept["max_subnet_size"])
    return kept


@dataclass(frozen=True)
class ScanRequest:
    """What a door asks a scan for, as it was asked: nothing in it is checked
    until ``start_scan`` builds the scan's ``ScanScope`` from it.

    ``subnets`` are the ranges to scan, else this computer's own subnets;
    ``extra_subnets`` are scanned as well. ``settings`` are the Discovery
    settings the scan runs with (``DiscoveryEngine.apply_settings``), stored
    once it starts; its ``max_subnet_size``, when sent, is this scan's limit.
    """

    subnets: Any = None
    extra_subnets: Any = None
    timeout: float | None = None
    ignore_control_interface: bool = False
    settings: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScanScope:
    """The subnets a scan covers, in the order it reports them, and the
    subnets of this computer it skipped as larger than ``limit``.

    Every phase asks it before contacting an address: ``covers`` (a host to
    ping again, port-scan or probe, a UDP reply's sender, an address a
    companion names, an SSDP description to fetch), ``udp_probe_targets``
    (where a driver's UDP probe goes), ``ws_discovery_targets`` (where a
    WS-Discovery question goes) and ``network_edges`` (the addresses that
    are not hosts). A skipped subnet is in none of them.
    """

    subnets: tuple[str, ...]
    skipped: tuple[str, ...] = ()
    limit: int = DEFAULT_LIMIT

    @property
    def warnings(self) -> list[str]:
        """One sentence for each skipped subnet, for the scan's warnings."""
        return [too_large(cidr, self.limit) for cidr in self.skipped]

    def covers(self, ip: str) -> bool:
        """True if ``ip`` parses as an address inside one of the subnets.

        A malformed ``ip`` or subnet is not covered: the parse is guarded so
        one bad value can't raise into the probe path.
        """
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        for cidr in self.subnets:
            try:
                if addr in ipaddress.ip_network(cidr, strict=False):
                    return True
            except ValueError:
                continue
        return False

    def udp_probe_targets(self) -> list[str]:
        """Where a driver's UDP probe goes (``udp_probe_targets_for``)."""
        return udp_probe_targets_for(self.subnets)

    def network_edges(self) -> set[str]:
        """The addresses that are not hosts (``network_edges_for``)."""
        return network_edges_for(self.subnets)

    def ws_discovery_targets(
        self, interface_ips: Sequence[str],
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Where a WS-Discovery question goes: the interfaces to ask the
        multicast group through, and the addresses to ask one by one.

        The group reaches every device on an interface's network, so it is
        asked through an interface only when a scanned subnet holds that
        interface's address. A scanned subnet holding none of them is asked
        address by address, up to ``MAX_WS_DISCOVERY_UNICAST`` addresses in
        all; past that it is not asked. With no interface address to judge
        by (``interface_ips`` is the system's choice alone), the group is
        asked through it.
        """
        known = [ip for ip in interface_ips if ip and ip != _ANY_INTERFACE]
        if not known:
            return ((_ANY_INTERFACE,), ()) if self.subnets else ((), ())
        via = tuple(ip for ip in known if self.covers(ip))
        return via, _addresses_to_ask(self._subnets_elsewhere(known))

    def _subnets_elsewhere(self, interface_ips: Sequence[str]) -> list[ipaddress.IPv4Network]:
        """The scanned subnets that hold none of ``interface_ips``."""
        nets = (_ipv4_network(cidr) for cidr in self.subnets)
        return [
            net for net in nets
            if net is not None and not any(_holds(net, ip) for ip in interface_ips)
        ]


def scope_for(
    request: ScanRequest, limit: int, detect: Callable[[], list[str]],
) -> ScanScope:
    """The scope ``request`` gives a scan under ``limit``.

    The subnets asked for, else what ``detect`` returns (this computer's own),
    then each extra subnet not already among them. Raises ``ScopeRefused``
    when the request asks for too many subnets, or for one that is not an
    IPv4 range or is larger than ``limit``. ``detect`` is called only when no
    subnets were asked for.
    """
    asked = _as_list(request.subnets)
    extra = _as_list(request.extra_subnets)
    if len(asked) + len(extra) > MAX_SUBNETS:
        raise ScopeRefused(f"Too many subnets (max {MAX_SUBNETS})")
    for cidr in asked + extra:
        _refuse_unless_within(cidr, limit)
    skipped: list[str] = []
    covered = asked
    if not covered:
        covered, skipped = _within_and_over(detect(), limit)
    for cidr in extra:
        if cidr not in covered:
            covered.append(cidr)
    return ScanScope(tuple(covered), tuple(skipped), limit)


def _as_list(value: Any) -> list[str]:
    """A door's subnets as a list of strings; None is none."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(s, str) for s in value):
        raise ScopeRefused(_NOT_A_LIST)
    return list(value)


def _ipv4_network(cidr: str) -> ipaddress.IPv4Network | None:
    """``cidr`` as an IPv4 network (host bits allowed), or None."""
    try:
        return ipaddress.IPv4Network(cidr, strict=False)
    except ValueError:
        return None


def _addresses_to_ask(nets: list[ipaddress.IPv4Network]) -> tuple[str, ...]:
    """Every address of ``nets`` (each one of a /31 or /32), or none when
    they add up to more than ``MAX_WS_DISCOVERY_UNICAST``."""
    if sum(net.num_addresses for net in nets) > MAX_WS_DISCOVERY_UNICAST:
        return ()
    hosts = (
        str(addr) for net in nets for addr in (net if net.prefixlen >= 31 else net.hosts())
    )
    return tuple(dict.fromkeys(hosts))


def _holds(net: ipaddress.IPv4Network, ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in net
    except ValueError:
        return False


def _refuse_unless_within(cidr: str, limit: int) -> None:
    network = _ipv4_network(cidr)
    if network is None:
        raise ScopeRefused(f"Invalid CIDR: {cidr}")
    if network.prefixlen < limit:
        raise ScopeRefused(too_large(cidr, limit))


def _within_and_over(subnets: list[str], limit: int) -> tuple[list[str], list[str]]:
    """``subnets`` split into those within ``limit`` and those larger; one
    that does not parse is in neither."""
    within: list[str] = []
    over: list[str] = []
    for cidr in subnets:
        network = _ipv4_network(cidr)
        if network is None:
            continue
        (within if network.prefixlen >= limit else over).append(cidr)
    return within, over


def _networks_with_edges(subnets: Iterable[str]) -> Iterator[ipaddress.IPv4Network]:
    """Each CIDR that parses and has a network and broadcast address, in
    order: everything below /31. Invalid CIDRs are skipped."""
    for cidr in subnets:
        net = _ipv4_network(cidr)
        if net is not None and net.prefixlen < 31:
            yield net


def broadcast_addresses_for(subnets: Iterable[str]) -> list[str]:
    """Return the directed broadcast address for each CIDR.

    Skips invalid CIDRs and prefixes with no meaningful broadcast
    address (/31 and /32).
    """
    return [str(net.broadcast_address) for net in _networks_with_edges(subnets)]


def network_edges_for(subnets: Iterable[str]) -> set[str]:
    """The network and broadcast address of each CIDR, which are not hosts.

    None for a /31 or /32, whose addresses are the hosts themselves (a /32
    is the target of a single-device scan), or for an invalid CIDR.
    """
    edges: set[str] = set()
    for net in _networks_with_edges(subnets):
        edges.add(str(net.network_address))
        edges.add(str(net.broadcast_address))
    return edges


def udp_probe_targets_for(subnets: Sequence[str]) -> list[str]:
    """Where a driver's UDP probe goes for these subnets.

    The directed broadcast address where a subnet has one. A /31 or /32 has
    none, so the probe goes to each of its addresses unicast instead.
    """
    out = broadcast_addresses_for(subnets)
    for cidr in subnets:
        try:
            net = ipaddress.IPv4Network(cidr, strict=False)
        except ValueError:
            continue
        if net.prefixlen >= 31:
            out.extend(str(ip) for ip in net.hosts() if str(ip) not in out)
    return out


def host_count(net: ipaddress.IPv4Network) -> int:
    """Addresses a sweep of ``net`` pings: all of them from /31 up, since a
    /31 or /32 has no network or broadcast address to leave out."""
    if net.prefixlen >= 31:
        return net.num_addresses
    return max(0, net.num_addresses - 2)
