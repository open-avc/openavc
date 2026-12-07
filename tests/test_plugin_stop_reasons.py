"""A plugin is told why it ends, by whichever door ended it.

A plugin whose ``stop()`` declares a ``reason`` is handed one of the words
in ``core/plugin_stop.py``; one that declares none is called as before. A
plugin that is not running when its project entry is switched off has no
instance to tell, so its class is told through
``on_switched_off_while_stopped``. Each case here goes through the door a
person or the platform uses (the Programmer's routes, the assistant's tools,
a project change, the loader's own paths), since what is checked is which
door gives which reason.

An invented plugin throughout.
"""

from __future__ import annotations

import asyncio
import errno
import json
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import plugin_installer, plugin_loader, project_changes
from openavc.core.plugin_catalogs import COMMUNITY
from openavc.core.plugin_loader import register_plugin_class
from openavc.core.plugin_stop import STOP_REASONS, call_stop
from openavc.core.plugin_test_harness import PluginTestHarness
from openavc.core.project_changes import ProjectNotAppliedError
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.main import app

PLUGIN_ID = "acme_widget"
OTHER_ID = "acme_gadget"
LOGGER = "openavc.core.plugin_loader"
CONFIG = {"host": "10.0.0.5", "level": 1}


def _info(plugin_id: str, name: str) -> dict[str, Any]:
    return {
        "id": plugin_id, "name": name, "version": "1.0.0", "author": "Acme",
        "description": "An invented plugin that keeps what it is told.",
        "category": "utility", "license": "MIT", "platforms": ["all"],
        "capabilities": [],
    }


class _AcmeWidget:
    PLUGIN_INFO = _info(PLUGIN_ID, "Acme Widget")
    CONFIG_SCHEMA = {
        "host": {"type": "string", "label": "Host"},
        "level": {"type": "integer", "label": "Level"},
    }

    #: Whether start() raises.
    fails = False
    #: Each reason stop() was handed, in order.
    stops: list[str | None] = []
    #: Each config the class was handed as switched off while stopped.
    told: list[dict[str, Any]] = []
    #: What the class hook does besides keeping the config.
    hook: str = ""

    async def start(self, api):
        if type(self).fails:
            raise RuntimeError("Acme Widget could not start.")
        self.api = api

    async def stop(self, reason=None):
        type(self).stops.append(reason)

    @classmethod
    async def on_switched_off_while_stopped(cls, config):
        cls.told.append(config)
        if cls.hook == "raise":
            raise RuntimeError("the hook broke")
        if cls.hook == "hang":
            await asyncio.sleep(3600)
        if cls.hook == "edit":
            config["host"] = "changed by the hook"


class _AcmeGadget:
    """A second plugin, for a change that is about something else."""

    PLUGIN_INFO = _info(OTHER_ID, "Acme Gadget")

    async def start(self, api):
        pass

    async def stop(self):
        pass


@pytest.fixture(autouse=True)
def _plugins():
    _AcmeWidget.fails = False
    _AcmeWidget.stops = []
    _AcmeWidget.told = []
    _AcmeWidget.hook = ""
    register_plugin_class(_AcmeWidget)
    register_plugin_class(_AcmeGadget)


@pytest.fixture
async def engine(tmp_path, monkeypatch):
    from openavc.core.engine import Engine

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(data))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    rest.set_engine(eng)
    plugin_routes.set_engine(eng)
    try:
        yield eng
    finally:
        rest.set_engine(None)
        plugin_routes.set_engine(None)
        await eng.plugin_loader.stop_all()


@pytest.fixture
async def client(engine):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        yield http


def _project(plugins: dict[str, PluginConfig]) -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={}, plugins=plugins,
    )


async def _load(engine, plugins: dict[str, PluginConfig]) -> None:
    """Load a project from its file, as a start or a reload does."""
    document = _project(plugins).model_dump(mode="json")
    engine.project_path.write_text(json.dumps(document), encoding="utf-8")
    await engine.reload_project()


async def _running(engine) -> None:
    """The plugin turned on in the project and running."""
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config=dict(CONFIG))})
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    _AcmeWidget.stops.clear()


async def _on_but_stopped(engine) -> None:
    """The plugin turned on in the project, its start failed."""
    _AcmeWidget.fails = True
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config=dict(CONFIG))})
    assert engine.project.plugins[PLUGIN_ID].enabled
    assert engine.plugin_loader.get_plugin_status(PLUGIN_ID) == "error"
    _AcmeWidget.stops.clear()


def _assistant() -> AIToolHandler:
    return AIToolHandler(MagicMock(), MagicMock(), MagicMock(emit=AsyncMock()))


def _turn_off(project) -> None:
    project.plugins[PLUGIN_ID].enabled = False


def _installed(tmp_path, monkeypatch) -> None:
    """The plugin's folder where the installer looks for it."""
    repo = tmp_path / "plugin_repo"
    (repo / PLUGIN_ID).mkdir(parents=True)
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")


# --- the reason each door gives a running plugin ---------------------------------


async def test_the_programmers_disable_is_switched_off(engine, client):
    await _running(engine)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/disable")

    assert reply.status_code == 200, reply.text
    assert _AcmeWidget.stops == ["switched_off"]
    assert _AcmeWidget.told == []


async def test_the_assistants_disable_is_switched_off(engine):
    await _running(engine)

    answer = await _assistant()._disable_plugin({"plugin_id": PLUGIN_ID})

    assert answer == {"status": "disabled", "plugin_id": PLUGIN_ID}
    assert _AcmeWidget.stops == ["switched_off"]
    assert _AcmeWidget.told == []


async def test_a_saved_project_that_turns_it_off_is_switched_off(engine):
    await _running(engine)
    edited = engine.project.model_copy(deep=True)
    edited.plugins[PLUGIN_ID].enabled = False

    await engine.apply_project(edited)

    assert _AcmeWidget.stops == ["switched_off"]


async def test_a_loaded_project_that_lists_it_off_is_switched_off(engine):
    await _running(engine)

    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=False, config=dict(CONFIG))})

    assert _AcmeWidget.stops == ["switched_off"]


async def test_removing_its_entry_is_not_in_project(engine, client):
    await _running(engine)

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}/config")

    assert reply.status_code == 200, reply.text
    assert _AcmeWidget.stops == ["not_in_project"]
    assert engine.plugin_loader.get_plugin_status(PLUGIN_ID) == "unknown"


async def test_a_loaded_project_that_does_not_list_it_is_not_in_project(engine):
    await _running(engine)

    await _load(engine, {})

    assert _AcmeWidget.stops == ["not_in_project"]


async def test_a_settings_save_that_restarts_it_is_settings(engine, client):
    await _running(engine)

    reply = await client.put(f"/api/plugins/{PLUGIN_ID}/config", json={**CONFIG, "level": 2})

    assert reply.status_code == 200, reply.text
    assert reply.json()["applied"] == "restarted"
    assert _AcmeWidget.stops == ["settings"]


async def test_an_update_is_update(engine, client, tmp_path, monkeypatch):
    await _running(engine)
    repo = tmp_path / "plugin_repo"
    (repo / PLUGIN_ID).mkdir(parents=True)
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)

    async def installed(plugin_id, file_url):
        (repo / plugin_id).mkdir()
        register_plugin_class(_AcmeWidget)
        return {"status": "installed", "plugin_id": plugin_id}

    monkeypatch.setattr(plugin_installer, "_do_install", installed)

    reply = await client.post(
        f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": COMMUNITY.file_url("acme.zip")},
    )

    assert reply.status_code == 200, reply.text
    assert reply.json()["restarted"] is True
    assert _AcmeWidget.stops == ["update"]


async def test_the_programmers_uninstall_is_removed(engine, client, tmp_path, monkeypatch):
    """Running with no entry in the project, so nothing refuses the removal."""
    await _load(engine, {})
    _installed(tmp_path, monkeypatch)
    assert await engine.plugin_loader.start_plugin(PLUGIN_ID, dict(CONFIG))

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}")

    assert reply.status_code == 200, reply.text
    assert _AcmeWidget.stops == ["removed"]
    assert engine.plugin_loader.get_plugin_status(PLUGIN_ID) == "unknown"


async def test_the_assistants_uninstall_is_removed(engine, tmp_path, monkeypatch):
    await _load(engine, {})
    _installed(tmp_path, monkeypatch)
    assert await engine.plugin_loader.start_plugin(PLUGIN_ID, dict(CONFIG))

    answer = await _assistant()._uninstall_plugin({"plugin_id": PLUGIN_ID})

    assert answer["status"] == "uninstalled"
    assert _AcmeWidget.stops == ["removed"]


async def test_an_uninstall_that_is_refused_stops_nothing(engine, client, tmp_path, monkeypatch):
    """The project has it turned on, so it may not go: it keeps running, and
    is never told it was removed."""
    await _running(engine)
    _installed(tmp_path, monkeypatch)

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}")
    answer = await _assistant()._uninstall_plugin({"plugin_id": PLUGIN_ID})

    assert reply.status_code == 422
    assert "Disable it before uninstalling" in answer["error"]
    assert _AcmeWidget.stops == []
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert (tmp_path / "plugin_repo" / PLUGIN_ID).is_dir()


async def test_the_server_stopping_is_server_stopping(engine):
    await _running(engine)

    await engine.plugin_loader.stop_all()

    assert _AcmeWidget.stops == ["server_stopping"]


async def test_callbacks_that_keep_failing_is_failures(engine):
    await _running(engine)
    api = engine.plugin_loader._apis[PLUGIN_ID]

    for _ in range(plugin_loader.MAX_CALLBACK_FAILURES):
        api._failure_reporter()
    for _ in range(10):
        await asyncio.sleep(0)

    assert _AcmeWidget.stops == ["failures"]
    assert not engine.plugin_loader.is_running(PLUGIN_ID)


async def test_its_own_failed_start_is_start_failed(engine):
    await _on_but_stopped(engine)
    _AcmeWidget.stops.clear()

    assert await engine.plugin_loader.start_plugin(PLUGIN_ID, dict(CONFIG)) is False

    assert _AcmeWidget.stops == ["start_failed"]


def test_every_reason_is_a_word_a_door_gives():
    """The list a plugin may compare with is the list the cases above cover."""
    assert STOP_REASONS == (
        "switched_off", "not_in_project", "removed", "settings", "update",
        "server_stopping", "failures", "start_failed",
    )


# --- how the reason is handed over ------------------------------------------------


class _Stops:
    def __init__(self):
        self.calls: list[Any] = []


async def test_a_stop_that_takes_no_reason_is_called_with_nothing():
    seen = _Stops()

    class Plain:
        async def stop(self):
            seen.calls.append("plain")

    class Anything:
        async def stop(self, **kwargs):
            seen.calls.append(kwargs)

    class KeywordOnly:
        async def stop(self, *, reason="unset"):
            seen.calls.append(reason)

    await call_stop(Plain(), "update")
    await call_stop(Anything(), "update")
    await call_stop(KeywordOnly(), "update")
    await call_stop(KeywordOnly(), None)

    assert seen.calls == ["plain", {}, "update", "unset"]


async def test_a_stand_in_stop_is_called_with_nothing():
    """A mock's signature takes everything; it declares no reason."""
    instance = MagicMock()
    instance.stop = AsyncMock()

    await call_stop(instance, "update")

    instance.stop.assert_awaited_once_with()


async def test_the_harness_hands_the_reason_it_is_given():
    harness = PluginTestHarness()
    plugin = _AcmeWidget()
    await harness.start_plugin(plugin)
    await harness.stop_plugin(plugin, "server_stopping")
    await harness.start_plugin(plugin)
    await harness.stop_plugin(plugin)

    assert _AcmeWidget.stops == ["server_stopping", None]
    with pytest.raises(ValueError, match="Unknown stop reason 'because'"):
        await harness.stop_plugin(plugin, "because")


async def test_the_harness_tells_a_class_it_was_switched_off_while_stopped():
    harness = PluginTestHarness()

    assert await harness.switch_off_while_stopped(_AcmeWidget, {"level": 3}) is True
    assert await harness.switch_off_while_stopped(_AcmeGadget, {"level": 3}) is False

    assert _AcmeWidget.told == [{"level": 3}]


# --- switched off while it is not running ------------------------------------------


async def test_the_programmers_disable_tells_a_stopped_plugins_class(engine, client):
    await _on_but_stopped(engine)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/disable")

    assert reply.status_code == 200, reply.text
    assert _AcmeWidget.told == [CONFIG]
    assert _AcmeWidget.stops == []


async def test_the_assistants_disable_tells_a_stopped_plugins_class(engine):
    await _on_but_stopped(engine)

    await _assistant()._disable_plugin({"plugin_id": PLUGIN_ID})

    assert _AcmeWidget.told == [CONFIG]


async def test_a_saved_project_that_turns_it_off_tells_a_stopped_plugins_class(engine):
    await _on_but_stopped(engine)
    edited = engine.project.model_copy(deep=True)
    edited.plugins[PLUGIN_ID].enabled = False

    await engine.apply_project(edited)

    assert _AcmeWidget.told == [CONFIG]


async def test_a_loaded_project_that_lists_it_off_tells_a_stopped_plugins_class(engine):
    await _on_but_stopped(engine)

    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=False, config={"host": "", "level": 9})})

    assert _AcmeWidget.told == [{"host": "", "level": 9}]


async def test_a_plugin_stopped_after_failures_is_told_when_switched_off(engine, client):
    await _running(engine)
    api = engine.plugin_loader._apis[PLUGIN_ID]
    for _ in range(plugin_loader.MAX_CALLBACK_FAILURES):
        api._failure_reporter()
    for _ in range(10):
        await asyncio.sleep(0)
    assert _AcmeWidget.stops == ["failures"]

    await client.post(f"/api/plugins/{PLUGIN_ID}/disable")

    assert _AcmeWidget.told == [CONFIG]
    assert _AcmeWidget.stops == ["failures"]


async def test_an_enable_that_fails_again_tells_nobody(engine, client):
    """Both enable doors save the entry turned off when the start fails.
    That records the failure; nobody switched the plugin off."""
    await _on_but_stopped(engine)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/enable")
    assert reply.json()["status"] == "error"
    assert engine.project.plugins[PLUGIN_ID].enabled is False

    await _on_but_stopped(engine)
    answer = await _assistant()._enable_plugin({"plugin_id": PLUGIN_ID})
    assert answer["status"] == "error"
    assert engine.project.plugins[PLUGIN_ID].enabled is False

    assert _AcmeWidget.told == []


async def test_a_plugin_already_off_is_not_told_again(engine):
    """A later change to the plugins, about another one, switches nothing off."""
    await _on_but_stopped(engine)
    await engine.apply_project_edit(_turn_off)
    assert len(_AcmeWidget.told) == 1

    def add_another(project):
        project.plugins[OTHER_ID] = PluginConfig(enabled=True, config={})

    await engine.apply_project_edit(add_another)
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=False, config=dict(CONFIG))})

    assert len(_AcmeWidget.told) == 1


async def test_a_stopped_plugin_the_project_drops_is_not_told(engine, client):
    await _on_but_stopped(engine)

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}/config")

    assert reply.status_code == 200, reply.text
    assert _AcmeWidget.told == []


async def test_a_change_that_is_undone_tells_the_class_once(engine, monkeypatch):
    """The undo puts the entry back and tries the start again; it tells
    nobody anything."""
    await _on_but_stopped(engine)

    async def full_disk(path, project):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(project_changes, "save_project_async", full_disk)

    with pytest.raises(ProjectNotAppliedError):
        await engine.apply_project_edit(_turn_off)

    assert engine.project.plugins[PLUGIN_ID].enabled is True
    assert len(_AcmeWidget.told) == 1
    assert _AcmeWidget.stops == ["start_failed"]


async def test_the_class_is_handed_a_copy_of_the_config(engine):
    await _on_but_stopped(engine)
    _AcmeWidget.hook = "edit"

    await engine.apply_project_edit(_turn_off)

    assert _AcmeWidget.told == [{"host": "changed by the hook", "level": 1}]
    assert engine.project.plugins[PLUGIN_ID].config == CONFIG


@pytest.mark.parametrize("hook, message", [
    ("raise", "Plugin 'acme_widget' on_switched_off_while_stopped() raised an exception"),
    ("hang", "Plugin 'acme_widget' on_switched_off_while_stopped() timed out after 0.05s"),
])
async def test_a_hook_that_breaks_is_logged_and_the_change_stands(
    engine, caplog, monkeypatch, hook, message,
):
    monkeypatch.setattr(plugin_loader, "PLUGIN_STOP_TIMEOUT", 0.05)
    await _on_but_stopped(engine)
    _AcmeWidget.hook = hook

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        await engine.apply_project_edit(_turn_off)

    assert engine.project.plugins[PLUGIN_ID].enabled is False
    assert message in [r.getMessage() for r in caplog.records if r.name == LOGGER]


async def test_a_hook_that_is_not_async_is_not_called(engine, caplog, monkeypatch):
    called = []
    monkeypatch.setattr(
        _AcmeWidget, "on_switched_off_while_stopped",
        classmethod(lambda cls, config: called.append(config)),
    )
    await _on_but_stopped(engine)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        await engine.apply_project_edit(_turn_off)

    assert called == []
    assert "on_switched_off_while_stopped() raised an exception" in caplog.text
    assert "must be an async method" in caplog.text
