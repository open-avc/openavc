"""Collections: parts of a project kept on this system to use again.

``/collections`` is the ones kept here; ``/project/collections`` is what has
been added to the running project. A change to the project names the revision it
was made against in ``If-Match`` and answers the new one in ``ETag``.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Request, Response
from pydantic import ValidationError

from openavc.api._engine import _get_engine
from openavc.api.auth import refuse_code_unclaimed
from openavc.api.collection_answers import (
    Stands, choice_answer, kept_answer, listed_answer, preview_answer, summary, take_out_answer,
)
from openavc.api.error_messages import describe_not_running
from openavc.api.errors import StructuredApiError, api_error, change_failure_error, failed_write_answered
from openavc.api.host_policy import ProgrammerRoute
from openavc.api.models import (
    CollectionAddRequest, CollectionAnswers, CollectionChangeRequest, CollectionChecked, CollectionPreviewRequest,
    CollectionKeepRequest, CollectionOpenRequest, CollectionQuestions, CollectionSaveRequest, PickedParts,
)
from openavc.core.collection_add import NoPage
from openavc.core.collection_connect import ChoiceGone
from openavc.core.collection_controls import Controls
from openavc.core.collection_file import MAX_FILE, Collection, CollectionUnusable, open_one
from openavc.core.collection_library import Kept, NameTaken, NoSuchCollection
from openavc.core.collection_place import Spot
from openavc.core.collection_room import Room
from openavc.core.collection_save import Picked
from openavc.core.project_collections import (
    Adding, AlreadyAdded, Keeping, LookFirst, Looked, NeedsAnswer, NotInProject, ProjectCollections, Wording,
)
from openavc.core.collection_undo import CannotUndo
from openavc.core.collection_whereabouts import lacks, uses_of
from openavc.core.project_revision import ProjectRevisionConflictError

router = APIRouter(route_class=ProgrammerRoute)

IfMatch = Annotated[str | None, Header(alias="if-match")]


@contextmanager
def _answered() -> Iterator[None]:
    """What a person can put right, said as they need it."""
    try:
        with failed_write_answered("The collection could not be saved."):
            yield
    except tuple(_ANSWERS) as problem:
        raise next(say(problem) for kind, say in _ANSWERS.items() if isinstance(problem, kind)) from problem


def _asks(problem: NeedsAnswer) -> StructuredApiError:
    choices = [choice_answer(choice) for choice in problem.match.choices.values()]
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
    NameTaken: lambda taken: StructuredApiError(409, str(taken), code="name_taken", id=taken.id),
    NeedsAnswer: _asks,
    LookFirst: _looks,
    ChoiceGone: lambda gone: StructuredApiError(409, str(gone), code="changed"),
    NoPage: lambda gone: api_error(422, str(gone)),
    ProjectRevisionConflictError: lambda conflict: change_failure_error(conflict),
    ValidationError: lambda error: api_error(422, "Give it a name of up to 100 characters.", error),
    CollectionUnusable: lambda error: StructuredApiError(422, str(error), code="unusable"),
}


def _ours() -> ProjectCollections:
    engine = _get_engine()
    if not engine.project:
        raise api_error(503, "No project loaded")
    return engine.collections


async def _asked(read: Callable[[], Any]) -> Any:
    """Reading and checking files, off the event loop."""
    with _answered():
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
    """Every collection kept on this system, and each file here that cannot be used, with why."""
    kept, broken = await _asked(_ours().library.all)
    return {
        "collections": [summary(entry) for entry in kept],
        "unusable": [{"id": entry.id, "name": entry.name, "why": entry.why} for entry in broken],
    }


@router.post("/collections/preview")
async def preview_collection(body: CollectionPreviewRequest) -> dict[str, Any]:
    """What saving these parts would hold: everything they need, what else
    could come, and what stays behind. Nothing is saved."""
    ours = _ours()
    with _refusing_nothing():
        saved = ours.preview(_picked(body.picked), body.name)
    return preview_answer(saved, ours.room(), body.picked.page)


@router.post("/collections")
async def save_collection(body: CollectionSaveRequest) -> dict[str, Any]:
    """Save parts of the project as a collection. A name that is taken is
    answered 409 ``name_taken`` unless ``clash`` says what to do."""
    wording = Wording(body.devices, {device: tuple(types) for device, types in body.fixed.items()})
    with _refusing_nothing(), _answered():
        about = Collection(name=body.name.strip(), description=body.description.strip())
        return summary(_ours().keep(_picked(body.picked), about, wording, body.clash))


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
    library = _ours().library

    def keep() -> Kept:
        return library.keep(open_one(raw), clash, unread=True)

    return summary(await _asked(keep))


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
    return kept_answer(await _asked(lambda: _ours().library.get(collection_id)))


@router.get("/collections/{collection_id}/file")
async def download_collection(collection_id: str) -> Response:
    library = _ours().library
    kept = await _asked(lambda: library.get(collection_id))
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", kept.collection.name).strip() or "collection"
    return Response(
        await _asked(lambda: library.file(collection_id)), media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}.json"', "Cache-Control": "no-store"},
    )


@router.patch("/collections/{collection_id}")
async def change_collection(collection_id: str, body: CollectionChangeRequest) -> dict[str, Any]:
    """Rename or describe one."""
    name = body.name.strip() if body.name is not None else None
    return summary(await _asked(lambda: _ours().library.describe(collection_id, name, body.description)))


@router.delete("/collections/{collection_id}")
async def delete_collection(collection_id: str) -> dict[str, str]:
    """Remove one from this system. What it added to any project stays."""
    await _asked(lambda: _ours().library.remove(collection_id))
    return {"status": "deleted"}


# --- Adding one ---


@router.post("/collections/{collection_id}/questions")
async def collection_questions(collection_id: str, body: CollectionAnswers) -> dict[str, Any]:
    """What each thing this collection uses would connect to here. ``asked``
    are the ones only a person can say."""
    ours = _ours()
    kept = await _asked(lambda: ours.library.get(collection_id))
    chosen = ours.questions(kept.collection, body.under, body.answers)
    return {"choices": [choice_answer(choice) for choice in chosen.choices.values()]}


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
    ours = _ours()
    if any(record.id == body.id for record in _get_engine().project.added_collections):
        return _added(ours, body.id, response)
    kept = await _asked(lambda: ours.library.get(collection_id))
    _check_can_add(kept, body.version)
    adding = Adding(body.id, Spot(body.page, body.x, body.y, body.container), body.under, body.answers)
    with _answered(), suppress(AlreadyAdded):
        await ours.add(kept.collection, adding, _revision(if_match))
    answer = _added(ours, body.id, response)
    if kept.unread:
        await _asked(lambda: ours.library.read(collection_id))
    return answer


def _check_can_add(kept: Kept, version: str, doing: str = "Adding") -> None:
    if version and version != kept.version:
        raise StructuredApiError(409, "This collection has been changed since. Try again.", code="changed")
    if kept.collection.scripts:
        refuse_code_unclaimed(f"{doing} a collection that has a script")


def _added(ours: ProjectCollections, add_id: str, response: Response) -> dict[str, Any]:
    """What an add did, the same however often it is asked while the project
    is as it left it, with what everything was connected to, which makes the
    very same add again. ``is_apart`` is on one whose controls had no room on
    the page, and are on a page of their own. Once the project has changed,
    ``revision`` is empty and ``connected`` is null."""
    answer, did = _stands(ours, add_id).answer(), ours.answered("add", add_id)
    if did is not None:
        added, outcome = did
        return {**answer, "connected": added.connected, "is_apart": added.is_apart, **_applied(response, outcome)}
    response.headers["ETag"] = f'"{_get_engine()._project_revision}"'
    return {**answer, "connected": None, "is_apart": False, "revision": "", "not_running": []}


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
    ours = _ours()
    applied: dict[str, Any] = {"revision": "", "not_running": []}
    if ours.being_changed(collection_id) is None:
        kept = await _asked(lambda: ours.library.get(collection_id))
        _check_can_add(kept, body.version, "Editing")
        with _answered(), suppress(AlreadyAdded):
            applied = _applied(response, await ours.open(kept.collection, body.id, _revision(if_match)))
        if kept.unread:
            await _asked(lambda: ours.library.read(collection_id))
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
    changes, take it out with ``changed``."""
    keeping = Keeping(frozenset(body.seen), tuple(body.also), body.clash)
    with _refusing_nothing(), _answered():
        (kept, done), outcome = await _ours().keep_changed(add_id, keeping, _revision(if_match))
    return {"collection": summary(kept), **take_out_answer(done), **_applied(response, outcome)}


# --- What has been added to the project ---


@router.get("/project/collections")
async def list_added() -> dict[str, Any]:
    """What has been added to this project, each with what is still not
    connected and what is left to do on the devices it is on. ``can_connect``
    says that some of it can be chosen with ``connect``. One that is open to
    be changed is not among them: ``open`` has those, each with its parts,
    with what was made for it since, and the devices it ``lacks`` here."""
    ours = _ours()
    room = ours.room()
    added = [record for record in room.project.added_collections if record.editing is None]
    return {
        "added": [listed_answer(room, _stands(ours, record.id, room)) for record in added],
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
    with _answered():
        return {"choices": [choice_answer(choice) for choice in _ours().left_to_connect(add_id, body.answers, body.control)]}


@router.post("/project/collections/{add_id}/connect")
async def connect_added(
    add_id: str, body: CollectionAnswers, response: Response, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Connect what ``answers`` names, in what this add brought and nowhere
    else. ``connected`` is what everything was connected to, and ``undo``
    what undoing it is asked with."""
    ours = _ours()
    with _answered():
        done, outcome = await ours.connect(add_id, body.answers, _revision(if_match))
        return {**_stands(ours, add_id).answer(), "connected": done.answers, "undo": done.undo, **_applied(response, outcome)}


@router.post("/project/collections/undo/{change}")
async def undo_change(change: str, response: Response, if_match: IfMatch = None) -> dict[str, Any]:
    """Undo connecting one or taking one out, by the ``undo`` that was answered
    with: what it changed is what it was, and the rest of the project stays.
    404 when it is no longer known, or something else is in its place."""
    with _answered():
        return _applied(response, await _ours().undo(change, _revision(if_match)))


@router.post("/project/collections/{add_id}/checked")
async def checked_added(add_id: str, body: CollectionChecked, response: Response, if_match: IfMatch = None) -> dict[str, Any]:
    """Take one thing to look at (``to_check``) off the list, for each of
    ``names``, or put it back with ``done`` false."""
    with _answered():
        return _applied(response, await _ours().checked(add_id, Looked(body.note, body.names, body.done), _revision(if_match)))


@router.get("/project/collections/{add_id}/take-out")
async def plan_take_out(add_id: str, changed: bool = False) -> dict[str, Any]:
    """What taking this add out would remove, and what would stay, with why.
    ``changed`` in the answer is how many of its parts somebody has changed
    since; asked for, those go too."""
    with _answered():
        return take_out_answer(_ours().plan_out(add_id, changed))


@router.post("/project/collections/{add_id}/take-out")
async def take_out_added(
    add_id: str, response: Response, changed: bool = False, if_match: IfMatch = None,
) -> dict[str, Any]:
    """Take out what this add brought that nothing else uses, and that nobody
    has changed since unless ``changed`` asks for that too."""
    with _answered():
        done, outcome = await _ours().take_out(add_id, changed, _revision(if_match))
    return {**take_out_answer(done), **_applied(response, outcome)}
