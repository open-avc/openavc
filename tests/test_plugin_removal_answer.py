"""The plugin lists say whether each installed plugin may be uninstalled now.

Whether a plugin may be uninstalled is one rule, the installer's
(``plugin_installer.uninstall_refusal``): not while the project has it
enabled, not while a project device is on one of its drivers, and never when
it is part of the system. The Programmer's lists carry that rule's answer for
each installed plugin, as ``uninstall_refusal``, so its Uninstall is held back
by the sentence the uninstall itself would be refused with and keeps no rule
of its own. Each case is read from the real routes on a real engine.

An invented plugin and an invented driver throughout.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
import yaml

import openavc.system_config as system_config
from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.core import plugin_installer, system_plugins
from openavc.core.plugin_loader import register_plugin_class, unregister_plugin_class
from openavc.core.plugin_stop import FAILURES
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.drivers import driver_change, plugin_drivers
from openavc.main import app
from openavc.system_config import get_system_config

PLUGIN_ID = "acme_widget"
OTHER_ID = "acme_gadget"
DISPLAY = "acme_widget_display"


def _plugin_class(plugin_id: str, name: str) -> type:
    async def start(self, api):
        self.api = api

    async def stop(self):
        pass

    return type(name.replace(" ", ""), (), {
        "PLUGIN_INFO": {
            "id": plugin_id, "name": name, "version": "1.0.0", "author": "Acme",
            "description": "An invented plugin.", "category": "utility",
            "license": "MIT", "platforms": ["all"], "capabilities": [],
        },
        "start": start, "stop": stop,
    })


@pytest.fixture(autouse=True)
def _plugins():
    """Both plugins' classes registered, and gone with the test."""
    register_plugin_class(_plugin_class(PLUGIN_ID, "Acme Widget"))
    register_plugin_class(_plugin_class(OTHER_ID, "Acme Gadget"))
    yield
    for plugin_id in (PLUGIN_ID, OTHER_ID):
        plugin_drivers.release(plugin_id)
        unregister_plugin_class(plugin_id)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Both plugins' folders where the installer looks for them."""
    root = tmp_path / "plugin_repo"
    for plugin_id in (PLUGIN_ID, OTHER_ID):
        (root / plugin_id).mkdir(parents=True)
    monkeypatch.setattr(system_config, "PLUGIN_REPO_DIR", root)
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", root)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    return root


@pytest.fixture
async def engine(tmp_path, monkeypatch, repo):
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


async def _load(engine, plugins: dict[str, PluginConfig]) -> None:
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={}, plugins=plugins,
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()


async def _answers(client, plugin_id: str = PLUGIN_ID) -> list[str | None]:
    """What each of the three lists says of uninstalling ``plugin_id``: the
    Installed list, the plugin's own page, and Browse's installed list."""
    listed = (await client.get("/api/plugins")).json()["plugins"]
    page = (await client.get(f"/api/plugins/{plugin_id}")).json()
    browse = (await client.get("/api/plugins/installed")).json()["plugins"]
    return [
        next(p for p in listed if p["plugin_id"] == plugin_id).get("uninstall_refusal"),
        page.get("uninstall_refusal"),
        next(p for p in browse if p["id"] == plugin_id).get("uninstall_refusal"),
    ]


async def _refused(client, plugin_id: str = PLUGIN_ID) -> str:
    """What the uninstall itself is refused with."""
    reply = await client.delete(f"/api/plugins/{plugin_id}")
    assert reply.status_code == 422, reply.text
    return reply.json()["detail"]


async def test_a_plugin_that_may_be_uninstalled_carries_no_refusal(engine, client):
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=False, config={})})

    assert await _answers(client) == [None, None, None]
    assert await _answers(client, OTHER_ID) == [None, None, None]


async def test_one_the_project_has_enabled_says_to_disable_it_whether_or_not_it_runs(engine, client):
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={})})
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    running = await _answers(client)

    await engine.plugin_loader.stop_plugin(PLUGIN_ID, FAILURES)
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    stopped = await _answers(client)

    sentence = await _refused(client)
    assert "Disable it before uninstalling" in sentence
    assert running == stopped == [sentence] * 3


async def test_the_answer_goes_once_it_is_disabled(engine, client):
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={})})
    assert (await _answers(client))[0]

    assert (await client.post(f"/api/plugins/{PLUGIN_ID}/disable")).status_code == 200

    assert await _answers(client) == [None, None, None]


async def test_one_that_is_part_of_the_system_says_so(engine, client, monkeypatch):
    section = get_system_config()._data.setdefault(system_plugins.SECTION, {})
    monkeypatch.setitem(section, system_plugins.KEY, [PLUGIN_ID])
    await _load(engine, {})

    assert await _answers(client) == [system_plugins.CANNOT_UNINSTALL] * 3
    assert await _refused(client) == system_plugins.CANNOT_UNINSTALL
    assert await _answers(client, OTHER_ID) == [None, None, None]


async def test_one_whose_driver_a_device_uses_names_the_device(engine, client, repo, monkeypatch):
    drivers = repo / PLUGIN_ID / plugin_drivers.FOLDER
    drivers.mkdir()
    (drivers / f"{DISPLAY}.avcdriver").write_text(yaml.safe_dump({
        "id": DISPLAY, "name": "Acme Widget Display", "manufacturer": "Acme",
        "category": "utility", "version": "1.0.0", "transport": "tcp",
        "commands": {"power_on": {"send": "PWR ON\\r"}},
    }), encoding="utf-8")
    assert plugin_drivers.load(PLUGIN_ID, repo / PLUGIN_ID) == [DISPLAY]
    await _load(engine, {})
    project = SimpleNamespace(devices=[SimpleNamespace(id="hall", name="Hall Display", driver=DISPLAY)])
    monkeypatch.setattr(driver_change, "_running_engine", lambda: SimpleNamespace(project=project))

    sentence = await _refused(client)

    assert "Hall Display" in sentence
    assert await _answers(client) == [sentence] * 3


async def test_a_plugin_that_is_not_installed_carries_none(engine, client):
    """The project names it and its folder is not here: there is nothing to
    uninstall, so the list says nothing of uninstalling it."""
    unregister_plugin_class(OTHER_ID)
    (plugin_installer.PLUGIN_REPO_DIR / OTHER_ID).rmdir()
    await _load(engine, {OTHER_ID: PluginConfig(enabled=True, config={})})

    listed = (await client.get("/api/plugins")).json()["plugins"]
    missing = next(p for p in listed if p["plugin_id"] == OTHER_ID)

    assert missing["status"] == "missing"
    assert "uninstall_refusal" not in missing


async def test_a_folder_no_plugin_could_have_is_listed_with_why_it_cannot_go(engine, client, repo):
    """Browse's installed list names every folder; one whose name is no
    plugin id is answered as the uninstall would answer it, and the list
    still loads."""
    (repo / "Not A Plugin").mkdir()
    await _load(engine, {})

    reply = await client.get("/api/plugins/installed")

    assert reply.status_code == 200, reply.text
    odd = next(p for p in reply.json()["plugins"] if p["id"] == "Not A Plugin")
    assert odd["uninstall_refusal"]
    with pytest.raises(ValueError) as refused:
        plugin_installer.uninstall_refusal("Not A Plugin", {})
    assert odd["uninstall_refusal"] == str(refused.value)


async def test_a_plugin_for_another_platform_is_disabled_then_uninstalled(engine, client, repo):
    """It cannot run here, and it is uninstalled like any other: held back
    while the project has it enabled, then gone from the list with its files."""
    unregister_plugin_class(PLUGIN_ID)
    elsewhere = _plugin_class(PLUGIN_ID, "Acme Widget")
    elsewhere.PLUGIN_INFO["platforms"] = ["no_such_platform"]
    register_plugin_class(elsewhere)
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={})})
    listed = (await client.get("/api/plugins")).json()["plugins"]
    mine = next(p for p in listed if p["plugin_id"] == PLUGIN_ID)
    assert (mine["status"], mine["compatible"], mine["enabled"]) == ("incompatible", False, True)
    assert "Disable it before uninstalling" in mine["uninstall_refusal"]

    assert (await client.post(f"/api/plugins/{PLUGIN_ID}/disable")).status_code == 200
    assert await _answers(client) == [None, None, None]
    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}")

    assert reply.status_code == 200, reply.text
    assert not (repo / PLUGIN_ID).exists()
    listed = (await client.get("/api/plugins")).json()["plugins"]
    assert [p for p in listed if p["plugin_id"] == PLUGIN_ID] == []
