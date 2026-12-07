"""A plugin whose code did not load, through the doors a person uses.

Its page offers what still works on it: an update when its catalog has a
newer version, Disable while the project turns it on, then Uninstall. Each is
driven through the real routes on a real engine and the real installer; only
the download is faked, writing an invented plugin's source. A plugin the
project named before it was installed, and whose code then did not load, is
listed as installed and not loaded, never as missing; and an import of a
project that uses one says so rather than asking for an install.
"""

from __future__ import annotations

import json
import sys

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.core import plugin_installer, plugin_outcome, plugin_update, project_library
from openavc.core.plugin_catalogs import COMMUNITY
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.main import app

PLUGIN_ID = "acme_widget"
URL = COMMUNITY.file_url(f"utility/{PLUGIN_ID}")
BROKEN_TEXT = "Acme Widget needs the acme_sdk package."


def _source(version: str, *, head: str = "") -> str:
    return (
        f"{head}\n"
        "class AcmeWidget:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{PLUGIN_ID}", "name": "Acme Widget", "version": "{version}",\n'
        '        "author": "Acme", "description": "An invented plugin.",\n'
        '        "category": "utility", "license": "MIT",\n'
        '        "platforms": ["all"], "capabilities": [],\n'
        "    }\n"
        "\n"
        "    async def start(self, api):\n"
        "        pass\n"
        "\n"
        "    async def stop(self):\n"
        "        pass\n"
    )


BROKEN = _source("1.0.0", head=f"raise ImportError({BROKEN_TEXT!r})")


class _Catalog:
    """The download: each install writes ``source`` as the plugin's file."""

    source = ""

    async def download(self, plugin_id, file_url, plugin_dir, install):
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / f"{plugin_id}_plugin.py").write_text(self.source, encoding="utf-8")

    async def check(self, plugin_id, catalog):
        return None


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "plugin_repo"
    repo.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    monkeypatch.setattr("openavc.system_config.PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(project_library, "_PLUGIN_REPO_DIR", repo)
    registry = dict(_PLUGIN_CLASS_REGISTRY)
    plugin_installer._plugin_op_locks.clear()
    yield repo
    plugin_installer._plugin_op_locks.clear()
    _PLUGIN_CLASS_REGISTRY.clear()
    _PLUGIN_CLASS_REGISTRY.update(registry)
    for name in [m for m in sys.modules if m.startswith(f"plugin_{PLUGIN_ID}")]:
        sys.modules.pop(name, None)


@pytest.fixture
def catalog(monkeypatch):
    fake = _Catalog()
    monkeypatch.setattr(plugin_installer, "_download_plugin", fake.download)
    monkeypatch.setattr(plugin_installer, "_plugin_catalog_check", fake.check)
    return fake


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


async def _project(engine, *, enabled: bool) -> None:
    """A project that uses the plugin, loaded."""
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={},
        plugins={PLUGIN_ID: PluginConfig(enabled=enabled, config={})},
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()


async def _listed(client) -> dict:
    reply = await client.get("/api/plugins")
    assert reply.status_code == 200, reply.text
    return next(p for p in reply.json()["plugins"] if p["plugin_id"] == PLUGIN_ID)


async def _browse_item(client) -> dict:
    reply = await client.get("/api/plugins/installed")
    return next(p for p in reply.json()["plugins"] if p["id"] == PLUGIN_ID)


async def _installed_broken(engine, catalog, *, enabled: bool) -> None:
    catalog.source = BROKEN
    assert (await plugin_installer.install_plugin(PLUGIN_ID, URL))["status"] == "load_failed"
    await _project(engine, enabled=enabled)


async def test_an_update_of_a_plugin_that_did_not_load_is_offered_and_then_it_runs(engine, client, catalog):
    await _installed_broken(engine, catalog, enabled=True)
    assert (await _listed(client))["status"] == "load_failed"
    browse = await _browse_item(client)
    assert (browse["status"], browse["version"], browse["name"]) == ("load_failed", "1.0.0", "Acme Widget")

    catalog.source = _source("2.0.0")
    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": URL})

    assert reply.status_code == 200, reply.text
    assert reply.json()["status"] == "installed"
    listed = await _listed(client)
    assert (listed["status"], listed["version"], listed["enabled"]) == ("stopped", "2.0.0", True)
    browse = await _browse_item(client)
    assert (browse["status"], browse["version"]) == ("loaded", "2.0.0")
    assert (await client.post(f"/api/plugins/{PLUGIN_ID}/enable")).status_code == 200
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_disable_then_uninstall_takes_a_plugin_that_did_not_load_away(engine, client, catalog, repo):
    await _installed_broken(engine, catalog, enabled=True)
    assert (await _listed(client))["enabled"] is True

    refused = await client.delete(f"/api/plugins/{PLUGIN_ID}")
    assert refused.status_code == 422
    assert "Disable it before uninstalling" in refused.json()["detail"]

    assert (await client.post(f"/api/plugins/{PLUGIN_ID}/disable")).status_code == 200
    assert (await _listed(client))["enabled"] is False
    reply = await client.delete(f"/api/plugins/{PLUGIN_ID}")

    assert reply.status_code == 200, reply.text
    assert not (repo / PLUGIN_ID).exists()
    assert PLUGIN_ID not in engine.project.plugins
    plugins = (await client.get("/api/plugins")).json()["plugins"]
    assert [p for p in plugins if p["plugin_id"] == PLUGIN_ID] == []


async def test_enabling_a_plugin_that_did_not_load_is_refused_with_why(engine, client, catalog):
    await _installed_broken(engine, catalog, enabled=False)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/enable")

    assert reply.status_code == 409
    assert BROKEN_TEXT in reply.json()["detail"]
    assert not engine.project.plugins[PLUGIN_ID].enabled


async def test_a_missing_plugin_installed_with_code_that_does_not_load_is_no_longer_missing(engine, client, catalog):
    await _project(engine, enabled=True)
    assert (await _listed(client))["status"] == "missing"

    catalog.source = BROKEN
    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": URL})
    assert reply.status_code == 200, reply.text

    listed = await _listed(client)
    assert listed["status"] == "load_failed"
    assert BROKEN_TEXT in listed["error"]
    detail = (await client.get(f"/api/plugins/{PLUGIN_ID}")).json()
    assert detail["status"] == "load_failed"
    status, sentence = engine.plugin_loader.why_not_running(PLUGIN_ID, for_cloud=False)
    assert status == "load_failed" and BROKEN_TEXT in sentence


async def test_an_import_says_a_plugin_installed_here_did_not_load_rather_than_install_it(
    engine, catalog, tmp_path, monkeypatch,
):
    catalog.source = BROKEN
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    monkeypatch.setattr(project_library, "_lib_dir", lambda: tmp_path / "library")
    project = ProjectConfig(
        project=ProjectMeta(id="hall", name="Hall"), devices=[], connections={},
        plugins={PLUGIN_ID: PluginConfig(enabled=True, config={})},
    )

    answer = project_library.import_project(
        json.dumps(project.model_dump(mode="json")).encode(), "hall.avc",
    )

    assert answer["missing_plugins"] == []
    assert answer["warnings"] == [
        f"Plugin '{PLUGIN_ID}' is installed on this system but did not load. Check the Plugins page.",
    ]


async def test_a_plugin_part_of_the_system_that_did_not_load_says_so(engine, client, catalog, monkeypatch):
    from openavc.core import system_plugins
    from openavc.system_config import get_system_config

    await _installed_broken(engine, catalog, enabled=False)
    section = get_system_config()._data.setdefault(system_plugins.SECTION, {})
    monkeypatch.setitem(section, system_plugins.KEY, [PLUGIN_ID])

    assert (await _listed(client))["part_of_system"] is True


def test_a_plugin_folder_that_cannot_be_read_never_stops_the_start(tmp_path, monkeypatch):
    not_a_folder = tmp_path / "plugin_repo"
    not_a_folder.write_text("", encoding="utf-8")
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", not_a_folder)

    plugin_update.restore_interrupted()

    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", tmp_path / "absent")
    plugin_update.restore_interrupted()
    assert plugin_outcome.LOAD_FAILED == "load_failed"
