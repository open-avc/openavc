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
3. The swap: the working copy moves aside to a hidden ``.<id>.update-previous``
   folder and the new version is installed and loaded where it was.
4. The judgement: a plugin that was running is started in its new version; one
   that was not has the new version's declarations judged as a start judges
   them (core/plugin_manifest.py ``start_refusal``). Whether it runs on this
   system was judged by the install, from the systems its source declares;
   one that works them out as it runs is judged by its start. Only a new
   version that passed is kept, and the working copy dropped.

A new version that cannot be installed, does not load or fails that judgement
is not kept: the previous version is put back, loaded again and, when it was
running, started again. When it then does not run, its project entry is saved
turned off, as an Enable whose start failed leaves it. The answer's ``error``
is one sentence for what became of both versions, which the Programmer shows.

The plugin's drivers go with the old version and come back with whichever
version is installed at the end; the devices on them follow once
(drivers/plugin_drivers.py).

An update the server never finished (stopped, or the power lost, part way)
leaves the working copy in ``.<id>.update-previous``: that name means the
previous version, whole, not yet given up. A folder is only ever deleted after
it has been renamed to ``.<id>.update-old`` (``_discard``), so a delete cut
short can never leave half a folder under the name that is put back. The next
start puts each such backup back before the plugins' drivers load
(``restore_interrupted``, core/engine_lifecycle.py) and sweeps what was being
discarded.

An earlier release named its backup ``.<id>.update-bak`` and could leave one
behind after an update it finished (a delete a held file cut short), so that
name may be part of an older version beside a working one. The start puts it
back only when the plugin's folder is missing or its code does not load, and
otherwise deletes it.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from openavc.core import plugin_catalogs, plugin_outcome
from openavc.core import plugin_installer as installer
from openavc.core.plugin_catalogs import PluginCatalog
from openavc.core.plugin_declarations import is_plugin_id, platform_supported
from openavc.core.plugin_import import make_deps_loadable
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
#: The same, said to the AI assistant in place of a plugin's own text.
_SEE_THE_PROGRAMMERS_LOG = "the Programmer's Log has the details"

#: The working copy, waiting while its update runs: ``.<id>.update-previous``.
_BACKUP = ".update-previous"
#: The name an earlier release gave it, which may be left over from an update
#: that finished: ``.<id>.update-bak``.
_EARLIER_BACKUP = ".update-bak"
#: A folder being deleted: ``.<id>.update-old``.
_DISCARDED = ".update-old"


def _backup_dir(plugin_id: str) -> Path:
    # A hidden name, so neither the scan nor list_installed_plugins reads it.
    return installer.PLUGIN_REPO_DIR / f".{plugin_id}{_BACKUP}"


def _discard(folder: Path, plugin_id: str) -> None:
    """Delete ``folder``, renamed to ``.<id>.update-old`` first, so a delete
    cut short leaves nothing under a name that is put back. One that cannot
    be renamed is deleted where it is."""
    discarded = installer.PLUGIN_REPO_DIR / f".{plugin_id}{_DISCARDED}"
    shutil.rmtree(discarded, ignore_errors=True)
    try:
        os.replace(folder, discarded)
    except OSError as e:
        log.warning(f"Plugin '{plugin_id}': could not set {folder.name} aside to delete it: {e}")
        discarded = folder
    shutil.rmtree(discarded, ignore_errors=True)


def restore_interrupted() -> None:
    """Put back the working copy of each plugin whose update never finished
    (its ``.<id>.update-previous``), over whatever part of the new version
    was written; put back an earlier release's ``.<id>.update-bak`` only
    where the plugin's folder is missing or its code does not load, and
    delete it otherwise; and finish deleting what an update was discarding.
    A plugin whose install lock is held now is left to that operation. Run
    at the start, before the plugins' drivers load; never fails the start."""
    try:
        folders = sorted(installer.PLUGIN_REPO_DIR.iterdir())
    except OSError:  # no plugin folder yet, or it cannot be read: nothing to put back
        return
    for folder in folders:
        plugin_id = _left_by_an_update(folder.name)
        if plugin_id is None or installer.under_way(plugin_id):
            continue
        try:
            _restore_or_sweep(folder, plugin_id)
        except OSError as e:
            log.error(f"Plugin '{plugin_id}': what an unfinished update left could not be put right: {e}")


def _left_by_an_update(name: str) -> str | None:
    """The plugin id ``name`` is an update's backup or discard of, or None."""
    for suffix in (_BACKUP, _EARLIER_BACKUP, _DISCARDED):
        if name.startswith(".") and name.endswith(suffix):
            plugin_id = name[1:-len(suffix)]
            return plugin_id if is_plugin_id(plugin_id) else None
    return None


def _restore_or_sweep(folder: Path, plugin_id: str) -> None:
    if folder.name.endswith(_DISCARDED):
        shutil.rmtree(folder, ignore_errors=True)
        return
    plugin_dir = installer.PLUGIN_REPO_DIR / plugin_id
    if _left_beside_a_working_plugin(folder, plugin_dir):
        _discard(folder, plugin_id)
        log.warning(
            f"Plugin '{plugin_id}': removed a copy of an earlier version that an update left behind; "
            "the installed version is kept"
        )
        return
    if plugin_dir.exists():
        _discard(plugin_dir, plugin_id)
    os.replace(folder, plugin_dir)
    log.warning(f"Plugin '{plugin_id}': an update did not finish, so the previous version was put back")


def _left_beside_a_working_plugin(folder: Path, plugin_dir: Path) -> bool:
    """Whether ``folder`` is an earlier release's backup beside a plugin
    folder whose code loads: one that update finished, left behind."""
    if not folder.name.endswith(_EARLIER_BACKUP):
        return False
    return plugin_dir.exists() and _loads(plugin_dir)


def _loads(plugin_dir: Path) -> bool:
    """Whether the plugin's folder loads as the startup scan will judge it,
    its dependencies loadable first, as the scan makes them."""
    make_deps_loadable(installer.PLUGIN_REPO_DIR / ".deps")
    return plugin_outcome.loads(plugin_dir)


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
    plugin_id = installer._validate_plugin_id(plugin_id)
    plugin_dir = installer.PLUGIN_REPO_DIR / plugin_id
    if not plugin_dir.exists():
        raise ValueError(f"Plugin '{plugin_id}' is not installed")
    return plugin_catalogs.for_update(plugin_dir, file_url)


class PluginRun(Protocol):
    """The running system's half of an update, which the door that holds the
    engine hands in (core/plugin_enable.py ``UpdateRun``). ``for_cloud``: the
    answer is the AI assistant's, so the update's ``error`` never carries a
    plugin's own text (``start`` words its reason the same way)."""

    for_cloud: bool

    async def stop(self) -> bool:
        """Stop the plugin for the update: whether to start it again after
        (it was running, and the project has it)."""

    async def start(self) -> str | None:
        """Start the version installed now: None once it runs, else why it
        did not, as the plugin's card says it (as the cloud may be told it,
        for the cloud)."""

    async def turn_off(self) -> None:
        """Save the plugin's entry turned off, as a failed Enable leaves it."""


async def update_plugin(
    plugin_id: str, file_url: str, run: PluginRun | None = None,
) -> dict[str, Any]:
    """Update a plugin, keeping the working version until the new one has
    started (the module docstring has the order).

    Answers ``{"status": "installed", "restarted"}``, with
    ``needs_attention`` when a dependency of the new version is unmet (it is
    kept on the same terms as any), or ``{"status": "update_failed",
    "error", "rolled_back": True, "restarted", "turned_off"}`` with ``error``
    the sentence for what became of both versions. Without ``run``, nothing
    is stopped or started. A ``run`` for the cloud has that sentence say
    "the Programmer's Log has the details" where a plugin's own text would
    be (what its code raised as it loaded or started).
    """
    plugin_id = installer._validate_plugin_id(plugin_id)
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
        update = _Update(plugin_id, file_url, run if restart else None, getattr(run, "for_cloud", False))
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
    one is kept. ``run`` only when the plugin is to be started again;
    ``for_cloud`` when the answer is the AI assistant's."""

    plugin_id: str
    file_url: str
    run: PluginRun | None
    for_cloud: bool = False

    @property
    def plugin_dir(self) -> Path:
        return installer.PLUGIN_REPO_DIR / self.plugin_id

    @property
    def backup_dir(self) -> Path:
        return _backup_dir(self.plugin_id)

    def move_aside(self) -> None:
        """The working copy into ``backup_dir`` (an atomic same-folder
        rename), its class unregistered."""
        for backup in (self.backup_dir, installer.PLUGIN_REPO_DIR / f".{self.plugin_id}{_EARLIER_BACKUP}"):
            if backup.exists():
                _discard(backup, self.plugin_id)
        os.replace(self.plugin_dir, self.backup_dir)
        unregister_plugin_class(self.plugin_id)

    async def finish(self) -> dict[str, Any]:
        """The new version kept, or the previous one put back: the answer."""
        refusal = await self._new_version_refusal()
        if refusal is None:
            _discard(self.backup_dir, self.plugin_id)
            return {
                "status": "installed", "plugin_id": self.plugin_id, "restarted": self.run is not None,
                **plugin_outcome.attention(self.plugin_dir),
            }
        log.warning(f"Plugin '{self.plugin_id}' update was not kept, rolled back: {refusal}")
        return await self._put_back(refusal)

    async def _new_version_refusal(self) -> str | None:
        """Why the new version is not kept, or None once it is installed,
        loaded, and started (or would be, for a plugin not running)."""
        try:
            result = await installer._do_install(self.plugin_id, self.file_url)
        except Exception as e:  # Catch-all: any failure of the install keeps the working version
            log.warning(f"Plugin '{self.plugin_id}' new version was not installed: {type(e).__name__}: {e}")
            said = installer.download_failure(self.plugin_id, e) or str(e).strip()
            return said or f"The new version could not be installed: {self._see_the_log}"
        if result.get("status") != "installed":
            return f"The new version did not load: {self._plugins_own(result.get('error'))}"
        if self.run is None:
            refusal = _start_refusal(self.plugin_id)
            if refusal is None:
                return None
            said, its_own = refusal
            return f"The new version cannot start: {self._plugins_own(said) if its_own else said}"
        why = await self._start()
        return None if why is None else f"The new version did not start: {why}"

    async def _start(self) -> str | None:
        """``run.start()``: None once the plugin runs, else why not. A start
        that raised, or answered with no reason, did not run it."""
        try:
            why = await self.run.start()
        except Exception as e:  # Catch-all: whatever raised, the plugin is not running
            log.exception(f"Plugin '{self.plugin_id}' could not be started")
            return self._plugins_own(str(e))
        return None if why is None else why.strip() or self._see_the_log

    @property
    def _see_the_log(self) -> str:
        return _SEE_THE_PROGRAMMERS_LOG if self.for_cloud else _SEE_THE_LOG

    def _plugins_own(self, text: Any) -> str:
        """Text a plugin's own code may have written (what it raised as it
        loaded or started): as it stands, but never to the cloud, which is
        sent to the Log."""
        if self.for_cloud:
            return self._see_the_log
        return str(text or "").strip() or self._see_the_log

    async def _put_back(self, refusal: str) -> dict[str, Any]:
        """The previous version back in place and loaded; the answer says what
        became of it."""
        unregister_plugin_class(self.plugin_id)
        if self.plugin_dir.exists():
            _discard(self.plugin_dir, self.plugin_id)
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
            return f"The previous version is back but did not load: {self._plugins_own(loaded['error'])}", False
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


def _start_refusal(plugin_id: str) -> tuple[str, bool] | None:
    """What a start would refuse ``plugin_id``'s registered class for, and
    whether that is the plugin's own text, or None: the loader's judgement
    (core/plugin_manifest.py ``start_refusal``).
    A class whose platforms leave this system out is not refused here: the
    install refused the ones its source declares, and a start lists the rest
    as not compatible."""
    plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
    platform_id = get_platform_id()
    if plugin_class is None or not platform_supported(getattr(plugin_class, "PLUGIN_INFO", {}), platform_id):
        return None
    return start_refusal(plugin_class, platform_id)


def _sentence(text: str) -> str:
    """``text`` ending as a sentence ends."""
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."
