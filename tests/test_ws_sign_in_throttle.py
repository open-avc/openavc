"""A wrong password over a WebSocket counts the same as one over HTTP.

The rate-limit middleware meters HTTP only, and the WebSocket handshake checks
a password or an API key too. These run through the real endpoints, against a
stored password that is a real scrypt record, and count the password checks
themselves: what a guesser is refused is the check, and what it costs the box
is the derivation.
"""

from __future__ import annotations

import base64

import pytest
from starlette.websockets import WebSocketDisconnect

import openavc.api.auth as auth_mod
from openavc import config
from openavc.utils.password_hash import hash_password
from tests.panel_access_helpers import PASSWORD, lan_client, loopback_client

LIMIT = config.RATE_LIMIT_STRICT_PER_MINUTE
_RECORD = hash_password(PASSWORD)


@pytest.fixture
def checks(claimed_engine, monkeypatch):
    """A claimed instance whose password is stored as a digest, the limiter
    on, and every password check it runs counted."""
    monkeypatch.setattr(auth_mod, "_get_password", lambda: _RECORD)
    monkeypatch.setattr(config, "RATE_LIMIT_ENABLED", True)
    made: list[str] = []
    real = auth_mod.verify_password

    def counted(provided: str, stored: str) -> bool:
        made.append(provided)
        return real(provided, stored)

    monkeypatch.setattr(auth_mod, "verify_password", counted)
    return made


def _basic(password: str) -> dict[str, str]:
    token = base64.b64encode(f"admin:{password}".encode()).decode()
    return {"authorization": f"Basic {token}"}


def _refused(client, url: str = "/ws?client=programmer", **kwargs) -> int:
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(url, **kwargs):
            pass
    return exc.value.code


def _served(client, url: str = "/ws?client=programmer", **kwargs) -> bool:
    with client.websocket_connect(url, **kwargs) as sock:
        return sock.receive_json()["type"] == "state.snapshot"


def _miss_the_limit(client) -> None:
    for i in range(LIMIT):
        assert _refused(client, headers=_basic(f"wrong-{i}")) == 4001


def test_a_guesser_is_refused_the_check_once_the_limit_is_spent(checks):
    client = lan_client()
    _miss_the_limit(client)
    assert len(checks) == LIMIT

    # The right password now: refused, and never checked.
    assert _refused(client, headers=_basic(PASSWORD)) == 4001
    assert len(checks) == LIMIT


def test_misses_on_the_socket_close_the_api_too(checks):
    client = lan_client()
    _miss_the_limit(client)
    assert client.get("/api/project", auth=("admin", PASSWORD)).status_code == 429


def test_misses_on_the_api_close_the_socket_too(checks):
    client = lan_client()
    for i in range(LIMIT):
        assert client.get("/api/project", auth=("admin", f"wrong-{i}")).status_code == 401
    before = len(checks)
    assert _refused(client, headers=_basic(PASSWORD)) == 4001
    assert len(checks) == before


def test_one_handshake_carries_no_more_guesses_than_the_limit(checks):
    client = lan_client()
    offered = [f"auth.wrong-{i}" for i in range(LIMIT * 3)]
    assert _refused(client, subprotocols=offered) == 4001
    assert len(checks) == LIMIT
    assert client.get("/api/project", auth=("admin", PASSWORD)).status_code == 429


def test_every_socket_that_checks_a_password_shares_the_count(checks):
    client = lan_client()
    _miss_the_limit(client)
    # Both check the right password and let it in when nothing is spent.
    for url, refusal in (("/api/devices/bridge1/ir-learn", 4001), ("/simulator/ws", 4401)):
        assert _refused(client, url, headers=_basic(PASSWORD)) == refusal
    assert len(checks) == LIMIT


def test_a_full_house_turns_a_sign_in_away_before_checking_it(checks, monkeypatch):
    from openavc.api import ws as ws_mod

    monkeypatch.setattr(ws_mod, "MAX_WS_CONNECTIONS", 0)
    assert _refused(lan_client(), headers=_basic(PASSWORD)) == 1013
    assert checks == []


def test_panels_that_present_no_password_never_count(checks, access_mode):
    access_mode("open")
    client = lan_client()
    for _ in range(LIMIT * 2):
        assert _served(client, "/ws?client=panel")
    assert _served(client, headers=_basic(PASSWORD))


def test_a_signed_in_session_still_connects_from_a_throttled_address(checks):
    from openavc.api.session_tokens import store

    client = lan_client()
    _miss_the_limit(client)
    token, _ = store.issue(auth_mod.credential_fingerprint())
    assert _served(client, subprotocols=[f"auth.bearer.{token}"])
    assert len(checks) == LIMIT


def test_a_stale_session_token_never_counts(checks):
    """Every IDE left open across a server restart reconnects with a token
    the new process never issued. Not a guess, and nothing to derive."""
    client = lan_client()
    for _ in range(LIMIT * 2):
        assert _refused(client, subprotocols=["auth.bearer.from-before-the-restart"]) == 4001
    assert checks == []
    assert _served(client, headers=_basic(PASSWORD))


def test_an_api_key_client_pays_no_password_check(checks, monkeypatch):
    from openavc.utils.password_hash import hash_api_key

    key = "an-integration-key-of-some-length"
    record = hash_api_key(key)
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: record)
    encoded = base64.urlsafe_b64encode(key.encode()).decode().rstrip("=")
    assert _served(lan_client(), subprotocols=[f"auth.b64.{encoded}"])
    assert checks == []


def test_the_box_s_own_screen_is_never_throttled(checks):
    client = loopback_client()
    for i in range(LIMIT * 2):
        assert _refused(client, headers=_basic(f"wrong-{i}")) == 4001
    assert _served(client, headers=_basic(PASSWORD))


def test_nothing_is_throttled_with_the_limiter_off(checks, monkeypatch):
    monkeypatch.setattr(config, "RATE_LIMIT_ENABLED", False)
    client = lan_client()
    for i in range(LIMIT * 2):
        assert _refused(client, headers=_basic(f"wrong-{i}")) == 4001
    assert _served(client, headers=_basic(PASSWORD))
