"""The plain HTTP port's answer to a WebSocket while HTTPS is on.

A socket cannot follow a redirect. A panel left open on the system's plain
address when HTTPS was turned on keeps reconnecting its socket there; with a
cloud certificate active the plain port accepts it and closes it with the
moved code, so the page loads itself again and follows the redirect to the
certified name (web/panel/modules/moved.js). Anything else is refused before
the handshake, as it always was.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from openavc import tls
from openavc.redirects import MOVED_CLOSE, build_redirect_app
from tests.helpers import make_cloud_cert_pem

LABEL = "ab12cd34ef56ab78"
ZONE = "i.certtest.invalid"


@pytest.fixture(autouse=True)
def _clean_holder():
    tls.cloud_cert_holder().clear()
    yield
    tls.cloud_cert_holder().clear()


def _install_cloud_cert(tmp_path) -> None:
    cert_pem, key_pem = make_cloud_cert_pem(LABEL, ZONE)
    tls.install_cloud_cert(tmp_path, cert_pem, key_pem)


def _client() -> TestClient:
    return TestClient(build_redirect_app(8443))


def test_a_socket_is_told_the_address_moved_when_a_certified_name_awaits(tmp_path):
    """A panel left open on the plain address when HTTPS was turned on keeps
    reconnecting its socket there. With a cloud certificate active, the plain
    port accepts that socket and closes it with the moved code, so the page
    loads itself again and follows the redirect to the certified name."""
    _install_cloud_cert(tmp_path)
    with _client().websocket_connect("/ws?client=panel", headers={"host": "192.168.1.20:8080"}) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == MOVED_CLOSE


@pytest.mark.parametrize("host", ["192.168.1.20:8080", "myserver:8080"])
def test_a_socket_with_no_certified_name_is_refused_as_before(host):
    """Without a certified name to go to, a reload lands on the bare address's
    certificate warning; the socket is refused before the handshake, as it
    always was."""
    with pytest.raises(WebSocketDisconnect):
        with _client().websocket_connect("/ws", headers={"host": host}):
            pass


def test_the_port_80_listener_without_https_refuses_a_socket_as_before(tmp_path):
    _install_cloud_cert(tmp_path)
    app = build_redirect_app(8080, scheme="http")
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect("/ws", headers={"host": "192.168.1.20"}):
            pass


def test_the_panel_knows_the_moved_code():
    moved = Path(__file__).resolve().parents[1] / "openavc" / "web" / "panel" / "modules" / "moved.js"
    assert f"export const MOVED_CLOSE = {MOVED_CLOSE};" in moved.read_text(encoding="utf-8")
