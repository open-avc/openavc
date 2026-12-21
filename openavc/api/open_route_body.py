"""The most a request may send to a route that reads its body before any sign-in.

A route whose policy authenticates early (``EndpointPolicy.authenticate``)
refuses a missing or wrong credential before FastAPI reads a byte of the body.
A route with no such check (first-run setup, sign-in, the panel's unlock and
claim, device push, a plugin's guest routes) reads whatever arrives, so without
a cap anyone who reaches the HTTP port could make the server hold a body of any
size, and a few at once can run a small controller out of memory.

Such a route takes at most ``OPEN_BODY_MOST`` bytes, or what its policy
declares (``EndpointPolicy.most_body_bytes``). A request that declares more in
its Content-Length is answered 413 before any of it is read; one that declares
nothing (a chunked body) is cut off with 413 once what arrived passes the cap.
"""
from __future__ import annotations

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Ample for any sign-in, claim, unlock or guest exchange: each is a few
# hundred bytes of JSON, a WebRTC offer a few KB.
OPEN_BODY_MOST = 256 * 1024


def too_large(most: int) -> str:
    size = f"{most // (1024 * 1024)} MB" if most % (1024 * 1024) == 0 else f"{most // 1024} KB"
    return f"This request is too large. This address accepts at most {size}."


def declared_length(scope: Scope) -> int | None:
    """The body size the request declares, or None when it declares none."""
    for name, value in scope.get("headers", ()):
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def capped(app: ASGIApp, most: int | None) -> ASGIApp:
    """``app`` with every request body held to ``most`` bytes; ``app`` itself when None."""
    return app if most is None else _Capped(app, most)


class _Capped:
    def __init__(self, app: ASGIApp, most: int):
        self.app, self.most = app, most

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        declared = declared_length(scope)
        if declared is not None and declared > self.most:
            await _refuse(scope, receive, send, self.most)
            return
        held = _HeldBody(receive, send, self.most)
        try:
            await self.app(scope, held.receive, held.send)
        except Exception:
            # What the route made of a body that stopped partway (a parse
            # error, a disconnect) is the refusal below, not a server error.
            if not held.over:
                raise
        if held.over and not held.started:
            await _refuse(scope, receive, send, self.most)


async def _refuse(scope: Scope, receive: Receive, send: Send, most: int) -> None:
    await JSONResponse({"detail": too_large(most)}, status_code=413)(scope, receive, send)


class _HeldBody:
    """The body counted as it arrives. Past the cap the route is told the
    sender has gone, so it reads no more, and whatever it answers is not sent:
    the 413 goes in its place. Raising from ``receive`` instead does not reach
    the client as a 413 through middleware that reads the body in a task
    group of its own."""

    def __init__(self, receive: Receive, send: Send, most: int):
        self._receive, self._send, self._most = receive, send, most
        self.received, self.over, self.started = 0, False, False

    async def receive(self) -> Message:
        if self.over:
            return {"type": "http.disconnect"}
        message = await self._receive()
        if message["type"] == "http.request":
            self.received += len(message.get("body", b""))
            if self.received > self._most:
                self.over = True
                return {"type": "http.disconnect"}
        return message

    async def send(self, message: Message) -> None:
        if self.over and not self.started:
            return
        if message["type"] == "http.response.start":
            self.started = True
        await self._send(message)
