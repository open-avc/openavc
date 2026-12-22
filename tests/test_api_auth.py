"""Tests for the authentication module (openavc/api/auth.py)."""

import base64
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.security import HTTPBasicCredentials
from fastapi.testclient import TestClient

from openavc.api.auth import (
    check_ws_auth,
    get_ws_auth_subprotocol,
    require_programmer_auth,
)
import openavc.api.auth as auth_mod
from openavc.utils.password_hash import hash_api_key


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _HeaderDict(dict):
    """Dict subclass that also works as a Starlette-like headers object."""
    pass


def _make_request(headers: dict | None = None) -> MagicMock:
    """Build a mock Request with the given headers."""
    req = MagicMock()
    req.scope = {}
    req.headers = _HeaderDict(headers or {})
    return req


def _make_credentials(password: str) -> HTTPBasicCredentials:
    return HTTPBasicCredentials(username="admin", password=password)


def _make_app_with_protected_route() -> FastAPI:
    """Minimal FastAPI app with a route protected by require_programmer_auth."""
    app = FastAPI()

    @app.get("/protected")
    async def protected(auth=None):
        return {"ok": True}

    # Wire up the dependency properly via a middleware-like approach
    from fastapi import Depends

    @app.get("/guarded")
    async def guarded(_=Depends(require_programmer_auth)):
        return {"ok": True}

    return app


def _set_auth(monkeypatch, password: str = "", api_key: str = "", username: str = ""):
    """Patch the live auth getters to return the given values."""
    monkeypatch.setattr(auth_mod, "_get_username", lambda: username)
    monkeypatch.setattr(auth_mod, "_get_password", lambda: password)
    monkeypatch.setattr(auth_mod, "_get_api_key", lambda: api_key)


# ---------------------------------------------------------------------------
# 1. No auth configured -- everything is open
# ---------------------------------------------------------------------------

class TestNoAuthConfigured:
    """When neither password nor API key is set, access is unrestricted."""

    @pytest.mark.asyncio
    async def test_require_programmer_auth_passes(self, monkeypatch):
        _set_auth(monkeypatch)

        request = _make_request()
        # Should return without raising
        result = await require_programmer_auth(request, credentials=None)
        assert result is None

    def test_check_ws_auth_returns_true(self, monkeypatch):
        _set_auth(monkeypatch)

        assert check_ws_auth({}, {}) is True

    def test_check_ws_auth_ignores_garbage_headers(self, monkeypatch):
        _set_auth(monkeypatch)

        assert check_ws_auth(
            {"token": "anything"},
            {"x-api-key": "anything"},
        ) is True


# ---------------------------------------------------------------------------
# 2. Password auth (HTTP Basic)
# ---------------------------------------------------------------------------

class TestPasswordAuth:
    """HTTP Basic password authentication via require_programmer_auth."""

    @pytest.mark.asyncio
    async def test_valid_password_succeeds(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        request = _make_request()
        creds = _make_credentials("secret123")
        result = await require_programmer_auth(request, credentials=creds)
        assert result is None

    @pytest.mark.asyncio
    async def test_wrong_password_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        request = _make_request()
        creds = _make_credentials("wrong")
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=creds)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_no_credentials_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        request = _make_request()
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=None)
        assert exc_info.value.status_code == 401


# ---------------------------------------------------------------------------
# 3. API key auth
# ---------------------------------------------------------------------------

class TestApiKeyAuth:
    """X-API-Key header authentication via require_programmer_auth."""

    @pytest.mark.asyncio
    async def test_valid_api_key_succeeds(self, monkeypatch):
        _set_auth(monkeypatch, api_key="my-api-key")

        request = _make_request({"x-api-key": "my-api-key"})
        result = await require_programmer_auth(request, credentials=None)
        assert result is None

    @pytest.mark.asyncio
    async def test_wrong_api_key_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, api_key="my-api-key")

        request = _make_request({"x-api-key": "bad-key"})
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=None)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_no_api_key_header_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, api_key="my-api-key")

        request = _make_request()
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=None)
        assert exc_info.value.status_code == 401


class TestApiKeyAuthAgainstTheStoredDigest:
    """The key is stored as a digest, so every door has to verify rather than
    compare. The class above sets a plaintext, which is the shape the env
    override and a hand-provisioned file still have — these set what an
    ordinary instance actually holds."""

    @pytest.mark.asyncio
    async def test_the_key_behind_a_digest_still_opens_the_door(self, monkeypatch):
        _set_auth(monkeypatch, api_key=hash_api_key("my-api-key"))

        request = _make_request({"x-api-key": "my-api-key"})
        assert await require_programmer_auth(request, credentials=None) is None

    @pytest.mark.asyncio
    async def test_a_wrong_key_against_a_digest_is_still_401(self, monkeypatch):
        _set_auth(monkeypatch, api_key=hash_api_key("my-api-key"))

        request = _make_request({"x-api-key": "bad-key"})
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=None)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_presenting_the_stored_record_itself_opens_nothing(self, monkeypatch):
        """What an attacker who read `system.json` now holds. If this ever
        passes, the change bought nothing at all."""
        stored = hash_api_key("my-api-key")
        _set_auth(monkeypatch, api_key=stored)

        request = _make_request({"x-api-key": stored})
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=None)
        assert exc_info.value.status_code == 401

    def test_the_websocket_door_verifies_the_digest_too(self, monkeypatch):
        """The WS handshake is its own credential check — no rate limiter sees
        it, and it is a separate call site from the HTTP one."""
        _set_auth(monkeypatch, api_key=hash_api_key("ws-key"))

        assert check_ws_auth({}, {"x-api-key": "ws-key"}) is True
        assert check_ws_auth({}, {"x-api-key": "wrong"}) is False

    def test_the_websocket_subprotocol_verifies_the_digest_too(self, monkeypatch):
        _set_auth(monkeypatch, api_key=hash_api_key("ws-key"))

        assert check_ws_auth({}, {"sec-websocket-protocol": "auth.ws-key"}) is True
        assert check_ws_auth({}, {"sec-websocket-protocol": "auth.wrong"}) is False


# ---------------------------------------------------------------------------
# 4. API key takes priority over bad password
# ---------------------------------------------------------------------------

class TestApiKeyPriority:
    """When both auth methods are configured, API key is checked first."""

    @pytest.mark.asyncio
    async def test_valid_api_key_with_bad_password(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123", api_key="my-api-key")

        request = _make_request({"x-api-key": "my-api-key"})
        bad_creds = _make_credentials("wrong-password")
        # API key is valid, so auth passes despite bad password
        result = await require_programmer_auth(request, credentials=bad_creds)
        assert result is None

    @pytest.mark.asyncio
    async def test_bad_api_key_falls_through_to_valid_password(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123", api_key="my-api-key")

        request = _make_request({"x-api-key": "wrong-key"})
        good_creds = _make_credentials("secret123")
        # API key fails, but password succeeds
        result = await require_programmer_auth(request, credentials=good_creds)
        assert result is None

    @pytest.mark.asyncio
    async def test_both_wrong_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123", api_key="my-api-key")

        request = _make_request({"x-api-key": "wrong-key"})
        bad_creds = _make_credentials("wrong-password")
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=bad_creds)
        assert exc_info.value.status_code == 401


# ---------------------------------------------------------------------------
# 5. WebSocket auth -- valid credentials
# ---------------------------------------------------------------------------

class TestWsAuthValid:
    """WebSocket auth via X-API-Key, auth.TOKEN subprotocol, and ?token= param."""

    def test_api_key_header(self, monkeypatch):
        _set_auth(monkeypatch, api_key="ws-key")

        assert check_ws_auth({}, {"x-api-key": "ws-key"}) is True

    def test_auth_subprotocol_with_password(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "auth.secret123"}
        assert check_ws_auth({}, headers) is True

    def test_auth_subprotocol_with_api_key(self, monkeypatch):
        _set_auth(monkeypatch, api_key="ws-key")

        headers = {"sec-websocket-protocol": "auth.ws-key"}
        assert check_ws_auth({}, headers) is True

    def test_token_query_param_not_accepted(self, monkeypatch):
        """Token-in-URL was removed — must not authenticate."""
        _set_auth(monkeypatch, password="secret123")

        assert check_ws_auth({"token": "secret123"}, {}) is False


# ---------------------------------------------------------------------------
# 6. WebSocket auth -- wrong credentials return False
# ---------------------------------------------------------------------------

class TestWsAuthInvalid:
    """Wrong WebSocket credentials must return False."""

    def test_wrong_api_key_header(self, monkeypatch):
        _set_auth(monkeypatch, api_key="ws-key")

        assert check_ws_auth({}, {"x-api-key": "wrong"}) is False

    def test_wrong_subprotocol_token(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "auth.wrong"}
        assert check_ws_auth({}, headers) is False

    def test_wrong_query_token(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        assert check_ws_auth({"token": "wrong"}, {}) is False

    def test_empty_subprotocol_token(self, monkeypatch):
        """auth. prefix with no token should not match."""
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "auth."}
        assert check_ws_auth({}, headers) is False

    def test_no_credentials_at_all(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        assert check_ws_auth({}, {}) is False

    def test_empty_token_query_param(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        assert check_ws_auth({"token": ""}, {}) is False


# ---------------------------------------------------------------------------
# 7. get_ws_auth_subprotocol -- extraction
# ---------------------------------------------------------------------------

class TestGetWsAuthSubprotocol:
    """Extracts the auth.TOKEN subprotocol from headers."""

    def test_extracts_auth_subprotocol(self):
        headers = {"sec-websocket-protocol": "auth.mytoken123"}
        assert get_ws_auth_subprotocol(headers) == "auth.mytoken123"

    def test_returns_none_when_no_auth_subprotocol(self):
        headers = {"sec-websocket-protocol": "graphql-ws"}
        assert get_ws_auth_subprotocol(headers) is None

    def test_returns_none_when_no_header(self):
        assert get_ws_auth_subprotocol({}) is None

    def test_returns_none_for_empty_header(self):
        headers = {"sec-websocket-protocol": ""}
        assert get_ws_auth_subprotocol(headers) is None


# ---------------------------------------------------------------------------
# 8. Multiple subprotocols in header (comma-separated)
# ---------------------------------------------------------------------------

class TestMultipleSubprotocols:
    """Comma-separated subprotocol headers with auth.TOKEN mixed in."""

    def test_auth_subprotocol_among_others(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "graphql-ws, auth.secret123, chat"}
        assert check_ws_auth({}, headers) is True

    def test_auth_subprotocol_first_in_list(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "auth.secret123, graphql-ws"}
        assert check_ws_auth({}, headers) is True

    def test_auth_subprotocol_last_in_list(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "graphql-ws, auth.secret123"}
        assert check_ws_auth({}, headers) is True

    def test_wrong_auth_among_multiple(self, monkeypatch):
        _set_auth(monkeypatch, password="secret123")

        headers = {"sec-websocket-protocol": "graphql-ws, auth.wrong, chat"}
        assert check_ws_auth({}, headers) is False

    def test_get_subprotocol_extracts_from_multiple(self):
        headers = {"sec-websocket-protocol": "graphql-ws, auth.mytoken, chat"}
        assert get_ws_auth_subprotocol(headers) == "auth.mytoken"

    def test_get_subprotocol_returns_first_match(self):
        """If multiple auth. subprotocols exist, return the first one verbatim."""
        headers = {"sec-websocket-protocol": "auth.first, auth.second"}
        assert get_ws_auth_subprotocol(headers) == "auth.first"

    def test_get_subprotocol_none_when_no_auth_in_list(self):
        headers = {"sec-websocket-protocol": "graphql-ws, chat, v2"}
        assert get_ws_auth_subprotocol(headers) is None


# ---------------------------------------------------------------------------
# Integration: TestClient with Depends()
# ---------------------------------------------------------------------------

class TestFastAPIIntegration:
    """Verify require_programmer_auth works as a real FastAPI dependency."""

    def test_open_access_no_auth_configured(self, monkeypatch):
        _set_auth(monkeypatch)

        app = _make_app_with_protected_route()
        client = TestClient(app)
        resp = client.get("/guarded")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}

    def test_valid_basic_auth(self, monkeypatch):
        _set_auth(monkeypatch, password="letmein")

        app = _make_app_with_protected_route()
        client = TestClient(app)
        resp = client.get("/guarded", auth=("admin", "letmein"))
        assert resp.status_code == 200

    def test_bad_basic_auth_returns_401(self, monkeypatch):
        _set_auth(monkeypatch, password="letmein")

        app = _make_app_with_protected_route()
        client = TestClient(app)
        resp = client.get("/guarded", auth=("admin", "wrong"))
        assert resp.status_code == 401

    def test_valid_api_key_header(self, monkeypatch):
        _set_auth(monkeypatch, api_key="test-key-123")

        app = _make_app_with_protected_route()
        client = TestClient(app)
        resp = client.get("/guarded", headers={"x-api-key": "test-key-123"})
        assert resp.status_code == 200

    def test_no_credentials_returns_401(self, monkeypatch):
        _set_auth(monkeypatch, password="letmein")

        app = _make_app_with_protected_route()
        client = TestClient(app)
        resp = client.get("/guarded")
        assert resp.status_code == 401

    def test_401_challenges_a_navigation_and_only_a_navigation(self, monkeypatch):
        """The challenge is for the address bar, not for every 401.

        Attaching it unconditionally is what pops Chrome's own sign-in dialog
        over the app, so a request that is not a browser navigation gets a
        plain 401 and the application handles it. See `_challenge_headers`.
        """
        _set_auth(monkeypatch, password="letmein")

        app = _make_app_with_protected_route()
        client = TestClient(app)

        nav = client.get("/guarded", headers={"Accept": "text/html,*/*;q=0.8"})
        assert nav.status_code == 401
        assert nav.headers.get("www-authenticate") == "Basic"

        api = client.get("/guarded", headers={"Accept": "*/*"})
        assert api.status_code == 401
        assert "www-authenticate" not in api.headers


# ---------------------------------------------------------------------------
# 9. Username + password combined check
# ---------------------------------------------------------------------------

class TestUsernameAndPassword:
    """When a username is configured, both username and password must match."""

    @pytest.mark.asyncio
    async def test_correct_user_and_pass_succeeds(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        request = _make_request()
        creds = HTTPBasicCredentials(username="aaron", password="secret")
        result = await require_programmer_auth(request, credentials=creds)
        assert result is None

    @pytest.mark.asyncio
    async def test_wrong_username_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        request = _make_request()
        creds = HTTPBasicCredentials(username="someone-else", password="secret")
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=creds)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_wrong_password_with_correct_username_raises_401(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        request = _make_request()
        creds = HTTPBasicCredentials(username="aaron", password="wrong")
        with pytest.raises(HTTPException) as exc_info:
            await require_programmer_auth(request, credentials=creds)
        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_empty_username_config_accepts_any_username(self, monkeypatch):
        """Legacy mode: password set, no username — any username works."""
        _set_auth(monkeypatch, username="", password="secret")

        request = _make_request()
        creds = HTTPBasicCredentials(username="anything", password="secret")
        result = await require_programmer_auth(request, credentials=creds)
        assert result is None

    def test_integration_user_and_pass(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        app = _make_app_with_protected_route()
        client = TestClient(app)

        ok = client.get("/guarded", auth=("aaron", "secret"))
        assert ok.status_code == 200

        wrong_user = client.get("/guarded", auth=("nope", "secret"))
        assert wrong_user.status_code == 401

        wrong_pass = client.get("/guarded", auth=("aaron", "nope"))
        assert wrong_pass.status_code == 401


# ---------------------------------------------------------------------------
# 10. WebSocket Authorization: Basic header (browser-cached HTTP Basic creds)
# ---------------------------------------------------------------------------

class TestWsAuthBasicHeader:
    """Browsers send Authorization: Basic on WS handshake when creds are cached."""

    def test_basic_header_with_correct_user_and_pass(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        encoded = base64.b64encode(b"aaron:secret").decode("ascii")
        headers = {"authorization": f"Basic {encoded}"}
        assert check_ws_auth({}, headers) is True

    def test_basic_header_with_wrong_password(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        encoded = base64.b64encode(b"aaron:wrong").decode("ascii")
        headers = {"authorization": f"Basic {encoded}"}
        assert check_ws_auth({}, headers) is False

    def test_basic_header_with_wrong_username(self, monkeypatch):
        _set_auth(monkeypatch, username="aaron", password="secret")

        encoded = base64.b64encode(b"someone:secret").decode("ascii")
        headers = {"authorization": f"Basic {encoded}"}
        assert check_ws_auth({}, headers) is False

    def test_basic_header_with_password_only_legacy(self, monkeypatch):
        """No username configured: any username in the header is accepted."""
        _set_auth(monkeypatch, password="secret")

        encoded = base64.b64encode(b"anything:secret").decode("ascii")
        headers = {"authorization": f"Basic {encoded}"}
        assert check_ws_auth({}, headers) is True

    def test_malformed_basic_header_falls_through(self, monkeypatch):
        _set_auth(monkeypatch, password="secret")

        # Garbage base64 — should not authenticate, must not raise
        headers = {"authorization": "Basic !!!notbase64!!!"}
        assert check_ws_auth({}, headers) is False

    def test_non_basic_authorization_header_ignored(self, monkeypatch):
        _set_auth(monkeypatch, password="secret")

        headers = {"authorization": "Bearer some-token"}
        assert check_ws_auth({}, headers) is False

    def test_basic_header_without_colon_ignored(self, monkeypatch):
        _set_auth(monkeypatch, password="secret")

        encoded = base64.b64encode(b"justastring").decode("ascii")
        headers = {"authorization": f"Basic {encoded}"}
        assert check_ws_auth({}, headers) is False


# ---------------------------------------------------------------------------
# Basic challenge suppression for browser subresource requests
# ---------------------------------------------------------------------------

class TestChallengeSuppression:
    """A 401 must not carry WWW-Authenticate: Basic for fetch/XHR requests.

    Chrome answers a Basic challenge on a fetch with its NATIVE sign-in
    dialog over the issuing page. The UI Builder's panel iframe hit this on
    claimed instances via its credential-less fallback fetch of /api/project
    (v0.24.0 regression). Browsers mark request context in Sec-Fetch-Dest:
    only a real top-level navigation ("document") or a non-browser client
    (no header) should be challenged.
    """

    def _client(self, monkeypatch) -> TestClient:
        _set_auth(monkeypatch, password="hunter22")
        return TestClient(_make_app_with_protected_route(), raise_server_exceptions=False)

    def test_fetch_request_gets_401_without_challenge(self, monkeypatch):
        client = self._client(monkeypatch)
        r = client.get("/guarded", headers={"Sec-Fetch-Dest": "empty"})
        assert r.status_code == 401
        assert "www-authenticate" not in r.headers

    def test_iframe_subresource_gets_401_without_challenge(self, monkeypatch):
        client = self._client(monkeypatch)
        r = client.get("/guarded", headers={"Sec-Fetch-Dest": "iframe"})
        assert r.status_code == 401
        assert "www-authenticate" not in r.headers

    def test_top_level_navigation_still_challenged(self, monkeypatch):
        client = self._client(monkeypatch)
        r = client.get("/guarded", headers={"Sec-Fetch-Dest": "document"})
        assert r.status_code == 401
        assert r.headers.get("www-authenticate") == "Basic"

    def test_plain_http_browser_fetch_is_not_challenged(self, monkeypatch):
        """The case 0.24.1 got backwards, and the reason the dialog survived it.

        `Sec-Fetch-*` only reaches a potentially-trustworthy origin, so a
        browser on `http://<ip>:8080` — the Pi, the mini PC, Docker, anything
        reached from another machine — sends NONE of it. The old rule read
        that absence as "not a browser" and challenged, which is exactly the
        popup over the UI Builder that the fix was supposed to remove.

        A fetch is identifiable without a secure context: it asks for `*/*`,
        never `text/html`.
        """
        client = self._client(monkeypatch)
        r = client.get("/guarded", headers={"Accept": "*/*"})
        assert r.status_code == 401
        assert "www-authenticate" not in r.headers

    def test_plain_http_browser_navigation_is_challenged(self, monkeypatch):
        """Same box, address bar instead of a fetch: still no `Sec-Fetch-*`,
        but it asks for HTML, and here the dialog is the only way in."""
        client = self._client(monkeypatch)
        r = client.get(
            "/guarded",
            headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
        )
        assert r.status_code == 401
        assert r.headers.get("www-authenticate") == "Basic"

    def test_bare_client_is_not_challenged(self, monkeypatch):
        """curl and scripts send no Accept preference and cannot use a dialog
        anyway — they pass `-u`. Silence is the safe default for anything we
        cannot positively identify as a navigation."""
        client = self._client(monkeypatch)
        r = client.get("/guarded")
        assert r.status_code == 401
        assert "www-authenticate" not in r.headers

    def test_authorized_fetch_unaffected(self, monkeypatch):
        client = self._client(monkeypatch)
        cred = base64.b64encode(b"admin:hunter22").decode()
        r = client.get(
            "/guarded",
            headers={"Sec-Fetch-Dest": "empty", "Authorization": f"Basic {cred}"},
        )
        assert r.status_code == 200


# ---------------------------------------------------------------------------
# One decoder for every door: a non-ASCII password over HTTP Basic
# ---------------------------------------------------------------------------

class TestNonAsciiBasicPassword:
    """The same Authorization header must mean the same thing at every door.

    FastAPI's own `HTTPBasic` decodes the header as ASCII and, on failure,
    RAISES 401 rather than returning no credentials -- even with
    `auto_error=False`. The server's `_decode_basic_header` decodes UTF-8, and
    it was reachable only from the WebSocket check and the SPA's JSON sign-in.
    So a password with a plain European accent signed in through the browser
    and authenticated the WebSocket, while every curl and integration using
    Basic got a bare 401 with no hint that the password was the problem --
    against a docstring in this module promising Basic stays first-class.

    Measured on a real server before the fix (`pässwörd-ü`): REST 401,
    WebSocket accepted, SPA sign-in 200.
    """

    PASSWORD = "pässwörd-ü"

    def _basic_header(self, user: str, password: str) -> dict:
        raw = f"{user}:{password}".encode("utf-8")
        return {"Authorization": "Basic " + base64.b64encode(raw).decode("ascii")}

    def test_a_rest_route_accepts_it(self, monkeypatch):
        _set_auth(monkeypatch, password=self.PASSWORD)
        client = TestClient(_make_app_with_protected_route())

        r = client.get("/guarded", headers=self._basic_header("", self.PASSWORD))
        assert r.status_code == 200

    def test_the_websocket_check_agrees_with_the_rest_route(self, monkeypatch):
        """The two used to disagree, which is the whole finding."""
        _set_auth(monkeypatch, password=self.PASSWORD)
        headers = self._basic_header("", self.PASSWORD)

        client = TestClient(_make_app_with_protected_route())
        rest = client.get("/guarded", headers=headers).status_code == 200
        ws = check_ws_auth({}, {"authorization": headers["Authorization"]})

        assert rest is True
        assert ws is True

    def test_a_non_ascii_username_works_too(self, monkeypatch):
        _set_auth(monkeypatch, username="björn", password=self.PASSWORD)
        client = TestClient(_make_app_with_protected_route())

        r = client.get("/guarded", headers=self._basic_header("björn", self.PASSWORD))
        assert r.status_code == 200

    def test_the_wrong_non_ascii_password_is_still_refused(self, monkeypatch):
        """Guards the guard: a build that accepted anything would pass the rest."""
        _set_auth(monkeypatch, password=self.PASSWORD)
        client = TestClient(_make_app_with_protected_route())

        r = client.get("/guarded", headers=self._basic_header("", "wröng-ü"))
        assert r.status_code == 401

    def test_an_undecodable_basic_header_falls_through_to_the_api_key(self, monkeypatch):
        """A bad Basic header must not cost the request its OTHER credential.

        FastAPI's HTTPBasic raised on a decode failure, so it answered 401
        before `programmer_auth_satisfied` ran and never looked at X-API-Key.
        A browser attaches cached Basic credentials to every request to an
        origin, so one bad password broke a working integration on the same box.
        Measured on a real server: key alone 200, key plus a non-ASCII Basic
        header 401.
        """
        _set_auth(monkeypatch, password="secret", api_key="a-key-with-entropy")
        client = TestClient(_make_app_with_protected_route())

        headers = {
            "Authorization": "Basic " + base64.b64encode(b"\xff\xfe undecodable").decode("ascii"),
            "X-API-Key": "a-key-with-entropy",
        }
        assert client.get("/guarded", headers=headers).status_code == 200

    def test_a_bad_basic_header_gets_this_servers_401_not_fastapis(self, monkeypatch):
        """The refusal has to come from our own handler, because that is the one
        that decides whether to send `WWW-Authenticate` -- and sending it on a
        browser fetch pops Chrome's native sign-in dialog over the app, which is
        the v0.24.1 regression. FastAPI's raise carried the challenge
        unconditionally; measured on a real server, a non-ASCII password put
        `www-authenticate: Basic` on a 401 that an ASCII one did not.
        """
        _set_auth(monkeypatch, password="secret")
        client = TestClient(
            _make_app_with_protected_route(), raise_server_exceptions=False
        )

        r = client.get(
            "/guarded",
            headers={
                "Authorization": "Basic " + base64.b64encode(
                    "böb:wrong".encode("utf-8")
                ).decode("ascii"),
                "Sec-Fetch-Dest": "empty",
            },
        )
        assert r.status_code == 401
        assert r.json()["detail"] == "Authentication required"
        assert "www-authenticate" not in {k.lower() for k in r.headers}
