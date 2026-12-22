"""THE ports a Discovery scan hears its answers on, for the Linux host firewall.

A host firewall that refuses what comes in (ufw or firewalld on Linux) lets an
answer through only when it can pair it with something this computer sent. It
cannot pair an answer with a question sent to a broadcast or multicast
address, so without a rule of its own it drops every answer to the scan's
broadcast and multicast questions (a driver's UDP identification check, the
SSDP search, the WS-Discovery probe) and every announcement sent to a group
the scan listens to (AMX DDP beacons). The scan then names fewer devices and
gives no reason.

So every port a scan hears on is known ahead of time:

- its questions leave from a port in ``ANSWER_PORTS`` (``bind``), and the
  answers come back to it;
- its listeners bind their own fixed ports (``LISTENER_PORTS``);
- a driver whose device answers on a port of its own (a UDP check's
  ``reply_port``) is written to ``scan_ports.json``, beside
  ``push_ports.json``, each time the scan's drivers are read (``record``).

``installer/firewall-sync.sh`` opens the first two at every service start and
the third from the file (``tests/test_firewall_sync.py`` holds its copy of the
fixed ports to this module). A reply port a scan learns of is open only after
the next start; until then a scan says which ports are shut (``closed``),
from the record the helper keeps of what it opened (``.firewall_ports``),
while the firewall it found at the last start (``.firewall_backend``) is one
it manages. The record stays when a firewall is turned off, for when it is on
again, so it alone does not say a firewall is on. An install where the helper
never ran (Windows, whose firewall rule covers the server program, macOS,
Docker, a source checkout) is never warned.

A socket bound here must not share its port (no ``SO_REUSEADDR`` or
``SO_REUSEPORT``): two scan sockets on one port would each lose the other's
answers. The operating system refusing a port that is taken is what hands the
next question the next port.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any, Iterable

from openavc.utils.fileio import atomic_write_text
from openavc.utils.logger import get_logger

log = get_logger(__name__)

#: The ports the scan's own questions leave from: one a question in flight.
#: Below every operating system's range of ports handed out on request, so
#: another program is not given one of them by chance.
ANSWER_PORT_FIRST = 28400
ANSWER_PORT_COUNT = 64
ANSWER_PORTS = range(ANSWER_PORT_FIRST, ANSWER_PORT_FIRST + ANSWER_PORT_COUNT)

#: The listeners' fixed ports: SSDP announcements, mDNS, AMX DDP beacons.
LISTENER_PORTS: tuple[int, ...] = (1900, 5353, 9131)

#: The file the Linux firewall helper reads, beside push_ports.json.
PORTS_FILENAME = "scan_ports.json"

#: The helper's record of the ports it opened, one ``port/proto`` (or
#: ``first-last/proto``) a word, written only where a firewall is on.
FIREWALL_RECORD = ".firewall_ports"

#: The firewall the helper found at its last run: ``ufw``, ``firewalld`` or
#: ``none``.
FIREWALL_BACKEND = ".firewall_backend"


def range_token() -> str:
    """``ANSWER_PORTS`` as the helper writes it: ``first-last/udp``."""
    return f"{ANSWER_PORTS.start}-{ANSWER_PORTS.stop - 1}/udp"


def fixed_tokens() -> list[str]:
    """Every port the helper opens for a scan whatever the drivers are."""
    return [f"{port}/udp" for port in LISTENER_PORTS] + [range_token()]


_ran_out_said = False


def bind(sock: socket.socket, source_ip: str = "") -> int:
    """Bind ``sock`` on ``source_ip`` to the first free port of
    ``ANSWER_PORTS``, or to a port the system picks when every one is taken
    (more questions in flight than ports, or another program on them).
    Returns the port. Raises ``OSError`` when no port at all can be bound."""
    global _ran_out_said
    address = source_ip or ""
    for port in ANSWER_PORTS:
        try:
            sock.bind((address, port))
            return port
        except OSError:
            continue
    if not _ran_out_said:
        _ran_out_said = True
        log.info(
            "Every scan answer port (%s) is in use; a question leaves from "
            "another port, which a host firewall may not let answers back to.",
            range_token(),
        )
    sock.bind((address, 0))
    return sock.getsockname()[1]


def reply_ports(hints: Iterable[Any]) -> dict[int, list[str]]:
    """Each port a driver's device answers its UDP check on, with the names
    of the drivers that ask for it, sorted."""
    ports: dict[int, set[str]] = {}
    for hint in hints:
        probe = getattr(hint, "udp_probe", None)
        port = getattr(probe, "reply_port", None)
        if isinstance(port, int) and 0 < port < 65536:
            name = getattr(hint, "driver_name", "") or getattr(hint, "driver_id", "")
            ports.setdefault(port, set()).add(str(name))
    return {port: sorted(names) for port, names in sorted(ports.items())}


def record(data_dir: Path, hints: Iterable[Any]) -> None:
    """Write the drivers' reply ports for the helper when they changed.

    Never fatal: an answer the firewall drops costs a device its name in one
    scan, and ``closed`` says so."""
    entries = [
        {"port": port, "protocol": "udp", "reason": "Discovery answers for " + ", ".join(names)}
        for port, names in reply_ports(hints).items()
    ]
    path = Path(data_dir) / PORTS_FILENAME
    payload = {
        "comment": (
            "Ports devices answer Discovery on. Written by OpenAVC; read by "
            "the host firewall helper. Editing this file changes nothing a "
            "scan listens on."
        ),
        "ports": entries,
    }
    try:
        if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("ports") == entries:
            return
    except (OSError, ValueError, AttributeError):
        pass
    try:
        atomic_write_text(path, json.dumps(payload, indent=2) + "\n")
    except OSError as exc:
        log.warning("Could not write %s: %s", path, exc)


def closed(data_dir: Path, hints: Iterable[Any]) -> list[str]:
    """The ports a scan hears on that the host firewall has not opened, as
    ``port/udp`` words; empty where no firewall is managed here."""
    try:
        backend = (Path(data_dir) / FIREWALL_BACKEND).read_text(encoding="utf-8").strip()
        opened = set((Path(data_dir) / FIREWALL_RECORD).read_text(encoding="utf-8").split())
    except OSError:
        return []
    if backend in ("", "none"):
        return []
    wanted = fixed_tokens() + [f"{port}/udp" for port in reply_ports(hints)]
    return [token for token in wanted if token not in opened]


def closed_warning(shut: list[str]) -> str:
    """What a scan says when ``closed`` named ports."""
    words = [token.removesuffix("/udp") for token in shut]
    ports = words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]
    return (
        f"This computer's firewall is not yet open on UDP {'port' if len(words) == 1 else 'ports'} "
        f"{ports}, so devices that answer there may be missing. Restart OpenAVC to open "
        f"{'it' if len(words) == 1 else 'them'}."
    )
