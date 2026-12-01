"""THE drivers that come with a plugin.

A plugin may hold driver files in a ``drivers`` folder of its own
(``<plugin folder>/drivers/``): ``.avcdriver`` definitions and Python drivers,
each written as a driver in the library is. While the plugin is installed,
every one of them is registered as that plugin's:

- it serves its id like any other driver, and each listing names the plugin
  (``plugin_of``, which ``registry.list_registered_drivers`` asks);
- no door replaces, edits or removes it on its own
  (``registry.require_mutable_driver`` answers ``part_of_its_plugin``): it
  arrives, is updated and goes with its plugin;
- the plugin is not uninstalled while a project device is on one
  (``in_use``, which ``plugin_installer.uninstall_refusal`` asks), by THE
  in-use rule (drivers/driver_in_use.py).

A plugin's driver never takes an id another driver serves: it is passed over
with a warning, and the driver that has the id keeps it.

``load_installed`` is the start-up pass, run with the library's
(``driver_loader.load_builtin_drivers``) so that the project's devices find
their drivers. ``load`` and ``release`` are the plugin installer's, as a
plugin arrives, is updated and goes, and ``follow`` is what comes after
either. ``folders`` names the folders for the readers of driver files that
are not the loader: the simulator and Discovery's companion files.

A plugin is known here by its folder's name, which is its id for every
installed plugin (core/plugin_installer.py).
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from pathlib import Path

from openavc.drivers import refused_files
from openavc.drivers.driver_in_use import project_devices_on
from openavc.drivers.driver_loader import (
    DRIVER_EXTENSION,
    _is_driver_file,
    driver_id_from_file,
    read_library_definition,
    read_library_python_driver,
)
from openavc.drivers.python_modules import forget_class_module, module_name
from openavc.drivers.registry import (
    get_driver_class,
    is_driver_registered,
    plugin_carrying,
    plugin_driver_ids,
    register_plugin_driver,
    unregister_plugin_drivers,
)
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The folder of a plugin that holds its drivers.
FOLDER = "drivers"


def folders(plugin_repo: Path | None = None) -> list[Path]:
    """The ``drivers`` folder of each installed plugin that has one, by
    plugin folder name."""
    return [folder for _plugin_id, folder in _plugin_driver_folders(plugin_repo)]


def _plugin_driver_folders(plugin_repo: Path | None) -> list[tuple[str, Path]]:
    """``(plugin id, its drivers folder)`` for each installed plugin that has
    one."""
    from openavc.core.plugin_import import plugin_folders

    if plugin_repo is None:
        from openavc.system_config import PLUGIN_REPO_DIR

        plugin_repo = PLUGIN_REPO_DIR
    if not plugin_repo.is_dir():
        return []
    return [
        (entry.name, entry / FOLDER)
        for entry in plugin_folders(plugin_repo)
        if (entry / FOLDER).is_dir()
    ]


def load_installed(plugin_repo: Path | None = None) -> int:
    """Register the drivers of every installed plugin: how many. A plugin
    whose drivers cannot be read is logged and the next still loads."""
    count = 0
    for plugin_id, folder in _plugin_driver_folders(plugin_repo):
        try:
            count += len(load(plugin_id, folder.parent))
        except Exception:  # one plugin's folder never stops the pass
            log.exception(f"Failed to load the drivers of plugin '{plugin_id}'")
    return count


def load(plugin_id: str, plugin_dir: Path) -> list[str]:
    """Register the drivers in ``plugin_dir``'s ``drivers`` folder as
    ``plugin_id``'s, in place of any it had: the ids registered.

    Definitions first, then Python drivers, each by file name. A file that
    does not load is kept in ``refused_files`` with why, as a library file
    is, and the rest still load."""
    release(plugin_id)
    folder = plugin_dir / FOLDER
    if not folder.is_dir():
        return []
    for filepath in _driver_files(folder):
        try:
            _load_file(plugin_id, filepath)
        except Exception:  # one file that cannot be taken never stops the rest
            log.exception(f"Failed to load driver file {filepath}")
    return plugin_driver_ids(plugin_id)


def _driver_files(folder: Path) -> list[Path]:
    """The driver files of a plugin's ``drivers`` folder: its definitions,
    then its Python drivers (never a companion or an underscore helper)."""
    definitions = sorted(folder.glob(f"*{DRIVER_EXTENSION}"))
    python = [path for path in sorted(folder.glob("*.py")) if _is_driver_file(path)]
    return definitions + python


def _load_file(plugin_id: str, filepath: Path) -> None:
    """One driver file of a plugin, registered as the plugin's unless it does
    not load or another driver has its id."""
    driver_class = _driver_class(filepath)
    if driver_class is None:
        return
    driver_id = driver_class.DRIVER_INFO.get("id", "")
    if is_driver_registered(driver_id):
        if filepath.suffix == ".py":
            forget_class_module(driver_class)
        log.warning(
            f"Plugin '{plugin_id}' has a driver with the ID '{driver_id}' ({filepath.name}), "
            "which another driver on this system already has. The plugin's driver was not loaded."
        )
        return
    register_plugin_driver(driver_class, plugin_id)
    log.info(f"Loaded driver: {driver_id} from {filepath.name} (plugin '{plugin_id}')")


def _driver_class(filepath: Path) -> type | None:
    """The driver class a plugin's driver file defines, read as a library
    file is (``refused_files`` keeps why one did not load), or None."""
    if filepath.suffix == DRIVER_EXTENSION:
        from openavc.drivers.configurable import create_configurable_driver_class

        definition = read_library_definition(filepath).definition
        return create_configurable_driver_class(definition) if definition is not None else None
    if _another_file_is_loaded_under_its_name(filepath):
        refused_files.record(
            filepath, driver_id_from_file(filepath) or filepath.stem, (_NAME_TAKEN.format(name=filepath.name),),
        )
        log.warning(f"Driver file {filepath} was not loaded. {_NAME_TAKEN.format(name=filepath.name)}")
        return None
    return read_library_python_driver(filepath).driver_class


_NAME_TAKEN = "Another driver file named {name} is already loaded. Give this one a name of its own."


def _another_file_is_loaded_under_its_name(filepath: Path) -> bool:
    """Whether the module a Python driver file is imported as is another
    file's now (python_modules names it by the file's name alone), which
    importing this one would replace."""
    module = sys.modules.get(module_name(filepath))
    source = getattr(module, "__file__", None)
    if not source:
        return False
    try:
        return Path(source).resolve() != filepath.resolve()
    except OSError:
        return True


def release(plugin_id: str) -> list[str]:
    """Drop every driver ``plugin_id`` has: their ids. A Python driver's
    module goes with it."""
    for driver_id in plugin_driver_ids(plugin_id):
        forget_class_module(get_driver_class(driver_id))
    return unregister_plugin_drivers(plugin_id)


def drivers_of(plugin_id: str) -> list[str]:
    """The ids of the drivers registered as ``plugin_id``'s now."""
    return plugin_driver_ids(plugin_id)


async def follow(*driver_ids: str) -> None:
    """What follows a plugin's drivers arriving, changing or going, once the
    registry says what serves each of ``driver_ids`` now: the simulation,
    the devices on them, Discovery and the announcement
    (``driver_change.changed``)."""
    if not driver_ids:
        return
    from openavc.drivers.driver_change import changed

    await changed(*dict.fromkeys(driver_ids))


async def follow_plugins(plugin_ids: Iterable[str]) -> None:
    """``follow`` for the drivers of each of ``plugin_ids``: the plugins a
    project bundle brought in."""
    await follow(*(driver_id for plugin_id in plugin_ids for driver_id in drivers_of(plugin_id)))


def plugin_of(driver_id: str) -> dict[str, str] | None:
    """The plugin ``driver_id`` comes with, as a listing names it (``id`` and
    ``name``), or None for a driver that is no plugin's."""
    plugin_id = plugin_carrying(driver_id)
    if plugin_id is None:
        return None
    return {"id": plugin_id, "name": _plugin_name(plugin_id)}


def _plugin_name(plugin_id: str) -> str:
    """A plugin's name as its manifest gives it, else its id (a plugin whose
    code did not load is known by its folder alone)."""
    from openavc.core.plugin_loader import get_plugin_registry

    info = getattr(get_plugin_registry().get(plugin_id), "PLUGIN_INFO", None)
    name = info.get("name") if isinstance(info, dict) else None
    return name if isinstance(name, str) and name else plugin_id


def part_of_its_plugin(driver_id: str) -> str:
    """What a door says when it is asked to replace, edit or remove a
    plugin's driver on its own."""
    plugin = plugin_of(driver_id)
    name = plugin["name"] if plugin else ""
    return (
        f"This driver is part of the {name} plugin and cannot be changed or uninstalled "
        "on its own. Update or uninstall the plugin instead."
    )


def in_use(plugin_id: str) -> str | None:
    """Why ``plugin_id`` may not be uninstalled now, when a device in the
    project is on one of its drivers; None when none is."""
    names = [device.name for device in project_devices_on(plugin_driver_ids(plugin_id))]
    if not names:
        return None
    if len(names) == 1:
        return (
            f"{names[0]} uses a driver that is part of this plugin. "
            "Open the device and choose another driver, or delete it, first."
        )
    return (
        f"{len(names)} devices use drivers that are part of this plugin: {', '.join(names)}. "
        "Open each one and choose another driver, or delete it, first."
    )
