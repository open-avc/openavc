"""A plugin the system's installer names as part of the system stays with it.

``system.json`` may list plugin ids under ``plugins.part_of_system``. A plugin
on the list cannot be uninstalled by any door, is not installed over by any
plugin catalog, is updated only from the catalog it came from (none, when its
folder records none; tests/test_plugin_catalogs.py has the one that does), and
keeps its project entry when a project that does not list it replaces the
running one. It is still enabled,
disabled and dropped from a project like any other, and nothing that edits
the system's settings can change the list. Each case goes through the door a
person or the platform uses.

An invented plugin throughout.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.api.system_plugins import refuse_list_change
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import plugin_installer, project_replace, system_plugins
from openavc.core.plugin_loader import register_plugin_class
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.core.project_update import MigrationNotes
from openavc.main import app
from openavc.system_config import get_system_config

PLUGIN_ID = "acme_widget"
OTHER_ID = "acme_gadget"
CONFIG = {"level": 4}


def _plugin_class(plugin_id: str, name: str) -> type:
    async def start(self, api):
        self.api = api

    async def stop(self):
        type(self).stops += 1

    return type(name.replace(" ", ""), (), {
        "PLUGIN_INFO": {
            "id": plugin_id, "name": name, "version": "1.0.0", "author": "Acme",
            "description": "An invented plugin.", "category": "utility",
            "license": "MIT", "platforms": ["all"], "capabilities": [],
        },
        "stops": 0, "start": start, "stop": stop,
    })


AcmeWidget = _plugin_class(PLUGIN_ID, "Acme Widget")
AcmeGadget = _plugin_class(OTHER_ID, "Acme Gadget")


@pytest.fixture(autouse=True)
def _plugins(monkeypatch):
    """Both installed; the widget is the one the installer named."""
    AcmeWidget.stops = 0
    register_plugin_class(AcmeWidget)
    register_plugin_class(AcmeGadget)
    section = get_system_config()._data.setdefault(system_plugins.SECTION, {})
    monkeypatch.setitem(section, system_plugins.KEY, [PLUGIN_ID])


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Both plugins' folders where the installer looks for them."""
    root = tmp_path / "plugin_repo"
    for plugin_id in (PLUGIN_ID, OTHER_ID):
        (root / plugin_id).mkdir(parents=True)
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", root)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    return root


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


def _project(plugins: dict[str, PluginConfig], name: str = "Hall") -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="p1", name=name), devices=[], connections={}, plugins=plugins,
    )


async def _load(engine, plugins: dict[str, PluginConfig]) -> None:
    document = _project(plugins).model_dump(mode="json")
    engine.project_path.write_text(json.dumps(document), encoding="utf-8")
    await engine.reload_project()


def _both(enabled: bool) -> dict[str, PluginConfig]:
    return {
        PLUGIN_ID: PluginConfig(enabled=enabled, config=dict(CONFIG)),
        OTHER_ID: PluginConfig(enabled=enabled, config={}),
    }


def _assistant() -> AIToolHandler:
    return AIToolHandler(MagicMock(), MagicMock(), MagicMock(emit=AsyncMock()))


# --- what the list is ----------------------------------------------------------------


def test_the_list_is_read_from_the_systems_settings(monkeypatch):
    assert system_plugins.part_of_system() == frozenset({PLUGIN_ID})
    assert system_plugins.is_part_of_system(PLUGIN_ID)
    assert not system_plugins.is_part_of_system(OTHER_ID)
    section = get_system_config()._data[system_plugins.SECTION]
    monkeypatch.setitem(section, system_plugins.KEY, "acme_widget")
    assert system_plugins.part_of_system() == frozenset()


def test_a_system_with_no_list_has_none():
    from openavc.system_config import DEFAULTS

    assert DEFAULTS[system_plugins.SECTION][system_plugins.KEY] == []


# --- no door uninstalls it -------------------------------------------------------------


async def test_the_programmers_uninstall_is_refused_with_the_sentence(engine, client, repo):
    await _load(engine, _both(False))

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}")

    assert reply.status_code == 422
    assert reply.json()["detail"] == system_plugins.CANNOT_UNINSTALL
    assert (repo / PLUGIN_ID).is_dir()
    assert PLUGIN_ID in engine.project.plugins


async def test_the_assistants_uninstall_is_refused_with_the_sentence(engine, repo):
    await _load(engine, _both(False))

    answer = await _assistant()._uninstall_plugin({"plugin_id": PLUGIN_ID})

    assert answer == {"error": system_plugins.CANNOT_UNINSTALL}
    assert (repo / PLUGIN_ID).is_dir()
    assert PLUGIN_ID in engine.project.plugins


async def test_a_refused_uninstall_stops_nothing(engine, client, repo):
    """Running with no entry in the project, where only the list refuses."""
    await _load(engine, {})
    assert await engine.plugin_loader.start_plugin(PLUGIN_ID, {})

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}")

    assert reply.status_code == 422
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert AcmeWidget.stops == 0


async def test_another_plugin_is_uninstalled_as_before(engine, client, repo):
    await _load(engine, _both(False))

    reply = await client.delete(f"/api/plugins/{OTHER_ID}")

    assert reply.status_code == 200, reply.text
    assert not (repo / OTHER_ID).exists()
    assert OTHER_ID not in engine.project.plugins


async def test_a_refused_uninstall_of_an_enabled_plugin_says_to_disable_it(engine, client, repo):
    """The sentence reaches the Programmer, where only the log had it."""
    await _load(engine, _both(True))

    reply = await client.delete(f"/api/plugins/{OTHER_ID}")

    assert reply.status_code == 422
    assert "Disable it before uninstalling" in reply.json()["detail"]


# --- a catalog never replaces it --------------------------------------------------------


async def test_a_catalog_update_is_refused_before_anything_moves_or_stops(engine, client, repo):
    await _load(engine, _both(True))
    (repo / PLUGIN_ID / "marker.txt").write_text("the installed version", encoding="utf-8")

    reply = await client.post(
        f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": "https://example.invalid/acme"},
    )

    assert reply.status_code == 409
    assert reply.json()["detail"] == system_plugins.UPDATED_FROM_ITS_OWN_CATALOG
    assert (repo / PLUGIN_ID / "marker.txt").read_text(encoding="utf-8") == "the installed version"
    assert not list(repo.glob(".*update-bak"))
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert AcmeWidget.stops == 0


async def test_a_catalog_install_is_refused(engine, client, repo):
    """Its folder is gone; the catalog still may not put another plugin there."""
    (repo / PLUGIN_ID).rmdir()

    reply = await client.post(
        f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": "https://example.invalid/acme"},
    )
    answer = await _assistant()._install_plugin(
        {"plugin_id": PLUGIN_ID, "file_url": "https://example.invalid/acme"},
    )

    assert reply.status_code == 409
    assert reply.json()["detail"] == system_plugins.NOT_INSTALLED_FROM_A_CATALOG
    assert answer == {"error": system_plugins.NOT_INSTALLED_FROM_A_CATALOG}
    assert not (repo / PLUGIN_ID).exists()


# --- the list is the installer's -----------------------------------------------------------


async def test_the_settings_route_refuses_a_change_to_the_list(engine, client):
    for proposed in ([], [PLUGIN_ID, OTHER_ID]):
        reply = await client.patch(
            "/api/system/config", json={"plugins": {"part_of_system": proposed}},
        )
        assert reply.status_code == 409
        assert reply.json()["detail"] == system_plugins.LIST_IS_THE_INSTALLERS
    assert system_plugins.part_of_system() == frozenset({PLUGIN_ID})


async def test_the_list_sent_back_as_it_was_read_is_not_refused():
    """A client that sends the settings back as it read them changes nothing."""
    for body in (
        {"plugins": {"part_of_system": [PLUGIN_ID]}, "logging": {"level": "debug"}},
        {"logging": {"level": "debug"}},
        {"plugins": "not a section"},
        ["not", "an", "object"],
    ):
        await refuse_list_change(MagicMock(json=AsyncMock(return_value=body)))
    await refuse_list_change(MagicMock(json=AsyncMock(side_effect=ValueError("not JSON"))))


# --- what the Programmer and the assistant are told -------------------------------------------


async def test_it_is_listed_as_part_of_the_system(engine, client, repo):
    await _load(engine, _both(True))

    listed = {p["plugin_id"]: p for p in (await client.get("/api/plugins")).json()["plugins"]}
    detail = (await client.get(f"/api/plugins/{PLUGIN_ID}")).json()
    installed = {p["id"]: p for p in plugin_installer.list_installed_plugins()}

    assert listed[PLUGIN_ID]["part_of_system"] is True
    assert "part_of_system" not in listed[OTHER_ID]
    assert detail["part_of_system"] is True
    assert installed[PLUGIN_ID]["part_of_system"] is True
    assert "part_of_system" not in installed[OTHER_ID]
    for_the_assistant = {p["plugin_id"]: p for p in engine.plugin_loader.list_plugins(for_cloud=True)}
    assert for_the_assistant[PLUGIN_ID]["part_of_system"] is True


# --- a project that replaces the running one keeps its entry -----------------------------------


async def test_a_blank_project_keeps_its_entry_and_drops_the_others(engine):
    await _load(engine, _both(True))

    await engine.replace_with(project_replace.blank(_project({}, name="New")))

    assert engine.project.project.name == "New"
    assert engine.project.plugins[PLUGIN_ID] == PluginConfig(enabled=True, config=CONFIG)
    assert OTHER_ID not in engine.project.plugins
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert AcmeWidget.stops == 0
    on_disk = json.loads(engine.project_path.read_text(encoding="utf-8"))
    assert on_disk["plugins"][PLUGIN_ID] == {"enabled": True, "config": CONFIG}


async def test_a_pushed_project_keeps_its_entry(engine):
    await _load(engine, _both(False))

    await engine.replace_project(_project({}, name="Pushed"), MigrationNotes())

    assert engine.project.project.name == "Pushed"
    assert engine.project.plugins[PLUGIN_ID] == PluginConfig(enabled=False, config=CONFIG)
    assert OTHER_ID not in engine.project.plugins


async def test_the_project_file_reloaded_without_it_keeps_its_entry(engine):
    await _load(engine, _both(True))

    await _load(engine, {})

    assert engine.project.plugins[PLUGIN_ID] == PluginConfig(enabled=True, config=CONFIG)
    assert OTHER_ID not in engine.project.plugins
    assert AcmeWidget.stops == 0


async def test_a_project_that_lists_it_uses_its_own_entry(engine):
    await _load(engine, _both(True))

    await engine.replace_project(
        _project({PLUGIN_ID: PluginConfig(enabled=False, config={"level": 9})}), MigrationNotes(),
    )

    assert engine.project.plugins[PLUGIN_ID] == PluginConfig(enabled=False, config={"level": 9})
    assert not engine.plugin_loader.is_running(PLUGIN_ID)


async def test_the_first_project_at_a_start_gains_nothing(engine):
    """Nothing is running yet, so there is no entry to keep."""
    await _load(engine, {})

    assert engine.project.plugins == {}


async def test_its_entry_can_still_be_removed_from_a_project(engine, client):
    await _load(engine, _both(True))

    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}/config")

    assert reply.status_code == 200, reply.text
    assert PLUGIN_ID not in engine.project.plugins
    assert not engine.plugin_loader.is_running(PLUGIN_ID)


async def test_a_saved_edit_that_drops_its_entry_drops_it(engine):
    await _load(engine, _both(True))
    edited = engine.project.model_copy(deep=True)
    del edited.plugins[PLUGIN_ID]

    await engine.apply_project(edited)

    assert PLUGIN_ID not in engine.project.plugins


async def test_it_is_disabled_like_any_other(engine, client):
    await _load(engine, _both(True))

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/disable")

    assert reply.status_code == 200, reply.text
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    assert engine.project.plugins[PLUGIN_ID].enabled is False
