"""THE state a socket client asked for: ``KeyFilter``.

A client that connects with ``?namespaces=`` is sent the keys under those
namespaces, in its snapshot and in every change after it (``core/ws_hub.py``
cuts both through the filter it was registered with). With ``named_peers``,
of a peer's state (``isc.``) it is sent only the keys that names: a room panel
asks for that (``peers=named``, ``api/ws.py``) and is sent the peer keys its
pages draw (``ui/peer_keys.py``), never a peer's whole state.
"""

from __future__ import annotations

from typing import Callable

from openavc.ui.peer_keys import PEER_PREFIX


class KeyFilter:
    """The namespaces a client asked for, and of a peer's state, when
    ``named_peers`` is given, only the keys it names."""

    def __init__(self, prefixes: tuple[str, ...],
                 named_peers: Callable[[], frozenset[str]] | None = None) -> None:
        self.prefixes = prefixes
        self._named_peers = named_peers

    @property
    def names_peers(self) -> bool:
        """Whether this client is sent only the peer keys a UI names."""
        return self._named_peers is not None and PEER_PREFIX in self.prefixes

    def takes(self, key: str) -> bool:
        if self._named_peers is not None and key.startswith(PEER_PREFIX):
            return PEER_PREFIX in self.prefixes and key in self._named_peers()
        return key.startswith(self.prefixes)
