"""The panel socket gate: 4010 after accept, the closes, the Programmer push.

Through the real endpoint, on a claimed instance, because what a browser
sees (a close code it can read, a socket that stays up) is the whole point.
"""

from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from openavc.core.panel_devices import CLOSE_CODE_ANOTHER_PAGE, CLOSE_CODE_NOT_APPROVED
from tests.panel_access_helpers import (
    PASSWORD,
    TUNNEL_HEADERS,
    approve_a_device,
    cookie_header,
    SYSTEM_ADDRESS,
    lan_client,
    loopback_client,
    tablet_client,
)

AUTH = ("admin", PASSWORD)


def _basic_header() -> dict[str, str]:
    import base64

    token = base64.b64encode(f"admin:{PASSWORD}".encode()).decode()
    return {"authorization": f"Basic {token}"}


def _handshake(sock) -> None:
    assert sock.receive_json()["type"] == "state.snapshot"
    assert sock.receive_json()["type"] == "ui.definition"


def _alive(sock) -> bool:
    """A round trip proves the socket is up and served."""
    sock.send_json({"type": "ui.page", "page_id": "main"})
    msg = sock.receive_json()
    return msg["type"] == "ui.navigate"


def _refused(sock) -> None:
    with pytest.raises(WebSocketDisconnect) as exc:
        sock.receive_json()
    assert exc.value.code == CLOSE_CODE_NOT_APPROVED


def test_a_stranger_is_accepted_then_closed_with_4010(claimed_engine, access_mode):
    access_mode("approved")
    with lan_client().websocket_connect("/ws?client=panel") as sock:
        # The handshake completed (we are inside the context), so a browser
        # gets a real close code rather than a 1006 it cannot read.
        _refused(sock)


def test_a_refused_socket_holds_no_slot(claimed_engine, access_mode, monkeypatch):
    from openavc.api import ws as ws_mod

    access_mode("approved")
    monkeypatch.setattr(ws_mod, "MAX_WS_CONNECTIONS", 1)
    client = lan_client()
    with client.websocket_connect("/ws?client=panel") as first:
        _refused(first)
    with client.websocket_connect("/ws?client=panel", headers=_basic_header()) as sock:
        _handshake(sock)
        assert _alive(sock)


def test_an_approved_cookie_is_admitted(claimed_engine, access_mode):
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)
    with client.websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, value)) as sock:
        _handshake(sock)
        assert _alive(sock)
    # The connect counted as the device being seen.
    approved = claimed_engine.panel_devices.list_devices()["approved"][0]
    assert approved["last_seen"]


def test_a_wrong_cookie_is_refused(claimed_engine, access_mode):
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)
    wrong = value.split(".")[0] + ".not-it"
    with client.websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, wrong)) as sock:
        _refused(sock)


def test_the_console_a_tunnel_and_a_credential_need_no_approval(claimed_engine, access_mode):
    access_mode("approved")
    with loopback_client().websocket_connect("/ws?client=panel") as sock:
        _handshake(sock)
        assert _alive(sock)
    with loopback_client().websocket_connect("/ws?client=panel", headers=TUNNEL_HEADERS) as sock:
        _handshake(sock)
        assert _alive(sock)
    with lan_client().websocket_connect("/ws?client=panel", headers=_basic_header()) as sock:
        _handshake(sock)
        assert _alive(sock)


def test_a_revoke_closes_the_device_s_sockets_with_4010(claimed_engine, access_mode):
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)
    device_id = value.split(".")[0]
    with lan_client().websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, value)) as sock:
        _handshake(sock)
        resp = client.delete(f"/api/panel/devices/{device_id}", auth=AUTH)
        assert resp.status_code == 200
        _refused(sock)
    # And the same cookie is a stranger from now on.
    with lan_client().websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, value)) as sock:
        _refused(sock)


def test_every_client_is_served_on_the_one_server_loop(claimed_engine, access_mode):
    """A running server serves every connection on one event loop, and the
    gate's closes and revocations rely on it. The test clients here are
    served the same way, so a change one client makes reaches another
    client's socket from the loop that owns it."""
    access_mode("open")
    with loopback_client().websocket_connect("/ws?client=panel") as console, \
            lan_client().websocket_connect("/ws?client=panel", headers=_basic_header()) as credentialed:
        _handshake(console)
        _handshake(credentialed)
        writers = list(claimed_engine.ws._writers.values())
        assert len(writers) == 2
        assert writers[0].get_loop() is writers[1].get_loop()


def test_switching_to_approved_closes_only_the_open_mode_sockets(claimed_engine, access_mode):
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)
    access_mode("open")

    with lan_client().websocket_connect("/ws?client=panel") as stranger, \
            loopback_client().websocket_connect("/ws?client=panel") as console, \
            loopback_client().websocket_connect("/ws?client=panel", headers=TUNNEL_HEADERS) as tunnel, \
            lan_client().websocket_connect("/ws?client=panel", headers=_basic_header()) as credentialed, \
            lan_client().websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, value)) as approved:
        for sock in (stranger, console, tunnel, credentialed, approved):
            _handshake(sock)

        resp = client.patch("/api/system/config", json={"panels": {"access": "approved"}}, auth=AUTH)
        assert resp.status_code == 200

        _refused(stranger)
        for sock in (console, tunnel, credentialed, approved):
            assert _alive(sock)


def test_switching_to_open_changes_nothing_for_connected_clients(claimed_engine, access_mode):
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)
    with client.websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, value)) as sock:
        _handshake(sock)
        client.patch("/api/system/config", json={"panels": {"access": "open"}}, auth=AUTH)
        assert _alive(sock)


def test_the_change_reaches_programmer_clients_and_never_a_panel(claimed_engine, access_mode):
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)

    with lan_client().websocket_connect("/ws?client=programmer", headers=_basic_header()) as programmer, \
            lan_client().websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, value)) as panel:
        _handshake(programmer)
        _handshake(panel)

        # A new device asks to connect.
        first = lan_client().get("/api/panel/access")
        code = first.json()["code"]

        push = programmer.receive_json()
        assert push["type"] == "panel.devices.changed"
        assert push["reason"] == "pending"
        assert push["device"]["code"] == code
        assert push["device"]["platform"]
        assert "secret" not in str(push)

        # The panel's next message is answered directly: nothing was queued
        # for it in between.
        assert _alive(panel)

        # Every other change is pushed the same way.
        device_id = claimed_engine.panel_devices.list_devices()["pending"][0]["id"]
        client.post(f"/api/panel/devices/{device_id}/deny", auth=AUTH)
        assert programmer.receive_json()["reason"] == "denied"
        client.patch("/api/system/config", json={"panels": {"access": "open"}}, auth=AUTH)
        changed = programmer.receive_json()
        assert changed["reason"] == "access_changed" and changed["access"] == "open"
        assert _alive(panel)


def test_a_programmer_socket_is_not_a_panel(claimed_engine, access_mode):
    """The gate is for panels only; the Programmer's socket keeps its own
    credential rule (a bare programmer request is refused before accept)."""
    access_mode("approved")
    with pytest.raises(WebSocketDisconnect) as exc:
        with lan_client().websocket_connect("/ws?client=programmer"):
            pass
    assert exc.value.code == 4001


# --- A page at another address -----------------------------------------------
#
# A browser opens a socket for every page it runs, and says which page in the
# handshake's Origin. A page that is not this system's own gets in only with a
# credential it presented itself, or through the cloud tunnel (the cloud
# decided who may open the session), never on what the browser carries for it:
# this computer's own screen, an approved panel's cookie, or the open mode.

# The panel page at the address each client connects to: this computer's
# screen opens localhost (loopback_client), a tablet the test server's name.
SCREEN_PAGE = {"origin": "http://localhost"}
OWN_PAGE = {"origin": "http://testserver"}
ANOTHER_SITE = {"origin": "http://example.com"}
SANDBOXED_FRAME = {"origin": "null"}


def _refused_as_another_page(sock) -> None:
    with pytest.raises(WebSocketDisconnect) as exc:
        sock.receive_json()
    assert exc.value.code == CLOSE_CODE_ANOTHER_PAGE


@pytest.mark.parametrize("page", [ANOTHER_SITE, SANDBOXED_FRAME])
def test_another_page_on_this_computer_is_not_its_screen(claimed_engine, access_mode, page):
    access_mode("approved")
    with loopback_client().websocket_connect("/ws?client=panel", headers=page) as sock:
        _refused_as_another_page(sock)


def test_this_system_s_own_page_on_this_computer_is(claimed_engine, access_mode):
    access_mode("approved")
    with loopback_client().websocket_connect("/ws?client=panel", headers=SCREEN_PAGE) as sock:
        _handshake(sock)
        assert _alive(sock)


def test_another_page_does_not_get_in_on_an_approved_cookie(claimed_engine, access_mode):
    """A page on another port of the same computer is the same site to the
    browser, so its socket carries the approved panel's cookie."""
    access_mode("approved")
    client = lan_client()
    value = approve_a_device(client, claimed_engine)
    headers = {**cookie_header(claimed_engine, value), "origin": "http://testserver:3000"}
    with lan_client().websocket_connect("/ws?client=panel", headers=headers) as sock:
        _refused_as_another_page(sock)
    headers = {**cookie_header(claimed_engine, value), **OWN_PAGE}
    with lan_client().websocket_connect("/ws?client=panel", headers=headers) as sock:
        _handshake(sock)


def test_another_page_does_not_get_in_on_the_open_mode(claimed_engine, access_mode):
    access_mode("open")
    with tablet_client().websocket_connect("/ws?client=panel", headers=ANOTHER_SITE) as sock:
        _refused_as_another_page(sock)
    with tablet_client().websocket_connect(
        "/ws?client=panel", headers={"origin": f"http://{SYSTEM_ADDRESS}"},
    ) as sock:
        _handshake(sock)


def test_another_page_with_its_own_credential_gets_in(claimed_engine, access_mode):
    """A page puts a credential in its socket's subprotocol itself."""
    access_mode("approved")
    with lan_client().websocket_connect(
        "/ws?client=panel", headers=ANOTHER_SITE, subprotocols=[f"auth.{PASSWORD}"],
    ) as sock:
        _handshake(sock)
        assert _alive(sock)


@pytest.mark.parametrize("client_type", ["panel", "programmer"])
def test_a_sign_in_the_browser_remembers_is_not_another_page_s(claimed_engine, access_mode, client_type):
    """A page cannot set Authorization on a socket: the browser adds the
    sign-in it remembers for this system to any page's handshake."""
    access_mode("approved")
    with lan_client().websocket_connect(
        f"/ws?client={client_type}", headers={**_basic_header(), **ANOTHER_SITE},
    ) as sock:
        _refused_as_another_page(sock)
    with lan_client().websocket_connect(
        f"/ws?client={client_type}", headers={**_basic_header(), **OWN_PAGE},
    ) as sock:
        _handshake(sock)


def test_the_cloud_tunnel_carries_the_session_s_origin_and_gets_in(claimed_engine, access_mode):
    access_mode("approved")
    headers = {**TUNNEL_HEADERS, "origin": "https://t-1234.remote.example"}
    with loopback_client().websocket_connect("/ws?client=panel", headers=headers) as sock:
        _handshake(sock)
        assert _alive(sock)


def test_an_open_instance_s_programmer_is_not_another_page_s(claimed_engine, monkeypatch):
    """With no credential set and anonymous access allowed, every socket is
    signed in. A page at another address still is not."""
    import openavc.api.auth as auth_mod

    monkeypatch.setattr(auth_mod, "_get_password", lambda: "")
    monkeypatch.setattr(auth_mod, "anonymous_access_allowed", lambda: True)
    with lan_client().websocket_connect("/ws?client=programmer", headers=ANOTHER_SITE) as sock:
        _refused_as_another_page(sock)
    with lan_client().websocket_connect("/ws?client=panel", headers=ANOTHER_SITE) as sock:
        _refused_as_another_page(sock)
    with lan_client().websocket_connect("/ws?client=programmer", headers=OWN_PAGE) as sock:
        _handshake(sock)


# --- A name this system does not answer to ------------------------------------
#
# A site can make its own name resolve to this system's address. Its page's
# Origin then matches the Host it addressed, so it is not another page; what
# tells it apart is the name. Anyone on the network covers a panel opened at
# one of the system's own names (an address, its computer name, a
# certificate's, or one added in Settings); at any other name the panel waits
# for approval as it would with Approved panels only.

REBOUND = "attacker.example:8080"
SITE_NAME = "av-room1.example.edu"


def _tablet(addressed: str):
    """A tablet that opened the panel at ``addressed``, and its page's
    Origin, the same address."""
    return tablet_client(addressed), {"origin": f"http://{addressed}"}


def test_a_name_made_to_resolve_here_waits_for_approval_in_open_mode(claimed_engine, access_mode):
    access_mode("open")
    client, page = _tablet(REBOUND)
    with client.websocket_connect("/ws?client=panel", headers=page) as sock:
        _refused(sock)
    first = client.get("/api/panel/access", headers=page).json()
    assert first["access"] == "approved"
    assert first["status"] == "pending" and first["code"]


def test_the_system_s_address_is_still_open(claimed_engine, access_mode):
    access_mode("open")
    client, page = _tablet(SYSTEM_ADDRESS)
    with client.websocket_connect("/ws?client=panel", headers=page) as sock:
        _handshake(sock)
        assert _alive(sock)
    assert client.get("/api/panel/access", headers=page).json() == {"access": "open"}


def test_the_computer_s_own_name_is_still_open(claimed_engine, access_mode, monkeypatch):
    import socket

    access_mode("open")
    monkeypatch.setattr(socket, "gethostname", lambda: "boardroom-pi")
    client, page = _tablet("boardroom-pi.local:8080")
    with client.websocket_connect("/ws?client=panel", headers=page) as sock:
        _handshake(sock)


def test_a_name_added_in_settings_is_open(claimed_engine, access_mode, host_names):
    access_mode("open")
    client, page = _tablet(f"{SITE_NAME}:8080")
    with client.websocket_connect("/ws?client=panel", headers=page) as sock:
        _refused(sock)
    resp = lan_client().patch(
        "/api/system/config", json={"network": {"host_names": [SITE_NAME]}}, auth=AUTH,
    )
    assert resp.status_code == 200, resp.text
    with client.websocket_connect("/ws?client=panel", headers=page) as sock:
        _handshake(sock)
    assert client.get("/api/panel/access", headers=page).json() == {"access": "open"}


def test_a_panel_approved_at_another_name_gets_in_in_open_mode(claimed_engine, access_mode):
    access_mode("open")
    client, page = _tablet(f"{SITE_NAME}:8080")
    value = approve_a_device(client, claimed_engine)
    with client.websocket_connect(
        "/ws?client=panel", headers={**page, **cookie_header(claimed_engine, value)},
    ) as sock:
        _handshake(sock)
        assert _alive(sock)


def test_a_proxy_s_forwarded_name_has_to_be_one_too(claimed_engine, access_mode, monkeypatch, host_names):
    """Behind a trusted proxy, the name the browser used may arrive as the
    proxy's X-Forwarded-Host; each name it was addressed by is judged."""
    access_mode("open")
    monkeypatch.setattr("openavc.config.TRUST_FORWARDED_FOR", True)
    client, _ = _tablet("localhost:8080")
    headers = {"origin": "https://av.example.edu", "x-forwarded-host": "av.example.edu"}
    with client.websocket_connect("/ws?client=panel", headers=headers) as sock:
        _refused(sock)
    host_names(["av.example.edu"])
    with client.websocket_connect("/ws?client=panel", headers=headers) as sock:
        _handshake(sock)


def test_the_log_names_the_name_a_waiting_panel_was_opened_at(claimed_engine, access_mode, caplog):
    import logging

    access_mode("open")
    client, page = _tablet(f"{SITE_NAME}:8080")
    with caplog.at_level(logging.INFO, logger="openavc.api.panel_access"):
        client.get("/api/panel/access", headers=page)
    assert f"opened at {SITE_NAME}, which is not one of this system's names" in caplog.text


def test_an_open_admission_holds_only_at_the_system_s_own_names(access_mode):
    """What a plugin's panel token asks again on every use."""
    from starlette.requests import Request

    from openavc.api.panel_access import Admission, still_admits

    def at(host: str) -> Request:
        return Request({"type": "http", "method": "GET", "path": "/", "client": ("192.0.2.30", 1),
                        "headers": [(b"host", host.encode())]})

    access_mode("open")
    assert still_admits(at(SYSTEM_ADDRESS), Admission(True, "open"))
    assert not still_admits(at(REBOUND), Admission(True, "open"))


def test_a_program_connecting_at_a_name_of_its_own_keeps_the_open_mode(claimed_engine, access_mode):
    """Node-RED, or a script, joins as a panel with no API key at whatever
    name it was given. No browser opened its socket (every browser sends an
    Origin on one), so no site can make one."""
    access_mode("open")
    client, _ = _tablet(f"{SITE_NAME}:8080")
    with client.websocket_connect("/ws?client=panel") as sock:
        _handshake(sock)
        assert _alive(sock)


def test_taking_a_name_off_the_list_sends_its_panels_to_the_waiting_screen(
    claimed_engine, access_mode, host_names,
):
    access_mode("open")
    host_names([SITE_NAME])
    at_the_name, page = _tablet(f"{SITE_NAME}:8080")
    at_the_address, own = _tablet(SYSTEM_ADDRESS)
    with at_the_name.websocket_connect("/ws?client=panel", headers=page) as named, \
            at_the_address.websocket_connect("/ws?client=panel", headers=own) as addressed:
        _handshake(named)
        _handshake(addressed)
        resp = lan_client().patch(
            "/api/system/config", json={"network": {"host_names": []}}, auth=AUTH,
        )
        assert resp.status_code == 200, resp.text
        _refused(named)
        assert _alive(addressed)


def test_the_log_names_the_name_a_proxy_passed_on_not_its_upstream(claimed_engine, access_mode, monkeypatch, caplog):
    import logging

    access_mode("open")
    monkeypatch.setattr("openavc.config.TRUST_FORWARDED_FOR", True)
    client, _ = _tablet("localhost:8080")
    with caplog.at_level(logging.INFO, logger="openavc.api.panel_access"):
        client.get("/api/panel/access", headers={"x-forwarded-host": SITE_NAME})
    assert f"opened at {SITE_NAME}, which is not one of this system's names" in caplog.text
