"""A tablet approved on the system's plain address stays approved when HTTPS
with a cloud certificate sends it to the certificate's name, in a real browser.

The server runs HTTPS with a test cloud certificate; Chromium resolves the
certificate's names to this host and is told to accept the test certificate.
The browser holds the approval cookie a tablet approved over plain HTTP holds
(scoped to the bare address, not Secure), loads the panel on the plain port,
and must land on the certified name with the panel drawn and no new code
waiting: the redirect page, the transfer, the cookie a browser accepts on
that navigation and the check-in that reads it.
"""

from __future__ import annotations

import base64
import json
import socket
import ssl
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pytest
from playwright.sync_api import expect

from openavc.redirects import MOVED_CLOSE
from openavc.tls import cloud_cert_paths
from tests import gates
from tests.e2e.conftest import _pick_free_port
from tests.helpers import make_cloud_cert_pem

pytest.importorskip("playwright.sync_api")

PASSWORD = "e2e-panel-transfer"
LABEL = "ab12cd34ef56ab78"
ZONE = "i.certtest.invalid"
READY_TIMEOUT = 20_000

XDIST_SPREAD = True


def _lan_address() -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        address = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    return None if address.startswith("127.") else address


def _tls_port(lan: str) -> int:
    """A port the HTTPS listener, bound to every address, can take: free on
    loopback, where the other tests' servers listen, and on the network
    address the browser reaches it on, and one Chromium will load."""
    while True:
        port = _pick_free_port()
        with socket.socket() as probe:
            try:
                probe.bind((lan, port))
            except OSError:
                continue
        return port


def _project() -> dict[str, Any]:
    return {
        "openavc_version": "0.13.0",
        "project": {"id": "panel_transfer_e2e", "name": "Boardroom", "description": "",
                    "created": "2026-01-01T00:00:00", "modified": "2026-01-01T00:00:00"},
        "variables": [],
        "ui": {
            "settings": {"theme": "dark-default"},
            "pages": [{
                "id": "main", "name": "Main", "page_type": "page",
                "layouts": [{"id": "landscape", "orientation": "landscape", "primary": True,
                             "inherits": None,
                             "placements": {"lbl": {"x": 4.0, "y": 4.0, "w": 30.0, "h": 14.0}},
                             "hidden": []}],
                "elements": [{"id": "lbl", "type": "button", "label": "Ready", "parent": None,
                              "bindings": {}}],
                "master_elements": [],
            }],
            "master_elements": [],
            "page_groups": [],
        },
    }


def _https(url: str, cookie: str | None = None) -> tuple[Any, str | None]:
    """A check-in over the bare address's HTTPS, which presents the test
    certificate; returns the answer and the cookie it set, if any."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    headers = {"Cookie": cookie} if cookie else {}
    with urlopen(Request(url, headers=headers), timeout=5.0, context=context) as resp:
        set_cookie = resp.headers.get("Set-Cookie")
        return json.loads(resp.read().decode("utf-8")), set_cookie


def _api(base_url: str, method: str, path: str, body: dict | None = None) -> Any:
    token = base64.b64encode(f"admin:{PASSWORD}".encode()).decode()
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = Request(f"{base_url}{path}", data=data, method=method, headers={
        "Authorization": f"Basic {token}", "Content-Type": "application/json",
    })
    with urlopen(req, timeout=5.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _approved_cookie(lan: str, tls_port: int, base_url: str) -> tuple[str, str]:
    """(name, value) of an approved panel cookie, walked through the API the
    way a tablet is approved."""
    _, set_cookie = _https(f"https://{lan}:{tls_port}/api/panel/access")
    pending = set_cookie.split(";", 1)[0]
    name, value = pending.split("=", 1)
    _api(base_url, "POST", f"/api/panel/devices/{value.split('.', 1)[0]}/approve", {"name": "Wall"})
    answer, set_cookie = _https(f"https://{lan}:{tls_port}/api/panel/access", pending)
    assert answer["status"] == "approved", answer
    return name, set_cookie.split(";", 1)[0].split("=", 1)[1]


def test_an_approved_tablet_arrives_at_the_certified_name_still_approved(
    server_factory, playwright,
) -> None:
    lan = _lan_address()
    if lan is None:
        gates.skip_or_fail(gates.E2E, "this host has no network address to reach")
    tls_port = _tls_port(lan)
    cert_pem, key_pem = make_cloud_cert_pem(LABEL, ZONE)
    cert_path, key_path = cloud_cert_paths(Path())
    handle = server_factory(
        project_overrides=_project(),
        # Every address, so the harness reaches the server on loopback (the
        # box's own screen, never redirected) and the browser on the network
        # address (a tablet, redirected to HTTPS).
        bind="0.0.0.0",
        env={"OPENAVC_PROGRAMMER_PASSWORD": PASSWORD, "OPENAVC_ALLOW_ANONYMOUS": "false",
             "OPENAVC_PANEL_ACCESS": "approved"},
        system_json={"tls": {"enabled": True, "port": tls_port, "auto_generate": True,
                             "redirect_http": True, "cloud_cert": True}},
        data_files={str(cert_path): cert_pem, str(key_path): key_pem},
    )
    port = handle.base_url.rsplit(":", 1)[1]
    loopback = f"http://127.0.0.1:{port}"
    name, value = _approved_cookie(lan, tls_port, loopback)
    certified = f"{lan.replace('.', '-')}.{LABEL}.{ZONE}"

    browser = playwright.chromium.launch(args=[
        f"--host-resolver-rules=MAP *.{ZONE} {lan}",
        "--ignore-certificate-errors",
    ])
    try:
        context = browser.new_context()
        # What a tablet approved over plain HTTP holds: the cookie of the
        # bare address, not Secure.
        context.add_cookies([{"name": name, "value": value, "domain": lan, "path": "/",
                              "httpOnly": True, "sameSite": "Lax"}])
        page = context.new_page()
        page.goto(f"http://{lan}:{port}/panel/", wait_until="domcontentloaded")

        expect(page.locator('[data-element-id="lbl"]')).to_be_visible(timeout=READY_TIMEOUT)
        assert page.url == f"https://{certified}:{tls_port}/panel/", page.url
        expect(page.locator("#panel-access-overlay")).to_have_count(0)
        assert _api(loopback, "GET", "/api/panel/devices")["pending"] == []
        carried = [c for c in context.cookies(f"https://{certified}:{tls_port}/") if c["name"] == name]
        assert [c["value"] for c in carried] == [value]
        assert carried[0]["secure"]
    finally:
        browser.close()

    # A panel page left open on the plain address reconnects its socket
    # there: the real listener accepts it and closes it with the moved code.
    assert _closed_with(f"ws://{lan}:{port}/ws?client=panel") == MOVED_CLOSE


def _closed_with(url: str) -> int | None:
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    with connect(url, open_timeout=5) as ws:
        try:
            ws.recv(timeout=5)
        except ConnectionClosed as closed:
            return closed.rcvd.code if closed.rcvd else None
    return None
