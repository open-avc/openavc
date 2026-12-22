"""What a device's replacement keeps of what the device last reported: the
part of DeviceManager behind ``_readings_to_carry``, and the clearing of a
device's state keys when its instance goes.

A replacement (core/device_manager.py ``_replace_device``: an edit that
rebuilds the device, a driver update, its driver arriving, a retry) keeps
the device's readings while a driver runs it and the new settings run it on
the same driver at the same address (``device_config.reaches_same_unit``).
The take-down leaves them in the store (``_clear_device_state``), the new
driver starts each reading it declares at the value held
(``BaseDriver._held_reading``), and the ones it does not declare once it is
built are deleted (``_drop_uncarried``), but those of a child it may still
list.

The rule worth knowing before changing it: the same device on the same unit
has not stopped reporting what it reported, so a reading its new connection
reports the same changes nothing, and no trigger, script or panel watching it
hears a change the device never made. The rebuild reads as a drop and a
return. Another driver or another address may put another unit on the other
end, so its readings start again from nothing, as a disabled device's and a
removed one's do. ``connected`` and the platform's other keys are not
readings (``BaseDriver.reading_names``), and are cleared as before.

**A child the new instance lists only once the device answers** (a power
strip's outlets, a recorder's slots; ``readings_still_to_list``) has its
readings kept in the store until the driver registers it, which starts it at
the values held. They stay in the store, not beside it: a value taken out and
put back is a change to everything watching it. A child that never returns has
no driver to delete them, so they go once the device has been connected for
``LISTED_WITHIN_S`` without listing it (``drop_unlisted``), and with the
device's other keys before that. A device that is offline has not had the
chance to list anything, so the wait starts again with each connection.

From its host this needs ``state`` and ``_devices``; the host calls
``_init_readings`` from its ``__init__``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openavc.core.device_config import reaches_same_unit
from openavc.drivers.registry import get_driver_class

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

#: How long a device is connected before a child it has not listed again is
#: taken to be gone. Long enough for a driver that lists its children from a
#: poll to have polled twice at the slowest a driver is known to (two minutes).
LISTED_WITHIN_S = 300.0


@dataclass
class _Unlisted:
    """The readings kept for a device's children its driver has not listed."""

    names: frozenset[str]
    #: The subscription to the device's ``connected``, which the wait is on.
    watch: str
    timer: asyncio.TimerHandle | None = None

    def stop_timing(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None


class DeviceReadingsMixin:
    """The readings a replacement keeps, for ``DeviceManager`` (see the
    module docstring)."""

    state: StateStore
    _devices: dict[str, BaseDriver]

    def _init_readings(self) -> None:
        self._unlisted: dict[str, _Unlisted] = {}

    def _readings_to_carry(
        self, device_id: str, before: dict[str, Any], config: dict[str, Any],
    ) -> frozenset[str]:
        """The readings (``power``, ``zone.01.mode``) a replacement of the
        device keeps: each one its running instance declares, and each kept
        for a child it has not listed yet, when ``config`` runs it on the same
        unit (:func:`_runs_on_the_same_unit`); none when no driver runs it
        now."""
        driver = self._devices.get(device_id)
        if driver is None or not _runs_on_the_same_unit(before, config):
            return frozenset()
        waiting = self._unlisted.get(device_id)
        return frozenset(driver.reading_names()) | (waiting.names if waiting else frozenset())

    def _clear_device_state(self, device_id: str, keep: frozenset[str] = frozenset()) -> None:
        """Delete every ``device.<id>.*`` key but the readings in ``keep``."""
        self._stop_waiting_for_children(device_id)
        prefix = f"device.{device_id}."
        self.state.delete_batch(prefix + key for key in self.state.get_namespace(prefix) if key not in keep)

    def _drop_uncarried(
        self, device_id: str, carried: frozenset[str], driver: BaseDriver | None,
    ) -> None:
        """Delete each reading a replacement kept that ``driver``, the new
        instance (None when none runs the device), does not declare once it
        is built: one its new settings no longer name. Those of a child it may
        still list wait for it."""
        if not carried:
            return
        left = carried - (driver.reading_names() if driver is not None else set())
        waiting = driver.readings_still_to_list(left) if driver is not None else frozenset()
        self._delete_readings(device_id, left - waiting)
        if waiting:
            self._wait_for_children(device_id, waiting)

    def drop_unlisted(self, device_id: str) -> None:
        """Delete the readings kept for each child the device's driver has
        still not listed, and stop waiting for it: the device has been
        connected long enough to have listed it, or a simulator reported
        them."""
        waiting = self._stop_waiting_for_children(device_id)
        driver = self._devices.get(device_id)
        if waiting is not None:
            self._delete_readings(device_id, waiting.names - (driver.reading_names() if driver else set()))

    def _delete_readings(self, device_id: str, names: frozenset[str]) -> None:
        self.state.delete_batch(f"device.{device_id}.{name}" for name in sorted(names))

    def _wait_for_children(self, device_id: str, names: frozenset[str]) -> None:
        watch = self.state.subscribe(
            f"device.{device_id}.connected",
            lambda _key, _old, connected, _source: self._time_the_wait(device_id, bool(connected)),
        )
        self._unlisted[device_id] = _Unlisted(names, watch)

    def _time_the_wait(self, device_id: str, connected: bool) -> None:
        """Start the wait over as the device connects, and stop it as the
        connection goes."""
        waiting = self._unlisted.get(device_id)
        if waiting is None:
            return
        waiting.stop_timing()
        if connected:
            waiting.timer = asyncio.get_running_loop().call_later(
                LISTED_WITHIN_S, self.drop_unlisted, device_id,
            )

    def _stop_waiting_for_all_children(self) -> None:
        """End every wait, as the manager stops."""
        for device_id in list(self._unlisted):
            self._stop_waiting_for_children(device_id)

    def _stop_waiting_for_children(self, device_id: str) -> _Unlisted | None:
        """Forget what is kept for the device's unlisted children, its keys
        left to the caller."""
        waiting = self._unlisted.pop(device_id, None)
        if waiting is not None:
            waiting.stop_timing()
            self.state.unsubscribe(waiting.watch)
        return waiting


def _runs_on_the_same_unit(before: dict[str, Any], config: dict[str, Any]) -> bool:
    """Whether ``config`` runs the device ``before`` described on the same
    unit: enabled, on a driver installed here, at the same address on the
    same driver."""
    if not config.get("enabled", True):
        return False
    if get_driver_class(config.get("driver", "")) is None:
        return False
    return reaches_same_unit(before, config)
