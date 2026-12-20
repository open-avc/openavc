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
built are deleted (``_drop_uncarried``).

The rule worth knowing before changing it: the same device on the same unit
has not stopped reporting what it reported, so a reading its new connection
reports the same changes nothing, and no trigger, script or panel watching it
hears a change the device never made. The rebuild reads as a drop and a
return. Another driver or another address may put another unit on the other
end, so its readings start again from nothing, as a disabled device's and a
removed one's do. ``connected`` and the platform's other keys are not
readings (``BaseDriver.reading_names``), and are cleared as before. A child
the new instance lists only once the device answers has nothing kept for it:
nothing would ever take back a reading kept for a child that never returns.

From its host this needs ``state`` and ``_devices``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from openavc.core.device_config import reaches_same_unit
from openavc.drivers.registry import get_driver_class

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver


class DeviceReadingsMixin:
    """The readings a replacement keeps, for ``DeviceManager`` (see the
    module docstring)."""

    state: StateStore
    _devices: dict[str, BaseDriver]

    def _readings_to_carry(
        self, device_id: str, before: dict[str, Any], config: dict[str, Any],
    ) -> frozenset[str]:
        """The readings (``power``, ``zone.01.mode``) a replacement of the
        device keeps: each one its running instance declares, when ``config``
        runs it on the same unit (:func:`_runs_on_the_same_unit`); none when
        no driver runs it now."""
        driver = self._devices.get(device_id)
        if driver is None or not _runs_on_the_same_unit(before, config):
            return frozenset()
        return frozenset(driver.reading_names())

    def _clear_device_state(self, device_id: str, keep: frozenset[str] = frozenset()) -> None:
        """Delete every ``device.<id>.*`` key but the readings in ``keep``."""
        prefix = f"device.{device_id}."
        for key in self.state.get_namespace(prefix):
            if key not in keep:
                self.state.delete(f"{prefix}{key}")

    def _drop_uncarried(
        self, device_id: str, carried: frozenset[str], driver: BaseDriver | None,
    ) -> None:
        """Delete each reading a replacement kept that ``driver``, the new
        instance (None when none runs the device), does not declare once it
        is built: one its new settings no longer name, a child it has not
        listed yet."""
        if not carried:
            return
        declared = driver.reading_names() if driver is not None else set()
        prefix = f"device.{device_id}."
        for name in carried - declared:
            self.state.delete(f"{prefix}{name}")


def _runs_on_the_same_unit(before: dict[str, Any], config: dict[str, Any]) -> bool:
    """Whether ``config`` runs the device ``before`` described on the same
    unit: enabled, on a driver installed here, at the same address on the
    same driver."""
    if not config.get("enabled", True):
        return False
    if get_driver_class(config.get("driver", "")) is None:
        return False
    return reaches_same_unit(before, config)
