"""The addresses a device's name has, looked up off the event loop.

THE lookup of the name a device is entered by, for whoever needs the address
itself rather than a connection to it:

- **Where a connection leaves from.** With an adapter chosen in Settings >
  Network > Reach devices through, a connection is bound before it is dialed,
  and a device whose name has only an IPv6 address is reached from the
  adapter's IPv6 address. ``transport/endpoint.control_bind_address`` answers
  from what was learned here (:func:`known`); whoever is about to dial learns
  it first (``endpoint.learn_name``).
- **Where a datagram goes.** A datagram socket is for one kind of address, and
  asyncio's ``sendto`` looks a name up on the event loop, which stops the
  whole server for as long as that takes (seconds, for a ``.local`` name
  nothing answers), and on Windows takes no name at all.
  ``UDPTransport`` sends to the address found here.

A connection that is dialed (TCP, HTTP, SSH, MQTT) still dials the name: its
certificate and its ``Host`` header are the name's.

The two kinds of address are asked for at once, each on a thread of this
module's own, so names nothing answers never use up the threads the rest of
the server works on. An IPv4 answer is not kept waiting for the IPv6 one: some
name servers never answer for a kind of address they do not have. What was
found is kept for ``KEPT_FOR`` seconds and then asked again. A lookup that
fails leaves the last address found in use, so a device whose name stops
answering for a moment is still sent to.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

#: How long an answer, or the lack of one, stands before the name is asked
#: again. Short: a device that gets a new address is sent to there.
KEPT_FOR = 10.0

#: The longest a caller waits for a name. The lookup goes on after it, and
#: what it finds is there for the next caller.
_LONGEST_WAIT = 3.0

#: How much longer than the IPv4 answer the IPv6 one is waited for.
_SECOND_KIND_WAIT = 0.2

#: The most names kept; the one learned longest ago goes first.
_MOST_KEPT = 256

_KINDS = (socket.AF_INET, socket.AF_INET6)


@dataclass
class _Name:
    """What is known of one name."""

    asked_at: float = 0.0
    found: dict[int, tuple[str, ...]] = field(default_factory=dict)
    error: OSError | None = None
    asking: asyncio.Task[None] | None = None


_names: dict[str, _Name] = {}
_threads: ThreadPoolExecutor | None = None


def is_name(host: str | None) -> bool:
    """Whether ``host`` is a name, not an address and not empty."""
    try:
        ipaddress.ip_address(str(host or "").strip().strip("[]") or "0.0.0.0")
    except ValueError:
        return True
    return False


def known(name: str) -> tuple[str, ...]:
    """The addresses ``name`` was last found to have, the one to use first at
    the front; empty when it was never looked up or never found. Never waits."""
    kept = _names.get(_key(name))
    if kept is None:
        return ()
    return tuple(sorted((ip for ips in kept.found.values() for ip in ips), key=_preference))


def failure(name: str) -> OSError:
    """Why ``name`` has no address to use, in the operating system's words."""
    kept = _names.get(_key(name))
    if kept is not None and kept.error is not None:
        return kept.error
    return OSError(f"name resolution of {name} got no answer")


async def look_up(name: str) -> tuple[str, ...]:
    """The addresses ``name`` has, as :func:`known` orders them, asking when
    the answer kept is older than ``KEPT_FOR``. Waits a few seconds at most,
    and callers asking for one name at once share the lookup. Never raises
    for a name that is not found: the answer is what was last known."""
    kept = _names.get(_key(name))
    if kept is None:
        kept = _add(_key(name))
    if not _being_asked(kept):
        if kept.asked_at and time.monotonic() - kept.asked_at < KEPT_FOR:
            return known(name)
        kept.asking = asyncio.ensure_future(_ask(name, kept))
    await asyncio.wait({kept.asking}, timeout=_LONGEST_WAIT)
    return known(name)


def forget() -> None:
    """Drop everything learned (a test, between two sets of names)."""
    _names.clear()


def _key(name: str) -> str:
    return name.strip().rstrip(".").lower()


def _add(key: str) -> _Name:
    while len(_names) >= _MOST_KEPT:
        _names.pop(next(iter(_names)))
    return _names.setdefault(key, _Name())


def _being_asked(kept: _Name) -> bool:
    """Whether a lookup is under way that this event loop can wait for."""
    asking = kept.asking
    return (
        asking is not None and not asking.done()
        and asking.get_loop() is asyncio.get_running_loop()
    )


async def _ask(name: str, kept: _Name) -> None:
    """Ask for both kinds of address, and end when there is enough to answer
    with: an IPv4 address, or both kinds asked."""
    found: dict[int, tuple[str, ...]] = {}
    four, six = (asyncio.ensure_future(_ask_kind(name, kind, kept, found)) for kind in _KINDS)
    await four
    await asyncio.wait({six}, timeout=_SECOND_KIND_WAIT if found else None)
    kept.asked_at = time.monotonic()


async def _ask_kind(
    name: str, kind: int, kept: _Name, found: dict[int, tuple[str, ...]],
) -> None:
    """One kind of address. The first one found in this lookup replaces what
    was known; finding none replaces nothing."""
    global _threads
    if _threads is None:
        _threads = ThreadPoolExecutor(max_workers=8, thread_name_prefix="device-names")
    try:
        rows = await asyncio.get_running_loop().run_in_executor(
            _threads, socket.getaddrinfo, name, None, kind, socket.SOCK_DGRAM,
        )
    except (OSError, UnicodeError) as exc:  # UnicodeError: not a name at all
        if not found:
            kept.error = exc if isinstance(exc, OSError) else OSError(
                f"getaddrinfo failed: {name} is not a valid name"
            )
        return
    addresses = tuple(_written(row[4]) for row in rows)
    addresses = tuple(ip for ip in dict.fromkeys(addresses) if ip)
    if addresses:
        found[kind] = addresses
        kept.found = found
        kept.error = None


def _written(address: tuple) -> str:
    """A socket address as it is written, an fe80:: one with its zone. Empty
    for an IPv4 address dressed as an IPv6 one, which macOS answers with when
    asked for the IPv6 address of a name that has none."""
    ip = str(address[0])
    if len(address) < 4:
        return ip
    parsed = ipaddress.IPv6Address(ip)
    if parsed.ipv4_mapped is not None:
        return ""
    if parsed.is_link_local and address[3]:
        return f"{ip.partition('%')[0]}%{address[3]}"
    return ip


def _preference(ip: str) -> tuple[bool, bool, bool]:
    """IPv4 before IPv6, as a device with both has always been reached; within
    each, an address this computer's own (a hosts-file entry) and one good
    only on its own link after the others."""
    address = ipaddress.ip_address(ip)
    return (address.version == 6, address.is_loopback, address.is_link_local)


def of_kind(addresses: Iterable[str], *, ipv6: bool) -> str:
    """The first of ``addresses`` an IPv6 socket, or an IPv4 one, can send
    to, or ""."""
    return next((ip for ip in addresses if (":" in ip) == ipv6), "")
