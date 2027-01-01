"""The check of the collections beside a driver file, before the driver is
shared: the file can be opened, each collection is for that driver's device
alone, and all it uses is in the driver.

The rules are those a collection is held to as it is put in a driver
(``core/collection/fit``), for a file that somebody wrote or changed by hand,
and for a driver that changed after its collections were made.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from openavc.core.collection.choice import Check
from openavc.core.collection.file import Collection, CollectionUnusable, open_file
from openavc.core.collection.fit import NotForDriver, misfits, refuse_other_devices
from openavc.drivers.collections_beside import file_beside


def collection_errors(main: Path, info: Mapping[str, Any], *, is_whole: bool = True) -> list[str]:
    """What is wrong with the collections beside the driver file ``main``, a
    sentence each: none for a driver with no collections. ``info`` is what the
    driver declares; one that is not whole, read from a source file that works
    some of it out, does not say what the driver has."""
    beside = file_beside(main)
    if not beside.is_file():
        return []
    try:
        opened = open_file(beside.read_bytes())
    except CollectionUnusable as error:
        return [str(error)]
    if not opened.collections and not opened.unusable:
        return ["There is no collection in it. Remove the file."]
    found = [f"{name}: {why}" for name, why in opened.unusable]
    return found + [f"{one.name}: {said}" for one in opened.collections for said in _errors_of(one, info, is_whole)]


def _errors_of(collection: Collection, info: Mapping[str, Any], is_whole: bool) -> list[str]:
    try:
        refuse_other_devices(collection, str(info.get("id") or ""))
    except NotForDriver as error:
        return [str(error), *_told(error.others)]
    return _told(misfits(collection, str(info.get("name") or "The driver"), info)) if is_whole else []


def _told(places: Iterable[Check]) -> list[str]:
    return [f"{place.name}: {place.note}" for place in places]
