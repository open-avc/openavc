"""A tunnel's response keeps every cookie the local server set, and its data
socket's connect has the contract's time to finish.

A response's headers object holds one value a name, so two Set-Cookie headers
reached the cloud joined into one, which a cookie with an Expires date breaks
(its date carries a comma). Each also goes up on its own now. The connect used
the websockets library's ten-second default, which a slow link can need more
than, while the cloud still waited for the answer.
"""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from openavc.cloud.protocol import TUNNEL_OPEN_SECONDS
from tests.helpers import tunnel_stream_client

TWO_COOKIES = [
    "theme=dark; Path=/",
    "remember=1; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/",
]


@pytest.fixture
def tunnel_handler():
    from openavc.cloud.tunnel import TunnelHandler

    agent = MagicMock()
    agent.send_message = AsyncMock()
    return TunnelHandler(agent)


def _conn(handler, *, stream_responses: bool):
    from openavc.cloud.tunnel import TunnelConnection

    conn = TunnelConnection(
        tunnel_id="t-cookies", target_port=8080, data_ws=AsyncMock(),
        stream_responses=stream_responses,
    )
    handler._tunnels["t-cookies"] = conn
    return conn


def _response(headers: list[tuple[str, str]]):
    response = MagicMock()
    response.status_code = 200
    response.headers = httpx.Headers(headers)
    response.content = b"ok"
    response.aread = AsyncMock()

    async def _chunks():
        yield b"ok"

    response.aiter_bytes = _chunks
    return response


async def _proxy(handler, conn, response):
    handler._http_client = tunnel_stream_client(response)
    await handler._handle_http_request(conn, {
        "type": "http_request", "id": "r1", "method": "GET", "path": "/programmer",
        "headers": {}, "body": "",
    })
    return [json.loads(call[0][0]) for call in conn.data_ws.send.call_args_list]


@pytest.mark.asyncio
async def test_a_buffered_response_sends_each_cookie_on_its_own(tunnel_handler):
    conn = _conn(tunnel_handler, stream_responses=False)
    response = _response([
        ("content-type", "text/html"), ("content-length", "2"),
        *[("set-cookie", c) for c in TWO_COOKIES],
    ])

    [sent] = await _proxy(tunnel_handler, conn, response)

    assert sent["type"] == "http_response"
    assert sent["set_cookies"] == TWO_COOKIES


@pytest.mark.asyncio
async def test_a_streamed_response_sends_each_cookie_on_its_own(tunnel_handler):
    conn = _conn(tunnel_handler, stream_responses=True)
    response = _response([
        ("content-type", "text/event-stream"), *[("set-cookie", c) for c in TWO_COOKIES],
    ])

    sent = await _proxy(tunnel_handler, conn, response)

    assert sent[0]["type"] == "http_response_start"
    assert sent[0]["set_cookies"] == TWO_COOKIES


@pytest.mark.asyncio
async def test_a_response_with_no_cookie_keeps_the_old_shape(tunnel_handler):
    conn = _conn(tunnel_handler, stream_responses=False)
    response = _response([("content-type", "text/html"), ("content-length", "2")])

    [sent] = await _proxy(tunnel_handler, conn, response)

    assert "set_cookies" not in sent


def test_the_connect_limit_is_the_contracts():
    assert TUNNEL_OPEN_SECONDS == 20


@pytest.mark.asyncio
async def test_the_data_socket_connect_has_the_contracts_time(tunnel_handler):
    mock_ws = AsyncMock()
    mock_ws.recv = AsyncMock(side_effect=asyncio.CancelledError)
    msg = {"type": "tunnel_open", "payload": {
        "tunnel_id": "t-open", "target_port": 8080, "tunnel_token": "tok",
        "tunnel_data_url": "ws://localhost:9999/tunnel-data/t-open",
    }}

    with patch("openavc.cloud.tunnel.websockets.connect", new_callable=AsyncMock,
               return_value=mock_ws) as connect:
        await tunnel_handler.handle_tunnel_open(msg)

    assert connect.call_args.kwargs["open_timeout"] == TUNNEL_OPEN_SECONDS
    await tunnel_handler.stop()
