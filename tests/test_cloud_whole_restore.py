"""A whole cloud backup restored, the system's half (cloud/whole_restore.py):
the copy's list read from the cloud's backup door, each file fetched (or
taken from this system when it already holds the same bytes) into one bundle
laid out as an Export, its drivers and plugins brought in as an import's
are, and the project replaced by all of it, its own backup taken first and
its saved values kept, as a restore of the project file alone keeps them.

The engine is real, and so is its variables stage; the rest of the reconcile
is left out (``tests/test_project_replace.py`` does the same)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from openavc.core import backup_manager, project_library, project_replace
from openavc.core.sent_project import read_sent_project

from tests.test_project_replace import LEVEL, MODE, _engine, _saved, _write_files, _write_project


def _bundle(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def _lobby(stamp: str = "lobby-stamp") -> dict:
    from openavc.core.project_migration import CURRENT_VERSION

    return {
        "openavc_version": CURRENT_VERSION,
        "project": {"id": "lobby", "name": "Lobby", "uuid": stamp},
        "variables": [LEVEL, MODE],
        "scripts": [{"id": "s1", "file": "main.py"}],
    }


@pytest.fixture
def hall(tmp_path: Path):
    """The Hall running, two values saved, a script and a logo."""
    _write_project(tmp_path / "project.avc", "Hall", [LEVEL, MODE])
    _write_files(tmp_path, "# the hall's script\n", b"PNG-hall")
    (tmp_path / "state.json").write_text(json.dumps({"var.level": 7, "var.mode": "on"}), encoding="utf-8")
    engine = _engine(tmp_path)
    yield engine
    engine.persister.stop()


# --- the project prepared from a whole copy --------------------------------------------------


async def test_a_whole_copy_replaces_the_project_and_its_files_and_keeps_the_saved_values(hall, tmp_path):
    lobby = _lobby()
    bundle = _bundle(tmp_path / "copy.zip", {
        "project.avc": json.dumps(lobby).encode(),
        "scripts/main.py": b"# the lobby's script\n",
        "assets/logo.png": b"PNG-lobby",
        "ui/dial/index.html": b"<div>dial</div>",
    })
    project, notes = read_sent_project(lobby, repair=True)

    await hall.replace_with(project_replace.from_whole_copy(bundle, project, notes, hall.project_path))

    assert hall.project.project.id == "lobby"
    assert hall.project.project.uuid == "lobby-stamp"
    assert (tmp_path / "scripts" / "main.py").read_bytes() == b"# the lobby's script\n"
    assert (tmp_path / "assets" / "logo.png").read_bytes() == b"PNG-lobby"
    assert (tmp_path / "ui" / "dial" / "index.html").read_bytes() == b"<div>dial</div>"
    assert _saved(tmp_path) == {"var.level": 7, "var.mode": "on"}
    assert hall.state.get("var.level") == 7


async def test_a_whole_copy_backs_up_the_project_it_replaces_first(hall, tmp_path):
    lobby = _lobby()
    bundle = _bundle(tmp_path / "copy.zip", {"project.avc": json.dumps(lobby).encode()})
    project, notes = read_sent_project(lobby, repair=True)

    await hall.replace_with(project_replace.from_whole_copy(bundle, project, notes, hall.project_path))

    taken = backup_manager.list_backups(hall.project_path)
    assert taken and taken[0].project_name == "Hall"
    with zipfile.ZipFile(tmp_path / taken[0].filename) as zf:
        assert zf.read("assets/logo.png") == b"PNG-hall"


async def test_a_whole_copy_with_no_saved_values_here_starts_from_its_defaults(tmp_path):
    _write_project(tmp_path / "project.avc", "Hall", [LEVEL, MODE])
    engine = _engine(tmp_path)
    try:
        lobby = _lobby()
        bundle = _bundle(tmp_path / "copy.zip", {"project.avc": json.dumps(lobby).encode()})
        project, notes = read_sent_project(lobby, repair=True)

        await engine.replace_with(project_replace.from_whole_copy(bundle, project, notes, engine.project_path))

        assert engine.state.get("var.level") == 0
    finally:
        engine.persister.stop()


# --- a bundle's drivers and plugins brought in -----------------------------------------------

_DRIVER = (
    "from openavc.drivers.base import BaseDriver\n\n\n"
    "class AcmeWidget(BaseDriver):\n"
    "    DRIVER_INFO = {'id': 'acme_widget', 'name': 'Acme', 'transport': 'tcp'}\n"
)


async def test_a_bundles_drivers_come_in_and_what_follows_a_driver_change_follows(tmp_path, monkeypatch):
    import sys

    from openavc.drivers import registry

    repo = tmp_path / "driver_repo"
    repo.mkdir()
    monkeypatch.setattr(project_library, "_DRIVER_REPO_DIR", repo)
    monkeypatch.setattr(registry, "_DRIVER_REGISTRY",
                        {k: v for k, v in registry._DRIVER_REGISTRY.items() if not k.startswith("acme")})
    monkeypatch.setitem(sys.modules, "openavc_driver_acme_widget", None)  # put back after
    followed: list[tuple[str, ...]] = []

    async def changed(*ids: str) -> None:
        followed.append(ids)

    monkeypatch.setattr("openavc.drivers.driver_change.changed", changed)
    bundle = _bundle(tmp_path / "copy.zip", {
        "project.avc": json.dumps(_lobby()).encode(),
        "drivers/acme_widget.py": _DRIVER.encode(),
    })

    installs = await project_library.bring_bundle(
        bundle, [{"id": "widget", "driver": "acme_widget"}], again="restore the backup again",
    )

    assert installs.installed_drivers == ["acme_widget"]
    assert (repo / "acme_widget.py").read_text(encoding="utf-8") == _DRIVER
    assert followed == [("acme_widget",)]


async def test_a_bundle_with_no_drivers_or_plugins_brings_nothing(tmp_path):
    bundle = _bundle(tmp_path / "copy.zip", {"project.avc": json.dumps(_lobby()).encode()})

    installs = await project_library.bring_bundle(bundle, [], again="restore the backup again")

    assert (installs.installed_drivers, installs.installed_plugins, installs.warnings) == ([], [], [])
