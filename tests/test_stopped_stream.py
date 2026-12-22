"""A browser that closes a streamed answer part way ends it at once.

Stop in the AI Assistant closes the connection the reply is arriving on, and the
relay passes that on to the cloud, which starts no more actions. A layer that
loses the closed connection leaves the assistant working on the live system
after somebody stopped it. The text often comes in bursts, and a burst still
being written is when a layer that re-sends the body loses it.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket

import pytest
import uvicorn
from fastapi import APIRouter, FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import StreamingResponse

from openavc.api.host_policy import ProgrammerRoute
from openavc.main import app as openavc_app

_BURST = 400


class _Reply:
    """A streamed answer that sends a burst, then a word at a time for as long
    as it is read, and says when it was ended."""

    def __init__(self) -> None:
        self.ended = asyncio.Event()

    async def answer(self) -> StreamingResponse:
        return StreamingResponse(self._words(), media_type="text/event-stream")

    async def _words(self):
        try:
            for _ in range(_BURST):
                yield b"event: text_delta\ndata: {\"text\": \"a few words\"}\n\n"
            while True:
                await asyncio.sleep(0.01)
                yield b"data: more\n\n"
        finally:
            self.ended.set()


@contextlib.asynccontextmanager
async def _served(reply: _Reply):
    """The reply behind every layer OpenAVC's own server has, on a real socket."""
    router = APIRouter(route_class=ProgrammerRoute)
    router.add_api_route("/api/reply", reply.answer)
    app = FastAPI(middleware=list(openavc_app.user_middleware))
    app.include_router(router)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        running = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:
            await asyncio.sleep(0.01)
        try:
            yield listener.getsockname()[1]
        finally:
            server.should_exit = server.force_exit = True
            await running


@pytest.mark.asyncio
@pytest.mark.parametrize("read", [1, 2_000, 40_000], ids=["at once", "in the burst", "after it"])
async def test_a_closed_connection_ends_the_answer(read):
    reply = _Reply()
    async with _served(reply) as port:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"GET /api/reply HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        assert (await reader.readline()).split()[1] == b"200"
        await reader.readexactly(read)

        writer.close()

        await asyncio.wait_for(reply.ended.wait(), 2)


def test_no_layer_resends_a_streamed_body():
    """Starlette's BaseHTTPMiddleware does, and one of it is enough to lose a
    closed connection. openavc/middleware/response_layer.py is what to use."""
    resending = [
        layer.cls.__name__ for layer in openavc_app.user_middleware
        if isinstance(layer.cls, type) and issubclass(layer.cls, BaseHTTPMiddleware)
    ]
    assert resending == []
