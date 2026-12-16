"""What a plugin's own network traffic asks the platform: the services an mDNS
browse finds (``PluginAPI.mdns_browse``) and where a listener the plugin opens
binds (``PluginAPI.listen_address``). ``PluginAPI.local_address``, where a
connection to a device leaves from, is ``transport/endpoint.py``'s rule.
"""

from __future__ import annotations


async def mdns_browse(service_types: list[str], duration: float) -> list[dict]:
    """Each host that answered one of ``service_types`` within ``duration``
    seconds (held to 1 to 60), sorted by address."""
    from openavc.discovery.mdns_scanner import MDNSScanner

    if not service_types or not all(
        isinstance(s, str) and s.strip() for s in service_types
    ):
        raise ValueError("service_types must be a non-empty list of strings")
    duration = max(1.0, min(float(duration), 60.0))
    scanner = MDNSScanner(service_types=list(service_types))
    results = await scanner.start(duration=duration)
    out = [
        {
            "ip": r.ip,
            "port": r.port,
            "hostname": r.hostname,
            "instance_name": r.instance_name,
            "service_type": r.service_type,
            "txt": dict(r.txt_records),
        }
        for r in results.values()
    ]
    out.sort(key=lambda d: d["ip"])
    return out


def listen_address() -> str:
    """Settings > Network > Accept connections from as one address
    (``listen.ListenPlan.one_address``); every adapter when it cannot be
    read, so a plugin's start never fails over it."""
    from openavc import listen

    try:
        return listen.current().one_address
    except Exception:
        return listen.WILDCARD
