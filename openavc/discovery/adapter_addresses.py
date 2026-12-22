"""The addresses each adapter holds besides the ones it is chosen by.

``network_scanner.get_adapter_inventory`` lists an adapter by its routable
IPv4 addresses. This reads the other two kinds, which nothing lists or listens
on and Reach devices through binds (``transport/endpoint.py``): its 169.254
addresses, for a device at one, and its IPv6 addresses, for a device at an
IPv6 address. Both are by the OS's name for the adapter, the inventory's.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterator, Mapping
from typing import Any

from openavc.utils.logger import get_logger

log = get_logger(__name__)


def _owner(name: str, adapters: Mapping[str, Any]) -> str:
    """The adapter ``name`` is: Linux names an address added under a label
    ``eth0:avahi``, and it belongs to ``eth0``."""
    base = name.split(":", 1)[0]
    return base if base in adapters else name


def _held(family: int) -> Iterator[tuple[str, Any]]:
    """Every address of ``family`` this computer holds, as (its adapter,
    psutil's entry). None when psutil cannot say."""
    try:
        import psutil

        adapters = psutil.net_if_addrs()
    except (ImportError, OSError, RuntimeError) as exc:
        log.debug("Adapter addresses unavailable: %s", exc)
        return
    for name, entries in adapters.items():
        owner = _owner(name, adapters)
        yield from ((owner, entry) for entry in entries if entry.family == family)


def link_local_by_adapter() -> dict[str, list[dict[str, str]]]:
    """Each adapter's 169.254 addresses, with their subnet."""
    found: dict[str, list[dict[str, str]]] = {}
    for owner, entry in _held(socket.AF_INET):
        if not entry.address.startswith("169.254."):
            continue
        held = found.setdefault(owner, [])
        if all(a["ip"] != entry.address for a in held):
            held.append({"ip": entry.address, "subnet": _link_local_subnet(entry)})
    return found


def _link_local_subnet(entry: Any) -> str:
    netmask = getattr(entry, "netmask", None) or "255.255.0.0"
    try:
        return str(ipaddress.IPv4Network(f"{entry.address}/{netmask}", strict=False))
    except ValueError:
        return "169.254.0.0/16"


def ipv6_by_adapter() -> dict[str, list[str]]:
    """Each adapter's IPv6 addresses, loopback's left out, an fe80:: one with
    the zone a socket needs to bind it: ``fe80::5%eth0`` as Linux and macOS
    write it, and on Windows, where psutil leaves the zone out,
    ``fe80::5%12`` with the number ifaddr has."""
    held = list(_held(socket.AF_INET6))
    zones = _zone_numbers() if any(_lacks_its_zone(e.address) for _, e in held) else {}
    found: dict[str, list[str]] = {}
    for owner, entry in held:
        written = _with_zone(entry.address, zones)
        if written and written not in found.setdefault(owner, []):
            found[owner].append(written)
    return found


def _lacks_its_zone(address: str) -> bool:
    return address.lower().startswith("fe80:") and "%" not in address


def _with_zone(address: str, zones: Mapping[str, int]) -> str:
    """``address`` as a socket binds it, or "" for one that is not bound:
    loopback's, or one that cannot be read."""
    bare, _, zone = address.partition("%")
    try:
        ip = ipaddress.IPv6Address(bare)
    except ValueError:
        return ""
    if ip.is_loopback:
        return ""
    zone = zone or str(zones.get(str(ip), ""))
    return f"{ip}%{zone}" if zone else str(ip)


def _zone_numbers() -> dict[str, int]:
    """The zone number of each IPv6 address that has one, from ifaddr."""
    try:
        import ifaddr

        held = [ip.ip for adapter in ifaddr.get_adapters() for ip in adapter.ips]
        # ifaddr writes an IPv6 address as (address, flow, zone number).
        ipv6 = [ip for ip in held if not isinstance(ip, str)]
        return {str(ipaddress.IPv6Address(ip)): zone for ip, _flow, zone in ipv6 if zone}
    except (ImportError, OSError, ValueError) as exc:
        log.debug("IPv6 zone numbers unavailable: %s", exc)
        return {}
