"""Whether an installed plugin has an update: THE rule every reader asks, the
Programmer's Installed list and plugin page and Browse (``GET
/api/plugins/updates``), and the AI assistant's browse and its update_plugin.

An installed plugin has an update when the catalog it was installed from
(core/plugin_catalogs.py ``came_from``) lists a newer version of it, by the
version rule (utils/version_rule.py). One that records no version is older
than any listed, and one with no catalog of its own has none. A catalog's
plugin with the same id is another plugin, never an update.

The update says what its new version needs that this system lacks, read from
the catalog's entry before anything downloads, so nothing is offered that the
install would refuse: ``needs_openavc``, the OpenAVC release it needs when
this one is older, and ``not_for_this_system``, when its ``platforms`` leave
this system out (core/plugin_platforms.py). Either means it cannot be
installed here, and the update is listed with it so the reader can say why.
A plugin that does not run here has an update when its new version does.
"""

from __future__ import annotations

from typing import Any

from openavc.core import plugin_installer
from openavc.core.plugin_browse import browse_catalogs
from openavc.core.plugin_catalogs import NOT_FROM_A_CATALOG
from openavc.core.plugin_platforms import not_for_this_system
from openavc.core.system_plugins import UPDATED_FROM_ITS_OWN_CATALOG
from openavc.utils.version_rule import compare_versions


def _running() -> str:
    from openavc.version import __version__

    return __version__


def _is_newer(listed: Any, installed: str) -> bool:
    """Whether the catalog's version is newer than the installed one: always
    when the installed copy records none, never when the catalog's is no
    version."""
    if not isinstance(listed, str) or not listed:
        return False
    if not installed:
        return True
    return compare_versions(listed, installed) == 1


def update_of(installed: dict[str, Any], listed: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The update of one installed plugin (an item of
    ``plugin_installer.list_installed_plugins``) among the catalogs'
    plugins (``browse_catalogs``), or None when it has none."""
    entry = _own_catalogs_entry(installed, listed)
    installed_version = installed.get("version") or ""
    if entry is None or not _is_newer(entry.get("version"), installed_version):
        return None
    return {
        "plugin_id": installed["id"],
        "name": entry.get("name") or installed["id"],
        "catalog": entry["catalog"],
        "installed_version": installed_version,
        "version": entry["version"],
        "file_url": entry["file_url"],
        **_what_it_needs(entry),
    }


def _own_catalogs_entry(installed: dict[str, Any], listed: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The entry for the installed plugin in the catalog it came from, with
    an address to install; None when it has no catalog or that catalog lists
    it nowhere to install from."""
    catalog = installed.get("catalog")
    if not catalog:
        return None
    return next((e for e in listed if _lists(e, installed["id"], catalog)), None)


def _lists(entry: dict[str, Any], plugin_id: str, catalog: str) -> bool:
    """Whether ``entry`` is ``catalog``'s listing of ``plugin_id``, with an
    address to install it from."""
    same = (entry.get("id"), entry.get("catalog")) == (plugin_id, catalog)
    return same and bool(entry.get("file_url"))


def _what_it_needs(entry: dict[str, Any]) -> dict[str, str]:
    """What the catalog's version needs that this system lacks:
    ``needs_openavc`` and ``not_for_this_system``, each only when it does."""
    needs: dict[str, str] = {}
    minimum = entry.get("min_openavc_version")
    if isinstance(minimum, str) and compare_versions(minimum, _running()) == 1:
        needs["needs_openavc"] = minimum
    said = not_for_this_system(entry.get("platforms"))
    if said:
        needs["not_for_this_system"] = said
    return needs


def updates_in(listed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every installed plugin's update among the catalogs' plugins, in the
    installed list's order."""
    updates = (update_of(item, listed) for item in plugin_installer.list_installed_plugins())
    return [update for update in updates if update is not None]


async def available(force: bool = False) -> dict[str, Any]:
    """Every installed plugin's update, from the catalogs' cached listing
    (``force`` fetches them now), and why a catalog could not be read, as
    ``browse_catalogs`` says it. Never raises."""
    listing = await browse_catalogs(force=force)
    return {"updates": updates_in(listing["plugins"]), "error": listing["error"]}


async def update_for(plugin_id: str) -> tuple[dict[str, Any] | None, str]:
    """``(update, "")`` for an installed plugin with an update this system
    can install, else ``(None, why)``: one sentence the AI assistant tells
    the person."""
    installed = next((p for p in plugin_installer.list_installed_plugins() if p["id"] == plugin_id), None)
    if installed is None:
        return None, f"Plugin '{plugin_id}' is not installed."
    if not installed.get("catalog"):
        return None, UPDATED_FROM_ITS_OWN_CATALOG if installed.get("part_of_system") else NOT_FROM_A_CATALOG
    listing = await browse_catalogs()
    update = update_of(installed, listing["plugins"])
    if update is None:
        if listing["error"]:
            return None, f"Could not fetch the plugin catalogs: {listing['error']}"
        version = installed.get("version")
        return None, f"Plugin '{plugin_id}' is up to date" + (f" at v{version}." if version else ".")
    return (None, why) if (why := cannot_install(update)) else (update, "")


def cannot_install(update: dict[str, Any]) -> str:
    """Why this system cannot install ``update``, or "" when it can."""
    version, plugin_id = update["version"], update["plugin_id"]
    if "not_for_this_system" in update:
        said = update["not_for_this_system"]
        return f"Version {version} of plugin '{plugin_id}' {said[0].lower()}{said[1:]}."
    if "needs_openavc" in update:
        return (
            f"Version {version} of plugin '{plugin_id}' needs OpenAVC v{update['needs_openavc']} "
            f"or later, and this system runs v{_running()}. Update OpenAVC first."
        )
    return ""
