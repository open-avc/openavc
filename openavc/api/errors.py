"""Shared API error helpers.

The error contract, in one place so it stays one contract:

* ``detail`` is **always** a JSON string — a sentence a person can read. Anything
  a client needs to branch on rides in sibling top-level keys, via
  :class:`StructuredApiError`, so the readable half never has to be dug out of
  an object.
* A 500 never carries raw exception text. Route it through :func:`api_error`,
  which logs the real exception server-side and hands the caller a stable
  sentence instead of a stack-trace fragment or a filesystem path.
* A 4xx says what the caller got wrong, in their words. Passing an exception's
  message straight through is fine there when our own validation code raised it
  with that message written for the user.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from openavc.utils.logger import get_logger

log = get_logger(__name__)


async def json_object(request: Request, refusal: str, status_code: int = 400) -> dict[str, Any]:
    """THE read of a request body a route takes as a JSON object: the
    object, or ``refusal`` (a 4xx, ``status_code``) for a body that is not
    JSON or is JSON of another kind, which ``request.json()`` read bare
    answers with a server error."""
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=status_code, detail=refusal)
    return body


def api_error(status_code: int, message: str, exc: Exception | None = None) -> HTTPException:
    """Build an HTTPException with a safe user-facing message, logging the full exception."""
    if exc is not None:
        log.error(f"API error ({status_code}): {message} — {type(exc).__name__}: {exc}")
    return HTTPException(status_code=status_code, detail=message)


def failed_write_why(exc: OSError) -> str:
    """Why a write or a delete of project files failed and what to do: the
    failure's own ``sentence`` when it carries one (a full Library, a delete
    a program holds up), else ``error_messages.write_failure_why``. Never the
    exception's own text or its path."""
    from openavc.api.error_messages import write_failure_why

    return getattr(exc, "sentence", None) or write_failure_why(exc)


@contextmanager
def failed_write_answered(not_done: str) -> Iterator[None]:
    """A door's write of project files, a write that fails answered with a
    500 saying ``not_done`` and then why, as a failed save is (a full disk, a
    read-only file system, no permission: ``failed_write_why``), with no path. A file that is not there stays the door's own answer."""
    try:
        yield
    except FileNotFoundError:
        raise
    except OSError as e:
        # The exception itself goes to the log through api_error.
        why = failed_write_why(e)
        raise api_error(500, f"{not_done} {why}", e) from e


class StructuredApiError(HTTPException):
    """An error that carries machine-readable fields *beside* the string detail.

    A few failures need more than a sentence — the theme-import collision the UI
    turns into an "overwrite?" prompt, the driver-definition save that has a list
    of validation errors to show. The temptation is to make ``detail`` an object
    and hide the sentence inside it, which is what the API used to do; then every
    error extractor needs a special case, and the ones that don't have it show
    the user raw JSON.

    So the extra data goes alongside instead::

        raise StructuredApiError(409, "A theme named 'Midnight' already exists.",
                                 code="theme_exists", theme_id="midnight")
        → 409 {"detail": "A theme named 'Midnight' already exists.",
               "code": "theme_exists", "theme_id": "midnight"}

    Every client still finds a readable string at ``detail``; the ones that care
    read the sibling keys. Rendered by ``structured_api_error_handler``,
    registered once on the app in ``main.py``.
    """

    def __init__(self, status_code: int, detail: str, **fields: Any) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.fields = fields


def validation_failed(
    status_code: int, heading: str, exc: ValidationError
) -> StructuredApiError:
    """Refuse a body this door validated itself, naming every field at fault.

    A door that hands a raw dict to a Pydantic model catches the
    ``ValidationError`` itself, so FastAPI's request-validation handler never
    sees it and the field list is the caller's only repair information. Turning
    it into a fixed sentence leaves them to retry blind or bisect the payload by
    hand, which is what ``PUT /api/project`` did.

    ``detail`` carries the heading and the problems, one per line, so a client
    that reads only ``detail`` still shows every field to fix; the same lines
    ride in ``errors`` for anything rendering them individually. Same shape as
    the driver-definition refusal in ``routes/drivers.py``.
    """
    lines = validation_error_lines(exc.errors())
    # The fields, never the exception's own text: that quotes the values sent,
    # and a project's can be a login.
    log.error(f"API error ({status_code}): {heading} — {'; '.join(lines)}")
    detail = f"{heading}:\n" + "\n".join(lines) if lines else heading
    return StructuredApiError(status_code, detail, errors=lines)


async def structured_api_error_handler(request: Request, exc: StructuredApiError) -> JSONResponse:
    """Render a :class:`StructuredApiError` as ``{"detail": <str>, **fields}``."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, **exc.fields},
        headers=exc.headers,
    )


def change_failure_error(exc: BaseException) -> StructuredApiError | None:
    """A project change that did not run (a conflict, a refusal, or a change
    the running system could not take), as the route answers it: the status
    and sentence of ``error_messages.describe_change_failure``, with its
    ``code`` beside the sentence. A revision conflict also answers the
    ``revision`` the project holds now, which a save over it names in its
    ``If-Match``. ``None`` for any other exception."""
    from openavc.api.error_messages import describe_change_failure

    failure = describe_change_failure(exc)
    if failure is None:
        return None
    current = getattr(exc, "current", None)
    extra = {"revision": current} if failure.code == "conflict" and isinstance(current, str) else {}
    return StructuredApiError(failure.status, failure.sentence, code=failure.code, **extra)


def project_change_failures() -> tuple[type[Exception], ...]:
    """Each project change that did not run that a route may raise and
    ``project_change_handler`` answers (``describe_change_failure`` words a
    revision conflict too, but only Save checks a revision, and catches it)."""
    from openavc.core.backup_manager import BackupFailed
    from openavc.core.installed_equipment import InstalledEquipmentError
    from openavc.core.own_protocol_edits import OwnProtocolRowError
    from openavc.core.project_changes import ProjectInvalidError, ProjectNotAppliedError
    from openavc.core.saved_values import UnknownWordError
    from openavc.ui.page_edits import PageIssueError

    return (
        InstalledEquipmentError, UnknownWordError, PageIssueError, OwnProtocolRowError,
        ProjectInvalidError, ProjectNotAppliedError, BackupFailed,
    )


def add_project_change_handler(app: Any) -> None:
    """Answer each of ``project_change_failures`` from any route of ``app``
    with ``project_change_handler``: the server's one registration, in
    ``main.py``."""
    for failure in project_change_failures():
        app.add_exception_handler(failure, project_change_handler)


async def project_change_handler(request: Request, exc: Exception) -> JSONResponse:
    """A project change that did not run, from any route, in
    ``error_messages.describe_change_failure``'s words with its ``code``
    beside the sentence: a refusal (a product's built-in device 409, a word
    this version does not know or a result that is not a valid project 422,
    each ``refused``) or a change the
    running system could not take, or whose backup could not be saved
    first (500, ``not_applied``; its cause was logged where the change was
    put back or the backup failed). A client tells a refusal from a
    revision conflict by ``code``, never by status."""
    return await structured_api_error_handler(request, change_failure_error(exc))


async def client_left_handler(request: Request, exc: Exception) -> Response:
    """A client that left before its request had arrived (``ClientDisconnect``:
    a panel reloaded or closed mid-request), whichever route was reading it, a
    plugin's included. Nobody hears the answer and nothing went wrong here, so
    it is a debug line, not a server error in the log."""
    log.debug(f"{request.method} {request.url.path}: the client left before its request arrived")
    return Response(status_code=499)


def validation_error_lines(errors: list) -> list[str]:
    """One ``"<field>: <msg>"`` line per validation error, in Pydantic's order.

    Takes the ``{"loc", "msg", "type"}`` dicts that both FastAPI's
    ``RequestValidationError.errors()`` and a bare Pydantic
    ``ValidationError.errors()`` produce, so a door that validates a body itself
    names its fields exactly the way a typed endpoint does.

    Only ``loc`` and ``msg`` are read. Pydantic also carries ``input_value``,
    which is the caller's own data and does not belong in a response.
    """
    lines: list[str] = []
    for err in errors:
        loc = list(err.get("loc", ()))
        # Drop the leading location marker (body/query/path/header/cookie) so
        # the field reads as the user named it; keep any nested path after it.
        # A bare Pydantic error has no such marker and is unaffected.
        if loc and loc[0] in ("body", "query", "path", "header", "cookie"):
            loc = loc[1:]
        field = ".".join(str(part) for part in loc) if loc else "request"
        message = err.get("msg") or "invalid value"
        lines.append(f"{field}: {message}")
    return lines


def format_request_validation_errors(errors: list) -> str:
    """Flatten FastAPI/Pydantic request-validation errors into one readable string.

    The raw 422 body is a list of ``{"loc", "msg", "type"}`` dicts; this turns it
    into the platform's canonical ``"<field>: <msg>"`` shape (multiple errors
    joined by ``"; "``) so a validation failure reads the same as any other
    ``HTTPException(status, "message")`` — a single string ``detail`` the
    frontend error extractor already understands.
    """
    lines = validation_error_lines(errors)
    return "; ".join(lines) if lines else "Invalid request"


async def request_validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Return request-validation failures in the canonical ``{"detail": <str>}``
    shape instead of FastAPI's default list-of-dicts 422 body.

    Without this, a malformed body on a typed endpoint reaches the integrator as
    a wall of raw Pydantic JSON — the one error class beginners hit most has the
    worst presentation. Registered once on the app in ``main.py``.
    """
    return JSONResponse(
        status_code=422,
        content={"detail": format_request_validation_errors(exc.errors())},
    )
