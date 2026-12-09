"""What the plugin catalogs list: each catalog's ``index.json``, cached, and
THE one listing of them that Browse and the assistant read
(``browse_catalogs``). The catalogs themselves are core/plugin_catalogs.py's
table; installing from one is core/plugin_installer.py, and which installed
plugin each listing updates is core/plugin_updates.py.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

from openavc.core.plugin_catalogs import CATALOGS, PluginCatalog
from openavc.core.plugin_platforms import not_for_this_system
from openavc.utils.logger import get_logger
from openavc.utils.outbound import internet_client, internet_failure

log = get_logger(__name__)


class CatalogIndexCache:
    """Cached fetch of one plugin catalog's index.json."""

    def __init__(self, catalog: PluginCatalog, ttl: float = 600.0):
        self._catalog = catalog
        self._ttl = ttl
        self._data: list[dict[str, Any]] = []
        self._last_fetch: float = 0
        self._error: str | None = None

    def _fresh(self, now: float) -> bool:
        return bool(self._data) and (now - self._last_fetch) < self._ttl

    async def get(self, force: bool = False) -> tuple[list[dict[str, Any]], str | None]:
        """Return (plugins_list, error_or_none). Never raises."""
        now = time.monotonic()
        if not force and self._fresh(now):
            return self._data, None

        try:
            async with internet_client(timeout=15.0) as client:
                resp = await client.get(self._catalog.file_url("index.json"))
                resp.raise_for_status()
                data = resp.json()
                self._data = data.get("plugins", [])
                self._last_fetch = now
                self._error = None
                return self._data, None
        except (httpx.HTTPError, OSError, ValueError, KeyError, AttributeError) as e:
            # HTTPError: status/transport errors; OSError: network; the rest: JSON
            self._error = internet_failure(e, "raw.githubusercontent.com") or str(e)
            log.warning(f"Failed to fetch the {self._catalog.name} plugin catalog's index: {e}")
            return self._data, self._error


_caches = {catalog.id: CatalogIndexCache(catalog) for catalog in CATALOGS}


def _listed_in(catalog: PluginCatalog, entry: dict[str, Any]) -> dict[str, Any]:
    """A catalog's index entry as a reader gets it: naming its catalog, with
    the address an install of it is asked for, and, for a plugin that does
    not run on this system, why (``not_for_this_system``,
    core/plugin_platforms.py), which Browse shows with Install off."""
    listed = {**entry, "catalog": catalog.id, "catalog_name": catalog.name}
    if isinstance(entry.get("file"), str) and entry["file"]:
        listed["file_url"] = catalog.file_url(entry["file"])
    said = not_for_this_system(entry.get("platforms"))
    if said:
        listed["not_for_this_system"] = said
    return listed


async def browse_catalogs(force: bool = False) -> dict[str, Any]:
    """Every catalog's plugins, as Browse and the assistant read them. Never
    raises.

    ``plugins`` is one list in the catalogs' order, each entry naming its
    ``catalog`` (the id), ``catalog_name`` and ``file_url``, and
    ``not_for_this_system`` when it does not run here. ``catalogs`` is
    the table with each catalog's own ``error``, so one that could not be
    fetched hides none of another's plugins. ``error`` is None when every
    catalog answered, else what the ones that did not said. ``force`` fetches
    past the cached copies.
    """
    fetched = await asyncio.gather(
        *(_caches[catalog.id].get(force=force) for catalog in CATALOGS)
    )
    plugins: list[dict[str, Any]] = []
    catalogs: list[dict[str, Any]] = []
    errors: list[str] = []
    for catalog, (entries, error) in zip(CATALOGS, fetched):
        catalogs.append({
            "id": catalog.id,
            "name": catalog.name,
            "description": catalog.description,
            "error": error,
        })
        plugins.extend(_listed_in(catalog, e) for e in entries if isinstance(e, dict))
        if error:
            errors.append(f"{catalog.name} catalog: {error}")
    return {"plugins": plugins, "catalogs": catalogs, "error": " ".join(errors) or None}
