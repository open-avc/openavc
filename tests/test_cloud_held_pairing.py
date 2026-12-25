"""The pairing this system holds is read where it is kept, by every reader.

A pairing lives in cloud.json beside the project, or, for a deployment that
gives it through ``OPENAVC_CLOUD_*``, in the system config. ``cloud/config``
reads it from there each time it is asked, and every door that needs the
system id, its key or the cloud's address asks it: the agent's start, a
re-pair, the unpair, the AI assistant's proxy, a signed problem report and
the log masking.

Before, the pairing was also copied into ``openavc.config``'s import-time
constants, which the pair route and the unpair wrote by hand and those
readers read, so a pairing the copy missed was one they never saw.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException

import openavc.config as cfg
from openavc.cloud import config as cloud_config
from openavc.cloud.config import UNPAIRED_HERE

SYSTEM_ID = "11111111-2222-3333-4444-555555555555"
KEY = "ab" * 32
ENDPOINT = "wss://cloud.example.test/agent/v1"
API_URL = "https://cloud.example.test"

CONFIGURED_ID = "99999999-8888-7777-6666-555555555555"
CONFIGURED_KEY = "cd" * 32
CONFIGURED_ENDPOINT = "wss://configured.example.test/agent/v1"


class _SystemConfig:
    """The system config: the data folder, and a cloud section that holds a
    pairing only when given one (as an ``OPENAVC_CLOUD_*`` deployment's does)."""

    def __init__(self, data_dir, cloud=None):
        self.data_dir = data_dir
        self._values = {("cloud", "endpoint"): "wss://cloud.openavc.com/agent/v1"}
        for key, value in (cloud or {}).items():
            self._values[("cloud", key)] = value

    def get(self, section, key, default=None):
        return self._values.get((section, key), default)

    def env_override(self, section, key):
        return None

    def to_dict(self):
        return {}


def _use(monkeypatch, syscfg):
    monkeypatch.setattr(cloud_config, "get_system_config", lambda: syscfg)
    monkeypatch.setattr("openavc.system_config.get_system_config", lambda: syscfg)


@pytest.fixture
def system(tmp_path, monkeypatch):
    """A project folder of its own, and a system config holding no pairing."""
    monkeypatch.setattr(cfg, "PROJECT_PATH", str(tmp_path / "project.avc"))
    syscfg = _SystemConfig(tmp_path)
    _use(monkeypatch, syscfg)
    return syscfg


@pytest.fixture
def configured(system, monkeypatch):
    """The system config holds a whole pairing (OPENAVC_CLOUD_*), no cloud.json."""
    syscfg = _SystemConfig(system.data_dir, cloud={
        "enabled": True, "system_id": CONFIGURED_ID,
        "system_key": CONFIGURED_KEY, "endpoint": CONFIGURED_ENDPOINT,
    })
    _use(monkeypatch, syscfg)
    return syscfg


def _save_pairing(**changes):
    """A pairing saved in cloud.json, as the pair route leaves it."""
    cloud_config.save_cloud_config({
        "enabled": True, "endpoint": ENDPOINT, "system_key": KEY, "system_id": SYSTEM_ID,
        **changes,
    })


# --- Every reader takes the pairing saved in cloud.json ----------------------


def test_the_assistant_proxy_uses_the_pairing_saved(system):
    from openavc.api import ai_proxy

    _save_pairing()

    assert ai_proxy._check_cloud_ready() == (API_URL, SYSTEM_ID, bytes.fromhex(KEY))


def test_a_report_is_signed_with_the_pairing_saved(system):
    from openavc.support import report_upload

    _save_pairing()

    request = httpx.Request("POST", "https://cloud.example.test/api/v1/reports", content=b"report")
    next(report_upload._signature().auth_flow(request))
    assert request.headers["X-System-ID"] == SYSTEM_ID


def test_the_log_masking_learns_the_key_saved(system):
    from openavc.utils.log_redaction import get_secret_registry
    from openavc.utils.own_secrets import register_system_secrets

    _save_pairing()
    register_system_secrets()

    assert get_secret_registry().redact_any(f"key {KEY}") == "key ***"


def test_a_repair_hands_back_the_pairing_saved(system):
    from types import SimpleNamespace

    from openavc.api.routes import cloud as cloud_routes

    _save_pairing()

    held = cloud_routes._held_pairing(SimpleNamespace(cloud_agent=None))

    assert held == (API_URL, SYSTEM_ID, bytes.fromhex(KEY))


async def test_unpair_with_no_agent_lets_the_saved_pairing_go(system):
    from openavc.cloud.unpair import unpair

    _save_pairing()

    await unpair(UNPAIRED_HERE, None)

    assert cloud_config.load_cloud_config()["enabled"] is False
    assert cloud_config.pairing_state(None).paired is False


def _engine(tmp_path):
    import json

    from openavc.core.engine import Engine
    from openavc.core.project_loader import load_project

    path = tmp_path / "project.avc"
    path.write_text(json.dumps({
        "openavc_version": "0.19.0",
        "project": {"id": "acme_room", "name": "Acme Room"},
    }), encoding="utf-8")
    eng = Engine(str(path))
    eng.project = load_project(eng.project_path)
    return eng


@pytest.fixture
def started_with(monkeypatch):
    """The cloud config each agent the engine builds is given: the first
    one ends the start, so nothing connects."""
    from openavc.cloud import agent as agent_mod

    built: list[dict] = []

    def capture(state, events, devices, cloud_config):
        built.append(cloud_config)
        raise RuntimeError("captured")

    monkeypatch.setattr(agent_mod, "CloudAgent", capture)
    return built


async def test_the_agent_starts_from_the_pairing_saved(system, tmp_path, started_with):
    _save_pairing()

    await _engine(tmp_path)._start_cloud_agent()

    assert [(c["endpoint"], c["system_key"], c["system_id"]) for c in started_with] == [
        (ENDPOINT, KEY, SYSTEM_ID),
    ]


# --- A pairing in the system config ------------------------------------------


def test_a_pairing_in_the_system_config_is_read_where_it_is_set(configured):
    from openavc.api import ai_proxy

    assert ai_proxy._check_cloud_ready() == (
        "https://configured.example.test", CONFIGURED_ID, bytes.fromhex(CONFIGURED_KEY),
    )


async def test_the_agent_starts_from_a_pairing_in_the_system_config(configured, tmp_path, started_with):
    await _engine(tmp_path)._start_cloud_agent()

    assert [(c["endpoint"], c["system_key"], c["system_id"]) for c in started_with] == [
        (CONFIGURED_ENDPOINT, CONFIGURED_KEY, CONFIGURED_ID),
    ]


async def test_a_saved_pairing_with_no_endpoint_connects_to_the_configured_one(system, tmp_path, started_with):
    cloud_config.save_cloud_config({"enabled": True, "system_key": KEY, "system_id": SYSTEM_ID})

    await _engine(tmp_path)._start_cloud_agent()

    assert [c["endpoint"] for c in started_with] == ["wss://cloud.openavc.com/agent/v1"]


async def test_an_unfinished_saved_pairing_outranks_the_system_config_and_says_so(
    configured, tmp_path, started_with, caplog,
):
    """cloud.json turned on decides, whole or not: a key missing there starts
    nothing, rather than the system config's pairing."""
    from openavc.api import ai_proxy

    _save_pairing(system_key="")

    with caplog.at_level(logging.WARNING):
        started = await _engine(tmp_path)._start_cloud_agent()

    assert started is True and started_with == []
    assert any(
        "Cloud agent: enabled but missing system_key or system_id, skipping" in r.getMessage()
        for r in caplog.records
    )
    assert cloud_config.pairing_state(None).paired is False
    with pytest.raises(HTTPException) as refused:
        ai_proxy._check_cloud_ready()
    assert refused.value.status_code == 503


# --- No copy ------------------------------------------------------------------


def test_config_holds_no_copy_of_the_pairing():
    for name in ("CLOUD_ENABLED", "CLOUD_ENDPOINT", "CLOUD_SYSTEM_KEY", "CLOUD_SYSTEM_ID"):
        assert not hasattr(cfg, name), name


_COPY = re.compile(r"\bCLOUD_(ENABLED|ENDPOINT|SYSTEM_KEY|SYSTEM_ID)\b")
_WHERE_KEPT = re.compile(r"\bload_cloud_config\(|\.get\(\s*[\"']cloud[\"']\s*,\s*[\"']")


def test_nothing_but_cloud_config_reads_the_pairing_where_it_is_kept():
    """cloud.json and the system config's cloud section are read by
    cloud/config alone; nothing reads a copy of them."""
    package = Path(cfg.__file__).parent
    owner = package / "cloud" / "config.py"
    offenders = []
    for path in sorted(package.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if _COPY.search(line) or (path != owner and _WHERE_KEPT.search(line)):
                offenders.append(f"{path.relative_to(package)}:{number}: {line.strip()}")
    assert offenders == []
