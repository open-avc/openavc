"""A name service for tests: the names, and what each one answers.

``names_answer`` stands in for the operating system's lookup everywhere this
process asks it (``socket.getaddrinfo``, which asyncio's own dials use too).
An address answers as itself, as it does from the real one.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time

from openavc.transport import device_names

NOT_FOUND = "nodename nor servname provided, or not known"


class Names:
    """``addresses`` maps a name to what it has now, and may be changed by a
    test. ``slow`` is how many seconds a kind of address takes to answer, and
    ``hold`` keeps one unanswered until the test lets it go. ``asked`` is every
    lookup of a name, as (name, family), and ``ended`` every one that is over.
    ``ran_out`` is the held ones nothing let go: the test could not run while
    they waited."""

    HOLD_ENDS = 10.0

    def __init__(self, addresses: dict[str, list[str]]) -> None:
        self.addresses = addresses
        self.slow: dict[int, float] = {}
        self.held: dict[int, threading.Event] = {}
        self.asked: list[tuple[str, int]] = []
        self.ended: list[tuple[str, int]] = []
        self.ran_out: list[tuple[str, int]] = []

    def hold(self, *families: int) -> threading.Event:
        """Keep these kinds of address unanswered until the event returned
        is set."""
        released = threading.Event()
        self.held.update(dict.fromkeys(families, released))
        return released

    def _wait(self, name: str, family: int) -> None:
        self.asked.append((name, family))
        time.sleep(self.slow.get(family, 0.0))
        held = self.held.get(family)
        if held is not None and not held.wait(self.HOLD_ENDS):
            self.ran_out.append((name, family))
        self.ended.append((name, family))

    def getaddrinfo(self, host, port, family=0, type=0, proto=0, flags=0):
        name = host.decode() if isinstance(host, bytes) else host
        try:
            held = [str(ipaddress.ip_address(name))]
        except ValueError:
            self._wait(name, family)
            held = self.addresses.get(name, [])
        rows = [_row(ip, port, type, proto) for ip in held]
        rows = [row for row in rows if family in (0, row[0])]
        if not rows:
            raise socket.gaierror(socket.EAI_NONAME, NOT_FOUND)
        return rows


def _row(ip: str, port, type, proto):
    kind = type or socket.SOCK_STREAM
    if ":" not in ip:
        return (socket.AF_INET, kind, proto, "", (ip, port or 0))
    bare, _, zone = ip.partition("%")
    return (socket.AF_INET6, kind, proto, "", (bare, port or 0, 0, int(zone or 0)))


def names_answer(monkeypatch, addresses: dict[str, list[str]]) -> Names:
    names = Names(addresses)
    monkeypatch.setattr(socket, "getaddrinfo", names.getaddrinfo)
    device_names.forget()
    return names
