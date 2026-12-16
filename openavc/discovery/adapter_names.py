"""THE name a person sees for a network adapter, beside the name the OS uses.

Settings > Network lists adapters, and its sentences name one ("the Wi-Fi
adapter isn't connected"). What the server matches and stores is the OS's own
name and the MAC (``openavc/listen.py`` ``match_adapter``). On Windows that
name is already the one people see ("Ethernet 2"), but a Mac calls its Wi-Fi
``en0`` and Linux calls a USB adapter ``enx02000000000a``. So each adapter
also gets a label:

- macOS: its network service's name, as System Settings > Network lists it
  ("Wi-Fi", "Thunderbolt Bridge", or the name someone gave the service), from
  ``networksetup -listnetworkserviceorder``.
- Linux: what kind of adapter it is, read from sysfs: "Wi-Fi" or "Ethernet".
  Two of a kind each carry the OS name as well ("Ethernet (eth1)").
- Windows, and anything that cannot be read: the OS name.

A label is only ever shown. Nothing matches, stores or compares one.
"""

from __future__ import annotations

import logging
import platform
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Iterable

from openavc.utils.spawn import CREATE_NO_WINDOW

log = logging.getLogger(__name__)

WIFI = "Wi-Fi"
ETHERNET = "Ethernet"

# Where Linux describes each network interface.
SYSFS_NET = Path("/sys/class/net")
# ARPHRD_ETHER: the link type Ethernet and Wi-Fi share.
_ETHERNET_LINK_TYPE = "1"

# One service of `networksetup -listnetworkserviceorder`: its name on a
# numbered line ("(2) Wi-Fi", "(*) Wi-Fi" when disabled), then the line naming
# its interface. A service with no interface of its own (a VPN) has an empty
# Device and matches nothing.
_MACOS_SERVICE = re.compile(
    r"^\((?:\d+|\*)\)\s*\*?(?P<service>[^\n]+?)\s*\n"
    r"\(Hardware Port: [^,\n]*, Device: (?P<device>[^)\s]+)\)",
    re.MULTILINE,
)


def macos_services() -> dict[str, str] | None:
    """Each interface a macOS network service uses, with the service's name,
    or None when the list cannot be read.

    This is the list System Settings > Network shows. ``network_scanner``
    also reads which interfaces it holds: one with no service never gets an
    address.
    """
    try:
        result = subprocess.run(
            ["/usr/sbin/networksetup", "-listnetworkserviceorder"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("macOS network services unavailable: %s", exc)
        return None
    if result.returncode != 0:
        log.debug("networksetup exited %s", result.returncode)
        return None
    services = {m["device"]: m["service"] for m in _MACOS_SERVICE.finditer(result.stdout)}
    return services or None


def linux_kind(name: str) -> str:
    """"Wi-Fi" or "Ethernet" for a Linux interface with hardware behind it,
    else "" (a virtual interface, or one sysfs does not describe)."""
    base = SYSFS_NET / name
    try:
        if (base / "type").read_text(encoding="ascii").strip() != _ETHERNET_LINK_TYPE:
            return ""
        if (base / "wireless").exists() or (base / "phy80211").exists():
            return WIFI
        return ETHERNET if (base / "device").exists() else ""
    except (OSError, ValueError):
        return ""


def _system() -> str:
    return platform.system()


def labels_for(
    names: Iterable[str],
    *,
    system: str | None = None,
    services: dict[str, str] | None = None,
) -> dict[str, str]:
    """Each adapter's label, by its OS name; one no label is read for keeps
    its OS name. ``services`` is macOS's list when the caller has read it
    already (``macos_services``), so it is read once per listing."""
    names = list(dict.fromkeys(names))
    found = _read_labels(names, _system() if system is None else system, services)
    return _told_apart({name: found.get(name) or name for name in names})


def _read_labels(names: list[str], system: str, services: dict[str, str] | None) -> dict[str, str]:
    """What the system says each adapter is; "" where it says nothing."""
    if system == "Darwin":
        known = services if services is not None else (macos_services() or {})
        return {name: known.get(name, "") for name in names}
    if system == "Linux":
        return {name: linux_kind(name) for name in names}
    return {}


def _told_apart(labels: dict[str, str]) -> dict[str, str]:
    """Two adapters that would read alike each carry their OS name too."""
    counts = Counter(labels.values())
    return {
        name: f"{label} ({name})" if counts[label] > 1 and label != name else label
        for name, label in labels.items()
    }


def label_for(name: str, *, system: str | None = None) -> str:
    """One adapter's label by its OS name, for an adapter the listing does not
    hold now: a chosen one that is unplugged or was removed. A Mac still has
    its service; Linux describes an interface only while it exists, so a USB
    adapter that was pulled out keeps its OS name."""
    if not name:
        return ""
    return labels_for([name], system=system)[name]
