"""Settings > Updates' automatic checks follow a save at once.

Whether the checks run and how often were read once, when they started, so
switching them off in Settings went on checking until the next restart, and
a new interval waited for it too, with nothing saying so.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.core.state_store import StateStore

from tests.helpers import SYSTEM_URL


@pytest.fixture
def saved_checks(tmp_path, monkeypatch):
    """A config in tmp_path the test can change as a save would."""
    from openavc.system_config import get_system_config, reset_system_config

    reset_system_config()
    cfg = get_system_config()
    cfg._data_dir = tmp_path
    cfg._file_path = tmp_path / "system.json"
    cfg.load()
    yield cfg
    reset_system_config()


@pytest.mark.asyncio
async def test_switching_the_checks_off_stops_them_now(saved_checks, tmp_path):
    from openavc.updater.manager import UpdateManager

    manager = UpdateManager(state_store=StateStore(), data_dir=tmp_path)
    await manager.start_auto_check()
    assert manager.checks_automatically
    saved_checks.set("updates", "check_enabled", False)
    await manager.checks_changed()
    assert not manager.checks_automatically


@pytest.mark.asyncio
async def test_switching_them_on_starts_them_now(saved_checks, tmp_path):
    from openavc.updater.manager import UpdateManager

    saved_checks.set("updates", "check_enabled", False)
    manager = UpdateManager(state_store=StateStore(), data_dir=tmp_path)
    await manager.start_auto_check()
    assert not manager.checks_automatically
    saved_checks.set("updates", "check_enabled", True)
    await manager.checks_changed()
    try:
        assert manager.checks_automatically
    finally:
        await manager.stop_auto_check()


@pytest.mark.asyncio
async def test_a_new_interval_is_kept_from_now(saved_checks, tmp_path):
    from openavc.updater.manager import UpdateManager

    manager = UpdateManager(state_store=StateStore(), data_dir=tmp_path)
    await manager.start_auto_check()
    first = manager._auto_check_task
    saved_checks.set("updates", "auto_check_interval_hours", 6)
    await manager.checks_changed()
    try:
        assert first.cancelled()
        assert manager.checks_automatically
    finally:
        await manager.stop_auto_check()


@pytest.fixture
def api(saved_checks, isolated_auth_config):
    from fastapi.testclient import TestClient

    from openavc.api import rest, ws
    from openavc.core.event_bus import EventBus
    from openavc.main import app

    engine = MagicMock()
    state = StateStore()
    state.set_event_bus(EventBus())
    engine.state = state
    engine.isc = None
    engine.cloud_agent = None
    engine.panel_devices = SimpleNamespace(list_devices=lambda: {"approved": []})
    engine.update_manager = SimpleNamespace(checks_changed=AsyncMock())
    rest.set_engine(engine)
    ws.set_engine(engine)
    yield TestClient(app, base_url=SYSTEM_URL), engine
    rest.set_engine(None)
    ws.set_engine(None)


@pytest.mark.parametrize("key,value", [
    ("check_enabled", False), ("auto_check_interval_hours", 6),
])
def test_a_save_of_either_tells_the_checks(api, key, value):
    client, engine = api
    answer = client.patch("/api/system/config", json={"updates": {key: value}})
    assert answer.status_code == 200, answer.text
    engine.update_manager.checks_changed.assert_awaited_once()


def test_a_save_of_anything_else_leaves_them_alone(api):
    client, engine = api
    client.patch("/api/system/config", json={"updates": {"channel": "beta"}})
    engine.update_manager.checks_changed.assert_not_awaited()
