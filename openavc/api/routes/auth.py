"""Auth bootstrap and session REST endpoints.

Every route here is on ``open_router`` by design — this is the surface a
caller reaches *before* it has a credential: ask whether auth is required,
claim an unclaimed controller, exchange a password for a session token, and
log out. The credential checking itself lives in ``openavc/api/auth.py``;
this module is only the HTTP door onto it.
"""

from typing import Any

from openavc.api import security_log
from openavc.api.errors import StructuredApiError
from openavc.api.host_policy import PublicProgrammerRoute
from fastapi import APIRouter, HTTPException, Request

from openavc.system_config import get_system_config

open_router = APIRouter(route_class=PublicProgrammerRoute)

#: Sign-in on a server that cannot read its settings file (settings_file.py).
SETTINGS_UNREADABLE = (
    "This system could not read its settings file (system.json), so nobody can sign in. "
    "Correct the file, then restart OpenAVC. The server log says what is wrong with it."
)


@open_router.get("/auth/required")
async def auth_required(request: Request) -> dict[str, Any]:
    """Tells the SPA which auth screen to show, if any.

    The SPA can't rely on probing a protected endpoint because browsers
    auto-attach cached HTTP Basic credentials, masking whether auth is
    actually required. This explicit signal drives the SPA:

    - state "required" → show the login screen (a credential is set)
    - state "setup"    → show the first-run "create admin password" screen
                          (shipped, unclaimed)
    - state "ok"       → skip straight to the app (dev / anonymous allowed)
    - state "not_its_name" → no credential, and the browser opened the
                          Programmer at a name this system does not answer
                          to: show ``message``, which says where to open it

    A request arriving on a live cloud-authorized session answers "ok". The
    cloud's authorization is the credential there, and every other door
    already accepts it — without this the caller would be shown a password
    box for a password they do not have, in front of an app they can already
    use.
    """
    from openavc.api.auth import (
        NOT_ITS_NAME,
        auth_state_at,
        not_its_name_message,
        request_is_cloud_session,
    )
    if request_is_cloud_session(request):
        return {"required": False, "state": "ok"}
    state = auth_state_at(request)
    if state == NOT_ITS_NAME:
        return {"required": False, "state": state, "message": not_its_name_message(request)}
    return {"required": state == "required", "state": state}


@open_router.post("/auth/setup")
async def auth_setup(request: Request) -> dict[str, Any]:
    """First-run claim: set the initial admin password on an unclaimed instance.

    Open (no auth) so a fresh shipped controller can be claimed, but succeeds
    only while unclaimed — once a credential exists it returns 409 and the
    caller must log in and change it through the authenticated path. Only at
    one of this system's own names (403 at another): a site that rebinds its
    name to this system's address would otherwise set the password. A page at
    another address is refused (403) for the same reason.
    """
    from openavc.api.auth import auth_state, claim_instance, refuse_at_another_name
    from openavc.api.errors import failed_write_answered
    from openavc.api.password_rules import PASSWORD_REFUSALS
    from openavc.api.refusals import refuse_another_pages_write
    refuse_at_another_name(request)
    refuse_another_pages_write(request)
    try:
        body = await request.json()
    except (ValueError, TypeError):
        body = {}
    if not isinstance(body, dict):
        body = {}
    try:
        with failed_write_answered("The password could not be saved, so this controller is still not set up."):
            claim_instance(_typed_text(body, "password"), _typed_text(body, "username"))
    except ValueError as e:
        reason = str(e)
        if reason == "already_claimed":
            raise HTTPException(
                status_code=409,
                detail="This controller is already set up. Log in instead.",
            )
        if reason == "username_held":
            raise HTTPException(
                status_code=422,
                detail=(
                    "The username is set by OPENAVC_PROGRAMMER_USERNAME in this "
                    "server's environment. Enter the username it holds."
                ),
            )
        raise HTTPException(status_code=400, detail=PASSWORD_REFUSALS[reason])
    security_log.password_set_at_setup(request)
    return {"status": "claimed", "state": auth_state()}


def _typed_text(body: dict[str, Any], field: str) -> str:
    """A field of the setup request as text, ``""`` when it was left out.
    Anything but text is refused: nobody could type it at a sign-in."""
    value = body.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail=f"Send the {field} as text.")
    return value


@open_router.post("/auth/session")
async def create_auth_session(request: Request) -> dict[str, Any]:
    """Exchange the admin password for a short-lived session token.

    The Programmer SPA calls this at login and stores only the returned
    token — the raw password never persists in the browser. The token rides
    `Authorization: Bearer <token>` on API requests and the
    `auth.bearer.<token>` WebSocket subprotocol. Expiry is sliding
    (`expires_in` seconds since last authenticated use); tokens die on
    password change and server restart, and DELETE revokes one explicitly.

    Requires HTTP Basic against the configured password. The 401 carries no
    `WWW-Authenticate` header on purpose — this is a JSON exchange for the
    SPA's login form, and the browser's native Basic dialog must never pop.
    Open instances (no password) have no sessions to mint: 401. A server that
    cannot read its settings file has no password anybody knows, and says so:
    503 with ``code: "settings_unreadable"``.
    """
    from openavc.api.auth import _check_credentials, _decode_basic_header, _get_password, credential_fingerprint
    from openavc.api.refusals import wrong_password
    from openavc.api.session_tokens import store
    from openavc.middleware.rate_limit import may_check_credential

    refused = "Wrong username or password."
    login = _decode_basic_header(request.headers.get("authorization", "")) if _get_password() else None
    if login is None or not may_check_credential(request):
        raise wrong_password(request, refused)
    if not _check_credentials(*login):
        _count_failed_sign_in(request)
        raise wrong_password(request, refused)
    token, expires_in = store.issue(credential_fingerprint())
    security_log.signed_in(request, security_log.PROGRAMMER, security_log.PASSWORD)
    return {"token": token, "expires_in": expires_in}


def _count_failed_sign_in(request: Request) -> None:
    """A wrong password counted and logged; 503 on a server that cannot read
    its settings file, where every password is wrong."""
    from openavc.middleware.rate_limit import count_wrong_credential

    count_wrong_credential(request)
    security_log.sign_in_failed(request, security_log.PROGRAMMER, [security_log.PASSWORD])
    if get_system_config().locked:
        raise StructuredApiError(503, SETTINGS_UNREADABLE, code="settings_unreadable")


@open_router.delete("/auth/session")
async def delete_auth_session(request: Request) -> dict[str, Any]:
    """Log out: revoke the session token presented as a Bearer credential.

    Idempotent — an unknown or already-expired token still returns 200, so a
    logout can't fail visibly after the server restarted or the token aged
    out. Open (no auth beyond the token itself): revoking is only ever
    destructive to the caller's own session.
    """
    from openavc.api.auth import _extract_bearer
    from openavc.api.session_tokens import store

    token = _extract_bearer(request.headers.get("authorization", ""))
    revoked = store.revoke(token) if token else False
    return {"status": "revoked", "revoked": revoked}
