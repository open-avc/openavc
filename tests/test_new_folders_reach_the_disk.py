"""A folder the server writes new is on disk before the server says it is done.

A file written new into a folder made for it (a plugin's install, a package a
plugin needs, a Project Library copy, a starter project) is written out some
seconds later by itself, and a power cut before then leaves it there, empty:
a plugin that does not load, a saved project that does not open. So the owner
of the folder flushes it (``utils/fileio.flush_tree``), and these tests read
what was flushed: every file as it stands at the end, and the folder's own
name in the folder above it.

A file written with a plain ``write_text`` or ``write_bytes`` is held to a
list too, each with who flushes it or why nothing need.
"""

from __future__ import annotations

import ast
import io
import os
import sys
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

import openavc
from openavc.core import plugin_installer, plugin_loader, plugin_wheels, project_library
from openavc.core.project_library import create_blank_project
from openavc.utils import fileio

PACKAGE = Path(openavc.__file__).parent


@pytest.fixture
def not_on_disk(monkeypatch):
    """The files and folders under a root whose contents now are not what was
    last flushed, as paths below the root's own folder."""
    flushed: dict[int, tuple[int, int]] = {}
    real = os.fsync

    def fsync(fd: int) -> None:
        now = os.fstat(fd)
        flushed[now.st_ino] = (now.st_size, now.st_mtime_ns)
        real(fd)

    monkeypatch.setattr(fileio.os, "fsync", fsync)

    def left(root: Path) -> list[str]:
        files = [path for path in root.rglob("*") if path.is_file()]
        folders = [] if os.name == "nt" else [root.parent, root, *(p for p in root.rglob("*") if p.is_dir())]
        return sorted(
            path.relative_to(root.parent).as_posix() for path in (*files, *folders)
            if flushed.get(path.stat().st_ino) != (path.stat().st_size, path.stat().st_mtime_ns)
        )

    return left


# --- a plugin ------------------------------------------------------------------


_SOURCE = '''
class AcmeWidget:
    PLUGIN_INFO = {
        "id": "acme_widget", "name": "Acme Widget", "version": "1.0.0", "author": "Acme",
        "description": "An invented plugin.", "category": "utility", "license": "MIT",
        "platforms": ["all"], "capabilities": [], "dependencies": DEPENDENCIES,
    }

    async def start(self, api):
        pass

    async def stop(self):
        pass
'''


@pytest.fixture
def plugin_repo(tmp_path, monkeypatch):
    repo = tmp_path / "plugin_repo"
    repo.mkdir()
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", repo)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    # An install puts .deps on the import path, where the next test would
    # find this one's packages.
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield repo
    plugin_loader.unregister_plugin_class("acme_widget")


async def _put(folder: Path) -> None:
    (folder / "helpers").mkdir(parents=True)
    (folder / "acme_widget_plugin.py").write_text(_SOURCE.replace("DEPENDENCIES", '["acme-sdk"]'), encoding="utf-8")
    (folder / "helpers" / "words.txt").write_text("words", encoding="utf-8")


async def test_an_installed_plugin_and_what_it_needs_are_on_disk(plugin_repo, not_on_disk, monkeypatch):
    async def pip(*argv, **_kwargs):
        package = Path(argv[argv.index("--target") + 1]) / "acme_sdk"
        package.mkdir()
        (package / "__init__.py").write_text("READY = True\n", encoding="utf-8")
        return MagicMock(communicate=AsyncMock(return_value=(b"", b"")), returncode=0)

    monkeypatch.setattr(plugin_wheels.asyncio, "create_subprocess_exec", pip)

    answer = await plugin_installer.install_files("acme_widget", _put)

    assert answer["status"] == "installed"
    assert (plugin_repo / ".deps" / "acme_sdk" / "__init__.py").exists()
    assert not_on_disk(plugin_repo / "acme_widget") == []
    assert not_on_disk(plugin_repo / ".deps") == []


async def test_a_plugin_kept_with_a_dependency_unmet_is_on_disk_with_its_record(
    plugin_repo, not_on_disk, monkeypatch,
):
    async def pip(*_argv, **_kwargs):
        return MagicMock(communicate=AsyncMock(return_value=(b"", b"no")), returncode=1)

    monkeypatch.setattr(plugin_wheels.asyncio, "create_subprocess_exec", pip)

    answer = await plugin_installer.install_files("acme_widget", _put)

    assert answer["needs_attention"]
    assert not_on_disk(plugin_repo / "acme_widget") == []


def test_a_wheel_unpacked_beside_other_packages_is_on_disk(tmp_path, not_on_disk):
    deps = tmp_path / ".deps"
    deps.mkdir()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as wheel:
        wheel.writestr("acme_sdk/__init__.py", "READY = True\n")
        wheel.writestr("acme_sdk/deep/er.py", "x = 1\n")
        wheel.writestr("acme_sdk-1.0.dist-info/METADATA", "Name: acme-sdk\nVersion: 1.0\n")

    plugin_wheels._extract_wheel(archive.getvalue(), deps)

    assert (deps / "acme_sdk" / "deep" / "er.py").exists()
    # The folder above .deps gained no name: .deps was there already.
    assert [name for name in not_on_disk(deps) if name != "."] == []


# --- a project in the library ----------------------------------------------------


@pytest.fixture
def library(tmp_path, monkeypatch):
    lib = tmp_path / "library"
    lib.mkdir()
    monkeypatch.setattr(project_library.config, "SAVED_PROJECTS_DIR", lib)
    return lib


@pytest.fixture
def room(tmp_path):
    """A running project's folder, a file in each of its trees."""
    folder = tmp_path / "room"
    for name in ("scripts/on_start.py", "assets/plan.png", "ui/dial/index.html", "themes/night.json"):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    return folder


def _save(room: Path) -> None:
    project_library.save_to_library(
        "saved", create_blank_project("saved", "Saved"), room / "scripts", "Saved", "",
        assets_dir=room / "assets", ui_dir=room / "ui", themes_dir=room / "themes",
    )


def test_a_project_saved_to_the_library_is_on_disk(library, room, not_on_disk):
    _save(room)
    assert (library / "saved" / "themes" / "night.json").exists()
    assert not_on_disk(library / "saved") == []


def test_a_duplicate_is_on_disk(library, room, not_on_disk):
    _save(room)
    project_library.duplicate_project("saved", "copy", "Copy")
    assert (library / "copy" / "ui" / "dial" / "index.html").exists()
    assert not_on_disk(library / "copy") == []


def test_the_starter_projects_are_on_disk_before_they_are_marked_seeded(library, not_on_disk, monkeypatch):
    """Seeded once, behind a marker: one that came back empty stays empty."""
    unflushed: list[str] = []
    touch = Path.touch

    def marking(path: Path, *args, **kwargs) -> None:
        if path.name == ".seeded":
            unflushed.extend(name for copy in library.iterdir() for name in not_on_disk(copy))
        touch(path, *args, **kwargs)

    monkeypatch.setattr(Path, "touch", marking)
    project_library.ensure_starter_projects()
    assert (library / ".seeded").exists() and len(list(library.glob("*/project.avc"))) > 1
    assert unflushed == []


# --- every other plain write -------------------------------------------------------

_GENERATOR = "a developer's generator: its output is committed, never kept by a running server"
_FOLDERS_OWNER = "into a folder its caller flushes whole before it is put in place"

# module (relative to the package) -> (how many plain writes, why each is safe)
PLAIN_WRITES: dict[str, tuple[int, str]] = {
    "utils/generated.py": (1, _GENERATOR),
    "ui/minimums_gen.py": (1, _GENERATOR),
    "ui/guide_gen.py": (1, _GENERATOR),
    "core/script_api_gen.py": (1, _GENERATOR),
    "drivers/driver_change.py": (1, "staged, then put in place with replace_durably"),
    "drivers/driver_loader.py": (1, "a probe in a temporary folder"),
    "core/custom_ui.py": (1, _FOLDERS_OWNER),
    "core/asset_tree.py": (1, _FOLDERS_OWNER),
    "core/theme_tree.py": (1, _FOLDERS_OWNER),
    "core/project_library.py": (3, "a copy flushed whole (flush_tree) before it is in the library"),
    "core/backup_manager.py": (2, _FOLDERS_OWNER),
    "core/plugin_installer.py": (3, "the install flushes the plugin's folder (_install_into)"),
    "core/bundled_plugins.py": (1, "the install flushes the plugin's folder (_install_into)"),
    "core/plugin_wheels.py": (1, "the wheel flushes what it unpacked (_extract_wheel)"),
    "core/file_staging.py": (2, "a file on its way to or from a device: nothing is kept past a restart"),
    "updater/manager.py": (1, "a download's signature: one lost is fetched again with the update"),
    "updater/rollback.py": (2, "a scheduled task's definition, and a helper's empty scratch file"),
}


def _plain_writes(source: str) -> int:
    return sum(
        isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("write_text", "write_bytes")
        for node in ast.walk(ast.parse(source))
    )


def test_a_file_the_server_keeps_is_never_written_over_in_place():
    found = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        module = path.relative_to(PACKAGE).as_posix()
        count = _plain_writes(path.read_text(encoding="utf-8"))
        if count and not module.startswith("simulator/"):
            found[module] = count
    allowed = {module: count for module, (count, _why) in PLAIN_WRITES.items()}
    assert found == allowed, (
        "Write a file the server keeps with utils/fileio.atomic_write_text or atomic_write_bytes, "
        "so a power cut leaves the old one or the new one, whole. One written into a new folder its "
        "owner flushes, or that nothing keeps, goes in PLAIN_WRITES with why."
    )
