"""The cloud address this system pairs with: one rule (openavc/cloud/address.py)
for the pair route and the agent.

- An address the agent would never connect to is refused before the pairing
  token is sent, so no token is spent and no system is created in the cloud.
- The endpoint the cloud answers is judged by the same rule before it is
  saved. A cloud behind a proxy that hides https answers ws:// for an https
  address; on the same host and port, the wss:// form is stored. Any other
  unencrypted answer is refused and the new system handed back to the cloud.
- The default cloud is written once and served to the IDE.
- A pairing that started names its next step: the trusted certificate, unless
  its setting is already on (a re-pair requests one without anyone asking).
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

import openavc.api.routes.cloud as cloud_routes
import openavc.config as cfg
from openavc.api import rest, ws
from openavc.cloud import address
from openavc.cloud.address import (
    DEFAULT_CLOUD_API_URL,
    DEFAULT_ENDPOINT,
    agent_endpoint,
    api_url,
    endpoint_is_encrypted,
    pairing_refusal,
    repaired_endpoint,
)
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.main import app


# --- the rule ---------------------------------------------------------------


@pytest.mark.parametrize("endpoint", [
    "wss://cloud.example.net/agent/v1",
    "wss://192.0.2.10:8443/agent/v1",
    "ws://localhost:8000/agent/v1",
    "ws://127.0.0.1:8000",
    "ws://[::1]:8000",
    "ws://LOCALHOST:8000",
])
def test_an_encrypted_or_loopback_endpoint_may_be_used(endpoint):
    assert endpoint_is_encrypted(endpoint)


@pytest.mark.parametrize("endpoint", [
    "ws://cloud.example.net/agent/v1",
    "ws://192.168.1.10:8000/agent/v1",
    "ws://127.0.0.2:8000",
    "https://cloud.example.net",
    "http://localhost:8000",
    "",
    "ws://[::1",
])
def test_any_other_endpoint_is_refused(endpoint):
    assert not endpoint_is_encrypted(endpoint)


@pytest.mark.parametrize("pairing, endpoint", [
    ("https://cloud.example.net", "wss://cloud.example.net/agent/v1"),
    ("https://cloud.example.net:8443", "wss://cloud.example.net:8443/agent/v1"),
    ("http://localhost:8000", "ws://localhost:8000/agent/v1"),
    ("http://192.168.1.10:8000", "ws://192.168.1.10:8000/agent/v1"),
])
def test_a_pairing_address_implies_its_agent_endpoint(pairing, endpoint):
    assert agent_endpoint(pairing) == endpoint
    assert api_url(endpoint) == pairing


def test_the_default_cloud_is_one_address_both_ways():
    assert DEFAULT_ENDPOINT == agent_endpoint(DEFAULT_CLOUD_API_URL)
    assert api_url(DEFAULT_ENDPOINT) == DEFAULT_CLOUD_API_URL
    assert endpoint_is_encrypted(DEFAULT_ENDPOINT)


def test_api_url_keeps_a_path_prefix_and_reads_nothing_as_nothing():
    assert api_url("wss://h.example.net/openavc/agent/v1") == "https://h.example.net/openavc"
    assert api_url("") == ""


@pytest.mark.parametrize("pairing, answered, stored", [
    # The proxy case: https typed, ws:// answered on the same host.
    ("https://cloud.example.net", "ws://cloud.example.net/agent/v1",
     "wss://cloud.example.net/agent/v1"),
    ("https://cloud.example.net:8443", "ws://cloud.example.net:8443/agent/v1",
     "wss://cloud.example.net:8443/agent/v1"),
    ("https://Cloud.Example.net", "ws://cloud.example.net/agent/v1",
     "wss://cloud.example.net/agent/v1"),
    # An explicit https port is the same place as none.
    ("https://cloud.example.net:443", "ws://cloud.example.net/agent/v1",
     "wss://cloud.example.net/agent/v1"),
    ("https://cloud.example.net", "ws://cloud.example.net:443/agent/v1",
     "wss://cloud.example.net:443/agent/v1"),
    # Anything else is left for the rule to judge.
    ("https://cloud.example.net", "ws://elsewhere.example.net/agent/v1",
     "ws://elsewhere.example.net/agent/v1"),
    ("https://cloud.example.net", "ws://cloud.example.net:8000/agent/v1",
     "ws://cloud.example.net:8000/agent/v1"),
    ("http://localhost:8000", "ws://localhost:8000/agent/v1",
     "ws://localhost:8000/agent/v1"),
    ("https://cloud.example.net", "wss://cloud.example.net/agent/v1",
     "wss://cloud.example.net/agent/v1"),
    ("https://cloud.example.net", "ws://cloud.example.net:notaport/agent/v1",
     "ws://cloud.example.net:notaport/agent/v1"),
])
def test_the_one_repair(pairing, answered, stored):
    assert repaired_endpoint(pairing, answered) == stored


def test_a_plain_http_address_is_refused_naming_it_and_its_https_form():
    refusal = pairing_refusal("http://192.168.1.10:8000")
    assert "http://192.168.1.10:8000 is not encrypted" in refusal
    assert "https://192.168.1.10:8000" in refusal
    assert "operator must serve it over https" in refusal
    assert pairing_refusal("https://cloud.example.net") == ""
    assert pairing_refusal("http://localhost:8000") == ""


def test_the_agent_asks_the_same_rule():
    from openavc.cloud import agent
    assert agent.endpoint_is_encrypted is address.endpoint_is_encrypted


def test_the_default_cloud_is_written_once():
    from openavc.api.models import CloudPairRequest
    from openavc.system_config import DEFAULTS
    assert CloudPairRequest(token="t").cloud_api_url == DEFAULT_CLOUD_API_URL
    assert DEFAULTS["cloud"]["endpoint"] == DEFAULT_ENDPOINT


# --- the pair route ---------------------------------------------------------


@pytest.fixture
def client(monkeypatch, tmp_path):
    state = StateStore()
    state.set_event_bus(EventBus())
    engine = MagicMock()
    engine.state = state
    engine.cloud_agent = None
    engine.project_path = "/tmp/test_project.avc"
    engine.project_dir = Path("/tmp")

    async def _start():
        engine.cloud_agent = MagicMock()
    engine._start_cloud_agent = AsyncMock(side_effect=_start)

    async def _passthrough(url):
        return url.rstrip("/")
    monkeypatch.setattr(cloud_routes, "_validate_cloud_api_url", _passthrough)
    saved: list[dict] = []
    monkeypatch.setattr("openavc.cloud.config.save_cloud_config", saved.append)
    monkeypatch.setattr(cfg, "PROJECT_PATH", str(tmp_path / "project.avc"))

    rest.set_engine(engine)
    ws.set_engine(engine)
    yield TestClient(app), engine, saved
    rest.set_engine(None)
    ws.set_engine(None)


class _Cloud:
    """A fake cloud: answers the pair with ``paired``, records every POST."""

    def __init__(self, paired: dict, unpair_status: int = 204):
        self.paired = paired
        self.unpair_status = unpair_status
        self.posts: list[tuple[str, dict]] = []

    def install(self, monkeypatch):
        cloud = self

        class _Client:
            def __init__(self, *a, **k):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, url, json=None, headers=None, content=None, auth=None):
                # The headers as sent: a signed request's come from its auth.
                request = httpx.Request("POST", url, headers=headers, content=content or b"")
                if auth is not None:
                    next(auth.auth_flow(request))
                cloud.posts.append((url, request.headers))
                if url.endswith("/systems/unpair"):
                    return httpx.Response(cloud.unpair_status)
                return httpx.Response(200, json=cloud.paired)

        monkeypatch.setattr(httpx, "AsyncClient", _Client)
        return self


def _paired(endpoint: str) -> dict:
    return {"endpoint": endpoint, "system_key": "ab" * 32, "system_id": "sys-1"}


def test_a_plain_http_address_spends_no_token(client, monkeypatch):
    c, engine, saved = client
    cloud = _Cloud(_paired("ws://192.168.1.10:8000/agent/v1")).install(monkeypatch)
    resp = c.post("/api/cloud/pair", json={
        "token": "t", "cloud_api_url": "http://192.168.1.10:8000",
    })
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert "http://192.168.1.10:8000 is not encrypted" in detail
    assert "https://192.168.1.10:8000" in detail
    assert cloud.posts == []
    assert saved == []
    engine._start_cloud_agent.assert_not_awaited()


def test_a_loopback_development_cloud_still_pairs(client, monkeypatch):
    c, _, saved = client
    _Cloud(_paired("ws://localhost:8000/agent/v1")).install(monkeypatch)
    resp = c.post("/api/cloud/pair", json={
        "token": "t", "cloud_api_url": "http://localhost:8000",
    })
    assert resp.status_code == 200, resp.text
    assert saved[0]["endpoint"] == "ws://localhost:8000/agent/v1"


def test_an_https_pairing_answered_with_ws_on_the_same_host_stores_wss(client, monkeypatch):
    c, engine, saved = client
    _Cloud(_paired("ws://cloud.example.net/agent/v1")).install(monkeypatch)
    resp = c.post("/api/cloud/pair", json={
        "token": "t", "cloud_api_url": "https://cloud.example.net",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["endpoint"] == "wss://cloud.example.net/agent/v1"
    # The agent starts from the pairing saved, which takes the repair.
    assert saved[0]["endpoint"] == "wss://cloud.example.net/agent/v1"
    engine._start_cloud_agent.assert_awaited_once()


def test_an_unencrypted_answer_elsewhere_is_refused_and_handed_back(client, monkeypatch):
    c, engine, saved = client
    cloud = _Cloud(_paired("ws://elsewhere.example.net/agent/v1")).install(monkeypatch)
    resp = c.post("/api/cloud/pair", json={
        "token": "t", "cloud_api_url": "https://cloud.example.net",
    })
    assert resp.status_code == 502, resp.text
    detail = resp.json()["detail"]
    assert "ws://elsewhere.example.net/agent/v1" in detail
    assert "not encrypted" in detail
    assert "portal" not in detail
    assert saved == []
    engine._start_cloud_agent.assert_not_awaited()
    # Handed back to the cloud it paired with, signed with the new key.
    unpair_url, headers = cloud.posts[-1]
    assert unpair_url == "https://cloud.example.net/api/v1/systems/unpair"
    assert headers.get("X-System-ID") == "sys-1"


def test_a_hand_back_the_cloud_did_not_confirm_says_the_portal_may_list_it(client, monkeypatch):
    c, _, saved = client
    _Cloud(_paired("ws://elsewhere.example.net/agent/v1"), unpair_status=404).install(monkeypatch)
    resp = c.post("/api/cloud/pair", json={
        "token": "t", "cloud_api_url": "https://cloud.example.net",
    })
    assert resp.status_code == 502, resp.text
    assert "portal" in resp.json()["detail"]
    assert saved == []


def test_status_serves_the_default_cloud(client):
    c, _, _ = client
    resp = c.get("/api/cloud/status")
    assert resp.status_code == 200
    assert resp.json()["default_cloud_api_url"] == DEFAULT_CLOUD_API_URL


# --- the next step ------------------------------------------------------------


class _Settings:
    """The system config as the pair route reads it: the trusted-certificate
    setting, on or off."""

    def __init__(self, cloud_cert: bool):
        self.cloud_cert = cloud_cert

    def get(self, section, key, default=None):
        if (section, key) == ("tls", "cloud_cert"):
            return self.cloud_cert
        return default


def _pair_with_cloud_cert(client, monkeypatch, cloud_cert: bool):
    c, engine, _ = client
    monkeypatch.setattr(
        "openavc.system_config.get_system_config", lambda: _Settings(cloud_cert),
    )
    _Cloud(_paired("wss://cloud.example.net/agent/v1")).install(monkeypatch)
    return c.post("/api/cloud/pair", json={
        "token": "t", "cloud_api_url": "https://cloud.example.net",
    })


def test_a_started_pairing_points_at_the_trusted_certificate(client, monkeypatch):
    resp = _pair_with_cloud_cert(client, monkeypatch, cloud_cert=False)
    assert resp.status_code == 200, resp.text
    assert resp.json()["next_step"] == "trusted_certificate"


def test_no_next_step_when_the_trusted_certificate_is_already_on(client, monkeypatch):
    resp = _pair_with_cloud_cert(client, monkeypatch, cloud_cert=True)
    assert resp.status_code == 200, resp.text
    assert resp.json()["next_step"] is None


def test_no_next_step_when_the_connection_did_not_start(client, monkeypatch):
    _, engine, _ = client
    engine._start_cloud_agent = AsyncMock()  # leaves cloud_agent None
    resp = _pair_with_cloud_cert(client, monkeypatch, cloud_cert=False)
    assert resp.status_code == 200, resp.text
    assert resp.json()["agent_started"] is False
    assert resp.json()["next_step"] is None
