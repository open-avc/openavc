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


def test_a_full_house_turns_a_sign_in_away_before_checking_it(checks, monkeypatch):
    from openavc.api import ws as ws_mod

    monkeypatch.setattr(ws_mod, "MAX_WS_CONNECTIONS", 0)
    assert _refused(lan_client(), headers=_basic(PASSWORD)) == 1013
    assert checks == []
