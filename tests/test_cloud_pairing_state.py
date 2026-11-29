"""Whether this system is paired with OpenAVC Cloud, connected, or stopped and
why: one answer, ``cloud/config.pairing_state``, asked by every door.

The status route, the listen preview's remote-access check, the trusted
certificate card and the AI assistant's availability used to decide "paired"
each their own way (the saved file's ``enabled``, ``enabled`` with a system id,
an agent existing, the import-time config), and the Cloud page and the
Dashboard each kept their own words for a stop. Two stops reached no screen at
all: a cloud address that is not encrypted, and a key the cloud has replaced.
"""

import asyncio
import json

import pytest

import openavc.config as cfg
from openavc.cloud import config as cloud_config
from openavc.cloud.agent import BACKOFF_INITIAL, CloudAgent
from openavc.cloud.config import (
    CONNECTED,
    CONNECTING,
    NOT_PAIRED,
    REFUSAL_STOPS,
    STOP_REASONS,
    STOPPED,
    pairing_state,
)
from openavc.cloud.handshake import HandshakeError
from openavc.cloud.protocol import FATAL_REFUSAL_REASONS

SYSTEM_ID = "11111111-2222-3333-4444-555555555555"


class _State:
    def __init__(self):
        self.values: dict = {}

    def set(self, key, value, source=None):
        self.values[key] = value

    def get(self, key, default=None):
        return self.values.get(key, default)


class _Agent:
    """Only what pairing_state reads: the agent's own status."""

    def __init__(self, connected=False, stop_reason="", stop_detail="",
                 system_id=SYSTEM_ID, endpoint="wss://cloud.example.test/agent/v1"):
        self._status = {
            "connected": connected,
            "stop_reason": stop_reason,
            "stop_detail": stop_detail,
            "system_id": system_id,
            "endpoint": endpoint,
            "session_id": "sess-1" if connected else None,
            "last_heartbeat": "",
            "uptime": 12 if connected else 0,
        }
        self.connected = connected

    def get_status(self):
        return dict(self._status)


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """cloud.json beside a project in a fresh folder; write(None) leaves none.
    The system config holds no pairing of its own."""
    monkeypatch.setattr(cfg, "PROJECT_PATH", str(tmp_path / "project.avc"))
    monkeypatch.setattr(cfg, "CLOUD_ENABLED", False)
    monkeypatch.setattr(cfg, "CLOUD_SYSTEM_ID", "")
    monkeypatch.setattr(cfg, "CLOUD_SYSTEM_KEY", "")

    def write(contents):
        path = tmp_path / cloud_config.CLOUD_CONFIG_FILE
        if contents is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(json.dumps(contents), encoding="utf-8")

    return write


PAIRED_FILE = {
    "enabled": True,
    "endpoint": "wss://cloud.example.test/agent/v1",
    "system_key": "ab" * 32,
    "system_id": SYSTEM_ID,
}
UNPAIRED_FILE = {"enabled": False, "system_key": "", "system_id": "", "endpoint": ""}


# --- The one state --------------------------------------------------------


@pytest.mark.parametrize("contents", [None, UNPAIRED_FILE, {**PAIRED_FILE, "system_id": ""}])
def test_nothing_paired_is_not_paired(saved, contents):
    saved(contents)
    state = pairing_state(None)
    assert state.state == NOT_PAIRED
    assert state.paired is False
    assert state.label == "Not set up"
    assert state.reason == ""


def test_a_pairing_whose_agent_never_started_is_stopped_and_says_so(saved):
    """Paired on disk with no agent running: nothing is trying, so it is not
    'Disconnected' (which reads as a retry in progress)."""
    saved(PAIRED_FILE)
    state = pairing_state(None)
    assert state.state == STOPPED
    assert state.paired is True
    assert state.reason == "not_started"
    assert state.label == STOP_REASONS["not_started"].label
    assert state.sentence
    assert state.system_id == SYSTEM_ID


def test_a_pairing_from_the_environment_whose_agent_never_started_is_stopped(saved, monkeypatch):
    """OPENAVC_CLOUD_* writes no cloud.json: the system config holds it."""
    saved(None)
    monkeypatch.setattr(cfg, "CLOUD_ENABLED", True)
    monkeypatch.setattr(cfg, "CLOUD_SYSTEM_ID", "env-system")
    monkeypatch.setattr(cfg, "CLOUD_SYSTEM_KEY", "ab" * 32)
    monkeypatch.setattr(cfg, "CLOUD_ENDPOINT", "wss://cloud.example.test/agent/v1")
    state = pairing_state(None)
    assert state.state == STOPPED
    assert state.reason == "not_started"
    assert state.system_id == "env-system"


def test_a_cloud_section_without_its_key_pairs_nothing(saved, monkeypatch):
    """An id left in system.json with no key starts no agent: not a pairing."""
    saved(None)
    monkeypatch.setattr(cfg, "CLOUD_ENABLED", True)
    monkeypatch.setattr(cfg, "CLOUD_SYSTEM_ID", "acme-room-1")
    assert pairing_state(None).state == NOT_PAIRED


@pytest.mark.parametrize("reason", sorted(STOP_REASONS))
def test_a_stop_that_asks_to_pair_again_names_unpair_first(reason):
    """Every stop leaves the system paired, so the page offers Unpair, not the
    pair form: a sentence sending someone to pair again says to unpair first."""
    sentence = STOP_REASONS[reason].sentence.lower()
    if "pair" in sentence.replace("unpair", "").replace("paired", ""):
        assert "unpair" in sentence


def test_a_system_paired_through_the_environment_is_paired(saved):
    """No cloud.json at all (OPENAVC_CLOUD_*), the agent running: paired, with
    the agent's own system id, never 'Not set up' beside a connected agent."""
    saved(None)
    state = pairing_state(_Agent(connected=True, system_id="env-system"))
    assert state.state == CONNECTED
    assert state.paired is True
    assert state.system_id == "env-system"
    assert state.label == "Connected"
    assert state.sentence == ""


def test_an_agent_still_trying_is_connecting(saved):
    saved(PAIRED_FILE)
    state = pairing_state(_Agent(connected=False))
    assert state.state == CONNECTING
    assert state.paired is True
    assert state.reason == ""
    assert state.label == "Disconnected"
    assert state.sentence


@pytest.mark.parametrize("reason", sorted(set(STOP_REASONS) - {"not_started"}))
def test_every_stop_reason_has_its_words(saved, reason):
    saved(PAIRED_FILE)
    state = pairing_state(_Agent(stop_reason=reason, stop_detail=f"why {reason}"))
    assert state.state == STOPPED
    assert state.reason == reason
    assert state.label == STOP_REASONS[reason].label
    assert state.sentence == f"why {reason}"


def test_a_stop_reason_with_no_words_is_refused():
    with pytest.raises(KeyError):
        cloud_config.stop_sentence("no_such_reason")


def test_every_refusal_that_stops_the_agent_names_a_stop():
    """The contract's stops_agent flag and the stop each refusal shows are one set."""
    assert set(REFUSAL_STOPS) == set(FATAL_REFUSAL_REASONS)
    assert set(REFUSAL_STOPS.values()) <= set(STOP_REASONS)


def test_a_superseded_key_stops_the_agent():
    """A space paired again (a reconnect token) holds a new key, so the old
    system's proof can never verify again."""
    assert "bad_proof" in FATAL_REFUSAL_REASONS
    assert REFUSAL_STOPS["bad_proof"] == "bad_proof"


# --- The agent's two stops that reached no screen -------------------------


def _agent_for_loop() -> CloudAgent:
    agent = CloudAgent.__new__(CloudAgent)
    agent._running = True
    agent._stopping = False
    agent._connected = False
    agent._disconnect_time = None
    agent._backoff = BACKOFF_INITIAL
    agent._reconnect_count = 0
    agent._stop_reason = ""
    agent._stop_detail = ""
    agent._enabled_capabilities = []
    agent.state = _State()
    return agent


@pytest.mark.asyncio
async def test_a_superseded_key_stops_the_loop_with_its_reason():
    agent = _agent_for_loop()
    attempts = 0

    async def _refuse():
        nonlocal attempts
        attempts += 1
        raise HandshakeError("Authentication proof verification failed", reason="bad_proof")

    agent._connect_and_run = _refuse
    await asyncio.wait_for(agent._connection_loop(), timeout=5)

    assert attempts == 1, "the loop retried a key the cloud no longer holds"
    assert agent._running is False
    assert agent._stop_reason == "bad_proof"
    assert agent.state.values["system.cloud.status"] == "bad_proof"
    assert agent._stop_detail == agent.state.values["system.cloud.status_detail"]
    assert "pair" in agent._stop_detail.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["no_key", "unknown_system", "bad_system_id"])
async def test_a_key_the_cloud_removed_still_stops_as_auth_failed(reason):
    agent = _agent_for_loop()

    async def _refuse():
        raise HandshakeError("refused", reason=reason)

    agent._connect_and_run = _refuse
    await asyncio.wait_for(agent._connection_loop(), timeout=5)

    assert agent._stop_reason == "auth_failed"
    assert agent.state.values["system.cloud.status"] == "auth_failed"


@pytest.mark.asyncio
async def test_an_address_that_is_not_encrypted_is_a_stop_reason_at_connect():
    agent = _agent_for_loop()
    agent._running = False
    agent._endpoint = "ws://192.168.1.10:8000/agent/v1"
    agent._system_key = b"key"
    agent._connection_loop_task = None

    await agent.connect()

    assert agent._connection_loop_task is None
    assert agent._running is False
    assert agent._stop_reason == "insecure_endpoint"
    assert "not encrypted" in agent._stop_detail
    assert "ws://192.168.1.10:8000/agent/v1" in agent._stop_detail
    assert agent.state.values["system.cloud.status"] == "insecure_endpoint"
    assert agent.state.values["system.cloud.status_detail"] == agent._stop_detail


@pytest.mark.asyncio
async def test_an_address_that_is_not_encrypted_is_a_stop_reason_on_a_reconnect():
    agent = _agent_for_loop()
    agent._endpoint = "ws://cloud.example.test/agent/v1"

    await agent._connect_and_run()

    assert agent._running is False
    assert agent._stop_reason == "insecure_endpoint"
    assert "not encrypted" in agent._stop_detail


# --- Every door asks it ---------------------------------------------------


class _Engine:
    def __init__(self, agent=None):
        self.cloud_agent = agent


@pytest.mark.asyncio
@pytest.mark.parametrize("contents, agent, state, enabled", [
    (None, None, NOT_PAIRED, False),
    (PAIRED_FILE, None, STOPPED, True),
    (None, _Agent(connected=True, system_id="env-system"), CONNECTED, True),
    (PAIRED_FILE, _Agent(connected=False), CONNECTING, True),
    (PAIRED_FILE, _Agent(stop_reason="bad_proof", stop_detail="d"), STOPPED, True),
])
async def test_the_status_route_serves_the_one_state(saved, monkeypatch, contents, agent, state, enabled):
    from openavc.api.routes import cloud as cloud_routes

    saved(contents)
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: _Engine(agent))
    answer = await cloud_routes.cloud_status()
    expected = pairing_state(agent)

    assert answer["state"] == state == expected.state
    assert answer["enabled"] is enabled
    assert answer["connected"] is (state == CONNECTED)
    assert answer["state_label"] == expected.label
    assert answer["state_sentence"] == expected.sentence
    assert answer["stop_reason"] == expected.reason
    assert answer["system_id"] == expected.system_id
    assert answer["stop_detail"] == (expected.sentence if state == STOPPED else "")


@pytest.mark.parametrize("contents, agent, paired", [
    (None, None, False),
    (PAIRED_FILE, None, True),
    (None, _Agent(connected=True), True),
    ({**PAIRED_FILE, "system_id": ""}, None, False),
])
def test_remote_access_set_up_is_the_pairing(saved, contents, agent, paired):
    saved(contents)
    assert cloud_config.remote_access_set_up(agent) is paired


@pytest.mark.parametrize("contents, agent, paired", [
    (None, None, False),
    (PAIRED_FILE, None, True),
    (None, _Agent(connected=True), True),
])
def test_the_certificate_card_asks_the_pairing(saved, monkeypatch, contents, agent, paired):
    from openavc.api import _engine as engine_slot
    from openavc.api.routes import tls as tls_routes
    from openavc.system_config import get_system_config

    saved(contents)
    if agent is not None:
        agent.cert_manager = None
        agent.has_capability = lambda name: False
    monkeypatch.setattr(engine_slot, "get_engine_optional", lambda: _Engine(agent))
    block = tls_routes._cloud_cert_block(get_system_config())
    assert block["paired"] is paired


@pytest.mark.asyncio
@pytest.mark.parametrize("contents, agent, answer", [
    (None, None, "unpaired"),
    (PAIRED_FILE, None, "disconnected"),
    (None, _Agent(connected=False), "disconnected"),
])
async def test_the_assistant_asks_the_pairing(saved, monkeypatch, contents, agent, answer):
    from openavc.api import ai_proxy

    saved(contents)
    # The import-time config says nothing either way: the pairing decides.
    monkeypatch.setattr(cfg, "CLOUD_ENABLED", False)
    monkeypatch.setattr(cfg, "CLOUD_SYSTEM_ID", "")
    monkeypatch.setattr(ai_proxy, "_engine", _Engine(agent))
    result = await ai_proxy.ai_status()
    assert result["available"] is False
    assert result["state"] == answer
