"""The drivers that come with a plugin, in its own ``drivers`` folder.

While the plugin is installed each one is registered as the plugin's: it
serves its id like any other driver and every listing names the plugin, no
driver door replaces or removes it on its own, it arrives, is updated and
goes with the plugin, and the plugin is not uninstalled while a project
device is on one. A project that uses one names the plugin among what it
depends on. The plugin adds a device of one with ``api.add_device``, which is
a project change like any other.

An invented plugin and invented drivers throughout.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import yaml

import openavc.system_config as system_config
from openavc.api import rest
from openavc.api.routes import drivers as INSTALL_ROUTES
from openavc.core import plugin_installer, plugin_update
from openavc.core.plugin_catalogs import COMMUNITY
from openavc.core.installed_equipment import InstalledEquipmentError
from openavc.core.plugin_api import PluginAPI, PluginPermissionError
from openavc.core.plugin_import import purge_plugin_modules
from openavc.core.plugin_loader import register_plugin_class, unregister_plugin_class
from openavc.core.plugin_registry import PluginRegistry
from openavc.core.plugin_test_harness import PluginTestHarness
from openavc.core.project_loader import (
    DeviceConfig,
    PluginConfig,
    ProjectConfig,
    ProjectMeta,
    build_driver_dependencies,
    build_plugin_dependencies,
)
from openavc.drivers import driver_change, plugin_drivers, refused_files
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.driver_loader import load_python_driver_file, require_mutable_driver_file
from openavc.drivers.registry import (
    get_driver_class,
    list_registered_drivers,
    register_driver,
    unregister_driver,
)

PLUGIN_ID = "acme_widget"
PLUGIN_NAME = "Acme Widget"
OTHER_PLUGIN = "acme_gadget"
DISPLAY = "acme_widget_display"
SWITCHER = "acme_widget_switcher"


def _definition(driver_id: str, version: str = "1.0.0") -> str:
    return yaml.safe_dump({
        "id": driver_id, "name": driver_id.replace("_", " ").title(), "manufacturer": "Acme",
        "category": "utility", "version": version, "transport": "tcp",
        "commands": {"power_on": {"send": "PWR ON\\r"}},
    })


def _python(driver_id: str) -> str:
    return (
        "from openavc.drivers.base import BaseDriver\n"
        "\n"
        "\n"
        "class AcmeSwitcher(BaseDriver):\n"
        "    async def send_command(self, command, params=None): ...\n"
        "    DRIVER_INFO = {\n"
        f"        'id': {driver_id!r},\n"
        "        'name': 'Acme Switcher',\n"
        "        'manufacturer': 'Acme',\n"
        "        'category': 'switcher',\n"
        "        'version': '1.0.0',\n"
        "        'transport': 'tcp',\n"
        "    }\n"
    )


PLUGIN_SOURCE = f'''
class AcmeWidget:
    PLUGIN_INFO = {{
        "id": "{PLUGIN_ID}", "name": "{PLUGIN_NAME}", "version": "1.0.0", "author": "Acme",
        "description": "An invented plugin.", "category": "utility", "license": "MIT",
        "platforms": ["all"], "capabilities": [],
    }}

    async def start(self, api):
        self.api = api

    async def stop(self):
        pass
'''


def _write_plugin(folder: Path, drivers: dict[str, str]) -> Path:
    """A plugin's folder: its own file, and ``drivers`` (file name -> text)."""
    (folder / plugin_drivers.FOLDER).mkdir(parents=True)
    (folder / f"{folder.name}_plugin.py").write_text(PLUGIN_SOURCE, encoding="utf-8")
    for name, text in drivers.items():
        (folder / plugin_drivers.FOLDER / name).write_text(text, encoding="utf-8")
    return folder


class _AcmeWidget:
    PLUGIN_INFO = {
        "id": PLUGIN_ID, "name": PLUGIN_NAME, "version": "1.0.0", "author": "Acme",
        "description": "An invented plugin.", "category": "utility", "license": "MIT",
        "platforms": ["all"], "capabilities": [],
    }
    #: What start() adds, as add_device's arguments; None adds nothing.
    adds: tuple | None = None

    async def start(self, api):
        self.api = api
        if type(self).adds is not None:
            await api.add_device(*type(self).adds)

    async def stop(self):
        pass


@pytest.fixture(autouse=True)
def _nothing_left_behind():
    """Each test's drivers, plugin class and driver modules go with it."""
    _AcmeWidget.adds = None
    yield
    for plugin_id in (PLUGIN_ID, OTHER_PLUGIN):
        plugin_drivers.release(plugin_id)
        unregister_plugin_class(plugin_id)
        purge_plugin_modules(f"plugin_{plugin_id}")
    for driver_id in (DISPLAY, SWITCHER):
        unregister_driver(driver_id)
    for name in [n for n in sys.modules if n.startswith("openavc_driver_acme_")]:
        del sys.modules[name]


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """The folder the installer and the start pass find plugins in."""
    root = tmp_path / "plugin_repo"
    root.mkdir()
    monkeypatch.setattr(system_config, "PLUGIN_REPO_DIR", root)
    monkeypatch.setattr(plugin_installer, "PLUGIN_REPO_DIR", root)
    monkeypatch.setattr(plugin_installer, "PLUGIN_DATA_DIR", tmp_path / "plugin_data")
    return root


@pytest.fixture
def followed(monkeypatch) -> list[tuple[str, ...]]:
    """Each set of driver ids a door followed (``driver_change.changed``)."""
    calls: list[tuple[str, ...]] = []

    async def changed(*driver_ids, gone=()):
        calls.append(tuple(driver_ids))

    monkeypatch.setattr(driver_change, "changed", changed)
    return calls


def _in_project(monkeypatch, *devices: tuple[str, str, str]) -> None:
    """A running project whose devices are ``(id, name, driver)``."""
    project = SimpleNamespace(
        devices=[SimpleNamespace(id=i, name=n, driver=d) for i, n, d in devices],
    )
    monkeypatch.setattr(driver_change, "_running_engine", lambda: SimpleNamespace(project=project))


def _listed(driver_id: str) -> dict:
    return next(entry for entry in list_registered_drivers() if entry["id"] == driver_id)


# --- registered while the plugin is installed ----------------------------------------


def test_the_start_pass_registers_each_installed_plugins_drivers(repo):
    _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)})
    (repo / ".deps").mkdir()
    (repo / OTHER_PLUGIN).mkdir()  # a plugin with no drivers folder

    assert plugin_drivers.load_installed() == 1

    assert get_driver_class(DISPLAY).DRIVER_INFO["name"] == "Acme Widget Display"
    assert plugin_drivers.drivers_of(PLUGIN_ID) == [DISPLAY]
    assert plugin_drivers.folders() == [repo / PLUGIN_ID / plugin_drivers.FOLDER]


def test_a_listing_names_the_plugin_a_driver_came_with(repo):
    register_plugin_class(_AcmeWidget)
    register_driver(create_configurable_driver_class(yaml.safe_load(_definition(SWITCHER))))
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))

    assert _listed(DISPLAY)["plugin"] == {"id": PLUGIN_ID, "name": PLUGIN_NAME}
    assert _listed(SWITCHER)["plugin"] is None


def test_a_plugin_whose_code_did_not_load_is_named_by_its_id(repo):
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))

    assert _listed(DISPLAY)["plugin"] == {"id": PLUGIN_ID, "name": PLUGIN_ID}


def test_definitions_and_python_drivers_both_load_and_helpers_do_not(repo):
    folder = _write_plugin(repo / PLUGIN_ID, {
        f"{DISPLAY}.avcdriver": _definition(DISPLAY),
        f"{SWITCHER}.py": _python(SWITCHER),
        f"{SWITCHER}_sim.py": "raise RuntimeError('a simulator file is not a driver')\n",
        "_helpers.py": "raise RuntimeError('an underscore file is not a driver')\n",
    })

    assert plugin_drivers.load(PLUGIN_ID, folder) == [DISPLAY, SWITCHER]


def test_a_file_that_does_not_load_keeps_its_reason_and_the_rest_load(repo):
    folder = _write_plugin(repo / PLUGIN_ID, {
        f"{DISPLAY}.avcdriver": "id: [unclosed\n",
        f"{SWITCHER}.py": _python(SWITCHER),
    })

    assert plugin_drivers.load(PLUGIN_ID, folder) == [SWITCHER]
    assert refused_files.load_error(folder / plugin_drivers.FOLDER / f"{DISPLAY}.avcdriver")


def test_loading_again_replaces_what_the_plugin_had(repo):
    folder = _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)})
    plugin_drivers.load(PLUGIN_ID, folder)
    (folder / plugin_drivers.FOLDER / f"{DISPLAY}.avcdriver").unlink()
    (folder / plugin_drivers.FOLDER / f"{SWITCHER}.avcdriver").write_text(_definition(SWITCHER), encoding="utf-8")

    assert plugin_drivers.load(PLUGIN_ID, folder) == [SWITCHER]
    assert get_driver_class(DISPLAY) is None


# --- an id another driver has ---------------------------------------------------------


def test_a_driver_whose_id_the_library_serves_is_passed_over(repo, caplog):
    library = create_configurable_driver_class(yaml.safe_load(_definition(DISPLAY, "9.9.9")))
    register_driver(library)

    loaded = plugin_drivers.load(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )

    assert loaded == []
    assert get_driver_class(DISPLAY) is library
    assert _listed(DISPLAY)["plugin"] is None
    assert f"'{DISPLAY}'" in caplog.text and PLUGIN_ID in caplog.text


def test_a_second_plugin_with_the_same_driver_id_is_passed_over(repo):
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{SWITCHER}.py": _python(SWITCHER)}))
    first = get_driver_class(SWITCHER)

    loaded = plugin_drivers.load(
        OTHER_PLUGIN, _write_plugin(repo / OTHER_PLUGIN, {"acme_gadget_switcher.py": _python(SWITCHER)}),
    )

    assert loaded == []
    assert get_driver_class(SWITCHER) is first
    assert "openavc_driver_acme_gadget_switcher" not in sys.modules


def test_a_python_file_named_as_a_loaded_driver_file_is_refused(repo, tmp_path):
    library_file = tmp_path / "driver_repo" / f"{SWITCHER}.py"
    library_file.parent.mkdir()
    library_file.write_text(_python("acme_library_switcher"), encoding="utf-8")
    library = load_python_driver_file(library_file)
    folder = _write_plugin(repo / PLUGIN_ID, {f"{SWITCHER}.py": _python(SWITCHER)})

    assert plugin_drivers.load(PLUGIN_ID, folder) == []

    assert sys.modules[library.__module__].__file__ == str(library_file)
    assert refused_files.load_error(folder / plugin_drivers.FOLDER / f"{SWITCHER}.py")


# --- no driver door changes one on its own -----------------------------------------------


async def test_every_driver_door_is_refused_with_the_plugins_name(repo, tmp_path, monkeypatch):
    register_plugin_class(_AcmeWidget)
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))
    monkeypatch.setattr(INSTALL_ROUTES, "_get_driver_repo_dir", lambda: tmp_path / "driver_repo")
    sentence = plugin_drivers.part_of_its_plugin(DISPLAY)
    assert PLUGIN_NAME in sentence

    with pytest.raises(InstalledEquipmentError) as uninstall:
        await INSTALL_ROUTES.uninstall_driver(DISPLAY)
    with pytest.raises(InstalledEquipmentError) as brought_in:
        require_mutable_driver_file(f"{DISPLAY}.avcdriver", _definition(DISPLAY).encode())
    with pytest.raises(InstalledEquipmentError) as registered:
        register_driver(create_configurable_driver_class(yaml.safe_load(_definition(DISPLAY))))

    assert {str(refusal.value) for refusal in (uninstall, brought_in, registered)} == {sentence}
    assert _listed(DISPLAY)["plugin"]["id"] == PLUGIN_ID


def test_released_drivers_serve_nothing_and_a_python_drivers_module_goes(repo):
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {
        f"{DISPLAY}.avcdriver": _definition(DISPLAY),
        f"{SWITCHER}.py": _python(SWITCHER),
    }))
    assert f"openavc_driver_{SWITCHER}" in sys.modules

    assert plugin_drivers.release(PLUGIN_ID) == [DISPLAY, SWITCHER]

    assert get_driver_class(DISPLAY) is None and get_driver_class(SWITCHER) is None
    assert f"openavc_driver_{SWITCHER}" not in sys.modules
    # Its id is free again: the library may take it.
    register_driver(create_configurable_driver_class(yaml.safe_load(_definition(DISPLAY))))


# --- it arrives, is updated and goes with its plugin ------------------------------------


def test_a_plugin_that_lands_brings_its_drivers(repo):
    folder = _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)})

    assert plugin_installer._register_installed_plugin(PLUGIN_ID, folder) is None

    assert _listed(DISPLAY)["plugin"] == {"id": PLUGIN_ID, "name": PLUGIN_NAME}


async def test_uninstalling_the_plugin_takes_its_drivers(repo, followed):
    plugin_installer._register_installed_plugin(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )

    await plugin_installer.uninstall_plugin(PLUGIN_ID, {})

    assert get_driver_class(DISPLAY) is None
    assert followed == [(DISPLAY,)]


async def test_the_plugin_is_not_uninstalled_while_a_device_is_on_its_driver(repo, followed, monkeypatch):
    plugin_installer._register_installed_plugin(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )
    _in_project(monkeypatch, ("hall", "Hall Display", DISPLAY), ("lobby", "Lobby Screen", "acme_other"))

    with pytest.raises(ValueError) as refused:
        await plugin_installer.uninstall_plugin(PLUGIN_ID, {})

    assert "Hall Display" in str(refused.value) and "Lobby Screen" not in str(refused.value)
    assert (repo / PLUGIN_ID).is_dir()
    assert get_driver_class(DISPLAY) is not None
    assert followed == []


async def test_an_update_brings_the_new_versions_drivers(repo, followed, monkeypatch):
    plugin_installer._register_installed_plugin(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )

    async def install(plugin_id, file_url):
        folder = _write_plugin(repo / plugin_id, {
            f"{DISPLAY}.avcdriver": _definition(DISPLAY, "2.0.0"),
            f"{SWITCHER}.avcdriver": _definition(SWITCHER),
        })
        plugin_installer._register_installed_plugin(plugin_id, folder)
        return {"status": "installed", "plugin_id": plugin_id}

    monkeypatch.setattr(plugin_installer, "_do_install", install)

    result = await plugin_update.update_plugin(PLUGIN_ID, COMMUNITY.file_url("utility/acme_widget"))

    assert result["status"] == "installed"
    assert get_driver_class(DISPLAY).DRIVER_INFO["version"] == "2.0.0"
    assert plugin_drivers.drivers_of(PLUGIN_ID) == [DISPLAY, SWITCHER]
    assert [sorted(ids) for ids in followed] == [[DISPLAY, SWITCHER]]


async def test_an_update_that_fails_puts_the_old_drivers_back(repo, followed, monkeypatch):
    plugin_installer._register_installed_plugin(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )

    async def install(plugin_id, file_url):
        raise RuntimeError("the download did not finish")

    monkeypatch.setattr(plugin_installer, "_do_install", install)

    result = await plugin_update.update_plugin(PLUGIN_ID, COMMUNITY.file_url("utility/acme_widget"))

    assert result["rolled_back"] is True
    assert get_driver_class(DISPLAY).DRIVER_INFO["version"] == "1.0.0"
    assert followed == [(DISPLAY,)]


class _Run:
    """The running system's half of an update: each start notes the version
    of the plugin's display driver it found, and answers the next of
    ``answers`` (None runs the plugin)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.saw: list[str] = []

    async def stop(self):
        return True

    async def start(self):
        self.saw.append(get_driver_class(DISPLAY).DRIVER_INFO["version"])
        return self.answers.pop(0)

    async def turn_off(self):
        pass


def _installs_v2(monkeypatch) -> None:
    """The update's install: version 2.0.0 of the plugin's display driver."""

    async def install(plugin_id, file_url):
        folder = _write_plugin(plugin_installer.PLUGIN_REPO_DIR / plugin_id, {
            f"{DISPLAY}.avcdriver": _definition(DISPLAY, "2.0.0"),
        })
        plugin_installer._register_installed_plugin(plugin_id, folder)
        return {"status": "installed", "plugin_id": plugin_id}

    monkeypatch.setattr(plugin_installer, "_do_install", install)


async def test_an_updated_plugin_starts_with_its_new_drivers(repo, followed, monkeypatch):
    plugin_installer._register_installed_plugin(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )
    _installs_v2(monkeypatch)
    run = _Run(None)

    result = await plugin_update.update_plugin(PLUGIN_ID, COMMUNITY.file_url("utility/acme_widget"), run)

    assert result["status"] == "installed"
    assert run.saw == ["2.0.0"]
    assert followed == [(DISPLAY,)]


async def test_a_put_back_plugin_starts_with_its_old_drivers(repo, followed, monkeypatch):
    """The new version's start failed, so the previous one is started again
    with the drivers it came with, and the devices follow once."""
    plugin_installer._register_installed_plugin(
        PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}),
    )
    _installs_v2(monkeypatch)
    run = _Run("Acme Widget could not start.", None)

    result = await plugin_update.update_plugin(PLUGIN_ID, COMMUNITY.file_url("utility/acme_widget"), run)

    assert result["status"] == "update_failed"
    assert run.saw == ["2.0.0", "1.0.0"]
    assert get_driver_class(DISPLAY).DRIVER_INFO["version"] == "1.0.0"
    assert followed == [(DISPLAY,)]


# --- what a project that uses one depends on ---------------------------------------------


def test_a_project_on_a_plugins_driver_depends_on_the_plugin(repo):
    register_plugin_class(_AcmeWidget)
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"),
        devices=[DeviceConfig(id="hall", driver=DISPLAY, name="Hall Display")],
    )

    drivers = build_driver_dependencies(project)
    plugins = build_plugin_dependencies(project)

    assert [(d.driver_id, d.source) for d in drivers] == [(DISPLAY, "plugin")]
    assert [(p.plugin_id, p.plugin_name) for p in plugins] == [(PLUGIN_ID, PLUGIN_NAME)]


def test_a_plugin_the_project_has_an_entry_for_is_listed_once(repo):
    register_plugin_class(_AcmeWidget)
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"),
        devices=[DeviceConfig(id="hall", driver=DISPLAY, name="Hall Display")],
        plugins={PLUGIN_ID: PluginConfig(enabled=True)},
    )

    assert [p.plugin_id for p in build_plugin_dependencies(project)] == [PLUGIN_ID]


# --- the plugin's call that adds its device ------------------------------------------------


def _api(add_device_fn) -> PluginAPI:
    return PluginAPI(
        plugin_id=PLUGIN_ID, capabilities=[], config={}, registry=PluginRegistry(PLUGIN_ID),
        state_store=None, event_bus=None, macro_engine=None, device_manager=None,
        platform_id="test", add_device_fn=add_device_fn,
    )


async def test_a_plugin_adds_a_device_only_of_its_own_driver(repo):
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))
    plugin_drivers.load(OTHER_PLUGIN, _write_plugin(repo / OTHER_PLUGIN, {f"{SWITCHER}.avcdriver": _definition(SWITCHER)}))
    add = AsyncMock()
    api = _api(add)

    await api.add_device(DISPLAY, "hall", "Hall Display", {"host": "192.0.2.60"})
    for not_its_own in (SWITCHER, "generic_tcp", "acme_missing"):
        with pytest.raises(PluginPermissionError):
            await api.add_device(not_its_own, "lobby")

    add.assert_awaited_once_with(PLUGIN_ID, DISPLAY, "hall", "Hall Display", {"host": "192.0.2.60"})


@pytest.fixture
async def engine(tmp_path, monkeypatch, repo):
    """An engine with the plugin installed, its driver registered, and no
    equipment dialed: what the change door adds to the device manager is
    recorded instead."""
    from openavc.core.engine import Engine

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("OPENAVC_DATA_DIR", str(data))
    register_plugin_class(_AcmeWidget)
    plugin_drivers.load(PLUGIN_ID, _write_plugin(repo / PLUGIN_ID, {f"{DISPLAY}.avcdriver": _definition(DISPLAY)}))
    eng = Engine(str(tmp_path / "project" / "project.avc"))
    eng.project_path.parent.mkdir(parents=True)
    monkeypatch.setattr(eng.devices, "add_device", AsyncMock())
    rest.set_engine(eng)
    try:
        yield eng
    finally:
        rest.set_engine(None)
        await eng.plugin_loader.stop_all()


async def _load(engine, *, enabled: bool) -> None:
    project = ProjectConfig(
        project=ProjectMeta(id="p1", name="Hall"), plugins={PLUGIN_ID: PluginConfig(enabled=enabled)},
    )
    engine.project_path.write_text(json.dumps(project.model_dump(mode="json")), encoding="utf-8")
    await engine.reload_project()


def _saved(engine) -> dict:
    return json.loads(engine.project_path.read_text(encoding="utf-8"))


async def test_the_device_is_a_project_change_like_any_other(engine):
    await _load(engine, enabled=True)
    api = engine.plugin_loader._apis[PLUGIN_ID]
    revision = engine._project_revision

    await api.add_device(DISPLAY, "hall", "Hall Display", {"host": "192.0.2.60", "input": "hdmi1"})

    device = next(d for d in engine.project.devices if d.id == "hall")
    assert (device.driver, device.name, device.config) == (DISPLAY, "Hall Display", {"input": "hdmi1"})
    assert engine.project.connections["hall"] == {"host": "192.0.2.60"}
    assert engine._project_revision != revision
    assert [d["id"] for d in _saved(engine)["devices"]] == ["hall"]
    assert _saved(engine)["connections"]["hall"] == {"host": "192.0.2.60"}
    added = engine.devices.add_device.await_args.args[0]
    assert (added["id"], added["driver"]) == ("hall", DISPLAY)


async def test_a_device_id_already_in_the_project_is_refused(engine):
    await _load(engine, enabled=True)
    api = engine.plugin_loader._apis[PLUGIN_ID]
    await api.add_device(DISPLAY, "hall")

    with pytest.raises(ValueError):
        await api.add_device(DISPLAY, "hall", "Another")

    assert [d.name for d in engine.project.devices] == ["hall"]


async def test_a_device_added_from_start_is_added_right_after_that_change(engine):
    """start() runs inside the change that switches the plugin on, which
    holds the lock the device's own change needs."""
    _AcmeWidget.adds = (DISPLAY, "hall", "Hall Display", {"host": "192.0.2.60"})

    await asyncio.wait_for(_load(engine, enabled=True), timeout=10)
    await asyncio.wait_for(asyncio.gather(*engine._deferred_edits), timeout=10)

    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert [(d.id, d.driver) for d in engine.project.devices] == [("hall", DISPLAY)]
    assert [d["id"] for d in _saved(engine)["devices"]] == ["hall"]


async def test_a_refusal_inside_a_change_is_logged_and_stops_nothing(engine, caplog):
    await _load(engine, enabled=False)
    await engine.apply_project_edit(
        lambda project: project.devices.append(DeviceConfig(id="hall", driver=DISPLAY, name="Hall Display")),
    )
    _AcmeWidget.adds = (DISPLAY, "hall")

    await asyncio.wait_for(_load_enabled_keeping_devices(engine), timeout=10)
    await asyncio.wait(engine._deferred_edits, timeout=10)

    assert engine.plugin_loader.is_running(PLUGIN_ID)
    assert [d.id for d in engine.project.devices] == ["hall"]
    assert "could not add the device 'hall'" in caplog.text


async def _load_enabled_keeping_devices(engine) -> None:
    def switch_on(project):
        project.plugins[PLUGIN_ID].enabled = True

    await engine.apply_project_edit(switch_on)


# --- in a plugin's own tests ----------------------------------------------------------------


async def test_the_test_harness_records_what_a_plugin_adds():
    harness = PluginTestHarness()
    _AcmeWidget.adds = (DISPLAY, "hall", "Hall Display", {"host": "192.0.2.60"})
    plugin = _AcmeWidget()

    api = await harness.start_plugin(plugin)

    assert harness.added_devices == [{
        "driver_id": DISPLAY, "device_id": "hall", "name": "Hall Display",
        "config": {"host": "192.0.2.60"},
    }]
    with pytest.raises(ValueError):
        await api.add_device(DISPLAY, "hall")
