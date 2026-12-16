"""THE peer keys a panel definition names.

A linked system's state reaches this one as ``isc.<peer>.<key>``. A panel
that asks for peer state (``isc`` in the namespaces it connects with) is sent
only the peer keys the UI it is given names (``Engine.panel_ui``): a peer may
share its whole device state, meters included, and a wall tablet that draws
three of those values is sent three (``core/ws_hub.py`` ``KeyFilter``,
``Engine.panel_peer_keys``). A key is named when it is a whole string anywhere
in that UI (a binding's key, a look's, a matrix row's, a visibility
condition's), or a whole value that names it (``$isc...``, a condition's value
the panel reads from its own state: ``core/value_resolver.referenced_key``);
the UI a panel receives has every matrix generator already expanded, so each
key it can draw is written out there. Reads any JSON without raising.
"""

from __future__ import annotations

from typing import Any, Callable

from openavc.core.state_filter import PEER_PREFIX, send_named_peers
from openavc.core.value_resolver import referenced_key


def named_peer_keys(ui: Any) -> frozenset[str]:
    """Every ``isc.`` key written whole, or named by a whole value, somewhere in ``ui``."""
    found: set[str] = set()
    pending = [ui]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            key = referenced_key(value) or value
            if key.startswith(PEER_PREFIX) and len(key) > len(PEER_PREFIX):
                found.add(key)
        elif isinstance(value, dict):
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return frozenset(found)


class NamedPeerKeys:
    """The peer keys the UI a panel receives names, held for the project it
    was worked out for: called for every change the hub sends, so worked out
    again only when the project changes or ``forget`` is called (the panel
    definition changed)."""

    def __init__(self, panel_ui: Callable[[], Any], project: Callable[[], Any]) -> None:
        self._panel_ui = panel_ui
        self._project = project
        self._keys: frozenset[str] = frozenset()
        self._of: Any = None

    def __call__(self) -> frozenset[str]:
        project = self._project()
        if project is None:
            return frozenset()
        if self._of is not project:
            self._keys = named_peer_keys(self._panel_ui())
            self._of = project
        return self._keys

    def ui_sent(self, hub: Any, state: dict[str, Any]) -> None:
        """The UI a panel receives went out: work the keys out again, and send
        each client of ``hub`` that is sent only these their values in ``state``."""
        self._of = None
        send_named_peers(hub, state)
