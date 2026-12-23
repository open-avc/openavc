"""
THE record of sign-ins and administrator changes in the log file.

Every line is written at Info on this module's logger, which the log file
takes whatever the Log level (utils/logger.py ``SIGN_IN_RECORD``). What is
written:

- Each sign-in to the Programmer (``POST /api/auth/session``).
- A sign-in with the password or the API key at the REST API or a WebSocket.
  Those arrive with every request or connection, so one is written when an
  address starts using that credential through that door, and again once it
  has gone unused from that address for ``QUIET_SECONDS``.
- A failed sign-in: a password or API key that was checked and was wrong. The
  first is written at once. More from the same address, through the same door,
  with the same kind of credential, within ``FAILURE_WINDOW_SECONDS`` of the
  last line are counted and written as one line when the window ends, so a
  client retrying a wrong key every second writes a line a minute. A request
  with no credential, an expired session and a refused cloud session are not
  failed sign-ins.
- The Programmer password set at first-run setup; a change of the password,
  the API key or the panel access mode; the names (never the values) of every
  other setting a Settings save changed; a server certificate uploaded.

Each line says where it came from: the address (a trusted proxy's client, as
``request_origin.peer_address`` reads it), or OpenAVC Cloud remote access for
the cloud tunnel. The Programmer has one account, so no line names a person,
and none holds a typed username, password or key: a credential is named in
this module's own words (``_WITH``, ``_WRONG``), so a value a caller hands in
that is not one of the kinds is written as a credential, never as itself.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from starlette.requests import HTTPConnection

from openavc.utils.logger import get_logger
from openavc.utils.request_origin import is_tunneled_request, peer_address

log = get_logger(__name__)

PROGRAMMER = "the Programmer"
REST_API = "the REST API"
WEBSOCKET = "a WebSocket"

PASSWORD = "password"
API_KEY = "API key"
#: A value offered in a WebSocket's ``auth.`` subprotocol, which may be either.
PASSWORD_OR_KEY = "password or API key"

_WITH = {
    PASSWORD: "the password",
    API_KEY: "the API key",
    PASSWORD_OR_KEY: "the password or API key",
}
_WRONG = {
    PASSWORD: "wrong username or password",
    API_KEY: "wrong API key",
    PASSWORD_OR_KEY: "wrong password or API key",
}

QUIET_SECONDS = 15 * 60
FAILURE_WINDOW_SECONDS = 60.0
#: Addresses tracked at once for each rule. A failure past it is written as
#: its own line rather than counted; a sign-in past it drops the oldest.
MAX_TRACKED = 1024

_PANEL_ACCESS_WORDS = {
    "approved": "Approved panels only",
    "open": "Anyone on the network",
}
_CREDENTIALS = (
    ("auth", "programmer_password", "Programmer password"),
    ("auth", "api_key", "API key"),
)
_PANEL_ACCESS = ("panels", "access")
_SCOPE_KEY = "openavc.security_log"


@dataclass
class _Failures:
    since: float
    more: int = 0
    timer: asyncio.TimerHandle | None = None


_lock = threading.Lock()
_last_used: dict[tuple[str, str, str], float] = {}
_failures: dict[tuple[str, str, str], _Failures] = {}


def _now() -> float:
    return time.monotonic()


def _printable(text: str, limit: int = 200) -> str:
    """One line of plain text: a URL path is percent-decoded, so a request
    could otherwise write a line of its own into the log."""
    return "".join(ch if ch.isprintable() else "?" for ch in str(text))[:limit]


def _with(credential: str) -> str:
    return _WITH.get(credential, "a credential")


def _wrong(credential: str) -> str:
    return _WRONG.get(credential, "wrong credential")


def _who(conn: HTTPConnection) -> str:
    if is_tunneled_request(conn):
        return "through OpenAVC Cloud remote access"
    address = _printable(peer_address(conn))
    return f"from {address}" if address else "from an unknown address"


def _asked(conn: HTTPConnection) -> str:
    """What the connection asked for: ``GET /api/status``, or a socket's path."""
    scope = conn.scope
    path = _printable(scope.get("path", ""))
    method = scope.get("method") if scope.get("type") == "http" else None
    return f"{method} {path}" if method else path


def _first_in_connection(conn: HTTPConnection, event: tuple[str, ...]) -> bool:
    """Whether this request has not recorded ``event`` yet: one request can
    have its credential checked by more than one door on its way in."""
    seen = conn.scope.setdefault(_SCOPE_KEY, set())
    if event in seen:
        return False
    seen.add(event)
    return True


# --- Sign-ins ---------------------------------------------------------------


def signed_in(conn: HTTPConnection, door: str, credential: str) -> None:
    """A password or the API key was accepted at ``door``."""
    who = _who(conn)
    if door == PROGRAMMER:
        log.info("Signed in to the Programmer %s", who)
        return
    if not _first_in_connection(conn, ("in", door, credential)):
        return
    if _starts_use((door, who, credential)):
        log.info(
            "Signed in to %s with %s %s (%s)", door, _with(credential), who, _asked(conn)
        )


def _starts_use(key: tuple[str, str, str]) -> bool:
    now = _now()
    with _lock:
        last = _last_used.pop(key, None)
        _last_used[key] = now
        _trim_used(now)
    return last is None or now - last >= QUIET_SECONDS


def _trim_used(now: float) -> None:
    if len(_last_used) <= MAX_TRACKED:
        return
    for key in [k for k, t in _last_used.items() if now - t >= QUIET_SECONDS]:
        del _last_used[key]
    while len(_last_used) > MAX_TRACKED:
        del _last_used[next(iter(_last_used))]


def sign_in_failed(conn: HTTPConnection, door: str, credentials: Iterable[str]) -> None:
    """Each credential in ``credentials`` was checked at ``door`` and was wrong.
    Empty when nothing was presented, which is not a failed sign-in."""
    who = _who(conn)
    for credential in credentials:
        if _first_in_connection(conn, ("failed", door, credential)):
            _one_failure(conn, (door, who, credential))


def _one_failure(conn: HTTPConnection, key: tuple[str, str, str]) -> None:
    more, write = _count_failure(key)
    if more:
        _write_more(key, more)
    if not write:
        return
    door, who, credential = key
    where = "" if door == PROGRAMMER else f" ({_asked(conn)})"
    log.info("Sign-in failed at %s %s%s: %s", door, who, where, _wrong(credential))


def _count_failure(key: tuple[str, str, str]) -> tuple[int, bool]:
    """(failures counted earlier and not written yet, whether to write this one)."""
    now = _now()
    with _lock:
        entry = _failures.get(key)
        if entry is not None and now - entry.since < FAILURE_WINDOW_SECONDS:
            _fold(entry, key, now)
            return 0, False
        more = _close(entry)
        _trim_failures(now)
        if len(_failures) < MAX_TRACKED or key in _failures:
            _failures[key] = _Failures(since=now)
        return more, True


def _fold(entry: _Failures, key: tuple[str, str, str], now: float) -> None:
    """Count a failure inside the window, and have the window's end write it."""
    entry.more += 1
    if entry.timer is None:
        entry.timer = _flush_at(entry.since + FAILURE_WINDOW_SECONDS - now, key)


def _close(entry: _Failures | None) -> int:
    """End a window that has passed: the failures it counted and has not
    written (no timer ran off the event loop)."""
    if entry is None:
        return 0
    if entry.timer is not None:
        entry.timer.cancel()
    return entry.more


def _trim_failures(now: float) -> None:
    if len(_failures) < MAX_TRACKED:
        return
    for key in [
        k for k, e in _failures.items()
        if not e.more and now - e.since >= FAILURE_WINDOW_SECONDS
    ]:
        del _failures[key]


def _flush_at(delay: float, key: tuple[str, str, str]) -> asyncio.TimerHandle | None:
    """Write the count when the window ends. Off the event loop there is no
    timer, and the count goes out with the next failure instead."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return None
    return loop.call_later(max(delay, 0.0), flush_failures, key)


def flush_failures(key: tuple[str, str, str]) -> None:
    """Write the failures counted for ``key`` and start its next window."""
    with _lock:
        entry = _failures.get(key)
        if entry is None or not entry.more:
            return
        more = entry.more
        entry.more, entry.since, entry.timer = 0, _now(), None
    _write_more(key, more)


def _write_more(key: tuple[str, str, str], more: int) -> None:
    door, who, credential = key
    times = "time" if more == 1 else "times"
    log.info(
        "Sign-in failed %d more %s at %s %s since the line before: %s",
        more, times, door, who, _wrong(credential),
    )


def forget() -> None:
    """Drop everything counted (tests; a restart does this)."""
    with _lock:
        for entry in _failures.values():
            if entry.timer is not None:
                entry.timer.cancel()
        _failures.clear()
        _last_used.clear()


# --- Administrator changes -------------------------------------------------


def password_set_at_setup(conn: HTTPConnection) -> None:
    log.info("Programmer password set at first-run setup %s", _who(conn))


def certificate_uploaded(conn: HTTPConnection) -> None:
    log.info("Server certificate uploaded %s", _who(conn))


def settings_saved(
    conn: HTTPConnection, before: Mapping[str, Any], after: Mapping[str, Any]
) -> None:
    """What a save changed, from the settings before it and after it."""
    who = _who(conn)
    changed = _changed_names(before, after)
    for section, key, name in _CREDENTIALS:
        if (section, key) in changed:
            changed.remove((section, key))
            log.info("%s %s %s", name, _credential_verb(before, after, section, key), who)
    if _PANEL_ACCESS in changed:
        changed.remove(_PANEL_ACCESS)
        value = _value(after, *_PANEL_ACCESS)
        words = _PANEL_ACCESS_WORDS.get(str(value), _printable(str(value)))
        log.info("Panel access set to %s %s", words, who)
    if changed:
        names = ", ".join(f"{section}.{key}" for section, key in sorted(changed))
        log.info("Settings saved %s, changing %s", who, names)


_MISSING = object()


def _value(settings: Mapping[str, Any], section: str, key: str) -> Any:
    values = settings.get(section)
    return values.get(key, _MISSING) if isinstance(values, Mapping) else _MISSING


def _changed_names(before: Mapping[str, Any], after: Mapping[str, Any]) -> set[tuple[str, str]]:
    changed: set[tuple[str, str]] = set()
    for section in set(before) | set(after):
        keys = set()
        for settings in (before, after):
            values = settings.get(section)
            if isinstance(values, Mapping):
                keys |= set(values)
        changed |= {
            (section, key) for key in keys
            if _value(before, section, key) != _value(after, section, key)
        }
    return changed


def _credential_verb(
    before: Mapping[str, Any], after: Mapping[str, Any], section: str, key: str
) -> str:
    had = _value(before, section, key) not in (_MISSING, "", None)
    has = _value(after, section, key) not in (_MISSING, "", None)
    if has and not had:
        return "set"
    return "changed" if has else "removed"
