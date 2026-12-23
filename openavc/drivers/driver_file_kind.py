"""THE rule for which files in a driver folder are drivers, by name.

A definition always is. A ``.py`` is one unless its name says it belongs to
something else: a Python driver's companion (its ``<id>_discovery.py`` probe,
its ``<id>_sim.py`` simulator) or a helper (a leading underscore).

The loader, every listing and ``drivers.check`` ask it here, and so does the
community catalog's build, so a file the catalog publishes is one the server
loads.

Purity contract: standard library only; vendored into openavc-drivers with the
driver contract.
"""

from __future__ import annotations

from pathlib import PurePath

# A YAML driver has at most one companion, the discovery file its
# ``discovery:`` block names; a Python driver's go by name, one per suffix.
DISCOVERY_COMPANION_SUFFIX = "_discovery.py"
COMPANION_SUFFIXES: tuple[str, ...] = (DISCOVERY_COMPANION_SUFFIX, "_sim.py")


def is_driver_file(filepath: PurePath) -> bool:
    """Whether a file with a driver file's extension is a driver: every
    definition, and every ``.py`` that is neither a companion nor a helper."""
    name = filepath.name
    if filepath.suffix != ".py":
        return True
    return not name.startswith("_") and not name.endswith(COMPANION_SUFFIXES)
