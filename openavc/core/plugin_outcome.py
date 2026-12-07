"""What became of an installed plugin's folder the last time its code was
loaded: THE outcome record, one per plugin folder.

Every way a plugin arrives writes it once its code has been loaded (or not):
an install from a catalog and an update (core/plugin_installer.py
``load_installed``, which core/plugin_update.py's swap and put-back call), a
project bundle (core/project_library.py), and the startup scan of the folders
on disk (``PluginLoader.scan_plugins``), which also clears a record a folder's
load no longer earns. Every list reads it: the Installed list and the plugin's
page (``PluginLoader.list_plugins`` and ``get_plugin_info``, through
``listed``), the Browse card (``plugin_installer.list_installed_plugins``) and
the AI assistant, which is told ``cloud_sentence`` and never the plugin's own
exception text.

A folder whose code did not load is installed: its files are there to update
or uninstall, so it is listed as ``LOAD_FAILED`` and never as missing.

The record is a dot-file in the plugin's folder, so it goes wherever the
folder goes (an uninstall, an update's swap), and a project export leaves it
behind (core/plugin_catalogs.py ``export_files``). No record means the code
loaded. The plain-text record an earlier release wrote (``.install-error``,
the reason alone) reads as a load that failed, and the next write replaces
it. Writing is best-effort: the log already has what happened.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openavc.core.plugin_declarations import UNREAD, info_value, is_plugin_id, plugin_id_problem
from openavc.core.plugin_import import load_plugin_class, plugin_folders, purge_plugin_modules
from openavc.core.plugin_source import read_folder
from openavc.core.system_plugins import is_part_of_system
from openavc.utils.logger import get_logger

# The loader's logger: the Programmer's plugin page shows its lines.
log = get_logger("openavc.core.plugin_loader")

#: The record's file in the plugin's folder.
RECORD = ".outcome"
#: The record an earlier release wrote: the reason a load failed, as text.
_EARLIER_RECORD = ".install-error"

#: Its code did not load: the plugin is installed and cannot start.
LOAD_FAILED = "load_failed"

#: What a reader is told when the record itself could not be read.
_UNREADABLE = "OpenAVC could not read how this plugin last loaded. Restart OpenAVC to load it again."


@dataclass(frozen=True)
class Outcome:
    """How the plugin's code last loaded: its status, and why."""

    status: str
    reason: str


def read(plugin_dir: Path) -> Outcome | None:
    """The folder's record, or None when its code loaded."""
    try:
        data = json.loads((plugin_dir / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _earlier_record(plugin_dir)
    except (OSError, ValueError):
        return Outcome(LOAD_FAILED, _UNREADABLE)
    if not isinstance(data, dict) or not isinstance(data.get("status"), str):
        return Outcome(LOAD_FAILED, _UNREADABLE)
    return Outcome(data["status"], str(data.get("reason") or ""))


def _earlier_record(plugin_dir: Path) -> Outcome | None:
    try:
        text = (plugin_dir / _EARLIER_RECORD).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        text = ""
    return Outcome(LOAD_FAILED, text or _UNREADABLE)


def note_load(plugin_dir: Path, error: str | None) -> None:
    """The record once the plugin's code was loaded: ``LOAD_FAILED`` with
    ``error``, or, when it loaded, no record of a failed load. A record of
    another status stays: it is about more than the code loading."""
    try:
        (plugin_dir / _EARLIER_RECORD).unlink(missing_ok=True)
        if error:
            _write(plugin_dir, Outcome(LOAD_FAILED, error))
            return
        current = read(plugin_dir)
        if current is not None and current.status == LOAD_FAILED:
            (plugin_dir / RECORD).unlink(missing_ok=True)
    except OSError as e:
        log.warning(f"Could not record how plugin folder '{plugin_dir.name}' loaded: {e}")


def _write(plugin_dir: Path, outcome: Outcome) -> None:
    text = json.dumps({"status": outcome.status, "reason": outcome.reason})
    (plugin_dir / RECORD).write_text(text, encoding="utf-8")


def load_scanned(folder: Path) -> type | None:
    """One folder the startup scan found, loaded and its outcome recorded:
    the plugin class it declares, or None. A class whose id is not a plugin
    id (plugin_declarations' rule, the one the installer refuses an id by)
    is not loaded: the id names the plugin's state (``plugin.<id>.``), so a
    dotted one would read and write another plugin's keys."""
    loaded = load_plugin_class(folder)
    problem = loaded.problem
    if loaded.plugin_class is not None:
        problem = plugin_id_problem(loaded.plugin_class.PLUGIN_INFO["id"])
        if problem is not None:
            purge_plugin_modules(f"plugin_{folder.name}")
    note_load(folder, problem)
    if problem is not None:
        log.warning(f"Plugin folder '{folder.name}' was not loaded: {problem}")
        return None
    return loaded.plugin_class


def not_loaded(plugin_repo: Path) -> dict[str, tuple[Path, Outcome]]:
    """Each folder of ``plugin_repo`` whose record says its code did not
    load, by folder name (a plugin's id)."""
    if not plugin_repo.is_dir():
        return {}
    found: dict[str, tuple[Path, Outcome]] = {}
    for folder in plugin_folders(plugin_repo):
        outcome = read(folder)
        if outcome is not None and outcome.status == LOAD_FAILED:
            found[folder.name] = (folder, outcome)
    return found


def _repo(plugin_repo: Path | None) -> Path:
    """``plugin_repo``, or the system's plugin folder when None."""
    if plugin_repo is not None:
        return plugin_repo
    from openavc.system_config import PLUGIN_REPO_DIR

    return PLUGIN_REPO_DIR


def entries(plugin_repo: Path | None, *, for_cloud: bool) -> list[dict[str, Any]]:
    """Each plugin in ``plugin_repo`` (None: the system's) whose code did not
    load, as the Installed list shows it (``listed``)."""
    return [
        listed(folder, outcome, for_cloud=for_cloud)
        for folder, outcome in not_loaded(_repo(plugin_repo)).values()
    ]


def entry_for(plugin_id: str, plugin_repo: Path | None, *, for_cloud: bool) -> dict[str, Any] | None:
    """``plugin_id`` as the Installed list shows it when its folder in
    ``plugin_repo`` (None: the system's) did not load, else None (not
    installed, or it loaded)."""
    if not is_plugin_id(plugin_id):
        return None
    folder = _repo(plugin_repo) / plugin_id
    outcome = read(folder) if folder.is_dir() else None
    if outcome is None or outcome.status != LOAD_FAILED:
        return None
    return listed(folder, outcome, for_cloud=for_cloud)


def enable_refusal(plugin_id: str, reason: str) -> str:
    """What an Enable of a plugin whose code did not load is answered."""
    return f"Plugin '{plugin_id}' is installed, but its code did not load, so it cannot be enabled: {reason}"


def installed(plugin_id: str, plugin_repo: Path | None) -> bool:
    """Whether ``plugin_id`` has a folder in ``plugin_repo`` (None: the
    system's), whether or not its code loaded."""
    return is_plugin_id(plugin_id) and (_repo(plugin_repo) / plugin_id).is_dir()


def not_loaded_among(plugin_ids, plugin_repo: Path | None) -> list[str]:
    """Those of ``plugin_ids``, in order, installed in ``plugin_repo`` (None:
    the system's) whose code did not load."""
    return [p for p in plugin_ids if entry_for(p, plugin_repo, for_cloud=True) is not None]


def cloud_sentence(plugin_id: str) -> str:
    """What the AI assistant is told of a plugin whose code did not load. The
    reason is what the plugin's code raised, its own text or Python's: the
    plugin's page shows it, and the Log has it."""
    return (
        f"Plugin '{plugin_id}' was installed but couldn't load. "
        "The Programmer's Log has the details."
    )


def listed(plugin_dir: Path, outcome: Outcome, *, for_cloud: bool) -> dict[str, Any]:
    """A plugin whose code did not load, as the Installed list and its page
    show it: its name and version as its source declares them, and why."""
    plugin_id = plugin_dir.name
    info = source_info(plugin_dir)
    listing = {
        "plugin_id": plugin_id,
        "name": _text(info, "name") or plugin_id,
        "version": _text(info, "version"),
        "author": _text(info, "author"),
        "description": _text(info, "description"),
        "category": _text(info, "category"),
        "status": LOAD_FAILED,
        "platforms": [],
        "capabilities": [],
        "installed": True,
        "compatible": True,
        "error": cloud_sentence(plugin_id) if for_cloud else outcome.reason,
    }
    if is_part_of_system(plugin_id):
        listing["part_of_system"] = True
    return listing


def browse_status(plugin_dir: Path, *, registered: bool) -> dict[str, str]:
    """How Browse's installed list reads a folder: ``loaded``, or
    ``LOAD_FAILED`` with why. A plugin whose class is registered runs from
    it, so it never reads as not loaded."""
    outcome = None if registered else read(plugin_dir)
    if outcome is not None and outcome.status == LOAD_FAILED:
        return {"status": LOAD_FAILED, "error": outcome.reason}
    return {"status": "loaded"}


def source_info(plugin_dir: Path) -> dict:
    """``PLUGIN_INFO`` as the folder's source declares it, read without
    running it; empty when it cannot be read."""
    try:
        declared = read_folder(plugin_dir).declared
    except Exception:  # Catch-all: a listing never fails on a folder's source
        return {}
    info = getattr(declared, "info", None)
    return info if isinstance(info, dict) else {}


def _text(info: dict, key: str) -> str:
    value = info_value(info, key, "")
    return value if isinstance(value, str) and value is not UNREAD else ""
