"""Tests for the AI proxy — routes AI requests to cloud via HMAC auth."""

import json
from contextlib import contextmanager, nullcontext
from unittest.mock import patch, AsyncMock, MagicMock

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient, ASGITransport

import openavc.config as runtime
from openavc.api.ai_proxy import (
    router,
    set_engine,
    _sign_request,
    _check_cloud_ready,
    _error_json,
    _error_message,
)

from tests.helpers import SYSTEM_URL


# --- Fixtures ---


@pytest.fixture
def app():
    """FastAPI app with AI proxy router mounted."""
    app = FastAPI()
    app.include_router(router)
    return app


@pytest.fixture
async def client(app):
    """Async test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url=SYSTEM_URL) as c:
        yield c


@pytest.fixture(autouse=True)
def reset_engine():
    """Reset engine between tests."""
    set_engine(None)
    yield
    set_engine(None)


@pytest.fixture(autouse=True)
def project_folder(tmp_path, monkeypatch):
    """A project folder of its own, where cloud.json says whether this system
    is paired: none there, and it is not."""
    monkeypatch.setattr(runtime, "PROJECT_PATH", str(tmp_path / "project.avc"))


@contextmanager
def _paired(**changes):
    """This system paired, as the pair route leaves cloud.json."""
    from openavc.cloud.config import _config_path, save_cloud_config

    save_cloud_config({
        "enabled": True, "system_id": "sys-123", "system_key": "aa" * 32,
        "endpoint": "wss://cloud.openavc.com/agent/v1", **changes,
    })
    try:
        yield
    finally:
        _config_path().unlink(missing_ok=True)


def _unpaired():
    """Not paired: the project folder holds no cloud.json."""
    return nullcontext()


# --- The cloud's address, from the endpoint the pairing holds ---


class TestCloudApiUrl:
    def test_wss_to_https(self):
        with _paired(endpoint="wss://cloud.openavc.com/agent/v1"):
            assert _check_cloud_ready()[0] == "https://cloud.openavc.com"

    def test_ws_to_http(self):
        with _paired(endpoint="ws://localhost:8000/agent/v1"):
            assert _check_cloud_ready()[0] == "http://localhost:8000"

    def test_no_agent_path(self):
        with _paired(endpoint="wss://cloud.openavc.com"):
            assert _check_cloud_ready()[0] == "https://cloud.openavc.com"


# --- The key, as the pairing stores it ---


class TestSystemKeyBytes:
    def test_hex_key(self):
        with _paired(system_key="abcdef0123456789"):
            assert _check_cloud_ready()[2] == bytes.fromhex("abcdef0123456789")

    def test_non_hex_string_key(self):
        with _paired(system_key="not-hex-key"):
            assert _check_cloud_ready()[2] == b"not-hex-key"

    def test_empty_key(self):
        from openavc.cloud.config import system_key_bytes

        assert system_key_bytes("") == b""

    def test_bytes_key(self):
        from openavc.cloud.config import system_key_bytes

        assert system_key_bytes(b"\x01\x02\x03") == b"\x01\x02\x03"


# --- _sign_request tests ---


class TestSignRequest:
    def test_returns_required_headers(self):
        system_id = "sys-123"
        system_key = b"\x00" * 64
        body = b'{"message": "hello"}'
        headers = _sign_request(system_id, system_key, body)
        assert "X-System-ID" in headers
        assert "X-Timestamp" in headers
        assert "X-Signature" in headers
        assert headers["X-System-ID"] == "sys-123"

    def test_signature_is_hex_string(self):
        headers = _sign_request("sys-1", b"\x00" * 64, b"test")
        sig = headers["X-Signature"]
        # Should be a valid hex string
        int(sig, 16)

    def test_different_bodies_produce_different_signatures(self):
        key = b"\x00" * 64
        h1 = _sign_request("sys-1", key, b"body1")
        h2 = _sign_request("sys-1", key, b"body2")
        assert h1["X-Signature"] != h2["X-Signature"]

    def test_different_keys_produce_different_signatures(self):
        h1 = _sign_request("sys-1", b"\x00" * 64, b"body")
        h2 = _sign_request("sys-1", b"\x01" * 64, b"body")
        assert h1["X-Signature"] != h2["X-Signature"]


# --- _check_cloud_ready tests ---


class TestCheckCloudReady:
    def test_cloud_not_enabled_raises_503(self):
        with _unpaired():
            from fastapi import HTTPException
            with pytest.raises(HTTPException) as exc_info:
                _check_cloud_ready()
            assert exc_info.value.status_code == 503
            assert "not enabled" in exc_info.value.detail

    def test_missing_system_id_raises_503(self):
        with _paired(system_id=""):
            from fastapi import HTTPException
            with pytest.raises(HTTPException) as exc_info:
                _check_cloud_ready()
            assert exc_info.value.status_code == 503

    def test_success_returns_tuple(self):
        with _paired(system_key="aabb"):
            api_url, system_id, system_key = _check_cloud_ready()
            assert api_url == "https://cloud.openavc.com"
            assert system_id == "sys-123"
            assert isinstance(system_key, bytes)


# --- _error_json tests ---


class TestErrorJson:
    def test_429_message(self):
        result = json.loads(_error_json(429, b"rate limited"))
        assert "limit reached" in result["message"]

    def test_402_message(self):
        result = json.loads(_error_json(402, b"payment required"))
        assert "not available on this account" in result["message"]

    def test_503_message(self):
        result = json.loads(_error_json(503, b"unavailable"))
        assert "not available" in result["message"]

    def test_generic_error_extracts_detail(self):
        body = json.dumps({"detail": "Something went wrong"}).encode()
        result = json.loads(_error_json(500, body))
        assert result["message"] == "Something went wrong"

    def test_non_json_body(self):
        result = json.loads(_error_json(500, b"plain text error"))
        assert "plain text error" in result["message"]


class TestErrorMessage:
    """_error_message is shared by the streaming and non-streaming paths so
    neither relays a raw cloud body verbatim."""

    def test_maps_known_statuses(self):
        assert "limit reached" in _error_message(429, b"whatever")
        assert "not available on this account" in _error_message(402, b"whatever")
        assert "not available" in _error_message(503, b"whatever")

    def test_extracts_json_detail(self):
        body = json.dumps({"detail": "Model not found"}).encode()
        assert _error_message(400, body) == "Model not found"

    def test_truncates_long_raw_body(self):
        """A long non-JSON cloud body is truncated, not forwarded whole."""
        body = b"x" * 5000
        msg = _error_message(500, body)
        assert len(msg) <= 200

    def test_relays_the_clouds_own_503_sentence(self):
        """Every 503 read as "AI service is not available" — including a
        plan refusal the customer could have acted on."""
        body = json.dumps({"detail": "The AI assistant is paused on this account."}).encode()
        assert _error_message(503, body) == "The AI assistant is paused on this account."

    def test_relays_the_clouds_own_402_sentence(self):
        body = json.dumps(
            {"detail": "This account has used the allowance that comes with a free account."}
        ).encode()
        assert (
            _error_message(402, body)
            == "This account has used the allowance that comes with a free account."
        )

    def test_relays_the_clouds_own_429_sentence(self):
        body = json.dumps({"detail": "Rate limit exceeded (60 requests/minute). Please wait."}).encode()
        assert _error_message(429, body) == "Rate limit exceeded (60 requests/minute). Please wait."

    def test_a_non_json_503_body_never_reaches_the_browser(self):
        """An intermediary's HTML 503 is not the cloud's sentence."""
        msg = _error_message(503, b"<html><body>502 Bad Gateway</body></html>")
        assert msg == "AI service is not available."

    def test_an_empty_detail_is_not_a_sentence(self):
        assert _error_message(503, json.dumps({"detail": "   "}).encode()) == (
            "AI service is not available."
        )

    def test_a_non_string_detail_is_not_a_sentence(self):
        body = json.dumps({"detail": [{"loc": ["body"], "msg": "field required"}]}).encode()
        assert _error_message(503, body) == "AI service is not available."


# --- API endpoint tests ---


def _connected_engine():
    engine = MagicMock()
    engine.cloud_agent.get_status.return_value = {"connected": True}
    return engine


def _cloud_get(status_code, json_body=None, raises=None):
    """Patch context for one GET to the cloud."""
    mock_response = MagicMock()
    mock_response.status_code = status_code
    if json_body is None:
        mock_response.json.side_effect = ValueError("not json")
    else:
        mock_response.json.return_value = json_body

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    if raises is not None:
        mock_client.get = AsyncMock(side_effect=raises)
    else:
        mock_client.get = AsyncMock(return_value=mock_response)

    ctx = patch("httpx.AsyncClient")
    return ctx, mock_client


class TestAiStatusEndpoint:
    async def test_cloud_not_enabled(self, client):
        with _unpaired():
            resp = await client.get("/api/ai/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["available"] is False
        assert data["state"] == "unpaired"

    async def test_cloud_enabled_but_no_agent(self, client, monkeypatch):
        # Paired in the system config (as OPENAVC_CLOUD_* pairs it), with no
        # agent running: cloud/config's pairing state reads it there.
        from openavc.cloud import config as cloud_config

        section = {"enabled": True, "system_id": "sys-123", "system_key": "ab" * 32}

        class _SystemConfig:
            def get(self, s, key, default=None):
                return section.get(key, default) if s == "cloud" else default

        monkeypatch.setattr(cloud_config, "get_system_config", _SystemConfig)
        set_engine(None)
        resp = await client.get("/api/ai/status")
        data = resp.json()
        assert data["available"] is False
        assert data["state"] == "disconnected"

    async def test_cloud_agent_connected(self, client):
        set_engine(_connected_engine())
        ctx, mock_client = _cloud_get(200, {"available": True, "reason": None})
        with _paired():
            with ctx as mock_client_cls:
                mock_client_cls.return_value = mock_client
                resp = await client.get("/api/ai/status")
        data = resp.json()
        assert data["available"] is True
        assert data["state"] == "available"

    async def test_cloud_agent_disconnected(self, client):
        engine = MagicMock()
        engine.cloud_agent.get_status.return_value = {"connected": False}
        set_engine(engine)
        with _paired():
            resp = await client.get("/api/ai/status")
        data = resp.json()
        assert data["available"] is False
        assert data["state"] == "disconnected"

    async def test_connected_but_the_cloud_refuses_is_not_available(self, client):
        """The finding: connected said available, and every prompt then 503'd."""
        set_engine(_connected_engine())
        ctx, mock_client = _cloud_get(
            200,
            {
                "available": False,
                "reason": "This account has used the AI assistant allowance.",
            },
        )
        with _paired():
            with ctx as mock_client_cls:
                mock_client_cls.return_value = mock_client
                resp = await client.get("/api/ai/status")
        data = resp.json()
        assert data["available"] is False
        assert data["state"] == "unavailable"
        assert data["reason"] == "This account has used the AI assistant allowance."

    async def test_refusal_without_a_sentence_still_gets_one(self, client):
        set_engine(_connected_engine())
        ctx, mock_client = _cloud_get(200, {"available": False})
        with _paired():
            with ctx as mock_client_cls:
                mock_client_cls.return_value = mock_client
                resp = await client.get("/api/ai/status")
        data = resp.json()
        assert data["available"] is False
        assert data["reason"]

    async def test_older_cloud_without_the_route_stays_available(self, client):
        """A 404 means we could not ask, not that the answer is no.

        Every cloud in the field predates this route, so a probe that read a
        404 as a refusal would switch the assistant off for everybody until the
        cloud deploys.
        """
        set_engine(_connected_engine())
        ctx, mock_client = _cloud_get(404, {"detail": "Not Found"})
        with _paired():
            with ctx as mock_client_cls:
                mock_client_cls.return_value = mock_client
                resp = await client.get("/api/ai/status")
        data = resp.json()
        assert data["available"] is True
        assert data["state"] == "available"

    async def test_unreachable_status_door_stays_available(self, client):
        set_engine(_connected_engine())
        ctx, mock_client = _cloud_get(200, raises=httpx.TimeoutException("timed out"))
        with _paired():
            with ctx as mock_client_cls:
                mock_client_cls.return_value = mock_client
                resp = await client.get("/api/ai/status")
        assert resp.json()["available"] is True

    async def test_unparseable_answer_stays_available(self, client):
        set_engine(_connected_engine())
        ctx, mock_client = _cloud_get(200, None)
        with _paired():
            with ctx as mock_client_cls:
                mock_client_cls.return_value = mock_client
                resp = await client.get("/api/ai/status")
        assert resp.json()["available"] is True

    async def test_the_probe_never_500s_the_ide(self, client):
        """Whatever the probe trips over, status still answers."""
        set_engine(_connected_engine())
        with _paired(), patch(
            "openavc.api.ai_proxy._sign_request", side_effect=TypeError("unsignable"),
        ):
            resp = await client.get("/api/ai/status")
        assert resp.status_code == 200
        assert resp.json()["available"] is True


async def _status_for(client, body):
    """The IDE's status answer when the cloud's status says ``body``."""
    set_engine(_connected_engine())
    ctx, mock_client = _cloud_get(200, body)
    with _paired():
        with ctx as mock_client_cls:
            mock_client_cls.return_value = mock_client
            resp = await client.get("/api/ai/status")
    assert resp.status_code == 200
    return resp.json()


_OLD = "This system runs OpenAVC v0.1.0. Update it to v99.0.0 to use the assistant."


class TestAiStatusNamesTheReleaseToInstall:
    """A system behind the release the assistant needs is told which one, so
    the IDE can offer that update where the assistant opens."""

    async def test_the_release_rides_beside_the_sentence(self, client):
        data = await _status_for(
            client, {"available": False, "reason": _OLD, "needs_release": "99.0.0"},
        )
        assert data == {
            "available": False, "state": "outdated", "reason": _OLD, "needs_release": "99.0.0",
        }

    async def test_a_tag_spelling_is_read_as_the_release(self, client):
        data = await _status_for(
            client, {"available": False, "reason": _OLD, "needs_release": " v99.0.0 "},
        )
        assert data["state"] == "outdated"
        assert data["needs_release"] == "99.0.0"

    @pytest.mark.parametrize("needs", [
        "not a version", "99.0.0-rc1", "0.0.1", 99, None, "", "9" * 200,
    ])
    async def test_a_release_this_system_could_not_install_to_meet_it_is_dropped(self, client, needs):
        """Crossed the cloud's trust boundary: anything that is not a final
        release newer than this one is no update to offer. The refusal and its
        sentence stay."""
        data = await _status_for(
            client, {"available": False, "reason": _OLD, "needs_release": needs},
        )
        assert data == {"available": False, "state": "unavailable", "reason": _OLD}


class TestAiChatEndpoint:
    async def test_cloud_not_ready_returns_503(self, client):
        with _unpaired():
            resp = await client.post("/api/ai/chat", content=b'{"message": "hi"}')
        assert resp.status_code == 503

    async def test_non_streaming_success(self, client):
        """Non-streaming chat proxies to cloud and returns JSON."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"response": "hello"}

        with _paired():

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=False)
                mock_client.post = AsyncMock(return_value=mock_response)
                mock_client_cls.return_value = mock_client

                resp = await client.post("/api/ai/chat", content=b'{"message": "hi"}')

        assert resp.status_code == 200
        assert resp.json() == {"response": "hello"}

    async def test_non_streaming_cloud_error(self, client):
        """Non-streaming chat relays the cloud error STATUS but a sanitized
        detail — not the raw cloud body verbatim."""
        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_response.content = b"Rate limited: account 4c9f... over quota"

        with _paired():

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=False)
                mock_client.post = AsyncMock(return_value=mock_response)
                mock_client_cls.return_value = mock_client

                resp = await client.post("/api/ai/chat", content=b'{"message": "hi"}')

        assert resp.status_code == 429
        # The friendly 429 message, not the raw cloud body.
        detail = resp.json()["detail"]
        assert "limit reached" in detail
        assert "over quota" not in detail

    async def test_non_streaming_cloud_timeout_is_graceful(self, client):
        """A cloud timeout on the non-streaming path yields a graceful 504, not
        a raw 500."""
        import httpx as _httpx

        with _paired():

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=False)
                mock_client.post = AsyncMock(side_effect=_httpx.ConnectTimeout("timed out"))
                mock_client_cls.return_value = mock_client

                resp = await client.post("/api/ai/chat", content=b'{"message": "hi"}')

        assert resp.status_code == 504
        assert "timed out" in resp.json()["detail"].lower()

    async def test_non_streaming_cloud_connection_error_is_graceful(self, client):
        """A cloud connection failure yields a graceful 502, not a raw 500."""
        import httpx as _httpx

        with _paired():

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=False)
                mock_client.post = AsyncMock(side_effect=_httpx.ConnectError("refused"))
                mock_client_cls.return_value = mock_client

                resp = await client.post("/api/ai/chat", content=b'{"message": "hi"}')

        assert resp.status_code == 502
        assert "cloud" in resp.json()["detail"].lower()


class TestConversationsEndpoints:
    async def test_list_conversations_cloud_not_ready(self, client):
        with _unpaired():
            resp = await client.get("/api/ai/conversations")
        assert resp.status_code == 503

    async def test_get_conversation_cloud_not_ready(self, client):
        with _unpaired():
            resp = await client.get("/api/ai/conversations/conv-123")
        assert resp.status_code == 503

    async def test_delete_conversation_cloud_not_ready(self, client):
        with _unpaired():
            resp = await client.delete("/api/ai/conversations/conv-123")
        assert resp.status_code == 503

    async def test_list_conversations_success(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [{"id": "conv-1"}]

        with _paired():

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=False)
                mock_client.get = AsyncMock(return_value=mock_response)
                mock_client_cls.return_value = mock_client

                resp = await client.get("/api/ai/conversations")

        assert resp.status_code == 200
        assert resp.json() == [{"id": "conv-1"}]


class TestUsageEndpoint:
    async def test_usage_cloud_not_ready(self, client):
        with _unpaired():
            resp = await client.get("/api/ai/usage")
        assert resp.status_code == 503

    async def test_usage_success(self, client):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"tokens_used": 1000, "limit": 50000}

        with _paired():

            with patch("httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=False)
                mock_client.get = AsyncMock(return_value=mock_response)
                mock_client_cls.return_value = mock_client

                resp = await client.get("/api/ai/usage")

        assert resp.status_code == 200
        data = resp.json()
        assert data["tokens_used"] == 1000


# --- Each request is signed for its own method and path ---

CONVERSATION = "5d0c2b7e-9f14-4a63-8e21-b3c7d9a40f58"

# (the IDE's request, the request it makes of the cloud: method, path, query)
_DOORS = [
    (("GET", "/api/ai/status", b""), ("GET", "/api/v1/ai/system/status", "")),
    (("POST", "/api/ai/chat", b'{"message":"hi"}'), ("POST", "/api/v1/ai/system/chat", "")),
    (("POST", "/api/ai/chat?stream=true", b'{"message":"hi"}'),
     ("POST", "/api/v1/ai/system/chat", "stream=true")),
    (("GET", "/api/ai/conversations", b""), ("GET", "/api/v1/ai/system/conversations", "")),
    (("GET", f"/api/ai/conversations/{CONVERSATION}", b""),
     ("GET", f"/api/v1/ai/system/conversations/{CONVERSATION}", "")),
    (("DELETE", f"/api/ai/conversations/{CONVERSATION}", b""),
     ("DELETE", f"/api/v1/ai/system/conversations/{CONVERSATION}", "")),
    (("GET", "/api/ai/usage", b""), ("GET", "/api/v1/ai/system/usage", "")),
]


@contextmanager
def _cloud_records():
    """The cloud as a mock transport behind a real client: the requests the
    proxy sends, as httpx sent them, auth applied."""
    seen: list[httpx.Request] = []
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    def client(**kwargs):
        kwargs.pop("verify", None)
        kwargs.pop("trust_env", None)
        return real(transport=httpx.MockTransport(handler), **kwargs)

    with patch("httpx.AsyncClient", side_effect=client):
        yield seen


@pytest.mark.parametrize("ide, cloud", _DOORS, ids=[f"{d[0][0]} {d[0][1]}" for d in _DOORS])
async def test_each_request_is_signed_for_its_own_method_and_path(client, ide, cloud):
    from openavc.cloud.crypto import sign_system_request, sign_system_request_target

    set_engine(_connected_engine())
    method, path, body = ide
    with _paired(), _cloud_records() as seen:
        await client.request(method, path, content=body)

    (request,) = seen
    want_method, want_path, want_query = cloud
    assert (request.method, request.url.path, request.url.query.decode()) == cloud
    headers = request.headers
    key = bytes.fromhex("aa" * 32)
    assert headers["X-System-ID"] == "sys-123"
    assert headers["X-Signature"] == sign_system_request(
        key, "sys-123", headers["X-Timestamp"], request.content)
    assert headers["X-Request-Signature"] == sign_system_request_target(
        key, "sys-123", headers["X-Timestamp"], want_method, want_path, want_query,
        request.content)


def test_every_hello_announces_that_requests_carry_the_request_signature():
    from openavc.cloud.agent import DEFAULT_CAPABILITIES

    assert "signed_request_path" in DEFAULT_CAPABILITIES
