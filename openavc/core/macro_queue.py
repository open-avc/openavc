"""The macro starts waiting their turn (overlap=queue).

A start holds here until any run of the same macro finishes, then goes on to
claim its slot. The recursion guard already stops a macro queueing behind
itself; this waits on independent runs. A cancel of the macro drops the starts
waiting for it as well, so what was cancelled does not begin again.
MacroEngine's (core/macro_engine.py), whose logger it uses.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from openavc.core.macro_text import skip_reason
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.macro_engine import MacroEngine

log = get_logger("openavc.core.macro_engine")


class QueuedStarts:
    """Each start waiting its turn, by a token of its own."""

    def __init__(self, engine: MacroEngine) -> None:
        self._engine = engine
        self._waiting: dict[object, str] = {}

    def drop(self, macro_id: str | None = None) -> None:
        """Drop the starts of ``macro_id`` waiting their turn, or every one."""
        self._waiting = {
            turn: waiting for turn, waiting in self._waiting.items()
            if macro_id is not None and waiting != macro_id
        }

    def drop_rivals(self, macro_id: str, group: str | None) -> None:
        """``macro_id`` is starting: the other macros of its Cancel Group are
        stopped, and their waiting starts, asked for before it, with them. One
        left would begin next and stop it."""
        if group:
            for rival in set(self._waiting.values()) - {macro_id}:
                if self._engine._macros.get(rival, {}).get("cancel_group") == group:
                    self.drop(rival)

    async def wait(
        self, macro_id: str, name: str, *, poll: float, longest: float,
    ) -> dict[str, str] | None:
        """Hold a start until the macro is not running. None when it may go
        on, or the reason it is skipped.

        Bounded, so a wedged run can't make a queued call wait forever.
        Starting it past the ceiling, beside the run it waited for, would send
        both to the equipment, which is what the setting exists to prevent.
        """
        turn = object()
        self._waiting[turn] = macro_id
        waited = 0.0
        try:
            while self._engine.is_macro_running(macro_id):
                if waited >= longest:
                    log.warning(
                        f"Macro '{name}' overlap=queue: gave up after "
                        f"{longest:g}s waiting for the running "
                        f"invocation to finish; skipping this start"
                    )
                    return skip_reason("macro_queue_timeout", seconds=longest)
                await asyncio.sleep(poll)
                waited += poll
                if turn not in self._waiting:
                    return self._dropped()
            return None
        finally:
            self._waiting.pop(turn, None)

    def _dropped(self) -> dict[str, str]:
        if self._engine._closed:
            return skip_reason("stopping")
        return skip_reason("macro_queue_cancelled")
