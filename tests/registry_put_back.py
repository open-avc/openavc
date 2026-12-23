"""The process-wide driver registry, put back as it was found.

A driver one test registers (or removes) stays that way for every later test in
the same process, and which tests those are changes with how a parallel run
deals out the files. ``conftest.py`` runs every test inside
``registry_put_back``, so what a test registers ends with it. What a module's or
the session's own fixture registers is there before the test starts, and stays.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from openavc.drivers import registry


@contextmanager
def registry_put_back() -> Iterator[None]:
    """Put back, in place, the drivers registered, the ones that came with a
    plugin and the ones the manufacturer reserved."""
    stores = (registry._DRIVER_REGISTRY, registry._PLUGIN_DRIVERS, registry._RESERVED_DRIVERS)
    found = [store.copy() for store in stores]
    try:
        yield
    finally:
        for store, was in zip(stores, found, strict=True):
            store.clear()
            store.update(was)
