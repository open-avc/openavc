"""Turning a plugin on, from the Programmer's Enable and the assistant's
``enable_plugin``.

Both doors make the project change first, and its reconcile starts the
plugin (``core/plugin_enable.py``). So ``start()`` runs inside the change,
with the plugin's entry already in the project: what it saves there is kept,
a change that is refused or cannot be saved leaves nothing running, and a
start that fails leaves the entry saved turned off with its settings.

Each case runs through both doors on a real engine, with an invented plugin.
"""

from __future__ import annotations

import errno
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import project_changes
from openavc.core.installed_equipment import InstalledEquipmentError
from openavc.core.plugin_loader import register_plugin_class
from openavc.core.project_changes import ProjectNotAppliedError
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.main import app

PLUGIN_ID = "acme_widget"
DEFAULTS = {"host": "192.0.2.10"}
REFUSAL = "This change would move the product's own hardware."


class _AcmeWidget:
    PLUGIN_INFO = {
        "id": PLUGIN_ID, "name": "Acme Widget", "version": "1.0.0", "author": "Acme",
        "description": "An invented plugin that notes its first start in its settings.",
        "category": "utility", "license": "MIT", "platforms": ["all"], "capabilities": [],
    }
    CONFIG_SCHEMA = {
        "host": {"type": "string", "label": "Host", "default": DEFAULTS["host"]},
    }

    #: Whether start() raises.
    fails = False
    #: For each start: whether a project change held the reload lock, whether
    #: the platform was running a change's hooks, and whether the project had
    #: the plugin's entry.
    starts: list[tuple[bool, bool, bool]] = []
    engine = None

    async def start(self, api):
        cls = type(self)
        engine = cls.engine
        cls.starts.append((
            engine._reload_lock.locked(), engine._hook_runs > 0, PLUGIN_ID in engine.project.plugins,
        ))
        if not api.config.get("set_up"):
            await api.save_config({**api.config, "set_up": True})
        if cls.fails:
            raise RuntimeError("Acme Widget could not start.")

    async def stop(self):
        pass


@pytest.fixture(autouse=True)
def _plugin():
    _AcmeWidget.fails = False
    _AcmeWidget.starts = []
    register_plugin_class(_AcmeWidget)


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(data))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    # What a plugin saves goes to the project, as the engine's start wires it.
    eng.plugin_loader.set_save_config_fn(eng._save_plugin_config)
    _AcmeWidget.engine = eng
    rest.set_engine(eng)
    plugin_routes.set_engine(eng)
    try:
        yield eng
    finally:
        rest.set_engine(None)
        plugin_routes.set_engine(None)
        _AcmeWidget.engine = None
        await eng.plugin_loader.stop_all()


@pytest.fixture
async def client(engine):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        yield http


@pytest.fixture(params=["programmer", "assistant"])
def enable(request, client):
    """Turn the plugin on through one of the two doors. Answers what both
    say the same way: the status, and the refusal when there was one."""

    async def programmer() -> dict[str, Any]:
        reply = await client.post(f"/api/plugins/{PLUGIN_ID}/enable")
        answer = reply.json()
        if reply.status_code != 200:
            return {"status": answer.get("code"), "error": answer.get("detail")}
        return answer

    async def assistant() -> dict[str, Any]:
        handler = AIToolHandler(MagicMock(), MagicMock(), MagicMock(emit=AsyncMock()))
        try:
            answer = await handler._run_tool(
                "enable_plugin", handler._enable_plugin, {"plugin_id": PLUGIN_ID},
            )
        except ProjectNotAppliedError:
            return {"status": "not_applied"}
        return {"status": "refused", **answer} if "status" not in answer else answer

    return {"programmer": programmer, "assistant": assistant}[request.param]


async def _load(engine, plugins: dict[str, PluginConfig]) -> None:
    """Load a project from its file, as a start or a reload does."""
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={}, plugins=plugins,
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()


async def _saves_landed(engine) -> None:
    """Wait for what the plugin saved while the change ran: it is written
    right after that change."""
    if engine._bookkeeping_task is not None:
        await engine._bookkeeping_task


def _on_disk(engine) -> dict[str, Any]:
    document = json.loads(engine.project_path.read_text(encoding="utf-8"))
    return document["plugins"]


async def test_a_first_enable_keeps_what_the_plugin_saves_in_start(engine, enable):
    await _load(engine, {})

    answer = await enable()
    await _saves_landed(engine)

    assert answer["status"] == "enabled"
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    kept = {"enabled": True, "config": {**DEFAULTS, "set_up": True}}
    assert engine.project.plugins[PLUGIN_ID].model_dump() == kept
    assert _on_disk(engine)[PLUGIN_ID] == kept
    assert engine.plugin_loader.get_running_config(PLUGIN_ID) == kept["config"]


async def test_start_runs_inside_the_change_with_its_entry_in_the_project(engine, enable):
    await _load(engine, {})

    await enable()

    assert _AcmeWidget.starts == [(True, True, True)]


async def test_a_plugin_turned_off_is_started_inside_the_change(engine, enable):
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=False, config={"host": "10.0.0.5", "set_up": True})})

    answer = await enable()

    assert answer["status"] == "enabled"
    assert answer["config"] == {"host": "10.0.0.5", "set_up": True}
    assert _AcmeWidget.starts == [(True, True, True)]
    assert _on_disk(engine)[PLUGIN_ID] == {"enabled": True, "config": {"host": "10.0.0.5", "set_up": True}}


async def test_an_entry_already_on_whose_plugin_is_not_running_is_started(engine, enable):
    """A start that failed when the project loaded leaves the entry on. The
    change Enable makes then alters nothing in the project, and still starts
    the plugin."""
    _AcmeWidget.fails = True
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={"host": "10.0.0.5", "set_up": True})})
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    _AcmeWidget.fails = False
    _AcmeWidget.starts.clear()

    answer = await enable()

    assert answer["status"] == "enabled"
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert _AcmeWidget.starts == [(True, True, True)]


async def test_a_plugin_already_running_is_left_alone(engine, enable):
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={"host": "10.0.0.5", "set_up": True})})
    _AcmeWidget.starts.clear()

    answer = await enable()

    assert answer["status"] == "enabled"
    assert _AcmeWidget.starts == []


async def test_a_first_enable_whose_start_fails_leaves_the_entry_off(engine, enable):
    """The entry is saved turned off, so the next start of the server does
    not try the plugin again, and it keeps the settings it was given and the
    ones the plugin saved before it failed."""
    await _load(engine, {})
    _AcmeWidget.fails = True

    answer = await enable()
    await _saves_landed(engine)

    assert answer["status"] == "error"
    assert "not_running" not in answer
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    assert engine.plugin_loader.get_plugin_status(PLUGIN_ID) == "error"
    kept = {"enabled": False, "config": {**DEFAULTS, "set_up": True}}
    assert engine.project.plugins[PLUGIN_ID].model_dump() == kept
    assert _on_disk(engine)[PLUGIN_ID] == kept


async def test_a_change_that_is_refused_starts_nothing(engine, enable, monkeypatch):
    await _load(engine, {})

    def refuse(current, proposed, *, reassigned=None):
        raise InstalledEquipmentError(REFUSAL)

    monkeypatch.setattr(engine.installed_equipment, "validate_edit", refuse)

    answer = await enable()

    assert answer["status"] == "refused"
    assert answer["error"] == REFUSAL
    assert _AcmeWidget.starts == []
    assert PLUGIN_ID not in engine.project.plugins
    assert PLUGIN_ID not in _on_disk(engine)


async def test_a_change_that_cannot_be_saved_leaves_nothing_running(engine, enable, monkeypatch):
    """The plugin was started inside the change; undoing the change stops it."""
    await _load(engine, {})

    async def full_disk(path, project):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(project_changes, "save_project_async", full_disk)

    answer = await enable()

    assert answer["status"] == "not_applied"
    assert len(_AcmeWidget.starts) == 1
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    assert PLUGIN_ID not in engine.project.plugins
    assert PLUGIN_ID not in _on_disk(engine)
