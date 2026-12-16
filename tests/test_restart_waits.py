"""Which settings wait for a restart, and which saved ones are still waiting.

One table in ``openavc/system_config.py`` says when each setting takes effect,
and the config keeps what this server started with, so the config API can say
which saved settings are not in force yet. Settings reads that answer when it
opens, so a restart that is still owed is said again, the trusted proxies
included, until the restart happens.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc import listen, system_config
from tests.listen_helpers import ETHERNET, WIFI, use_plan

from tests.helpers import SYSTEM_URL


@pytest.fixture
def api(tmp_path, monkeypatch, isolated_auth_config):
    """The real app on a config in tmp_path, started the way the server
    starts it: loaded, the listen choice settled, the plan resolved."""
    from fastapi.testclient import TestClient

    from openavc.api import rest, ws
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.main import app
    from openavc.system_config import get_system_config, reset_system_config

    monkeypatch.delenv("OPENAVC_BIND", raising=False)
    monkeypatch.setattr(listen, "list_adapters", lambda: [ETHERNET, WIFI])
    engine = MagicMock()
    state = StateStore()
    state.set_event_bus(EventBus())
    engine.state = state
    engine.isc = None
    engine.cloud_agent = None
    engine.update_manager = None
    engine.panel_devices = SimpleNamespace(list_devices=lambda: {"approved": []})
    engine.panel_access_changed = AsyncMock()
    engine.reconcile_runtime_services = AsyncMock()
    rest.set_engine(engine)
    ws.set_engine(engine)

    def start(saved: dict | None = None, **env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        if saved is not None:
            (tmp_path / "system.json").write_text(json.dumps(saved))
        reset_system_config()
        cfg = get_system_config()
        cfg._data_dir = tmp_path
        cfg._file_path = tmp_path / "system.json"
        cfg.load()
        listen.settle_choice(cfg, [ETHERNET, WIFI], deployment_type="linux_package")
        use_plan("any")
        return TestClient(app, base_url=SYSTEM_URL), cfg

    yield start
    rest.set_engine(None)
    ws.set_engine(None)
    reset_system_config()


def _waiting(c) -> list[str]:
    return c.get("/api/system/config").json()["_restart"]["pending"]


class TestTheTable:
    def test_every_setting_says_when_it_applies(self):
        settings = {
            (section, key)
            for section, values in system_config.DEFAULTS.items()
            for key in values
        }
        assert set(system_config.APPLIES) == settings
        assert set(system_config.APPLIES.values()) <= {
            system_config.LIVE, system_config.RESTART, system_config.REBOOT,
        }

    def test_the_answer_lists_the_settings_that_wait_for_a_restart(self, api):
        c, _ = api()
        listed = c.get("/api/system/config").json()["_restart"]["applies_at_restart"]
        assert listed == [
            f"{section}.{key}"
            for (section, key), when in system_config.APPLIES.items()
            if when == system_config.RESTART
        ]
        assert {"network.http_port", "network.trust_forwarded_for",
                "network.trusted_proxies", "tls.enabled"} <= set(listed)
        # Applied as soon as they are saved, or by the kiosk as the computer
        # starts: a server restart is owed for none of them.
        assert not {"logging.level", "tls.cloud_cert", "kiosk.target_url",
                    "updates.check_enabled"} & set(listed)


class TestWhatIsWaiting:
    def test_a_saved_proxy_pair_waits_and_is_said_again_on_reopening(self, api):
        c, _ = api()
        answer = c.patch("/api/system/config", json={"network": {
            "trust_forwarded_for": True, "trusted_proxies": ["10.0.0.5"],
        }})
        assert answer.status_code == 200, answer.text
        assert answer.json()["restart_pending"] == [
            "network.trust_forwarded_for", "network.trusted_proxies",
        ]
        # Settings opened again later: still owed.
        assert _waiting(c) == ["network.trust_forwarded_for", "network.trusted_proxies"]

    def test_putting_back_what_runs_clears_it(self, api):
        c, cfg = api()
        running = cfg.get("network", "http_port")
        c.patch("/api/system/config", json={"network": {"http_port": running + 1}})
        assert _waiting(c) == ["network.http_port"]
        answer = c.patch("/api/system/config", json={"network": {"http_port": running}})
        assert answer.json()["restart_pending"] == []
        assert _waiting(c) == []

    def test_a_setting_that_applies_live_never_waits(self, api):
        c, _ = api()
        answer = c.patch("/api/system/config", json={"logging": {"level": "debug"}})
        assert answer.json()["restart_pending"] == []
        assert _waiting(c) == []

    def test_the_first_start_choosing_who_can_connect_is_not_waiting(self, api):
        # No choice saved yet: the start writes the install's default, and
        # this server runs with it.
        c, cfg = api(saved={"network": {"http_port": 8080}})
        assert cfg.get("network", listen.MODE_KEY) == "any"
        assert _waiting(c) == []
        assert c.get("/api/system/config").json()["_listen"]["restart_needed"] is False

    def test_a_setting_the_environment_holds_is_never_waiting(self, api):
        c, _ = api(saved={"network": {"http_port": 8080}}, OPENAVC_PORT="9001")
        assert _waiting(c) == []

    def test_who_can_connect_waits_the_same_way(self, api):
        c, _ = api()
        c.patch("/api/system/config", json={"network": {
            listen.MODE_KEY: "adapter", listen.ADAPTER_KEY: ETHERNET.identity(),
        }})
        body = c.get("/api/system/config").json()
        assert body["_restart"]["pending"] == [
            "network.accept_connections_from", "network.accept_connections_adapter",
        ]
        assert body["_listen"]["restart_needed"] is True

    def test_the_answer_sent_back_whole_is_not_saved(self, api, tmp_path):
        c, _ = api()
        c.patch("/api/system/config", json={"network": {"http_port": 9090}})
        body = c.get("/api/system/config").json()
        assert c.patch("/api/system/config", json={
            "network": body["network"], "_restart": body["_restart"],
        }).status_code == 200
        assert "_restart" not in json.loads((tmp_path / "system.json").read_text())
        assert _waiting(c) == ["network.http_port"]


class TestACertificateReplacedInPlace:
    """An uploaded certificate is written to the same two files every time,
    so a second one changes no setting: the server still serves the first
    until it restarts."""

    def _upload(self, c):
        from tests.test_tls_endpoints import _make_cert_key_pair

        cert_pem, key_pem = _make_cert_key_pair()
        return c.post("/api/system/tls/upload-cert", files={
            "cert": ("cert.pem", cert_pem, "application/x-pem-file"),
            "key": ("key.pem", key_pem, "application/x-pem-file"),
        })

    def test_replacing_the_files_this_server_serves_waits_for_the_restart(self, api, tmp_path):
        served = {
            "enabled": True, "auto_generate": False,
            "cert_file": str(tmp_path / "tls" / "user-cert.pem"),
            "key_file": str(tmp_path / "tls" / "user-key.pem"),
        }
        c, _ = api(saved={"tls": served})
        assert _waiting(c) == []
        assert self._upload(c).status_code == 200
        assert _waiting(c) == ["tls.cert_file", "tls.key_file"]

    def test_files_this_server_does_not_serve_wait_for_nothing(self, api):
        c, _ = api()
        assert self._upload(c).status_code == 200
        assert _waiting(c) == []
