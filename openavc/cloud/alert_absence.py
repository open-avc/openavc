"""When each device was last heard from, for the alert monitor's absence rules.

A device is heard from when its driver writes a reading, whether or not the
value moved: the state store tells of a change only, and a projector that
answers the same thing all afternoon is reporting. So the time is the later of
two: the last change to one of its readings, and the driver's own record of
its last write (``BaseDriver.last_report``), asked of the device manager
through ``read_reports_from``.

What the platform writes about a device (its fault, its reconnect count, its
name) is not the device reporting, except that it connected, or that a child
of it is online. A device seen only through those is timed from when it was
first seen. Being away on purpose starts the time again when it ends.

Times are monotonic, like every wait in cloud/alert_monitor.py.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from openavc.drivers.spec import PLATFORM_DEVICE_KEYS

# The keys a device's (or a child's) reachability is published under. A rule
# on one of these keys of a device away on purpose neither arms nor fires.
PRESENCE_PROPS = frozenset({
    "connected", "online", "presence", "offline_reason", "offline_detail", "reconnect_attempt",
})

#: The device manager's answer to when a device's driver last wrote a reading.
Reports = Callable[[str], float | None]


def _from_the_device(parts: list[str], value: Any) -> bool:
    """Whether a change to a device's key, split on its dots, is the device
    reporting rather than the platform's word about it."""
    name = parts[-1]
    if name in ("connected", "online"):
        return value is True
    return not (name in PRESENCE_PROPS or (len(parts) == 3 and name in PLATFORM_DEVICE_KEYS))


class LastHeard:
    """When each device was last heard from (the module docstring has the rule)."""

    def __init__(self) -> None:
        self._at: dict[str, float] = {}
        self._reports: Reports | None = None

    def read_reports_from(self, reports: Reports) -> None:
        """Ask ``reports`` (the device manager's ``last_report``) for a driver's last write."""
        self._reports = reports

    def changed(self, parts: list[str], value: Any, *, excused: bool) -> None:
        """Follow a change to a device's key. ``excused``: it is part of the
        device being away on purpose, or the end of it."""
        now = time.monotonic()
        if excused or _from_the_device(parts, value):
            self._at[parts[1]] = now
        else:
            self._at.setdefault(parts[1], now)

    def forget(self, device_id: str) -> None:
        """The device was deleted, or taken down to be set up again."""
        self._at.pop(device_id, None)

    def times(self) -> dict[str, float]:
        """Every device seen and not deleted since, with when it was last heard from."""
        if self._reports is not None:
            for device_id, at in self._at.items():
                self._at[device_id] = max(at, self._reports(device_id) or at)
        return dict(self._at)
