"""Updating an installed catalog plugin: THE update every door makes, which
keeps the working version until the new one has started.

The install itself is the installer's (core/plugin_installer.py: the
download, its hashes, the declared dependencies, loading the class); this
module is what an update does around it. Under the plugin's install lock, in
this order:

1. The catalog: an update comes from the catalog the plugin was installed
   from and no other (``catalog_of_update``), checked before anything stops.
2. The stop: a running plugin is stopped by the running system's half of the
   update, which the door hands in (``PluginRun``; core/plugin_enable.py
   ``UpdateRun`` for a door that holds the engine).
3. The swap: the working copy moves aside to a hidden ``.<id>.update-bak``
   folder and the new version is installed and loaded where it was.
4. The judgement: a plugin that was running is started in its new version; one
   that was not has the new version's declarations judged as a start judges
   them (core/plugin_manifest.py ``start_refusal``), whether it runs on this
   computer aside. Only a new version that passed is kept, and the working
   copy dropped.

A new version that cannot be installed, does not load or fails that judgement
is not kept: the previous version is put back, loaded again and, when it was
running, started again. When it then does not run, its project entry is saved
turned off, as an Enable whose start failed leaves it. The answer's ``error``
is one sentence for what became of both versions, which the Programmer shows.

The plugin's drivers go with the old version and come back with whichever
version is installed at the end; the devices on them follow once
(drivers/plugin_drivers.py).
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from openavc.core import plugin_catalogs
from openavc.core import plugin_installer as installer
from openavc.core.plugin_catalogs import PluginCatalog
from openavc.core.plugin_declarations import platform_supported
from openavc.core.plugin_loader import (
    _PLUGIN_CLASS_REGISTRY,
    get_platform_id,
    unregister_plugin_class,
)
from openavc.core.plugin_manifest import start_refusal
from openavc.drivers import plugin_drivers
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The reason given when a failure says nothing itself (an exception with no
#: text): the Log has its type and where it was raised.
_SEE_THE_LOG = "the Log has the details"


def catalog_of_update(plugin_id: str, file_url: str) -> PluginCatalog:
    """The catalog an update of ``plugin_id`` from ``file_url`` installs from:
    the one the plugin was installed from, and no other. THE rule
    ``update_plugin`` asks before it stops the plugin, so one whose update is
    refused keeps running.

    Raises ``PartOfSystemError`` or ``NotItsCatalogError`` when the address is
    another catalog's (core/plugin_catalogs.py, ``for_update``), and
    ``ValueError`` when it is no catalog's, the plugin is not installed, or
    the id could not be a plugin's.
    """
    installer._validate_plugin_id(plugin_id)
    plugin_dir = installer.PLUGIN_REPO_DIR / plugin_id
    if not plugin_dir.exists():
        raise ValueError(f"Plugin '{plugin_id}' is not installed")
    return plugin_catalogs.for_update(plugin_dir, file_url)


class PluginRun(Protocol):
    """The running system's half of an update, which the door that holds the
    engine hands in (core/plugin_enable.py ``UpdateRun``)."""

    async def stop(self) -> bool:
        """Stop the plugin for the update: whether to start it again after
        (it was running, and the project has it)."""

    async def start(self) -> str | None:
        """Start the version installed now: None once it runs, else why it
        did not, as the plugin's card says it."""

    async def turn_off(self) -> None:
        """Save the plugin's entry turned off, as a failed Enable leaves it."""


async def update_plugin(
    plugin_id: str, file_url: str, run: PluginRun | None = None,
) -> dict[str, Any]:
    """Update a plugin, keeping the working version until the new one has
    started (the module docstring has the order).

    Answers ``{"status": "installed", "restarted"}``, or ``{"status":
    "update_failed", "error", "rolled_back": True, "restarted",
    "turned_off"}`` with ``error`` the sentence for what became of both
    versions. Without ``run``, nothing is stopped or started.
    """
    installer._validate_plugin_id(plugin_id)
    async with installer._get_plugin_lock(plugin_id):
        plugin_dir = installer.PLUGIN_REPO_DIR / plugin_id
        catalog_of_update(plugin_id, file_url)

        # Refuse an unwritable cache before changing the working installation.
        # Registration clears newly loaded/rollback caches again after install.
        try:
            installer._clear_installed_bytecode(plugin_dir)
        except OSError as exc:
            raise ValueError(
                "OpenAVC could not refresh cached plugin code. Check write access to the Python cache directory, then retry."
            ) from exc

        restart = await run.stop() if run is not None else False
        update = _Update(plugin_id, file_url, run if restart else None)
        update.move_aside()
        before = plugin_drivers.release(plugin_id)
        try:
            return await update.finish()
        finally:
            await plugin_drivers.follow(*before, *plugin_drivers.drivers_of(plugin_id))


@dataclass
class _Update:
    """One update, once the plugin is stopped: the new version installed
    where the working copy was, which waits in ``backup_dir`` until the new
    one is kept. ``run`` only when the plugin is to be started again."""

    plugin_id: str
    file_url: str
    run: PluginRun | None

    @property
    def plugin_dir(self) -> Path:
        return installer.PLUGIN_REPO_DIR / self.plugin_id

    @property
    def backup_dir(self) -> Path:
        # A hidden name, so list_installed_plugins skips it.
        return installer.PLUGIN_REPO_DIR / f".{self.plugin_id}.update-bak"

    def move_aside(self) -> None:
        """The working copy into ``backup_dir`` (an atomic same-folder
        rename), its class unregistered."""
        if self.backup_dir.exists():
            shutil.rmtree(self.backup_dir, ignore_errors=True)
        os.replace(self.plugin_dir, self.backup_dir)
        unregister_plugin_class(self.plugin_id)

    async def finish(self) -> dict[str, Any]:
        """The new version kept, or the previous one put back: the answer."""
        refusal = await self._new_version_refusal()
        if refusal is None:
            shutil.rmtree(self.backup_dir, ignore_errors=True)
            return {"status": "installed", "plugin_id": self.plugin_id, "restarted": self.run is not None}
        log.warning(f"Plugin '{self.plugin_id}' update was not kept, rolled back: {refusal}")
        return await self._put_back(refusal)

    async def _new_version_refusal(self) -> str | None:
        """Why the new version is not kept, or None once it is installed,
        loaded, and started (or would be, for a plugin not running)."""
        try:
            result = await installer._do_install(self.plugin_id, self.file_url)
        except Exception as e:  # Catch-all: any failure of the install keeps the working version
            log.warning(f"Plugin '{self.plugin_id}' new version was not installed: {type(e).__name__}: {e}")
            return str(e).strip() or f"The new version could not be installed: {_SEE_THE_LOG}"
        if result.get("status") != "installed":
            return f"The new version did not load: {result.get('error')}"
        if self.run is None:
            refusal = _start_refusal(self.plugin_id)
            return f"The new version cannot start: {refusal}" if refusal else None
        why = await self._start()
        return None if why is None else f"The new version did not start: {why}"

    async def _start(self) -> str | None:
        """``run.start()``: None once the plugin runs, else why not. A start
        that raised, or answered with no reason, did not run it."""
        try:
            why = await self.run.start()
        except Exception as e:  # Catch-all: whatever raised, the plugin is not running
            log.exception(f"Plugin '{self.plugin_id}' could not be started")
            return str(e).strip() or _SEE_THE_LOG
        return None if why is None else why.strip() or _SEE_THE_LOG

    async def _put_back(self, refusal: str) -> dict[str, Any]:
        """The previous version back in place and loaded; the answer says what
        became of it."""
        unregister_plugin_class(self.plugin_id)
        if self.plugin_dir.exists():
            shutil.rmtree(self.plugin_dir, ignore_errors=True)
        os.replace(self.backup_dir, self.plugin_dir)
        previous, restarted = await self._previous_version()
        sentences = [refusal, previous]
        turned_off = self.run is not None and not restarted and await self._turned_off()
        if turned_off:
            sentences.append("The plugin is turned off in the project.")
        return {
            "status": "update_failed",
            "plugin_id": self.plugin_id,
            "error": " ".join(_sentence(text) for text in sentences),
            "rolled_back": True,
            "restarted": restarted,
            "turned_off": turned_off,
        }

    async def _previous_version(self) -> tuple[str, bool]:
        """The previous version loaded again, and started again when it was
        running: what became of it, and whether it runs."""
        loaded = installer._registered(self.plugin_id, self.plugin_dir)
        if loaded["status"] != "installed":
            return f"The previous version is back but did not load: {loaded['error']}", False
        if self.run is None:
            return "The previous version is still installed.", False
        why = await self._start()
        if why is None:
            return "The previous version is running again.", True
        return f"The previous version is back but did not start either: {why}", False

    async def _turned_off(self) -> bool:
        """The plugin's entry saved turned off: whether it was."""
        try:
            await self.run.turn_off()
        except Exception:  # Catch-all: the files are in place whatever the save did
            log.exception(f"Plugin '{self.plugin_id}' could not be saved turned off")
            return False
        return True


def _start_refusal(plugin_id: str) -> str | None:
    """What a start would refuse ``plugin_id``'s registered class for, or
    None: the loader's judgement (core/plugin_manifest.py ``start_refusal``),
    with whether the plugin runs on this computer left out."""
    plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
    platform_id = get_platform_id()
    if plugin_class is None or not platform_supported(getattr(plugin_class, "PLUGIN_INFO", {}), platform_id):
        return None
    refusal = start_refusal(plugin_class, platform_id)
    return refusal[0] if refusal else None


def _sentence(text: str) -> str:
    """``text`` ending as a sentence ends."""
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."
