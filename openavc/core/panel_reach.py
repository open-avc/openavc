"""THE rule for which panels a page move or a sub-page switch reaches.

A Go to Page (``ui.navigate``) and a Show Sub-page (``ui.subpage``), on a
control or as a macro step, say which panels move (``PanelChoice``):

* ``all``: every panel, and every Programmer drawing the page: the engine's
  broadcast. Also what a blank, absent or unknown ``panels`` means, so a
  project written before the choice moves as it always did.
* ``pressed``: the panel whose control was pressed. A macro the press starts
  carries it, through its Run Macro steps and a queued start too
  (``core/macro_steps``), and so does one that answers that control's
  ``ui.failed`` event, by a trigger or a script (``answering_press``). A macro
  started any other way (a schedule, any other trigger or script, the
  Programmer) has no panel that was pressed, so the step moves none.
* ``named``: the panels named in ``panel_names``. A panel's name is the one it
  was approved under on the Dashboard's Panels list (``core/panel_devices``);
  the system's own screen, which is let in without approval, is named by
  ``OWN_SCREEN``. Names match as ``same_name`` says, whatever their case or the
  spaces around them. Two panels approved under one name both move.

The panel that was pressed is reached on the connection it pressed on while
that connection is open. Once it has closed (a tablet that reconnected during
a Delay), an approved panel is reached on the connections it holds then, and
the system's own screen on its own; any other panel is gone with its
connection (``PanelOrigin`` keeps what the press knew).

Engine-free: the WebSocket hub and the panel records are handed in.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

ALL = "all"
PRESSED = "pressed"
NAMED = "named"
#: The words ``panels`` takes, the default first.
PANEL_TARGETS = (ALL, PRESSED, NAMED)

#: The name the system's own screen answers to in ``panel_names``. The ``$``
#: keeps it apart from any name a panel is approved under.
OWN_SCREEN = "$own_screen"

#: How the panel gate let in the system's own screen (``api/panel_access``).
CONSOLE = "console"


def _field(holder: Any, name: str) -> Any:
    return holder.get(name) if isinstance(holder, dict) else getattr(holder, name, None)


def same_name(a: str, b: str) -> bool:
    """THE match of a name a step holds with the name a panel is approved
    under: case and the spaces around it aside. The Programmer's picker
    repeats it (``components/shared/panelTargets.ts``)."""
    return a.strip().casefold() == b.strip().casefold()


@dataclass(frozen=True)
class PanelChoice:
    """Which panels a step or a control's action moves."""

    target: str = ALL
    names: tuple[str, ...] = ()

    @classmethod
    def of(cls, holder: Any) -> PanelChoice:
        """What a step or an action holds: ``all`` for a blank, absent or
        unknown ``panels``; ``panel_names`` as written, its text entries."""
        word = _field(holder, "panels")
        names = _field(holder, "panel_names")
        return cls(
            word if word in PANEL_TARGETS else ALL,
            tuple(name for name in names if isinstance(name, str)) if isinstance(names, list) else (),
        )

    @property
    def everyone(self) -> bool:
        return self.target == ALL

    def described(self) -> dict[str, Any]:
        """What a control's dispatch record says of it: nothing for every
        panel, which is what a move always did."""
        if self.everyone:
            return {}
        return {"panels": self.target, **({"panel_names": list(self.names)} if self.target == NAMED else {})}


@dataclass(frozen=True)
class PanelOrigin:
    """The panel whose control was pressed: its connection, the approved
    panel it was let in as, and whether it is the system's own screen."""

    connection: Any
    device_id: str | None = None
    console: bool = False

    def same_panel(self, admitted_by: str, device_id: str | None) -> bool:
        """Whether a connection let in this way is this panel."""
        if self.device_id is not None:
            return device_id == self.device_id
        return self.console and admitted_by == CONSOLE


def origin_of(hub: Any, connection: Any) -> PanelOrigin:
    """The ``PanelOrigin`` of a connection the hub holds."""
    admitted_by, device_id = hub.admission_of(connection)
    return PanelOrigin(connection, device_id, admitted_by == CONSOLE)


@dataclass(frozen=True)
class Interaction:
    """How a panel interaction runs: as a dry run (nothing happens, only the
    record of what would), and the panel it came from, if it came from one."""

    dry_run: bool = False
    origin: PanelOrigin | None = None


#: An interaction that runs, from no panel in particular.
LIVE = Interaction()

#: The panel whose failed press is being told, for whatever answers it. Tasks a
#: handler makes copy it, so a trigger's own delay keeps it.
_answering: ContextVar[PanelOrigin | None] = ContextVar("openavc_answering_press", default=None)


@contextmanager
def answering_press(origin: PanelOrigin | None) -> Iterator[None]:
    """Tell of a press on ``origin``: a macro started by what hears it moves
    that panel for ``pressed``."""
    token = _answering.set(origin)
    try:
        yield
    finally:
        _answering.reset(token)


def answered_panel() -> PanelOrigin | None:
    """The panel whose failed press this is an answer to, if it is one."""
    return _answering.get()


class PanelReach:
    """The connections a page move reaches, over the hub's connections and the
    approved panel records."""

    def __init__(self, hub: Any, records: Any) -> None:
        self._hub = hub
        self._records = records

    def reach(self, choice: PanelChoice, origin: PanelOrigin | None) -> list[Any] | None:
        """The connections ``choice`` reaches, or None for every one."""
        if choice.target == PRESSED:
            return self._pressed(origin)
        if choice.target == NAMED:
            return self._named(choice.names)
        return None

    async def move(self, message: dict[str, Any], choice: PanelChoice, origin: PanelOrigin | None) -> int | None:
        """Send ``message`` (a ``ui.navigate`` or ``ui.subpage`` frame) to the
        panels ``choice`` reaches; how many, or None for every one."""
        connections = self.reach(choice, origin)
        if connections is None:
            await self._hub.broadcast(message)
            return None
        for conn in connections:
            self._hub.send(conn, message)
        return len(connections)

    def _pressed(self, origin: PanelOrigin | None) -> list[Any]:
        if origin is None:
            return []
        if self._hub.holds(origin.connection):
            return [origin.connection]
        return [conn for conn, admitted_by, device_id in self._hub.connections()
                if origin.same_panel(admitted_by, device_id)]

    def _named(self, names: tuple[str, ...]) -> list[Any]:
        ids = self._approved_ids(names)
        own_screen = OWN_SCREEN in names
        return [conn for conn, admitted_by, device_id in self._hub.connections()
                if device_id in ids or (own_screen and admitted_by == CONSOLE)]

    def _approved_ids(self, names: Iterable[str]) -> set[str]:
        """The approved panels whose name is one of ``names``."""
        wanted = [name for name in names if name != OWN_SCREEN]
        if self._records is None or not wanted:
            return set()
        return {
            entry["id"] for entry in self._records.list_devices()["approved"]
            if any(same_name(entry.get("name") or "", name) for name in wanted)
        }
