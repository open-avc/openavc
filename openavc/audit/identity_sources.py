"""Where each identity field a device audit's network check reported came
from: the raw observation in the footprint that holds the same value, said
in words ("the UPnP description", "SNMP", "the WS-Discovery answer").

When two observations hold the same value, the first in a field's list is
the one named.
"""

from __future__ import annotations

from typing import Any

# Where the MAC address came from, by the footprint's ``mac.source``.
_MAC_SOURCES = {"arp": "this computer's ARP table", "netbios": "NetBIOS", "snmp": "SNMP"}
_UPNP = "the UPnP description"
_AMX = "the AMX DDP beacon"
_WSD = "the WS-Discovery answer"


def identity_sources(fp: dict[str, Any], reported: dict[str, Any]) -> dict[str, str]:
    """For each identity field the network check reported, where it came
    from: the raw observation in ``footprint`` that holds the same value."""
    places = _places(fp)
    out: dict[str, str] = {}
    for key, value in reported.items():
        source = _source(fp, places, key, value) if value else None
        if source:
            out[key] = source
    return out


def _source(
    fp: dict[str, Any], places: dict[str, list[tuple[Any, str]]], key: str, value: Any,
) -> str | None:
    if key == "mac":
        return _MAC_SOURCES.get(str(_part(fp, "mac").get("source") or ""))
    wanted = str(value).strip().lower()
    return next(
        (where for raw, where in places.get(key, []) if raw and str(raw).strip().lower() == wanted),
        None,
    )


def _part(holder: dict[str, Any], key: str) -> dict[str, Any]:
    """``holder[key]`` when it is a mapping, else an empty one."""
    value = holder.get(key)
    return value if isinstance(value, dict) else {}


def _places(fp: dict[str, Any]) -> dict[str, list[tuple[Any, str]]]:
    """Each field's observations, in the order looked for."""
    ssdp, amx, mdns = _part(fp, "ssdp"), _part(fp, "amx_ddp"), _part(fp, "mdns")
    snmp = _part(_part(fp, "snmp"), "values")
    names = _part(fp, "names")
    netbios = _part(names, "netbios")
    wsd_heard = _part(fp, "ws_discovery")
    wsd = _part(wsd_heard, "fields")
    mdns_names = [(svc.get("instance_name"), "mDNS") for svc in mdns.get("services") or []]
    return {
        "manufacturer": [(ssdp.get("manufacturer"), _UPNP), (amx.get("make"), _AMX),
                         (wsd.get("manufacturer"), _WSD), (snmp.get("entPhysicalMfgName"), "SNMP")],
        "model": [(ssdp.get("model_name"), _UPNP), (amx.get("model"), _AMX),
                  (wsd.get("hardware"), _WSD), (snmp.get("entPhysicalModelName"), "SNMP")],
        "model_number": [(ssdp.get("model_number"), _UPNP)],
        "serial_number": [(ssdp.get("serial_number"), _UPNP), (snmp.get("entPhysicalSerialNum"), "SNMP"),
                          (wsd_heard.get("serial_number"), _WSD)],
        "firmware": [(snmp.get("entPhysicalFirmwareRev"), "SNMP")],
        "device_name": [(ssdp.get("friendly_name"), _UPNP), (snmp.get("sysName"), "SNMP"),
                        (netbios.get("hostname"), "NetBIOS"), *mdns_names,
                        (mdns.get("address_name"), "mDNS"), (wsd.get("name"), _WSD)],
        "hostname": [(names.get("reverse_dns"), "reverse DNS"), (netbios.get("hostname"), "NetBIOS")],
    }
