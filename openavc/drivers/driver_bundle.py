"""A driver as one ZIP to hand to somebody: its driver file, what runs with
it, and its collections, which an import takes together
(``/drivers/upload-bundle``). They are named for the driver's id, whatever the
installed files are called; a definition's discovery file keeps the name the
definition has for it.

A system older than collections refuses a ZIP that has them, so they can be
left out.
"""

from __future__ import annotations

import io
from pathlib import Path

from openavc.drivers.driver_file_kind import collections_file
from openavc.drivers.driver_loader import DRIVER_EXTENSION, driver_companions
from openavc.utils.backup_zip import new_zip


def driver_bundle(main: Path, driver_id: str, collections: bool = True) -> bytes:
    beside = collections_file(main.name)
    files = [main, *(one for one in driver_companions(main) if collections or one.name != beside)]
    keeps_name = main.suffix == DRIVER_EXTENSION
    held = io.BytesIO()
    with new_zip(held) as bundle:
        for file in files:
            is_named_for_it = not keeps_name or file.name in (main.name, beside)
            bundle.write(file, arcname=f"{driver_id}{file.name[len(main.stem):]}" if is_named_for_it else file.name)
    return held.getvalue()
