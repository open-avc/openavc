"""THE detected addresses of this computer, as the status read hands them to
the Programmer (the Dashboard's Panel Access card, its QR code and printed
sign) and the setup screen: ``(local_ip, hostname, all_ips)``.

``all_ips`` is every reachable IPv4 leg of this host, best guess first, and
``local_ip`` is that top pick: a multi-homed controller has no single right
answer, so the setup screen shows the whole list. A detection blocks (an
adapter enumeration, a routeless UDP connect and gethostname, about a
millisecond), so an answer is kept for ``LIFE_SECONDS``, then detected again:
a laptop carried to another network has other addresses there, and an answer
kept for the life of the process offered the old network's address until
OpenAVC restarted.

A detection that found nothing is not kept. Finding nothing means the host
had no address at the moment it looked, which is what a server started before
its adapter comes up sees, at boot or ahead of DHCP. Keeping that answer
pinned ``local_ip`` to 127.0.0.1, and the Dashboard published loopback as the
address to type at a panel.
"""

from __future__ import annotations

import socket
import time

from openavc.discovery import network_scanner

#: How long a detected answer is kept before it is detected again.
LIFE_SECONDS = 10.0

Addresses = tuple[str, str, list[str]]


class HostAddresses:
    """The kept answer, and when it is detected again."""

    def __init__(self) -> None:
        self._kept: Addresses | None = None
        self._expires = 0.0

    def read(self) -> Addresses:
        """``(local_ip, hostname, all_ips)``: the kept answer while it is
        younger than ``LIFE_SECONDS``, else a new detection."""
        now = time.monotonic()
        if self._kept is not None and now < self._expires:
            return self._kept
        all_ips = network_scanner.get_ranked_interface_ips()
        local_ip = all_ips[0] if all_ips else "127.0.0.1"
        try:
            hostname = socket.gethostname()
        except OSError:
            hostname = ""
        found = (local_ip, hostname, all_ips)
        if all_ips:
            self._kept, self._expires = found, now + LIFE_SECONDS
        return found

    def refresh(self) -> Addresses:
        """A new detection now, kept as ``read`` keeps one. Blocking: call it
        off the event loop. The setup screen polls through this, so a device
        that boots before its network is up shows its address as soon as the
        cable goes in."""
        self._kept = None
        return self.read()
