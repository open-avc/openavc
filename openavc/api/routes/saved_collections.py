"""Collections: parts of a project kept on this system to use again.

``/collections`` is the ones kept here and the ones in this system's drivers,
each of those by its driver's id, a dot and its own; ``/project/collections``
is what has been added to the running project. A change to the project names the revision it
was made against in ``If-Match`` and answers the new one in ``ETag``.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Request, Response
from pydantic import ValidationError

from openavc.api._engine import _get_engine
from openavc.api.auth import refuse_code_unclaimed
from openavc.api.collection_answers import (
    Stands, choice_answer, kept_answer, listed_answer, places, preview_answer, summary, take_out_answer,
)
from openavc.api.error_messages import describe_not_running
from openavc.api.errors import StructuredApiError, api_error, change_failure_error, failed_write_answered
from openavc.api.host_policy import ProgrammerRoute
from openavc.api.models import (
    CollectionAddRequest, CollectionAnswers, CollectionChangeRequest, CollectionChecked, CollectionList, CollectionPreviewRequest,
    CollectionKeepRequest, CollectionOpenRequest, CollectionQuestions, CollectionSaveRequest, PickedParts,
)
from openavc.core.collection_add import NoPage
from openavc.core.collection_brought import changed_since
from openavc.core.collection_connect import ChoiceGone
from openavc.core.collection_controls import Controls
from openavc.core.collection_every import NothingToList
from openavc.core.collection_file import MAX_FILE, Collection, CollectionUnusable, open_one
from openavc.core.collection_fit import NotForDriver
from openavc.core.collection_place import Spot
from openavc.core.collection_room import Room
from openavc.core.collection_save import Picked
from openavc.core.collection_shelf import Broken, Kept, NameTaken, NoSuchCollection
from openavc.core.driver_collections import CannotChange, DriverShelf, in_a_driver
from openavc.core.project_collections import (
    Adding, AlreadyAdded, Keeping, LookFirst, Looked, NeedsAnswer, NotInProject, ProjectCollections, Wording,
)
from openavc.core.collection_undo import CannotUndo
from openavc.core.collection_whereabouts import lacks, uses_of
from openavc.core.project_revision import ProjectRevisionConflictError
from openavc.drivers.driver_change import announce, holding

router = APIRouter(route_class=ProgrammerRoute)

IfMatch = Annotated[str | None, Header(alias="if-match")]


@contextmanager
def answered() -> Iterator[None]:
    """What a person can put right, said as they need it."""
    try:
        with failed_write_answered("The collection could not be saved."):
            yield
    except tuple(_ANSWERS) as problem:
        raise next(say(problem) for kind, say in _ANSWERS.items() if isinstance(problem, kind)) from problem


def _asks(problem: NeedsAnswer) -> StructuredApiError:
    choices = [choice_answer(choice) for choice in problem.match.to_see]
    return StructuredApiError(409, str(problem), code="needs_answer", choices=choices)


def _looks(problem: LookFirst) -> StructuredApiError:
    said = {"left_out": problem.left_out, "offers": problem.offers, "stays": problem.stays, "news": problem.news}
    return StructuredApiError(
        409, str(problem), code="look_first", changed_since=problem.is_newer,
        **{name: [one._asdict() for one in held] for name, held in said.items()},
    )


#: What each problem is answered with.
_ANSWERS: dict[type[Exception], Callable[[Any], Exception]] = {
    NoSuchCollection: lambda gone: api_error(404, str(gone)),
    NotInProject: lambda gone: api_error(404, str(gone)),
    CannotUndo: lambda gone: api_error(404, str(gone)),
    NothingToList: lambda gone: api_error(404, str(gone)),
    NameTaken: lambda taken: StructuredApiError(409, str(taken), code="name_taken", id=taken.id),
    NotForDriver: lambda why: StructuredApiError(422, str(why), code="not_for_driver", others=places(why.others)),
    CannotChange: lambda why: StructuredApiError(409, str(why), code="cannot_change"),
    NeedsAnswer: _asks,
    LookFirst: _looks,
    ChoiceGone: lambda gone: StructuredApiError(409, str(gone), code="changed"),
    NoPage: lambda gone: api_error(422, str(gone)),
    ProjectRevisionConflictError: lambda conflict: change_failure_error(conflict),
    ValidationError: lambda error: api_error(422, "Give it a name of up to 100 characters.", error),
    CollectionUnusable: lambda error: StructuredApiError(422, str(error), code="unusable"),
}


def ours_now() -> ProjectCollections:
    engine = _get_engine()
    if not engine.project:
        raise api_error(503, "No project loaded")
    return engine.collections


async def asked(read: Callable[[], Any]) -> Any:
    """Reading and checking files, off the event loop."""
    with answered():
        return await asyncio.to_thread(read)


def _picked(parts: PickedParts) -> Picked:
    return Picked(
        parts.page, None if parts.controls is None else tuple(parts.controls),
        tuple(parts.macros), tuple(parts.scripts), tuple(parts.also),
    )


def _revision(if_match: str | None) -> str | None:
    return if_match.strip('"') if if_match is not None else None


def _applied(response: Response, outcome: Any) -> dict[str, Any]:
    response.headers["ETag"] = f'"{outcome.revision}"'
    return {"revision": outcome.revision, "not_running": describe_not_running(outcome.failed)}


# --- The ones kept here ---


@router.get("/collections")
async def list_collections() -> dict[str, Any]:
    """Every collection kept on this system, and each file here that cannot
    be used, with why. ``drivers`` has the same for each installed driver that
    has any or came with some: ``can_change`` is off for one that comes with
    OpenAVC or a plugin, and ``changed_here`` names those it came with that
    were changed or removed since, each of them ``changed_here`` itself while
    it is there."""
    ours = ours_now()
    return await asked(lambda: {**_listed(*ours.library.all()), "drivers": [_driver(shelf) for shelf in ours.drivers.all()]})


def _listed(kept: list[Kept], broken: list[Broken]) -> dict[str, Any]:
    return {
        "collections": [summary(entry) for entry in kept],
        "unusable": [{"id": entry.id, "name": entry.name, "why": entry.why} for entry in broken],
    }


def _driver(shelf: DriverShelf) -> dict[str, Any]:
    changed, listed = changed_since(shelf.main), _listed(*shelf.all())
    addresses = {f"{shelf.driver}.{id_}" for id_ in changed}
    for collection in listed["collections"]:
        collection["changed_here"] = collection["id"] in addresses
    return {
        "driver": shelf.driver, "name": shelf.name, "can_change": shelf.can_change,
        "changed_here": list(changed.values()), **listed,
    }


@asynccontextmanager
async def changing(id_: str) -> AsyncIterator[None]:
    """Change a collection by its id: one that is in a driver with no other
    change to that driver meanwhile, and told to every open Programmer."""
    driver = in_a_driver(id_)
    if not driver:
        yield
        return
    async with holding(driver):
        yield
        await announce(driver)


@router.post("/collections/preview")
async def preview_collection(body: CollectionPreviewRequest) -> dict[str, Any]:
    """What saving these parts would hold: everything they need, what else
    could come, and what stays behind. Nothing is saved."""
    ours = ours_now()
    with _refusing_nothing():
        saved = ours.preview(_picked(body.picked), body.name)
    return preview_answer(saved, ours.room(), body.picked.page)


@router.post("/collections")
async def save_collection(body: CollectionSaveRequest) -> dict[str, Any]:
    """Save parts of the project as a collection. A name that is taken is
    answered 409 ``name_taken`` unless ``clash`` says what to do."""
    wording = Wording(body.devices, {device: tuple(types) for device, types in body.fixed.items()})
    with _refusing_nothing(), answered():
        about = Collection(name=body.name.strip(), description=body.description.strip())
        return summary(ours_now().keep(_picked(body.picked), about, wording, body.clash))


@contextmanager
def _refusing_nothing() -> Iterator[None]:
    """Saving refuses only when nothing picked can be in a collection."""
    try:
        yield
    except (StructuredApiError, CollectionUnusable):
        raise
    except ValueError as error:
        raise StructuredApiError(422, str(error), code="nothing_to_save") from error


@router.post("/collections/file")
async def open_collection_file(request: Request, clash: Literal["", "replace", "keep_both"] = "") -> dict[str, Any]:
    """Keep a downloaded collection on this system. The body is the file."""
    raw = await _body(request)
    library = ours_now().library

    def keep() -> Kept:
        return library.keep(open_one(raw), clash, unread=True)

    return summary(await asked(keep))


async def _body(request: Request) -> bytes:
    held = bytearray()
    async for chunk in request.stream():
        held += chunk
        if len(held) > MAX_FILE:
            raise api_error(413, "This file is over the 4 MB a collection can be.")
    return bytes(held)


@router.get("/collections/{collection_id}")
async def get_collection(collection_id: str) -> dict[str, Any]:
    """One collection with everything in it, to draw it and to read its scripts."""
    return kept_answer(await asked(lambda: ours_now().shelf(collection_id).get(collection_id)))


@router.get("/collections/{collection_id}/file")
async def download_collection(collection_id: str) -> Response:
    ours = ours_now()
    kept = await asked(lambda: ours.shelf(collection_id).get(collection_id))
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", kept.collection.name).strip() or "collection"
    return Response(
        await asked(lambda: ours.shelf(collection_id).file(collection_id)), media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}.json"', "Cache-Control": "no-store"},
    )


@router.patch("/collections/{collection_id}")
async def change_collection(collection_id: str, body: CollectionChangeRequest) -> dict[str, Any]:
    """Rename or describe one."""
    name = body.name.strip() if body.name is not None else None
    async with changing(collection_id):
        return summary(await asked(lambda: ours_now().shelf(collection_id).describe(collection_id, name, body.description)))


@router.delete("/collections/{collection_id}")
async def delete_collection(collection_id: str) -> dict[str, str]:
    """Remove one from this system, or from the driver it is in. What it added
    to any project stays."""
    async with changing(collection_id):
        await asked(lambda: ours_now().shelf(collection_id).remove(collection_id))
    return {"status": "deleted"}


# --- Adding one ---


@router.post("/collections/{collection_id}/questions")
async def collection_questions(collection_id: str, body: CollectionAnswers) -> dict[str, Any]:
    """What each thing this collection uses would connect to here. ``asked``
    are the ones only a person can say."""
    ours = ours_now()
    kept = await asked(lambda: ours.shelf(collection_id).get(collection_id))
    chosen = ours.questions(kept.collection, body.first, body.answers)
    return {"choices": [choice_answer(choice) for choice in chosen.to_see]}


@router.post("/collections/{collection_id}/add")
async def add_collection(
    collection_id: str, body: CollectionAddRequest, response: Response, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Add a collection to the project, all of it or none.

    403 for one with a script while no Programmer password is set, as for any
    other new code; 409 ``needs_answer`` when something only a person can say has no answer,
    with every one of the ``choices``, ``ask`` on those; 409 ``changed`` when the collection is no longer
    the ``version`` asked for; 409 ``conflict`` when the project has changed
    since the revision in ``If-Match``."""
    ours = ours_now()
    if any(record.id == body.id for record in _get_engine().project.added_collections):
        return _added(ours, body.id, response)
    kept = await asked(lambda: ours.shelf(collection_id).get(collection_id))
    _check_can_add(kept, body.version)
    adding = Adding(body.id, Spot(body.page, body.x, body.y, body.container, body.layout), body.first, body.answers)
    with answered(), suppress(AlreadyAdded):
        await ours.add(kept.collection, adding, _revision(if_match))
    answer = _added(ours, body.id, response)
    if kept.unread:
        await asked(lambda: ours.shelf(collection_id).read(collection_id))
    return answer


def _check_can_add(kept: Kept, version: str, doing: str = "Adding") -> None:
    if version and version != kept.version:
        raise StructuredApiError(409, "This collection has been changed since. Try again.", code="changed")
    if kept.collection.scripts:
        refuse_code_unclaimed(f"{doing} a collection that has a script")


def _added(ours: ProjectCollections, add_id: str, response: Response) -> dict[str, Any]:
    """What an add did, the same however often it is asked while the project
    is as it left it, with what everything was connected to, which makes the
    very same add again. ``no_room`` is the ways round in which the page had no
    place left for its controls: with ``is_apart`` they are on a page of their
    own, and without, where they were dropped. Once the project has changed,
    ``revision`` is empty and ``connected`` is null."""
    answer, did = _stands(ours, add_id).answer(), ours.answered("add", add_id)
    if did is not None:
        added, outcome = did
        return {**answer, "connected": added.connected, "is_apart": added.is_apart, "no_room": added.no_room, **_applied(response, outcome)}
    response.headers["ETag"] = f'"{_get_engine()._project_revision}"'
    return {**answer, "connected": None, "is_apart": False, "no_room": [], "revision": "", "not_running": []}


def _stands(ours: ProjectCollections, add_id: str, room: Room | None = None) -> Stands:
    room = room or ours.room()
    record = ours.record(add_id)
    return Stands(record, ours.waiting(add_id, room), ours.left(add_id, room), Controls(room, record))


# --- Changing one ---


@router.post("/collections/{collection_id}/open")
async def open_collection(
    collection_id: str, body: CollectionOpenRequest, response: Response, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Put a collection in the project to change it, on a page of its own.
    ``id`` is what keeping it or dropping its changes is asked with, and
    ``page`` the page it is on; for one that is open already, where it is.
    Nothing in it starts by itself meanwhile."""
    ours = ours_now()
    applied: dict[str, Any] = {"revision": "", "not_running": []}
    if ours.being_changed(collection_id) is None:
        kept = await asked(lambda: ours.shelf(collection_id).get(collection_id))
        _check_can_add(kept, body.version, "Editing")
        with answered(), suppress(AlreadyAdded):
            applied = _applied(response, await ours.open(kept.collection, body.id, _revision(if_match)))
        if kept.unread:
            await asked(lambda: ours.shelf(collection_id).read(collection_id))
    if not applied["revision"]:
        response.headers["ETag"] = f'"{_get_engine()._project_revision}"'
    record = ours.being_changed(collection_id)
    if record is None or record.editing is None:
        raise api_error(409, "This collection was just closed again.")
    return {"id": record.id, "name": record.name, "page": record.editing.page, **applied}


@router.post("/project/collections/{add_id}/keep")
async def keep_changed(
    add_id: str, body: CollectionKeepRequest, response: Response, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Keep a collection that is open as it is in the project now, with what
    was made for it meanwhile, and take it out of the project. 409
    ``look_first``, with nothing done, when a person has to know something
    before: what is another way than it was (``news``), what it cannot hold (``left_out``), what could be saved with it
    (``offers``) or what stays in the project, being used there (``stays``),
    unless it was ``seen``, and that the collection was changed since it was
    opened (``changed_since``), which ``clash`` answers. To drop the
    changes, take it out with ``changed``. 422 ``not_for_driver`` for one that
    is in a driver and uses another device now, with what does (``others``):
    ``as_mine`` keeps it as one of your own."""
    ours, keeping = ours_now(), Keeping(frozenset(body.seen), tuple(body.also), body.clash, body.as_mine)
    with _refusing_nothing(), answered():
        async with changing(ours.opened_from(add_id)):
            (kept, done), outcome = await ours.keep_changed(add_id, keeping, _revision(if_match))
    return {"collection": summary(kept), **take_out_answer(done), **_applied(response, outcome)}


# --- What has been added to the project ---


@router.get("/project/collections")
async def list_added() -> dict[str, Any]:
    """What has been added to this project, each with what is still not
    connected and what is left to do on the devices it is on. ``can_connect``
    says that some of it can be chosen with ``connect``. ``collection`` is the
    one it was added from, and ``driver`` the name of the driver that is in,
    empty for one of your own or a driver that is gone. One that is open to
    be changed is not among them: ``open`` has those, each with its parts,
    with what was made for it since, and the devices it ``lacks`` here."""
    ours = ours_now()
    room = ours.room()
    added = [record for record in room.project.added_collections if record.editing is None]
    return {
        "added": [listed_answer(room, _stands(ours, record.id, room), ours.driver_named(record.collection)) for record in added],
        "open": [
            {
                "id": record.id, "uses": uses_of(room, record), "lacks": lacks(record),
                "parts": {kind: list(ids) for kind, ids in record.parts.items()},
            }
            for record in ours.open_now(room)
        ],
    }


@router.post("/project/collections/{add_id}/questions")
async def added_questions(add_id: str, body: CollectionQuestions) -> dict[str, Any]:
    """What there is to choose in connecting it, once ``answers`` were given:
    naming a device brings up what is used on it. ``ask`` is on what is not
    connected. With a ``control``, only what that control does and shows, by
    way of a macro or a script too. Nothing is changed."""
    with answered():
        return {"choices": [choice_answer(choice) for choice in ours_now().left_to_connect(add_id, body.answers, body.control)]}


@router.post("/project/collections/{add_id}/connect")
async def connect_added(
    add_id: str, body: CollectionAnswers, response: Response, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Connect what ``answers`` names, in what this add brought and nowhere
    else. ``connected`` is what everything was connected to, and ``undo``
    what undoing it is asked with."""
    ours = ours_now()
    with answered():
        done, outcome = await ours.connect(add_id, body.answers, _revision(if_match))
        return {**_stands(ours, add_id).answer(), "connected": done.answers, "undo": done.undo, **_applied(response, outcome)}


@router.post("/project/collections/undo/{change}")
async def undo_change(change: str, response: Response, if_match: IfMatch = None) -> dict[str, Any]:
    """Undo connecting one or taking one out, by the ``undo`` that was answered
    with: what it changed is what it was, and the rest of the project stays.
    404 when it is no longer known, or something else is in its place."""
    with answered():
        return _applied(response, await ours_now().undo(change, _revision(if_match)))


@router.post("/project/collections/{add_id}/list")
async def list_in_added(add_id: str, body: CollectionList, response: Response, if_match: IfMatch = None) -> dict[str, Any]:
    """List everything its device has in a matrix of this add that lists
    examples (``list`` in its ``to_check``). ``undo`` is what undoing it is
    asked with. 404 when there is nothing more to list."""
    ours = ours_now()
    with answered():
        undo, outcome = await ours.list_all(add_id, body.control, _revision(if_match))
        return {**_stands(ours, add_id).answer(), "undo": undo, **_applied(response, outcome)}


@router.post("/project/collections/{add_id}/checked")
async def checked_added(add_id: str, body: CollectionChecked, response: Response, if_match: IfMatch = None) -> dict[str, Any]:
    """Take one thing to look at (``to_check``) off the list, for each of
    ``names``, or put it back with ``done`` false."""
    with answered():
        return _applied(response, await ours_now().checked(add_id, Looked(body.note, body.names, body.done), _revision(if_match)))


@router.get("/project/collections/{add_id}/take-out")
async def plan_take_out(add_id: str, changed: bool = False) -> dict[str, Any]:
    """What taking this add out would remove, and what would stay, with why.
    ``changed`` in the answer is how many of its parts somebody has changed
    since; asked for, those go too."""
    with answered():
        return take_out_answer(ours_now().plan_out(add_id, changed))


@router.post("/project/collections/{add_id}/take-out")
async def take_out_added(
    add_id: str, response: Response, changed: bool = False, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Take out what this add brought that nothing else uses, and that nobody
    has changed since unless ``changed`` asks for that too."""
    with answered():
        done, outcome = await ours_now().take_out(add_id, changed, _revision(if_match))
    return {**take_out_answer(done), **_applied(response, outcome)}
