"""Shared helpers for the panel approval tests.

A claimed instance (a password is set, so nothing is admitted by the
dev-checkout rule), a real engine whose panel device store lives in the
test's own directory, the access mode set for one test and put back, and an
ASGI wrapper that makes the app see whatever socket peer the test names. The
two fixtures (``claimed_engine``, ``access_mode``) are registered in
``tests/conftest.py`` and delegate to the generators here.

Every client these helpers build during a ``claimed_engine`` test is served on
one event loop, as a running server serves every connection. A test client
left to itself starts a new loop in a new thread for each request and socket,
so a settings change made by one request would close or revoke another
client's socket from a thread that does not own it, a race the server never
has.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from http.cookies import SimpleCookie

import anyio.from_thread
from anyio.from_thread import BlockingPortal
from fastapi.testclient import TestClient

import openavc.api.auth as auth_mod
from openavc.api import rest, ws
from openavc.core.engine import Engine
from openavc.core.panel_devices import PanelDeviceStore
from openavc.core.project_loader import load_project
from openavc.main import app
from openavc.system_config import get_system_config

PASSWORD = "panel-approval-pw"
SPACE_NAME = "Executive Boardroom"

TEST_PROJECT = {
    "project": {"id": "panel_approval_test", "name": SPACE_NAME},
    "devices": [],
    "variables": [],
    "macros": [],
    "ui": {
        "pages": [
            {
                "id": "main",
                "name": "Main",
                "grid": {"columns": 12, "rows": 8},
                "elements": [],
            }
        ],
        "settings": {"theme_id": "dark-default"},
    },
}


def make_engine(tmp_path) -> Engine:
    project_path = tmp_path / "project.avc"
    project_path.write_text(json.dumps(TEST_PROJECT), encoding="utf-8")
    engine = Engine(str(project_path))
    engine.project = load_project(str(project_path))
    engine._running = True
    engine.panel_devices = PanelDeviceStore(tmp_path / "panel_devices.json")
    return engine


# The loop every helper-built client is served on while a claimed_engine
# test runs; None outside one.
_server_loop: BlockingPortal | None = None


@contextmanager
def _one_server_loop():
    global _server_loop
    with anyio.from_thread.start_blocking_portal() as portal:
        _server_loop = portal
        try:
            yield
        finally:
            _server_loop = None


def _served_on_the_server_loop(client: TestClient) -> TestClient:
    if _server_loop is not None:
        client.portal = _server_loop
    return client


def claimed_engine_fixture(tmp_path, monkeypatch):
    """A real engine wired into the app, on an instance with a password,
    with every helper-built client served on one loop."""
    engine = make_engine(tmp_path)
    rest.set_engine(engine)
    ws.set_engine(engine)
    monkeypatch.setattr(auth_mod, "_get_password", lambda: PASSWORD)
    monkeypatch.setattr(auth_mod, "_get_username", lambda: "")
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: "")
    with _one_server_loop():
        yield engine
    rest.set_engine(None)
    ws.set_engine(None)


def setting_fixture(section: str, key: str):
    """Set ``section.key`` for one test and restore every layer of the
    section after it, the file included, so a PATCH in one test cannot leak
    into the next. Yields the setter."""
    cfg = get_system_config()
    saved_data = dict(cfg._data.get(section, {}))
    saved_file_data = dict(cfg._file_data.get(section, {}))
    saved_bytes = cfg.file_path.read_bytes() if cfg.file_path.exists() else None

    def _set(value) -> None:
        cfg.set(section, key, value)

    yield _set
    cfg._data[section] = saved_data
    cfg._file_data[section] = saved_file_data
    if saved_bytes is None:
        cfg.file_path.unlink(missing_ok=True)
    else:
        cfg.file_path.write_bytes(saved_bytes)


def access_mode_fixture():
    """``panels.access`` for one test: "approved" or "open"."""
    yield from setting_fixture("panels", "access")


def peer_app(host: str, addressed: str | None = None):
    """The app as seen from a socket peer at ``host``, which addressed the
    server as ``addressed`` (the Host header) when one is given: the test
    client's sockets otherwise name ``testserver`` whatever its base URL."""

    async def _app(scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            scope = dict(scope)
            scope["client"] = (host, 50000)
            if addressed is not None:
                scope["headers"] = [
                    (k, v) for k, v in scope.get("headers", []) if k != b"host"
                ] + [(b"host", addressed.encode())]
        await app(scope, receive, send)

    return _app


def lan_client(**kwargs) -> TestClient:
    return _served_on_the_server_loop(TestClient(app, **kwargs))


# Where a tablet on the network finds this system: an address, as the panel
# app, the QR code and the Dashboard give it.
SYSTEM_ADDRESS = "192.0.2.10:8080"


def tablet_client(addressed: str = SYSTEM_ADDRESS, **kwargs) -> TestClient:
    """A tablet on the network that opened the panel at ``addressed``. The
    plain ``lan_client`` addresses the test client's own name, ``testserver``,
    which is not one this system answers to, so with Panel access set to
    Anyone on the network it waits for approval like any panel at a name
    that is not the system's."""
    return _served_on_the_server_loop(TestClient(peer_app("192.0.2.30", addressed=addressed), **kwargs))


def loopback_client(**kwargs) -> TestClient:
    """This computer's own screen: a loopback peer that addressed localhost,
    as the kiosk and the shortcuts do (a name a page could rebind is not the
    console)."""
    return _served_on_the_server_loop(TestClient(peer_app("127.0.0.1", addressed="localhost"), **kwargs))


TUNNEL_HEADERS = {"x-openavc-tunneled": "1"}


def set_cookie_of(resp) -> SimpleCookie | None:
    raw = resp.headers.get("set-cookie")
    if raw is None:
        return None
    jar: SimpleCookie = SimpleCookie()
    jar.load(raw)
    return jar


def cookie_header(engine: Engine, value: str) -> dict[str, str]:
    from openavc.api.panel_access import cookie_name

    return {"cookie": f"{cookie_name(engine.instance_id)}={value}"}


def approve_a_device(client: TestClient, engine: Engine, name: str = "Test panel") -> str:
    """Walk a device from first check-in to an approved cookie. Returns the
    approved cookie value the device holds afterwards."""
    from openavc.api.panel_access import cookie_name

    first = client.get("/api/panel/access")
    assert first.json()["status"] == "pending", first.json()
    pending_value = set_cookie_of(first)[cookie_name(engine.instance_id)].value
    device_id = pending_value.split(".", 1)[0]
    engine.panel_devices.approve(device_id, name, "test")
    second = client.get("/api/panel/access", headers=cookie_header(engine, pending_value))
    assert second.json()["status"] == "approved", second.json()
    return set_cookie_of(second)[cookie_name(engine.instance_id)].value
