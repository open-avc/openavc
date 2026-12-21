"""A route that runs no sign-in check before reading its body takes a capped body.

A route whose policy authenticates early refuses a caller before a byte of the
body is read. One that does not (first-run setup, sign-in, the panel's unlock and
claim, device push, a plugin's guest routes) would otherwise read whatever
arrives, so anyone on the network could make the server hold a body of any size.
"""
import asyncio

from fastapi import APIRouter, Body, FastAPI
from fastapi.testclient import TestClient
import pytest

from openavc.api.host_policy import (
    EndpointPolicy,
    HostPolicyMiddleware,
    configure_policy,
    policy_route,
)
from openavc.api.open_route_body import OPEN_BODY_MOST
from openavc.api.plugin_ext import mount_plugin_guest_router, unmount_plugin_guest_router
from openavc.core.host_policy import HostCategory, HostPolicy

CHUNK = 64 * 1024


def application():
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    configure_policy(app, HostPolicy())

    # The server's own stack has middleware of this kind under the policy: it
    # reads the body in a task group of its own, which wraps an error raised
    # while reading it.
    @app.middleware("http")
    async def passing(request, call_next):
        return await call_next(request)

    app.add_middleware(HostPolicyMiddleware)
    return app


@pytest.fixture
def setup_app(isolated_auth_config):
    """The real first-run setup route, on a system that is already claimed."""
    from openavc.api.routes import auth as auth_routes
    from openavc.api.routes import push as push_routes

    isolated_auth_config.set("auth", "programmer_username", "engineer")
    isolated_auth_config.set("auth", "programmer_password", "disposable-claimed-password")
    app = application()
    app.include_router(auth_routes.open_router, prefix="/api")
    app.include_router(push_routes.open_router, prefix="/api")
    return app


def http_scope(path, headers):
    return {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
            "method": "POST", "path": path, "raw_path": path.encode(),
            "query_string": b"", "root_path": "", "scheme": "http",
            "headers": [(b"host", b"localhost"), (b"content-type", b"application/json"), *headers],
            "server": ("localhost", 80), "client": ("192.0.2.10", 40000), "http_version": "1.1"}


def run(app, path, headers, chunks):
    """Send ``chunks`` as the body; return the response status and how many chunks were read."""
    sent, taken = [], []
    remaining = list(chunks)

    async def receive():
        if not remaining:
            return {"type": "http.disconnect"}
        taken.append(remaining.pop(0))
        return {"type": "http.request", "body": taken[-1], "more_body": bool(remaining)}

    async def send(message):
        sent.append(message)

    asyncio.run(app(http_scope(path, headers), receive, send))
    return sent[0]["status"], len(taken)


def test_a_declared_body_over_the_cap_is_refused_before_any_of_it_is_read(setup_app):
    size = 25 * 1024 * 1024
    status, taken = run(setup_app, "/api/auth/setup", [(b"content-length", str(size).encode())],
                        [b"x" * CHUNK] * (size // CHUNK))
    assert status == 413
    assert taken == 0


def test_a_body_that_declares_no_size_is_cut_off_once_it_passes_the_cap(setup_app):
    chunks = [b"x" * CHUNK] * 400  # 25 MB, chunked
    status, taken = run(setup_app, "/api/auth/setup", [(b"transfer-encoding", b"chunked")], chunks)
    assert status == 413
    assert taken * CHUNK <= OPEN_BODY_MOST + CHUNK


def test_a_body_within_the_cap_reaches_the_route(setup_app):
    response = TestClient(setup_app).post("/api/auth/setup", json={"password": "anotheradmin1"})
    assert response.status_code == 409  # The route ran: the system is already claimed.


def test_the_refusal_says_what_the_address_accepts(setup_app):
    response = TestClient(setup_app).post("/api/auth/setup", content=b"x" * (OPEN_BODY_MOST + 1))
    assert response.status_code == 413
    assert response.json()["detail"] == "This request is too large. This address accepts at most 256 KB."


def test_device_push_takes_a_larger_body_than_the_default(setup_app):
    """Event XML from a large system can pass the default; it stays bounded."""
    client = TestClient(setup_app)
    # No device is subscribed, so the route answers on its own once it has the body.
    assert client.post("/api/push/acme_widget", content=b"<e/>" * (OPEN_BODY_MOST // 2)).status_code != 413
    refused = client.post("/api/push/acme_widget", content=b"x" * (4 * 1024 * 1024))
    assert refused.status_code == 413
    assert refused.json()["detail"] == "This request is too large. This address accepts at most 1 MB."


def test_a_route_that_signs_in_before_reading_is_not_capped():
    async def signed_in(request):
        return None

    app = application()
    router = APIRouter(route_class=policy_route(EndpointPolicy(HostCategory.PROGRAMMER, signed_in)))

    @router.post("/upload")
    async def upload(value: dict = Body()):
        return {"size": len(value["data"])}

    app.include_router(router)
    data = "x" * (2 * OPEN_BODY_MOST)
    response = TestClient(app).post("/upload", json={"data": data})
    assert response.status_code == 200
    assert response.json() == {"size": len(data)}


def test_a_plugin_guest_route_is_capped(isolated_auth_config):
    app = application()
    guest = APIRouter()
    reached = []

    @guest.post("/connect")
    async def connect(value: dict = Body()):
        reached.append(value)
        return {"ok": True}

    mount_plugin_guest_router(app, "policy_example", guest)
    try:
        client = TestClient(app)
        path = "/api/plugins/policy_example/guest/connect"
        assert client.post(path, json={"code": "1234"}).status_code == 200
        assert client.post(path, content=b"x" * (25 * 1024 * 1024)).status_code == 413
        assert reached == [{"code": "1234"}]
    finally:
        unmount_plugin_guest_router(app, "policy_example")
