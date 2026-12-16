"""The log file records sign-ins, failed sign-ins and administrator changes.

Driven through the real app: the Programmer's sign-in, the REST API with a
password or the API key, a WebSocket handshake, first-run setup and the
Settings save. Each line is read from the log the way an IT reviewer reads it:
its leading words, the address, and never a typed password or key.
"""

from __future__ import annotations

import base64
import logging
from unittest.mock import MagicMock

import pytest
from starlette.requests import Request
from starlette.websockets import WebSocket

from openavc.api import security_log

from tests.helpers import SYSTEM_URL

LOGGER = "openavc.api.security_log"
PASSWORD = "commission123"
API_KEY = "integration-key-0001"


@pytest.fixture(autouse=True)
def _fresh_record(isolated_auth_config):
    security_log.forget()
    yield
    security_log.forget()


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from openavc.api import rest, ws
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.main import app
    from openavc.system_config import get_system_config, reset_system_config

    engine = MagicMock()
    state = StateStore()
    state.set_event_bus(EventBus())
    engine.state = state
    engine.get_status.return_value = {"version": "test"}
    rest.set_engine(engine)
    ws.set_engine(engine)
    reset_system_config()
    cfg = get_system_config()
    cfg._data_dir = tmp_path
    cfg._file_path = tmp_path / "system.json"
    cfg.load()
    yield TestClient(app, base_url=SYSTEM_URL)
    rest.set_engine(None)
    ws.set_engine(None)
    reset_system_config()


def _claim(password: str = PASSWORD, api_key: str = "") -> None:
    from openavc.api import auth

    auth.store_admin_password(password)
    auth.store_api_key(api_key)


def _basic(password: str, user: str = "admin") -> dict[str, str]:
    raw = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {raw}"}


def _lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == LOGGER]


@pytest.fixture
def lines(caplog):
    caplog.set_level(logging.INFO, logger=LOGGER)
    return lambda: _lines(caplog)


@pytest.fixture
def clock(monkeypatch):
    """The log's clock, moved only by the test. A real clock can read the same
    value twice (Windows' ticks are about 15 ms), and a reading plus a window
    then lands a hair either side of the window's end."""
    now = [5000.0]
    monkeypatch.setattr(security_log, "_now", lambda: now[0])

    def advance(seconds: float) -> None:
        now[0] += seconds

    return advance


class TestTheProgrammer:
    def test_a_sign_in_is_written_each_time(self, client, lines):
        _claim()
        for _ in range(2):
            assert client.post("/api/auth/session", headers=_basic(PASSWORD)).status_code == 200
        assert lines() == ["Signed in to the Programmer from testclient"] * 2

    def test_a_wrong_password_is_a_failed_sign_in(self, client, lines):
        _claim()
        assert client.post("/api/auth/session", headers=_basic("guess1234")).status_code == 401
        assert lines() == [
            "Sign-in failed at the Programmer from testclient: wrong username or password"
        ]
        assert "guess1234" not in "\n".join(lines())

    def test_no_credential_is_not_a_failed_sign_in(self, client, lines):
        _claim()
        assert client.post("/api/auth/session").status_code == 401
        assert lines() == []

    def test_first_run_setup_says_the_password_was_set(self, client, lines):
        _claim(password="")
        from openavc.api import auth

        auth._deployment_is_dev.cache_clear()
        resp = client.post("/api/auth/setup", json={"password": PASSWORD})
        assert resp.status_code == 200, resp.text
        assert lines() == ["Programmer password set at first-run setup from testclient"]


class TestTheRestApi:
    def test_the_api_key_is_written_when_an_address_starts_using_it(
        self, client, lines, clock
    ):
        _claim(api_key=API_KEY)
        for _ in range(3):
            assert client.get("/api/system/config", headers={"X-API-Key": API_KEY}).status_code == 200
        assert lines() == [
            "Signed in to the REST API with the API key from testclient (GET /api/system/config)"
        ]
        clock(security_log.QUIET_SECONDS - 1)
        client.get("/api/system/config", headers={"X-API-Key": API_KEY})
        assert len(lines()) == 1, "a use inside the quiet period is not a new start"
        clock(security_log.QUIET_SECONDS)
        client.get("/api/system/config", headers={"X-API-Key": API_KEY})
        assert len(lines()) == 2, "the quiet period runs from the last use"

    def test_a_password_sign_in_names_the_credential(self, client, lines):
        _claim()
        assert client.get("/api/system/config", headers=_basic(PASSWORD)).status_code == 200
        assert lines() == [
            "Signed in to the REST API with the password from testclient (GET /api/system/config)"
        ]

    def test_the_programmers_own_session_writes_nothing_more(self, client, lines):
        _claim()
        token = client.post("/api/auth/session", headers=_basic(PASSWORD)).json()["token"]
        client.get("/api/system/config", headers={"Authorization": f"Bearer {token}"})
        assert lines() == ["Signed in to the Programmer from testclient"]

    def test_an_expired_session_is_not_a_failed_sign_in(self, client, lines):
        _claim()
        resp = client.get("/api/system/config", headers={"Authorization": "Bearer stale"})
        assert resp.status_code == 401
        assert lines() == []

    def test_a_wrong_key_is_a_failed_sign_in(self, client, lines):
        _claim(api_key=API_KEY)
        resp = client.get("/api/system/config", headers={"X-API-Key": "wrong-key-9999"})
        assert resp.status_code == 401
        assert lines() == [
            "Sign-in failed at the REST API from testclient (GET /api/system/config): wrong API key"
        ]
        assert "wrong-key-9999" not in "\n".join(lines())

    def test_a_wrong_password_on_an_open_page_is_a_failed_sign_in(self, client, lines):
        """`/api/status` answers anyone, and checks a credential when one comes."""
        _claim()
        assert client.get("/api/status", headers=_basic("guess1234")).status_code == 200
        assert lines() == [
            "Sign-in failed at the REST API from testclient (GET /api/status): "
            "wrong username or password"
        ]

    def test_repeated_failures_are_counted_into_one_line(self, client, lines, clock):
        _claim(api_key=API_KEY)
        for _ in range(4):
            client.get("/api/system/config", headers={"X-API-Key": "wrong-key-9999"})
        assert len(lines()) == 1
        clock(security_log.FAILURE_WINDOW_SECONDS)
        client.get("/api/system/config", headers={"X-API-Key": "wrong-key-9999"})
        assert lines()[1:] == [
            "Sign-in failed 3 more times at the REST API from testclient since the "
            "line before: wrong API key",
            "Sign-in failed at the REST API from testclient (GET /api/system/config): "
            "wrong API key",
        ]

    def test_the_window_end_writes_the_count(self, lines):
        key = (security_log.REST_API, "from 10.0.0.9", security_log.API_KEY)
        conn = _request("10.0.0.9")
        security_log.sign_in_failed(conn, security_log.REST_API, [security_log.API_KEY])
        security_log.sign_in_failed(_request("10.0.0.9"), security_log.REST_API, [security_log.API_KEY])
        security_log.flush_failures(key)
        assert lines()[-1] == (
            "Sign-in failed 1 more time at the REST API from 10.0.0.9 since the "
            "line before: wrong API key"
        )

    def test_one_request_checked_twice_is_one_failure(self, lines):
        conn = _request("10.0.0.9")
        for _ in range(2):
            security_log.sign_in_failed(conn, security_log.REST_API, [security_log.PASSWORD])
        security_log.flush_failures((security_log.REST_API, "from 10.0.0.9", security_log.PASSWORD))
        assert len(lines()) == 1


def _request(host: str, path: str = "/api/devices", headers: dict | None = None) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request({
        "type": "http", "method": "GET", "path": path, "headers": raw,
        "client": (host, 50000), "query_string": b"",
    })


class TestWhereALineSaysItCameFrom:
    def test_the_cloud_tunnel_is_named_not_loopback(self, lines):
        conn = _request("127.0.0.1", headers={"x-openavc-tunneled": "1"})
        security_log.signed_in(conn, security_log.REST_API, security_log.PASSWORD)
        assert lines() == [
            "Signed in to the REST API with the password through OpenAVC Cloud "
            "remote access (GET /api/devices)"
        ]

    def test_a_path_cannot_start_a_line_of_its_own(self, lines):
        conn = _request("10.0.0.9", path="/api/x\n[2026-01-01] [INFO ] forged")
        security_log.sign_in_failed(conn, security_log.REST_API, [security_log.API_KEY])
        (line,) = lines()
        assert "\n" not in line


class TestALineNamesTheCredentialInItsOwnWords:
    """A caller hands in which kind of credential it checked. A value that is
    not one of the kinds is written as a credential, never as itself, so a
    mistake in a caller cannot put a typed value in the log."""

    NOT_A_KIND = "typed-secret-4242"

    def test_a_sign_in(self, lines):
        security_log.signed_in(_request("10.0.0.9"), security_log.REST_API, self.NOT_A_KIND)
        assert lines() == [
            "Signed in to the REST API with a credential from 10.0.0.9 (GET /api/devices)"
        ]

    def test_a_failed_sign_in(self, lines):
        security_log.sign_in_failed(_request("10.0.0.9"), security_log.REST_API, [self.NOT_A_KIND])
        assert lines() == [
            "Sign-in failed at the REST API from 10.0.0.9 (GET /api/devices): wrong credential"
        ]

    def test_the_line_that_counts_repeats(self, lines):
        for _ in range(2):
            security_log.sign_in_failed(
                _request("10.0.0.9"), security_log.REST_API, [self.NOT_A_KIND]
            )
        security_log.flush_failures((security_log.REST_API, "from 10.0.0.9", self.NOT_A_KIND))
        assert lines()[-1] == (
            "Sign-in failed 1 more time at the REST API from 10.0.0.9 since the "
            "line before: wrong credential"
        )


class TestTheWebSocket:
    def _socket(self, protocols: str) -> WebSocket:
        scope = {
            "type": "websocket", "path": "/ws", "query_string": b"",
            "headers": [(b"sec-websocket-protocol", protocols.encode())],
            "client": ("10.0.0.9", 50000),
        }
        return WebSocket(scope, receive=None, send=None)

    def test_a_key_in_the_handshake_is_a_sign_in(self, lines):
        from openavc.api.auth import authenticate_websocket

        _claim(api_key=API_KEY)
        assert authenticate_websocket(self._socket(f"auth.{API_KEY}"))
        assert lines() == [
            "Signed in to a WebSocket with the API key from 10.0.0.9 (/ws)"
        ]

    def test_a_wrong_value_in_the_handshake_is_a_failed_sign_in(self, lines):
        from openavc.api.auth import authenticate_websocket

        _claim(api_key=API_KEY)
        assert not authenticate_websocket(self._socket("auth.nope-nope-nope"))
        assert lines() == [
            "Sign-in failed at a WebSocket from 10.0.0.9 (/ws): wrong password or API key"
        ]

    def test_a_panel_with_no_credential_writes_nothing(self, lines):
        from openavc.api.auth import authenticate_websocket

        _claim(api_key=API_KEY)
        assert not authenticate_websocket(self._socket(""))
        assert lines() == []


class TestTheSettingsSave:
    def _save(self, client, body: dict) -> None:
        token = client.post("/api/auth/session", headers=_basic(PASSWORD)).json()["token"]
        resp = client.patch(
            "/api/system/config", json=body, headers={"Authorization": f"Bearer {token}"}
        )
        assert resp.status_code == 200, resp.text

    def _changes(self, lines) -> list[str]:
        return [line for line in lines() if not line.startswith("Signed in")]

    def test_a_password_change_says_changed_and_never_the_password(self, client, lines):
        _claim()
        self._save(client, {"auth": {"programmer_password": "newpassword99"}})
        assert self._changes(lines) == ["Programmer password changed from testclient"]

    def test_an_api_key_set_and_removed(self, client, lines):
        _claim()
        self._save(client, {"auth": {"api_key": API_KEY}})
        self._save(client, {"auth": {"api_key": ""}})
        assert self._changes(lines) == [
            "API key set from testclient",
            "API key removed from testclient",
        ]
        assert API_KEY not in "\n".join(lines())

    def test_panel_access_is_written_in_the_settings_words(self, client, lines):
        _claim()
        self._save(client, {"panels": {"access": "open"}})
        self._save(client, {"panels": {"access": "approved"}})
        assert self._changes(lines) == [
            "Panel access set to Anyone on the network from testclient",
            "Panel access set to Approved panels only from testclient",
        ]

    def test_other_settings_are_named_without_their_values(self, client, lines):
        _claim()
        self._save(client, {"logging": {"max_files": 9, "level": "warning"}})
        assert self._changes(lines) == [
            "Settings saved from testclient, changing logging.level, logging.max_files"
        ]

    def test_a_save_that_changes_nothing_writes_nothing(self, client, lines):
        from openavc.system_config import get_system_config

        _claim()
        level = get_system_config().get("logging", "level")
        self._save(client, {"logging": {"level": level}})
        assert self._changes(lines) == []

    def test_the_whole_config_sent_back_as_read_writes_nothing(self, client, lines):
        """An API client may read the settings and send them all back."""
        _claim()
        token = client.post("/api/auth/session", headers=_basic(PASSWORD)).json()["token"]
        bearer = {"Authorization": f"Bearer {token}"}
        body = client.get("/api/system/config", headers=bearer).json()
        resp = client.patch("/api/system/config", json=body, headers=bearer)
        assert resp.status_code == 200, resp.text
        assert self._changes(lines) == []


def test_a_line_reaches_the_log_file_with_the_console_at_warning(tmp_path, monkeypatch):
    """The file keeps Info whatever the console's level is."""
    from openavc.utils import logger as lg

    monkeypatch.setattr("openavc.system_config.get_log_dir", lambda: tmp_path)
    handler = lg._build_file_handler(logging.Formatter("%(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        lg.set_log_level("warning")
        security_log.signed_in(
            _request("10.0.0.9"), security_log.REST_API, security_log.API_KEY
        )
    finally:
        root.removeHandler(handler)
        handler.close()
        lg.set_log_level("info")
    text = (tmp_path / "openavc.log").read_text(encoding="utf-8")
    assert "Signed in to the REST API with the API key from 10.0.0.9" in text


class TestAWrongPasswordOnAnOpenPageSpendsTheGuessBudget:
    """A page anyone may read still checks a password or key sent with it, so
    a wrong one is a guess like any other and counts toward the limit that
    stops repeated guessing, though the page answers 200."""

    def test_guessing_through_the_status_page_is_stopped_at_the_strict_rate(self, client):
        from openavc import config

        _claim()
        for _ in range(config.RATE_LIMIT_STRICT_PER_MINUTE):
            assert client.get("/api/status", headers=_basic("guess1234")).status_code == 200
        assert client.get("/api/status", headers=_basic("guess1234")).status_code == 429

    def test_a_refused_request_is_counted_once(self, client):
        from openavc.middleware.rate_limit import _ip_buckets

        _claim(api_key=API_KEY)
        headers = {"X-API-Key": "wrong-key-9999", **_basic("guess1234")}
        assert client.get("/api/system/config", headers=headers).status_code == 401
        assert len(_ip_buckets["testclient"].auth_fail._timestamps) == 1
