"""Plugins install from more than one catalog, each plugin from its own.

``core/plugin_catalogs.py`` holds the table. Browse lists every catalog's
plugins under its name. An install belongs to the catalog its address names:
its hashes come from that catalog's manifest, every request of it stays in
that catalog's repository, and the plugin's folder records the catalog. An
update comes from the recorded catalog and no other, so a plugin with the same
ID in another catalog never replaces an installed one. Each case goes through
the door a person or the platform uses, against both catalogs as GitHub would
serve them.

Whether an installed plugin has an update is one rule on the server
(core/plugin_updates.py), held here against the same catalogs, and so is
Browse's mark on a plugin for another system.

An invented plugin throughout.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import (
    bundled_plugins,
    plugin_browse,
    plugin_catalogs,
    plugin_installer,
    plugin_loader,
    plugin_outcome,
    project_library,
    system_plugins,
    whole_project,
)
from openavc.core.plugin_catalogs import CATALOGS, COMMUNITY, OPENAVC, RECORD
from openavc.core.plugin_import import purge_plugin_modules
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.main import app
from openavc.system_config import get_system_config
from openavc.utils.version_rule import read_version
from openavc.version import __version__

PLUGIN_ID = "acme_widget"
OTHER_ID = "acme_gadget"


def _source(plugin_id: str, version: str, name: str) -> str:
    return (
        "class ThePlugin:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{plugin_id}",\n'
        f'        "name": "{name}",\n'
        f'        "version": "{version}",\n'
        '        "author": "Acme",\n'
        '        "description": "An invented plugin.",\n'
        '        "category": "utility",\n'
        '        "license": "MIT",\n'
        '        "platforms": ["all"],\n'
        '        "capabilities": [],\n'
        "    }\n"
        "    async def start(self, api):\n"
        "        self.api = api\n"
        "    async def stop(self):\n"
        "        pass\n"
    )


class FakeGitHub:
    """Both catalog repositories as GitHub serves them: each one's
    ``index.json`` and ``manifest.json``, its folders through the contents
    API, and its files raw."""

    def __init__(self) -> None:
        self.files: dict[str, dict[str, bytes]] = {c.owner_repo: {} for c in CATALOGS}
        self.listed: dict[str, dict[str, dict]] = {c.owner_repo: {} for c in CATALOGS}
        self.unreachable: set[str] = set()
        self.requested: list[str] = []
        #: A listing entry's download address, replaced: {listed address: served address}.
        self.readdressed: dict[str, str] = {}

    def publish(self, catalog, plugin_id: str, version: str = "1.0.0", name: str = "") -> str:
        """List ``plugin_id`` in ``catalog`` at ``version``; its address."""
        folder = f"utility/{plugin_id}"
        repo = self.files[catalog.owner_repo]
        for path in [p for p in repo if p.startswith(f"{folder}/")]:
            del repo[path]
        name = name or plugin_id.replace("_", " ").title()
        repo[f"{folder}/{plugin_id}_plugin.py"] = _source(plugin_id, version, name).encode()
        repo[f"{folder}/README.md"] = f"# {name}\n".encode()
        self.listed[catalog.owner_repo][plugin_id] = {
            "id": plugin_id, "name": name, "file": folder, "format": "directory",
            "category": "utility", "version": version, "author": "Acme", "license": "MIT",
            "platforms": ["all"], "capabilities": [], "verified": True,
            "description": "An invented plugin.",
        }
        return catalog.file_url(folder)

    def alter(self, catalog, path: str, content: bytes) -> None:
        """Serve other bytes for ``path`` than the manifest hashes."""
        self._altered = {**getattr(self, "_altered", {}), (catalog.owner_repo, path): content}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requested.append(url)
        for catalog in CATALOGS:
            if catalog.owner_repo in self.unreachable and catalog.owner_repo in url:
                raise httpx.ConnectError("no route to host")
            if url.startswith(f"{catalog.raw_url}/"):
                return self._raw(catalog, url[len(catalog.raw_url) + 1:])
            if url.startswith(f"{catalog.contents_url}/"):
                return self._listing(catalog, url[len(catalog.contents_url) + 1:].split("?")[0])
        return httpx.Response(404)

    def _raw(self, catalog, path: str) -> httpx.Response:
        repo = self.files[catalog.owner_repo]
        if path == "index.json":
            return httpx.Response(200, json={"plugins": list(self.listed[catalog.owner_repo].values())})
        if path == "manifest.json":
            return httpx.Response(200, json={"plugins": {
                plugin_id: {"files": {
                    p: hashlib.sha256(content).hexdigest()
                    for p, content in repo.items() if p.startswith(f"{entry['file']}/")
                }}
                for plugin_id, entry in self.listed[catalog.owner_repo].items()
            }})
        if path not in repo:
            return httpx.Response(404)
        altered = getattr(self, "_altered", {}).get((catalog.owner_repo, path))
        return httpx.Response(200, content=altered if altered is not None else repo[path])

    def _listing(self, catalog, folder: str) -> httpx.Response:
        entries: dict[str, dict] = {}
        for path in self.files[catalog.owner_repo]:
            if not path.startswith(f"{folder}/"):
                continue
            name, _, below = path[len(folder) + 1:].partition("/")
            if below:
                entries[name] = {"name": name, "type": "dir"}
            else:
                address = catalog.file_url(path)
                entries[name] = {
                    "name": name, "type": "file",
                    "download_url": self.readdressed.get(address, address),
                }
        return httpx.Response(200, json=list(entries.values()))


@pytest.fixture
def github(monkeypatch):
    """Both catalogs, empty, in place of the internet."""
    fake = FakeGitHub()

    def client(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(fake.handler), **kwargs)

    monkeypatch.setattr(plugin_installer, "internet_client", client)
    monkeypatch.setattr(plugin_browse, "internet_client", client)
    monkeypatch.setattr(plugin_browse, "_caches", {
        catalog.id: plugin_browse.CatalogIndexCache(catalog) for catalog in CATALOGS
    })
    return fake


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """An empty ``plugin_repo``, and the registry as it was afterwards."""
    root = tmp_path / "plugin_repo"
    root.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", root)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    monkeypatch.setattr(project_library, "_PLUGIN_REPO_DIR", root)
    registry_before = dict(plugin_installer._PLUGIN_CLASS_REGISTRY)
    plugin_installer._plugin_op_locks.clear()
    yield root
    plugin_installer._plugin_op_locks.clear()
    for plugin_id in (PLUGIN_ID, OTHER_ID):
        purge_plugin_modules(f"plugin_{plugin_id}")
    plugin_installer._PLUGIN_CLASS_REGISTRY.clear()
    plugin_installer._PLUGIN_CLASS_REGISTRY.update(registry_before)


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


@pytest.fixture
def part_of_system(monkeypatch):
    """The widget is one the system's installer named."""
    section = get_system_config()._data.setdefault(system_plugins.SECTION, {})
    monkeypatch.setitem(section, system_plugins.KEY, [PLUGIN_ID])


async def _load(engine, plugins: dict[str, PluginConfig]) -> None:
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={}, plugins=plugins,
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()


def _assistant() -> AIToolHandler:
    return AIToolHandler(MagicMock(), MagicMock(), MagicMock(emit=AsyncMock()))


def _version(plugin_id: str = PLUGIN_ID) -> str:
    installed = {p["id"]: p for p in plugin_installer.list_installed_plugins()}
    return installed[plugin_id]["version"]


# --- the table ---------------------------------------------------------------------------


def test_each_catalog_has_its_own_id_and_repository():
    assert len({catalog.id for catalog in CATALOGS}) == len(CATALOGS) > 1
    assert len({catalog.owner_repo for catalog in CATALOGS}) == len(CATALOGS)
    assert all(plugin_catalogs.by_id(catalog.id) is catalog for catalog in CATALOGS)
    assert plugin_catalogs.by_id("acme") is None


def test_an_address_names_its_catalog():
    for catalog in CATALOGS:
        assert plugin_catalogs.of_url(catalog.file_url("utility/acme_widget")) is catalog
        assert plugin_catalogs.of_url(f"{catalog.contents_url}/utility?ref=main") is catalog


@pytest.mark.parametrize("url", [
    "https://raw.githubusercontent.com/acme/plugins/main/utility/acme_widget",
    # A repository whose name only starts with a catalog's.
    f"https://raw.githubusercontent.com/{COMMUNITY.owner_repo}-extra/main/utility/acme_widget",
    f"https://raw.githubusercontent.com/{OPENAVC.owner_repo}/other-branch/utility/acme_widget",
    f"http://raw.githubusercontent.com/{OPENAVC.owner_repo}/main/utility/acme_widget",
    "https://plugins.acme.test/utility/acme_widget",
])
def test_an_address_outside_every_catalog_is_refused_naming_them(url):
    with pytest.raises(ValueError) as refused:
        plugin_catalogs.of_url(url)
    assert str(refused.value).startswith("Plugin URL must")
    if "https" not in str(refused.value):
        assert all(catalog.owner_repo in str(refused.value) for catalog in CATALOGS)


def test_an_address_in_one_catalog_is_not_within_another():
    plugin_catalogs.require_within(OPENAVC, OPENAVC.file_url("utility/acme_widget"))
    with pytest.raises(ValueError, match=OPENAVC.owner_repo):
        plugin_catalogs.require_within(OPENAVC, COMMUNITY.file_url("utility/acme_widget"))


# --- Browse ---------------------------------------------------------------------------------


async def test_browse_lists_each_catalogs_plugins_under_its_name(github, client):
    github.publish(COMMUNITY, OTHER_ID)
    address = github.publish(OPENAVC, PLUGIN_ID)

    listing = (await client.get("/api/plugins/browse")).json()

    assert listing["error"] is None
    assert listing["catalogs"] == [
        {"id": c.id, "name": c.name, "description": c.description, "error": None} for c in CATALOGS
    ]
    listed = {p["id"]: p for p in listing["plugins"]}
    assert (listed[OTHER_ID]["catalog"], listed[OTHER_ID]["catalog_name"]) == (COMMUNITY.id, COMMUNITY.name)
    assert (listed[PLUGIN_ID]["catalog"], listed[PLUGIN_ID]["catalog_name"]) == (OPENAVC.id, OPENAVC.name)
    assert listed[PLUGIN_ID]["file_url"] == address
    # The assistant's browse is the same listing, with each installed plugin's update.
    assert await _assistant()._browse_community_plugins({}) == {**listing, "updates": []}


async def test_a_catalog_that_cannot_be_fetched_hides_none_of_anothers_plugins(github):
    github.publish(COMMUNITY, OTHER_ID)
    github.publish(OPENAVC, PLUGIN_ID)
    github.unreachable.add(OPENAVC.owner_repo)

    listing = await plugin_browse.browse_catalogs(force=True)

    assert [p["id"] for p in listing["plugins"]] == [OTHER_ID]
    errors = {c["id"]: c["error"] for c in listing["catalogs"]}
    assert errors[COMMUNITY.id] is None
    assert "no route to host" in errors[OPENAVC.id]
    assert listing["error"].startswith(f"{OPENAVC.name} catalog: ")


async def test_the_same_id_in_two_catalogs_is_listed_twice(github):
    github.publish(COMMUNITY, PLUGIN_ID, name="Community Widget")
    github.publish(OPENAVC, PLUGIN_ID, name="Acme Widget")

    listing = await plugin_browse.browse_catalogs(force=True)

    assert [(p["catalog"], p["name"]) for p in listing["plugins"]] == [
        (COMMUNITY.id, "Community Widget"), (OPENAVC.id, "Acme Widget"),
    ]


# --- an install belongs to its catalog ---------------------------------------------------------


async def test_an_install_is_checked_against_its_own_catalog_and_records_it(github, client, repo):
    github.publish(COMMUNITY, OTHER_ID)
    address = github.publish(OPENAVC, PLUGIN_ID)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})

    assert reply.status_code == 200, reply.text
    assert reply.json()["status"] == "installed"
    assert (repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py").is_file()
    assert (repo / PLUGIN_ID / RECORD).read_text(encoding="utf-8").strip() == OPENAVC.id
    assert OPENAVC.file_url("manifest.json") in github.requested
    assert not [url for url in github.requested if COMMUNITY.owner_repo in url]
    installed = {p["id"]: p for p in plugin_installer.list_installed_plugins()}
    assert installed[PLUGIN_ID]["catalog"] == OPENAVC.id
    assert installed[PLUGIN_ID]["catalog_name"] == OPENAVC.name


async def test_a_file_that_differs_from_its_catalogs_hash_stops_the_install(github, client, repo):
    address = github.publish(OPENAVC, PLUGIN_ID)
    github.alter(OPENAVC, f"utility/{PLUGIN_ID}/{PLUGIN_ID}_plugin.py", b"import os\n")

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})

    assert reply.status_code == 502
    assert reply.json()["detail"] == plugin_installer._PLUGIN_NOT_YET_INSTALLABLE
    assert not (repo / PLUGIN_ID).exists()


async def test_the_other_catalogs_hashes_do_not_vouch_for_a_plugin(github, client, repo):
    """The same ID and the same bytes in the other catalog, whose manifest
    would match: the install still asks only its own."""
    address = github.publish(OPENAVC, PLUGIN_ID)
    github.publish(COMMUNITY, PLUGIN_ID)
    altered = b"import os\n"
    github.alter(OPENAVC, f"utility/{PLUGIN_ID}/{PLUGIN_ID}_plugin.py", altered)
    github.files[COMMUNITY.owner_repo][f"utility/{PLUGIN_ID}/{PLUGIN_ID}_plugin.py"] = altered

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})

    assert reply.status_code == 502
    assert not (repo / PLUGIN_ID).exists()


async def test_a_listed_file_in_another_catalog_stops_the_install(github, client, repo):
    """The folder listing names a download in the other catalog's repository."""
    address = github.publish(OPENAVC, PLUGIN_ID)
    github.publish(COMMUNITY, PLUGIN_ID)
    path = f"utility/{PLUGIN_ID}/{PLUGIN_ID}_plugin.py"
    github.readdressed[OPENAVC.file_url(path)] = COMMUNITY.file_url(path)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})

    assert reply.status_code == 400
    assert OPENAVC.owner_repo in reply.json()["detail"]
    assert COMMUNITY.file_url(path) not in github.requested
    assert not (repo / PLUGIN_ID).exists()


async def test_an_address_outside_every_catalog_installs_nothing(github, client, repo):
    reply = await client.post(
        f"/api/plugins/{PLUGIN_ID}/install",
        json={"file_url": "https://raw.githubusercontent.com/acme/plugins/main/utility/acme_widget"},
    )

    assert reply.status_code == 400
    assert github.requested == []
    assert not (repo / PLUGIN_ID).exists()


async def test_a_plugin_installed_before_the_record_existed_is_the_first_catalogs(repo):
    (repo / PLUGIN_ID).mkdir()

    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is CATALOGS[0] is COMMUNITY
    assert plugin_installer.list_installed_plugins()[0]["catalog"] == COMMUNITY.id


async def test_a_record_naming_a_catalog_this_release_lacks_is_no_catalog(repo):
    (repo / PLUGIN_ID).mkdir()
    (repo / PLUGIN_ID / RECORD).write_text("acme\n", encoding="utf-8")

    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is None
    assert "catalog" not in plugin_installer.list_installed_plugins()[0]


# --- an update comes from the plugin's own catalog ----------------------------------------------


async def test_an_update_from_its_own_catalog_is_installed(github, client, engine, repo):
    address = github.publish(OPENAVC, PLUGIN_ID, "1.0.0")
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    github.publish(OPENAVC, PLUGIN_ID, "1.1.0")

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": address})

    assert reply.status_code == 200, reply.text
    assert reply.json()["status"] == "installed"
    assert _version() == "1.1.0"
    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is OPENAVC


async def test_the_same_id_in_another_catalog_never_replaces_it(github, client, engine, repo):
    """Installed from one catalog and running; the other catalog lists a
    newer plugin with the same ID."""
    address = github.publish(OPENAVC, PLUGIN_ID, "1.0.0", name="Acme Widget")
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={})})
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    other = github.publish(COMMUNITY, PLUGIN_ID, "9.0.0", name="Community Widget")
    github.requested.clear()

    update = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": other})
    install = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": other})

    assert update.status_code == 409
    assert update.json()["detail"] == (
        f"This plugin was installed from the {OPENAVC.name} catalog and is updated only from "
        f"that catalog. The {COMMUNITY.name} catalog's plugin with this ID is a different plugin."
    )
    assert install.status_code == 409
    assert "already installed" in install.json()["detail"]
    assert github.requested == []
    assert _version() == "1.0.0"
    assert not list(repo.glob(".*.update-*"))
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_a_plugin_with_no_record_is_updated_from_the_first_catalog_only(github, client, engine, repo):
    address = github.publish(COMMUNITY, PLUGIN_ID, "1.0.0")
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    (repo / PLUGIN_ID / RECORD).unlink()
    github.publish(COMMUNITY, PLUGIN_ID, "1.1.0")
    other = github.publish(OPENAVC, PLUGIN_ID, "9.0.0")

    refused = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": other})
    updated = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": address})

    assert refused.status_code == 409
    assert updated.status_code == 200, updated.text
    assert _version() == "1.1.0"
    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is COMMUNITY
    assert (repo / PLUGIN_ID / RECORD).is_file()


async def test_a_plugin_whose_catalog_this_release_lacks_is_updated_from_none(github, client, engine, repo):
    address = github.publish(COMMUNITY, PLUGIN_ID, "1.0.0")
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    (repo / PLUGIN_ID / RECORD).write_text("acme\n", encoding="utf-8")
    github.publish(COMMUNITY, PLUGIN_ID, "1.1.0")

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": address})

    assert reply.status_code == 409
    assert reply.json()["detail"] == (
        "This plugin did not come from a catalog this OpenAVC installs from, "
        "so it is not updated from one."
    )
    assert _version() == "1.0.0"


async def test_an_update_from_an_address_outside_every_catalog_moves_nothing(github, client, engine, repo):
    address = github.publish(COMMUNITY, PLUGIN_ID, "1.0.0")
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={})})

    reply = await client.post(
        f"/api/plugins/{PLUGIN_ID}/update",
        json={"file_url": "https://raw.githubusercontent.com/acme/plugins/main/utility/acme_widget"},
    )

    assert reply.status_code == 400
    assert reply.json()["detail"].startswith("Plugin URL must")
    assert not list(repo.glob(".*.update-*"))
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_an_update_of_a_plugin_that_is_not_installed_is_not_found(github, client, engine, repo):
    address = github.publish(OPENAVC, PLUGIN_ID)

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": address})

    assert reply.status_code == 404
    assert "is not installed" in reply.json()["detail"]


# --- a plugin that is part of the system ---------------------------------------------------------


async def test_a_system_plugin_is_updated_from_the_catalog_it_came_from(
    github, client, engine, repo, part_of_system, monkeypatch,
):
    """Installed with the system from a catalog, which its folder records."""
    section = get_system_config()._data[system_plugins.SECTION]
    address = github.publish(OPENAVC, PLUGIN_ID, "1.0.0")
    monkeypatch.setitem(section, system_plugins.KEY, [])
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    monkeypatch.setitem(section, system_plugins.KEY, [PLUGIN_ID])
    await _load(engine, {PLUGIN_ID: PluginConfig(enabled=True, config={"level": 4})})
    github.publish(OPENAVC, PLUGIN_ID, "1.1.0")
    other = github.publish(COMMUNITY, PLUGIN_ID, "9.0.0")

    refused = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": other})

    assert refused.status_code == 409
    assert refused.json()["detail"] == system_plugins.UPDATED_FROM_ITS_OWN_CATALOG
    assert _version() == "1.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID)

    updated = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": address})

    assert updated.status_code == 200, updated.text
    assert updated.json()["restarted"] is True
    assert _version() == "1.1.0"
    assert engine.project.plugins[PLUGIN_ID] == PluginConfig(enabled=True, config={"level": 4})
    assert (await client.delete(f"/api/plugins/{PLUGIN_ID}")).status_code == 422


async def test_a_system_plugin_with_no_record_is_updated_from_no_catalog(
    github, client, engine, repo, part_of_system,
):
    (repo / PLUGIN_ID).mkdir()
    (repo / PLUGIN_ID / "marker.txt").write_text("the installed version", encoding="utf-8")

    for catalog in CATALOGS:
        address = github.publish(catalog, PLUGIN_ID, "9.0.0")
        reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": address})
        assert reply.status_code == 409
        assert reply.json()["detail"] == system_plugins.UPDATED_FROM_ITS_OWN_CATALOG

    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is None
    assert "catalog" not in plugin_installer.list_installed_plugins()[0]
    assert (repo / PLUGIN_ID / "marker.txt").read_text(encoding="utf-8") == "the installed version"


async def test_no_catalog_installs_a_system_plugin(github, client, repo, part_of_system):
    for catalog in CATALOGS:
        address = github.publish(catalog, PLUGIN_ID)
        reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
        answer = await _assistant()._install_plugin({"plugin_id": PLUGIN_ID, "file_url": address})
        assert reply.status_code == 409
        assert reply.json()["detail"] == system_plugins.NOT_INSTALLED_FROM_A_CATALOG
        assert answer == {"error": system_plugins.NOT_INSTALLED_FROM_A_CATALOG}
    assert not (repo / PLUGIN_ID).exists()


# --- the assistant ------------------------------------------------------------------------------


async def test_the_assistant_installs_a_plugin_from_the_catalog_that_lists_it(github, repo):
    github.publish(COMMUNITY, OTHER_ID)
    github.publish(OPENAVC, PLUGIN_ID)

    answer = await _assistant()._install_plugin({"plugin_id": PLUGIN_ID})

    assert answer == {"status": "installed", "plugin_id": PLUGIN_ID}
    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is OPENAVC


async def test_the_assistant_asks_which_one_when_two_catalogs_list_the_id(github, repo):
    github.publish(COMMUNITY, PLUGIN_ID)
    address = github.publish(OPENAVC, PLUGIN_ID)

    asked = await _assistant()._install_plugin({"plugin_id": PLUGIN_ID})
    answer = await _assistant()._install_plugin({"plugin_id": PLUGIN_ID, "file_url": address})

    assert asked == {"error": (
        f"Plugin '{PLUGIN_ID}' is in the {COMMUNITY.name} catalog and the {OPENAVC.name} catalog. "
        "Pass the file_url of the one to install, from browse_community_plugins."
    )}
    assert answer == {"status": "installed", "plugin_id": PLUGIN_ID}
    assert plugin_catalogs.came_from(repo / PLUGIN_ID) is OPENAVC


async def test_the_assistant_is_told_when_no_catalog_lists_the_id(github, repo):
    github.publish(COMMUNITY, OTHER_ID)

    assert await _assistant()._install_plugin({"plugin_id": PLUGIN_ID}) == {
        "error": f"Plugin '{PLUGIN_ID}' not found in the plugin catalogs",
    }
    github.unreachable.add(OPENAVC.owner_repo)
    fresh = {c.id: plugin_browse.CatalogIndexCache(c) for c in CATALOGS}
    with patch.object(plugin_browse, "_caches", fresh):
        answer = await _assistant()._install_plugin({"plugin_id": PLUGIN_ID})
    assert answer["error"].startswith(f"Could not fetch the plugin catalogs: {OPENAVC.name} catalog: ")


# --- a project export takes the record along -------------------------------------------------------


async def test_a_plugin_that_arrives_with_a_project_keeps_its_catalog(github, client, repo, tmp_path):
    address = github.publish(OPENAVC, PLUGIN_ID)
    await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    (repo / PLUGIN_ID / ".install-error").write_text("left by an earlier attempt", encoding="utf-8")
    plugin_outcome.note_load(repo / PLUGIN_ID, "how it loaded on this system")

    packed = dict(whole_project.plugin_files([{"plugin_id": PLUGIN_ID}], repo))

    assert f"plugins/{PLUGIN_ID}/{RECORD}" in packed
    assert f"plugins/{PLUGIN_ID}/.install-error" not in packed
    assert f"plugins/{PLUGIN_ID}/{plugin_outcome.RECORD}" not in packed

    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as zf:
        for name, path in packed.items():
            zf.writestr(name, path.read_bytes())
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    with patch.object(plugin_installer, "PLUGIN_REPO_DIR", elsewhere), zipfile.ZipFile(bundle) as zf:
        brought = await bundled_plugins.bring(zf, again="import the project again")

    assert (brought.installed, brought.warnings) == ([PLUGIN_ID], [])
    assert plugin_catalogs.came_from(elsewhere / PLUGIN_ID) is OPENAVC


# --- whether an installed plugin has an update (core/plugin_updates.py) ---------------------
# One rule on the server, served at GET /api/plugins/updates to both of the Programmer's plugin
# screens: a newer version in the catalog the plugin came from, with what that version needs that
# this system lacks, read from the catalog before anything downloads.


FOR_WINDOWS_AND_LINUX = ["win_x64", "linux_x64", "linux_arm64"]


@pytest.fixture
def a_mac(monkeypatch):
    """This system is a Mac."""
    monkeypatch.setattr(plugin_loader, "get_platform_id", lambda: "mac_arm64")


async def _installed_from(github, client, catalog=COMMUNITY, version: str = "1.0.0") -> None:
    address = github.publish(catalog, PLUGIN_ID, version)
    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": address})
    assert reply.status_code == 200, reply.text


def _listed(github, catalog=COMMUNITY, **fields) -> None:
    """The catalog's entry for the plugin, with ``fields`` changed."""
    github.listed[catalog.owner_repo][PLUGIN_ID].update(fields)


async def _updates(client) -> dict:
    reply = await client.get("/api/plugins/updates", params={"refresh": "true"})
    assert reply.status_code == 200, reply.text
    return reply.json()


async def test_a_newer_version_in_its_own_catalog_is_an_update(github, client, repo, a_mac):
    await _installed_from(github, client)
    address = github.publish(COMMUNITY, PLUGIN_ID, "1.2.0")

    assert await _updates(client) == {
        "updates": [{
            "plugin_id": PLUGIN_ID, "name": "Acme Widget", "catalog": COMMUNITY.id,
            "installed_version": "1.0.0", "version": "1.2.0", "file_url": address,
        }],
        "error": None,
    }


@pytest.mark.parametrize("listed", ["1.0.0", "0.9.0", "1.0.0rc1", "not a version"])
async def test_the_same_or_an_older_version_is_no_update(github, client, repo, a_mac, listed):
    await _installed_from(github, client)
    _listed(github, version=listed)

    assert (await _updates(client))["updates"] == []


async def test_the_same_id_in_another_catalog_is_no_update(github, client, repo, a_mac):
    await _installed_from(github, client)
    github.publish(OPENAVC, PLUGIN_ID, "9.0.0")

    assert (await _updates(client))["updates"] == []


def _rewritten(repo, old: str, new: str) -> None:
    """The installed plugin's source with ``old`` replaced, loaded again."""
    source = repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py"
    source.write_text(source.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    purge_plugin_modules(f"plugin_{PLUGIN_ID}")
    assert plugin_installer.load_installed(PLUGIN_ID, repo / PLUGIN_ID) is None


async def test_a_plugin_that_records_no_version_is_offered_the_listed_one(github, client, repo, a_mac):
    await _installed_from(github, client)
    _rewritten(repo, '"version": "1.0.0",', "")

    [update] = (await _updates(client))["updates"]

    assert (update["installed_version"], update["version"]) == ("", "1.0.0")


async def test_a_version_that_needs_a_newer_openavc_says_which(github, client, repo, a_mac):
    await _installed_from(github, client)
    github.publish(COMMUNITY, PLUGIN_ID, "2.0.0")
    _listed(github, min_openavc_version="999.0.0")

    [update] = (await _updates(client))["updates"]

    assert update["needs_openavc"] == "999.0.0"
    assert "not_for_this_system" not in update


async def test_a_version_for_another_system_says_which_systems(github, client, repo, a_mac):
    await _installed_from(github, client)
    github.publish(COMMUNITY, PLUGIN_ID, "2.0.0")
    _listed(github, platforms=FOR_WINDOWS_AND_LINUX)

    [update] = (await _updates(client))["updates"]

    assert update["not_for_this_system"] == "Runs on Windows and Linux; this system is macOS"
    assert "needs_openavc" not in update


async def test_a_plugin_that_does_not_run_here_is_offered_a_version_that_does(github, client, repo, a_mac):
    """Judged by the new version's systems, so a release that adds this
    system is offered to a plugin that came with a project."""
    await _installed_from(github, client)
    _rewritten(repo, '["all"]', '["win_x64"]')
    github.publish(COMMUNITY, PLUGIN_ID, "2.0.0")

    [update] = (await _updates(client))["updates"]

    assert update["version"] == "2.0.0"
    assert "not_for_this_system" not in update


async def test_a_system_plugin_with_no_catalog_of_its_own_has_no_update(
    github, client, repo, part_of_system, a_mac,
):
    github.publish(COMMUNITY, PLUGIN_ID, "2.0.0")
    (repo / PLUGIN_ID).mkdir()
    (repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py").write_text(
        _source(PLUGIN_ID, "1.0.0", "Acme Widget"), encoding="utf-8",
    )

    assert (await _updates(client))["updates"] == []


async def test_catalogs_that_cannot_be_fetched_say_so(github, client, repo, a_mac):
    await _installed_from(github, client)
    github.unreachable.add(COMMUNITY.owner_repo)

    answer = await _updates(client)

    assert answer["updates"] == []
    assert answer["error"].startswith(f"{COMMUNITY.name} catalog: ")


# --- Browse: a plugin for another system -------------------------------------------------------------------------------


async def test_browse_says_which_systems_a_plugin_for_another_runs_on(github, client, a_mac):
    github.publish(COMMUNITY, PLUGIN_ID)
    _listed(github, platforms=FOR_WINDOWS_AND_LINUX)
    github.publish(OPENAVC, PLUGIN_ID)

    reply = await client.get("/api/plugins/browse", params={"refresh": "true"})

    listed = {p["catalog"]: p for p in reply.json()["plugins"]}
    assert listed[COMMUNITY.id]["not_for_this_system"] == "Runs on Windows and Linux; this system is macOS"
    assert "not_for_this_system" not in listed[OPENAVC.id]


def test_the_running_version_is_a_version():
    """needs_openavc compares against it by the version rule."""
    assert read_version(__version__) is not None
