"""THE record of the macro runs in flight, as the clients have been told of them.

A client hears of a run from the frames sent while it is connected
(``macro.started``, ``macro.progress``, the run's end). One that connects
partway through is sent one ``macro.running`` for each macro in this record, so
its buttons and its progress lines show the run at once
(``Engine.macro_runs_frames``, sent by ``api/ws.py`` after the page). With
nothing running it is sent none.

It is kept from the frames themselves, as they are broadcast
(``WSHub.broadcast``), rather than read from the macro engine: nothing on a
frame names its run, so a client counts starts and ends, and the list it is
handed has to be exactly the starts and ends broadcast before it was
registered. The engine counts a run from before its start is announced until
before its end is, so its own count would give a client connecting in between a
start it is about to hear again, or drop one whose end is still to come.

A frame for each macro, with ``macro_id`` its own field like every other macro
frame's: that is where a name a client routes by is never masked
(``ws_hub.ROUTING_NAMES``).
"""

from __future__ import annotations

from typing import Any, Callable

FRAME_TYPE = "macro.running"

#: What a step's own frame says of where the run is.
_STEP_FIELDS = ("step_index", "total_steps", "step_path", "action", "description")


class RunsInFlight:
    """Each macro with a run in flight: how many, and the step last named."""

    def __init__(self) -> None:
        self._runs: dict[str, dict[str, Any]] = {}
        self._takes: dict[str, Callable[[str, dict[str, Any]], None]] = {
            "macro.started": self._started,
            "macro.progress": self._progress,
            "macro.completed": self._ended,
            "macro.error": self._ended,
            "macro.cancelled": self._ended,
        }

    def take(self, message: dict[str, Any]) -> None:
        """A frame being broadcast; any but a run's own is passed over."""
        taken = self._takes.get(message.get("type", ""))
        if taken is not None:
            taken(str(message.get("macro_id")), message)

    def _started(self, macro_id: str, message: dict[str, Any]) -> None:
        held = self._runs.get(macro_id)
        self._runs[macro_id] = {
            "macro_id": macro_id,
            "name": message.get("name", macro_id),
            "count": (held["count"] if held else 0) + 1,
            "step_index": 0,
            "total_steps": message.get("total_steps", 0),
        }

    def _progress(self, macro_id: str, message: dict[str, Any]) -> None:
        # Only a step's own frame says which step is running: a wait, a group's
        # results, a condition's answer and a skipped step are about the step
        # last named.
        run = self._runs.get(macro_id)
        if run is not None and message.get("status") == "running":
            run.update({name: message[name] for name in _STEP_FIELDS if name in message})

    def _ended(self, macro_id: str, _message: dict[str, Any]) -> None:
        run = self._runs.get(macro_id)
        if run is None:
            return
        run["count"] -= 1
        if run["count"] <= 0:
            del self._runs[macro_id]

    def frames(self, is_running: Callable[[str], bool]) -> list[dict[str, Any]]:
        """A ``macro.running`` frame for each macro with a run in flight, oldest
        first. A macro ``is_running`` does not know has no run left whatever
        was broadcast, and is left out: told as running, its buttons would
        refuse every press."""
        return [
            {"type": FRAME_TYPE, **run}
            for macro_id, run in self._runs.items() if is_running(macro_id)
        ]
