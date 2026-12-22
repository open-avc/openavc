"""THE ``ui.failed.<element_id>`` event: a control was used and it did not work.

It is for a project that answers a failure its own way, whether or not the
panel shows its message. The payload is the control (``element_id``), what was
done to it (``interaction``), the device that did not take the command
(``device``, None when the failure names none) and the sentence the panel
shows (``message``).

One use of a control tells once: its first failure, wherever that happens (an
action of its own, a script it called, a step of a macro it started however
deep), as the panel shows one message for it. The use travels with the panel it
came from (``PanelOrigin.press``), which every macro run it starts carries.

A macro that answers the event, started by a trigger or a script, moves the
panel the control is on when a step says "the panel that was pressed"
(``answered_panel``). It carries that panel and not the use, so a failure of
its own tells nothing and an answer cannot set itself off.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import replace
from typing import Any

from openavc.core.panel_reach import PanelOrigin

#: The panel a failure is being told about, for whatever answers it. A task a
#: handler makes copies it, so a trigger's own delay keeps it.
_answering: ContextVar[PanelOrigin | None] = ContextVar("openavc_answering_press", default=None)


class ControlUse:
    """One use of a control, and whether its failure has been told."""

    def __init__(self, element_id: str, interaction: str) -> None:
        self.element_id = element_id
        self.interaction = interaction
        self.told = False


def used(origin: PanelOrigin, element_id: Any, interaction: str) -> PanelOrigin:
    """``origin`` carrying this use of a control; as it is when no control is named."""
    if not isinstance(element_id, str) or not element_id:
        return origin
    return replace(origin, press=ControlUse(element_id, interaction))


async def tell_failed(events: Any, origin: PanelOrigin | None, message: str, device: Any = None) -> None:
    """Tell that the use ``origin`` carries did not work, once."""
    use = origin.press if origin is not None else None
    if use is None or use.told:
        return
    use.told = True
    token = _answering.set(replace(origin, press=None))
    try:
        await events.emit(f"ui.failed.{use.element_id}", {
            "element_id": use.element_id, "interaction": use.interaction,
            "device": device or None, "message": message,
        })
    finally:
        _answering.reset(token)


def answered_panel() -> PanelOrigin | None:
    """The panel whose failure this code is answering, if it is answering one."""
    return _answering.get()
