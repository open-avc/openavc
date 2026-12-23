"""An update keeps the working version until the new one has started.

The Programmer's Update stops a running plugin, puts the new version where
the old one was and starts it, all inside the installer's update
(``core/plugin_update.py``). A new version that does not
start, or whose declarations would be refused at its start, is not kept: the
previous version is put back and, when it was running, started again. When
that does not start either, the plugin's entry is saved turned off, as a
failed Enable leaves it. The answer says what happened in one sentence the
Programmer shows.

Each case runs through the update route on a real engine and the real
installer; only the download is faked, writing an invented plugin's source.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import plugin_installer, plugin_loader, plugin_update, plugin_updates
from openavc.core.plugin_catalogs import COMMUNITY
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.main import app

PLUGIN_ID = "acme_widget"
URL = COMMUNITY.file_url(f"utility/{PLUGIN_ID}")
CONFIG = {"host": "192.0.2.10"}

V2_FAILS = "Acme Widget 2.0 could not reach its controller."
V1_FAILS_AGAIN = "Acme Widget 1.0 could not start again."


def _source(
    version: str,
    *,
    start: str = "pass",
    capabilities: str = "[]",
    platforms: str = '["all"]',
) -> str:
    return (
        "import os\n"
        "\n"
        "class AcmeWidget:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{PLUGIN_ID}", "name": "Acme Widget", "version": "{version}",\n'
        '        "author": "Acme", "description": "An invented plugin.",\n'
        '        "category": "utility", "license": "MIT",\n'
        f'        "platforms": {platforms}, "capabilities": {capabilities},\n'
        "    }\n"
        "\n"
        "    async def start(self, api):\n"
        f"        {start}\n"
        "\n"
        "    async def stop(self):\n"
        "        pass\n"
    )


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


async def _installed(engine, catalog, *, enabled: bool, source: str | None = None) -> None:
    """Version 1.0.0 installed, in the project, and running when ``enabled``."""
    catalog.source = source or _source("1.0.0")
    assert (await plugin_installer.install_plugin(PLUGIN_ID, URL))["status"] == "installed"
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={},
        plugins={PLUGIN_ID: PluginConfig(enabled=enabled, config=dict(CONFIG))},
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()
    assert engine.plugin_loader.is_running(PLUGIN_ID) is enabled


async def _update(client, catalog, source: str) -> dict:
    catalog.source = source
    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": URL})
    assert reply.status_code == 200, reply.text
    return reply.json()


def _version() -> str:
    return _PLUGIN_CLASS_REGISTRY[PLUGIN_ID].PLUGIN_INFO["version"]


def _plugin_file(repo: Path) -> str:
    return (repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py").read_text(encoding="utf-8")


def _saved_enabled(engine) -> bool:
    saved = json.loads(engine.project_path.read_text(encoding="utf-8"))
    return saved["plugins"][PLUGIN_ID]["enabled"]


# --- a running plugin ----------------------------------------------------------------


async def test_a_new_version_that_starts_is_kept(engine, client, catalog, repo):
    await _installed(engine, catalog, enabled=True)

    answer = await _update(client, catalog, _source("2.0.0"))

    assert answer["status"] == "installed"
    assert answer["restarted"] is True
    assert _version() == "2.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert not list(repo.glob(f".{PLUGIN_ID}.update-*"))


async def test_a_new_version_that_does_not_start_puts_the_running_version_back(
    engine, client, catalog, repo,
):
    await _installed(engine, catalog, enabled=True)
    v1 = _plugin_file(repo)

    answer = await _update(client, catalog, _source("2.0.0", start=f"raise RuntimeError({V2_FAILS!r})"))

    assert answer["status"] == "update_failed"
    assert answer["rolled_back"] is True
    assert answer["restarted"] is True
    assert answer["error"] == (
        f"The new version did not start: {V2_FAILS} The previous version is running again."
    )
    assert _plugin_file(repo) == v1
    assert _version() == "1.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert engine.plugin_loader.get_plugin_status(PLUGIN_ID) == "running"
    assert engine.project.plugins[PLUGIN_ID].enabled
    assert not list(repo.glob(f".{PLUGIN_ID}.update-*"))


async def test_a_new_version_whose_declarations_are_refused_is_not_kept(
    engine, client, catalog, repo,
):
    await _installed(engine, catalog, enabled=True)

    answer = await _update(client, catalog, _source("2.0.0", capabilities='["no_such_capability"]'))

    assert answer["status"] == "update_failed"
    assert answer["error"] == (
        "The new version did not start: Invalid manifest: Unknown capabilities: "
        "['no_such_capability']. The previous version is running again."
    )
    assert _version() == "1.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_when_neither_version_starts_the_plugin_is_turned_off(
    engine, client, catalog, repo, tmp_path,
):
    marker = tmp_path / "v1-fails-now"
    v1 = _source(
        "1.0.0",
        start=f"if os.path.exists({str(marker)!r}): raise RuntimeError({V1_FAILS_AGAIN!r})",
    )
    await _installed(engine, catalog, enabled=True, source=v1)
    marker.touch()

    answer = await _update(client, catalog, _source("2.0.0", start=f"raise RuntimeError({V2_FAILS!r})"))

    assert answer["status"] == "update_failed"
    assert answer["rolled_back"] is True
    assert answer["restarted"] is False
    assert answer["turned_off"] is True
    assert answer["error"] == (
        f"The new version did not start: {V2_FAILS} The previous version is back but did not "
        f"start either: {V1_FAILS_AGAIN} The plugin is turned off in the project."
    )
    assert _version() == "1.0.0"
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    assert engine.project.plugins[PLUGIN_ID].enabled is False
    assert _saved_enabled(engine) is False
    assert engine.project.plugins[PLUGIN_ID].config == CONFIG


async def test_a_previous_version_that_does_not_load_again_is_said(
    engine, client, catalog, repo,
):
    await _installed(engine, catalog, enabled=True)
    # The running version's file changed on disk since it loaded.
    (repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py").write_text("class Broken(\n", encoding="utf-8")

    answer = await _update(client, catalog, _source("2.0.0", start=f"raise RuntimeError({V2_FAILS!r})"))

    assert answer["status"] == "update_failed"
    assert answer["restarted"] is False
    assert answer["turned_off"] is True
    assert answer["error"].startswith(
        f"The new version did not start: {V2_FAILS} The previous version is back but did not load: "
    )
    assert answer["error"].endswith(" The plugin is turned off in the project.")
    assert PLUGIN_ID not in _PLUGIN_CLASS_REGISTRY
    [listed] = plugin_installer.list_installed_plugins()
    assert listed["status"] == "load_failed"
    assert engine.project.plugins[PLUGIN_ID].enabled is False


async def test_a_new_version_that_does_not_load_restarts_the_previous_one(
    engine, client, catalog, repo,
):
    await _installed(engine, catalog, enabled=True)

    answer = await _update(client, catalog, "class Broken(\n")

    assert answer["status"] == "update_failed"
    assert answer["restarted"] is True
    assert answer["error"].startswith("The new version did not load: ")
    assert answer["error"].endswith(" The previous version is running again.")
    assert engine.plugin_loader.is_running(PLUGIN_ID)


# --- a plugin that is not running ----------------------------------------------------


async def test_a_stopped_plugins_refused_new_version_is_not_kept(engine, client, catalog, repo):
    await _installed(engine, catalog, enabled=False)
    v1 = _plugin_file(repo)

    answer = await _update(client, catalog, _source("2.0.0", capabilities='["no_such_capability"]'))

    assert answer["status"] == "update_failed"
    assert answer["rolled_back"] is True
    assert answer["restarted"] is False
    assert answer["error"] == (
        "The new version cannot start: Invalid manifest: Unknown capabilities: ['no_such_capability']. "
        "The previous version is still installed."
    )
    assert _plugin_file(repo) == v1
    assert _version() == "1.0.0"
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    assert engine.project.plugins[PLUGIN_ID].enabled is False


@pytest.mark.parametrize("enabled", [True, False])
async def test_a_new_version_for_another_system_is_not_kept(engine, client, catalog, repo, monkeypatch, enabled):
    """The installer refuses it before its dependencies or its code, whether
    or not the plugin was running."""
    monkeypatch.setattr(plugin_loader, "get_platform_id", lambda: "mac_arm64")
    await _installed(engine, catalog, enabled=enabled)

    answer = await _update(client, catalog, _source("2.0.0", platforms='["win_x64", "linux_x64"]'))

    assert answer["status"] == "update_failed"
    assert answer["restarted"] is enabled
    previous = "The previous version is running again." if enabled else "The previous version is still installed."
    assert answer["error"] == (
        f"Plugin '{PLUGIN_ID}' runs on Windows and Linux (x64); this system is macOS. {previous}"
    )
    assert _version() == "1.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID) is enabled


async def test_a_stopped_plugin_is_not_started_by_its_update(engine, client, catalog, repo):
    await _installed(engine, catalog, enabled=False)

    answer = await _update(client, catalog, _source("2.0.0"))

    assert answer["status"] == "installed"
    assert answer["restarted"] is False
    assert not engine.plugin_loader.is_running(PLUGIN_ID)
    assert _version() == "2.0.0"


# --- what the answer says when a failure says nothing itself ---------------------------


class _Run:
    """The running system's half of an update, without an engine: each start
    answers the next of ``answers`` (None runs it; an exception is raised)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.turned_off = False

    async def stop(self):
        return True

    async def start(self):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def turn_off(self):
        self.turned_off = True


async def test_an_install_failure_with_no_text_still_says_what_happened(catalog, repo, monkeypatch):
    catalog.source = _source("1.0.0")
    await plugin_installer.install_plugin(PLUGIN_ID, URL)

    async def times_out(plugin_id, file_url):
        raise TimeoutError()

    monkeypatch.setattr(plugin_installer, "_do_install", times_out)

    answer = await plugin_update.update_plugin(PLUGIN_ID, URL)

    assert answer["error"] == (
        "The new version could not be installed: the Log has the details. "
        "The previous version is still installed."
    )
    assert _version() == "1.0.0"


async def test_a_start_that_raises_is_a_start_that_did_not_run(catalog, repo):
    catalog.source = _source("1.0.0")
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    catalog.source = _source("2.0.0")
    run = _Run(RuntimeError("the start broke"), None)

    answer = await plugin_update.update_plugin(PLUGIN_ID, URL, run)

    assert answer["status"] == "update_failed"
    assert answer["restarted"] is True
    assert answer["error"] == "The new version did not start: the start broke. The previous version is running again."
    assert _version() == "1.0.0"
    assert not list(repo.glob(f".{PLUGIN_ID}.update-*"))


async def test_a_start_that_gives_no_reason_did_not_run(catalog, repo):
    catalog.source = _source("1.0.0")
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    catalog.source = _source("2.0.0")
    run = _Run("", RuntimeError())

    answer = await plugin_update.update_plugin(PLUGIN_ID, URL, run)

    assert answer["error"] == (
        "The new version did not start: the Log has the details. The previous version is back "
        "but did not start either: the Log has the details. The plugin is turned off in the project."
    )
    assert run.turned_off


# --- a download that never arrives ----------------------------------------------------

NO_INTERNET = f"Could not download plugin '{PLUGIN_ID}'. Check that this system can reach the internet."


@pytest.fixture
def no_internet(monkeypatch):
    """Calling it takes the internet away: every plugin download fails as
    httpx reports it, in the network library's own words."""
    async def refused(plugin_id, file_url, plugin_dir, install):
        raise httpx.ConnectError("All connection attempts failed", request=httpx.Request("GET", file_url))

    return lambda: monkeypatch.setattr(plugin_installer, "_download_plugin", refused)


async def test_an_update_with_no_internet_says_so_as_an_install_does(
    engine, client, catalog, repo, no_internet,
):
    await _installed(engine, catalog, enabled=True)
    no_internet()

    answer = await _update(client, catalog, "")

    assert answer["error"] == f"{NO_INTERNET} The previous version is running again."
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_an_install_with_no_internet_says_so_at_every_door(engine, client, repo, no_internet):
    no_internet()

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": URL})
    told = await AIToolHandler(MagicMock(), MagicMock(), MagicMock())._install_plugin(
        {"plugin_id": PLUGIN_ID, "file_url": URL}
    )

    assert (reply.status_code, reply.json()["detail"]) == (502, NO_INTERNET)
    assert told == {"error": NO_INTERNET}


async def test_a_new_version_the_catalog_no_longer_has_names_the_address(
    engine, client, catalog, repo, monkeypatch,
):
    await _installed(engine, catalog, enabled=False)

    async def gone(plugin_id, file_url, plugin_dir, install):
        httpx.Response(404, request=httpx.Request("GET", file_url)).raise_for_status()

    monkeypatch.setattr(plugin_installer, "_download_plugin", gone)

    answer = await _update(client, catalog, "")

    assert answer["error"] == (
        f"Could not fetch plugin '{PLUGIN_ID}' from {URL}: upstream returned 404. "
        "The previous version is still installed."
    )


# --- the id ---------------------------------------------------------------------------


@pytest.mark.parametrize("plugin_id", ["..", "../outside", "acme/widget", "acme\\widget", "Acme_Widget", ""])
async def test_an_id_that_is_not_a_plugin_id_is_refused_before_a_path_is_built(
    repo, plugin_id, monkeypatch,
):
    """The id names a folder under the plugin repo, so one that could name
    anything else (a parent, a separator, a folder beside the repo that
    exists) is refused by the id rule itself, never by a folder found
    missing, and no catalog is asked about it."""
    (repo.parent / "outside").mkdir()
    asked = []
    monkeypatch.setattr(plugin_update.plugin_catalogs, "for_update", lambda *a: asked.append(a))

    with pytest.raises(ValueError, match="Invalid plugin ID"):
        plugin_update.catalog_of_update(plugin_id, URL)
    with pytest.raises(ValueError, match="Invalid plugin ID"):
        await plugin_update.update_plugin(plugin_id, URL)

    assert asked == []


# --- the AI assistant's update -------------------------------------------------------
# update_plugin takes the plugin's id alone: the update rule finds its new version in the
# catalog it came from (core/plugin_updates.py), and the update is the one above. Its answer
# is kept in the cloud's chat history, so a plugin's own text never reaches it.


class _Listing:
    """What the catalogs list for the widget: ``version``, plus ``fields``."""

    def __init__(self) -> None:
        self.version = "2.0.0"
        self.fields: dict = {}

    async def browse(self, force: bool = False) -> dict:
        entry = {
            "id": PLUGIN_ID, "name": "Acme Widget", "catalog": COMMUNITY.id,
            "catalog_name": COMMUNITY.name, "version": self.version, "file_url": URL,
            **self.fields,
        }
        return {"plugins": [entry], "catalogs": [], "error": None}


@pytest.fixture
def listing(monkeypatch):
    fake = _Listing()
    monkeypatch.setattr(plugin_updates, "browse_catalogs", fake.browse)
    return fake


async def _assistant_update(catalog, source: str | None = None) -> dict:
    if source is not None:
        catalog.source = source
    return await AIToolHandler(MagicMock(), MagicMock(), MagicMock())._update_plugin({"plugin_id": PLUGIN_ID})


async def test_the_assistants_update_keeps_the_plugins_settings(engine, catalog, repo, listing):
    await _installed(engine, catalog, enabled=True)

    answer = await _assistant_update(catalog, _source("2.0.0"))

    assert answer["status"] == "updated"
    assert (answer["previous_version"], answer["version"]) == ("1.0.0", "2.0.0")
    assert answer["restarted"] is True
    assert _version() == "2.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert engine.project.plugins[PLUGIN_ID].config == CONFIG
    assert engine.project.plugins[PLUGIN_ID].enabled


async def test_the_assistant_is_told_a_plugin_is_up_to_date(engine, catalog, repo, listing):
    await _installed(engine, catalog, enabled=True)
    listing.version = "1.0.0"

    answer = await _assistant_update(catalog)

    assert answer == {"error": f"Plugin '{PLUGIN_ID}' is up to date at v1.0.0."}
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_the_assistant_is_told_a_plugin_is_not_installed(engine, catalog, repo, listing):
    assert await _assistant_update(catalog) == {"error": f"Plugin '{PLUGIN_ID}' is not installed."}


async def test_the_assistants_update_for_another_system_stops_nothing(
    engine, catalog, repo, listing, monkeypatch,
):
    await _installed(engine, catalog, enabled=True)
    monkeypatch.setattr(plugin_loader, "get_platform_id", lambda: "mac_arm64")
    listing.fields = {"platforms": ["win_x64", "linux_x64", "linux_arm64"]}

    answer = await _assistant_update(catalog, _source("2.0.0"))

    assert answer == {
        "error": f"Version 2.0.0 of plugin '{PLUGIN_ID}' runs on Windows and Linux; this system is macOS.",
    }
    assert _version() == "1.0.0"
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_the_assistants_update_that_needs_a_newer_openavc_stops_nothing(engine, catalog, repo, listing):
    await _installed(engine, catalog, enabled=True)
    listing.fields = {"min_openavc_version": "999.0.0"}

    answer = await _assistant_update(catalog, _source("2.0.0"))

    assert answer["error"].startswith(
        f"Version 2.0.0 of plugin '{PLUGIN_ID}' needs OpenAVC v999.0.0 or later, and this system runs v"
    )
    assert answer["error"].endswith(". Update OpenAVC first.")
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_the_assistant_is_not_told_what_a_failed_start_raised(engine, catalog, repo, listing, tmp_path):
    marker = tmp_path / "v1-fails-now"
    v1 = _source(
        "1.0.0",
        start=f"if os.path.exists({str(marker)!r}): raise RuntimeError({V1_FAILS_AGAIN!r})",
    )
    await _installed(engine, catalog, enabled=True, source=v1)
    marker.touch()

    answer = await _assistant_update(catalog, _source("2.0.0", start=f"raise RuntimeError({V2_FAILS!r})"))

    assert answer["status"] == "update_failed"
    assert answer["turned_off"] is True
    assert V2_FAILS not in answer["error"] and V1_FAILS_AGAIN not in answer["error"]
    assert answer["error"] == (
        "The new version did not start: Acme Widget couldn't start. The Programmer's Log has the details. "
        "The previous version is back but did not start either: Acme Widget couldn't start. The "
        "Programmer's Log has the details. The plugin is turned off in the project."
    )


async def test_the_assistant_is_told_what_a_plugin_refused_with(engine, catalog, repo, listing):
    """A plugin's PluginRefusal is written for the reader, the cloud included."""
    await _installed(engine, catalog, enabled=True)
    refusal = "Acme Widget needs its controller's address."
    source = _source("2.0.0", start=f"raise PluginRefusal({refusal!r})").replace(
        "import os\n", "import os\nfrom openavc.core.plugin_api import PluginRefusal\n",
    )

    answer = await _assistant_update(catalog, source)

    assert answer["status"] == "update_failed"
    assert answer["error"] == f"The new version did not start: {refusal} The previous version is running again."


async def test_the_assistant_is_not_told_what_a_new_version_raised_as_it_loaded(engine, catalog, repo, listing):
    await _installed(engine, catalog, enabled=True)

    answer = await _assistant_update(catalog, f"raise RuntimeError({V2_FAILS!r})\n")

    assert answer["status"] == "update_failed"
    assert answer["error"] == (
        "The new version did not load: the Programmer's Log has the details. "
        "The previous version is running again."
    )
