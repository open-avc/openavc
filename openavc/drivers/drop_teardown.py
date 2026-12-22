"""Whether a drop's clean-up still holds the connection that dropped.

A connection that closes by itself is cleaned up in a task of its own
(drivers/connect_lifecycle.py ``_on_disconnect_cleanup``). A connect begun
beside it would have its new session closed, and reported down, by the
clean-up of the old one, so it waits here first. The announcement that follows
the clean-up is not waited for: a handler of it may be what asked for the
connect.
"""

from __future__ import annotations

import asyncio


class DropTeardown:
    def __init__(self) -> None:
        self._holding: asyncio.Future[None] | None = None

    def begin(self) -> None:
        """A drop's clean-up starts, in place of any before it."""
        self.done()
        self._holding = asyncio.get_running_loop().create_future()

    def done(self, *_: object) -> None:
        """The clean-up has let go of the connection, or ended."""
        holding, self._holding = self._holding, None
        if holding is not None and not holding.done():
            holding.set_result(None)

    async def wait(self) -> None:
        """Until the latest drop's clean-up has let go."""
        if self._holding is not None:
            await asyncio.wait({self._holding})
