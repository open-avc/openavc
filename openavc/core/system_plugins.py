"""Plugins that are part of the system: THE list, and what follows from it.

Whoever installs a system may build it around a plugin, and names that plugin
in system.json (``plugins.part_of_system``, a list of plugin ids). A plugin on
the list is installed with the system and stays with it:

- no door uninstalls it (``plugin_installer.uninstall_refusal`` answers
  ``CANNOT_UNINSTALL``, and the Programmer offers no Uninstall);
- no catalog installs over it (``refuse_catalog_install``), and only the
  catalog it was installed from updates it (core/plugin_catalogs.py,
  ``for_update``);
- a project that replaces the running one without listing it keeps the entry
  the running project has for it, its switch and its settings
  (``keep_entries``), so loading a project made on another system changes
  nothing about it.

It is still enabled and disabled like any other plugin, and its entry can be
removed from a project.

Only the installer writes the list. The settings route refuses a change to it
(``api/routes/system.py``, ``LIST_IS_THE_INSTALLERS``), so nothing that edits
the system's settings can add or drop a plugin, and a plugin cannot declare
itself part of the system.
"""

from __future__ import annotations

from typing import Any

SECTION = "plugins"
KEY = "part_of_system"

CANNOT_UNINSTALL = (
    "This plugin is part of this system and cannot be uninstalled. Disable it to stop it."
)
NOT_INSTALLED_FROM_A_CATALOG = (
    "This plugin is part of this system. It is not installed from a plugin catalog."
)
UPDATED_FROM_ITS_OWN_CATALOG = (
    "This plugin is part of this system. "
    "It is updated only from the catalog it was installed from."
)
LIST_IS_THE_INSTALLERS = (
    "The plugins that are part of this system are set when the system is "
    "installed and cannot be changed here."
)


class PartOfSystemError(ValueError):
    """A catalog install named a plugin that is part of the system, or an
    update of one named a catalog other than its own."""


def part_of_system() -> frozenset[str]:
    """The ids of the plugins that are part of this system."""
    from openavc.system_config import get_system_config

    listed = get_system_config().get(SECTION, KEY, [])
    if not isinstance(listed, list):
        return frozenset()
    return frozenset(plugin_id for plugin_id in listed if isinstance(plugin_id, str))


def is_part_of_system(plugin_id: str) -> bool:
    return plugin_id in part_of_system()


def refuse_catalog_install(plugin_id: str) -> None:
    """Raise ``PartOfSystemError`` when a catalog install names a plugin that
    is part of the system: whoever installed the system put it there, and a
    catalog's plugin of the same ID never takes its place."""
    if is_part_of_system(plugin_id):
        raise PartOfSystemError(NOT_INSTALLED_FROM_A_CATALOG)


def keep_entries(running: Any, incoming: Any) -> Any:
    """``incoming``, a project about to replace ``running``, with the running
    project's entry for each plugin that is part of the system and that it
    does not list. A copy when it gains one, so the caller can tell; the same
    project when it gains none. An entry it does list is its own."""
    if running is None:
        return incoming
    carried = {
        plugin_id: entry
        for plugin_id, entry in running.plugins.items()
        if plugin_id not in incoming.plugins and is_part_of_system(plugin_id)
    }
    if not carried:
        return incoming
    kept = incoming.model_copy(deep=True)
    for plugin_id, entry in carried.items():
        kept.plugins[plugin_id] = entry.model_copy(deep=True)
    return kept
