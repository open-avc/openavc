"""
Per-IP rate limiting middleware for the OpenAVC core server.

Four tiers based on request path:
- Open:     high limit for status/health endpoints (default 120/min)
- Standard: moderate limit for general API routes   (default 60/min)
- Control:  high limit for authenticated commissioning ops (default 120/min) —
            device commands/tests, discovery, driver install, project save.
            These are hot paths during normal commissioning from a remote
            Programmer (a volume ramp alone can fire many commands), so they
            must not share the strict security budget. Every route here
            requires programmer auth, and 401s feed the brute-force counter
            instead of the tier window, so the higher budget is only
            reachable with valid credentials.
- Strict:   low limit for security-sensitive ops     (default 10/min) —
            login, cloud pairing, backup restore.
- Media:    a continuous stream of small GETs (default 3000/min) — a
            plugin route carrying video. Opted into per route by the
            plugin that owns it (`register_router(media_paths=...)`),
            never by path shape, so no route gets the large budget
            without somebody saying it should.

Auth failures (401 responses) feed a dedicated brute-force counter that is
checked on every request at the strict rate, regardless of the endpoint's tier
— so credential probing is throttled even against a standard-tier protected
endpoint, and even when auth is opt-in. A wrong password or API key on a page
that answers anyone feeds it too (`count_wrong_credential`), once per request. A wrong password or API key at a
WebSocket handshake feeds the same counter and is refused by it (`GuessMeter`),
though no WebSocket passes through this middleware.

The counter belongs to the credential check, not to the path: `api/auth.py`
asks `may_check_credential` before it compares a password or a key and counts a
wrong one before anything else runs, so a path this middleware passes over
(`/simulator/api/`) is held to it, and guesses sent together cannot all be
checked before the first is counted. A request spends its tier's window as it is
let in, for the same reason.

Disabled entirely with OPENAVC_RATE_LIMIT_ENABLED=false.
"""

import json
import math
import time
from collections import deque

from starlette.requests import HTTPConnection, Request
from starlette.responses import Response
from starlette.types import Message

from openavc import config
from openavc.core.pattern_index import matches
from openavc.middleware.response_layer import OnStart, ResponseLayer
from openavc.utils.logger import get_logger
from openavc.utils.request_origin import (
    LOOPBACK_HOSTS,
    forwarded_client,
    is_tunneled_request,
)

log = get_logger(__name__)

# Bucket key standing in for "arrived over the cloud remote-UI tunnel". Not a
# possible client IP, so it can never collide with a real one.
TUNNEL_BUCKET_KEY = "cloud-tunnel"

WINDOW_SECONDS = 60.0
CLEANUP_INTERVAL = 60.0
STALE_THRESHOLD = 300.0  # 5 minutes

# Paths to skip entirely (static files, WebSocket upgrades, docs).
# /api/push/ is device push traffic (webhooks / GENA NOTIFY): legitimate
# event bursts exceed any human-scale per-minute budget, and a 429 silently
# drops device state (Cisco codecs even deactivate a feedback slot after
# delivery failures). Same trusted-VLAN posture as UDP device control.
_SKIP_PREFIXES = ("/panel", "/programmer", "/docs", "/openapi.json", "/ws", "/isc/ws", "/api/push/")

# The panel's static render path, matched on whole leading SEGMENTS with one
# wildcard for the id in the middle. Exempt from rate limiting entirely, for the
# same reason /api/push/ is: the budget is spent by a machine doing something
# ordinary, and the 429 is silent.
#
# Measured on a real remote tablet: a cold load of a
# realistic seven-page room panel — 46 distinct image assets, two custom
# controls — spends 59 of the standard tier's 60/min, one request short of a
# 429. Loopback is exempt, so a kiosk on the host never sees it and the dev box
# cannot reproduce it; a remote wall tablet is the only place it shows up, and
# the failure is a panel that draws half its tiles with nothing said. Raising
# the tier was the obvious answer and is the wrong one: open is only 120/min,
# and a panel that reaches 59 reaches 120 with a few more sources.
#
# GET (and HEAD) ONLY, which is the whole subtlety. The open serving route and
# an authenticated DELETE share the path shape --
# `/api/projects/{id}/assets/{filename}` is served open and deleted with a
# credential -- so exempting by path alone would hand the delete an unlimited
# budget. Nothing here mints or checks a credential; `/api/plugins/{id}/ext-token`
# is deliberately NOT in this list, and neither is `/api/themes/{id}`, whose
# authenticated `/export` sibling shares its prefix and which costs a panel one
# request per start anyway.
_STATIC_RENDER_FAMILIES = (
    ("api", "projects", "*", "assets"),
    ("api", "projects", "*", "ui"),
    ("api", "plugins", "*", "panel"),
    ("api", "plugins", "*", "files"),
)


def _is_static_render_path(path: str) -> bool:
    """True for a GET of a file under one of the render-path families.

    Requires at least one segment past the family root, so the collection
    endpoints (`/api/projects/X/assets`, which lists, and `/api/projects/X/ui`)
    keep their own budget -- only the per-file reads are exempt.
    """
    segments = [s for s in path.split("/") if s]
    for family in _STATIC_RENDER_FAMILIES:
        if len(segments) <= len(family):
            continue
        if all(pat == "*" or pat == seg for pat, seg in zip(family, segments)):
            return True
    return False

# Open tier paths (high limit, no auth needed). Every entry here is also on the
# unauthenticated open router — tests/test_rate_limit_tiers.py holds that line,
# because an open-tier path that *does* require auth would be handing an
# anonymous caller the larger budget for nothing.
_OPEN_EXACT = {
    "/api/status",
    "/api/health",
    "/api/cloud/status",
    "/api/startup-status",
    "/api/auth/required",
    "/api/setup/status",
    "/api/certificate",
    # A panel waiting for approval polls this every 3 seconds (20/min).
    "/api/panel/access",
}
_OPEN_PREFIXES = ()

# Strict tier POSTs named whole (the classifier's strict block has the rest).
_STRICT_POST_EXACT = {
    "/api/auth/session",
    # A panel lock PIN is six digits and the door is open by necessity, so it
    # is only a lock while guessing costs something.
    "/api/panel/unlock",
    # The admin password typed on a waiting panel. A wrong one is a 401, which
    # feeds the brute-force counter like every other sign-in.
    "/api/panel/access/claim",
    # Start again on a failed start's page: open, and each one a restart.
    "/api/start-again",
}

# Control-tier request families, matched on whole leading path SEGMENTS.
#
# Two things this buys over the substring list it replaces. First, a tier can
# no longer depend on a value *inside* the path: a device action named
# "run_test" used to land in a different bucket than one named "discover",
# purely because the classifier looked for "/test" anywhere in the string.
# Second, a new sibling route inherits the right tier the day it is added —
# `/api/drivers/upload-bundle` spent its whole life in the wrong bucket only
# because it was added after the list naming its two siblings.
#
# Everything under these roots is a commissioning operation: firing a device,
# testing a connection, installing or editing a driver, running a scan. They
# are hot during setup from a remote Programmer, they all require programmer
# auth, and their 401s feed the brute-force counter rather than this window —
# so the higher budget is only ever reachable with valid credentials.
_CONTROL_ROOTS = (
    "/api/devices",             # command, test, send-raw, ir-emit, ir-import,
                                # actions, settings, children, lifecycle
    "/api/discovery",
    "/api/drivers",             # install, upload, upload-bundle, update
    "/api/driver-definitions",
    "/api/python-drivers",
    "/api/isc",                 # send, broadcast, command
    "/api/events",              # emit -- fires automation, like a command does
    "/api/audit",               # a device audit: starts, network check, report
    "/api/command-files",       # a file for a command, a chunk at a time; a
                                # large one through the tunnel is hundreds of
                                # chunks, and the uploader waits out a 429
)


def _under(path: str, root: str) -> bool:
    """True when ``path`` is ``root`` itself or sits beneath it.

    Segment-bounded on purpose: ``/api/drivers`` must not match a future
    ``/api/drivers-export``.
    """
    return path == root or path.startswith(root + "/")

# Media routes, keyed by the mount prefix that owns them, each holding the
# (method, glob) pairs a plugin declared. Registration is the whole gate:
# a path is only ever media because the plugin that serves it said so.
#
# Why a tier rather than an exemption. The static render path is exempt
# because a panel load is a bounded burst that ends; a stream does not end,
# and something has to stop a player that has gone into a loop. So the
# budget is large and finite, and a 429 here means a real fault rather than
# an ordinary viewer.
_media_patterns: dict[str, tuple[tuple[str | None, str], ...]] = {}


def register_media_patterns(prefix: str, patterns) -> None:
    """Classify ``patterns`` under ``prefix`` as the media tier.

    ``patterns`` are (method-or-None, glob) pairs matched against the path
    BELOW the prefix -- the same shape, and the same parser, as the panel
    paths a plugin already declares, so an author writes one kind of thing.
    """
    if patterns:
        _media_patterns[prefix] = tuple(patterns)


def unregister_media_patterns(prefix: str) -> None:
    _media_patterns.pop(prefix, None)


def _is_media_path(method: str, path: str) -> bool:
    for prefix, patterns in _media_patterns.items():
        if not (path == prefix or path.startswith(prefix + "/")):
            continue
        suffix = path[len(prefix):] or "/"
        for pat_method, pat_path in patterns:
            if pat_method is not None and pat_method != method.upper():
                continue
            if matches(suffix, pat_path):
                return True
    return False


# Registered prefixes outside /api/ that classify as the standard tier.
# Plugin guest aliases (api/plugin_ext.py) register here when mounted so
# their traffic is rate-limited and their 401s feed the brute-force counter
# — every other non-/api path is skipped by design.
_extra_standard_prefixes: set[str] = set()


def register_standard_prefix(prefix: str) -> None:
    """Classify paths under ``prefix`` (segment-bounded) as the standard tier."""
    _extra_standard_prefixes.add(prefix)


def unregister_standard_prefix(prefix: str) -> None:
    _extra_standard_prefixes.discard(prefix)


def _classify(method: str, path: str) -> str:
    """Classify a request into a rate-limit tier."""
    # Media first: it is the narrowest classification, so a route a plugin
    # declared must not be answered by a broader rule below. Nothing can be
    # both today -- media is declared through `register_router(media_paths=)`,
    # which covers a plugin's own /ext mount, while a guest alias registers a
    # standard prefix and has no way to declare anything media. This ordering
    # is what keeps the narrowest answer winning if that ever changes.
    if _is_media_path(method, path):
        return "media"
    if any(path == p or path.startswith(p + "/") for p in _extra_standard_prefixes):
        return "standard"
    if any(path.startswith(p) for p in _SKIP_PREFIXES):
        return "skip"
    if method in ("GET", "HEAD") and _is_static_render_path(path):
        return "skip"
    if not path.startswith("/api/"):
        return "skip"

    # Open tier
    if path in _OPEN_EXACT:
        return "open"
    if any(path.startswith(p) for p in _OPEN_PREFIXES):
        return "open"

    # Strict tier: security-sensitive operations
    if method == "POST":
        if path in _STRICT_POST_EXACT:
            return "strict"
        if path.startswith("/api/cloud/"):
            return "strict"
        if path.startswith("/api/backups/") and "/restore" in path:
            return "strict"
        # A passphrase that seals device logins into an export or opens the
        # ones an import brought: each guess costs a slow key derivation.
        if path == "/api/project/export":
            return "strict"
        if path.startswith("/api/library/") and path.endswith(("/export", "/logins")):
            return "strict"

    # Device setup reads the description, children, settings and driver metadata
    # after each write. These protected routes share the commissioning budget;
    # otherwise normal Add/Edit exhausts the unrelated standard read window.
    if path == "/api/project" and method == "PUT":
        return "control"
    roots = ("/api/devices", "/api/discovery", "/api/drivers") if method in ("GET", "HEAD") else _CONTROL_ROOTS
    if any(_under(path, root) for root in roots):
        return "control"

    # Everything else on /api/ is standard
    return "standard"


def _client_key(request: HTTPConnection) -> tuple[str, bool]:
    """The bucket this request is metered in, and whether it is exempt.

    Exempt means the machine's own screen: a loopback peer that neither the
    tunnel nor a proxy delivered.
    """
    # Cloud-tunnel traffic first: it arrives from loopback, so without this it
    # would take the exemption below and get no limit and no brute-force
    # counter at all — an unthrottled channel for guessing the very password
    # it is being asked for. One key for the whole tunnel, not one per caller:
    # everything the cloud forwards is attacker-supplied (including any
    # X-Forwarded-For), so a per-caller key would just be a knob for spreading
    # guesses across buckets. The budget is per-channel by design. The tunnel
    # is one operator driving one browser, and it lands on the same standard
    # and control tiers a remote Programmer on the LAN already lives with, so
    # this is parity with direct remote access rather than a new ceiling.
    if is_tunneled_request(request):
        return TUNNEL_BUCKET_KEY, False
    # The client a proxy names, believed only from a proxy the operator
    # declared (network.trust_forwarded_for, network.trusted_proxies) and read
    # from the right, so a client cannot write itself a new address per
    # request or call itself 127.0.0.1. It keys the bucket and never earns the
    # exemption: "127.0.0.1" from a proxy is the proxy's machine, and a
    # forwarded request is not the console anywhere else either.
    forwarded = forwarded_client(request)
    if forwarded is not None:
        return forwarded, False
    if request.client:
        host = request.client.host
        return host, host in LOOPBACK_HOSTS
    return "unknown", False


class _SlidingWindow:
    __slots__ = ("_timestamps", "_max_count", "_window")

    def __init__(self, max_count: int, window: float = WINDOW_SECONDS) -> None:
        self._timestamps: deque[float] = deque()
        self._max_count = max_count
        self._window = window

    def _prune(self, now: float) -> None:
        cutoff = now - self._window
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()

    def is_exceeded(self, now: float) -> bool:
        self._prune(now)
        return len(self._timestamps) >= self._max_count

    def record(self, now: float) -> None:
        self._timestamps.append(now)

    def take_back(self, recorded: float) -> None:
        """Uncount the request recorded at ``recorded``, if it still counts."""
        try:
            self._timestamps.remove(recorded)
        except ValueError:
            pass  # already out of the window

    def time_until_open(self, now: float) -> float:
        self._prune(now)
        if len(self._timestamps) < self._max_count:
            return 0.0
        return self._timestamps[0] + self._window - now


class _IPBuckets:
    __slots__ = (
        "open", "standard", "control", "strict", "media", "auth_fail", "last_seen",
    )

    def __init__(self) -> None:
        self.open = _SlidingWindow(config.RATE_LIMIT_OPEN_PER_MINUTE)
        self.standard = _SlidingWindow(config.RATE_LIMIT_STANDARD_PER_MINUTE)
        self.control = _SlidingWindow(config.RATE_LIMIT_CONTROL_PER_MINUTE)
        self.strict = _SlidingWindow(config.RATE_LIMIT_STRICT_PER_MINUTE)
        self.media = _SlidingWindow(config.RATE_LIMIT_MEDIA_PER_MINUTE)
        # 401 brute-force counter: the strict rate, but checked on EVERY request
        # regardless of tier. Kept separate from the strict-tier endpoint window
        # so legitimate sensitive-op traffic (which fills ``strict``) doesn't
        # feed the brute-force limit and vice versa.
        self.auth_fail = _SlidingWindow(config.RATE_LIMIT_STRICT_PER_MINUTE)
        self.last_seen = time.monotonic()

    def get_window(self, tier: str) -> _SlidingWindow:
        if tier == "open":
            return self.open
        if tier == "control":
            return self.control
        if tier == "strict":
            return self.strict
        if tier == "media":
            return self.media
        return self.standard


# Module-level state
_ip_buckets: dict[str, _IPBuckets] = {}
_last_cleanup = time.monotonic()
# Dedup log warnings: (ip, tier) -> last_warned_at
_warn_dedup: dict[tuple[str, str], float] = {}


def _cleanup(now: float) -> None:
    global _last_cleanup
    if now - _last_cleanup < CLEANUP_INTERVAL:
        return
    _last_cleanup = now
    stale = [ip for ip, b in _ip_buckets.items() if now - b.last_seen > STALE_THRESHOLD]
    for ip in stale:
        del _ip_buckets[ip]
    stale_warns = [k for k, t in _warn_dedup.items() if now - t > STALE_THRESHOLD]
    for k in stale_warns:
        del _warn_dedup[k]
    if len(_warn_dedup) > 10000:
        oldest = sorted(_warn_dedup, key=_warn_dedup.get)[:5000]  # type: ignore[arg-type]
        for k in oldest:
            del _warn_dedup[k]


def _buckets_for(client: str, now: float) -> _IPBuckets:
    buckets = _ip_buckets.get(client)
    if buckets is None:
        buckets = _IPBuckets()
        _ip_buckets[client] = buckets
    buckets.last_seen = now
    return buckets


class GuessMeter:
    """The brute-force counter, for a credential check the middleware never sees.

    The middleware meters HTTP only: a WebSocket scope never reaches it, and
    ``/ws`` is skipped besides. The WebSocket handshake checks a password or an
    API key all the same, so the door that checks one asks here, against the
    same per-client counter a 401 feeds. One counter, whichever way a guess
    arrives: once a client has spent the strict rate on wrong credentials,
    neither the API nor a socket checks another credential from it until the
    window opens. Refused unchecked, because the check is what costs the box:
    a password check is a deliberately slow, memory-hungry derivation.

    The same client key and exemptions as the middleware (`_client_key`): the
    machine's own screen is never metered, the cloud tunnel is one client, a
    proxy's client is believed only from a declared proxy. Nothing is kept
    until a credential is actually checked, so a panel that presents none
    costs no bucket.
    """

    __slots__ = ("_client", "_path")

    def __init__(self, conn: HTTPConnection | None) -> None:
        self._client: str | None = None
        self._path = ""
        if conn is None or not config.RATE_LIMIT_ENABLED:
            return
        client, exempt = _client_key(conn)
        if not exempt:
            self._client = client
            self._path = conn.url.path

    def _window(self, now: float) -> _SlidingWindow | None:
        if self._client is None:
            return None
        _cleanup(now)
        return _buckets_for(self._client, now).auth_fail

    def spent(self) -> bool:
        """Whether this client may not have another credential checked now."""
        now = time.monotonic()
        window = self._window(now)
        if window is None or not window.is_exceeded(now):
            return False
        _log_limited(self._client, "auth_fail", self._path, now)
        return True

    def wait_seconds(self) -> int:
        """How long until this client may have a credential checked again."""
        now = time.monotonic()
        window = self._window(now)
        return _whole_seconds(window.time_until_open(now) if window is not None else 0.0)

    def missed(self) -> None:
        """A password or key this client presented was checked and was wrong."""
        now = time.monotonic()
        window = self._window(now)
        if window is not None:
            window.record(now)


# For a check with no connection to meter.
UNMETERED = GuessMeter(None)

#: Set on a request whose password or API key was checked and was wrong, once
#: it has spent from the brute-force counter, so its 401 is not counted again.
GUESS_COUNTED = "openavc.rate_limit.guess_counted"


def count_wrong_credential(request: HTTPConnection) -> None:
    """A password or API key on an HTTP request was checked and was wrong.

    Spends from the brute-force counter once for the request, whatever the
    route answers: a page anyone may read (``/api/status``, a panel's check-in)
    checks a credential sent with it and still answers 200, which the
    middleware's 401 count never sees.
    """
    if request.scope.get(GUESS_COUNTED):
        return
    request.scope[GUESS_COUNTED] = True
    GuessMeter(request).missed()


#: Set on a request whose password or API key was left unchecked because its
#: client had spent the brute-force counter: the seconds until it may try again.
GUESS_REFUSED = "openavc.rate_limit.guess_refused"

TOO_MANY_REQUESTS = "Too many requests. Try again in a few seconds."


def may_check_credential(request: HTTPConnection) -> bool:
    """Whether the password or API key on this request may be checked now.

    Asked by every HTTP door right before it compares one, with nothing
    awaited between this, the check and ``count_wrong_credential``, so of any
    number of guesses sent together only the strict rate is ever checked. A
    refused one is left on the request (``unchecked_guess_wait``), so the door
    can say to wait rather than that the password is wrong.
    """
    meter = GuessMeter(request)
    if not meter.spent():
        return True
    request.scope[GUESS_REFUSED] = meter.wait_seconds()
    return False


def unchecked_guess_wait(request: HTTPConnection) -> int | None:
    """The seconds to wait when this request's password or key was not checked
    (``may_check_credential``), else None."""
    return request.scope.get(GUESS_REFUSED)


def _whole_seconds(wait: float) -> int:
    return max(1, int(math.ceil(wait)))


def _make_429(retry_after: float) -> Response:
    seconds = _whole_seconds(retry_after)
    return Response(
        content=json.dumps({"detail": TOO_MANY_REQUESTS, "retry_after": seconds}),
        status_code=429,
        media_type="application/json",
        headers={"Retry-After": str(seconds)},
    )


class RateLimitMiddleware(ResponseLayer):
    def layer(self, request: Request) -> Response | OnStart | None:
        if not config.RATE_LIMIT_ENABLED:
            return None

        # Don't rate-limit CORS preflight
        if request.method == "OPTIONS":
            return None

        tier = _classify(request.method, request.url.path)
        if tier == "skip":
            return None

        now = time.monotonic()
        _cleanup(now)

        client_ip, exempt = _client_key(request)

        # Exempt the machine's own screen — primary deployment is single-user
        # local. Tunneled and forwarded traffic never is: _client_key has
        # already given it a key of its own.
        if exempt:
            return None
        buckets = _buckets_for(client_ip, now)

        window = buckets.get_window(tier)

        # Brute-force gate: an IP that has piled up 401s is throttled at the
        # strict rate on EVERY tier. Credential probing usually targets a
        # standard-tier protected endpoint, whose own (higher) window is far too
        # loose to slow guessing — this dedicated counter closes that gap.
        if buckets.auth_fail.is_exceeded(now):
            retry = buckets.auth_fail.time_until_open(now)
            _log_limited(client_ip, "auth_fail", request.url.path, now)
            return _make_429(retry)

        # Then the request's own tier window.
        if window.is_exceeded(now):
            retry = window.time_until_open(now)
            _log_limited(client_ip, tier, request.url.path, now)
            return _make_429(retry)

        # Counted as it is let in, so requests sent together share one budget.
        window.record(now)
        return _counting_a_refused_login(request, buckets, tier, now)


def _counting_a_refused_login(request: Request, buckets: _IPBuckets, tier: str, now: float) -> OnStart:
    """Moves a request answered 401 off its tier's window, where it was counted
    at ``now``, and onto the brute-force counter."""

    def count(start: Message) -> None:
        if start["status"] == 401:
            buckets.get_window(tier).take_back(now)
            if not request.scope.get(GUESS_COUNTED):
                buckets.auth_fail.record(time.monotonic())

    return count


def _log_limited(ip: str, tier: str, path: str, now: float) -> None:
    key = (ip, tier)
    last = _warn_dedup.get(key, 0.0)
    if now - last > 30.0:
        log.warning("Rate limited %s on %s tier (path: %s)", ip, tier, path)
        _warn_dedup[key] = now
