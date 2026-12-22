"""The safety net under a static address set from another computer.

A mistyped address that is still a valid one comes up without complaint, so
nothing rolls it back, and the device is on an address nobody can reach. A
change made over the network is therefore watched when the Programmer asks for
that (``go_back_unless_opened`` on ``POST /api/system/network/ipv4``, on
unless the person turns it off to prepare a device for another network). The
marker, ``network-safety-net.json`` beside system.json, holds the connection,
the new address and the settings it had before.

**Kept** by opening the Programmer once the change is made: it calls
``POST /api/system/network/confirm`` whenever it connects, and every few
seconds after making the change, and it can only be heard at an address that
works: the new one, or OpenAVC Cloud's Remote Access. Asking for another
network change keeps it too: whoever asked can reach the device.

**Goes back** after :data:`DEADLINE_SECONDS` with neither: the earlier
settings are put back and a notice is left for the next Programmer load. A
connection whose settings changed some other way meanwhile is left alone.

Not offered (:func:`minutes_offered`) for an automatic address, which cannot
be mistyped and is already rolled back when no lease comes; for a change made
at the device's own screen, where the person is beside it and an installer who
walks away must not have it undone; or on a host whose backend cannot put
settings back.

The window is counted in running time, from the first tick that sees the
change made, and whole again after a restart or a power cycle. Never by the
clock on the wall: a device that takes its time from the network can jump
weeks ahead the moment its new address works, which would undo a good change.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from openavc.safety_net_files import SafetyNetFiles
from openavc.system.network import NetworkBackend
from openavc.utils.logger import get_logger

log = get_logger(__name__)

FILES = SafetyNetFiles("network-safety-net.json", "network-notice.json")
DEADLINE_SECONDS = 600
#: How long after settings that could not be put back they are tried again.
RETRY_SECONDS = 60

# The armed marker or None; the marker gone; the "went back" sentence, once.
read = FILES.read
disarm = FILES.disarm
take_notice = FILES.take_notice

_now = time.monotonic


class _Process:
    """What this process knows of the change on disk."""

    applying = False  # the change is being made: a page heard now is at the old address
    due_at: dict[str, float] = {}  # by the marker's id, on _now's clock


def reset() -> None:
    """Tests: as a process that has just started."""
    _Process.applying = False
    _Process.due_at = {}


def minutes_offered(backend: NetworkBackend, method: str, *, at_the_device: bool) -> int | None:
    """How long the Programmer has to be opened before the change goes back,
    or None where going back is not offered."""
    if method != "manual" or at_the_device or not backend.can_restore_ipv4:
        return None
    return DEADLINE_SECONDS // 60


async def apply_watched(
    data_dir: Path,
    backend: NetworkBackend,
    connection: str,
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Make the change (``settings`` as ``set_ipv4`` takes them) with the net
    under it; the backend's own answer. A change the person was told would go
    back is not made without the means to: refused when the settings before it
    cannot be read, and OSError, with nothing changed, when the marker cannot
    be written."""
    address = settings["address"]
    previous = await backend.ipv4_config(connection)
    if previous is None:
        return {"ok": False, "error": f"The current settings of '{connection}' could not be read."}
    FILES.write(data_dir, {
        "id": uuid.uuid4().hex, "connection": connection, "address": address, "previous": previous,
    })
    _Process.applying = True
    try:
        result = await backend.set_ipv4(connection, **settings)
    finally:
        _Process.applying = False
    if not result.get("ok"):
        disarm(data_dir)
    else:
        log.info(
            "'%s' is now %s; going back to %s unless the Programmer is opened within %d minutes",
            connection, _ip(address), _previous_words(previous, address), DEADLINE_SECONDS // 60,
        )
    return result


def changing() -> bool:
    """Whether a watched change is being made now. A page heard meanwhile may
    be at either address, so it keeps nothing and is told to ask again."""
    return _Process.applying


def confirm(data_dir: Path) -> str | None:
    """Keep the new address. The sentence the Programmer shows once, or None
    when no change was waiting."""
    marker = read(data_dir)
    if marker is None or _Process.applying:
        return None
    disarm(data_dir)
    kept = _ip(marker["address"])
    log.info("Network address %s confirmed", kept)
    return f"Kept: this device's address is {kept}."


async def tick(
    data_dir: Path,
    get_backend: Callable[[], NetworkBackend | None],
    *,
    now: float | None = None,
) -> bool:
    """Go back when the window has passed. True when it did."""
    marker = read(data_dir)
    if marker is None or _Process.applying:
        return False
    now = _now() if now is None else now
    if now < _Process.due_at.setdefault(marker["id"], now + DEADLINE_SECONDS):
        return False
    _Process.due_at[marker["id"]] = now + RETRY_SECONDS  # unless this try does it
    backend = await asyncio.to_thread(get_backend)
    if backend is None or not backend.can_restore_ipv4 or not await _still_as_set(backend, marker):
        disarm(data_dir)
        return False
    result = await backend.restore_ipv4(marker["connection"], marker["previous"])
    if not result.get("ok"):
        log.error("Could not put the network settings of '%s' back: %s",
                  marker["connection"], result.get("error"))
        return False
    _went_back(data_dir, marker)
    return True


async def _still_as_set(backend: NetworkBackend, marker: dict[str, Any]) -> bool:
    config = await backend.ipv4_config(marker["connection"])
    return config is not None and config["method"] == "manual" and marker["address"] in config["addresses"]


def _went_back(data_dir: Path, marker: dict[str, Any]) -> None:
    message = (
        f"This device went back to {_previous_words(marker['previous'], marker['address'])} "
        f"because nobody opened the Programmer at {_ip(marker['address'])} "
        f"within {DEADLINE_SECONDS // 60} minutes."
    )
    log.warning("Network address: %s", message)
    # The marker first: settings already back must not be put back again
    # because the notice could not be written.
    disarm(data_dir)
    try:
        FILES.leave_notice(data_dir, message)
    except OSError:
        log.warning("Could not leave the notice for the Programmer", exc_info=True)


def _ip(address: str) -> str:
    return address.split("/")[0]


def _previous_words(previous: dict[str, Any], address: str) -> str:
    """The earlier settings, inside a sentence."""
    if previous["method"] != "manual":
        return "an automatic (DHCP) address"
    was = _ip(next(iter(previous["addresses"]), ""))
    return was if was and was != _ip(address) else "its previous network settings"
