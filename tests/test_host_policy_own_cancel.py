"""A revocation the guard handles leaves the connection's task not cancelled.

The guard cancels a connection's task when its permission is revoked, then
handles that cancel itself. Left counted on the task, the cancel reads as one
someone else asked for, and a cancel scope around the task (a test client's,
anyio's) raises it again at its own exit.
"""
import asyncio

from fastapi import FastAPI, WebSocket
import pytest

from openavc.api.host_policy import EndpointPolicy, HTTPPolicy, configure_policy
from openavc.core.host_policy import HostCategory, PolicySnapshot
from tests.test_host_policy_websocket import MutableHost, application, scope


async def _served(wrapped, connection_scope, receive, send) -> int:
    await wrapped(connection_scope, receive, send)
    return asyncio.current_task().cancelling()


async def _ignore(message) -> None:
    return None


@pytest.mark.asyncio
async def test_a_revoked_socket_leaves_its_task_not_cancelled():
    entered = asyncio.Event()

    async def endpoint(ws: WebSocket):
        await ws.accept()
        entered.set()
        await ws.receive_text()

    app, host, wrapped = application(endpoint)
    queue = asyncio.Queue()
    await queue.put({"type": "websocket.connect"})

    task = asyncio.create_task(_served(wrapped, scope(app), queue.get, _ignore))
    await asyncio.wait_for(entered.wait(), 1)
    host.current = PolicySnapshot(2, True, False)
    await host.apply_current(timeout=0)
    assert await asyncio.wait_for(task, 1) == 0


@pytest.mark.asyncio
async def test_a_revoked_request_leaves_its_task_not_cancelled():
    entered = asyncio.Event()

    async def endpoint(request_scope, receive, send):
        entered.set()
        await receive()

    app, host = FastAPI(), MutableHost()
    configure_policy(app, host)
    wrapped = HTTPPolicy(endpoint, EndpointPolicy(HostCategory.PANEL))
    request_scope = {**scope(app), "type": "http", "method": "GET", "scheme": "http"}
    request_scope.pop("subprotocols")

    task = asyncio.create_task(_served(wrapped, request_scope, asyncio.Queue().get, _ignore))
    await asyncio.wait_for(entered.wait(), 1)
    host.current = PolicySnapshot(2, True, False)
    await host.apply_current(timeout=0)
    assert await asyncio.wait_for(task, 1) == 0
