"""A Python driver file as a module in this process: importing it, which class
in it is the driver, reloading it while the server runs, and what the author
is told when that fails.

A ``.py`` driver is imported as ``openavc_driver_<file stem>`` (``module_name``),
and that entry in ``sys.modules`` is what "this file is loaded" means to the
rest of the platform: a failed import leaves none, an import that finds no
driver class leaves one (the Code view then lists the file as imported but not
registered), and a reload whose final import fails puts the previous module
back. Removing a driver's file removes its entry (``forget_module``).

``read_python_driver_file`` is the one verdict on whether a Python driver file
loads and, when it does not, why (``PythonRead``: the class, or a sentence that
names no folder): a failed import (its exception and line, a syntax error as the
Code view words one, or the retired-name sentence) or no driver class.
``trial_driver_import`` gives the same verdict for a staged copy, imported under
a throwaway name. The start-up pass keeps a library file's verdict in
``refused_files``; an import door answers the staged copy's.

A driver file is run once for as long as it stays the same: what its import
came to is kept beside its module (``kept_import``), and the library pass a
project's load makes over every driver installed asks that before importing a
file again. A file that did not load is tried again each time, since what it
was missing may be there now.

``driver_class_in`` is the one rule for which class is the driver: the first,
by name, defined in that module, whose ``DRIVER_INFO`` is a mapping with an id
(any other ``DRIVER_INFO`` makes it no driver, so the scan never raises), and
which defines every method a driver needs. One that leaves out
``send_command`` is a class no device can be built from, so it is refused
here, by name (``_unfinished_reason``), rather than at each device. Only
importing a file can tell: ``drivers.check`` and catalog CI read the source
(``python_driver_class``) and say nothing of it. The reload's
trial import, its final import and its reading of the previous module's id
all ask it, so a file that passes the trial is one the final import accepts.

The name is also what the IDE files a driver's own log lines under (a driver
that logs through ``getLogger(__name__)``): the Code view's console matches
the ``openavc_driver_`` prefix (``ScriptConsole.tsx``) and builds one driver's
filter from the file name its listing row carries (``driverLogSource.ts``), so
a change to the name changes those two places in ``web/programmer`` too.

Logs as ``openavc.drivers.driver_loader``, where these lines have always
appeared. ``driver_loader`` re-exports ``load_python_driver_file``,
``read_python_driver_file``, ``reload_python_driver`` and
``python_source_syntax_error``, the import path the routes, the project
library and the tests use.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import inspect
import re
import sys
import traceback
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from openavc.drivers import refused_files
from openavc.drivers.python_info import check_python_driver_info
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.utils.log_buffer import PYTHON_DRIVER_PREFIX
from openavc.utils.logger import get_logger

log = get_logger("openavc.drivers.driver_loader")

_TRIAL_PREFIX = "_openavc_driver_validate_"

# The import roots a driver written before the platform moved under
# ``openavc`` still names. A driver that survived an upgrade untouched in
# driver_repo/ fails on these, and the author is told how to replace it.
_RETIRED_ROOTS = ("server", "simulator")


def module_name(filepath: Path) -> str:
    """The name a driver file is imported under."""
    return f"{PYTHON_DRIVER_PREFIX}{filepath.stem}"


def forget_class_module(driver_class: type | None) -> None:
    """Drop the module a Python driver class was imported from, once the
    class serves nothing. A class built from a definition has none."""
    name = getattr(driver_class, "__module__", "")
    if name.startswith(PYTHON_DRIVER_PREFIX):
        sys.modules.pop(name, None)


def imported_from(driver_class: type, filepath: Path) -> bool:
    """Whether ``driver_class`` was imported from the driver file ``filepath``."""
    return driver_class.__module__ == module_name(filepath)


def is_imported(filepath: Path) -> bool:
    """Whether a driver file's module is in ``sys.modules``."""
    return module_name(filepath) in sys.modules


def forget_module(filepath: Path) -> None:
    """Drop a driver file's module, once the file is gone."""
    sys.modules.pop(module_name(filepath), None)


def driver_class_in(module: Any, name: str) -> type | None:
    """The driver class a module imported as ``name`` defines, or None
    (``_unfinished_reason`` says why, for one that leaves out a method).

    With two driver classes in one file the alphabetically first names the
    driver. When that one leaves out a method (a base the file's driver is
    built on), the driver is the first with the same id that does not; a class
    with another id is never taken for it, since the id read from the source
    is the first class's.
    """
    classes = _driver_classes(module, name)
    same_id = (c for c in classes if c.DRIVER_INFO["id"] == classes[0].DRIVER_INFO["id"])
    return next((c for c in same_id if not inspect.isabstract(c)), None)


def _driver_classes(module: Any, name: str) -> list[type]:
    """Every driver class a module imported as ``name`` defines, by name
    (the order ``inspect.getmembers`` lists them in)."""
    from openavc.drivers.base import BaseDriver

    return [
        obj for _attr, obj in inspect.getmembers(module, inspect.isclass)
        if _is_driver_class(obj, name, BaseDriver)
    ]


def _unfinished_reason(module: Any, name: str) -> str | None:
    """Why the driver class a module defines cannot be used: the methods it
    leaves out. None when the module defines no driver class at all."""
    classes = _driver_classes(module, name)
    if not classes:
        return None
    missing = sorted(classes[0].__abstractmethods__)
    methods = " and ".join(filter(None, (", ".join(missing[:-1]), missing[-1])))
    return (
        f"Its driver class {classes[0].__name__} leaves out {methods}. No device can use "
        f"the driver until the class defines {'it' if len(missing) == 1 else 'them'}."
    )


def _is_driver_class(obj: type, name: str, base: type) -> bool:
    """A subclass of ``base`` (not ``base`` itself), defined in module
    ``name``, whose ``DRIVER_INFO`` is a mapping with an id. Asked in that order."""
    if not issubclass(obj, base) or obj is base:
        return False
    if obj.__module__ != name:
        return False
    info = getattr(obj, "DRIVER_INFO", None)
    return isinstance(info, Mapping) and bool(info.get("id"))


def _import(filepath: Path, name: str) -> ModuleType | None:
    """Execute a driver file as module ``name``; None when it cannot be one.

    The module is in ``sys.modules`` before its code runs, so imports inside
    the driver resolve; the caller removes it when the code raises.
    """
    spec = importlib.util.spec_from_file_location(name, filepath)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _imports_a_retired_name(exc: Exception) -> bool:
    if not isinstance(exc, ModuleNotFoundError):
        return False
    return (exc.name or "").split(".")[0] in _RETIRED_ROOTS


def _retired_name_sentence(exc: ModuleNotFoundError) -> str:
    return (
        f"It was written for an older OpenAVC and imports '{exc.name}', which "
        "no longer exists. Update it from Browse Drivers (or install it again) "
        "to get the current version."
    )


def _log_import_failure(filepath: Path, exc: Exception) -> None:
    """Say why a driver did not import. Called inside the ``except`` block,
    so ``log.exception`` carries the traceback, which names a missing
    third-party package; a driver that imports a retired platform name is told
    the fix instead, since its traceback names none."""
    if _imports_a_retired_name(exc):
        log.error(
            f"Driver {filepath.name} was written for an older OpenAVC and "
            f"imports '{exc.name}', which no longer exists. Update it from "
            f"Browse Drivers (or re-install it) to get the current version."
        )
    else:
        log.exception(f"Failed to load Python driver from {filepath}")


# Why a file that imported is not a driver.
NO_DRIVER_CLASS = (
    "It defines no driver class: no BaseDriver subclass with a DRIVER_INFO "
    "that has an id."
)


@dataclass(frozen=True)
class PythonRead:
    """What importing a Python driver file came to: its driver class, or
    None with why, in a sentence that names no folder (at an import the file
    is in a staging folder); and with a class, what the author's doors would
    refuse in it (``notices``), which loading it only reports."""

    driver_class: type | None
    reason: str | None = None
    notices: tuple[str, ...] = ()


def _import_failure_reason(filepath: Path, exc: Exception) -> str:
    """Why a driver file did not import: the retired-name sentence, a syntax
    error as the Code view words one, else the exception and the file's line
    nearest it."""
    if _imports_a_retired_name(exc):
        return _retired_name_sentence(exc)  # type: ignore[arg-type]
    if isinstance(exc, SyntaxError):
        name = Path(exc.filename).name if exc.filename else filepath.name
        return syntax_error_report(exc, name)["error"]
    line = _error_line(exc, filepath)
    where = f" (line {line})" if line is not None else ""
    return f"{type(exc).__name__}: {exc}{where}"


def load_python_driver_file(filepath: Path) -> type | None:
    """Import a ``.py`` driver file and return its driver class, or None
    (``read_python_driver_file`` has the reason).

    A module that fails to import is removed from ``sys.modules``: left
    behind, it would read as loaded in the Code view and confuse a later
    reload. One that imports but defines no driver class stays.
    """
    return read_python_driver_file(filepath).driver_class


def read_python_driver_file(filepath: Path) -> PythonRead:
    """Import a ``.py`` driver file under its module name: THE verdict on
    whether a Python driver file loads and, when it does not, why."""
    source = _source_of(filepath)  # before the import: a write between the two reads as a change
    read = _import_driver(filepath, module_name(filepath))
    if read.driver_class is not None:
        if source is not None:
            _imports[sys.modules[module_name(filepath)]] = _Import(source, read)
        driver_id = read.driver_class.DRIVER_INFO.get("id", read.driver_class.__name__)
        for message in read.notices:
            log.warning(f"Python driver '{driver_id}': {message}")
    return read


@dataclass(frozen=True)
class _Import:
    """What a driver module was imported from (``_source_of``), and what came
    of it."""

    source: tuple[Path, bytes]
    read: PythonRead


# Each driver module's, for as long as the module is loaded: a reload, a
# removal or a module put back takes its own record with it.
_imports: weakref.WeakKeyDictionary[ModuleType, _Import] = weakref.WeakKeyDictionary()


def _source_of(filepath: Path) -> tuple[Path, bytes] | None:
    """A driver file as it is now: its path and the SHA-256 of its bytes; None
    when it cannot be read."""
    try:
        return filepath, hashlib.sha256(filepath.read_bytes()).digest()
    except OSError:
        return None


def kept_import(filepath: Path) -> PythonRead | None:
    """What importing ``filepath`` came to, when its module is still the one
    loaded and the file still holds the bytes it was imported from; None when
    it has to be imported (not loaded, changed since, or it never loaded)."""
    module = sys.modules.get(module_name(filepath))
    made = _imports.get(module) if module is not None else None
    if made is not None and made.source == _source_of(filepath):
        return made.read
    return None


def _import_driver(filepath: Path, name: str) -> PythonRead:
    """Import a driver file as module ``name`` and return its driver class,
    or None with the reason (also logged: a failed import with its traceback,
    or the retired-name sentence), its module removed when the import failed."""
    try:
        module = _import(filepath, name)
    except Exception as exc:  # Catch-all: exec_module runs arbitrary driver code
        _log_import_failure(filepath, exc)
        sys.modules.pop(name, None)
        return PythonRead(None, _import_failure_reason(filepath, exc))
    if module is None:
        log.warning(f"Could not create module spec for {filepath}")
        return PythonRead(None, "Python could not import the file as a module.")

    driver_class = driver_class_in(module, name)
    if driver_class is None:
        unfinished = _unfinished_reason(module, name)
        if unfinished is not None:
            log.warning(f"Driver {filepath.name} was not loaded. {unfinished}")
            return PythonRead(None, unfinished)
        log.warning(f"No BaseDriver subclass with DRIVER_INFO found in {filepath}")
        return PythonRead(None, NO_DRIVER_CLASS)
    return PythonRead(driver_class, notices=load_notices(driver_class))


def load_notices(driver_class: type) -> tuple[str, ...]:
    """What the author's doors refuse in a Python driver that loads anyway:
    ``check_python_driver_info``'s whole verdict on the class's DRIVER_INFO,
    with the two facts only the loaded class knows.

    A notice, never a refusal: a driver written for a newer platform must not
    vanish at load and take its devices offline. ``drivers.check``, catalog CI
    and the Code view's save reach the same rules from the source text and
    refuse; a load logs each and keeps it for the driver's Installed entry
    (``refused_files.record_notices``).
    """
    from openavc.drivers.base import BaseDriver

    verdict = check_python_driver_info(
        getattr(driver_class, "DRIVER_INFO", {}) or {},
        overrides_run_setup_action=(
            driver_class.run_setup_action is not BaseDriver.run_setup_action
        ),
        overrides_set_device_setting=(
            driver_class.set_device_setting is not BaseDriver.set_device_setting
        ),
    )
    return tuple(verdict.errors) + tuple(verdict.notices)


def syntax_error_report(exc: SyntaxError, filename: str) -> dict[str, Any]:
    """Render a SyntaxError the way the Code view already knows how to show it.

    ``{"error": "SyntaxError: <msg> (<file>, line N)", "line": N}`` — the line
    is a separate field because the editor turns it into a clickable marker on
    the offending line, so a formatter that folds it into the prose would break
    the link. Shared by :func:`reload_python_driver` (which gets its
    SyntaxError from importing the file) and the save door (which gets one from
    parsing source that is not on disk yet), so a driver that will not parse is
    described in exactly the same words wherever the author meets it.
    """
    return {
        "error": f"SyntaxError: {exc.msg} ({filename}, line {exc.lineno})",
        "line": exc.lineno,
    }


def python_source_syntax_error(source: str, filename: str) -> dict[str, Any] | None:
    """Report why ``source`` will not parse, or None when it parses.

    Deliberately a *parse*, not an import: the caller is a save door deciding
    whether bytes may be written, and importing would both run the module's
    top-level code and fail on a dependency the driver legitimately imports.
    A file that parses but cannot import is work in progress; a file that does
    not parse cannot load on any future startup.
    """
    try:
        ast.parse(source, filename=filename)
    except SyntaxError as e:
        return syntax_error_report(e, filename)
    return None


def _error_line(exc: BaseException, filepath: Path) -> int | None:
    """The line of the driver file nearest the error: the last traceback
    frame in that file, or None when no frame is in it."""
    line = None
    for frame_text in traceback.format_exception(type(exc), exc, exc.__traceback__):
        match = re.search(r"line (\d+)", frame_text)
        if match and str(filepath) in frame_text:
            line = int(match.group(1))
    return line


def _trial_import(filepath: Path) -> type | dict[str, Any]:
    """Import the file under a throwaway name and return its driver class, or
    the error result the reload returns. Nothing it imports stays loaded."""
    name = f"{_TRIAL_PREFIX}{filepath.stem}"
    try:
        module = _import(filepath, name)
        if module is None:
            return {"status": "error", "error": f"Could not create module spec for {filepath}"}
        driver_class = driver_class_in(module, name)
        unfinished = _unfinished_reason(module, name) if driver_class is None else None
    except SyntaxError as e:
        return {"status": "error", **syntax_error_report(e, filepath.name), "old_driver_preserved": True}
    except Exception as e:
        return {
            "status": "error",
            "error": f"{type(e).__name__}: {e}",
            "line": _error_line(e, filepath),
            "old_driver_preserved": True,
        }
    finally:
        sys.modules.pop(name, None)
    if driver_class is None:
        return {
            "status": "error",
            "error": unfinished or "No BaseDriver subclass with DRIVER_INFO found",
            "old_driver_preserved": True,
        }
    return driver_class


def trial_driver_import(filepath: Path) -> PythonRead:
    """The driver class a file defines, imported under a throwaway name that
    is removed afterwards, so nothing it imports stays loaded and the module
    a running driver came from is left as it was; None with the reason when
    it defines none or does not import, logged as ``read_python_driver_file``
    logs it."""
    name = f"{_TRIAL_PREFIX}{filepath.stem}"
    try:
        return _import_driver(filepath, name)
    finally:
        sys.modules.pop(name, None)


def _restore_module(name: str, old_module: Any) -> None:
    """A reload that will not take: the module the previous class came from
    resident again (none, when there was none)."""
    if old_module is not None:
        sys.modules[name] = old_module
    else:
        sys.modules.pop(name, None)


def _claim_ids(claim: Callable[[str], None], *driver_ids: str | None) -> None:
    """``claim`` asked of each id a reload registers or drops."""
    for driver_id in driver_ids:
        if driver_id:
            claim(driver_id)


def reload_python_driver(
    filepath: Path, claim: Callable[[str], None] | None = None
) -> dict[str, Any]:
    """Hot-reload a Python driver from disk.

    The new code is imported under a throwaway name first; if that fails, the
    running driver is untouched and the result says why. Then ``claim`` is
    asked of the id the file declares and of the id it replaces, and raises to
    refuse with nothing touched (a door's ``driver_change.claim``). Then the
    file is imported for real, the new class is registered, and the previous
    id is dropped when the id changed; a class the registry refuses leaves the
    previous driver registered and its module resident.

    Returns ``{status, driver_id, old_driver_id, notices}`` (``notices``,
    what the author's doors refuse in a driver that loads anyway, kept for
    its Installed entry too), or ``{status: "error", error, ...}``.
    Reconnecting the devices that use it is the caller's job.
    """
    trial = _trial_import(filepath)
    if isinstance(trial, dict):
        return trial
    new_driver_id = trial.DRIVER_INFO["id"]

    # The previous id is read before its module is dropped.
    name = module_name(filepath)
    old_module = sys.modules.get(name)
    old_class = driver_class_in(old_module, name) if old_module is not None else None
    old_driver_id = old_class.DRIVER_INFO["id"] if old_class is not None else None
    if claim is not None:
        _claim_ids(claim, new_driver_id, old_driver_id)
    sys.modules.pop(name, None)

    final = read_python_driver_file(filepath)
    final_class = final.driver_class
    if final_class is None:
        # The previous class is still registered and serving devices: put its
        # module back so sys.modules and the registry agree.
        _restore_module(name, old_module)
        return {
            "status": "error",
            "error": (
                "Failed to reload driver after validation passed; the "
                "previously loaded driver is still active"
            ),
            "old_driver_preserved": True,
        }

    # Registered before the previous id is dropped: a class the registry
    # refuses (an id worked out when the file runs, so reading the file
    # passed) leaves the previous driver registered and its module resident.
    try:
        register_driver(final_class)
    except BaseException:
        _restore_module(name, old_module)
        raise
    if old_driver_id and old_driver_id != new_driver_id:
        unregister_driver(old_driver_id)
    refused_files.clear(filepath)
    refused_files.record_notices(filepath, new_driver_id, final.notices)
    log.info(f"Hot-reloaded Python driver: {new_driver_id} from {filepath.name}")
    return {
        "status": "reloaded",
        "driver_id": new_driver_id,
        "old_driver_id": old_driver_id,
        "notices": list(final.notices),
    }
