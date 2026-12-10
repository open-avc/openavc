"""Every way a plugin arrives leaves one record of how its code loaded, and
every list reads that record.

A plugin arrives from a catalog, by an update, in a project bundle, or as a
folder put on disk that the startup scan finds. Each writes the folder's
outcome record (``core/plugin_outcome.py``): a load that failed, with why, or
nothing once the code loaded. The Installed list, the plugin's page, the
Browse card and the AI assistant read it. A folder whose code did not load is
installed, so it is never listed as missing.

An update stopped halfway (the server killed or the power lost) leaves the
working version in its backup folder; the next start puts it back before the
plugins' drivers load. The backup an earlier release named ``.<id>.update-bak``
may be left over from an update that finished: it is put back only where the
plugin's folder is missing or does not load.
"""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from openavc.core import plugin_installer, plugin_outcome, plugin_update
from openavc.core.event_bus import EventBus
from openavc.core.plugin_installer import list_installed_plugins
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY, PluginLoader
from openavc.core.state_store import StateStore

PLUGIN_ID = "acme_widget"
BROKEN_TEXT = "Acme Widget needs the acme_sdk package."


def _source(plugin_id: str = PLUGIN_ID, version: str = "1.0.0", *, body: str = "") -> str:
    return (
        f"{body}\n"
        "class AcmeWidget:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{plugin_id}", "name": "Acme Widget", "version": "{version}",\n'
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


BROKEN = _source(body=f"raise ImportError({BROKEN_TEXT!r})")


def _write(folder: Path, source: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{folder.name}_plugin.py").write_text(source, encoding="utf-8")
    return folder


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "plugin_repo"
    repo.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr("openavc.system_config.PLUGIN_REPO_DIR", repo)
    registry = dict(_PLUGIN_CLASS_REGISTRY)
    before = set(sys.modules)
    plugin_installer._plugin_op_locks.clear()
    yield repo
    plugin_installer._plugin_op_locks.clear()
    _PLUGIN_CLASS_REGISTRY.clear()
    _PLUGIN_CLASS_REGISTRY.update(registry)
    for name in set(sys.modules) - before:
        if name.startswith("plugin_acme"):
            sys.modules.pop(name, None)


@pytest.fixture
def loader():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return PluginLoader(state, events, MagicMock(), MagicMock())


def _listed(loader: PluginLoader, plugin_id: str = PLUGIN_ID, **kw) -> dict:
    return next(p for p in loader.list_plugins(**kw) if p["plugin_id"] == plugin_id)


# ──── The startup scan writes and clears the record ────


def test_a_folder_whose_code_raises_at_the_scan_is_recorded_and_listed(repo, loader):
    _write(repo / PLUGIN_ID, BROKEN)

    loader.scan_plugins(repo)

    outcome = plugin_outcome.read(repo / PLUGIN_ID)
    assert outcome is not None
    assert outcome.status == plugin_outcome.LOAD_FAILED
    assert BROKEN_TEXT in outcome.reason
    assert BROKEN_TEXT in list_installed_plugins()[0]["error"]
    assert list_installed_plugins()[0]["status"] == "load_failed"

    listed = _listed(loader)
    assert listed["status"] == "load_failed"
    assert listed["installed"] is True
    assert listed["name"] == "Acme Widget"
    assert listed["version"] == "1.0.0"
    assert BROKEN_TEXT in listed["error"]
    assert loader.get_plugin_info(PLUGIN_ID)["status"] == "load_failed"


def test_the_assistant_is_never_told_the_plugins_own_exception_text(repo, loader):
    _write(repo / PLUGIN_ID, BROKEN)
    loader.scan_plugins(repo)

    listed = _listed(loader, for_cloud=True)

    assert listed["status"] == "load_failed"
    assert BROKEN_TEXT not in listed["error"]
    assert listed["error"] == plugin_outcome.cloud_sentence(PLUGIN_ID)


def test_the_scan_clears_a_record_its_load_no_longer_earns(repo, loader):
    folder = _write(repo / PLUGIN_ID, _source())
    plugin_outcome.note_load(folder, "acme_widget_plugin.py: ImportError: an earlier attempt")

    loader.scan_plugins(repo)

    assert plugin_outcome.read(folder) is None
    assert list_installed_plugins()[0]["status"] == "loaded"
    assert _listed(loader)["status"] == "stopped"


def test_a_record_an_earlier_release_left_reads_as_a_failed_load_and_the_scan_replaces_it(repo, loader):
    folder = _write(repo / PLUGIN_ID, _source())
    (folder / ".install-error").write_text("acme_widget_plugin.py: SyntaxError: old", encoding="utf-8")

    assert list_installed_plugins()[0]["status"] == "load_failed"

    loader.scan_plugins(repo)

    assert not (folder / ".install-error").exists()
    assert list_installed_plugins()[0]["status"] == "loaded"


def test_a_class_whose_id_is_not_a_plugin_id_is_recorded_as_not_loaded(repo, loader):
    _write(repo / "acme_dotted", _source("acme.dotted"))

    loader.scan_plugins(repo)

    outcome = plugin_outcome.read(repo / "acme_dotted")
    assert outcome is not None and outcome.status == plugin_outcome.LOAD_FAILED
    assert "acme.dotted" not in _PLUGIN_CLASS_REGISTRY


def test_a_folder_named_apart_from_its_plugins_id_still_loads_under_the_id(repo, loader):
    """Today's rule for a folder put on disk by hand: the scan takes any
    class that declares a plugin, and registers it under its own id."""
    _write(repo / "acme_folder", _source())

    loader.scan_plugins(repo)

    assert PLUGIN_ID in _PLUGIN_CLASS_REGISTRY
    assert plugin_outcome.read(repo / "acme_folder") is None


def test_a_folder_with_no_plugin_file_is_recorded(repo, loader):
    (repo / PLUGIN_ID).mkdir()
    (repo / PLUGIN_ID / "README.md").write_text("notes", encoding="utf-8")

    loader.scan_plugins(repo)

    outcome = plugin_outcome.read(repo / PLUGIN_ID)
    assert outcome is not None and outcome.reason


# ──── A project entry whose folder did not load is not "missing" ────


async def test_a_project_plugin_whose_code_did_not_load_says_so_and_not_missing(repo, loader):
    _write(repo / PLUGIN_ID, BROKEN)
    loader.scan_plugins(repo)

    await loader.start_plugins({PLUGIN_ID: {"enabled": True, "config": {}}})

    assert loader.get_plugin_status(PLUGIN_ID) == "load_failed"
    status, sentence = loader.why_not_running(PLUGIN_ID, for_cloud=False)
    assert status == "load_failed"
    assert BROKEN_TEXT in sentence
    assert loader.why_not_running(PLUGIN_ID) == ("load_failed", plugin_outcome.cloud_sentence(PLUGIN_ID))
    assert loader._state.get(f"plugin.{PLUGIN_ID}.missing") is None
    assert [p["status"] for p in loader.list_plugins() if p["plugin_id"] == PLUGIN_ID] == ["load_failed"]
    assert PLUGIN_ID in loader.get_known_plugin_ids()


async def test_a_project_plugin_with_no_folder_is_still_missing(repo, loader):
    await loader.start_plugins({PLUGIN_ID: {"enabled": True, "config": {}}})

    assert loader.get_plugin_status(PLUGIN_ID) == "missing"


# ──── Each way a plugin arrives writes the record ────


async def test_a_catalog_install_whose_code_does_not_load_writes_the_record(repo, monkeypatch):
    async def download(plugin_id, file_url, plugin_dir, install):
        _write(plugin_dir, BROKEN)

    async def check(plugin_id, catalog):
        return None

    monkeypatch.setattr(plugin_installer, "_download_plugin", download)
    monkeypatch.setattr(plugin_installer, "_plugin_catalog_check", check)
    from openavc.core.plugin_catalogs import COMMUNITY

    result = await plugin_installer.install_plugin(PLUGIN_ID, COMMUNITY.file_url(f"utility/{PLUGIN_ID}"))

    assert result["status"] == "load_failed"
    assert plugin_outcome.read(repo / PLUGIN_ID).reason == result["error"]


async def test_a_bundled_plugin_whose_code_does_not_load_writes_the_record(repo):
    from openavc.core import bundled_plugins

    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        zf.writestr(f"plugins/{PLUGIN_ID}/{PLUGIN_ID}_plugin.py", BROKEN)
    with zipfile.ZipFile(io.BytesIO(data.getvalue())) as zf:
        brought = await bundled_plugins.bring(zf, again="import the project again")

    assert brought.installed == [PLUGIN_ID]
    assert brought.warnings == [
        f"Plugin '{PLUGIN_ID}' came with this project but did not load on this system. Check the Plugins page."
    ]
    outcome = plugin_outcome.read(repo / PLUGIN_ID)
    assert outcome is not None and BROKEN_TEXT in outcome.reason
    assert list_installed_plugins()[0]["status"] == "load_failed"


# ──── An update stopped halfway is put back at the next start ────


def _backup(repo: Path) -> Path:
    return repo / f".{PLUGIN_ID}{plugin_update._BACKUP}"


def _earlier_backup(repo: Path) -> Path:
    """The name an earlier release gave the backup."""
    return repo / f".{PLUGIN_ID}.update-bak"


def _version_in(folder: Path) -> str:
    return (folder / f"{PLUGIN_ID}_plugin.py").read_text(encoding="utf-8").split('"version": "')[1].split('"')[0]


def test_stopped_after_the_working_copy_moved_aside_puts_it_back(repo):
    _write(repo / PLUGIN_ID, _source(version="1.0.0"))
    (repo / PLUGIN_ID).rename(_backup(repo))

    plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "1.0.0"
    assert not _backup(repo).exists()


def test_stopped_while_the_new_version_was_written_puts_the_old_one_back(repo):
    """Mid-download, or installed and not yet started: the new version was
    never kept."""
    old = _write(repo / PLUGIN_ID, _source(version="1.0.0"))
    old.rename(_backup(repo))
    _write(repo / PLUGIN_ID, _source(version="2.0.0"))
    (repo / PLUGIN_ID / "half_written.py").write_text("x = ", encoding="utf-8")

    plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "1.0.0"
    assert not (repo / PLUGIN_ID / "half_written.py").exists()
    assert not _backup(repo).exists()
    assert not [p for p in repo.iterdir() if p.name.startswith(".")]


def test_a_previous_version_being_discarded_is_swept_and_the_kept_one_stays(repo):
    _write(repo / PLUGIN_ID, _source(version="2.0.0"))
    discarded = repo / f".{PLUGIN_ID}.update-old"
    (discarded / "helpers").mkdir(parents=True)  # half deleted: the plugin file already gone
    (discarded / "helpers" / "util.py").write_text("x = 1\n", encoding="utf-8")

    plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "2.0.0"
    assert not discarded.exists()


async def test_an_update_in_progress_is_left_alone(repo):
    _write(repo / PLUGIN_ID, _source(version="2.0.0"))
    _write(_backup(repo), _source(version="1.0.0"))

    async with plugin_installer._get_plugin_lock(PLUGIN_ID):
        plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "2.0.0"
    assert _backup(repo).exists()


def test_a_backup_with_a_name_no_plugin_could_have_is_left_alone(repo):
    odd = _write(repo / ".acme.dotted.update-bak", _source())

    plugin_update.restore_interrupted()

    assert odd.exists()
    assert not (repo / "acme.dotted").exists()


async def test_an_update_never_deletes_a_backup_under_its_restorable_name(repo, monkeypatch):
    """A delete cut short must never leave half a previous version under
    the name the next start puts back: it is renamed away first."""
    from openavc.core.plugin_catalogs import COMMUNITY

    _write(repo / PLUGIN_ID, _source(version="1.0.0"))
    _write(_backup(repo), _source(version="0.9.0"))  # a stale one, swept at move-aside
    plugin_installer.load_installed(PLUGIN_ID, repo / PLUGIN_ID)

    async def download(plugin_id, file_url, plugin_dir, install):
        _write(plugin_dir, _source(version="2.0.0"))

    async def check(plugin_id, catalog):
        return None

    monkeypatch.setattr(plugin_installer, "_download_plugin", download)
    monkeypatch.setattr(plugin_installer, "_plugin_catalog_check", check)
    deleted: list[str] = []
    real_rmtree = plugin_update.shutil.rmtree

    def rmtree(path, *args, **kwargs):
        deleted.append(Path(path).name)
        return real_rmtree(path, *args, **kwargs)

    monkeypatch.setattr(plugin_update.shutil, "rmtree", rmtree)

    result = await plugin_update.update_plugin(PLUGIN_ID, COMMUNITY.file_url(f"utility/{PLUGIN_ID}"))

    assert result["status"] == "installed"
    assert _version_in(repo / PLUGIN_ID) == "2.0.0"
    assert deleted, "the update deleted nothing"
    assert _backup(repo).name not in deleted
    assert _earlier_backup(repo).name not in deleted
    assert not [p for p in repo.iterdir() if p.name.startswith(f".{PLUGIN_ID}")]


# ──── A backup an earlier release left behind ────


def _no_update_folders_left(repo: Path) -> bool:
    return not [p for p in repo.iterdir() if p.name.startswith(f".{PLUGIN_ID}.")]


def test_an_earlier_releases_leftover_beside_a_working_plugin_is_deleted(repo):
    """An earlier release could leave part of its backup behind after an
    update it finished: it never replaces the plugin that is installed."""
    _write(repo / PLUGIN_ID, _source(version="2.0.0"))
    leftover = _earlier_backup(repo)
    leftover.mkdir()
    (leftover / "README.md").write_text("Acme Widget\n", encoding="utf-8")

    plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "2.0.0"
    assert not (repo / PLUGIN_ID / "README.md").exists()
    assert _no_update_folders_left(repo)
    # The judgement leaves nothing loaded or recorded: the scan loads it afresh.
    assert not [name for name in sys.modules if name.startswith(f"plugin_{PLUGIN_ID}")]
    assert plugin_outcome.read(repo / PLUGIN_ID) is None


def test_an_earlier_releases_backup_with_no_plugin_folder_is_put_back(repo):
    _write(repo / PLUGIN_ID, _source(version="1.0.0"))
    (repo / PLUGIN_ID).rename(_earlier_backup(repo))

    plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "1.0.0"
    assert _no_update_folders_left(repo)


def test_an_earlier_releases_backup_beside_a_plugin_that_does_not_load_is_put_back(repo):
    """An earlier release's update cut short: the new version half written."""
    _write(repo / PLUGIN_ID, _source(version="1.0.0"))
    (repo / PLUGIN_ID).rename(_earlier_backup(repo))
    _write(repo / PLUGIN_ID, BROKEN)

    plugin_update.restore_interrupted()

    assert _version_in(repo / PLUGIN_ID) == "1.0.0"
    assert _no_update_folders_left(repo)


def test_a_plugin_whose_dependency_is_in_deps_counts_as_loading(repo):
    """The start judges the plugin before the scan puts ``.deps`` on the
    path, so it puts it there first: a plugin that needs a package it
    brought is not taken for one that does not load."""
    deps = repo / ".deps"
    (deps / "acme_sdk_for_restore").mkdir(parents=True)
    (deps / "acme_sdk_for_restore" / "__init__.py").write_text("LEVEL = 1\n", encoding="utf-8")
    _write(repo / PLUGIN_ID, _source(version="2.0.0", body="import acme_sdk_for_restore"))
    leftover = _earlier_backup(repo)
    leftover.mkdir()
    (leftover / "README.md").write_text("Acme Widget\n", encoding="utf-8")
    path_before = list(sys.path)
    try:
        plugin_update.restore_interrupted()
    finally:
        sys.path[:] = path_before
        sys.modules.pop("acme_sdk_for_restore", None)

    assert _version_in(repo / PLUGIN_ID) == "2.0.0"
    assert _no_update_folders_left(repo)


async def test_an_update_sweeps_an_earlier_releases_leftover(repo, monkeypatch):
    from openavc.core.plugin_catalogs import COMMUNITY

    _write(repo / PLUGIN_ID, _source(version="1.0.0"))
    _write(_earlier_backup(repo), _source(version="0.9.0"))
    plugin_installer.load_installed(PLUGIN_ID, repo / PLUGIN_ID)

    async def download(plugin_id, file_url, plugin_dir, install):
        _write(plugin_dir, _source(version="2.0.0"))

    async def check(plugin_id, catalog):
        return None

    monkeypatch.setattr(plugin_installer, "_download_plugin", download)
    monkeypatch.setattr(plugin_installer, "_plugin_catalog_check", check)

    result = await plugin_update.update_plugin(PLUGIN_ID, COMMUNITY.file_url(f"utility/{PLUGIN_ID}"))

    assert result["status"] == "installed"
    assert _version_in(repo / PLUGIN_ID) == "2.0.0"
    assert _no_update_folders_left(repo)


def test_the_start_puts_an_interrupted_update_back_before_the_drivers_load(monkeypatch):
    """The plugin's drivers load with the driver library, so the working
    copy is back in place before that pass reads the plugin folders."""
    from openavc.core import engine_lifecycle

    order: list[str] = []
    monkeypatch.setattr(plugin_update, "restore_interrupted", lambda: order.append("restore"))
    monkeypatch.setattr(
        "openavc.drivers.driver_loader.load_builtin_drivers", lambda: order.append("drivers"),
    )

    engine_lifecycle.EngineLifecycleMixin._load_drivers_at_start(MagicMock())

    assert order == ["restore", "drivers"]


# ──── What the assistant and the Programmer are answered ────


async def test_the_assistant_enabling_a_plugin_that_did_not_load_is_told_so(repo, loader):
    from unittest.mock import AsyncMock, patch

    from openavc.cloud.ai_tool_handler import AIToolHandler

    _write(repo / PLUGIN_ID, BROKEN)
    loader.scan_plugins(repo)
    engine = MagicMock()
    engine.plugin_loader = loader
    agent = MagicMock()
    agent.send_message = AsyncMock()
    tools = AIToolHandler(agent, MagicMock(), MagicMock())

    with patch.object(tools, "_get_engine", return_value=engine):
        answer = await tools._enable_plugin({"plugin_id": PLUGIN_ID})

    assert answer == {"error": plugin_outcome.cloud_sentence(PLUGIN_ID)}
    engine.apply_project_edit.assert_not_called()


async def test_the_programmers_list_says_whether_the_project_turns_each_plugin_on(repo, loader):
    from openavc.api import plugins as plugin_routes
    from openavc.core.project_loader import PluginConfig

    _write(repo / PLUGIN_ID, BROKEN)
    _write(repo / "acme_other", _source("acme_other"))
    loader.scan_plugins(repo)
    engine = MagicMock()
    engine.plugin_loader = loader
    engine.project.plugins = {PLUGIN_ID: PluginConfig(enabled=True, config={})}
    plugin_routes.set_engine(engine)
    try:
        listed = {p["plugin_id"]: p for p in (await plugin_routes.list_plugins())["plugins"]}
        detail = await plugin_routes.get_plugin(PLUGIN_ID)
    finally:
        plugin_routes.set_engine(None)

    assert listed[PLUGIN_ID]["enabled"] is True
    assert listed[PLUGIN_ID]["status"] == "load_failed"
    assert listed["acme_other"]["enabled"] is False
    assert detail["enabled"] is True
    assert detail["status"] == "load_failed"


async def test_the_assistants_list_says_whether_the_project_turns_each_plugin_on(repo, loader):
    """The assistant's description of list_plugins says it shows whether
    each plugin is enabled, as the Programmer's list does."""
    from unittest.mock import AsyncMock

    from openavc.cloud.ai_tool_handler import AIToolHandler
    from openavc.core.project_loader import PluginConfig

    _write(repo / PLUGIN_ID, _source())
    _write(repo / "acme_other", _source("acme_other"))
    loader.scan_plugins(repo)
    engine = MagicMock()
    engine.plugin_loader = loader
    engine.project.plugins = {PLUGIN_ID: PluginConfig(enabled=True, config={})}
    agent = MagicMock()
    agent.send_message = AsyncMock()
    tools = AIToolHandler(agent, MagicMock(), MagicMock())
    tools._get_engine = lambda: engine

    listed = {p["plugin_id"]: p for p in await tools._list_plugins({})}

    assert listed[PLUGIN_ID]["enabled"] is True
    assert listed["acme_other"]["enabled"] is False
