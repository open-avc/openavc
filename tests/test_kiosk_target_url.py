"""Settings' Target URL for the Pi's kiosk screen: empty is this system's
own panel, wherever the server serves it (the screen launcher opens it at the
address the server recorded; tests/test_panel_kiosk.py runs the launcher)."""

import json

from openavc.system_config import SystemConfig, get_system_config, reset_system_config

from tests.helpers import SYSTEM_URL


class TestTheSavedValue:
    def _config(self, tmp_path, saved=None):
        if saved is not None:
            (tmp_path / "system.json").write_text(json.dumps(saved), encoding="utf-8")
        cfg = SystemConfig()
        cfg._data_dir = tmp_path
        cfg._file_path = tmp_path / "system.json"
        cfg.load()
        return cfg

    def _written(self, tmp_path):
        return json.loads((tmp_path / "system.json").read_text(encoding="utf-8"))

    def test_the_default_is_empty(self, tmp_path):
        assert self._config(tmp_path).get("kiosk", "target_url") == ""

    def test_the_address_settings_saved_unchosen_reads_as_empty(self, tmp_path):
        """Every save wrote the former default into system.json, chosen or not."""
        cfg = self._config(
            tmp_path, {"kiosk": {"enabled": True, "target_url": "http://localhost:8080/panel"}},
        )

        assert cfg.get("kiosk", "target_url") == ""
        assert cfg.stored("kiosk", "target_url") == ""
        cfg.save()
        assert self._written(tmp_path)["kiosk"] == {"enabled": True, "cursor_visible": False}

    def test_an_empty_one_is_left_out_of_the_file(self, tmp_path):
        """A release before this one opens its panel for a missing Target URL
        and no page at all for an empty one, so a rollback finds it missing."""
        cfg = self._config(tmp_path, {"kiosk": {"target_url": "http://localhost:8091/panel"}})
        cfg.set("kiosk", "target_url", "")
        cfg.save()

        assert "target_url" not in self._written(tmp_path)["kiosk"]
        assert cfg.get("kiosk", "target_url") == ""
        assert self._config(tmp_path).get("kiosk", "target_url") == ""

    def test_a_chosen_address_is_kept_and_written(self, tmp_path):
        chosen = "http://localhost:8085/panel?page=lobby"
        cfg = self._config(tmp_path, {"kiosk": {"target_url": chosen}})

        assert cfg.get("kiosk", "target_url") == chosen
        cfg.save()
        assert self._written(tmp_path)["kiosk"]["target_url"] == chosen


def test_settings_save_an_empty_target_url_out_of_the_file(tmp_path, isolated_auth_config):
    """Through the route Settings saves with: the field cleared reads back
    empty, and system.json has no Target URL for an earlier release to read."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from fastapi.testclient import TestClient

    from openavc.api import rest, ws
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.main import app

    (tmp_path / "system.json").write_text(
        json.dumps({"kiosk": {"enabled": True, "target_url": "http://localhost:8091/panel"}}),
        encoding="utf-8",
    )
    reset_system_config()
    cfg = get_system_config()
    cfg._data_dir = tmp_path
    cfg._file_path = tmp_path / "system.json"
    cfg.load()
    engine = MagicMock()
    engine.state = StateStore()
    engine.state.set_event_bus(EventBus())
    engine.isc = None
    engine.cloud_agent = None
    engine.panel_devices = SimpleNamespace(list_devices=lambda: {"approved": []})
    engine.update_manager = SimpleNamespace(checks_changed=AsyncMock())
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        client = TestClient(app, base_url=SYSTEM_URL)
        answer = client.patch("/api/system/config", json={"kiosk": {"target_url": ""}})
        assert answer.status_code == 200, answer.text
        assert client.get("/api/system/config").json()["kiosk"]["target_url"] == ""
        written = json.loads((tmp_path / "system.json").read_text(encoding="utf-8"))
        assert written["kiosk"] == {"enabled": True, "cursor_visible": False}
    finally:
        rest.set_engine(None)
        ws.set_engine(None)
        reset_system_config()
