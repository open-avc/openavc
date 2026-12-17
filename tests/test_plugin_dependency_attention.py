"""A plugin whose dependency could not be installed is installed, and says
what needs attention until a retry installs it.

An install keeps the plugin's files when a dependency fails: pip exits with
an error or runs out of time, the frozen build cannot download a package, or
a native library cannot be fetched or has no download for this system. The
install answers "installed" with what needs attention, each line naming the
package and why, in OpenAVC's own words; the plugin's outcome record
(``core/plugin_outcome.py``) keeps those lines beside whether its code loaded,
so the Installed list, the plugin's page and Browse read them after a
restart too. Enable is still allowed. A Retry runs the dependency stage
again, and nothing else; the lines go once nothing is left unmet.

A requirement the shared plugin package folder already holds at another
version is kept there (pip's ``--target`` never replaces it, and another
plugin may use it), so it is a line of its own, with no Retry: a retry
cannot change it.

Only the network is faked: pip's process, PyPI and a native download. The
plugin is invented.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openavc.api import plugins as plugin_routes
from openavc.api import rest
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import plugin_installer, plugin_native_deps, plugin_outcome, plugin_wheels
from openavc.core.event_bus import EventBus
from openavc.core.plugin_catalogs import COMMUNITY
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY, PluginLoader
from openavc.core.project_loader import PluginConfig, ProjectConfig, ProjectMeta
from openavc.core.state_store import StateStore
from openavc.main import app

PLUGIN_ID = "acme_widget"
URL = COMMUNITY.file_url(f"utility/{PLUGIN_ID}")
SDK_MODULE = "acme_widget_sdk"

PIP_FAILED = "acme-sdk>=1.0 could not be installed (pip could not install it; the Log has pip's message)"


def _source(
    version: str = "1.0.0",
    *,
    dependencies: str = '["acme-sdk>=1.0"]',
    native: str = "[]",
    before: str = "",
) -> str:
    return (
        f"{before}\n"
        "class AcmeWidget:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{PLUGIN_ID}", "name": "Acme Widget", "version": "{version}",\n'
        '        "author": "Acme", "description": "An invented plugin.",\n'
        '        "category": "utility", "license": "MIT",\n'
        '        "platforms": ["all"], "capabilities": [],\n'
        f'        "dependencies": {dependencies},\n'
        f'        "native_dependencies": {native},\n'
        "    }\n"
        "\n"
        "    async def start(self, api):\n"
        "        pass\n"
        "\n"
        "    async def stop(self):\n"
        "        pass\n"
    )


class _Catalog:
    """The download: each install writes ``source`` as the plugin's file,
    and counts how often it was asked."""

    def __init__(self):
        self.source = _source()
        self.downloads = 0

    async def download(self, plugin_id, file_url, plugin_dir, install):
        self.downloads += 1
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / f"{plugin_id}_plugin.py").write_text(self.source, encoding="utf-8")

    async def check(self, plugin_id, catalog):
        return None


class _Pip:
    """pip's process: each run exits with ``returncode``, or runs out of time
    when ``times_out``; ``writes`` is a module it puts in the target folder."""

    def __init__(self):
        self.returncode = 0
        self.times_out = False
        self.writes: str | None = None
        #: As pip's --target does: a version record for each package it is
        #: given, whether or not the package's code went in.
        self.records = False
        self.runs: list[tuple] = []

    async def __call__(self, *argv, **_kwargs):
        self.runs.append(argv)
        target = Path(argv[argv.index("--target") + 1])
        proc = MagicMock()
        proc.returncode = self.returncode
        proc.kill = MagicMock()
        answers = [asyncio.TimeoutError()] if self.times_out else []
        if self.writes and self.returncode == 0 and not self.times_out:
            (target / f"{self.writes}.py").write_text("READY = True\n", encoding="utf-8")
        if self.records and self.returncode == 0:
            for req in argv[argv.index("--target") + 2:]:
                name = req.split(">")[0].replace("-", "_")
                (target / f"{name}-9.0.0.dist-info").mkdir(exist_ok=True)
                (target / f"{name}-9.0.0.dist-info" / "METADATA").write_text(
                    f"Metadata-Version: 2.1\nName: {req.split('>')[0]}\nVersion: 9.0.0\n", encoding="utf-8",
                )
        proc.communicate = AsyncMock(side_effect=[*answers, (b"", b"ERROR: no route to host")])
        return proc


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "plugin_repo"
    repo.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    monkeypatch.setattr(plugin_native_deps, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr("openavc.system_config.PLUGIN_REPO_DIR", repo)
    registry = dict(_PLUGIN_CLASS_REGISTRY)
    path = list(sys.path)
    plugin_installer._plugin_op_locks.clear()
    yield repo
    plugin_installer._plugin_op_locks.clear()
    _PLUGIN_CLASS_REGISTRY.clear()
    _PLUGIN_CLASS_REGISTRY.update(registry)
    sys.path[:] = path
    for name in [m for m in sys.modules if m.startswith((f"plugin_{PLUGIN_ID}", SDK_MODULE))]:
        sys.modules.pop(name, None)


@pytest.fixture
def catalog(monkeypatch):
    fake = _Catalog()
    monkeypatch.setattr(plugin_installer, "_download_plugin", fake.download)
    monkeypatch.setattr(plugin_installer, "_plugin_catalog_check", fake.check)
    return fake


@pytest.fixture
def pip(monkeypatch):
    fake = _Pip()
    monkeypatch.setattr(plugin_wheels.asyncio, "create_subprocess_exec", fake)
    monkeypatch.delattr(sys, "frozen", raising=False)
    return fake


@pytest.fixture
def loader(repo):
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return PluginLoader(state, events, MagicMock(), MagicMock())


def _lines(*texts: str, retry: bool = True) -> list[dict]:
    return [{"text": text, "retry": retry} for text in texts]


def _a_copy_in_the_shared_folder(repo: Path, version: str) -> None:
    """acme-sdk ``version`` in the folder every plugin's packages share."""
    info = repo / ".deps" / f"acme_sdk-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: acme-sdk\nVersion: {version}\n", encoding="utf-8")


# ──── An install whose dependency fails keeps the plugin ────


async def test_a_failed_pip_run_keeps_the_plugin_and_says_what_needs_attention(repo, catalog, pip):
    pip.returncode = 1

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer == {"status": "installed", "plugin_id": PLUGIN_ID, "needs_attention": _lines(PIP_FAILED)}
    assert (repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py").is_file()
    assert PLUGIN_ID in _PLUGIN_CLASS_REGISTRY
    assert plugin_outcome.read(repo / PLUGIN_ID).status == plugin_outcome.NEEDS_ATTENTION


async def test_pip_that_runs_out_of_time_names_each_package(repo, catalog, pip):
    pip.times_out = True
    catalog.source = _source(dependencies='["acme-sdk>=1.0", "acme-extras"]')

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "acme-sdk>=1.0 could not be installed (pip did not finish within 2 minutes)",
        "acme-extras could not be installed (pip did not finish within 2 minutes)",
    )


async def test_an_install_whose_dependencies_all_install_says_nothing_more(repo, catalog, pip):
    pip.writes = SDK_MODULE

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer == {"status": "installed", "plugin_id": PLUGIN_ID}
    assert plugin_outcome.read(repo / PLUGIN_ID) is None


async def test_a_copy_the_shared_folder_keeps_is_named_with_no_retry(repo, catalog, pip):
    """pip's --target keeps a package already in the folder and exits 0."""
    _a_copy_in_the_shared_folder(repo, "1.0.0")
    catalog.source = _source(dependencies='["acme-sdk>=2.0"]')

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "acme-sdk>=2.0 could not be installed "
        "(the acme-sdk 1.0.0 installed for plugins, which another plugin may use, is kept)",
        retry=False,
    )


async def test_a_copy_that_meets_the_requirement_is_not_named(repo, catalog, pip):
    _a_copy_in_the_shared_folder(repo, "2.1.0")
    catalog.source = _source(dependencies='["acme-sdk>=2.0"]')

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert "needs_attention" not in answer


# ──── The frozen build's own download ────


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)


async def test_a_frozen_download_that_fails_offers_a_retry(repo, catalog, frozen, monkeypatch):
    async def unreachable(client, requirement):
        raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(plugin_wheels, "_find_best_wheel", unreachable)

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines("acme-sdk>=1.0 could not be installed (its download from PyPI failed)")


async def test_a_frozen_install_with_no_release_for_this_system_offers_no_retry(repo, catalog, frozen, monkeypatch):
    async def nothing(client, requirement):
        return None, None

    monkeypatch.setattr(plugin_wheels, "_find_best_wheel", nothing)

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "acme-sdk>=1.0 could not be installed (PyPI has no release of it that installs on this system)",
        retry=False,
    )


async def test_a_frozen_install_names_a_copy_it_keeps(repo, catalog, frozen):
    _a_copy_in_the_shared_folder(repo, "1.0.0")
    catalog.source = _source(dependencies='["acme-sdk>=2.0"]')

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "acme-sdk>=2.0 could not be installed "
        "(the acme-sdk 1.0.0 installed for plugins, which another plugin may use, is kept)",
        retry=False,
    )


async def test_a_frozen_requirement_that_is_not_one_is_named(repo, catalog, frozen):
    catalog.source = _source(dependencies='["acme-sdk>>1"]')

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "acme-sdk>>1 could not be installed (it is not a valid requirement)", retry=False,
    )


# ──── A native library ────


def _native(platforms: str, *, required: bool = True) -> str:
    return (
        '[{"id": "acme_lib", "name": "Acme Lib", "license": "MIT", '
        f'"required": {required}, "check": {{"type": "env_var", "key": "ACME_LIB_NEVER_SET"}}, '
        f'"platforms": {platforms}}}]'
    )


@pytest.fixture
def platform(monkeypatch):
    monkeypatch.setattr("openavc.core.plugin_loader.get_platform_id", lambda: "linux_x64")
    monkeypatch.delenv("ACME_LIB_NEVER_SET", raising=False)


async def test_a_required_library_with_no_download_for_this_system_is_named(repo, catalog, pip, platform):
    catalog.source = _source(dependencies="[]", native=_native('{"win_x64": {"install_cmd": "acme"}}'))

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "Acme Lib could not be installed (the plugin names no download of it for this system)", retry=False,
    )


async def test_an_optional_library_with_no_download_for_this_system_is_not_named(repo, catalog, pip, platform):
    catalog.source = _source(
        dependencies="[]", native=_native('{"win_x64": {"install_cmd": "acme"}}', required=False),
    )

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert "needs_attention" not in answer


async def test_a_library_whose_download_fails_offers_a_retry(repo, catalog, pip, platform, monkeypatch):
    async def unreachable(dep_name, platform_info, deps_dir):
        raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(plugin_native_deps, "_install_native_dep_archive", unreachable)
    catalog.source = _source(
        dependencies="[]",
        native=_native('{"linux_x64": {"type": "zip", "url": "https://example.com/a.zip", "extract": "a.so"}}'),
    )

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines("Acme Lib could not be installed (its download failed)")


async def test_a_library_whose_download_is_not_the_file_named_says_so_and_offers_no_retry(
    repo, catalog, pip, platform, monkeypatch,
):
    async def another_file(dep_name, platform_info, deps_dir):
        raise plugin_native_deps.DigestMismatch("not the file named")

    monkeypatch.setattr(plugin_native_deps, "_install_native_dep_archive", another_file)
    catalog.source = _source(
        dependencies="[]",
        native=_native('{"linux_x64": {"type": "zip", "url": "https://example.com/a.zip", "extract": "a.so"}}'),
    )

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines(
        "Acme Lib could not be installed (the downloaded file did not match the one the plugin names)",
        retry=False,
    )


async def test_a_library_whose_install_command_fails_offers_a_retry(repo, catalog, pip, platform, monkeypatch):
    monkeypatch.setattr(
        plugin_native_deps.subprocess, "run", MagicMock(return_value=MagicMock(returncode=1, stderr="denied")),
    )
    catalog.source = _source(dependencies="[]", native=_native('{"linux_x64": {"install_cmd": "acme-install"}}'))

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["needs_attention"] == _lines("Acme Lib could not be installed (its install command failed)")


# ──── The record keeps it, and every list reads it ────


async def test_every_list_reads_what_needs_attention_and_enable_is_still_offered(repo, catalog, pip, loader):
    pip.returncode = 1
    await plugin_installer.install_plugin(PLUGIN_ID, URL)

    listed = next(p for p in loader.list_plugins() if p["plugin_id"] == PLUGIN_ID)
    assert listed["status"] == "stopped"
    assert listed["needs_attention"] == _lines(PIP_FAILED)
    assert loader.get_plugin_info(PLUGIN_ID)["needs_attention"] == _lines(PIP_FAILED)
    browse = plugin_installer.list_installed_plugins()[0]
    assert browse["status"] == "loaded"
    assert browse["needs_attention"] == _lines(PIP_FAILED)


async def test_the_notice_outlives_a_restart(repo, catalog, pip, loader):
    pip.returncode = 1
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    _PLUGIN_CLASS_REGISTRY.pop(PLUGIN_ID)

    loader.scan_plugins(repo)

    assert loader.get_plugin_info(PLUGIN_ID)["needs_attention"] == _lines(PIP_FAILED)


async def test_code_that_does_not_load_for_want_of_its_package_says_both(repo, catalog, pip, loader):
    pip.returncode = 1
    catalog.source = _source(before=f"import {SDK_MODULE}")

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["status"] == "load_failed"
    assert SDK_MODULE in answer["error"]
    assert answer["needs_attention"] == _lines(PIP_FAILED)
    listed = next(p for p in loader.list_plugins() if p["plugin_id"] == PLUGIN_ID)
    assert listed["status"] == "load_failed"
    assert listed["needs_attention"] == _lines(PIP_FAILED)
    loader.scan_plugins(repo)
    assert plugin_outcome.read(repo / PLUGIN_ID).unmet[0].package == "acme-sdk>=1.0"


# ──── Retry runs the dependency stage again ────


async def test_a_retry_installs_only_the_dependencies_and_the_notice_goes(repo, catalog, pip):
    pip.returncode = 1
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    pip.returncode = 0

    answer = await plugin_installer.retry_dependencies(PLUGIN_ID)

    assert answer == {"status": "installed", "plugin_id": PLUGIN_ID}
    assert catalog.downloads == 1
    assert len(pip.runs) == 2
    assert plugin_outcome.read(repo / PLUGIN_ID) is None


async def test_a_retry_that_fails_again_keeps_the_notice(repo, catalog, pip):
    pip.returncode = 1
    await plugin_installer.install_plugin(PLUGIN_ID, URL)

    answer = await plugin_installer.retry_dependencies(PLUGIN_ID)

    assert answer["needs_attention"] == _lines(PIP_FAILED)
    assert plugin_outcome.read(repo / PLUGIN_ID).status == plugin_outcome.NEEDS_ATTENTION


async def test_a_retry_loads_code_that_waited_for_its_package(repo, catalog, pip):
    pip.returncode = 1
    catalog.source = _source(before=f"import {SDK_MODULE}")
    assert (await plugin_installer.install_plugin(PLUGIN_ID, URL))["status"] == "load_failed"
    pip.returncode = 0
    pip.writes = SDK_MODULE

    answer = await plugin_installer.retry_dependencies(PLUGIN_ID)

    assert answer == {"status": "installed", "plugin_id": PLUGIN_ID}
    assert PLUGIN_ID in _PLUGIN_CLASS_REGISTRY
    assert plugin_outcome.read(repo / PLUGIN_ID) is None


async def test_a_retry_of_a_plugin_not_installed_is_refused(repo, pip):
    with pytest.raises(ValueError, match="is not installed"):
        await plugin_installer.retry_dependencies(PLUGIN_ID)
    with pytest.raises(ValueError, match="Invalid plugin ID"):
        await plugin_installer.retry_dependencies("../outside")


# ──── The doors ────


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


async def test_the_retry_door(engine, client, repo, catalog, pip):
    pip.returncode = 1
    await plugin_installer.install_plugin(PLUGIN_ID, URL)

    again = await client.post(f"/api/plugins/{PLUGIN_ID}/retry-dependencies")
    pip.returncode = 0
    done = await client.post(f"/api/plugins/{PLUGIN_ID}/retry-dependencies")
    missing = await client.post("/api/plugins/acme_other/retry-dependencies")
    invalid = await client.post("/api/plugins/Acme-Widget/retry-dependencies")

    assert again.status_code == 200 and again.json()["needs_attention"] == _lines(PIP_FAILED)
    assert done.status_code == 200 and done.json() == {"status": "installed", "plugin_id": PLUGIN_ID}
    assert missing.status_code == 404
    assert invalid.status_code == 400


async def test_an_update_whose_new_package_fails_is_kept_once_it_starts_and_says_so(engine, client, repo, catalog, pip):
    pip.writes = SDK_MODULE
    catalog.source = _source(dependencies="[]")
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={},
        plugins={PLUGIN_ID: PluginConfig(enabled=True, config={})},
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()
    pip.returncode = 1
    catalog.source = _source("2.0.0")

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/update", json={"file_url": URL})

    assert reply.status_code == 200, reply.text
    assert reply.json() == {
        "status": "installed", "plugin_id": PLUGIN_ID, "restarted": True, "needs_attention": _lines(PIP_FAILED),
    }
    assert engine.plugin_loader.is_running(PLUGIN_ID)


async def test_the_assistants_install_is_told_what_needs_attention(repo, catalog, pip):
    pip.returncode = 1
    assistant = AIToolHandler(MagicMock(), MagicMock(), MagicMock(emit=AsyncMock()))

    answer = await assistant._install_plugin({"plugin_id": PLUGIN_ID, "file_url": URL})

    assert answer["status"] == "installed"
    assert answer["needs_attention"] == _lines(PIP_FAILED)


async def test_a_retry_that_loads_a_plugin_the_project_turns_on_lists_it_ready_to_enable(engine, client, repo, catalog, pip):
    pip.returncode = 1
    catalog.source = _source(before=f"import {SDK_MODULE}")
    await plugin_installer.install_plugin(PLUGIN_ID, URL)
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), devices=[], connections={},
        plugins={PLUGIN_ID: PluginConfig(enabled=True, config={})},
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()
    assert engine.plugin_loader.get_plugin_status(PLUGIN_ID) == "load_failed"
    pip.returncode = 0
    pip.writes = SDK_MODULE

    reply = await client.post(f"/api/plugins/{PLUGIN_ID}/retry-dependencies")

    assert reply.json() == {"status": "installed", "plugin_id": PLUGIN_ID}
    listed = next(p for p in (await client.get("/api/plugins")).json()["plugins"] if p["plugin_id"] == PLUGIN_ID)
    assert listed["status"] == "stopped"
    assert "needs_attention" not in listed


async def test_a_kept_copy_stays_named_after_another_dependency_run(repo, catalog, pip):
    """pip is never given a package the folder holds already: its --target
    would keep the code and write a second version record beside it, and the
    next run could no longer tell which version is there."""
    _a_copy_in_the_shared_folder(repo, "1.0.0")
    pip.records = True
    catalog.source = _source(dependencies='["acme-sdk>=2.0", "acme-extras"]')
    kept = _lines(
        "acme-sdk>=2.0 could not be installed "
        "(the acme-sdk 1.0.0 installed for plugins, which another plugin may use, is kept)",
        retry=False,
    )
    assert (await plugin_installer.install_plugin(PLUGIN_ID, URL))["needs_attention"] == kept

    answer = await plugin_installer.retry_dependencies(PLUGIN_ID)

    assert answer["needs_attention"] == kept
    assert all("acme-sdk>=2.0" not in run for run in pip.runs)
    assert sorted(p.name for p in (repo / ".deps").glob("acme_sdk-*.dist-info")) == ["acme_sdk-1.0.0.dist-info"]
