"""The copies of the project the AI Assistant's Undo goes back to
(core/ai_undo.py): one made before each message, and one put back."""

import asyncio
from typing import Any

from fastapi import APIRouter, Request, Response

from openavc.api._engine import _get_engine
from openavc.api.error_messages import describe_not_running
from openavc.api.errors import StructuredApiError, change_failure_error, failed_write_answered
from openavc.api.host_policy import ProgrammerRoute
from openavc.core import ai_undo
from openavc.core.project_changes import ProjectRevisionConflictError

router = APIRouter(route_class=ProgrammerRoute)


@router.post("/project/undo-points")
async def create_undo_point() -> dict[str, str]:
    """Keep a copy of the project as it is now, its files included, for the
    AI Assistant's Undo. Answers its ``id``. The newest 20 are kept; they are
    not in the Backups list."""
    engine = _get_engine()
    if engine.persister:
        # A value changed since the last write to state.json is in the copy.
        engine.persister.flush()
    with failed_write_answered("The project could not be copied."):
        point = await engine.read_project_files(
            lambda: asyncio.to_thread(ai_undo.capture, engine.project_path),
        )
    return {"id": point}


@router.post("/project/undo-points/{point}/restore")
async def restore_undo_point(point: str, request: Request, response: Response) -> dict[str, Any]:
    """Take the running project back to a copy kept by ``undo-points``: the
    project file, its scripts and its custom controls as they were, and any
    image, sound or theme it no longer has. The variables keep their values.

    ``If-Match`` with the ETag of the last GET /api/project refuses it (409)
    when the project has changed since. The project is backed up first
    ("Before undoing AI changes"). The new revision is in ``ETag``, and each
    part that could not be started in ``not_running``."""
    engine = _get_engine()
    if_match = request.headers.get("if-match")
    expected = if_match.strip('"') if if_match is not None else None
    try:
        prepared = await asyncio.to_thread(ai_undo.prepare, engine.project_path, point)
        outcome = await engine.replace_with(prepared, expected_revision=expected)
    except ai_undo.UndoRefused as refused:
        raise StructuredApiError(refused.status, str(refused), code="refused") from refused
    except ProjectRevisionConflictError as conflict:
        raise change_failure_error(conflict) from conflict
    response.headers["ETag"] = f'"{outcome.revision}"'
    return {"status": "restored", "not_running": describe_not_running(outcome.failed)}
