"""A plugin that comes with a project's bundle is installed the way an
install from a plugin catalog is: held to the plugin id rule, refused when it
needs a newer OpenAVC, its dependencies installed before its code loads, and
what needs attention said. A version installed here already is kept, and the
import says so when the project came with another.

Both doors that bring a bundle's plugins in are driven: the import into the
Project Library, and opening a library copy saved with a bundle. Only pip's
process is faked. The plugin is invented.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openavc.api.models import LibraryOpenRequest
from openavc.api.routes import project as project_routes
from openavc.core import (
    plugin_installer,
    plugin_loader,
    plugin_native_deps,
    plugin_outcome,
    plugin_wheels,
    project_library,
)
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY
from openavc.core.project_library import create_blank_project
from openavc.main import app
from openavc.version import __version__

PLUGIN_ID = "acme_widget"
SDK_MODULE = "acme_widget_sdk"
NEEDS_NEWER = '"min_openavc_version": "999.0.0",'


def _source(
    version: str = "1.0.0",
    *,
    dependencies: str = "[]",
    extra: str = "",
    before: str = "",
    platforms: str = '["all"]',
) -> str:
    return (
        f"{before}\n"
        "class AcmeWidget:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{PLUGIN_ID}", "name": "Acme Widget", "version": "{version}",\n'
        '        "author": "Acme", "description": "An invented plugin.",\n'
        '        "category": "utility", "license": "MIT",\n'
        f'        "platforms": {platforms}, "capabilities": [],\n'
        f'        "dependencies": {dependencies},\n'
        f"        {extra}\n"
        "    }\n"
        "\n"
        "    async def start(self, api):\n"
        "        pass\n"
        "\n"
        "    async def stop(self):\n"
        "        pass\n"
    )


def _project(pid: str, *uses: str) -> str:
    data = create_blank_project(pid, pid).model_dump(mode="json")
    data["plugins"] = {plugin_id: {"enabled": False, "config": {}} for plugin_id in uses}
    return json.dumps(data)


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buf.getvalue()


def _plugins(*plugins: tuple[str, str]) -> dict[str, str]:
    """Each (folder, source) as a project export packs it."""
    return {f"plugins/{folder}/{folder}_plugin.py": source for folder, source in plugins}


def _export(*plugins: tuple[str, str], uses: tuple[str, ...] = ()) -> bytes:
    return _zip({"project.avc": _project("hall", *uses), **_plugins(*plugins)})


class _Pip:
    """pip's process: each run exits with ``returncode``; ``writes`` is a
    module it puts in the target folder."""

    def __init__(self):
        self.returncode = 0
        self.writes: str | None = None
        self.runs: list[tuple] = []

    async def __call__(self, *argv, **_kwargs):
        self.runs.append(argv)
        target = Path(argv[argv.index("--target") + 1])
        if self.writes and self.returncode == 0:
            (target / f"{self.writes}.py").write_text("READY = True\n", encoding="utf-8")
        proc = MagicMock()
        proc.returncode = self.returncode
        proc.kill = MagicMock()
        proc.communicate = AsyncMock(return_value=(b"", b"ERROR: no route to host"))
        return proc


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "plugin_repo"
    repo.mkdir()
    library = tmp_path / "saved_projects"
    library.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    monkeypatch.setattr(plugin_native_deps, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr("openavc.system_config.PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(project_library, "_PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(project_library, "_lib_dir", lambda: library)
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
def pip(monkeypatch):
    fake = _Pip()
    monkeypatch.setattr(plugin_wheels.asyncio, "create_subprocess_exec", fake)
    monkeypatch.delattr(sys, "frozen", raising=False)
    return fake


@pytest.fixture
async def client(repo):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
        yield http


async def _import(client, content: bytes) -> dict:
    reply = await client.post("/api/library/import", files={"file": ("hall.zip", content, "application/zip")})
    assert reply.status_code == 200, reply.text
    return reply.json()


def _installed_here(repo: Path, source: str) -> None:
    """The plugin installed on this system already, as an install leaves it."""
    folder = repo / PLUGIN_ID
    folder.mkdir()
    (folder / f"{PLUGIN_ID}_plugin.py").write_text(source, encoding="utf-8")
    plugin_installer.load_installed(PLUGIN_ID, folder)


def _not_installed(plugin_id: str, why: str) -> str:
    return f"Plugin '{plugin_id}' came with this project but was not installed: {why}"


# ──── The plugin id rule ────


@pytest.mark.parametrize("folder", [".deps", "Acme_Widget", "acme.widget", "acme-widget"])
async def test_a_bundled_folder_that_is_not_a_plugin_id_is_not_installed(client, repo, folder):
    """The folder becomes one under the plugin folder, and the id names the
    plugin's state, so a bundle is held to the id rule every install is:
    '.deps' would have written into the packages every plugin shares."""
    answer = await _import(client, _export((folder, _source())))

    assert answer["installed_plugins"] == []
    assert not (repo / folder).exists()
    assert answer["warnings"] == [
        _not_installed(folder, f"Invalid plugin ID '{folder}': must be lowercase letters, numbers, and underscores only"),
    ]


# ──── The minimum OpenAVC version ────


async def test_a_bundled_plugin_that_needs_a_newer_openavc_is_not_installed(client, repo):
    answer = await _import(client, _export((PLUGIN_ID, _source(extra=NEEDS_NEWER)), uses=(PLUGIN_ID,)))

    assert answer["installed_plugins"] == []
    assert answer["missing_plugins"] == []
    assert not (repo / PLUGIN_ID).exists()
    assert PLUGIN_ID not in _PLUGIN_CLASS_REGISTRY
    assert answer["warnings"] == [
        _not_installed(
            PLUGIN_ID,
            f"it requires OpenAVC v999.0.0 or later, and this system runs v{__version__}. "
            "Update OpenAVC, then import the project again.",
        ),
    ]


# ──── The systems it runs on ────


async def test_a_bundled_plugin_for_another_system_is_not_installed(client, repo, monkeypatch):
    """A line in the import's warnings, and the project imports: the
    plugin's files are not kept and its code never loads."""
    monkeypatch.setattr(plugin_loader, "get_platform_id", lambda: "mac_arm64")
    source = _source(platforms='["win_x64", "linux_x64", "linux_arm64"]')

    answer = await _import(client, _export((PLUGIN_ID, source), uses=(PLUGIN_ID,)))

    assert answer["installed_plugins"] == []
    assert not (repo / PLUGIN_ID).exists()
    assert PLUGIN_ID not in _PLUGIN_CLASS_REGISTRY
    assert answer["warnings"] == [
        _not_installed(PLUGIN_ID, "it runs on Windows and Linux; this system is macOS."),
    ]


# ──── Its dependencies ────


async def test_a_bundled_plugin_has_its_dependencies_installed_before_its_code_loads(client, repo, pip):
    pip.writes = SDK_MODULE
    source = _source(dependencies='["acme-sdk>=1.0"]', before=f"import {SDK_MODULE}")

    answer = await _import(client, _export((PLUGIN_ID, source)))

    assert len(pip.runs) == 1
    assert answer["installed_plugins"] == [PLUGIN_ID]
    assert answer["warnings"] == []
    assert PLUGIN_ID in _PLUGIN_CLASS_REGISTRY
    assert plugin_outcome.read(repo / PLUGIN_ID) is None


async def test_a_bundled_plugin_whose_dependency_fails_says_what_needs_attention(client, repo, pip):
    pip.returncode = 1

    answer = await _import(client, _export((PLUGIN_ID, _source(dependencies='["acme-sdk>=1.0"]'))))

    assert answer["installed_plugins"] == [PLUGIN_ID]
    assert answer["warnings"] == [
        f"Plugin '{PLUGIN_ID}' came with this project and was installed, but needs attention: "
        "acme-sdk>=1.0 could not be installed (pip could not install it; the Log has pip's message). "
        "Check the Plugins page.",
    ]
    assert PLUGIN_ID in _PLUGIN_CLASS_REGISTRY
    assert plugin_outcome.read(repo / PLUGIN_ID).status == plugin_outcome.NEEDS_ATTENTION


async def test_a_bundled_plugin_whose_code_does_not_load_is_installed_and_says_so(client, repo):
    answer = await _import(client, _export((PLUGIN_ID, _source(before="raise ImportError('acme')"))))

    assert answer["installed_plugins"] == [PLUGIN_ID]
    assert answer["warnings"] == [
        f"Plugin '{PLUGIN_ID}' came with this project but did not load on this system. Check the Plugins page.",
    ]
    assert plugin_outcome.read(repo / PLUGIN_ID).status == plugin_outcome.LOAD_FAILED


# ──── A version installed here ────


async def test_an_import_says_it_kept_the_version_installed_here(client, repo):
    _installed_here(repo, _source("1.0.0"))

    answer = await _import(client, _export((PLUGIN_ID, _source("1.2.0"))))

    assert answer["installed_plugins"] == []
    assert answer["warnings"] == [
        f"Plugin '{PLUGIN_ID}' is already installed here at version 1.0.0, "
        "so this project's copy (version 1.2.0) was not installed.",
    ]
    assert '"version": "1.0.0"' in (repo / PLUGIN_ID / f"{PLUGIN_ID}_plugin.py").read_text(encoding="utf-8")


async def test_the_same_version_installed_here_is_kept_without_a_word(client, repo):
    _installed_here(repo, _source("1.0.0"))

    answer = await _import(client, _export((PLUGIN_ID, _source("1.0.0"))))

    assert answer["installed_plugins"] == []
    assert answer["warnings"] == []


async def test_a_kept_plugin_whose_code_did_not_load_is_named(client, repo):
    _installed_here(repo, _source("1.0.0", before="raise ImportError('acme')"))

    answer = await _import(client, _export((PLUGIN_ID, _source("1.0.0")), uses=(PLUGIN_ID,)))

    assert answer["missing_plugins"] == []
    assert answer["warnings"] == [
        f"Plugin '{PLUGIN_ID}' is installed on this system but did not load. Check the Plugins page.",
    ]


# ──── Opening a library copy saved with a bundle ────


@pytest.fixture
def engine(tmp_path: Path, monkeypatch):
    active = tmp_path / "active"
    active.mkdir()
    stub = MagicMock()
    stub.project_path = active / "project.avc"
    stub.broadcast_ws = AsyncMock()
    stub.reload_project = AsyncMock()
    stub.replace_with = AsyncMock()
    stub.logins_needed = MagicMock(return_value=[])
    stub.plugin_logins_needed = MagicMock(return_value=[])
    monkeypatch.setattr(project_routes, "_get_engine", lambda: stub)
    monkeypatch.setattr("openavc.core.backup_manager.create_backup", lambda *a, **k: None)
    monkeypatch.setattr("openavc.api.routes.drivers.announce_drivers_changed", AsyncMock())
    return stub


def _saved_with_bundle(*plugins: tuple[str, str]) -> None:
    saved = project_library._lib_dir() / "acme_room"
    saved.mkdir()
    (saved / "project.avc").write_text(_project("acme_room"), encoding="utf-8")
    (saved / "bundle.zip").write_bytes(_zip(_plugins(*plugins)))


async def test_an_opened_copy_installs_its_bundled_plugin_with_its_dependencies(repo, engine, pip):
    pip.writes = SDK_MODULE
    _saved_with_bundle((PLUGIN_ID, _source(dependencies='["acme-sdk>=1.0"]', before=f"import {SDK_MODULE}")))

    answer = await project_routes.open_from_library(LibraryOpenRequest(library_id="acme_room", project_name="Acme Room"))

    assert len(pip.runs) == 1
    assert answer["installed_plugins"] == [PLUGIN_ID]
    assert answer["warnings"] == []
    assert PLUGIN_ID in _PLUGIN_CLASS_REGISTRY
    engine.replace_with.assert_awaited_once()


async def test_an_opened_copy_leaves_out_a_bundled_plugin_that_needs_a_newer_openavc(repo, engine):
    _saved_with_bundle((PLUGIN_ID, _source(extra=NEEDS_NEWER)))

    answer = await project_routes.open_from_library(LibraryOpenRequest(library_id="acme_room", project_name="Acme Room"))

    assert answer["installed_plugins"] == []
    assert not (repo / PLUGIN_ID).exists()
    assert answer["warnings"] == [
        _not_installed(
            PLUGIN_ID,
            f"it requires OpenAVC v999.0.0 or later, and this system runs v{__version__}. "
            "Update OpenAVC, then open the project again.",
        ),
    ]
