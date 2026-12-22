"""Taking a device's connection over from the retry loop on request: Reconnect
for one clean attempt, a setup action for its whole run.

Reconnect (the device page's button; also how starting or stopping a
simulation hands a device over, and how a device that stopped retrying for a
missing program is retried once it is installed) ends any pause and any running
retry, starts from a clean slate (no failed-reconnect mark, no reason, no
attempt count), closes the driver and dials it once. A setup action brings its
own transport, so for its run the retry loop is stood down (``begin_setup``)
and handed back afterwards (``end_setup``); its ``request_reconnect``
reconnects the SAME driver instance (``reconnect_in_place``), so the handler's
``self`` stays valid. The three setup calls take the instance the run started
on and act on that instance only (core/setup_actions.py, ``SetupLease``). What
follows each attempt (the queued settings sent on success; the reason, and
retrying or waiting for a person, on failure) is the settle step's, the same
at every door (core/device_settle.py ``_settle_attempt``).

The rule worth knowing before changing it: whoever takes the connection over
puts the device on the intentional-disconnect list first, or closing its
transport reads as a drop and starts a retry loop racing the attempt. Reconnect
takes it off again when its one attempt ends, whatever happened; a setup action
holds it for the whole run, so ``reconnect_in_place`` leaves the list alone,
and its failure goes back to the handler rather than to the retry. The run's
end hands the device to the retry on the reason it stands on, so one whose
login was refused stays paused (more logins can trip a lockout).

Mixed into DeviceManager (core/device_manager.py). Logs under the device
manager's name, which is how the log view files a line as the device's.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from openavc.core.disconnect_marks import DisconnectMarks
from openavc.core.connection_fault import (
    DRIVER_FAULT_CODES, TRANSPORT_DISCONNECTED, ConnectionFaultError, default_fault_message,
)
from openavc.core.device_errors import DeviceNotFoundError
from openavc.core.device_records import DRIVER_FAILED, SETTINGS_FAILED
from openavc.core.device_settle import (
    RECONNECT, SETUP_END, SETUP_RECONNECT, Attempt, Settled,
)
from openavc.drivers.base import ConnectEndedError
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

# The device manager's logger: utils/log_buffer.py files a line under the
# device category by this name, and the device page shows that category.
log = get_logger("openavc.core.device_manager")


class DeviceManualReconnectMixin:
    """Reconnect, and a setup action's hold on the device's connection.

    Holds no state of its own. From its host (DeviceManager) it reads
    ``state``, ``_devices`` and ``_intentional_disconnect``, and asks
    ``_live_driver`` and ``_connect_driver``; ``is_paused`` and ``_end_pause``
    (core/device_pause.py); ``_cancel_reconnect`` and ``_forget_stopped_retry``
    (core/device_reconnect.py); the settle step every door's attempt goes
    through, ``_settle_attempt`` and ``_attempt_through`` (core/device_settle.py);
    ``_clear_offline_reason`` (core/device_away.py); ``_schedule_web_ui_probe``
    (core/device_web_ui.py), ``status_of`` and ``_retry_settings``
    (core/device_records.py), and ``_retry_build``
    (core/device_build_failures.py).
    """

    state: StateStore
    _devices: dict[str, BaseDriver]
    _intentional_disconnect: DisconnectMarks

    async def reconnect_device(self, device_id: str) -> None:
        """Force disconnect and reconnect a device. A device its driver could
        not set up is set up again (core/device_build_failures.py), and one
        whose settings could not be worked out is worked out again
        (core/device_records.py)."""
        retry = {
            DRIVER_FAILED: self._retry_build, SETTINGS_FAILED: self._retry_settings,
        }.get(self.status_of(device_id))
        if retry is not None:
            await retry(device_id)
            return
        driver = self._live_driver(device_id)
        # A manual reconnect overrides a test-panel pause — clear the pause
        # bookkeeping so the flag can't go stale and the TTL backstop can't
        # fire a redundant resume later.
        if self.is_paused(device_id):
            self._end_pause(device_id)
        # Cancel any existing auto-reconnect task first
        await self._cancel_reconnect(device_id)
        self._forget_stopped_retry(device_id)
        self._clear_offline_reason(device_id)
        # Suppress auto-reconnect during intentional disconnect
        mark = self._intentional_disconnect.add(device_id)
        try:
            # Reconnect is "try again" with nothing changed: a device dropped
            # for its silence keeps its sentence if this attempt gets no
            # answer either.
            with contextlib.suppress(Exception):
                await driver.disconnect_keeping_silence()
            await self._reconnect_once(device_id, driver)
            # Probed whether or not the control protocol connected, as at
            # bring-up. Stopping simulation hands a device back through here,
            # and one added while simulating has not been probed at its own
            # address yet.
            self._schedule_web_ui_probe(device_id)
        finally:
            self._intentional_disconnect.discard(device_id, mark)

    async def _reconnect_once(self, device_id: str, driver: BaseDriver) -> None:
        """Reconnect's one attempt, settled as every door's is: up sends the
        queued settings (the simulator's redirect reconnects through here
        too), and a failure goes to the reconnect loop unless the device
        refused its login, this action's one try."""
        await self._attempt_through(device_id, driver, RECONNECT)

    def _setup_instance(self, device_id: str, driver: BaseDriver) -> BaseDriver:
        """``driver``, while the device still runs it: a setup run acts on the
        instance it started on only. :class:`DeviceNotFoundError` otherwise."""
        if self._live_driver(device_id) is not driver:
            raise DeviceNotFoundError(f"Device '{device_id}' is no longer this instance")
        return driver

    async def begin_setup(self, device_id: str, driver: BaseDriver) -> None:
        """Suppress auto-reconnect for the duration of a setup action on
        ``driver``, the instance it started on.

        A setup action opens its own out-of-band transport, independent of the
        device's normal (often failing) one. Cancel any running reconnect loop
        and add the device to the intentional-disconnect set so the
        auto-reconnect machinery doesn't race the handler's own connection. The
        device's live transport (if any) is left untouched — an offline device
        is already down, and the handler doesn't use it. The exception is a
        connection the retry was still bringing up: cut off part way it would
        read online with nothing polling it, so it is closed and ``end_setup``
        starts the retry again. Pair with ``end_setup``.
        """
        self._setup_instance(device_id, driver)
        part_way = device_id in self._retry_dialing
        self._intentional_disconnect.add(device_id)
        await self._cancel_reconnect(device_id)
        if part_way:
            with contextlib.suppress(Exception):
                await driver.disconnect()

    async def end_setup(self, device_id: str, driver: BaseDriver) -> None:
        """Re-enable auto-reconnect after a setup action on ``driver``. If the
        device didn't come back online during the run (the handler didn't
        reconnect, or its reconnect failed), resume the normal auto-reconnect
        loop so it keeps trying, unless the device's standing reason is a
        refused login: the run was a person's action, and the loop's first
        attempt would send that login again. Nothing when the device no
        longer runs that instance: removed, or replaced by one that starts on
        its own terms.
        """
        if self._devices.get(device_id) is not driver:
            return
        self._intentional_disconnect.discard(device_id)
        if driver.get_state("connected"):
            return
        reason = self.state.get(f"device.{device_id}.offline_reason") or ""
        await self._settle_attempt(device_id, driver, SETUP_END, Attempt(standing=reason))

    async def reconnect_in_place(self, device_id: str, driver: BaseDriver) -> None:
        """Reconnect ``driver``, the instance a setup run holds, using its
        current config.

        Used by a setup action's ``request_reconnect`` after a config update —
        it reconnects the *same* driver instance (so the handler's `self` stays
        valid) with whatever settings ``request_config_update`` merged into
        ``self.config``. Does not touch the intentional-disconnect set: the
        setup runner owns that suppression for the whole run. Settled as
        every door's attempt is, except that a failure goes back to the
        handler rather than to the retry: on success the settings queued
        while the device was away go out before the handler goes on; a
        failure publishes ``connected`` and why (the card says it at once,
        and ``end_setup`` reads a refused login there), then raises: what
        the connect raised, or, for a connection that closed before the
        device came up, a :class:`ConnectionFaultError` with the card's
        reason (a plain ``ConnectionError`` for a code no driver may name). The
        queue then waits for the next connect. A bridge-routed device whose
        bridge is down is not a failure: it waits on its bridge.
        :class:`DeviceNotFoundError` when the device no longer runs that
        instance.
        """
        self._setup_instance(device_id, driver)
        self._forget_stopped_retry(device_id)
        self._clear_offline_reason(device_id)
        try:
            await driver.disconnect()
        except Exception:
            pass
        try:
            await self._connect_driver(device_id, driver)
        except ConnectEndedError:
            raise  # ended by a removal or a replacement meanwhile
        except Exception as e:
            await self._settle_attempt(device_id, driver, SETUP_RECONNECT, Attempt(error=e))
            raise
        if await self._settle_attempt(device_id, driver, SETUP_RECONNECT) is Settled.HANDED_BACK:
            raise self._closed_before_up(device_id)

    def _closed_before_up(self, device_id: str) -> ConnectionError:
        """What a setup action's reconnect raises when the connection closed
        before the device came up: the fault its card now gives, typed as a
        connect that raised it would be when a driver may name that code."""
        code = self.state.get(f"device.{device_id}.offline_reason") or TRANSPORT_DISCONNECTED
        message = self.state.get(f"device.{device_id}.offline_detail") or default_fault_message(code)
        if code in DRIVER_FAULT_CODES:
            return ConnectionFaultError(message, code=code)
        return ConnectionError(message)
