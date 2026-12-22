"""
OpenAVC programmer/admin authentication — secure by default with first-run claim.

The room panel page (/panel) is served openly and end users never see auth;
whether a panel may CONNECT is the panel gate (`api/panel_access.py`: Panel
access mode, a credential, the box's own screen, a cloud tunnel, or an approved
panel's cookie), not a login. The Programmer IDE and the mutating/admin API
require a credential. A fresh shipped
deployment ships with no credential and is *unclaimed*: the first visit to the
Programmer shows a "create admin password" screen (POST /api/auth/setup), after
which login is required. A git development checkout stays open on localhost for
frictionless dev (see `anonymous_access_allowed`). Both ways in that ask for no
credential, first-run setup and the open instance's sign-in, admit a caller
only at one of this system's own names (`utils/system_names.py`), so a site
that rebinds its name to this system's address reaches neither. Code-writing endpoints
(python drivers, scripts) ALWAYS require a claimed credential — see
`require_claimed_auth`.

- OPENAVC_PROGRAMMER_USERNAME — HTTP Basic username for /programmer
- OPENAVC_PROGRAMMER_PASSWORD — HTTP Basic password for /programmer and protected API routes
- OPENAVC_API_KEY — alternative token-based auth via X-API-Key header
- OPENAVC_ALLOW_ANONYMOUS — force the no-credential posture: "true" serves the
  admin surface openly, "false" requires setup. Unset = auto (dev-only open).

Neither the password nor the API key is stored as typed — both are digests,
see `openavc/utils/password_hash.py`. Nothing reads either back; every consumer
here checks presence or verifies a supplied value against it.

The API key is a machine credential, not a second way to sign in: it is only
accepted in `X-API-Key`, which a browser cannot attach to a page it is opening.
So it may not be a system's ONLY credential — see
`api_key_would_be_sole_credential`, which the config-save door asks before it
writes.

Browser sessions don't hold the password: the Programmer SPA exchanges it for
a short-lived session token (POST /api/auth/session) and sends
`Authorization: Bearer <token>` / the `auth.bearer.<token>` WebSocket
subprotocol from then on. Basic and X-API-Key remain first-class for curl and
API clients. See `openavc/api/session_tokens.py`.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import secrets
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.requests import HTTPConnection

from openavc.api import security_log
from openavc.middleware.rate_limit import (
    TOO_MANY_REQUESTS,
    UNMETERED,
    GuessMeter,
    count_wrong_credential,
    may_check_credential,
    unchecked_guess_wait,
)
from openavc.system_config import get_system_config
from openavc.utils.logger import get_logger
from openavc.utils.password_hash import (
    hash_api_key,
    hash_password,
    verify_api_key,
    verify_password,
)
from openavc.utils.request_origin import (
    cloud_session_secret,
    is_local_console_request,
    is_tunneled_request,
    made_by_another_page,
)
from openavc.utils.system_names import first_name_not_its_own, reached_at_its_own_name

log = get_logger(__name__)


class _Utf8HTTPBasic(HTTPBasic):
    """HTTP Basic that reads the header the way every other door here does.

    THE POINT IS THAT THERE IS ONE DECODER. FastAPI's own ``HTTPBasic``
    decodes the header as **ASCII** (`fastapi/security/http.py`), while this
    module's `_decode_basic_header` decodes UTF-8 — and that one was reachable
    only from `check_ws_auth` and the SPA's JSON sign-in. So the same
    ``Authorization`` header meant different things depending on which door it
    arrived at: measured on a real server, a password of `pässwörd-ü` signed in
    through the browser and authenticated the WebSocket while every REST route
    answered 401. Plain European accents do it; it does not take an emoji. This
    module's own docstring promises Basic stays first-class for curl.

    It also never RAISES, which the base class does on a decode failure or a
    header with no colon — **even with `auto_error=False`**. A dependency that
    raises answers the request before `programmer_auth_satisfied` runs, so the
    caller's OTHER credentials were never looked at: measured, a valid
    ``X-API-Key`` got 200 alone and 401 with a non-ASCII Basic header beside
    it. A browser attaches cached Basic credentials to every request to an
    origin, so one unusable password broke a working integration on the same
    box. Returning None instead lets the check fall through to the API key, the
    session token, and finally to this module's own 401 — which is also the one
    that decides whether to send ``WWW-Authenticate`` at all (`_challenge_headers`,
    and sending it on a browser fetch is the v0.24.1 regression).

    Subclassed rather than replaced by a plain function so the OpenAPI security
    scheme the base class registers stays on the schema.
    """

    async def __call__(self, request: Request) -> HTTPBasicCredentials | None:
        return basic_credentials(request)


def basic_credentials(request: Request) -> HTTPBasicCredentials | None:
    """Read the canonical UTF-8 Basic credential without consuming the body."""
    decoded = _decode_basic_header(request.headers.get("authorization", ""))
    if decoded is None:
        return None
    username, password = decoded
    return HTTPBasicCredentials(username=username, password=password)


#: The one Basic reader for every door. `openavc/api/plugins.py`,
#: `plugin_ext.py`, `routes/system.py` and `routes/setup.py` all import THIS —
#: the first two used to build their own `HTTPBasic`, which is how the
#: divergence went unnoticed.
_basic = _Utf8HTTPBasic(auto_error=False)


def _get_username() -> str:
    return get_system_config().get("auth", "programmer_username", "")


def _get_password() -> str:
    """The stored credential: normally a digest, a plaintext when it came from
    `OPENAVC_PROGRAMMER_PASSWORD`. Only `_check_password` cares which — every
    other caller reads it for presence or hashes it into a fingerprint."""
    return get_system_config().get("auth", "programmer_password", "")


def _get_api_key() -> str:
    """The stored key: normally a digest, a plaintext when it came from
    `OPENAVC_API_KEY`. Only `_check_api_key` cares which — every other caller
    reads it for presence or hashes it into a fingerprint."""
    return get_system_config().get("auth", "api_key", "")


def _check_password(provided: str) -> bool:
    """Timing-safe check against the configured programmer password."""
    return verify_password(provided, _get_password())


def _check_username(provided: str) -> bool:
    """Timing-safe comparison against the configured programmer username.

    Returns True when no username is configured (legacy single-credential mode).
    Then the caller must still verify the password.
    """
    expected = _get_username()
    if not expected:
        return True
    # Encoded, because `compare_digest` raises TypeError on two str arguments
    # that are not both ASCII. A username is never hashed, so this is the only
    # comparison it ever gets, and `björn` used to 500 the request rather than
    # sign anybody in. Same rule as `utils/password_hash`.
    return secrets.compare_digest(
        provided.encode("utf-8"), expected.encode("utf-8")
    )


def _check_api_key(provided: str) -> bool:
    """Timing-safe check against the configured API key."""
    return verify_api_key(provided, _get_api_key())


def _check_credentials(provided_user: str, provided_pass: str) -> bool:
    """Verify a username/password pair against the configured credentials.

    Always evaluates both checks (no short-circuit) so the running time
    doesn't leak which field was wrong.
    """
    user_ok = _check_username(provided_user)
    pass_ok = _check_password(provided_pass)
    return user_ok and pass_ok


def is_claimed() -> bool:
    """Whether an admin credential (password or API key) has been set."""
    return bool(_get_password() or _get_api_key())


def credential_fingerprint() -> str:
    """Fingerprint of the current admin credential (username + password).

    Session tokens record this at mint time and are validated against the
    live value, so changing the password (or username) through ANY code path
    invalidates every outstanding session without per-callsite wiring.

    Fingerprints the *stored* form, so a fresh digest of the same password —
    a re-save, or the one-time conversion of a legacy plaintext at startup —
    ends outstanding sessions too. That is the right way round: it errs toward
    signing people back in, never toward honouring a token past a change.
    """
    raw = f"{_get_username()}\x00{_get_password()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _extract_bearer(header_value: str) -> str:
    """Return the token from an `Authorization: Bearer <token>` value, or ""."""
    if not header_value:
        return ""
    parts = header_value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def _is_cloud_session(secret: str) -> bool:
    """Whether this request rides a live cloud-authorized session.

    Imported lazily so the auth module keeps no import-time dependency on the
    cloud side of the house. See ``openavc/api/cloud_session.py`` for why the
    instance is willing to take the cloud's word for this.
    """
    if not secret:
        return False
    from openavc.api import cloud_session
    return cloud_session.is_active(secret)


def _check_session_token(token: str, *, refresh: bool = True) -> bool:
    """Validate a session token against the store and the live credential.

    Sessions only exist when a password is configured (minting requires
    Basic auth against it), so this is gated on a configured password.
    """
    if not token or not _get_password():
        return False
    from openavc.api.session_tokens import store
    return store.validate(token, credential_fingerprint(), refresh=refresh)


@lru_cache(maxsize=1)
def _deployment_is_dev() -> bool:
    """True only for a git development checkout. Cached — deployment type is
    immutable for the life of the process."""
    from openavc.updater.platform import DeploymentType, detect_deployment_type
    return detect_deployment_type() == DeploymentType.GIT_DEV


def anonymous_access_allowed() -> bool:
    """Whether an instance with NO credential serves the admin surface openly.

    - Explicit `auth.allow_anonymous` (true/false in system.json or
      OPENAVC_ALLOW_ANONYMOUS) always wins.
    - Otherwise "auto": only a git development checkout is open; every shipped
      deployment (Windows, Linux, Docker, Pi, unknown) is closed and must be
      claimed first. This is what makes shipped boxes secure by default.
    """
    raw = get_system_config().get("auth", "allow_anonymous", "auto")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        v = raw.strip().lower()
        if v in ("true", "1", "yes", "on"):
            return True
        if v in ("false", "0", "no", "off"):
            return False
    return _deployment_is_dev()


NOT_ITS_NAME = "not_its_name"


def not_its_name(conn: HTTPConnection) -> bool:
    """Whether ``conn`` is turned away because of the name it used: the
    instance has no credential, so every way in that needs none is held to
    this system's own names (``system_names.reached_at_its_own_name``), and
    ``conn`` used another. A cloud-authorized session is not judged here."""
    return not is_claimed() and not reached_at_its_own_name(conn)


def not_its_name_message(conn: HTTPConnection) -> str:
    """The refusal for ``not_its_name``: what was refused and where to go."""
    name = first_name_not_its_own(conn)
    at = f"at {name}" if name else "at this name"
    if not anonymous_access_allowed():
        return (
            f"This system's first-run setup opens only at its address or its computer "
            f"name, not {at}. Open it there to create the admin password."
        )
    return (
        f"This system has no password, so it opens only at its address, its computer "
        f"name or a name under Settings > Access > Names for this system, not {at}. "
        f"Open it at one of those, or set a password there to open it at any name."
    )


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


def request_is_cloud_session(request: Request) -> bool:
    """Whether this request arrived on a live cloud-authorized session."""
    return _is_cloud_session(cloud_session_secret(request))


def auth_state() -> str:
    """Resolve the instance's auth state for the SPA.

    - "required" — a credential is set; show the login screen.
    - "setup"    — no credential and anonymous not allowed (shipped, unclaimed);
                   show the first-run "create admin password" screen.
    - "ok"       — no credential and anonymous allowed (dev); skip straight in.
    """
    if is_claimed():
        return "required"
    return "ok" if anonymous_access_allowed() else "setup"


def auth_state_at(conn: HTTPConnection) -> str:
    """``auth_state`` for a caller at ``conn``, plus one more:

    - "not_its_name" — no credential, and ``conn`` used a name this system
      does not answer to (``not_its_name``); show where to open it instead.
    """
    return NOT_ITS_NAME if not_its_name(conn) else auth_state()


PASSWORD_ONLY_WHITESPACE = (
    "A password can't be only spaces. Type one, or clear the field to remove "
    "the password."
)

API_KEY_ONLY_WHITESPACE = (
    "An API key can't be only spaces. Paste one, or clear the field to remove "
    "the key."
)

PASSWORD_MIN_LENGTH = 8

PASSWORD_TOO_SHORT = f"Password must be at least {PASSWORD_MIN_LENGTH} characters."

PASSWORD_CANNOT_BE_TYPED = "A password can't contain a line break or another control character."


def password_too_short(password: str) -> bool:
    """THE admin-password floor, asked by both doors that set one: first-run
    setup (``claim_instance``) and the Settings save (``PATCH
    /api/system/config``). Before it was shared, the same password was refused
    on the first-run screen and accepted a minute later in Settings.

    Pass the trimmed value, which is what gets stored. The empty string counts
    as too short, so a door where empty means *clear the credential* (Settings)
    asks only about a non-empty value.

    A write-time rule only. A password already stored under the floor (set
    before the rule reached Settings, or written into ``system.json`` or the
    environment by hand) keeps signing in: refusing it at startup or at sign-in
    would lock the room out rather than protect it.
    """
    return len(password) < PASSWORD_MIN_LENGTH


def password_cannot_be_typed(password: str) -> bool:
    """Whether a new password holds a character no sign-in box takes, a line
    break first among them. The browser's box drops one, so the password would
    open nothing, and on a Raspberry Pi the same password becomes the system
    account's through a tool that reads one account a line. Asked by the two
    doors ``password_too_short`` is, of a new password only."""
    return any(unicodedata.category(character) == "Cc" for character in password)


def normalize_credential(raw: Any) -> str | None:
    """The typed form of a credential as it should be stored, or None when the
    caller typed nothing but whitespace.

    Two rules, and they are separate on purpose. **Trim**, because a credential
    arrives through a text field and a clipboard: a key pasted with a trailing
    newline would otherwise be stored as a different key than the one the
    caller holds, and would authenticate nobody. **Refuse whitespace-only**,
    because trimming it produces the empty string, and empty means *clear the
    credential* at this door — so an accidental spacebar would silently unclaim
    the instance, and a deliberate `"   "` would otherwise be hashed into a real
    credential that looks exactly like "no password set" to everyone who reads
    the field.

    `None` is the refusal, not an accepted value: an empty string means the
    caller deliberately sent nothing, which still clears. ``claim_instance``
    applies the same trim with a length floor on top, so first-run setup is
    the stricter door, never a differently-shaped one.
    """
    text = "" if raw is None else str(raw)
    stripped = text.strip()
    return None if text and not stripped else stripped


def store_admin_password(password: str) -> None:
    """Write the admin password to the config in its stored form (in memory —
    the caller saves).

    The only place the credential is written, so no door can persist a
    plaintext by setting the key itself. An empty password clears it, which is
    how an instance goes back to unclaimed.
    """
    get_system_config().set("auth", "programmer_password", hash_password(password))


def store_api_key(api_key: str) -> None:
    """Write the API key to the config in its stored form (in memory — the
    caller saves).

    The only place the key is written, for the same reason `store_admin_password`
    is: with the generic Settings loop no longer allowed near this field, there
    is nowhere left that could persist one as typed. An empty key clears it.
    """
    get_system_config().set("auth", "api_key", hash_api_key(api_key))


API_KEY_NEEDS_PASSWORD = (
    "An API key can't sign in to the Programmer — it is only accepted in the "
    "X-API-Key header, which a browser can't send. Set a Programmer password "
    "as well, or clear the API key, so this system can still be opened in a "
    "browser."
)


def api_key_would_be_sole_credential(
    *, api_key: str | None = None, password: str | None = None
) -> bool:
    """Whether a save would leave the API key as the instance's only credential.

    That state is a lockout, not a posture. Either credential claims the
    instance, so a key on its own closes the admin surface to anonymous
    callers — but a key is only ever accepted in `X-API-Key`, which a browser
    cannot attach to a navigation, and the sign-in screen mints its session
    from a password that does not exist. The Programmer becomes unreachable
    from every browser and the only way back is the filesystem, which is the
    one surface the integrator is supposed to be able to fix things from.
    `auth.allow_anonymous` does not rescue it either: that is consulted only
    when NO credential is set.

    Pass the values a save proposes; `None` means "not changing this one", so
    the answer is about the state the instance would be left in rather than
    about one field. That is what catches the quieter direction — clearing the
    password on a box that already has a key gets there just as surely as
    adding a key to a box with no password.

    Presence is plain truthiness, deliberately the same test the auth checks
    themselves apply to the stored value, so this cannot refuse a save that
    would in fact have left a working password behind.
    """
    proposed_key = _get_api_key() if api_key is None else api_key
    proposed_password = _get_password() if password is None else password
    return bool(proposed_key) and not proposed_password


def warn_if_api_key_is_sole_credential() -> bool:
    """Log a line when this instance is claimed by an API key and nothing else.

    For the two doors no refusal reaches: `OPENAVC_API_KEY`, supplied fresh each
    boot and deliberately never persisted, and a `system.json` somebody
    provisioned by hand. Both are out-of-band deployment decisions rather than a
    click, so they stand — but the box is then unopenable in any browser, and
    without this nothing anywhere says so. Called from `Engine.start`; returns
    whether it warned so the behaviour can be tested without starting a server.
    """
    if not api_key_would_be_sole_credential():
        return False
    log.warning(
        "An API key is set with no Programmer password. The API is reachable "
        "with the X-API-Key header, but the Programmer cannot be opened in a "
        "browser until a password is set. Set one in Settings > Access > "
        "Programmer login."
    )
    return True


def claim_instance(password: str, username: str = "") -> None:
    """Set the initial admin credential on an unclaimed instance, and persist it.

    Raises ValueError("already_claimed") if a credential already exists,
    ValueError("weak_password") if the password is under the floor
    (``password_too_short``), ValueError("untypable_password") if it holds a
    control character (``password_cannot_be_typed``), or
    ValueError("username_held") for a username
    other than the one ``OPENAVC_PROGRAMMER_USERNAME`` holds: the environment
    wins at every start, so the typed one would stop signing in after the next
    restart. Raises OSError when system.json cannot be written, with the
    credential taken back: one that ran only until the next restart would
    leave the system open to whoever reaches the setup screen then.
    """
    if is_claimed():
        raise ValueError("already_claimed")
    password = (password or "").strip()
    if password_too_short(password):
        raise ValueError("weak_password")
    if password_cannot_be_typed(password):
        raise ValueError("untypable_password")
    cfg = get_system_config()
    username = (username or "").strip()
    if username and cfg.env_override("auth", "programmer_username"):
        if username != cfg.get("auth", "programmer_username"):
            raise ValueError("username_held")
        username = ""  # already what runs; not copied into system.json
    with cfg.saved_or_put_back():
        if username:
            cfg.set("auth", "programmer_username", username)
        store_admin_password(password)
    # On a Pi appliance, this same password is the OS login — sync it to the
    # 'openavc' account via the root helper (no-op everywhere else). C10.
    # Handed the plaintext, which is why the call is here and not inside
    # store_admin_password: this is the last point that has it.
    try:
        from openavc import host_control
        host_control.sync_os_password(password)
    except Exception:  # noqa: BLE001 — OS sync must never break the claim
        log.warning("OS password sync after claim failed", exc_info=True)


#: A file by one of these names in the data folder, present when the server
#: starts, clears the Programmer's username, password and API key, so the next
#: visit shows the first-run setup screen again. It is how someone who forgot
#: the password gets back in. Writing it takes the same rights as editing
#: system.json by hand: the Windows data folder is Administrators-only, and on
#: Linux, the Pi and the Mac it belongs to the service account or root. The
#: tray and the menu bar app write it for you; on the Pi, update-helper.sh
#: moves it here from the SD card's boot partition. The ``.txt`` name is
#: accepted because that is what Notepad saves.
RESET_REQUEST_NAMES = ("reset-programmer-password", "reset-programmer-password.txt")

_RESET_KEYS = (
    ("programmer_username", "OPENAVC_PROGRAMMER_USERNAME"),
    ("programmer_password", "OPENAVC_PROGRAMMER_PASSWORD"),
    ("api_key", "OPENAVC_API_KEY"),
)


def apply_reset_request() -> bool:
    """Clear the Programmer login when a reset file is in the data folder.

    Called by ``Engine.start`` before anything can sign in. Returns True when
    a reset was applied. The API key goes too: with a key and no password the
    instance stays claimed and the sign-in screen has nothing that works.
    A value the environment supplies is left alone (it would come back at the
    next start anyway) and the log says which. The file is removed only once
    the cleared config is saved: a save that fails leaves the login as it was
    and is retried at the next start.
    A system.json that cannot be read, with no copy of it that can, is replaced
    by the defaults here and kept beside them (settings_file.py).
    """
    cfg = get_system_config()
    requests = [cfg.data_dir / name for name in RESET_REQUEST_NAMES]
    found = [p for p in requests if p.is_file()]
    if not found:
        return False
    held = [env_var for key, env_var in _RESET_KEYS if cfg.env_override("auth", key)]
    cfg.start_over_from_defaults()
    try:
        with cfg.saved_or_put_back():
            for key, env_var in _RESET_KEYS:
                if env_var not in held:
                    cfg.set("auth", key, "")
    except Exception:  # noqa: BLE001 -- retried at the next start
        log.exception(
            "Could not save the Programmer login reset. It will be tried again "
            "at the next start."
        )
        return False
    for path in found:
        try:
            path.unlink()
        except OSError:
            log.warning("Could not remove %s; delete it by hand", path, exc_info=True)
    # On the Pi the password is also the OS login: lock that account again
    # until a new password is chosen (claim_instance syncs it then).
    try:
        from openavc import host_control
        host_control.sync_os_password("")
    except Exception:  # noqa: BLE001 -- the reset itself already happened
        log.warning("OS password sync after the login reset failed", exc_info=True)
    log.warning(
        "The Programmer username, password and API key were reset (%s was in "
        "the data folder). The Programmer will ask for new ones.",
        found[0].name,
    )
    if held:
        log.warning(
            "%s still set in this server's environment, so that part of the "
            "login is unchanged. Change it where the environment is set.",
            ", ".join(held),
        )
    return True


def programmer_auth_satisfied(
    request: Request,
    credentials: HTTPBasicCredentials | None,
    *,
    allow_cloud_session: bool = True,
) -> bool:
    """Return True if the request carries valid programmer auth (or none is required).

    Checks (in order):
    1. A live cloud-authorized session — OpenAVC support under a customer's
       grant, or the system's own owner with password-free remote programming
       turned on. First because it is the only credential such a session has:
       neither caller holds the instance password.
    2. No password / API key configured — defer to `anonymous_access_allowed()`
       (open on a dev checkout, requires setup on a shipped deployment), for a
       caller that reached this system at one of its own names
       (`_anonymous_grant`).
    3. X-API-Key header.
    4. `Authorization: Bearer <session token>` (the Programmer SPA's channel;
       tokens are minted by POST /api/auth/session).
    5. HTTP Basic credentials (username and password both checked when a
       username is configured; password-only when no username is set).

    Invalid credentials return False so callers can compose other admission
    rules. Success binds the accepted grant to the current request lifetime.

    ``allow_cloud_session=False`` drops check 1 for the one surface that is
    deliberately narrower than the Programmer: the host's own network settings
    (`require_local_or_programmer_auth`). Every other credential still counts,
    so somebody in such a session who *does* hold the password gets in by
    typing it.
    """
    authority = programmer_authority(request, credentials, allow_cloud_session=allow_cloud_session)
    if authority is None:
        return False
    _bind_authority(request, authority)
    return True


def local_console_auth_satisfied(request: HTTPConnection) -> bool:
    """Retain local-console authority when an optional surface accepts it."""
    if not is_local_console_request(request):
        return False
    _bind_authority(request, lambda: is_local_console_request(request))
    return True


def _anonymous_authority() -> bool:
    return not is_claimed() and anonymous_access_allowed()


def _anonymous_grant(conn: HTTPConnection) -> Callable[[], bool] | None:
    """The sign-in every caller gets on an instance with no credential that
    allows anonymous access, for ``conn`` only when it reached this system
    at one of its own names (``system_names.reached_at_its_own_name``): a
    site that makes its own name resolve to this system's address is not
    signed in. Held while both still hold, so a name taken off Settings ends
    it."""
    if not anonymous_access_allowed() or not reached_at_its_own_name(conn):
        return None
    return lambda: _anonymous_authority() and reached_at_its_own_name(conn)


def _password_authority() -> Callable[[], bool]:
    fingerprint = credential_fingerprint()
    return lambda: secrets.compare_digest(credential_fingerprint(), fingerprint)


def _key_authority() -> Callable[[], bool]:
    key = _get_api_key()
    return lambda: secrets.compare_digest(_get_api_key().encode(), key.encode())


def programmer_authority(
    request: HTTPConnection, credentials: HTTPBasicCredentials | None, *,
    allow_cloud_session: bool = True, refresh_session: bool = True,
) -> Callable[[], bool] | None:
    """Authenticate once and retain the particular grant used for admission.

    A revoked grant cannot inherit anonymous access or another credential later.
    Polling checks token expiry without extending it and compares already-verified
    password/key identities without repeatedly running the password hash.

    A password or key is checked only while the caller's brute-force budget
    lasts (``may_check_credential``); past it neither is, and a session token
    still is.
    """
    secret = cloud_session_secret(request)
    if allow_cloud_session and _is_cloud_session(secret):
        return lambda: _is_cloud_session(secret)
    pw, api_key = _get_password(), _get_api_key()
    from_another_page = written_by_another_page(request)
    if not pw and not api_key:
        return None if from_another_page else _anonymous_grant(request)
    provided_key = request.headers.get("x-api-key", "") if api_key else ""
    basic = credentials if pw and not from_another_page else None
    if (provided_key or basic) and not may_check_credential(request):
        provided_key, basic = "", None
    if provided_key and _check_api_key(provided_key):
        security_log.signed_in(request, security_log.REST_API, security_log.API_KEY)
        return _key_authority()
    bearer = _extract_bearer(request.headers.get("authorization", ""))
    if bearer and _check_session_token(bearer, refresh=refresh_session):
        return lambda: _check_session_token(bearer, refresh=False)
    if basic and _check_credentials(basic.username, basic.password):
        security_log.signed_in(request, security_log.REST_API, security_log.PASSWORD)
        return _password_authority()
    wrong = _wrong_credentials(key=bool(provided_key), password=basic is not None)
    if wrong:
        count_wrong_credential(request)
    security_log.sign_in_failed(request, security_log.REST_API, wrong)
    return None


def _wrong_credentials(*, key: bool, password: bool) -> list[str]:
    """The kinds of credential a refused caller presented, each checked."""
    wrong = [security_log.API_KEY] if key else []
    return wrong + ([security_log.PASSWORD] if password else [])


def _bind_authority(connection: HTTPConnection, authority: Callable[[], bool]) -> None:
    # Lazy import: host_policy registers the canonical guards from this module.
    from openavc.api.host_policy import bind_request_authority
    bind_request_authority(connection, authority)


def _challenge_headers(request: Request) -> dict[str, str]:
    """The 401 challenge for this request, if a browser can usefully act on it.

    A `WWW-Authenticate: Basic` header on a fetch/XHR response makes Chrome
    pop its NATIVE sign-in dialog over whatever page issued the request —
    the app's own JSON handling never gets a say. The panel iframe inside
    the UI Builder hit exactly this on claimed instances: its credential-less
    fallback `fetch('/api/project')` 401'd with the challenge and every
    canvas mount raised the browser dialog.

    Only one caller can act on the challenge: a person who typed a bare API
    URL into the address bar, where the browser dialog is the sole way to
    authenticate. Everything else — the app's own fetches, iframes, curl,
    scripts — either handles a 401 itself or does not care. So the rule is
    to challenge ONLY a request positively identified as a top-level browser
    navigation, and stay silent whenever we cannot tell.

    That direction is the whole point, and getting it backwards is what
    shipped in 0.24.1. It read `Sec-Fetch-Dest` and treated a MISSING header
    as "not a browser", because browsers are supposed to label every request.
    They don't: `Sec-Fetch-*` is only sent to a potentially-trustworthy
    origin — HTTPS, or localhost. Reach an instance the way people actually
    do, `http://<host-or-ip>:8080` from another machine, and Chrome sends
    none of it, so every credential-less fetch looked like curl and got the
    challenge. The dialog was still popping over the UI Builder on every
    deployment except a dev box on localhost.

    A browser navigating to a URL asks for HTML; a fetch, an XHR and curl all
    send `*/*`. That signal needs no secure context, so it is the one that
    holds on a plain-HTTP LAN box. `Sec-Fetch-Dest` stays as the precise
    answer when it is present.
    """
    dest = request.headers.get("sec-fetch-dest")
    if dest is not None:
        return {"WWW-Authenticate": "Basic"} if dest == "document" else {}
    accept = request.headers.get("accept", "")
    if "text/html" in accept.lower():
        return {"WWW-Authenticate": "Basic"}
    return {}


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


def _not_signed_in(request: Request) -> HTTPException:
    """What a guard answers a caller it did not let in."""
    presented = request.headers.get("x-api-key") or _extract_bearer(request.headers.get("authorization", ""))
    if not presented:
        refuse_another_pages_write(request)
    return too_many_guesses(request) or HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers=_challenge_headers(request),
    )


def refuse_at_another_name(conn: HTTPConnection) -> None:
    """403 with where to go, for a caller turned away only because of the
    name it used (``not_its_name``): a 401 would ask for a password the
    system does not have. Asked by first-run setup, and by an open
    instance's doors once the caller's sign-in has failed."""
    if not_its_name(conn):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=not_its_name_message(conn))


def _refuse_at_another_name(conn: HTTPConnection) -> None:
    if anonymous_access_allowed():
        refuse_at_another_name(conn)


async def require_programmer_auth(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> None:
    """FastAPI dependency: require programmer-level auth on protected routes.

    If no credential is configured, access follows `anonymous_access_allowed()`
    (open on a dev checkout, 401 on a shipped deployment that hasn't been
    claimed), at one of this system's own names only (403 at another).
    """
    authority = programmer_authority(request, credentials)
    if authority is not None:
        _bind_authority(request, authority)
        return
    _refuse_at_another_name(request)

    raise _not_signed_in(request)


async def require_local_or_programmer_auth(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> None:
    """FastAPI dependency for on-device appliance surfaces (network config).

    Console callers are allowed without credentials: an appliance must be
    configurable from its own screen before it has any network or any claim
    (the no-DHCP VLAN and WiFi-only bootstrap cases), and physical access to
    the console is the trust anchor — the same model as the /setup screen's
    network-info disclosure. Remote callers need programmer credentials.

    "Console" is deliberately narrower than "arrived from 127.0.0.1": the
    cloud remote-UI tunnel proxies remote traffic to loopback, and a remote
    caller must not inherit a trust anchor that means *physical access*. See
    `openavc/utils/request_origin.py`.

    **A cloud-authorized session does not count here**, which is the one place
    this surface is narrower than the rest of the Programmer. Everything else a
    remote session can do is undoable remotely — a project can be replaced, an
    update rolled back, a service restarted — and changing this box's address
    is the one action that can end remote access altogether and put somebody in
    a van. So it asks for the password the room's own people set, whether the
    session belongs to OpenAVC support or to the customer with password-free
    programming turned on. On the device's own screen it stays free, which is
    where these settings are actually changed.
    """
    if is_local_console_request(request):
        _bind_authority(request, lambda: is_local_console_request(request))
        return
    authority = programmer_authority(request, credentials, allow_cloud_session=False)
    if authority is not None:
        _bind_authority(request, authority)
        return

    if _is_cloud_session(cloud_session_secret(request)):
        # Authenticated, just not for this — so 403, not 401. A 401 tells the
        # Programmer its session has expired and it shows the sign-in screen
        # over the whole app, for a password this caller does not have and did
        # not need to open anything else.
        from openavc.system import network as host_network

        # And on a deployment with no host network at all (Windows, Docker, a
        # dev checkout) there is nothing to refuse: let the route answer its
        # own 404, so the Programmer hides the card instead of showing a lock
        # on a door that was never built.
        if await asyncio.to_thread(host_network.get_backend) is None:
            secret = cloud_session_secret(request)
            _bind_authority(request, lambda: _is_cloud_session(secret))
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Changing this system's network settings needs the system's "
                "own password, even in a remote session."
            ),
        )
    _refuse_at_another_name(request)

    raise _not_signed_in(request)


async def require_claimed_auth(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(_basic),
) -> None:
    """FastAPI dependency for code-writing endpoints (python drivers, scripts).

    These execute uploaded code in-process, so they ALWAYS require a valid
    claimed credential — even on an instance that otherwise allows anonymous
    access. An unclaimed instance returns 403 telling the caller to set an
    admin password first; a claimed instance enforces the credential normally.
    """
    if not is_claimed():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Creating or editing code needs a Programmer password. Set one "
                "in Settings > Access > Programmer login."
            ),
        )
    authority = programmer_authority(request, credentials)
    if authority is not None:
        _bind_authority(request, authority)
        return

    raise _not_signed_in(request)


async def authenticate_programmer_request(request: Request) -> None:
    """Apply canonical Programmer authentication before parsing a request body."""
    await require_programmer_auth(request, credentials=await _basic(request))


async def authenticate_claimed_request(request: Request) -> None:
    """Require the configured credential before parsing a code-writing body."""
    credentials = await _basic(request)
    await require_programmer_auth(request, credentials=credentials)
    await require_claimed_auth(request, credentials=credentials)


async def authenticate_local_or_programmer_request(request: Request) -> None:
    """Apply the existing local-console/network guard before body parsing."""
    await require_local_or_programmer_auth(request, credentials=await _basic(request))


def _decode_basic_header(header_value: str) -> tuple[str, str] | None:
    """Decode an `Authorization: Basic <base64>` header value to (user, pass).

    Returns None if the header isn't Basic auth or is malformed. Used by
    `check_ws_auth` so a browser's cached HTTP Basic credentials authenticate
    the WebSocket handshake automatically.
    """
    if not header_value:
        return None
    parts = header_value.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "basic":
        return None
    try:
        decoded = base64.b64decode(parts[1], validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    if ":" not in decoded:
        return None
    user, password = decoded.split(":", 1)
    return user, password


def check_ws_auth(query_params: dict, headers: dict, cloud_secret: str = "") -> bool:
    """Check WebSocket authentication from headers or subprotocol.

    Checks (in priority order):
    0. A live cloud-authorized session, when the caller passed one. The secret
       comes from ``request_origin.cloud_session_secret(ws)``, which is the
       only place that reads the socket peer. The Programmer is not usable
       without its WebSocket, so a session that authenticates over REST and
       then fails here would load the IDE and show it empty.
    1. A session token: ``Authorization: Bearer`` (programmatic clients that
       can set headers), or the ``auth.bearer.<token>`` subprotocol (the
       Programmer SPA's channel).
    2. The X-API-Key header (best for programmatic access).
    3. HTTP Basic in ``Authorization`` (browsers send this when cached HTTP
       Basic credentials exist for the origin).
    4. ``auth.<value>`` / ``auth.b64.<value>`` subprotocols carrying a password
       or an API key: the browser-safe channel for clients that can't set
       arbitrary headers.

    Session tokens come first because they are unguessable and cheap to check.
    A password check is a slow derivation, and through `authenticate_websocket`
    every wrong password or key spends from the caller's brute-force budget.

    Returns True if auth passes or is not required.
    """
    scope = {"type": "websocket", "headers": [
        (str(k).lower().encode("latin-1"), str(v).encode("latin-1")) for k, v in headers.items()
    ]}
    return websocket_authority(HTTPConnection(scope), cloud_secret) is not None


@dataclass
class _Guesses:
    """The passwords and keys a socket presents: the brute-force budget they
    spend from (``meter``), the kind that signed it in, and each kind checked
    and found wrong before that, for the log file's sign-in record."""

    meter: GuessMeter = UNMETERED
    accepted: str = ""
    wrong: list[str] = field(default_factory=list)


def websocket_authority(
    conn: HTTPConnection, cloud_secret: str = "", *,
    refresh_session: bool = True, guesses: _Guesses | None = None,
) -> Callable[[], bool] | None:
    """Retain the canonical WebSocket grant without renewing it during polling.

    ``guesses.meter`` is the caller's brute-force budget: every password or
    key presented is checked only while the budget lasts, and a wrong one
    spends from it, so a handshake carries no more guesses than the strict
    rate allows however many credentials it offers.
    """
    if _is_cloud_session(cloud_secret):
        return lambda: _is_cloud_session(cloud_secret)

    pw = _get_password()
    api_key = _get_api_key()

    if not pw and not api_key:
        return _anonymous_grant(conn)

    headers = dict(conn.headers)
    auth_header = headers.get("authorization", "")
    tokens, offered = _offered_credentials(headers)
    bearer = _extract_bearer(auth_header)
    if bearer:
        tokens.insert(0, bearer)
    for token in tokens:
        if _check_session_token(token, refresh=refresh_session):
            return lambda token=token: _check_session_token(token, refresh=False)

    guesses = guesses if guesses is not None else _Guesses()
    for label, guess in _presented_guesses(headers, offered, pw, api_key):
        if guesses.meter.spent():
            return None
        authority, kind = guess()
        if authority is not None:
            guesses.accepted = kind
            return authority
        guesses.wrong.append(label)
        guesses.meter.missed()
    return None


def _offered_credentials(headers: dict) -> tuple[list[str], list[str]]:
    """The ``auth.`` subprotocols a socket offered: (session tokens, the
    passwords or API keys).

    ``auth.b64.<urlsafe-b64>`` carries a value with characters that aren't
    valid in a WebSocket subprotocol token (RFC 6455 restricts subprotocol
    values to HTTP token chars); one that does not decode is dropped.
    """
    tokens: list[str] = []
    offered: list[str] = []
    for proto in headers.get("sec-websocket-protocol", "").split(","):
        proto = proto.strip()
        if not proto.startswith("auth."):
            continue
        value = proto[5:]
        if value.startswith("bearer."):
            tokens.append(value[7:])
            continue
        if value.startswith("b64."):
            value = _decode_offered(value[4:])
        if value:
            offered.append(value)
    return tokens, offered


def _decode_offered(raw: str) -> str:
    try:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return ""


_Grant = tuple[Callable[[], bool] | None, str]


def _presented_guesses(headers: dict, offered: list[str], pw: str, api_key: str):
    """Each password or API key a handshake presents, as (what it is, a check
    returning the grant it earns or None, and the kind that earned it). Only
    what this system could accept is yielded, so a credential of a kind it
    does not have costs nothing and counts as no guess."""
    provided_key = headers.get("x-api-key", "")
    if provided_key and api_key:
        yield security_log.API_KEY, lambda: _key_grant(provided_key)
    decoded = _decode_basic_header(headers.get("authorization", ""))
    if decoded is not None and pw:
        yield security_log.PASSWORD, lambda: _password_grant(*decoded)
    for value in offered:
        yield security_log.PASSWORD_OR_KEY, lambda value=value: _offered_authority(value, pw, api_key)


def _key_grant(provided_key: str) -> _Grant:
    return (_key_authority() if _check_api_key(provided_key) else None), security_log.API_KEY


def _password_grant(user: str, password: str) -> _Grant:
    granted = _check_credentials(user, password)
    return (_password_authority() if granted else None), security_log.PASSWORD


def _offered_authority(value: str, pw: str, api_key: str) -> _Grant:
    """A value offered as ``auth.<value>``, which may be the API key or the
    password. The key first: its check is a cheap digest, so an integration
    that signs in with its key never pays the password's derivation."""
    if api_key and _check_api_key(value):
        return _key_authority(), security_log.API_KEY
    if pw and _check_password(value):
        return _password_authority(), security_log.PASSWORD
    return None, security_log.PASSWORD_OR_KEY


def authenticate_websocket(connection: HTTPConnection, *, allow_cloud_session: bool = False) -> bool:
    """Authenticate a socket and bind its original grant to the connection.

    Every password or key the socket presents is metered against the same
    brute-force counter an HTTP 401 feeds (`middleware/rate_limit.GuessMeter`),
    because no middleware sees a WebSocket handshake. A caller that has spent
    it gets no credential checked and reads as unauthenticated: a Programmer
    socket is refused, a panel still meets the panel gate.
    """
    guesses = _Guesses(meter=GuessMeter(connection))
    authority = websocket_authority(
        connection,
        cloud_session_secret(connection) if allow_cloud_session else "",
        guesses=guesses,
    )
    if authority is None:
        security_log.sign_in_failed(connection, security_log.WEBSOCKET, guesses.wrong)
        return False
    if guesses.accepted:
        security_log.signed_in(connection, security_log.WEBSOCKET, guesses.accepted)
    _bind_authority(connection, authority)
    return True


def get_ws_auth_subprotocol(headers: dict) -> str | None:
    """Extract the auth subprotocol from WebSocket headers, if present.

    Returns the exact subprotocol token the client sent (not a shortened
    form) so it can be echoed back via ws.accept(subprotocol=...). Per
    RFC 6455, the server MUST select a subprotocol from the client's list;
    returning anything else causes the browser to fail the handshake.
    """
    ws_protocols = headers.get("sec-websocket-protocol", "")
    for proto in ws_protocols.split(","):
        proto = proto.strip()
        if proto.startswith("auth."):
            return proto
    return None
