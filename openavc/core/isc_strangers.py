"""What another system says before it has proved it holds the inter-system key,
read as anything it may be: a hello, the answer to a challenge, and the
announcement a system sends to everyone on its network. ``core/isc.py`` and
``api/isc_ws.py`` ask here; what a proved peer says is theirs.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from time import time
from typing import Any

# The most systems found by their announcements that are listed at once. Each
# one is dialed for as long as it is listed, and an announcement is believed
# before the system proves it holds the key, so without a limit a computer on
# the network making up systems would add one, and its dialing, for each.
MAX_DISCOVERED_PEERS = 500


@dataclass
class PeerInfo:
    """Information about a discovered or configured peer instance.

    ``scheme`` is "http" or "https" — derived from the peer's beacon. Older
    peers without scheme info default to "http" (backward compatible).
    """
    instance_id: str
    name: str
    host: str
    port: int
    version: str = ""
    connected: bool = False
    discovered_at: float = field(default_factory=time)
    last_seen: float = field(default_factory=time)
    source: str = "discovered"  # "discovered", "manual", "inbound"
    scheme: str = "http"  # set to "https" when the peer advertises TLS


def is_message(said: Any, kind: str) -> bool:
    """Whether ``said`` is a message of type ``kind``: JSON may be anything."""
    return isinstance(said, dict) and said.get("type") == kind


def texts_of(said: dict[str, Any], *names: str) -> tuple[str, ...]:
    """Each named field's text, empty for one that is missing or is not text."""
    values = (said.get(name) for name in names)
    return tuple(value if isinstance(value, str) else "" for value in values)


def no_room_for_another(peers: Iterable[PeerInfo]) -> bool:
    """Whether as many announced systems as are kept are listed already."""
    return sum(1 for peer in peers if peer.source == "discovered") >= MAX_DISCOVERED_PEERS


def read_beacon(data: bytes, host: str) -> PeerInfo | None:
    """The system an announcement from ``host`` names, or None for anything
    that is not one."""
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict):
        return None
    peer_id, name, version = texts_of(payload, "instance_id", "name", "version")
    scheme = "https" if payload.get("scheme") == "https" else "http"
    port = _port_of(payload, scheme)
    if not peer_id or port is None:
        return None
    return PeerInfo(instance_id=peer_id, name=name, host=host, port=port, version=version, scheme=scheme)


def _port_of(payload: dict[str, Any], scheme: str) -> int | None:
    """The port to dial, or None for one that is not a port. A system serving
    HTTPS says so with ``scheme`` and its ``tls_port``, and is dialed at
    wss://host:tls_port: a socket does not follow a redirect."""
    port = payload.get("port", 8443 if scheme == "https" else 8080)
    if scheme == "https":
        port = payload.get("tls_port") or port
    return port if type(port) is int and 0 < port < 65536 else None
