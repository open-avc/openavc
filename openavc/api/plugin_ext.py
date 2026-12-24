"""Plugin-registered HTTP routers and their authentication.

A plugin calls ``api.register_router(router)`` during ``start()``; the engine
mounts that router under ``/api/plugins/{plugin_id}/ext/*`` after the plugin
starts and removes it on stop.

Routes are guarded by :func:`require_plugin_access`, which passes when **any**
of these hold:

1. Auth is not configured (open instance) — matches the rest of the platform.
2. Normal programmer auth succeeds (HTTP Basic / X-API-Key) — used by the
   Programmer IDE and server-side callers.
3. A valid, plugin-scoped token is presented — used by the plugin's sandboxed
   panel iframe, which (confirmed cross-browser) cannot attach programmer
   credentials to its own ``fetch`` but can attach a token the platform injects
   into ``openavc:init``.

The full token is a stateless HMAC over ``plugin_id`` + expiry. The key is an
in-memory per-process secret mixed with a digest of the current admin
credentials, so a restart ends every token and a programmer password /
API-key / username change ends every full token minted before it. It is
scoped to one ``plugin_id`` so a token minted for plugin A can't reach plugin
B's routes.

A panel-scoped token (``mint_panel_token``) opens only the paths the plugin
declared panel-reachable, and is bound to how the panel got in (its approved
device, the open mode, the console or a cloud tunnel). Every use asks the panel
gate whether that still holds (``panel_access.still_admits``), so revoking a
panel, or switching Panel access to approved panels only, ends its token at
the next request instead of when it expires.

When each token ends follows one rule: when what it was minted on ends. A full
token is minted on the programmer credentials, so changing them ends it. A
panel token is minted on the panel's admission, with no credential, so its key
leaves the credentials out: the same panel would mint a new one at once with
no password, and a password change would only drop wall-panel media.

Nothing sensitive lands on disk: the secret is never persisted, and because
the token can also ride the ``_plugin_token`` query param (for iframe contexts
that can't set a request header), :func:`install_server_log_redaction` strips
that value from what uvicorn logs so it never reaches the log file.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
from typing import TYPE_CHECKING

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBasicCredentials
from starlette.routing import WebSocketRoute

from openavc.api import auth as _auth
from openavc.api.host_policy import (
    EndpointPolicy, admitted_category, application_policy, bind_request_authority, include_policy_router,
    reachable_routes,
)
from openavc.core.host_policy import HostCategory, HostPolicyDenied
from openavc.core.panel_transfer import TRANSFER_QUERY
from openavc.core.pattern_index import matches
from openavc.core.plugin_config import plugin_name
from openavc.middleware import rate_limit as _rate_limit
from openavc.utils.log_redaction import SecretRedactionFilter
from openavc.utils.logger import get_logger
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import text_as

if TYPE_CHECKING:
    from starlette.requests import HTTPConnection

    from openavc.api.panel_access import Admission

log = get_logger(__name__)

# Header (preferred) and query-param (fallback for contexts that can't set
# headers) the iframe uses to present its plugin token.
PLUGIN_TOKEN_HEADER = "x-openavc-plugin-token"
PLUGIN_TOKEN_QUERY = "_plugin_token"

_DEFAULT_TTL_SECONDS = 12 * 3600
# Per-process secret: regenerated each start, never written to disk. Panels
# re-fetch a token whenever they (re)init a plugin iframe, so rotation on
# restart is transparent.
_SECRET = secrets.token_bytes(32)

# The one Basic reader, imported rather than built here: a locally-made
# `HTTPBasic` decodes ASCII, so a password with an accent in it reached this
# door as no credentials at all.
_basic = _auth._basic


# ---------------------------------------------------------------------------
# Access-log redaction
# ---------------------------------------------------------------------------
# The plugin token is accepted as a query param for iframe contexts that can't
# set a request header (see the module docstring / plugin-dev-guide). uvicorn's
# access logger records the full request path including the query string, and
# its error logger the same of a WebSocket being opened; both persist to the log
# file, so the token would land on disk verbatim. Redact its value in the
# record while leaving the query-param delivery path itself working.
# A panel transfer code (core/panel_transfer.py) is one-time and short-lived,
# and stays out of the log all the same.
_REDACTED_QUERY_PARAMS = (PLUGIN_TOKEN_QUERY, TRANSFER_QUERY)
_REDACT_RE = re.compile(
    r"([?&](?:" + "|".join(re.escape(p) for p in _REDACTED_QUERY_PARAMS) + r")=)[^&\s]*"
)


def _redact_query_secrets(path: str) -> str:
    """Replace sensitive query-param values in a request path with ``REDACTED``."""
    return _REDACT_RE.sub(r"\1REDACTED", path)


class _AccessLogRedactionFilter(logging.Filter):
    """Redact sensitive query-param values, and every secret this system
    holds, from uvicorn access-log records.

    uvicorn emits each access line with ``record.args`` of
    ``(client_addr, method, full_path, http_version, status_code)``, where
    ``full_path`` carries the raw query string. Rewrite that arg in place so a
    token presented via the ``_plugin_token`` query param never reaches the
    log file.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            redacted = text_as(Exit.LOG, _redact_query_secrets(args[2]))
            if redacted != args[2]:
                record.args = (*args[:2], redacted, *args[3:])
        return True


class _SocketAddressRedactionFilter(logging.Filter):
    """The same for the address of a WebSocket, which uvicorn's error logger
    writes as it opens or is refused: any text in ``record.args``."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _redact_query_secrets(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


# Each of uvicorn's loggers writes its own records: a request's line; a
# WebSocket opening, and an error with its traceback.
_SERVER_LOG_FILTERS: tuple[tuple[str, type[logging.Filter]], ...] = (
    ("uvicorn.access", _AccessLogRedactionFilter),
    ("uvicorn.error", _SocketAddressRedactionFilter),
    ("uvicorn.error", SecretRedactionFilter),
)


def install_server_log_redaction() -> None:
    """Attach the masking to the loggers uvicorn writes through.

    Idempotent — safe to call on every startup.
    """
    for name, kind in _SERVER_LOG_FILTERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, kind) for f in logger.filters):
            logger.addFilter(kind())


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def auth_required() -> bool:
    """True when the instance has any auth configured (password or API key)."""
    return bool(_auth._get_password() or _auth._get_api_key())


def _plugin_signing_key() -> bytes:
    """HMAC key for plugin tokens: the per-process secret bound to the current
    admin credentials.

    Deriving the key from the live credentials means a password / API-key /
    username change invalidates every previously-minted plugin token — mint and
    verify both key off whatever credentials are configured at call time, so no
    explicit revocation bookkeeping is needed on the password-change path.

    Guest and panel tokens deliberately do NOT use this key (they stay on the
    bare ``_SECRET``): a guest token is minted on a plugin-defined check (a
    join code, a PIN) and a panel token on the panel gate's admission, neither
    on the programmer credentials, so a programmer password change must not
    evict live guest sessions or wall-panel media.
    """
    cred = (
        f"{_auth._get_username()}\x00{_auth._get_password()}\x00{_auth._get_api_key()}"
    ).encode("utf-8")
    return hmac.new(_SECRET, cred, hashlib.sha256).digest()


def mint_plugin_token(plugin_id: str, ttl: int = _DEFAULT_TTL_SECONDS) -> tuple[str, int]:
    """Mint a plugin-scoped token. Returns (token, expires_at_unix)."""
    expires_at = int(time.time()) + ttl
    msg = f"{plugin_id}:{expires_at}".encode("utf-8")
    sig = hmac.new(_plugin_signing_key(), msg, hashlib.sha256).digest()
    return f"{_b64(msg)}.{_b64(sig)}", expires_at


def verify_plugin_token(token: str, plugin_id: str) -> bool:
    """Validate a token's signature, scope (plugin_id), and expiry."""
    try:
        msg_b64, sig_b64 = token.split(".", 1)
        msg = _unb64(msg_b64)
        sig = _unb64(sig_b64)
    except (ValueError, TypeError):  # binascii.Error subclasses ValueError
        return False
    expected = hmac.new(_plugin_signing_key(), msg, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        token_id, exp_str = msg.decode("utf-8").rsplit(":", 1)
        expires_at = int(exp_str)
    except (ValueError, UnicodeDecodeError):
        return False
    if token_id != plugin_id:
        return False
    return expires_at >= int(time.time())


# ---------------------------------------------------------------------------
# Guest tokens
# ---------------------------------------------------------------------------
# A second token family for the guest routes: a plugin exchanges its own
# credential check (a join code, a PIN) for a token bound to (plugin_id,
# scope), where the scope string is plugin-defined — per session, per
# resource, per claimed name — so one guest's token can't act as another's.
# Same in-memory per-process secret as the plugin tokens (nothing on disk;
# every token dies on restart), domain-separated by the "guest:" message
# prefix so the two families can never verify as each other.

_GUEST_TOKEN_PREFIX = "guest"
_DEFAULT_GUEST_TTL_SECONDS = 3600


def mint_guest_token(
    plugin_id: str, scope: str, ttl: int = _DEFAULT_GUEST_TTL_SECONDS
) -> tuple[str, int]:
    """Mint a guest token bound to (plugin_id, scope). Returns (token, expires_at)."""
    if not scope or not isinstance(scope, str):
        raise ValueError("Guest token scope must be a non-empty string")
    expires_at = int(time.time()) + int(ttl)
    msg = f"{_GUEST_TOKEN_PREFIX}:{plugin_id}:{scope}:{expires_at}".encode("utf-8")
    sig = hmac.new(_SECRET, msg, hashlib.sha256).digest()
    return f"{_b64(msg)}.{_b64(sig)}", expires_at


def verify_guest_token(token: str, plugin_id: str, scope: str) -> bool:
    """Validate a guest token's signature, (plugin_id, scope) binding, and expiry."""
    try:
        msg_b64, sig_b64 = token.split(".", 1)
        msg = _unb64(msg_b64)
        sig = _unb64(sig_b64)
    except (ValueError, TypeError):  # binascii.Error subclasses ValueError
        return False
    expected = hmac.new(_SECRET, msg, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        head, exp_str = msg.decode("utf-8").rsplit(":", 1)
        expires_at = int(exp_str)
    except (ValueError, UnicodeDecodeError):
        return False
    # Exact-match the whole binding head rather than parsing fields out of it:
    # the scope is plugin-defined and may itself contain ":" separators.
    if head != f"{_GUEST_TOKEN_PREFIX}:{plugin_id}:{scope}":
        return False
    return expires_at >= int(time.time())


# ---------------------------------------------------------------------------
# Panel tokens + panel-reachable ext paths
# ---------------------------------------------------------------------------
# A third token family so a STANDALONE room panel (wall tablet, kiosk, panel
# app — it holds no programmer credential; the panel gate admits it) can reach
# the plugin ext routes its panel elements need on a claimed instance, without
# downgrading the rest of the plugin's ext surface: the token only passes the
# guard for routes the plugin explicitly declared panel-reachable via
# ``register_router(panel_paths=...)``. CRUD/admin ext routes stay
# programmer-only. The token is minted only for a panel the gate admits
# (``api/plugins.py`` ext-token); a panel still waiting for approval gets none.
#
# Panel tokens sign with the bare per-process ``_SECRET`` (like guest tokens,
# domain-separated by the "panel:" prefix), never the credential-bound key:
# the panel gate admits a panel without a credential, so a password change
# would end nothing the panel could not mint again at once, and would only
# drop wall-panel media. What ends one is its panel's admission ending
# (``verify_panel_token`` asks the gate on every use) or a restart; panels
# re-fetch per iframe init and can be re-inited via ``openavc:request-init``.

_PANEL_TOKEN_PREFIX = "panel"

# Methods a panel-path pattern may scope to.
_PANEL_PATH_METHODS = {
    "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS",
}

# plugin_id -> ((method_or_None, path_glob), ...) for running plugins that
# declared panel-reachable ext paths. Maintained by mount/unmount.
_panel_reachable: dict[str, tuple[tuple[str | None, str], ...]] = {}


def mint_panel_token(
    plugin_id: str, admission: Admission, ttl: int = _DEFAULT_TTL_SECONDS,
) -> tuple[str, int]:
    """Mint a panel-scoped token for one plugin, bound to how the panel got
    in (``admission``, from the panel gate). Returns (token, expires_at)."""
    expires_at = int(time.time()) + int(ttl)
    device = admission.device_id or "-"
    msg = f"{_PANEL_TOKEN_PREFIX}:{plugin_id}:{admission.kind}:{device}:{expires_at}".encode("utf-8")
    sig = hmac.new(_SECRET, msg, hashlib.sha256).digest()
    return f"{_b64(msg)}.{_b64(sig)}", expires_at


def verify_panel_token(token: str, plugin_id: str, conn: HTTPConnection) -> bool:
    """Validate a panel token's signature, plugin binding and expiry, and that
    the admission it was minted on still holds for ``conn``
    (``panel_access.still_admits``): a revoked panel's token stops at its next
    request."""
    from openavc.api.panel_access import Admission, still_admits

    try:
        msg_b64, sig_b64 = token.split(".", 1)
        msg = _unb64(msg_b64)
        sig = _unb64(sig_b64)
    except (ValueError, TypeError):  # binascii.Error subclasses ValueError
        return False
    expected = hmac.new(_SECRET, msg, hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        return False
    try:
        head, exp_str = msg.decode("utf-8").rsplit(":", 1)
        expires_at = int(exp_str)
        prefix, kind, device = head.rsplit(":", 2)
    except (ValueError, UnicodeDecodeError):
        return False
    if prefix != f"{_PANEL_TOKEN_PREFIX}:{plugin_id}" or expires_at < int(time.time()):
        return False
    return still_admits(conn, Admission(True, kind, None if device == "-" else device))


def parse_panel_paths(panel_paths) -> tuple[tuple[str | None, str], ...]:
    """Validate + normalize ``panel_paths`` entries into (method, glob) pairs.

    Each entry is ``"/path/glob"`` (any method) or ``"METHOD /path/glob"``.
    Globs are matched (``pattern_index.matches``) against the route path relative to the
    ``/ext`` mount (``*`` crosses ``/``, so ``/whep/*`` covers every depth).
    Raises ValueError on a malformed entry — plugin authors should fail loudly
    at registration, not silently expose nothing.
    """
    if not isinstance(panel_paths, (list, tuple)):
        raise ValueError("panel_paths must be a list of path patterns")
    parsed: list[tuple[str | None, str]] = []
    for raw in panel_paths:
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError(f"panel_paths entry must be a non-empty string, got {raw!r}")
        entry = raw.strip()
        method: str | None = None
        if " " in entry:
            method_part, _, path_part = entry.partition(" ")
            method = method_part.upper()
            if method not in _PANEL_PATH_METHODS:
                raise ValueError(
                    f"panel_paths entry {raw!r}: unknown HTTP method '{method_part}'"
                )
            entry = path_part.strip()
        if not entry.startswith("/"):
            entry = "/" + entry
        parsed.append((method, entry))
    return tuple(parsed)


def refuse_websocket_routes(router) -> None:
    """Raise for a router holding a WebSocket route, naming each one.

    A signed-in (``/ext``) address carries HTTP requests only: a browser cannot
    put the plugin's token in a WebSocket's headers, so nothing here can tell
    who is connecting. Said where the author registers it, since a route that
    was mounted would refuse every connection.
    """
    paths = [view.path for route, view in reachable_routes(router.routes) if isinstance(route, WebSocketRoute)]
    if not paths:
        return
    named = ", ".join(repr(path) for path in paths)
    raise ValueError(
        f"register_router takes HTTP routes only, and this router has a WebSocket route: {named}. "
        "Put it on a router of its own and register that with register_guest_router "
        "(the guest_endpoints capability), where the route checks who is connecting."
    )


def has_panel_paths(plugin_id: str) -> bool:
    """True when a running plugin declared panel-reachable ext paths."""
    return bool(_panel_reachable.get(plugin_id))


def panel_path_allowed(plugin_id: str, method: str, path_suffix: str) -> bool:
    """True when ``method path_suffix`` matches a declared panel pattern."""
    for pat_method, pat_path in _panel_reachable.get(plugin_id, ()):
        if pat_method is not None and pat_method != method.upper():
            continue
        if matches(path_suffix, pat_path):
            return True
    return False


def _ext_path_suffix(plugin_id: str, full_path: str) -> str:
    """The request path relative to the plugin's ``/ext`` mount.

    Located by marker rather than a fixed slice so a reverse-proxy / tunnel
    prefix ahead of ``/api`` doesn't break matching.
    """
    marker = _ext_prefix(plugin_id)
    idx = full_path.find(marker)
    suffix = full_path[idx + len(marker):] if idx >= 0 else full_path
    return suffix or "/"


def _plugin_access_authority(request: Request, credentials, plugin_id: str, *, refresh_session=True):
    """Authenticate a plugin request and retain its actual credential grant."""
    authority = _auth.programmer_authority(request, credentials, refresh_session=refresh_session)
    if authority is not None:
        return HostCategory.PROGRAMMER, authority
    token = request.headers.get(PLUGIN_TOKEN_HEADER) or request.query_params.get(PLUGIN_TOKEN_QUERY, "")
    if token and verify_plugin_token(token, plugin_id):
        return HostCategory.PROGRAMMER, lambda: verify_plugin_token(token, plugin_id)
    def panel_authority():
        return bool(token and verify_panel_token(token, plugin_id, request)
                    and panel_path_allowed(plugin_id, request.method,
                                           _ext_path_suffix(plugin_id, request.url.path)))
    if panel_authority():
        return HostCategory.PANEL, panel_authority
    return None


def _plugin_access_category(request: Request, credentials, plugin_id: str) -> HostCategory | None:
    # Category resolution runs during background lifetime checks, not client use.
    access = _plugin_access_authority(request, credentials, plugin_id, refresh_session=False)
    return access[0] if access is not None else None


def require_plugin_access(plugin_id: str):
    """Build a FastAPI dependency guarding one plugin's ``/ext/*`` routes."""

    async def _dependency(
        request: Request,
        credentials: HTTPBasicCredentials | None = Depends(_basic),
    ) -> None:
        access = _plugin_access_authority(request, credentials, plugin_id)
        if access is not None:
            bind_request_authority(request, access[1])
            return
        # No WWW-Authenticate challenge: the only browser-usable auth here is the
        # injected token, not HTTP Basic, so advertising a Basic challenge would
        # only make the browser pop its native dialog inside an unauthenticated
        # panel's plugin iframe. A plain 401 is handled in JS.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    return _dependency


_interface_generations: dict[tuple[str, str], object] = {}


def _plugin_host_policy(plugin_id: str, generation: object) -> EndpointPolicy:
    """Bind host access to this registration's plugin and canonical tokens."""
    guard = require_plugin_access(plugin_id)

    async def authenticate(request):
        credentials = _auth.basic_credentials(request)
        await guard(request, credentials=credentials)

    def category(scope):
        if _interface_generations.get(("ext", plugin_id)) is not generation:
            raise HostPolicyDenied("This plugin registration has stopped")
        admitted = admitted_category(scope)
        if admitted is not None:
            return admitted
        request = Request(scope)
        authorized = _plugin_access_category(request, _auth.basic_credentials(request), plugin_id)
        if authorized is not None:
            return authorized
        token = request.headers.get(PLUGIN_TOKEN_HEADER) or request.query_params.get(PLUGIN_TOKEN_QUERY, "")
        panel_path = panel_path_allowed(plugin_id, request.method, _ext_path_suffix(plugin_id, request.url.path))
        if token and verify_panel_token(token, plugin_id, request):
            if panel_path or not application_policy(scope).snapshot().panel_enabled:
                return HostCategory.PANEL
            # An enabled Programmer surface preserves the canonical 401 for a
            # panel token used outside its declared methods/paths.
            return HostCategory.PROGRAMMER
        # Missing/invalid credentials still reach the canonical 401 when the
        # corresponding surface is available. This never authenticates them.
        return HostCategory.RENDER if panel_path else HostCategory.PROGRAMMER

    return EndpointPolicy(category, authenticate)


def _guest_host_policy(plugin_id: str) -> EndpointPolicy:
    generation = _interface_generations[("guest", plugin_id)]

    def category(scope):
        if _interface_generations.get(("guest", plugin_id)) is not generation:
            raise HostPolicyDenied("This plugin registration has stopped")
        return HostCategory.RUNTIME

    return EndpointPolicy(category)


def _ext_prefix(plugin_id: str) -> str:
    return f"/api/plugins/{plugin_id}/ext"


def _mark_interface_routes(app, previous, plugin_id, surface):
    # Mark the actual mounted route objects, including short guest aliases.
    # A URL resembling a plugin path is not an authority declaration.
    for route in app.router.routes:
        if id(route) not in previous:
            route._sdk_plugin_surface = (surface, plugin_id)


def mount_plugin_router(
    app, plugin_id: str, router, panel_paths=None, media_paths=None,
) -> None:
    """Mount a plugin's APIRouter under ``/api/plugins/{id}/ext/*`` (idempotent).

    ``panel_paths``: optional patterns (see :func:`parse_panel_paths`) marking
    routes reachable with a panel token from a standalone room panel (one the
    panel gate admits; it holds no programmer credential) on a claimed
    instance.

    ``media_paths``: optional patterns, same shape, marking routes that
    carry a continuous media stream and so belong on the rate limiter's
    media tier rather than its standard one. Answers a different question
    from ``panel_paths`` -- who may reach it, versus how much of it is
    normal -- so the two lists are separate even where they name the same
    routes.
    """
    prefix = _ext_prefix(plugin_id)
    # Checked before touching the app, so a refusal leaves nothing half mounted.
    refuse_websocket_routes(router)
    parsed_panel = parse_panel_paths(panel_paths) if panel_paths else ()
    parsed_media = parse_panel_paths(media_paths) if media_paths else ()
    # Drop any previously-mounted routes for this plugin first so a
    # stop→start (e.g. config change) doesn't leave stale duplicates.
    unmount_plugin_router(app, plugin_id)
    generation = object()
    _interface_generations[("ext", plugin_id)] = generation
    previous = {id(route) for route in app.router.routes}
    include_policy_router(
        app,
        router,
        _plugin_host_policy(plugin_id, generation),
        prefix=prefix,
        dependencies=[Depends(require_plugin_access(plugin_id))],
    )
    _mark_interface_routes(app, previous, plugin_id, "ext")
    if parsed_media:
        _rate_limit.register_media_patterns(prefix, parsed_media)
    if parsed_panel:
        _panel_reachable[plugin_id] = parsed_panel
        log.info(
            "Mounted plugin '%s' HTTP router at %s/* (%d panel-reachable pattern(s))",
            plugin_id, prefix, len(parsed_panel),
        )
    else:
        log.info("Mounted plugin '%s' HTTP router at %s/*", plugin_id, prefix)


def unmount_plugin_router(app, plugin_id: str) -> None:
    """Remove all routes previously mounted under this plugin's ``/ext`` prefix."""
    _interface_generations.pop(("ext", plugin_id), None)
    _panel_reachable.pop(plugin_id, None)
    _rate_limit.unregister_media_patterns(_ext_prefix(plugin_id))
    _unmount_prefix(app, plugin_id, _ext_prefix(plugin_id))


def _guest_prefix(plugin_id: str) -> str:
    return f"/api/plugins/{plugin_id}/guest"


def mount_plugin_guest_router(
    app, plugin_id: str, router, alias: str | None = None
) -> str | None:
    """Mount a plugin's guest APIRouter under ``/api/plugins/{id}/guest/*``.

    Idempotent, like :func:`mount_plugin_router`. Deliberately mounted with
    **no** auth dependency: guest routes serve devices that have no OpenAVC
    login (a guest laptop, an unattended receiver box), the same posture as
    the platform's own open routes (``/pair``, ``/setup``). The plugin gates
    these routes itself; registration requires the ``guest_endpoints``
    capability, checked in ``PluginAPI.register_guest_router``.

    ``alias`` (PLUGIN_INFO ``guest_alias``, loader-validated) additionally
    mounts the same router at the top-level ``/<alias>/*`` so humans get a
    short typed URL. The alias mount is best-effort: on a collision the
    canonical ``/api/plugins/{id}/guest/*`` mount still stands, and the
    sentence returned says so for the plugin's card (the loader keeps it as
    the plugin's problem record). None when there is nothing to say.
    """
    prefix = _guest_prefix(plugin_id)
    unmount_plugin_guest_router(app, plugin_id)
    _interface_generations[("guest", plugin_id)] = object()
    previous = {id(route) for route in app.router.routes}
    include_policy_router(app, router, _guest_host_policy(plugin_id), prefix=prefix)
    _mark_interface_routes(app, previous, plugin_id, "guest")
    log.info("Mounted plugin '%s' guest HTTP router at %s/*", plugin_id, prefix)
    if alias:
        return _mount_guest_alias(app, plugin_id, router, alias)
    return None


def unmount_plugin_guest_router(app, plugin_id: str) -> None:
    """Remove this plugin's ``/guest`` routes and any top-level alias mount."""
    _interface_generations.pop(("guest", plugin_id), None)
    _unmount_prefix(app, plugin_id, _guest_prefix(plugin_id))
    for alias, owner in list(_active_aliases.items()):
        if owner == plugin_id:
            _unmount_prefix(app, plugin_id, f"/{alias}")
            _active_aliases.pop(alias, None)
            _rate_limit.unregister_standard_prefix(f"/{alias}")


# Active top-level aliases: alias -> owning plugin_id. Runtime uniqueness —
# the loader's static validation can't see which other plugin is running.
_active_aliases: dict[str, str] = {}


def _mount_guest_alias(app, plugin_id: str, router, alias: str) -> str | None:
    """Mount ``router`` at ``/<alias>/*`` if nothing else owns that path;
    when something does, the sentence for the plugin's card instead.

    Two runtime checks on top of the loader's static validation (charset,
    reserved platform names, capability): another running plugin may already
    hold the alias, and the app may carry a live route whose first path
    segment matches (a platform surface the reserved list didn't anticipate).
    The alias prefix is registered with the rate limiter so guest traffic
    outside ``/api/`` still classifies as the standard tier — without that,
    non-``/api/`` paths skip rate limiting entirely, including the 401
    brute-force accounting that guest credential checks rely on.
    """
    claimed_by = _active_aliases.get(alias)
    if claimed_by and claimed_by != plugin_id:
        log.error(
            "Guest alias '/%s' for plugin '%s' is already claimed by plugin '%s'; "
            "alias not mounted (canonical /api/plugins/%s/guest/* routes still work)",
            alias, plugin_id, claimed_by, plugin_id,
        )
        return _alias_held_by_plugin(plugin_id, alias, claimed_by)
    for _route, view in reachable_routes(app.routes):
        first_segment = (getattr(view, "path", None) or "").lstrip("/").split("/", 1)[0]
        if first_segment == alias:
            log.error(
                "Guest alias '/%s' for plugin '%s' collides with an existing route "
                "(%s); alias not mounted",
                alias, plugin_id, getattr(view, "path", "?"),
            )
            return _alias_held_by_server(plugin_id, alias)
    previous = {id(route) for route in app.router.routes}
    include_policy_router(app, router, _guest_host_policy(plugin_id), prefix=f"/{alias}")
    _mark_interface_routes(app, previous, plugin_id, "guest")
    _active_aliases[alias] = plugin_id
    _rate_limit.register_standard_prefix(f"/{alias}")
    log.info("Mounted plugin '%s' guest alias at /%s/*", plugin_id, alias)
    return None


def _alias_held_by_plugin(plugin_id: str, alias: str, holder: str) -> str:
    """The card's sentence for an alias another running plugin mounted first.
    Worded for the moment this plugin started, so it stays true after the
    holder stops (the alias is not handed over until this plugin restarts)."""
    holder_name = plugin_name(holder)
    return (
        f"The short guest address /{alias} is not set up: the plugin "
        f"{holder_name} already had it when this plugin started. Guests can use "
        f"{_guest_prefix(plugin_id)} instead. To move /{alias} to this plugin, "
        f"disable {holder_name}, then disable and enable this plugin."
    )


def _alias_held_by_server(plugin_id: str, alias: str) -> str:
    """The card's sentence for an alias the server's own routes already use."""
    return (
        f"The short guest address /{alias} is not set up: this server already "
        f"uses /{alias}. Guests can use {_guest_prefix(plugin_id)} instead."
    )


def _unmount_prefix(app, plugin_id: str, prefix: str) -> None:
    # Match on a path-segment boundary: a short alias prefix like "/present"
    # must not sweep an unrelated "/presentation" route.
    def _under(path: str) -> bool:
        return path == prefix or path.startswith(prefix + "/")

    routes = app.router.routes
    keep = [r for r in routes if not _under(getattr(r, "path", ""))]
    removed = len(routes) - len(keep)
    if removed:
        routes[:] = keep
        app.openapi_schema = None  # rebuilt without these routes on its next read
        log.info("Unmounted %d route(s) for plugin '%s' at %s/*", removed, plugin_id, prefix)
