"""THE base for a layer that answers a request itself, or reads or changes how
the app's answer starts.

Plain ASGI, so the body passes through as the app sends it. Starlette's
BaseHTTPMiddleware re-sends the body, and a browser that closes its connection
while a burst of it is being written is then lost: the app goes on producing an
answer nobody reads. For the AI Assistant that answer is a reply somebody
stopped, which went on making changes.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: Reads, and may change, the message an answer starts with (its status and
#: headers), as it is sent.
OnStart = Callable[[Message], None]


class ResponseLayer:
    """One layer of the server. A subclass says what it does in ``layer``."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    def layer(self, request: Request) -> Response | OnStart | None:
        """A Response to answer with in the app's place, a function to call as
        the app's answer starts, or None to leave the request alone."""
        raise NotImplementedError

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        wanted = self.layer(Request(scope))
        if isinstance(wanted, Response):
            await wanted(scope, receive, send)
            return
        await self.app(scope, receive, send if wanted is None else _started_by(wanted, send))


def _started_by(on_start: OnStart, send: Send) -> Callable[[Message], Awaitable[None]]:
    async def send_after(message: Message) -> None:
        if message["type"] == "http.response.start":
            on_start(message)
        await send(message)

    return send_after
