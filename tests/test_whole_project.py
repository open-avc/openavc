"""What a whole project is: one list, and the Export built from it.

The list names every file an Export carries, with its size and SHA-256, so
anything else that copies a whole project (a copy kept somewhere else, a
check of what changed) reads the same files the Export does and cannot
drift from it.
"""

import hashlib
import io
import json
import zipfile

import pytest

import openavc.core.project_library as plib
from openavc.core import whole_project
from openavc.core.project_library import create_blank_project


def _project_folder(tmp_path):
    """A running project with a file in every tree, a driver and a plugin it uses."""
    folder = tmp_path / "room"
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "main.py").write_text("LEVEL = 'caf\u00e9'\n", encoding="utf-8")
    (folder / "assets" / "rooms").mkdir(parents=True)
    (folder / "assets" / "rooms" / "plan.png").write_bytes(b"\x89PNG plan")
    (folder / "assets" / "chime.mp3").write_bytes(b"ID3 chime" * 100)
    (folder / "ui" / "dial").mkdir(parents=True)
    (folder / "ui" / "dial" / "index.html").write_text("<div>dial</div>", encoding="utf-8")
    (folder / "themes").mkdir()
    (folder / "themes" / "lobby-dark.json").write_text(
        json.dumps({"id": "lobby-dark", "variables": {}}), encoding="utf-8",
    )

    drivers = tmp_path / "driver_repo"
    drivers.mkdir()
    (drivers / "acme_widget.avcdriver").write_text(
        "id: acme_widget\nname: Acme Widget\ntransport: tcp\n", encoding="utf-8",
    )
    plugins = tmp_path / "plugin_repo"
    (plugins / "acme_meter").mkdir(parents=True)
    (plugins / "acme_meter" / "acme_meter_plugin.py").write_text("PLUGIN_INFO = {}\n", encoding="utf-8")

    data = create_blank_project("room", "Room").model_dump(mode="json")
    data["driver_dependencies"] = [{"driver_id": "acme_widget", "source": "community"}]
    data["plugin_dependencies"] = [{"plugin_id": "acme_meter"}]
    data["plugins"] = {"acme_meter": {"enabled": True, "config": {}}}
    (folder / "project.avc").write_text(json.dumps(data), encoding="utf-8")
    return folder, data, drivers, plugins


@pytest.fixture
def room(tmp_path, monkeypatch):
    folder, data, drivers, plugins = _project_folder(tmp_path)
    monkeypatch.setattr(plib, "_DRIVER_REPO_DIR", drivers)
    monkeypatch.setattr(plib, "_PLUGIN_REPO_DIR", plugins)
    return folder, data, drivers, plugins


def _members(folder, data, drivers, plugins, sealed=None):
    scripts = {"main.py": (folder / "scripts" / "main.py").read_text(encoding="utf-8")}
    return whole_project.members(
        data, scripts, folder, driver_repo=drivers, plugin_repo=plugins, sealed_logins=sealed,
    )


def test_the_list_names_every_file_the_export_carries_with_its_bytes(room):
    folder, data, drivers, plugins = room
    listed = _members(folder, data, drivers, plugins)

    exported, _name, _type = plib.export_active_project(folder / "project.avc")

    with zipfile.ZipFile(io.BytesIO(exported)) as zf:
        assert [m.path for m in listed] == zf.namelist()
        for member in listed:
            carried = zf.read(member.path)
            assert member.size == len(carried), member.path
            assert member.sha256() == hashlib.sha256(carried).hexdigest(), member.path


def test_the_list_holds_each_tree_a_driver_and_a_plugin(room):
    folder, data, drivers, plugins = room
    paths = [m.path for m in _members(folder, data, drivers, plugins)]

    assert paths == [
        "project.avc",
        "scripts/main.py",
        "drivers/acme_widget.avcdriver",
        "plugins/acme_meter/acme_meter_plugin.py",
        "assets/chime.mp3",
        "assets/rooms/plan.png",
        "ui/dial/index.html",
        "themes/lobby-dark.json",
    ]


def test_sealed_logins_are_the_last_member_when_the_copy_holds_them(room):
    folder, data, drivers, plugins = room
    sealed = b'{"sealed": true}'

    listed = _members(folder, data, drivers, plugins, sealed=sealed)

    assert listed[-1].path == "device_logins.sealed.json"
    assert listed[-1].size == len(sealed)
    assert listed[-1].sha256() == hashlib.sha256(sealed).hexdigest()


def test_a_file_on_disk_is_named_by_its_path_not_read_into_the_list(room):
    folder, data, drivers, plugins = room
    audio = next(m for m in _members(folder, data, drivers, plugins) if m.path == "assets/chime.mp3")

    assert audio.source == folder / "assets" / "chime.mp3"
