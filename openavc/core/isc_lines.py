"""The events and commands of each connected room, waiting their turn.

An event's handlers may ask the room it came from for something (a script
answering an event with ``isc.send_command``), and the answer comes in on the
connection's read loop. So the loop does not wait for them: a room's events
stand in one line and its commands in another, each handled in the order it
came, while the loop goes on reading. A line that is full holds the loop, and
with it the room. ISCManager's (core/isc.py), whose logger it uses.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from openavc.utils.background import in_background
from openavc.utils.logger import get_logger

log = get_logger("openavc.core.isc")

#: The message types that wait their turn. Any other is handled as it arrives.
LINED_UP = ("isc.event", "isc.command")

#: How many of one room's events, or commands, may wait.
MAX_WAITING_MESSAGES = 200

Message = dict[str, Any]


class PeerLines:
    """``handle`` is given each message in its turn; ``running`` says whether
    the mesh is still up, and once it is not, what waits is let go."""

    def __init__(
        self, handle: Callable[[str, Message], Awaitable[None]], running: Callable[[], bool],
    ) -> None:
        self._handle = handle
        self._running = running
        self._lines: dict[tuple[str, str], asyncio.Queue[Message]] = {}
        self._worked: set[tuple[str, str]] = set()

    def idle(self) -> bool:
        """Whether no line is being worked through."""
        return not self._worked

    async def join(self, peer_id: str, msg: Message) -> None:
        """Put a message at the end of its line."""
        key = (peer_id, msg["type"])
        line = self._lines.setdefault(key, asyncio.Queue(MAX_WAITING_MESSAGES))
        await line.put(msg)
        if key not in self._worked:
            self._worked.add(key)
            in_background(
                self._work_through(key, line), log, "ISC: a peer's messages stopped being handled",
            )

    async def _work_through(self, key: tuple[str, str], line: asyncio.Queue[Message]) -> None:
        try:
            while not line.empty():
                await self._handle_one(key[0], line.get_nowait())
        finally:
            self._worked.discard(key)

    async def _handle_one(self, peer_id: str, msg: Message) -> None:
        if not self._running():
            return
        try:
            await self._handle(peer_id, msg)
        except Exception:
            log.exception(f"ISC: a message from {peer_id[:8]} could not be handled")
