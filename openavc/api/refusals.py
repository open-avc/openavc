"""What a door answers a caller for how it asked, whatever sign-in it holds: a
change sent by a web page at another address (403), and a password or key that
was not checked because the caller had spent its guesses (429)."""

from __future__ import annotations

from fastapi import HTTPException, status
from starlette.requests import HTTPConnection

from openavc.middleware.rate_limit import TOO_MANY_REQUESTS, unchecked_guess_wait
from openavc.utils.request_origin import is_tunneled_request, made_by_another_page

ANOTHER_PAGES_WRITE = (
    "This request came from a page at another address. Open the Programmer at this "
    "system's own address and try again there."
)

_READS = frozenset({"GET", "HEAD", "OPTIONS"})


def written_by_another_page(conn: HTTPConnection) -> bool:
    """Whether ``conn`` is a change that a browser page at another address
    sent. A page can send one to any address its reader's browser reaches,
    with no answer it can read, and the browser adds what it carries for this
    system by itself: the sign-in an open instance gives every caller, and a
    name and password typed into the browser's own dialog. So neither signs
    in a change from such a page, and it cannot set up a new system. What a
    page has to know (a session token, an API key) is its own to present; a
    cloud tunnel's pages are at the cloud's address, and the tunnel is judged
    by its session."""
    return (
        conn.scope.get("method", "GET") not in _READS
        and made_by_another_page(conn)
        and not is_tunneled_request(conn)
    )


def refuse_another_pages_write(conn: HTTPConnection) -> None:
    if written_by_another_page(conn):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=ANOTHER_PAGES_WRITE)


def too_many_guesses(request: HTTPConnection) -> HTTPException | None:
    """429 with how long to wait, for a caller whose password or key was not
    checked because it had spent its guesses (``may_check_credential``): a 401
    would call a password wrong that was never looked at. None for any other."""
    wait = unchecked_guess_wait(request)
    if wait is None:
        return None
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=TOO_MANY_REQUESTS,
        headers={"Retry-After": str(wait)},
    )


def wrong_password(request: HTTPConnection, detail: str) -> HTTPException:
    """What a door that asks for the password answers when it was not right, or
    was not looked at (``too_many_guesses``)."""
    return too_many_guesses(request) or HTTPException(status_code=401, detail=detail)
