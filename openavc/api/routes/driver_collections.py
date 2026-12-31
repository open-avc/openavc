"""The collections in a driver: putting one in it, taking one out as your own,
and what the driver library or the driver came with.

One that is in a driver is listed, added, edited and removed where any is
(``routes/saved_collections``)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from openavc.api.collection_answers import summary
from openavc.api.driver_catalog import CatalogFiles, catalog_check, require_catalog_url
from openavc.api.host_policy import ProgrammerRoute
from openavc.api.models import CollectionCopyRequest
from openavc.api.routes.drivers import requested_update_url
from openavc.api.routes.python_drivers import bundle_answer
from openavc.api.routes.saved_collections import answered, asked, changing, ours_now
from openavc.core.collection_brought import Arrived, as_it_came, put_back, put_one_back
from openavc.core.collection_shelf import Kept
from openavc.drivers.driver_change import announce, holding

router = APIRouter(route_class=ProgrammerRoute)


@router.post("/collections/{collection_id}/copy")
async def copy_collection(collection_id: str, body: CollectionCopyRequest) -> dict[str, Any]:
    """Put a copy of a collection in an installed driver, or one that is in a
    driver among your own. 422 ``not_for_driver`` when it does something the
    driver does not, with each of those (``others``); 409 ``name_taken`` as
    for any that is saved. The driver's devices go on as they are."""
    ours, into = ours_now(), f"{body.driver}." if body.driver else ""

    def copy() -> Kept:
        kept = ours.shelf(collection_id).get(collection_id)
        return ours.shelf(into).keep(kept.collection, body.clash, unread=kept.unread)

    async with changing(into):
        return summary(await asked(copy))


@router.get("/drivers/{driver_id}/bundle")
async def export_driver_bundle(driver_id: str, collections: bool = True) -> Response:
    """Export an installed driver of either kind as a .zip: the driver, the
    files that run with it and its collections. ``collections`` off leaves
    those out, for a system older than they are."""
    main = (await asked(lambda: ours_now().drivers.of(driver_id))).main
    return bundle_answer(main, driver_id, collections)


@router.post("/drivers/installed/{driver_id}/collections")
async def get_driver_collections(driver_id: str, request: Request) -> dict[str, Any]:
    """Get the collections the catalog has now for an installed driver, and
    nothing else: the driver and its devices go on as they are. ``file_url``
    is the driver file's address in the catalog. What was changed here stays,
    and is named in the answer (``stayed``)."""
    async with holding(driver_id):
        installed = await _installed(driver_id)
        file_url = await requested_update_url(request)
        require_catalog_url(file_url, what="Driver URL")
        files = CatalogFiles(driver_id, file_url, installed.parent, await catalog_check(driver_id))
        came = await files.collections()
        if came.problem:
            raise HTTPException(status_code=502, detail="The driver's collections could not be downloaded. Try again.")
        return await _told(driver_id, await came.bring(installed))


@router.post("/drivers/installed/{driver_id}/collections/as-they-came")
async def put_back_driver_collections(driver_id: str, collection: str = "") -> dict[str, Any]:
    """Take each collection as it last came in with the driver, over what was
    changed or removed here since. One that was added here stays.
    ``collection`` is the address of one, to leave the others as they are."""
    async with holding(driver_id):
        installed = await _installed(driver_id)
        if as_it_came(installed) is None:
            raise HTTPException(status_code=404, detail="This driver came with no collections.")
        if not collection:
            return await _told(driver_id, await asyncio.to_thread(put_back, installed))
        try:
            arrived = await asked(lambda: put_one_back(installed, collection.removeprefix(f"{driver_id}.")))
        except KeyError:
            raise HTTPException(status_code=404, detail="This driver did not come with that collection.") from None
        return await _told(driver_id, arrived)


async def _installed(driver_id: str) -> Path:
    """The file of a driver whose collections are this system's to change."""
    shelf = await asked(lambda: ours_now().drivers.of(driver_id))
    with answered():
        shelf.refuse_change()
    return shelf.main


async def _told(driver_id: str, arrived: Arrived) -> dict[str, Any]:
    await announce(driver_id)
    return arrived.answer()
