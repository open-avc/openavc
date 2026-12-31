"""THE rules for which files in a driver folder are drivers, by name, and
where a definition's discovery file may be.

A definition always is. A ``.py`` is one unless its name says it belongs to
something else: a Python driver's companion (its ``<id>_discovery.py`` probe,
its ``<id>_sim.py`` simulator) or a helper (a leading underscore). A
definition's discovery file sits beside it (``companion_name``), under a name
the discovery scan runs (``companion_misnamed``). A driver of either kind may
have collections beside it (``collections_file``): data, which nothing runs.

The loader, every listing, the installer and ``drivers.check`` ask them here,
and so does the community catalog's build, so a driver the catalog publishes
is one the server installs and loads.

Purity contract: standard library only; vendored into openavc-drivers with the
driver contract.
"""

from __future__ import annotations

from pathlib import PurePath

# A YAML driver has at most one companion, the discovery file its
# ``discovery:`` block names; a Python driver's go by name, one per suffix.
DISCOVERY_COMPANION_SUFFIX = "_discovery.py"
COMPANION_SUFFIXES: tuple[str, ...] = (DISCOVERY_COMPANION_SUFFIX, "_sim.py")

# The file of collections a driver has: controls, pages, macros and scripts
# made for its device, to add to a project. Not one of the suffixes above,
# which are Python files that are run.
COLLECTIONS_SUFFIX = "_collections.json"


def collections_file(main_name: str) -> str:
    """The name of the collections file beside a driver file of either kind."""
    return f"{PurePath(main_name).stem}{COLLECTIONS_SUFFIX}"


def is_driver_file(filepath: PurePath) -> bool:
    """Whether a file with a driver file's extension is a driver: every
    definition, and every ``.py`` that is neither a companion nor a helper."""
    name = filepath.name
    if filepath.suffix != ".py":
        return True
    return not name.startswith("_") and not name.endswith(COMPANION_SUFFIXES)


def companion_name(relpath: str) -> str | None:
    """THE rule for where a definition's discovery file may be: one file
    beside the driver, written as its name or as ``./<name>``. That name, or
    None for a path anywhere else (an absolute path, another folder, ``..``).
    Only a file beside the driver travels with it and is found by the
    discovery scan, so the installer and ``missing_companion`` both ask this."""
    relative = PurePath(relpath)
    if relative.is_absolute() or relative.parent != PurePath("."):
        return None
    if relative.name in ("", ".."):
        return None
    return relative.name


def companion_elsewhere(relpath: str) -> str:
    """The sentence for a discovery file named in another folder: it goes
    beside the driver, under the file name the path ends in, if it ends in
    one."""
    base = PurePath(relpath).name
    write = "its file name alone" if base in ("", "..") else repr(base)
    return (
        f"The discovery file {relpath!r} (discovery.python.file) is in another "
        f"folder. A discovery file goes beside the driver: write {write} and put "
        "the file there."
    )


def companion_misnamed(relpath: str, driver_id: str) -> str | None:
    """The sentence for a discovery file whose name does not end in
    ``_discovery.py``, or None when it does: the discovery scan runs only
    those, so any other is never run, with nothing said. The author's doors
    refuse one (``discovery_probes.read_python_probe``); a driver already
    installed with one still loads. A path that ends in no file name is
    ``companion_elsewhere``'s to name."""
    base = PurePath(relpath).name
    if base in ("", "..") or base.endswith(DISCOVERY_COMPANION_SUFFIX):
        return None
    write = f"{driver_id or PurePath(base).stem}{DISCOVERY_COMPANION_SUFFIX}"
    return (
        f"The discovery file {relpath!r} (discovery.python.file) is never run: a "
        f"discovery file's name ends in {DISCOVERY_COMPANION_SUFFIX}. Rename the "
        f"file to {write} and write './{write}' here."
    )
