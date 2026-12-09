"""A plugin for another system is refused at install, by every door that
installs from a catalog: the Programmer's Install and the AI assistant's
install_plugin. The refusal comes before its dependencies are installed or its
code loads, and leaves no folder behind; it says which systems the plugin runs
on and which this one is (core/plugin_platforms.py).

Each case runs the real installer; only the download is faked, writing an
invented plugin's source, and this system is said to be a Mac.
"""

from __future__ import annotations

import sys
from unittest.mock import MagicMock

import httpx
import pytest

from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import plugin_installer, plugin_loader
from openavc.core.plugin_catalogs import COMMUNITY
from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY
from openavc.main import app

PLUGIN_ID = "acme_widget"
URL = COMMUNITY.file_url(f"utility/{PLUGIN_ID}")
REFUSAL = f"Plugin '{PLUGIN_ID}' runs on Windows and Linux; this system is macOS."


def _source(platforms: str) -> str:
    return (
        "class AcmeWidget:\n"
        "    PLUGIN_INFO = {\n"
        f'        "id": "{PLUGIN_ID}", "name": "Acme Widget", "version": "1.0.0",\n'
        '        "author": "Acme", "description": "An invented plugin.",\n'
        '        "category": "utility", "license": "MIT",\n'
        f'        "platforms": {platforms}, "capabilities": [],\n'
        '        "dependencies": ["acme-sdk>=1.0"],\n'
        "    }\n"
        "\n"
        "    async def start(self, api):\n"
        "        pass\n"
        "\n"
        "    async def stop(self):\n"
        "        pass\n"
    )


FOR_WINDOWS_AND_LINUX = _source('["win_x64", "linux_x64", "linux_arm64"]')


class _Catalog:
    """The download writes ``source`` as the plugin's file; every dependency
    install is recorded."""

    def __init__(self, source: str) -> None:
        self.source = source
        self.dependencies: list[list[str]] = []

    async def download(self, plugin_id, file_url, plugin_dir, install):
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / f"{plugin_id}_plugin.py").write_text(self.source, encoding="utf-8")

    async def check(self, plugin_id, catalog):
        return None

    async def requirements(self, deps, deps_dir, plugin_id):
        self.dependencies.append(list(deps))
        return []


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "plugin_repo"
    repo.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(plugin_loader, "get_platform_id", lambda: "mac_arm64")
    registry = dict(_PLUGIN_CLASS_REGISTRY)
    plugin_installer._plugin_op_locks.clear()
    yield repo
    plugin_installer._plugin_op_locks.clear()
    _PLUGIN_CLASS_REGISTRY.clear()
    _PLUGIN_CLASS_REGISTRY.update(registry)
    for name in [m for m in sys.modules if m.startswith(f"plugin_{PLUGIN_ID}")]:
        sys.modules.pop(name, None)


def _catalog(monkeypatch, source: str) -> _Catalog:
    fake = _Catalog(source)
    monkeypatch.setattr(plugin_installer, "_download_plugin", fake.download)
    monkeypatch.setattr(plugin_installer, "_plugin_catalog_check", fake.check)
    monkeypatch.setattr(plugin_installer, "install_requirements", fake.requirements)
    return fake


def _nothing_left(repo, catalog: _Catalog) -> None:
    assert not (repo / PLUGIN_ID).exists()
    assert PLUGIN_ID not in _PLUGIN_CLASS_REGISTRY
    assert catalog.dependencies == []


async def test_the_programmers_install_refuses_a_plugin_for_another_system(repo, monkeypatch):
    catalog = _catalog(monkeypatch, FOR_WINDOWS_AND_LINUX)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        reply = await client.post(f"/api/plugins/{PLUGIN_ID}/install", json={"file_url": URL})

    assert reply.status_code == 400
    assert reply.json()["detail"] == REFUSAL
    _nothing_left(repo, catalog)


async def test_the_assistants_install_refuses_a_plugin_for_another_system(repo, monkeypatch):
    catalog = _catalog(monkeypatch, FOR_WINDOWS_AND_LINUX)
    tools = AIToolHandler(MagicMock(), MagicMock(), MagicMock())

    answer = await tools._install_plugin({"plugin_id": PLUGIN_ID, "file_url": URL})

    assert answer == {"error": REFUSAL}
    _nothing_left(repo, catalog)


async def test_a_plugin_for_this_system_installs(repo, monkeypatch):
    catalog = _catalog(monkeypatch, _source('["win_x64", "mac_arm64"]'))

    answer = await plugin_installer.install_plugin(PLUGIN_ID, URL)

    assert answer["status"] == "installed"
    assert catalog.dependencies == [["acme-sdk>=1.0"]]
