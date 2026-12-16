"""An instance open to anonymous access signs in a caller only at one of its
own names.

A site can make its own name resolve to this system's address. A browser that
visits it then reaches the system at the site's name, its page's Origin
matching that name, so the another-page rule passes it. With no password and
anonymous access allowed, the Programmer's REST API and socket used to sign it
in: configuration writes, project reads. Every request is judged by the name
it used, and so is a socket a browser opened (one carrying Origin); a program's
socket, which no site can make a browser open, is not.

Through the real app, at a peer on the network, so the name in the Host header
is the only thing that differs between the refused case and the admitted one.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import openavc.api.auth as auth_mod
from openavc.api import rest, ws
from openavc.core.panel_devices import CLOSE_CODE_NOT_APPROVED
from openavc.system_config import get_system_config
from tests.panel_access_helpers import SYSTEM_ADDRESS, make_engine, peer_app

REBOUND = "rebound.example:8080"
LISTED = "av-room1.example.edu"


@pytest.fixture
def no_credential_engine(tmp_path, isolated_auth_config):
    """A real engine wired into the app on an instance with no credential."""
    engine = make_engine(tmp_path)
    rest.set_engine(engine)
    ws.set_engine(engine)
    isolated_auth_config.set("auth", "programmer_password", "")
    isolated_auth_config.set("auth", "api_key", "")
    yield engine
    rest.set_engine(None)
    ws.set_engine(None)


@pytest.fixture
def open_engine(no_credential_engine, isolated_auth_config):
    """No credential, and anonymous access allowed."""
    isolated_auth_config.set("auth", "allow_anonymous", True)
    return no_credential_engine


def _browser(addressed: str) -> tuple[TestClient, dict[str, str]]:
    """A browser on the network whose page was opened at ``addressed``: the
    client, and the Origin its page puts on a write or a socket."""
    return TestClient(peer_app("192.0.2.30", addressed=addressed)), {"origin": f"http://{addressed}"}


class TestARequestAtAnotherName:
    def test_a_read_with_no_origin_is_refused(self, open_engine):
        """A page's own GET carries neither Origin nor Sec-Fetch-Site on a
        plain http address, so the name is all there is to judge."""
        client, _ = _browser(REBOUND)
        resp = client.get("/api/system/config")
        assert resp.status_code == 403
        assert "not at rebound.example" in resp.json()["detail"]

    def test_a_write_whose_origin_matches_is_refused_and_nothing_changes(
        self, open_engine, access_mode,
    ):
        access_mode("approved")
        client, page = _browser(REBOUND)
        resp = client.patch("/api/system/config", json={"panels": {"access": "open"}}, headers=page)
        assert resp.status_code == 403
        assert get_system_config().get("panels", "access") == "approved"

    def test_the_refusal_asks_for_no_password(self, open_engine):
        """A 401 would put the browser's sign-in dialog up for a password the
        system does not have."""
        client, _ = _browser(REBOUND)
        resp = client.get("/api/system/config", headers={"accept": "text/html"})
        assert resp.status_code == 403
        assert "www-authenticate" not in resp.headers

    def test_the_programmer_is_told_where_to_open_it(self, open_engine):
        client, _ = _browser(REBOUND)
        body = client.get("/api/auth/required").json()
        assert body["state"] == "not_its_name"
        assert body["required"] is False
        assert body["message"] == (
            "This system has no password, so it opens only at its address, its computer "
            "name or a name under Settings > Access > Names for this system, not at "
            "rebound.example. Open it at one of those, or set a password there to open it "
            "at any name."
        )

    def test_a_panel_cannot_approve_itself_with_a_password_the_system_does_not_have(
        self, open_engine, access_mode,
    ):
        access_mode("approved")
        client, page = _browser(REBOUND)
        resp = client.post("/api/panel/access/claim", json={}, headers=page, auth=("admin", "guess"))
        assert resp.status_code == 409
        assert resp.json()["detail"].startswith("This system has not been set up yet.")


class TestARequestAtItsOwnName:
    @pytest.mark.parametrize("addressed", [SYSTEM_ADDRESS, "localhost:8080", f"{LISTED}:8080"])
    def test_is_signed_in(self, open_engine, host_names, addressed):
        host_names([LISTED])
        client, page = _browser(addressed)
        assert client.get("/api/system/config").status_code == 200
        assert client.get("/api/auth/required").json() == {"required": False, "state": "ok"}

    def test_through_the_cloud_tunnel(self, open_engine):
        """The tunnel proxies to localhost, the name its requests arrive at."""
        client = TestClient(peer_app("127.0.0.1", addressed="localhost:8080"))
        resp = client.get("/api/system/config", headers={"x-openavc-tunneled": "1"})
        assert resp.status_code == 200


class TestASocket:
    def test_a_browser_s_programmer_socket_at_another_name_is_refused(self, open_engine):
        client, page = _browser(REBOUND)
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws?client=programmer", headers=page):
                pass
        assert exc.value.code == 4001

    def test_a_browser_s_panel_socket_at_another_name_waits_for_approval(
        self, open_engine, access_mode,
    ):
        access_mode("approved")
        client, page = _browser(REBOUND)
        with client.websocket_connect("/ws?client=panel", headers=page) as sock:
            with pytest.raises(WebSocketDisconnect) as exc:
                sock.receive_json()
        assert exc.value.code == CLOSE_CODE_NOT_APPROVED

    def test_a_program_s_socket_is_signed_in_at_any_name(self, open_engine):
        """No browser opens a socket without Origin, so no site can send one."""
        client, _ = _browser(REBOUND)
        with client.websocket_connect("/ws?client=programmer") as sock:
            assert sock.receive_json()["type"] == "state.snapshot"

    def test_a_browser_s_socket_at_its_own_name_is_signed_in(self, open_engine):
        client, page = _browser(SYSTEM_ADDRESS)
        with client.websocket_connect("/ws?client=programmer", headers=page) as sock:
            assert sock.receive_json()["type"] == "state.snapshot"

    def test_a_name_taken_off_the_list_is_refused_from_then_on(self, open_engine, host_names):
        host_names([LISTED])
        client, page = _browser(f"{LISTED}:8080")
        with client.websocket_connect("/ws?client=programmer", headers=page) as sock:
            assert sock.receive_json()["type"] == "state.snapshot"
        host_names([])
        assert client.get("/api/system/config").status_code == 403
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect("/ws?client=programmer", headers=page):
                pass
        assert exc.value.code == 4001


class TestFirstRunSetup:
    """An unclaimed instance sets its admin password from the first browser
    to ask, so a site that rebinds its name to the system's address would set
    it, and with it reach everything a password reaches."""

    @pytest.fixture
    def unclaimed_engine(self, no_credential_engine, isolated_auth_config):
        """Shipped and unclaimed: no credential, and anonymous access refused."""
        isolated_auth_config.set("auth", "allow_anonymous", False)
        return no_credential_engine

    def test_at_another_name_is_refused_and_sets_nothing(self, unclaimed_engine):
        client, page = _browser(REBOUND)
        resp = client.post("/api/auth/setup", json={"password": "commission123"}, headers=page)
        assert resp.status_code == 403
        assert "not at rebound.example" in resp.json()["detail"]
        assert not auth_mod.is_claimed()

    def test_the_programmer_is_told_where_to_open_it(self, unclaimed_engine):
        client, _ = _browser(REBOUND)
        body = client.get("/api/auth/required").json()
        assert body["state"] == "not_its_name"
        assert body["message"] == (
            "This system's first-run setup opens only at its address or its computer name, "
            "not at rebound.example. Open it there to create the admin password."
        )

    def test_at_its_address_sets_the_password(self, unclaimed_engine):
        client, page = _browser(SYSTEM_ADDRESS)
        assert client.get("/api/auth/required").json()["state"] == "setup"
        resp = client.post("/api/auth/setup", json={"password": "commission123"}, headers=page)
        assert resp.status_code == 200, resp.text
        assert auth_mod.is_claimed()
