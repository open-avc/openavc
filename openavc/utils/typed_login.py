"""A login written into an address: in a URL (``scheme://user:password@host``)
or typed into a device's host (``admin:secret@10.0.0.5``). Where its password
stands, and the address with the password hidden or the login left out. ``log_redaction`` collects
these passwords with the device's other secrets.
"""

from __future__ import annotations

import re
from typing import Any

# What a hidden value is shown as.
REDACTED = "***"

# The password in a URL written scheme://user:password@host. The username stays.
URL_PASSWORD = re.compile(
    r"(?P<head>\b[a-z][a-z0-9+.\-]*://[^\s/@:]*:)(?P<password>[^\s/@]+)(?=@)",
    re.IGNORECASE,
)

# Where a URL's address starts: after its scheme, or after a // with none.
_ADDRESS = re.compile(r"(?:\b[a-z][a-z0-9+.\-]*:|(?<![\w:/]))//", re.IGNORECASE)

# A URL's host and port with the login before them, as far as it reads as one.
_AUTHORITY = re.compile(r"[^\s/?#\"'<>]*")

# A host alone, with its port or without, an IPv6 one in its brackets.
_HOST = re.compile(r"\[.*|[^:]*(?::\d+)?")

# As far into an address as a login typed into it can reach.
_LOGIN_MOST = 1000

# The scheme typed in front of an address (``http://``), when there is one.
_SCHEME = re.compile(r"\s*[a-z][a-z0-9+.\-]*://", re.IGNORECASE)


def _typed_password_span(host: str) -> tuple[int, int] | None:
    """Where the password of a login typed into ``host`` starts and ends:
    everything between the first colon after the scheme and the last ``@``,
    so one holding an ``@`` or a ``/`` is taken whole. None for a host with
    no ``@`` after its first colon (a port, an IPv6 address, ``user@host``)."""
    scheme = _SCHEME.match(host)
    colon = host.find(":", scheme.end() if scheme else 0)
    at = host.rfind("@")
    return None if colon < 0 or at <= colon + 1 else (colon + 1, at)


def mask_typed_login(host: str) -> str:
    """``host`` with the password of a login typed into it shown as
    :data:`REDACTED`: ``admin:secret@10.0.0.5`` and
    ``http://admin:secret@cam.local`` keep the username and the address. An
    HTTP device dials such a host with that login."""
    span = _typed_password_span(host)
    return host if span is None else host[:span[0]] + REDACTED + host[span[1]:]


def without_url_login(text: str) -> str:
    """``text`` with the login of any URL in it left out, one with no password
    too, since it may be a key: ``http://admin:secret@cam.local/live`` reads
    ``http://cam.local/live``."""
    kept, done, begins = [], 0, len(text) - len(text.lstrip())
    while address := _ADDRESS.search(text, done):
        kept.append(text[done:address.end()])
        done = address.end() + _login_length(text, address.end(), alone=address.start() == begins)
    return "".join([*kept, text[done:]])


def _login_length(text: str, start: int, *, alone: bool) -> int:
    """How long the login of the address at ``start`` is, its ``@`` included. A
    colon with no port after it is a login's too, whose password holds a
    character that ends an address (``admin:pa/ss@cam``): a space as well when
    the text is the address ``alone``, and not words around one."""
    authority = _AUTHORITY.match(text, start)
    address = authority.group() if authority else ""
    if "@" not in address and not _HOST.fullmatch(address):
        reach = text[start:start + _LOGIN_MOST]
        address = reach if alone else reach.split(maxsplit=1)[0]
    return address.rfind("@") + 1


# The connection field an address is typed into, with or without a scheme.
HOST_FIELD = "host"


def passwords_in_address(name: str, value: Any) -> set[str]:
    """The passwords of the logins typed into the config field ``name``: of
    any URL in its text, and of a host's own (:func:`mask_typed_login`)."""
    if not isinstance(value, str) or "@" not in value:
        return set()
    found = {match.group("password") for match in URL_PASSWORD.finditer(value)}
    span = _typed_password_span(value) if name == HOST_FIELD else None
    return found if span is None else found | {value[slice(*span)]}
