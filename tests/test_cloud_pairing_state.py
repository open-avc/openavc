"""Whether this system is paired with OpenAVC Cloud, connected, or stopped and
why: one answer, ``cloud/config.pairing_state``, asked by every door.

The status route, the listen preview's remote-access check, the trusted
certificate card and the AI assistant's availability used to decide "paired"
each their own way (the saved file's ``enabled``, ``enabled`` with a system id,
an agent existing, the import-time config), and the Cloud page and the
Dashboard each kept their own words for a stop. A cloud address that is not
encrypted reached no screen at all. (A key the cloud refuses unpairs the
system: tests/test_cloud_unpair.py.)
"""

import asyncio
import json

import pytest

import openavc.config as cfg
from openavc.cloud import config as cloud_config
from openavc.cloud.agent import CloudAgent
from openavc.cloud.config import (
    CONNECTED,
    CONNECTING,
    NOT_PAIRED,
    RETRYING,
    STOP_REASONS,
    STOPPED,
    pairing_state,
)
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

    def __init__(self, connected=False, stop_reason="", stop_detail="", tries_failed=0,
                 system_id=SYSTEM_ID, endpoint="wss://cloud.example.test/agent/v1"):
        self._status = {
            "connected": connected,
            "stop_reason": stop_reason,
            "stop_detail": stop_detail,
            "tries_failed": tries_failed,
            "system_id": system_id,
            "endpoint": endpoint,
            "session_id": "sess-1" if connected else None,
            "last_heartbeat": "",
            "uptime": 12 if connected else 0,
        }
        self.connected = connected

    def get_status(self):
        return dict(self._status)


class _SystemConfig:
    """The system config's cloud section, holding a pairing only when one is
    put in it (as ``OPENAVC_CLOUD_*`` puts one)."""

    def __init__(self):
        self.cloud: dict = {}

    def get(self, section, key, default=None):
        return self.cloud.get(key, default) if section == "cloud" else default


@pytest.fixture
def system_config(monkeypatch):
    syscfg = _SystemConfig()
    monkeypatch.setattr(cloud_config, "get_system_config", lambda: syscfg)
    return syscfg


@pytest.fixture
def saved(tmp_path, monkeypatch, system_config):
    """cloud.json beside a project in a fresh folder; write(None) leaves none.
    The system config holds no pairing of its own."""
    monkeypatch.setattr(cfg, "PROJECT_PATH", str(tmp_path / "project.avc"))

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


def test_a_pairing_from_the_environment_whose_agent_never_started_is_stopped(saved, system_config):
    """OPENAVC_CLOUD_* writes no cloud.json: the system config holds it."""
    saved(None)
    system_config.cloud = {
        "enabled": True, "system_id": "env-system", "system_key": "ab" * 32,
        "endpoint": "wss://cloud.example.test/agent/v1",
    }
    state = pairing_state(None)
    assert state.state == STOPPED
    assert state.reason == "not_started"
    assert state.system_id == "env-system"


def test_a_cloud_section_without_its_key_pairs_nothing(saved, system_config):
    """An id left in system.json with no key starts no agent: not a pairing."""
    saved(None)
    system_config.cloud = {"enabled": True, "system_id": "acme-room-1"}
    assert pairing_state(None).state == NOT_PAIRED


def test_a_saved_pairing_without_its_key_pairs_nothing(saved):
    """The same in cloud.json: an id with no key starts no agent."""
    saved({**PAIRED_FILE, "system_key": ""})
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


def test_a_first_try_under_way_is_connecting_not_disconnected(saved):
    """Just paired, or just started: nothing has failed, so nothing says it has."""
    saved(PAIRED_FILE)
    state = pairing_state(_Agent(connected=False))
    assert state.state == CONNECTING
    assert state.paired is True
    assert state.reason == ""
    assert state.label == "Connecting…"
    assert state.sentence


def test_an_agent_trying_again_after_a_failure_is_disconnected(saved):
    saved(PAIRED_FILE)
    state = pairing_state(_Agent(connected=False, tries_failed=1))
    assert state.state == RETRYING
    assert state.paired is True
    assert state.reason == ""
    assert state.label == "Disconnected"
    assert state.sentence


@pytest.mark.asyncio
async def test_the_running_agent_says_whether_a_try_has_failed(saved, monkeypatch):
    """Through the agent's own loop: connecting until its first try ends,
    disconnected once that failed and once a connection drops, connected
    between the two."""
    saved(PAIRED_FILE)
    agent = CloudAgent(_State(), None, None, {
        "endpoint": "wss://cloud.example.test/agent/v1", "system_key": "ab" * 32, "system_id": SYSTEM_ID,
    })
    seen = [pairing_state(agent).state]

    async def one_connection():
        if len(seen) == 2:  # the second try connects, then drops
            agent._connected = True
            agent._reconnect.succeeded()
            seen.append(pairing_state(agent).state)
        return OSError("no route")

    async def wait(_seconds):
        seen.append(pairing_state(agent).state)
        agent._running = len(seen) < 4

    monkeypatch.setattr(agent, "_one_connection", one_connection)
    monkeypatch.setattr("openavc.cloud.agent.asyncio.sleep", wait)
    agent._running = True
    await agent._connection_loop()
    assert seen == [CONNECTING, RETRYING, CONNECTED, RETRYING]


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


def test_a_superseded_key_stops_the_agent():
    """A space paired again (a reconnect token) holds a new key, so the old
    system's proof can never verify again."""
    assert "bad_proof" in FATAL_REFUSAL_REASONS


# --- The stop that reached no screen ---------------------------------------


def _agent_for_loop() -> CloudAgent:
    agent = CloudAgent.__new__(CloudAgent)
    agent._running = True
    agent._stopping = False
    agent._connected = False
    agent._disconnect_time = None
    agent._reconnect_count = 0
    agent._stop_reason = ""
    agent._stop_detail = ""
    agent._enabled_capabilities = []
    agent.state = _State()
    return agent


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

    await asyncio.wait_for(agent._connection_loop(), timeout=5)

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
    (PAIRED_FILE, _Agent(connected=False, tries_failed=2), RETRYING, True),
    (PAIRED_FILE, _Agent(stop_reason="version_mismatch", stop_detail="d"), STOPPED, True),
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
    assert answer["stop_reason"] == (expected.reason if state == STOPPED else "")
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
    monkeypatch.setattr(ai_proxy, "_engine", _Engine(agent))
    result = await ai_proxy.ai_status()
    assert result["available"] is False
    assert result["state"] == answer
