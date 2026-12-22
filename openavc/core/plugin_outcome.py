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

The record holds a second fact beside the load: the dependencies an install
could not install as the plugin asks (``Unmet``), which the dependency stage
writes (core/plugin_installer.py ``_install_declared``, and its Retry) and a
load keeps. A plugin whose code loaded with something unmet is
``NEEDS_ATTENTION``: installed, Enable allowed, its lines on every list as
``needs_attention`` (``attention``) beside its run state, until a dependency
run finds nothing unmet.

The record is a dot-file in the plugin's folder, so it goes wherever the
folder goes (an uninstall, an update's swap), and a project export leaves it
behind (core/plugin_catalogs.py ``export_files``). No record means the code
loaded. The plain-text record an earlier release wrote (``.install-error``,
the reason alone) reads as a load that failed, and the next write replaces
it. Writing is best-effort: the log already has what happened.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from openavc.core.plugin_declarations import UNREAD, info_value, is_plugin_id, plugin_id_problem
from openavc.core.plugin_import import load_plugin_class, plugin_folders, purge_plugin_modules
from openavc.core.plugin_source import read_folder
from openavc.core.system_plugins import is_part_of_system
from openavc.utils.fileio import atomic_write_text
from openavc.utils.logger import get_logger

# The loader's logger: the Programmer's plugin page shows its lines.
log = get_logger("openavc.core.plugin_loader")

#: The record's file in the plugin's folder.
RECORD = ".outcome"
#: The record an earlier release wrote: the reason a load failed, as text.
_EARLIER_RECORD = ".install-error"

#: Its code did not load: the plugin is installed and cannot start.
LOAD_FAILED = "load_failed"
#: Its code loaded, and a dependency it declares is not installed as asked.
NEEDS_ATTENTION = "needs_attention"

#: What a reader is told when the record itself could not be read.
_UNREADABLE = "OpenAVC could not read how this plugin last loaded. Restart OpenAVC to load it again."


@dataclass(frozen=True)
class Unmet:
    """A dependency the plugin declares that is not installed as it asks:
    the package as the plugin names it, why in OpenAVC's words (the Log has
    the rest), and whether running the dependency stage again could change
    it."""

    package: str
    reason: str
    retry: bool = True

    @property
    def line(self) -> dict[str, Any]:
        """The line every list shows for it."""
        return {"text": f"{self.package} could not be installed ({self.reason})", "retry": self.retry}


@dataclass(frozen=True)
class Outcome:
    """How the plugin's code last loaded: its status, and why; and what its
    dependencies left unmet."""

    status: str
    reason: str
    unmet: tuple[Unmet, ...] = ()


def read(plugin_dir: Path) -> Outcome | None:
    """The folder's record, or None when its code loaded and nothing is
    unmet."""
    try:
        data = json.loads((plugin_dir / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _earlier_record(plugin_dir)
    except (OSError, ValueError):
        return Outcome(LOAD_FAILED, _UNREADABLE)
    if not isinstance(data, dict) or not isinstance(data.get("status"), str):
        return Outcome(LOAD_FAILED, _UNREADABLE)
    return Outcome(data["status"], str(data.get("reason") or ""), _unmet_in(data.get("unmet")))


def _unmet_in(entries: Any) -> tuple[Unmet, ...]:
    """The record's ``unmet`` entries; one that cannot be read is left out."""
    if not isinstance(entries, list):
        return ()
    return tuple(
        Unmet(str(entry["package"]), str(entry.get("reason") or ""), entry.get("retry") is not False)
        for entry in entries
        if isinstance(entry, dict) and entry.get("package")
    )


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
    ``error``, or, when it loaded, no record of a failed load. What the
    record says is unmet stays: it is about more than the code loading."""
    try:
        (plugin_dir / _EARLIER_RECORD).unlink(missing_ok=True)
        current = read(plugin_dir)
        _save(plugin_dir, error, current.unmet if current is not None else ())
    except OSError as e:
        log.warning(f"Could not record how plugin folder '{plugin_dir.name}' loaded: {e}")


def note_dependencies(plugin_dir: Path, unmet: Iterable[Unmet]) -> None:
    """The record once the dependency stage ran: ``unmet``, nothing when
    none is. Whether the code loaded stays as the record says."""
    current = read(plugin_dir)
    error = current.reason if current is not None and current.status == LOAD_FAILED else None
    try:
        _save(plugin_dir, error, tuple(unmet))
    except OSError as e:
        log.warning(f"Could not record what plugin folder '{plugin_dir.name}' needs: {e}")


def _save(plugin_dir: Path, error: str | None, unmet: tuple[Unmet, ...]) -> None:
    """The record for both facts, or none when the code loaded and nothing
    is unmet."""
    if error or unmet:
        _write(plugin_dir, Outcome(LOAD_FAILED if error else NEEDS_ATTENTION, error or "", unmet))
    else:
        (plugin_dir / RECORD).unlink(missing_ok=True)


def _write(plugin_dir: Path, outcome: Outcome) -> None:
    text = json.dumps({"status": outcome.status, "reason": outcome.reason, "unmet": [asdict(u) for u in outcome.unmet]})
    atomic_write_text(plugin_dir / RECORD, text)


def attention(plugin_dir: Path) -> dict[str, Any]:
    """``needs_attention``, the lines of what the folder's record says is
    unmet, for a listing or an answer; empty when nothing is."""
    return _attention(read(plugin_dir))


def attention_for(plugin_id: str, plugin_repo: Path | None) -> dict[str, Any]:
    """``attention`` for ``plugin_id``'s folder in ``plugin_repo`` (None: the
    system's)."""
    return attention(_repo(plugin_repo) / plugin_id) if is_plugin_id(plugin_id) else {}


def _attention(outcome: Outcome | None) -> dict[str, Any]:
    if outcome is None or not outcome.unmet:
        return {}
    return {"needs_attention": [unmet.line for unmet in outcome.unmet]}


def _judged(folder: Path) -> tuple[type | None, str | None]:
    """A folder's code loaded as the startup scan judges it: the plugin class
    it declares, or None and why. A class whose id is not a plugin id
    (plugin_declarations' rule, the one the installer refuses an id by) is
    not loaded: the id names the plugin's state (``plugin.<id>.``), so a
    dotted one would read and write another plugin's keys."""
    loaded = load_plugin_class(folder)
    problem = loaded.problem
    if loaded.plugin_class is not None:
        problem = plugin_id_problem(loaded.plugin_class.PLUGIN_INFO["id"])
        if problem is not None:
            purge_plugin_modules(f"plugin_{folder.name}")
    return (loaded.plugin_class if problem is None else None), problem


def load_scanned(folder: Path) -> type | None:
    """One folder the startup scan found, loaded and its outcome recorded:
    the plugin class it declares, or None (``_judged``)."""
    plugin_class, problem = _judged(folder)
    note_load(folder, problem)
    if problem is not None:
        log.warning(f"Plugin folder '{folder.name}' was not loaded: {problem}")
        return None
    return plugin_class


def loads(folder: Path) -> bool:
    """Whether a folder's code loads as the startup scan would judge it
    (``_judged``), tried and taken out again, so the scan loads it afresh and
    nothing is recorded. The plugins' dependencies must already be loadable
    (``plugin_import.make_deps_loadable``), as the scan makes them."""
    plugin_class, _problem = _judged(folder)
    purge_plugin_modules(f"plugin_{folder.name}")
    return plugin_class is not None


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
        "name": info_text(info, "name") or plugin_id,
        "version": info_text(info, "version"),
        "author": info_text(info, "author"),
        "description": info_text(info, "description"),
        "category": info_text(info, "category"),
        "status": LOAD_FAILED,
        "platforms": [],
        "capabilities": [],
        "installed": True,
        "compatible": True,
        "error": cloud_sentence(plugin_id) if for_cloud else outcome.reason,
    }
    if is_part_of_system(plugin_id):
        listing["part_of_system"] = True
    return {**listing, **_attention(outcome)}


def browse_status(plugin_dir: Path, *, registered: bool) -> dict[str, Any]:
    """How Browse's installed list reads a folder: ``loaded``, or
    ``LOAD_FAILED`` with why, and what needs attention. A plugin whose class
    is registered runs from it, so it never reads as not loaded."""
    outcome = read(plugin_dir)
    if registered or not _did_not_load(outcome):
        return {"status": "loaded", **_attention(outcome)}
    return {"status": LOAD_FAILED, "error": outcome.reason, **_attention(outcome)}


def _did_not_load(outcome: Outcome | None) -> bool:
    return outcome is not None and outcome.status == LOAD_FAILED


def source_info(plugin_dir: Path) -> dict:
    """``PLUGIN_INFO`` as the folder's source declares it, read without
    running it; empty when it cannot be read."""
    try:
        declared = read_folder(plugin_dir).declared
    except Exception:  # Catch-all: a listing never fails on a folder's source
        return {}
    info = getattr(declared, "info", None)
    return info if isinstance(info, dict) else {}


def info_text(info: dict, key: str) -> str:
    """``PLUGIN_INFO[key]`` as text, as every listing shows it: empty when it
    is absent, computed when the plugin runs, or not text."""
    value = info_value(info, key, "")
    return value if isinstance(value, str) and value is not UNREAD else ""
