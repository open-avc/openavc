"""THE list of names this system answers to, and whether a browser used one.

A site on the internet can make its own name resolve to this system's address
(DNS rebinding). A browser on the network that visits it then reaches this
system at the site's name: the request's ``Host`` is that name and its page's
``Origin`` matches it, so the another-page rule
(``request_origin.made_by_another_page``) cannot tell it from this system's
own page. The name can: it is not one this system answers to.

The names, each from something a site on the internet cannot write:

- ``localhost`` and an address written in numbers
  (``hostnames.cannot_be_rebound``): no site can hold them, so no list of this
  system's addresses has to be kept current.
- This computer's name (``computer_name``: as the system gives it, or the one
  made from this instance's id where it gives none), its first label, and that
  label with ``.local``, which mDNS answers and Setup prints
  (``hostnames.cert_hostnames`` adds a managed box's domain name).
- Every DNS name on the certificate the operator installed
  (``tls.cert_file``), a ``*.`` name covering one label as a browser reads it.
- The cloud certificate's name for an address, while the certificate is live
  (``redirects.certified_host_for``: ``192-168-1-5.<its base>``, the name the
  plain port sends a browser to). It reads as the address written in it.
- The names the integrator adds in Settings (``network.host_names``): a name
  their own DNS gives this system, or a reverse proxy's public name.

A name is never on the list because a browser used it, because a tablet used
it before, or because it resolves to this system: each of those is what the
rebinding site does.

Asked, through ``reached_at_its_own_name``, by every way in that asks
nothing of the caller: Panel access set to Anyone on the network
(``api/panel_access.py``), the sign-in every caller gets on an instance open
to anonymous access, and first-run setup (``api/auth.py``). Also asked by the
startup status's rule for which pages may read it
(``middleware/startup_splash.py``).
"""

from __future__ import annotations

import os
import re
import socket
from functools import lru_cache
from pathlib import Path
from typing import Any

from starlette.requests import HTTPConnection

from openavc import config
from openavc.core.project_unit import INSTANCE_ID_FILE
from openavc.system_config import get_system_config
from openavc.utils.hostnames import address_host, cannot_be_rebound, cert_hostnames, named_by_id
from openavc.utils.list_setting import entries_key, list_entries
from openavc.utils.logger import get_logger
from openavc.utils.request_origin import addressed_hosts

log = get_logger(__name__)

# A DNS name, written without its trailing dot: at most 253 characters, in
# labels of letters, digits and hyphens, each at most 63 characters and
# neither starting nor ending with a hyphen.
_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
_NAME = re.compile(rf"^(?=.{{1,253}}$){_LABEL}(?:\.{_LABEL})*$")


def _as_name(entry: Any) -> str | None:
    """``entry`` as a name this system could answer to, lower-cased and
    without a trailing dot; None when it is not one."""
    if not isinstance(entry, str):
        return None
    name = entry.strip().lower().rstrip(".")
    return name if _NAME.match(name) else None


def parse_host_names(value: Any) -> tuple[tuple[str, ...], list[str]]:
    """``network.host_names`` as names, plus the entries that are not one.

    Takes what ``system.json`` or the environment holds: a list of names, or
    one string of them separated by commas (the ``OPENAVC_HOST_NAMES`` form).
    Returns ``(names, bad)``; the config door refuses a value with anything in
    ``bad``, and the runtime drops it with a warning.
    """
    names: list[str] = []
    bad: list[str] = []
    for entry in list_entries(value):
        if isinstance(entry, str) and not entry.strip():
            continue
        name = _as_name(entry)
        if name is None:
            bad.append(str(entry))
        elif name not in names:
            names.append(name)
    return tuple(names), bad


@lru_cache(maxsize=8)
def _names_for(key: tuple) -> frozenset[str]:
    names, bad = parse_host_names(list(key))
    if bad:
        log.warning("network.host_names: ignoring %s (not a name)", ", ".join(bad))
    return frozenset(names)


def added_names() -> frozenset[str]:
    """The names added in Settings (``network.host_names``), read live."""
    return _names_for(entries_key(get_system_config().get("network", "host_names", [])))


def _system_name() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return ""


def computer_name() -> str:
    """THE name this computer goes by on the network, the one the mDNS
    advertiser announces and the certificate carries: the one the system
    gives it, or, where it gives none, the one made from this instance's id
    (``hostnames.named_by_id``). Empty with neither: a first start has no id
    until the engine makes one, and asking never makes it, since the first
    start reads whether it is there (``panel_devices.settle_access_default``)."""
    given = _system_name()
    return named_by_id(given, "") or named_by_id(given, _instance_id())


def _instance_id() -> str:
    try:
        return (Path(config.PROJECT_PATH).parent / INSTANCE_ID_FILE).read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def computer_names() -> frozenset[str]:
    """This computer's own names: ``localhost``, its name
    (``computer_name``), the name's first label, that label with ``.local``,
    and every name a certificate made for it covers
    (``hostnames.cert_hostnames``). Read each time, so a renamed computer
    answers to its new name."""
    raw = computer_name()
    name = raw.strip().lower().rstrip(".")
    short = name.split(".")[0]
    names = {"localhost", name, short, f"{short}.local"} | {n.lower() for n in cert_hostnames(raw)}
    return frozenset(n for n in names if n and n != ".local")


def _covers(names: frozenset[str], name: str) -> bool:
    """Whether a certificate's DNS ``names`` cover ``name``: exactly, or a
    ``*.`` name for one label in front of its base, as a browser reads it."""
    if name in names:
        return True
    head, _, rest = name.partition(".")
    return bool(head) and bool(rest) and f"*.{rest}" in names


@lru_cache(maxsize=4)
def _cert_names_for(path: str, mtime_ns: int) -> frozenset[str]:
    from openavc import tls

    try:
        sans = tls.read_cert_info(Path(path)).sans
    except (ValueError, OSError) as exc:
        log.warning("Could not read the names on the certificate %s: %s", path, exc)
        return frozenset()
    return frozenset(san.lower().rstrip(".") for san in sans)


def installed_certificate_names() -> frozenset[str]:
    """The DNS names on the certificate the operator installed
    (``tls.cert_file``), read again when the file changes; none when there is
    no such certificate."""
    path = (getattr(config, "TLS_CERT_FILE", "") or "").strip()
    if not path:
        return frozenset()
    try:
        mtime_ns = os.stat(path).st_mtime_ns
    except OSError:
        return frozenset()
    return _cert_names_for(path, mtime_ns)


def _cloud_certificate_name(name: str) -> bool:
    """Whether ``name`` is the live cloud certificate's name for the address
    its first label writes (``192-168-1-5.<base>``), as the plain port's
    redirect builds it; any other name under the certificate is not."""
    from openavc.redirects import certified_host_for

    return certified_host_for(name.split(".", 1)[0].replace("-", ".")) == name


def is_own_name(name: str | None) -> bool:
    """Whether ``name`` (a host, lower-cased, no port) is one of this
    system's names: this computer's, a certificate's, or one added in
    Settings. Addresses are not judged here (``answers_to`` takes them)."""
    if not name:
        return False
    name = name.lower().rstrip(".")
    return (
        name in computer_names()
        or name in added_names()
        or _covers(installed_certificate_names(), name)
        or _cloud_certificate_name(name)
    )


def answers_to(host: str | None) -> bool:
    """Whether a browser that addressed ``host`` reached this system by a
    name it answers to: ``localhost`` or an address in numbers, or one of its
    own names (``is_own_name``). None (no ``Host`` at all) is not a browser."""
    return cannot_be_rebound(host) or is_own_name(host)


def names_not_its_own(conn: HTTPConnection) -> list[str]:
    """The names the browser addressed ``conn`` by that this system does not
    answer to, from the ``Host`` header and each ``X-Forwarded-Host`` a
    trusted proxy passed on (``request_origin.addressed_hosts``). A proxy
    that rewrites the ``Host`` to its upstream still passes on the name the
    browser used, and that name is judged too."""
    hosts = (address_host(host) for host in addressed_hosts(conn))
    return [host for host in hosts if not answers_to(host)]


def first_name_not_its_own(conn: HTTPConnection) -> str:
    """The name to show a person for where ``conn`` was opened: the first of
    ``names_not_its_own``, when ``parse_host_names`` reads it as a name.
    Empty when every name is one this system answers to, or when the Host
    is not a name, so nothing that is not a name is ever shown."""
    names, _ = parse_host_names(names_not_its_own(conn)[:1])
    return names[0] if names else ""


def addressed_by_own_name(conn: HTTPConnection) -> bool:
    """Whether every name the browser addressed ``conn`` by is one this
    system answers to (``names_not_its_own`` is empty)."""
    return not names_not_its_own(conn)


def opened_by_a_program(conn: HTTPConnection) -> bool:
    """A socket whose handshake carries no ``Origin``. Every browser sends
    one on a socket, so this is a program (Node-RED, a script) connecting at
    whatever name it was given, which no site can make a browser open. A
    request is not judged this way: a browser leaves ``Origin`` off a page's
    own GET, and sends ``Sec-Fetch-Site`` only to HTTPS and localhost."""
    return conn.scope.get("type") == "websocket" and "origin" not in conn.headers


def reached_at_its_own_name(conn: HTTPConnection) -> bool:
    """THE rule for a way in that asks nothing of the caller: ``conn`` is a
    socket no browser opened (``opened_by_a_program``), or the browser
    addressed it by names this system answers to (``addressed_by_own_name``).

    Asked by Panel access set to Anyone on the network
    (``api/panel_access.open_to``), by the sign-in every caller gets on an
    instance open to anonymous access, and by first-run setup
    (``api/auth.py``), so a site that rebinds its name to this system's
    address is let in by none of them."""
    return opened_by_a_program(conn) or addressed_by_own_name(conn)
