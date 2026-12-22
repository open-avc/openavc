"""Letting go of every device at a stop: the part of DeviceManager behind
``disconnect_all``, and what it is waiting on while it runs.

The stop's devices stage (``core/engine_lifecycle.py``) runs ``disconnect_all``
against the stop's bound. It takes the devices together, so one that is slow
to close does not use up the others' time: each one's work is ended
(``_retire``, core/device_retire.py), then each running reconnect is cancelled
and waited for, then the devices are disconnected, a bridge after the ones
that may be reached through it. A device that holds any of those steps holds
the stage, so each step under way is noted (``_stop_step``), and a stop that
leaves the stage at its bound names a device still going and what it was doing (``stop_waits_on``, the stage's ``waiting_on``):
"Hall Display (d1) was still ending its reconnect".

Mixed into DeviceManager (core/device_manager.py).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any

from openavc.core.disconnect_marks import DisconnectMarks
from openavc.core.device_retire import RETIRED_STOPPING
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.drivers.base import BaseDriver

log = get_logger("openavc.core.device_manager")


class DeviceStopMixin:
    """``disconnect_all`` and ``stop_waits_on``, for DeviceManager. From its
    host it reads ``_devices``, ``_device_configs``, ``_reconnect_tasks`` and
    ``_intentional_disconnect``, and asks ``_retire``, ``_cancel_reconnect``
    and the cancels of the pause expiries, the waits for a device's children,
    web-UI probes and read-back watchers."""

    _devices: dict[str, BaseDriver]
    _device_configs: dict[str, dict[str, Any]]
    _reconnect_tasks: dict[str, asyncio.Task]
    _intentional_disconnect: DisconnectMarks
    # The devices disconnect_all is waiting on, and what each is doing.
    _stop_waiting: dict[str, str] | None = None

    async def disconnect_all(self) -> None:
        """Disconnect all devices gracefully (called at shutdown)."""
        # First, so no pause runs out and brings its device back meanwhile.
        self._cancel_all_pause_expiries()
        self._stop_waiting_for_all_children()
        await self._stop_together("ending what it was running", {
            device_id: self._retire(device_id, RETIRED_STOPPING) for device_id in self._devices
        })
        # Cancel all reconnect tasks first — await each so loops finish cleanly
        await self._stop_together("ending its reconnect", {
            device_id: self._cancel_reconnect(device_id) for device_id in self._reconnect_tasks
        })
        # Cancel any in-flight web-UI probes so they don't outlive shutdown.
        self._cancel_web_ui_probes()
        # Same for read-back watchers: the retire step ended each device's,
        # and this ends one a connect already under way started since. A
        # setting still unconfirmed at shutdown stays queued and is re-sent on
        # the next start, which is the answer this whole mechanism exists to
        # give.
        self._cancel_all_pending_confirms()

        # Mark every device as an intentional disconnect BEFORE closing it.
        # driver.disconnect() closes the transport, whose drop callback emits
        # device.disconnected.<id>, which _on_device_disconnected reads as a
        # device that fell over and answers by starting a reconnect loop — so
        # without this, shutting down starts one loop per device, right after
        # the cancel pass above cleared them. Nothing normally notices because
        # the only caller is Engine.stop() and the process exits behind it;
        # a stop that isn't followed by process exit leaves the loops retrying
        # for about an hour. This is the set that exists for exactly this. It
        # is not cleared afterwards, because the transport's drop callback
        # emits its event through a scheduled task that can land well after
        # this method returns; add_device clears the mark instead, so a manager
        # that is started again reconnects normally.
        self._intentional_disconnect.update(self._devices)

        for bridges in (False, True):
            await self._stop_together("disconnecting", {
                device_id: driver.disconnect() for device_id, driver in self._devices.items()
                if bool(getattr(driver, "is_bridge", False)) is bridges
            })

    async def _stop_together(self, doing: str, steps: dict[str, Awaitable[Any]]) -> None:
        """Every device's part of one step, at once. One that fails is logged,
        and the others finish."""
        ends = await asyncio.gather(
            *(self._stop_step(device_id, doing, step) for device_id, step in steps.items()),
            return_exceptions=True,
        )
        for device_id, end in zip(steps, ends):
            if isinstance(end, Exception):
                log.error(f"Error {doing} '{device_id}'", exc_info=end)

    async def _stop_step(self, device_id: str, doing: str, step: Awaitable[Any]) -> None:
        """Await one device's part of the stop, noted for ``stop_waits_on``."""
        if self._stop_waiting is None:
            self._stop_waiting = {}
        self._stop_waiting[device_id] = doing
        try:
            await step
        finally:
            self._stop_waiting.pop(device_id, None)

    def stop_waits_on(self) -> str | None:
        """A device ``disconnect_all`` is waiting on and what it is doing
        there (``Hall Display (d1) was still disconnecting``), or None."""
        if not self._stop_waiting:
            return None
        device_id, doing = next(iter(self._stop_waiting.items()))
        name = (self._device_configs.get(device_id) or {}).get("name") or device_id
        label = device_id if name == device_id else f"{name} ({device_id})"
        return f"{label} was still {doing}"
