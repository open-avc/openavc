"""One unpair: what letting a pairing go takes back, whoever lets it go.

The Programmer's Unpair, a pairing made over an existing one, and the cloud
refusing this system's key (unpaired in the portal, its account closed, or
its space paired again from another system) all go through
``cloud/unpair.unpair``. Each clears the pairing, stops the agent and its
tunnels, and sets the cloud certificate aside while leaving the
trusted-certificate setting as it was, so the next pairing asks for a new one
on its own.

Before, a refused key only stopped the agent: the system still counted as
paired, so the Cloud page hid the pair form; HTTPS kept presenting the old
name's certificate; and a pairing given through ``OPENAVC_CLOUD_*`` came back
at every restart to be refused again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging

import httpx
import pytest

import openavc.config as cfg
from openavc import tls
from openavc.api.routes import cloud as cloud_routes
from openavc.cloud import config as cloud_config
from openavc.cloud.agent import CloudAgent
from openavc.cloud.unpair import unpair
from openavc.cloud.cert_manager import CertificateManager
from openavc.cloud.config import (
    KEY_REFUSED,
    NOT_PAIRED,
    STOPPED,
    UNPAIRED_HERE,
    pairing_lock,
    pairing_state,
)
from openavc.cloud.handshake import HandshakeError
from openavc.cloud.protocol import CERT_REQUEST, FATAL_REFUSAL_REASONS

OLD_ID = "11111111-2222-3333-4444-555555555555"
OLD_KEY = "ab" * 32
OLD_ENDPOINT = "wss://old.example.net/agent/v1"

REFUSED_SENTENCE = (
    "The cloud no longer accepts this system's key (it was unpaired in the "
    "portal, its account was closed, or the space was paired to another "
    "system). Pair it again to reconnect; to keep its history, use a "
    "reconnect token for this space."
)


class _State:
    def __init__(self):
        self.values: dict = {}

    def set(self, key, value, source=None):
        self.values[key] = value

    def get(self, key, default=None):
        return self.values.get(key, default)


class _SystemConfig:
    """The system config: the trusted-certificate switch, the data folder,
    and a cloud section that holds a pairing only when given one (as an
    ``OPENAVC_CLOUD_*`` deployment's does)."""

    def __init__(self, data_dir, cloud=None, held_by_env=False):
        self.data_dir = data_dir
        self.saved = 0
        self._values = {("tls", "cloud_cert"): True}
        for key, value in (cloud or {}).items():
            self._values[("cloud", key)] = value
        self._env = {}
        if held_by_env:
            self._env = {
                ("cloud", key): f"OPENAVC_CLOUD_{key.upper()}"
                for key in ("enabled", "endpoint", "system_key", "system_id")
            }

    def get(self, section, key, default=None):
        return self._values.get((section, key), default)

    def set(self, section, key, value):
        self._values[(section, key)] = value

    def save(self):
        self.saved += 1

    def env_override(self, section, key):
        return self._env.get((section, key))


@pytest.fixture
def system(tmp_path, monkeypatch):
    """A paired system: cloud.json beside the project, the runtime mirror
    holding the same pairing, and a cloud certificate on disk."""
    monkeypatch.setattr(cfg, "PROJECT_PATH", str(tmp_path / "project.avc"))
    syscfg = _SystemConfig(tmp_path)
    monkeypatch.setattr(cloud_config, "get_system_config", lambda: syscfg)
    monkeypatch.setattr("openavc.system_config.get_system_config", lambda: syscfg)
    for name, value in (
        ("CLOUD_ENABLED", True), ("CLOUD_SYSTEM_ID", OLD_ID),
        ("CLOUD_SYSTEM_KEY", OLD_KEY), ("CLOUD_ENDPOINT", OLD_ENDPOINT),
    ):
        monkeypatch.setattr(cfg, name, value)
    cloud_config.save_cloud_config({
        "enabled": True, "endpoint": OLD_ENDPOINT,
        "system_key": OLD_KEY, "system_id": OLD_ID,
    })
    for path in tls.cloud_cert_paths(tmp_path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("pem", encoding="utf-8")
    tls.cloud_cert_holder().clear()
    yield syscfg
    tls.cloud_cert_holder().clear()


def _saved() -> dict:
    return cloud_config.load_cloud_config()


def _certificate_set_aside(syscfg) -> bool:
    """The certificate files are gone and the switch is still on, unsaved."""
    gone = not any(path.exists() for path in tls.cloud_cert_paths(syscfg.data_dir))
    return gone and syscfg.get("tls", "cloud_cert") is True and syscfg.saved == 0


def _agent(syscfg, endpoint=OLD_ENDPOINT, system_id=OLD_ID, key=OLD_KEY) -> CloudAgent:
    agent = CloudAgent(_State(), None, None, {
        "endpoint": endpoint, "system_key": key, "system_id": system_id,
    })
    agent.set_cert_manager(CertificateManager(agent, syscfg))
    return agent


class _Engine:
    def __init__(self, agent=None):
        self.cloud_agent = agent
        self.project = None
        self.started = 0
        if agent is not None:
            agent.set_unpaired_hook(self.forget)

    def forget(self, agent):
        if self.cloud_agent is agent:
            self.cloud_agent = None

    async def _start_cloud_agent(self):
        self.started += 1
        return True


# --- The cloud refusing the key ---------------------------------------------


@pytest.mark.parametrize("refusal", sorted(FATAL_REFUSAL_REASONS))
async def test_a_refused_key_unpairs_the_system(system, refusal):
    """Each refusal that stops the agent lets the pairing go, from inside the
    agent's own connection loop (which must not wait on itself to stop)."""
    agent = _agent(system)
    engine = _Engine(agent)
    attempts = 0

    async def _refuse():
        nonlocal attempts
        attempts += 1
        raise HandshakeError("refused", reason=refusal)

    agent._connect_and_run = _refuse
    agent._apply_upgrade_notice({"min_version": "0.5.14", "message": ""})
    await agent.connect()
    loop_task = agent._connection_loop_task
    await asyncio.wait_for(loop_task, timeout=5)

    assert attempts == 1
    assert agent.state.values["system.cloud_upgrade_required"] is False
    assert engine.cloud_agent is None
    saved = _saved()
    assert saved["enabled"] is False and saved["system_key"] == "" and saved["system_id"] == ""
    assert saved["unpaired"]["reason"] == KEY_REFUSED
    assert (cfg.CLOUD_ENABLED, cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_SYSTEM_KEY) == (False, "", "")
    assert _certificate_set_aside(system)
    assert agent.state.values["system.cloud.status"] == NOT_PAIRED
    assert agent.state.values["system.cloud.status_detail"] == REFUSED_SENTENCE

    state = pairing_state(engine.cloud_agent)
    assert state.state == NOT_PAIRED and not state.paired
    assert state.label == "Not paired"
    assert state.sentence == REFUSED_SENTENCE


async def test_the_status_route_shows_the_pair_form_and_says_why(system, monkeypatch):
    agent = _agent(system)
    engine = _Engine(agent)
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: engine)
    await unpair(KEY_REFUSED, agent)

    answer = await cloud_routes.cloud_status()
    assert answer["enabled"] is False
    assert answer["state"] == NOT_PAIRED
    assert answer["state_label"] == "Not paired"
    assert answer["state_sentence"] == REFUSED_SENTENCE
    assert answer["stop_reason"] == "" and answer["stop_detail"] == ""
    assert answer["unpaired_reason"] == KEY_REFUSED


async def test_the_reason_is_still_said_after_a_restart(system):
    await unpair(KEY_REFUSED, _agent(system))
    cloud_config.apply_saved_cloud_config()
    state = pairing_state(None)
    assert state.state == NOT_PAIRED
    assert state.sentence == REFUSED_SENTENCE


async def test_a_refusal_after_the_pairing_was_replaced_leaves_the_new_one(system):
    """An old agent refused late (its key replaced by a re-pair) must not
    clear the pairing that replaced it."""
    old = _agent(system)
    new_pairing = {
        "enabled": True, "endpoint": "wss://new.example.net/agent/v1",
        "system_key": "cd" * 32, "system_id": "sys-new",
    }
    cloud_config.save_cloud_config(new_pairing)
    cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_SYSTEM_KEY = "sys-new", "cd" * 32
    await unpair(KEY_REFUSED, old)
    assert _saved() == new_pairing
    assert (cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_SYSTEM_KEY) == ("sys-new", "cd" * 32)
    # The new pairing's certificate and status are its own.
    assert all(path.exists() for path in tls.cloud_cert_paths(system.data_dir))
    assert "system.cloud.status" not in old.state.values
    assert old._stopping is True


def _save_fails(monkeypatch):
    def refuse(config):
        raise OSError("disk full")

    monkeypatch.setattr(cloud_config, "save_cloud_config", refuse)


async def test_an_unpair_that_cannot_be_saved_still_stops_the_agent_and_can_be_retried(system, monkeypatch):
    agent = _agent(system)
    engine = _Engine(agent)
    real_save = cloud_config.save_cloud_config
    _save_fails(monkeypatch)

    with pytest.raises(OSError):
        await unpair(UNPAIRED_HERE, agent)

    assert agent._stopping is True
    assert engine.cloud_agent is None
    # Nothing was let go, so an Unpair with no agent finds the key again.
    assert cfg.CLOUD_SYSTEM_KEY == OLD_KEY
    assert all(path.exists() for path in tls.cloud_cert_paths(system.data_dir))
    monkeypatch.setattr(cloud_config, "save_cloud_config", real_save)
    await unpair(UNPAIRED_HERE, None)
    assert _saved()["enabled"] is False
    assert _certificate_set_aside(system)


async def test_the_programmers_unpair_says_when_it_could_not_be_saved(system, monkeypatch):
    from fastapi import HTTPException

    agent = _agent(system)
    engine = _Engine(agent)
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: engine)
    _cloud(monkeypatch, lambda request: httpx.Response(204))
    _save_fails(monkeypatch)

    with pytest.raises(HTTPException) as refused:
        await cloud_routes.cloud_unpair()

    assert refused.value.status_code == 500
    assert "unpair again" in refused.value.detail
    assert agent._stopping is True


async def test_a_refused_key_that_cannot_be_saved_ends_the_loop_quietly(system, monkeypatch):
    agent = _agent(system)
    _Engine(agent)
    _save_fails(monkeypatch)

    async def _refuse():
        raise HandshakeError("refused", reason="no_key")

    agent._connect_and_run = _refuse
    await agent.connect()
    loop_task = agent._connection_loop_task
    await asyncio.wait_for(loop_task, timeout=5)
    assert loop_task.exception() is None
    assert agent._stopping is True


async def test_an_agent_already_let_go_does_not_unpair_again(system):
    """The refusal waits its turn behind a re-pair or Unpair holding the
    pairing; by then that one has stopped this agent and it does nothing."""
    agent = _agent(system)

    async def _refuse():
        raise HandshakeError("refused", reason="no_key")

    agent._connect_and_run = _refuse
    async with pairing_lock():
        await agent.connect()
        loop_task = agent._connection_loop_task
        for _ in range(5):
            await asyncio.sleep(0)
        await agent.stop()
        cloud_config.save_cloud_config({"enabled": True, "system_id": "sys-new",
                                         "system_key": "cd" * 32, "endpoint": OLD_ENDPOINT})
    await asyncio.wait_for(asyncio.gather(loop_task, return_exceptions=True), timeout=5)
    assert _saved()["system_id"] == "sys-new"


# --- The Programmer's Unpair --------------------------------------------------


def _cloud(monkeypatch, handler):
    real = httpx.AsyncClient

    def client(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)


async def test_unpair_with_no_agent_running_still_lets_everything_go(system, monkeypatch):
    """A pairing whose agent never started (Stopped: not running) unpairs the
    same way: the pairing cleared, the certificate set aside."""
    engine = _Engine()
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: engine)
    _cloud(monkeypatch, lambda request: httpx.Response(204))

    result = await cloud_routes.cloud_unpair()

    assert result == {"status": "unpaired", "portal_removed": True}
    assert _saved()["enabled"] is False
    assert _saved()["unpaired"]["reason"] == UNPAIRED_HERE
    assert _certificate_set_aside(system)
    state = pairing_state(None)
    assert state.state == NOT_PAIRED
    assert state.label == "Not set up" and state.sentence == ""


async def test_unpair_sets_the_certificate_aside_and_keeps_the_setting(system, monkeypatch):
    agent = _agent(system)
    engine = _Engine(agent)
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: engine)
    _cloud(monkeypatch, lambda request: httpx.Response(204))

    await cloud_routes.cloud_unpair()

    assert engine.cloud_agent is None
    assert _certificate_set_aside(system)
    assert agent.state.values["system.cloud.status"] == NOT_PAIRED
    assert agent.state.values["system.cloud.status_detail"] == ""


async def test_unpair_waits_for_a_pairing_in_progress(system, monkeypatch):
    engine = _Engine()
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: engine)
    told: list[str] = []

    def handler(request):
        told.append(str(request.url))
        return httpx.Response(204)

    _cloud(monkeypatch, handler)
    async with pairing_lock():
        task = asyncio.create_task(cloud_routes.cloud_unpair())
        for _ in range(5):
            await asyncio.sleep(0)
        assert told == [] and not task.done()
        assert _saved()["enabled"] is True
    await asyncio.wait_for(task, timeout=5)
    assert told and _saved()["enabled"] is False


# --- A pairing made over an existing one --------------------------------------


class _NewCloud:
    """The cloud the new token goes to, and the old one being told."""

    def __init__(self, system_id="sys-new", pair_status=200):
        self.system_id = system_id
        self.pair_status = pair_status
        self.requests: list[httpx.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path.endswith("/systems/pair"):
            if self.pair_status != 200:
                return httpx.Response(self.pair_status, json={"detail": "Invalid or already used pairing token"})
            return httpx.Response(200, json={
                "endpoint": "wss://new.example.net/agent/v1",
                "system_key": "cd" * 32, "system_id": self.system_id,
            })
        return httpx.Response(204)


async def _pair(token="t", url="https://new.example.net"):
    from openavc.api.models import CloudPairRequest
    return await cloud_routes.cloud_pair(CloudPairRequest(token=token, cloud_api_url=url))


@pytest.fixture
def repair(system, monkeypatch):
    agent = _agent(system)
    engine = _Engine(agent)
    monkeypatch.setattr(cloud_routes, "_get_engine", lambda: engine)

    async def _passthrough(url):
        return url.rstrip("/")

    monkeypatch.setattr(cloud_routes, "_validate_cloud_api_url", _passthrough)
    order: list[str] = []
    real_stop = agent.stop

    async def stop():
        order.append("old agent stopped")
        await real_stop()

    agent.stop = stop
    return engine, agent, order


async def test_a_repair_tells_the_old_cloud_then_lets_the_old_pairing_go(repair, monkeypatch, system):
    engine, old, order = repair
    cloud = _NewCloud()

    def handler(request):
        order.append(f"{request.url.host} {request.url.path}")
        return cloud(request)

    _cloud(monkeypatch, handler)
    result = await _pair()

    assert result["system_id"] == "sys-new"
    assert order == [
        "new.example.net /api/v1/systems/pair",
        "old.example.net /api/v1/systems/unpair",
        "old agent stopped",
    ]
    told = cloud.requests[-1]
    assert told.headers["X-System-ID"] == OLD_ID
    assert _saved()["system_id"] == "sys-new"
    assert cfg.CLOUD_SYSTEM_ID == "sys-new"
    assert engine.started == 1
    assert not any(path.exists() for path in tls.cloud_cert_paths(system.data_dir))
    assert system.get("tls", "cloud_cert") is True


async def test_a_refused_token_leaves_the_pairing_as_it_was(repair, monkeypatch):
    from fastapi import HTTPException

    engine, old, order = repair
    cloud = _NewCloud(pair_status=400)
    _cloud(monkeypatch, cloud)

    with pytest.raises(HTTPException):
        await _pair()

    assert order == []
    assert engine.cloud_agent is old
    assert _saved()["system_id"] == OLD_ID
    assert [r.url.path for r in cloud.requests] == ["/api/v1/systems/pair"]


async def test_a_reconnect_token_for_this_same_system_tells_no_cloud(repair, monkeypatch):
    """A reconnect token keeps the system's id and gives it a new key: telling
    the cloud to unpair that id would hand back the system just paired."""
    engine, old, order = repair
    cloud = _NewCloud(system_id=OLD_ID)
    _cloud(monkeypatch, cloud)

    await _pair()

    assert [r.url.path for r in cloud.requests] == ["/api/v1/systems/pair"]
    assert order == ["old agent stopped"]
    assert _saved()["system_key"] == "cd" * 32


# --- A pairing given through the environment ----------------------------------


@pytest.fixture
def from_the_environment(system, monkeypatch):
    """The system config holds the pairing (OPENAVC_CLOUD_*), no cloud.json."""
    syscfg = _SystemConfig(system.data_dir, cloud={
        "enabled": True, "system_id": OLD_ID, "system_key": OLD_KEY, "endpoint": OLD_ENDPOINT,
    }, held_by_env=True)
    monkeypatch.setattr(cloud_config, "get_system_config", lambda: syscfg)
    monkeypatch.setattr("openavc.system_config.get_system_config", lambda: syscfg)
    cloud_config._config_path().unlink()
    return syscfg


def _restart(env_key=OLD_KEY):
    """The runtime mirror read again from the system config, as at a start."""
    cfg.CLOUD_ENABLED, cfg.CLOUD_SYSTEM_ID = True, OLD_ID
    cfg.CLOUD_SYSTEM_KEY, cfg.CLOUD_ENDPOINT = env_key, OLD_ENDPOINT
    cloud_config.apply_saved_cloud_config()


async def test_an_environment_pairing_the_cloud_refused_is_not_used_again(from_the_environment, caplog):
    await unpair(KEY_REFUSED, _agent(from_the_environment))

    with caplog.at_level(logging.WARNING, logger="openavc.cloud.config"):
        _restart()

    assert (cfg.CLOUD_ENABLED, cfg.CLOUD_SYSTEM_ID, cfg.CLOUD_SYSTEM_KEY) == (False, "", "")
    words = caplog.text
    for variable in ("OPENAVC_CLOUD_ENABLED", "OPENAVC_CLOUD_SYSTEM_ID", "OPENAVC_CLOUD_SYSTEM_KEY"):
        assert variable in words
    state = pairing_state(None)
    assert state.state == NOT_PAIRED
    assert state.sentence == REFUSED_SENTENCE


async def test_an_environment_pairing_unpaired_in_the_programmer_stays_unpaired(from_the_environment):
    await unpair(UNPAIRED_HERE, _agent(from_the_environment))
    _restart()
    assert cfg.CLOUD_ENABLED is False
    assert pairing_state(None).state == NOT_PAIRED


async def test_a_new_key_in_the_environment_pairs_again(from_the_environment):
    await unpair(KEY_REFUSED, _agent(from_the_environment))
    _restart(env_key="ef" * 32)
    assert cfg.CLOUD_ENABLED is True and cfg.CLOUD_SYSTEM_KEY == "ef" * 32
    state = pairing_state(None)
    assert state.state == STOPPED and state.reason == "not_started"


async def test_the_marker_holds_no_key(from_the_environment):
    await unpair(KEY_REFUSED, _agent(from_the_environment))
    text = cloud_config._config_path().read_text(encoding="utf-8")
    assert OLD_KEY not in text
    marker = json.loads(text)["unpaired"]
    assert marker["config_key_sha256"] == hashlib.sha256(OLD_KEY.encode("utf-8")).hexdigest()


# --- The certificate, set aside ------------------------------------------------


class _ConnectedAgent:
    def __init__(self):
        self.state = _State()
        self.connected = True
        self.sent: list[tuple[str, dict]] = []

    def has_capability(self, capability):
        return capability == "trusted_certs"

    async def send_message(self, msg_type, payload):
        self.sent.append((msg_type, payload))
        return True


async def test_a_certificate_set_aside_is_requested_again_at_the_next_pairing(system):
    first = CertificateManager(_ConnectedAgent(), system)
    await first.set_aside()
    assert _certificate_set_aside(system)

    # The next pairing's agent connects: its manager asks on its own.
    agent = _ConnectedAgent()
    manager = CertificateManager(agent, system)
    await manager.start()
    await asyncio.wait_for(manager._self_check_task, timeout=5)
    assert [msg_type for msg_type, _ in agent.sent] == [CERT_REQUEST]
    await manager.stop()
