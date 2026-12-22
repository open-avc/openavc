"""Network scanner — subnet detection, ping sweep, ARP table harvest, NetBIOS."""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import platform
import re
import socket
import struct
from typing import Any, Awaitable, Callable, Iterator

from openavc.discovery import adapter_names, icmp
from openavc.discovery.scan_scope import host_count
from openavc.utils.spawn import CREATE_NO_WINDOW

log = logging.getLogger("discovery.network")

# Platform detection
_IS_WINDOWS = platform.system() == "Windows"
_IS_MACOS = platform.system() == "Darwin"


# Adapter name patterns for virtual/non-physical interfaces.
# These never host real AV devices and just slow down scans. Hyper-V's cards
# on a host read "Hyper-V Virtual Ethernet Adapter" (the "vEthernet (...)"
# connections) and "Hyper-V Virtual Switch Extension Adapter"; a Windows
# guest's card reads "Microsoft Hyper-V Network Adapter" and is that machine's
# real network, so only the host's are named.
_VIRTUAL_ADAPTER_PATTERNS = re.compile(
    r"hyper-v virtual|virtualbox|vmware|vmnet|docker|veth|wsl|"
    r"vEthernet|ham|loopback|pseudo|teredo|isatap|"
    r"vpn|tap-|tun\d|wireguard|nordlynx|mullvad|"
    r"br-[0-9a-f]|cni\d|flannel|calico|virbr|podman",
    re.IGNORECASE,
)

# A Hyper-V host's own card, by description or by connection name.
_HYPERV_HOST_CARD = re.compile(r"hyper-v virtual ethernet|^vethernet \(", re.IGNORECASE)

# Hyper-V gives the cards it makes a MAC from its own range (the Default
# Switch, WSL's, an Internal switch). An External switch's card on the host
# takes over the physical card's MAC along with its address instead.
_HYPERV_MAC_PREFIX = "00155d"


def _is_virtual_adapter(label: str, mac: str = "") -> bool:
    """Whether an adapter is one that carries no network of its own.

    ``label`` is ifaddr's description or the OS's connection name. A Hyper-V
    host card whose MAC is not one Hyper-V made is an External switch's: the
    wired network itself, moved onto ``vEthernet (<switch>)``.
    """
    if not _VIRTUAL_ADAPTER_PATTERNS.search(label):
        return False
    digits = re.sub(r"[^0-9a-f]", "", (mac or "").lower())
    if _HYPERV_HOST_CARD.search(label) and len(digits) == 12:
        return digits.startswith(_HYPERV_MAC_PREFIX)
    return True


def _macs_by_ip() -> dict[str, str]:
    """Each IPv4 address's adapter MAC, from psutil (ifaddr has none).
    Empty when psutil cannot say, which leaves the name filter alone."""
    found: dict[str, str] = {}
    try:
        import psutil

        for addrs in psutil.net_if_addrs().values():
            mac = next((a.address for a in addrs if a.family == psutil.AF_LINK), "")
            for a in addrs:
                if a.family == socket.AF_INET:
                    found[a.address] = mac
    except (ImportError, OSError, RuntimeError) as exc:
        log.debug("Adapter MACs unavailable: %s", exc)
    return found


def _ifaddr_is_virtual(adapter: Any, macs: dict[str, str]) -> bool:
    """``_is_virtual_adapter`` for an ifaddr adapter, its MAC found by address."""
    mac = next(
        (macs[ip.ip] for ip in adapter.ips if isinstance(ip.ip, str) and ip.ip in macs), "",
    )
    return _is_virtual_adapter(adapter.nice_name, mac)


def ips_without_link() -> set[str]:
    """IPv4 addresses held by an adapter that has no link (cable out, radio off).

    ifaddr says which addresses an adapter holds, not whether it is connected,
    and an unplugged adapter keeps a static address on Windows and Linux alike.
    psutil reports link state (on Windows the adapter's operational status, on
    Linux and macOS its RUNNING flag), keyed on Windows by a different adapter
    name than ifaddr's, so the two are joined by address. An address any
    connected adapter also holds stays. Empty when psutil cannot say, so
    nothing is ever hidden on a guess.
    """
    try:
        import psutil

        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except (ImportError, OSError, RuntimeError) as exc:
        log.debug("Adapter link state unavailable: %s", exc)
        return set()
    down: set[str] = set()
    up: set[str] = set()
    for name, entries in addrs.items():
        st = stats.get(name)
        if st is None:
            continue
        for entry in entries:
            if entry.family == socket.AF_INET:
                (up if st.isup else down).add(entry.address)
    return down - up


def get_network_adapters() -> list[dict[str, Any]]:
    """Return all physical network adapters with IP and subnet info.

    Returns list of dicts, e.g.:
        [{"name": "Ethernet 2", "ip": "192.168.1.50", "subnet": "192.168.1.0/24",
          "mac": "aa:bb:cc:dd:ee:ff", "link": True}, ...]

    ``name`` is the OS's own name for the adapter (Windows' connection name),
    else ifaddr's, which on Windows is the hardware description.

    Excludes loopback, link-local, virtual adapters, and IPv6. An adapter with
    no link is listed with ``link: False``: it can still be chosen as the
    control interface (a port about to be cabled), but a scan skips it.
    """
    adapters: list[dict[str, Any]] = []
    no_link = ips_without_link()
    macs = _macs_by_ip()
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            if _ifaddr_is_virtual(adapter, macs):
                continue
            for ip_info in adapter.ips:
                if not isinstance(ip_info.ip, str):
                    continue  # Skip IPv6 tuples
                addr = ip_info.ip
                if addr.startswith("127.") or addr.startswith("169.254."):
                    continue
                try:
                    prefix = ip_info.network_prefix
                    network = ipaddress.IPv4Network(f"{addr}/{prefix}", strict=False)
                    adapters.append({
                        "name": adapter.nice_name,
                        "ip": addr,
                        "subnet": str(network),
                        "link": addr not in no_link,
                    })
                except (ValueError, TypeError):
                    continue
    except ImportError:
        log.warning("ifaddr not installed -- cannot detect network adapters")
    except OSError as exc:
        log.warning("Failed to detect network adapters: %s", exc)

    # Name each adapter the way the OS does, and add its MAC, from psutil
    # (if available), joined by address: on Windows psutil says "Ethernet"
    # where ifaddr says "Realtek ... Controller", so a join by name never
    # matches there. The virtual filter above still reads ifaddr's
    # description ("Hyper-V Virtual Ethernet Adapter"), with psutil's MAC.
    try:
        import psutil
        mac_by_ip: dict[str, str] = {}
        name_by_ip: dict[str, str] = {}
        for name, addrs in psutil.net_if_addrs().items():
            mac = next(
                (a.address for a in addrs if a.family == psutil.AF_LINK), ""
            )
            for a in addrs:
                if a.family == socket.AF_INET:
                    mac_by_ip[a.address] = mac
                    name_by_ip[a.address] = name
        for entry in adapters:
            entry["mac"] = mac_by_ip.get(entry["ip"], "")
            entry["name"] = name_by_ip.get(entry["ip"]) or entry["name"]
    except ImportError:
        for entry in adapters:
            entry.setdefault("mac", "")
    except OSError:
        for entry in adapters:
            entry.setdefault("mac", "")

    return adapters


# Adapters that never carry a network a person would choose, and that Windows
# lists with a link-local address only: Wi-Fi Direct's "Local Area Connection*"
# entries and the Bluetooth network adapter. Only consulted for an adapter with
# no usable address, which is the only way one of them reaches the list below.
_NOT_A_NETWORK_PATTERNS = re.compile(r"bluetooth|local area connection\*", re.IGNORECASE)

# macOS's own interfaces, never a network a person would choose: AirDrop
# (awdl), its low-latency companion (llw), the Wi-Fi access-point interface
# (ap) and Apple silicon's internal network interfaces (anpi). Like the
# pattern above, only consulted for an adapter with no usable address.
_MACOS_INTERNAL_PATTERNS = re.compile(r"^(anpi|awdl|llw|ap)\d+$")

# The Linux kernel's own interfaces, never a network a person would choose:
# the fallback device each tunnel module creates when it loads (sit, ip6tnl,
# ip_vti, ip6_vti, tunl and the GRE family), dummy, and the ifb devices traffic
# shaping uses. Android loads all of them, so appliance hardware listed seven
# in both adapter pickers. Like the patterns above, only consulted for an
# adapter with no usable address.
_LINUX_PSEUDO_PATTERNS = re.compile(
    r"^(dummy|ifb|sit|ip6tnl|ip_vti|ip6_vti|tunl|gre|gretap|erspan|ip6gre|ip6gretap|ip6erspan)\d+$"
)

def _macos_service_devices(services: dict[str, str] | None) -> set[str] | None:
    """The interfaces a macOS network service uses (the list in System
    Settings > Network, ``adapter_names.macos_services``), or None when it
    could not be read.

    macOS gives an interface an address only through a service, so one with
    no service never gets one and is no network to choose. On Apple silicon
    that is each Thunderbolt port (Thunderbolt Bridge, which has a service,
    carries their network) and the "Ethernet Adapter" interfaces that go with
    anpi; their names (en1 to en4 on one Mac) are the same kind of names a
    Mac Pro's second Ethernet port or an older Mac's Wi-Fi have, so the name
    cannot decide. None hides nothing.
    """
    return set(services) if services else None


def get_adapter_inventory() -> list[dict[str, Any]]:
    """One entry per physical adapter, every IPv4 address it holds, and the
    adapters that hold none (unplugged, waiting for DHCP).

        [{"name": "Ethernet", "mac": "aa:bb:...", "addresses":
          [{"ip": "10.20.30.5", "subnet": "10.20.30.0/24"}], "link": True,
          "has_address": True, "link_local": [], "ipv6": ["2001:db8::5"],
          "label": "Ethernet"}, ...]

    ``get_network_adapters`` lists addresses, so an adapter with two appears
    twice and one with none does not appear at all. A choice of adapter has to
    stay visible while its adapter is unplugged, so this list keeps those, from
    psutil, with the same virtual-adapter filter by OS name, never one of the
    Linux kernel's own interfaces (``_LINUX_PSEUDO_PATTERNS``). On macOS such an
    adapter is listed only when it is not one of macOS's own interfaces and a
    network service uses it (``_macos_service_devices``). ``link`` is False
    when the adapter is not connected; an unplugged adapter on Windows still
    reports its static address, and that address cannot be listened on.

    ``link_local`` is the adapter's 169.254 addresses, kept apart from
    ``addresses``: an adapter is listed, chosen and listened on by its other
    addresses only, and ``has_address`` ignores these. Reach devices through
    binds one for a device at a 169.254 address (``transport/endpoint.py``),
    which only a connection from the same link can reach. ``ipv6`` is its IPv6
    addresses, kept apart the same way: Reach devices through binds one for a
    device at an IPv6 address, and nothing else reads them.

    ``label`` is the name a person sees for the adapter
    (``adapter_names``): "Wi-Fi" where macOS and Linux say ``en0`` or
    ``wlp3s0``. ``name`` stays the OS's, which is what a choice stores.
    """
    services = adapter_names.macos_services() if _IS_MACOS else None
    inventory: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in get_network_adapters():
        key = (entry["name"], entry.get("mac", ""))
        item = inventory.setdefault(key, {
            "name": entry["name"],
            "mac": entry.get("mac", ""),
            "addresses": [],
            "link": False,
        })
        item["addresses"].append({"ip": entry["ip"], "subnet": entry["subnet"]})
        item["link"] = item["link"] or bool(entry.get("link", True))

    try:
        import psutil

        stats = psutil.net_if_stats()
        service_devices = _macos_service_devices(services)
        for name, addrs in psutil.net_if_addrs().items():
            if any(item["name"] == name for item in inventory.values()):
                continue
            mac = next((a.address for a in addrs if a.family == psutil.AF_LINK), "")
            if not mac or _is_virtual_adapter(name, mac):
                continue
            if _NOT_A_NETWORK_PATTERNS.search(name) or _LINUX_PSEUDO_PATTERNS.match(name):
                continue
            if any(
                a.family == socket.AF_INET and a.address.startswith("127.")
                for a in addrs
            ):
                continue
            if _IS_MACOS:
                if _MACOS_INTERNAL_PATTERNS.match(name):
                    continue
                if service_devices is not None and name not in service_devices:
                    continue
            st = stats.get(name)
            inventory[(name, mac)] = {
                "name": name,
                "mac": mac,
                "addresses": [],
                "link": bool(st and st.isup),
            }
    except (ImportError, OSError, RuntimeError) as exc:
        log.debug("Adapters without an address unavailable: %s", exc)

    return _completed(list(inventory.values()), services)


def _completed(result: list[dict[str, Any]], services: dict[str, str] | None) -> list[dict[str, Any]]:
    """The inventory's entries with what is read for each adapter as a whole:
    whether it holds an address, its 169.254 and IPv6 addresses and its label."""
    link_local = _link_local_by_adapter()
    ipv6 = _ipv6_by_adapter()
    labels = adapter_names.labels_for(
        [item["name"] for item in result], system=_label_system(), services=services or {},
    )
    for item in result:
        item["has_address"] = bool(item["addresses"])
        item["link_local"] = link_local.get(item["name"], [])
        item["ipv6"] = ipv6.get(item["name"], [])
        item["label"] = labels.get(item["name"], item["name"])
    return result


def _label_system() -> str:
    """Which system's names ``adapter_names`` reads, as this module tells
    them apart."""
    if _IS_MACOS:
        return "Darwin"
    if _IS_WINDOWS:
        return "Windows"
    return "Linux" if platform.system() == "Linux" else ""


def _held_addresses(family: int) -> Iterator[tuple[str, Any]]:
    """Every address of ``family`` this computer holds, as (the OS's name for
    its adapter, psutil's entry): the name the inventory uses. Linux names an
    address added under a label ``eth0:avahi``; it belongs to ``eth0``. None
    when psutil cannot say."""
    try:
        import psutil

        addrs = psutil.net_if_addrs()
    except (ImportError, OSError, RuntimeError) as exc:
        log.debug("Adapter addresses unavailable: %s", exc)
        return
    for name, entries in addrs.items():
        base = name.split(":", 1)[0]
        owner = base if base != name and base in addrs else name
        for entry in entries:
            if entry.family == family:
                yield owner, entry


def _link_local_by_adapter() -> dict[str, list[dict[str, str]]]:
    """Each adapter's 169.254 addresses, by the OS's name for it."""
    found: dict[str, list[dict[str, str]]] = {}
    for owner, entry in _held_addresses(socket.AF_INET):
        if not entry.address.startswith("169.254."):
            continue
        try:
            subnet = str(ipaddress.IPv4Network(
                f"{entry.address}/{getattr(entry, 'netmask', None) or '255.255.0.0'}",
                strict=False,
            ))
        except ValueError:
            subnet = "169.254.0.0/16"
        held = found.setdefault(owner, [])
        if all(a["ip"] != entry.address for a in held):
            held.append({"ip": entry.address, "subnet": subnet})
    return found


def _ipv6_by_adapter() -> dict[str, list[str]]:
    """Each adapter's IPv6 addresses, by the OS's name for it, an fe80:: one
    with the zone a socket needs to bind it: ``fe80::5%eth0`` as Linux and
    macOS write it, and on Windows, where psutil leaves the zone out,
    ``fe80::5%12`` with the number ifaddr has."""
    found: dict[str, list[str]] = {}
    zones: dict[str, int] | None = None
    for owner, entry in _held_addresses(socket.AF_INET6):
        bare, _, zone = entry.address.partition("%")
        try:
            address = ipaddress.IPv6Address(bare)
        except ValueError:
            continue
        if address.is_loopback:
            continue
        if address.is_link_local and not zone:
            zones = _ipv6_zone_numbers() if zones is None else zones
            zone = str(zones.get(str(address)) or "")
        written = f"{address}%{zone}" if zone else str(address)
        held = found.setdefault(owner, [])
        if written not in held:
            held.append(written)
    return found


def _ipv6_zone_numbers() -> dict[str, int]:
    """The zone number of each IPv6 address that has one, from ifaddr."""
    try:
        import ifaddr

        return {
            str(ipaddress.IPv6Address(ip_info.ip[0])): ip_info.ip[2]
            for adapter in ifaddr.get_adapters()
            for ip_info in adapter.ips
            if not isinstance(ip_info.ip, str) and ip_info.ip[2]
        }
    except (ImportError, OSError, ValueError) as exc:
        log.debug("IPv6 zone numbers unavailable: %s", exc)
        return {}


def get_interface_ips() -> list[str]:
    """Non-loopback, non-link-local IPv4 addresses of connected physical adapters.

    Used for per-interface multicast group joins and sends (see
    ``discovery.multicast``). Same adapter filtering as
    ``get_local_subnets``.
    """
    ips: list[str] = []
    no_link = ips_without_link()
    macs = _macs_by_ip()
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            if _ifaddr_is_virtual(adapter, macs):
                continue
            for ip_info in adapter.ips:
                if not isinstance(ip_info.ip, str):
                    continue  # Skip IPv6 tuples
                addr = ip_info.ip
                if addr.startswith("127.") or addr.startswith("169.254."):
                    continue
                if addr in no_link:
                    continue
                if addr not in ips:
                    ips.append(addr)
    except ImportError:
        log.warning("ifaddr not installed -- cannot enumerate interface IPs")
    except OSError as exc:
        log.warning("Failed to enumerate interface IPs: %s", exc)
    return ips


def get_default_route_ip() -> str | None:
    """The address this host would source traffic from to reach the internet.

    A UDP socket to a public address picks a source address from the routing
    table without sending a packet, so it works on an isolated control network
    too. Returns None when there is no route at all.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            addr = s.getsockname()[0]
    except OSError:
        return None
    if not addr or addr.startswith("127."):
        return None
    return addr


async def resolve_address(address: str) -> str:
    """The IPv4 address ``address`` names, or "" when it names none."""
    address = address.strip()
    try:
        return str(ipaddress.IPv4Address(address))
    except ValueError:
        pass
    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(
            loop.getaddrinfo(address, None, family=socket.AF_INET, type=socket.SOCK_STREAM),
            timeout=5.0,
        )
    except (OSError, asyncio.TimeoutError):
        return ""
    for info in infos:
        return str(info[4][0])
    return ""


def get_ranked_interface_ips() -> list[str]:
    """Every reachable IPv4 address of this host, best guess first.

    A multi-homed controller (a control-network NIC alongside the house
    network, or ethernet plus WiFi) has no single correct answer to "what is
    my address" — it depends on which network the person asking is sitting on.
    So rank rather than choose: the default-route address first (the leg most
    likely to reach a laptop), then private LAN addresses, then anything else.
    Callers that need one address take the first; the setup screen shows the
    rest so whoever is at the display can pick the one they can reach.
    """
    default_ip = get_default_route_ip()
    ips = get_interface_ips()

    def rank(addr: str) -> int:
        if addr == default_ip:
            return 0
        try:
            if ipaddress.IPv4Address(addr).is_private:
                return 1
        except ValueError:
            return 3
        return 2

    ranked = sorted(ips, key=rank)  # sorted() is stable: ties keep adapter order
    if not ranked and default_ip:
        # No enumeration (ifaddr missing) but the host does have a route.
        return [default_ip]
    return ranked


def get_local_subnets(interface_ip: str | None = None) -> list[str]:
    """Detect subnets from local network interfaces.

    Args:
        interface_ip: If set, only return the subnet for this specific IP.
            If empty or None, return the subnet of every connected physical
            adapter.

    Returns list of CIDR strings, e.g., ["192.168.1.0/24"].
    Excludes loopback, link-local and virtual adapter addresses, and adapters
    with no link: an unplugged port keeps its static address, and sweeping
    that subnet reaches nothing.
    """
    subnets: list[str] = []
    no_link = ips_without_link()
    macs = _macs_by_ip()
    try:
        import ifaddr

        for adapter in ifaddr.get_adapters():
            if _ifaddr_is_virtual(adapter, macs):
                log.debug("Skipping virtual adapter: %s", adapter.nice_name)
                continue
            for ip_info in adapter.ips:
                if not isinstance(ip_info.ip, str):
                    continue  # Skip IPv6 tuples
                addr = ip_info.ip
                if addr.startswith("127.") or addr.startswith("169.254."):
                    continue
                # If filtering by interface IP, skip non-matching adapters
                if interface_ip and addr != interface_ip:
                    continue
                if addr in no_link:
                    log.debug("Skipping %s on %s: no link", addr, adapter.nice_name)
                    continue
                try:
                    prefix = ip_info.network_prefix
                    network = ipaddress.IPv4Network(f"{addr}/{prefix}", strict=False)
                    cidr = str(network)
                    if cidr not in subnets:
                        subnets.append(cidr)
                except (ValueError, TypeError):
                    continue
    except ImportError:
        log.warning("ifaddr not installed -- cannot auto-detect subnets")
    except OSError as exc:  # ifaddr adapter enumeration can raise on network errors
        log.warning("Failed to detect subnets: %s", exc)

    return subnets


def _swept_network(cidr: str, *, warn: bool) -> ipaddress.IPv4Network | None:
    """The network a ping sweep covers for cidr, or None for an invalid
    CIDR. warn logs one it skips; the sweep says so once, so the count
    taken before it stays quiet. A subnet larger than the scan's limit never
    reaches here: the scan's scope leaves it out (scan_scope)."""
    try:
        return ipaddress.IPv4Network(cidr, strict=False)
    except ValueError:
        if warn:
            log.warning("Invalid CIDR: %s", cidr)
        return None


def sweep_size(subnets: list[str]) -> int:
    """How many addresses ping_sweep pings across subnets, before any
    cap: the same subnets it expands, counted without listing them."""
    total = 0
    for cidr in subnets:
        network = _swept_network(cidr, warn=False)
        if network is not None:
            total += host_count(network)
    return total


def _parse_cidr(cidr: str) -> list[str]:
    """Expand a CIDR range to a list of host IPs (excluding network and
    broadcast below /31); an invalid one to none."""
    network = _swept_network(cidr, warn=True)
    if network is None:
        return []
    return [str(ip) for ip in network.hosts()]


async def ping_sweep(
    subnets: list[str],
    concurrency: int = 50,
    timeout: float = 1.0,
    on_found: Callable[[str], Awaitable[None]] | None = None,
    on_progress: Callable[[int, int], Awaitable[None]] | None = None,
    source_ip: str = "",
    stats: icmp.PingSweepStats | None = None,
    max_hosts: int | None = None,
) -> list[str]:
    """Ping all addresses in the given subnets. Returns list of responding IPs.

    The ICMP method is probed once per sweep (unprivileged datagram socket,
    raw socket, or system ping — see ``discovery.icmp``), so no elevated
    privileges or ping binary are required where the kernel allows ICMP
    sockets. Runs up to ``concurrency`` pings simultaneously.

    Args:
        on_found: Called with IP when a host responds.
        on_progress: Called with (completed_count, total_count) after each host.
        source_ip: Bind pings to this source address on multi-homed hosts.
        stats: Optional accounting object — filled with the selected method
            and alive/timeout/error counts so the caller can surface
            environment failures (errors are NOT dead hosts).
        max_hosts: Stop after this many addresses. The caller's budget
            decided the sweep could not cover the whole range in the time
            the later phases can spare (see ``discovery.scan_budget``);
            ``stats.skipped`` reports what was left out so the omission is
            named rather than silent.
    """
    if stats is None:
        stats = icmp.PingSweepStats()

    all_ips: list[str] = []
    for cidr in subnets:
        all_ips.extend(_parse_cidr(cidr))

    if not all_ips:
        return []

    if max_hosts is not None and 0 <= max_hosts < len(all_ips):
        stats.skipped = len(all_ips) - max_hosts
        log.info(
            "Ping sweep limited to %d of %d addresses by the scan budget",
            max_hosts, len(all_ips),
        )
        all_ips = all_ips[:max_hosts]
        if not all_ips:
            return []

    total = len(all_ips)
    stats.total = total
    stats.method = await icmp.select_ping_method()

    if stats.method == icmp.METHOD_NONE:
        # No ICMP socket permission and no ping binary on PATH. The scan
        # carries on (passive listeners may still find devices) but every
        # host counts as an error so the status warnings call this out.
        stats.errors = total
        log.error(
            "Ping sweep skipped: no ICMP socket permission and no system "
            "ping binary found — active discovery cannot see hosts",
        )
        return []

    if source_ip:
        log.info(
            "Ping sweep: %d addresses across %d subnet(s) (method: %s, source: %s)",
            total, len(subnets), stats.method, source_ip,
        )
    else:
        log.info(
            "Ping sweep: %d addresses across %d subnet(s) (method: %s)",
            total, len(subnets), stats.method,
        )

    alive: list[str] = []
    semaphore = asyncio.Semaphore(concurrency)
    completed = 0

    async def _ping_one(ip: str) -> None:
        nonlocal completed
        async with semaphore:
            result = await icmp.ping_host(
                ip, timeout, source_ip=source_ip, method=stats.method,
            )
            if result == icmp.RESULT_ALIVE:
                alive.append(ip)
                stats.alive += 1
                if on_found:
                    await on_found(ip)
            elif result == icmp.RESULT_ERROR:
                stats.errors += 1
            else:
                stats.timeouts += 1
            completed += 1
            if on_progress:
                await on_progress(completed, total)

    await asyncio.gather(*[_ping_one(ip) for ip in all_ips])
    log.info(
        "Ping sweep complete: %d/%d hosts alive (%d timeouts, %d errors, method=%s)",
        len(alive), total, stats.timeouts, stats.errors, stats.method,
    )
    return sorted(alive, key=lambda x: ipaddress.IPv4Address(x))


async def harvest_arp_table() -> dict[str, str]:
    """Read the system ARP table. Returns {ip: mac_address}.

    MAC addresses are normalized to lowercase colon-separated format.
    """
    try:
        if _IS_WINDOWS:
            return await _harvest_arp_windows()
        elif _IS_MACOS:
            return await _harvest_arp_macos()
        else:
            return await _harvest_arp_linux()
    except Exception as exc:
        log.warning("Failed to read ARP table: %s", exc)
        return {}


async def _harvest_arp_windows() -> dict[str, str]:
    """Parse Windows 'arp -a' output."""
    proc = await asyncio.create_subprocess_exec(
        "arp", "-a",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    stdout, _ = await proc.communicate()
    text = stdout.decode("utf-8", errors="replace")

    result: dict[str, str] = {}
    # Windows format: "  192.168.1.1          00-aa-bb-cc-dd-ee     dynamic"
    pattern = re.compile(
        r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\s+"
        r"([0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-]"
        r"[0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2})\s+"
        r"(dynamic|static)",
        re.IGNORECASE,
    )
    for match in pattern.finditer(text):
        ip = match.group(1)
        mac = match.group(2).lower().replace("-", ":")
        if mac != "ff:ff:ff:ff:ff:ff":
            result[ip] = mac
    return result


# BSD `arp -a` entry: "? (192.168.1.1) at 0:a:45:2a:f6:7 on en0 ifscope [ethernet]".
# The host column is a hostname when it resolves and "?" when it doesn't, so the
# IP is read from the parenthesised column instead. BSD prints MAC octets without
# leading zeros ("0:a:45" for 00:0a:45), hence the {1,2} — the octets are
# zero-padded during normalization so OUI lookups match. Incomplete entries print
# "at (incomplete)" and simply don't match.
_BSD_ARP_RE = re.compile(
    r"\((\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\)\s+at\s+"
    r"([0-9a-fA-F]{1,2}(?::[0-9a-fA-F]{1,2}){5})(?![0-9a-fA-F:])"
)


def _parse_bsd_arp(text: str) -> dict[str, str]:
    """Parse BSD/macOS ``arp -a`` output. Returns {ip: mac}.

    Octets are zero-padded to two digits and lowercased, so the result matches
    the canonical form the other platform harvesters emit. All-zero and
    broadcast MACs are dropped, mirroring the Windows and Linux parsers.
    """
    result: dict[str, str] = {}
    for match in _BSD_ARP_RE.finditer(text):
        ip = match.group(1)
        mac = ":".join(
            octet.rjust(2, "0") for octet in match.group(2).lower().split(":")
        )
        if mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
            continue
        result[ip] = mac
    return result


async def _harvest_arp_macos() -> dict[str, str]:
    """Read the ARP table on macOS via ``arp -an``.

    macOS has no /proc/net/arp and no iproute2, so the Linux path returns
    nothing there — leaving every discovered device without a MAC, which in
    turn disables OUI-based driver matching.

    ``-n`` (numeric) is load-bearing, not cosmetic. Without it BSD ``arp``
    reverse-resolves a hostname for EVERY entry in the table — and a scan has
    just populated that table with one entry per address it swept. Measured on
    a /22 with a cold DNS cache: ``arp -a`` took 17.7s over 1026 entries where
    ``arp -an`` took 0.02s, for identical parsed output. Every one of those
    lookups was waste: the parser reads the IP from the parenthesised column
    and ignores the host column entirely. The cost lands inside the scan
    deadline, where it was the single largest phase of a /22 scan.
    """
    proc = await asyncio.create_subprocess_exec(
        "arp", "-an",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    stdout, _ = await proc.communicate()
    return _parse_bsd_arp(stdout.decode("utf-8", errors="replace"))


_PROC_NET_ARP = "/proc/net/arp"

# Complete /proc/net/arp entry: "192.168.1.1  0x1  0x2  a4:91:b1:aa:bb:cc  *  wlan0"
_ARP_MAC_RE = re.compile(
    r"^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$"
)


def _parse_proc_net_arp(text: str) -> dict[str, str]:
    """Parse /proc/net/arp content. Returns {ip: mac} for complete entries.

    Skips the header line, incomplete entries (ATF_COM flag 0x2 not set),
    all-zero MACs, and broadcast MACs.
    """
    result: dict[str, str] = {}
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4:
            continue
        ip, _hw_type, flags, mac = fields[0], fields[1], fields[2], fields[3]
        try:
            if not int(flags, 16) & 0x2:  # ATF_COM unset — incomplete entry
                continue
        except ValueError:
            continue
        mac = mac.lower()
        if not _ARP_MAC_RE.match(mac):
            continue
        if mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
            continue
        result[ip] = mac
    return result


async def _harvest_arp_linux() -> dict[str, str]:
    """Read the kernel ARP table from /proc/net/arp.

    procfs is always present on Linux — no iproute2 needed, which slim
    container/appliance images don't ship. ``ip neigh`` remains only as a
    fallback for the unlikely case /proc/net/arp is unreadable.
    """
    try:
        with open(_PROC_NET_ARP, encoding="ascii", errors="replace") as fh:
            text = fh.read()
    except OSError as exc:
        log.debug("%s unreadable (%s); falling back to 'ip neigh'", _PROC_NET_ARP, exc)
        return await _harvest_arp_ip_neigh()
    return _parse_proc_net_arp(text)


async def _harvest_arp_ip_neigh() -> dict[str, str]:
    """Parse 'ip neigh' output (fallback when /proc/net/arp is unreadable)."""
    proc = await asyncio.create_subprocess_exec(
        "ip", "neigh",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    stdout, _ = await proc.communicate()
    text = stdout.decode("utf-8", errors="replace")

    result: dict[str, str] = {}
    # Linux format: "192.168.1.1 dev eth0 lladdr 00:aa:bb:cc:dd:ee REACHABLE"
    pattern = re.compile(
        r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\s+"
        r"dev\s+\S+\s+lladdr\s+"
        r"([0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}:"
        r"[0-9a-fA-F]{2}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2})"
    )
    for match in pattern.finditer(text):
        ip = match.group(1)
        mac = match.group(2).lower()
        if mac != "ff:ff:ff:ff:ff:ff":
            result[ip] = mac
    return result


# ---------------------------------------------------------------------------
# NetBIOS Name Query (UDP 137)
# ---------------------------------------------------------------------------


def _build_nbstat_request() -> bytes:
    """Build a NetBIOS Node Status Request packet.

    This is a single UDP packet that asks the target for all registered
    NetBIOS names. No credentials needed.
    """
    # Transaction ID
    xid = struct.pack(">H", 0x0001)
    # Flags: 0x0000 (query)
    flags = struct.pack(">H", 0x0000)
    # Questions: 1, Answers: 0, Authority: 0, Additional: 0
    counts = struct.pack(">HHHH", 1, 0, 0, 0)
    # Query name: "*" encoded as NetBIOS name (CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA)
    # 0x20 length prefix, then 32 bytes of encoded "*\0" padded name, then 0x00 terminator
    name = b"\x20" + b"CKAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA" + b"\x00"
    # Type: NBSTAT (0x0021), Class: IN (0x0001)
    qtype = struct.pack(">HH", 0x0021, 0x0001)
    return xid + flags + counts + name + qtype


def _parse_nbstat_response(data: bytes) -> dict[str, Any] | None:
    """Parse a NetBIOS Node Status Response.

    Returns a dict with 'hostname', and when present 'workgroup', 'names'
    (every name in the reply: its text, its suffix byte as two hex digits,
    and whether it is a group name) and 'mac' (the unit ID from the
    statistics that follow the names; left out when it is all zeros, as
    Samba sends). None when the reply carries no unique host name.
    """
    if len(data) < 57:  # Minimum valid response
        return None

    # Skip header (12 bytes) + query name echo (34 bytes) + type/class (4 bytes) + TTL (4 bytes) + rdlength (2 bytes)
    # = 56 bytes before the name count
    try:
        offset = 56
        name_count = data[offset]
        offset += 1

        hostname = None
        workgroup = None
        names: list[dict[str, Any]] = []
        complete = True

        for _ in range(name_count):
            if offset + 18 > len(data):
                complete = False
                break
            name_bytes = data[offset:offset + 15]
            name_type = data[offset + 15]
            flag_word = struct.unpack(">H", data[offset + 16:offset + 18])[0]
            offset += 18

            name = name_bytes.decode("ascii", errors="replace").rstrip()
            if not name or name.startswith("\x00"):
                continue
            is_group = bool(flag_word & 0x8000)
            names.append({
                "name": name, "suffix": f"{name_type:02x}", "group": is_group,
            })

            if name_type == 0x00:
                if is_group and workgroup is None:
                    workgroup = name
                elif not is_group and hostname is None:
                    hostname = name

        if not hostname:
            return None

        result: dict[str, Any] = {"hostname": hostname}
        if workgroup:
            result["workgroup"] = workgroup
        result["names"] = names
        unit_id = data[offset:offset + 6] if complete else b""
        if len(unit_id) == 6 and any(unit_id):
            result["mac"] = ":".join(f"{b:02x}" for b in unit_id)
        return result
    except (IndexError, struct.error):
        return None


async def netbios_query(
    ip: str,
    timeout: float = 1.0,
    source_ip: str = "",
) -> dict[str, Any] | None:
    """Query a device for its NetBIOS name via UDP 137.

    Returns dict with 'hostname' and optionally 'workgroup', or None.
    Windows PCs, NAS devices, and some Linux hosts with Samba respond.
    ``source_ip`` binds the socket to that local address (the control
    interface) so the reply comes back on a multi-homed host.
    """
    packet = _build_nbstat_request()
    loop = asyncio.get_event_loop()

    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setblocking(False)
        sock.settimeout(0)
        if source_ip:
            sock.bind((source_ip, 0))

        await loop.run_in_executor(None, sock.sendto, packet, (ip, 137))

        # Wait for response
        data = await asyncio.wait_for(
            loop.sock_recv(sock, 1024),
            timeout=timeout,
        )
        return _parse_nbstat_response(data)
    except (asyncio.TimeoutError, OSError, socket.error):
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


async def netbios_sweep(
    ips: list[str],
    concurrency: int = 30,
    timeout: float = 1.0,
    source_ip: str = "",
) -> dict[str, dict[str, Any]]:
    """Query multiple IPs for NetBIOS names. Returns {ip: netbios_query result}."""
    results: dict[str, dict[str, Any]] = {}
    sem = asyncio.Semaphore(concurrency)

    async def query_one(ip: str) -> None:
        async with sem:
            result = await netbios_query(ip, timeout, source_ip=source_ip)
            if result:
                results[ip] = result

    await asyncio.gather(*[query_one(ip) for ip in ips], return_exceptions=True)
    return results
