"""What follows a connect attempt, whichever door made it: the part of
DeviceManager every door hands its attempt to.

Seven doors try to connect a device: its bring-up, a drop, the retry loop
(core/device_reconnect.py), Reconnect, a resume after a pause, a setup
action's own reconnect, and the end of a setup action, which hands the device
back to the retry. Each hands what its attempt came to (an ``Attempt``) to
``_settle_attempt``, and says only what is its own (a ``ConnectDoor``): its
log lines, and whether a failure goes back to its caller.

The rule worth knowing before changing it: a connect that returned is up only
when the device is. One whose connection closed again while it was starting
up failed (connect() logs its start-up steps' failures rather than raising),
and a bridge-routed device under a down bridge waits on its bridge, which
brings it back. Up clears the reason, the stopped mark and the attempt count,
then sends the settings queued while the device was away; a close while they
go is a failure too. A failure publishes ``connected`` and why, then the
retry has it, a refused login stops it at once (more logins can trip a
lockout), or, counted by the loop, a fault only a person can clear stops it
after its tries. A door never settles its own attempt: each one that did
left a different part out.

Mixed into DeviceManager (core/device_manager.py). Logs under the device
manager's name, which is how the log view files a line as the device's.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING, Any

from openavc.core.connection_hold import NO_HOLD
from openavc.drivers.base import ConnectEndedError
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from collections.abc import Collection

    from openavc.core.device_reconnect import _ReconnectRun
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

# The device manager's logger: utils/log_buffer.py files a line under the
# device category by this name, and the device page shows that category.
log = get_logger("openavc.core.device_manager")


class Settled(Enum):
    """Where a connect attempt left the device once it was settled."""

    UP = "up"  # connected, its queued settings sent
    RETRYING = "retrying"  # the retry loop has it
    STOPPED = "stopped"  # waits for a person to change something
    ON_BRIDGE = "on_bridge"  # its bridge is down, and brings it back itself
    HANDED_BACK = "handed_back"  # failed, and gone back to the door's caller


@dataclass(frozen=True)
class ConnectDoor:
    """A way in to a device's connection, and the little that is its own.

    ``failed`` is the line a raised attempt logs, ``up`` the line a connected
    one logs, and ``closed`` the line a connection that closed before the
    device came up logs as it is retried (``{device}`` and ``{why}`` filled
    in, "" for none). ``hands_back`` is a setup run's reconnect: its failure
    goes back to the handler, and the run's end hands the device to the
    retry.
    """

    failed: str = ""
    up: str = ""
    closed: str = "[{device}] The connection closed before the device came up; retrying"
    hands_back: bool = False


@dataclass(frozen=True)
class Attempt:
    """What a door's attempt came to, as it hands it to the settle step.

    The connect returned (the settle step then asks whether the device is
    up), it raised ``error``, the connection ``closed`` with no exception (why
    is classified from what the driver kept), or, at the end of a setup run,
    the reason the device already stands on (``standing``), which is not
    classified again. ``run`` is the retry loop's own, on its attempts only:
    the loop counts their failures and says only some of them.
    """

    error: BaseException | None = None
    closed: bool = False
    standing: str | None = None
    run: _ReconnectRun | None = None

    @property
    def returned(self) -> bool:
        return self.error is None and not self.closed and self.standing is None

    @property
    def said(self) -> bool:
        """Whether this attempt is said in the log: every door's is, and the
        loop's first few and then a heartbeat."""
        return self.run is None or self.run.noisy


RETURNED = Attempt()
CLOSED = Attempt(closed=True)

# The doors. Their lines are the device log's, filed under the device by its
# id (utils/log_buffer.py reads each of these shapes).
BRING_UP = ConnectDoor(failed="Failed to connect '{device}': {why}")
DROP = ConnectDoor(closed="[{device}] Transport disconnected — starting auto-reconnect")
RETRY = ConnectDoor(
    failed="[{device}] Reconnect failed: {why}", up="[{device}] Reconnected successfully",
)
RECONNECT = ConnectDoor(
    failed="Reconnect failed for {device}: {why}", up="Reconnected device: {device}",
)
RESUME = ConnectDoor(
    failed="resume_device: connect failed for {device}: {why}",
    up="Resumed device: {device}",
)
SETUP_RECONNECT = ConnectDoor(hands_back=True)
SETUP_END = ConnectDoor()


class DeviceSettleMixin:
    """THE settle step: what follows a connect attempt, for every door.

    Holds no state of its own. From its host (DeviceManager) it reads
    ``state``, and asks ``_connect_driver``; ``_set_device_state``,
    ``_set_offline_reason``, ``_clear_offline_reason`` and ``_failure_text``
    (core/device_away.py); ``_note_bridge_offline_if_down``
    (core/device_bridges.py); ``_apply_pending_settings``
    (core/pending_settings.py); and ``_paused_for_refused_login``,
    ``_forget_stopped_retry``, ``_start_reconnect``, ``_retry_goes_on`` and
    ``_note_reconnected`` (core/device_reconnect.py).
    """

    state: StateStore
    # Set by the engine to the trigger engine's: a rebuild's connection is
    # judged once, at its first connect's outcome (core/connection_hold.py).
    # A bare manager holds nothing.
    connection_hold: Any = NO_HOLD

    async def _settle_attempt(
        self, device_id: str, driver: BaseDriver, door: ConnectDoor,
        attempt: Attempt = RETURNED,
    ) -> Settled:
        """Settle what ``door``'s ``attempt`` on ``driver`` came to. The first
        attempt of the instance a rebuild built is the rebuild's outcome
        (core/connection_hold.py)."""
        if attempt.returned:
            settled = await self._settle_returned(device_id, driver, door, attempt)
        else:
            settled = self._settle_failed(device_id, driver, door, attempt)
        self.connection_hold.settle(device_id, driver)
        return settled

    async def _settle_first(
        self, device_id: str, driver: BaseDriver, attempt: Attempt | None,
    ) -> None:
        """Settle a bring-up's first attempt. None when a Reconnect, a pause
        or a removal ended it: that door owns the device now. A Reconnect's
        own attempt settles a rebuild's hold and a removal drops it, so only
        a pause ends it here, on the connection as it stands."""
        if attempt is None:
            if self.is_paused(device_id):
                self.connection_hold.settle(device_id, driver)
            return
        await self._settle_attempt(device_id, driver, BRING_UP, attempt)

    def _settle_skipped(self, device_ids: Collection[str]) -> None:
        """A bring-up round dialed none of these: their rebuilds' holds end on
        the connection as published."""
        for device_id in device_ids:
            self.connection_hold.settle(device_id)

    async def _add_again(
        self, config: dict[str, Any], carried: Any, readings: frozenset[str], defer_connect: bool,
    ) -> None:
        """Add a rebuilt device again (``add_device``). A rebuild with no
        connect still to come (waiting for its driver, paused, not set up)
        ends its hold on the connection as published, and one left for the
        bring-up round at its first attempt. One that turns the device off
        judges nothing: it is switched off on purpose."""
        device_id = config["id"]
        try:
            await self.add_device(
                config, carry_pause=carried, carry_readings=readings, defer_connect=defer_connect,
            )
        finally:
            if not config.get("enabled", True):
                self.connection_hold.drop(device_id)
            elif device_id not in self._deferred_connects:
                self.connection_hold.settle(device_id)

    async def _attempt_through(
        self, device_id: str, driver: BaseDriver, door: ConnectDoor,
    ) -> Settled | None:
        """Dial once through ``door`` and settle what followed. None when a
        Reconnect, a pause or a removal ended the attempt, or came before it
        dialed: that door owns the device now. An instance removed or
        replaced meanwhile keeps nothing it opened."""
        if not await self._discard_if_superseded(device_id, driver):
            return None
        attempt = RETURNED
        try:
            await self._connect_driver(device_id, driver)
        except ConnectEndedError:
            await self._discard_if_superseded(device_id, driver)
            return None
        except Exception as e:
            attempt = Attempt(error=e)
        if not await self._discard_if_superseded(device_id, driver):
            return None
        if await self._closed_for_pause(device_id, driver):
            return None
        return await self._settle_attempt(device_id, driver, door, attempt)

    async def _closed_for_pause(self, device_id: str, driver: BaseDriver) -> bool:
        """Close the connection of a device paused before it was dialed, which
        the pause found nothing open to close for. True when it was paused."""
        if not self.is_paused(device_id):
            return False
        with contextlib.suppress(Exception):
            await driver.disconnect()
        return True

    async def _settle_returned(
        self, device_id: str, driver: BaseDriver, door: ConnectDoor, attempt: Attempt,
    ) -> Settled:
        """The connect returned: up, waiting on its bridge, or closed again."""
        closed = replace(attempt, closed=True)
        if not driver.get_state("connected"):
            if self._note_bridge_offline_if_down(device_id, driver, driver.config or {}):
                return Settled.ON_BRIDGE
            return self._settle_failed(device_id, driver, door, closed)
        if door.up:
            log.info(door.up.format(device=device_id))
        if attempt.run is not None:
            self._note_reconnected(device_id)
        self._clear_offline_reason(device_id)
        self._forget_stopped_retry(device_id)
        await self._apply_pending_settings(device_id)
        if not driver.get_state("connected"):
            return self._settle_failed(device_id, driver, door, closed)
        return Settled.UP

    def _settle_failed(
        self, device_id: str, driver: BaseDriver, door: ConnectDoor, attempt: Attempt,
    ) -> Settled:
        """The attempt failed: publish why, say it, then decide what next."""
        code = self._publish_failure(device_id, driver, attempt)
        self._say_failed(device_id, door, attempt)
        if door.hands_back:
            return Settled.HANDED_BACK
        if self._paused_for_refused_login(device_id, code):
            return Settled.STOPPED
        return self._back_to_retry(device_id, door, attempt, code)

    def _publish_failure(
        self, device_id: str, driver: BaseDriver, attempt: Attempt,
    ) -> str:
        """Publish a failed attempt's ``connected`` and its classified reason,
        and return the code. A standing reason is already published, and is
        not classified again."""
        if attempt.standing is not None:
            return attempt.standing
        self._set_device_state(device_id, "connected", False)
        return self._set_offline_reason(device_id, driver, exc=attempt.error)

    def _say_failed(self, device_id: str, door: ConnectDoor, attempt: Attempt) -> None:
        """The door's line for an attempt that raised, when it is said."""
        if attempt.error is None or not attempt.said:
            return
        if door.failed:
            why = self._failure_text(device_id, attempt.error)
            log.warning(door.failed.format(device=device_id, why=why))

    def _say_closed(self, device_id: str, door: ConnectDoor, attempt: Attempt) -> None:
        """The door's line for a connection that closed before the device
        came up, as it is retried, when it is said."""
        if attempt.closed and attempt.said:
            log.info(door.closed.format(device=device_id))

    def _back_to_retry(
        self, device_id: str, door: ConnectDoor, attempt: Attempt, code: str,
    ) -> Settled:
        """The retry has it: the loop's own attempt goes on or stops on its
        count, and any other door's starts the loop."""
        if attempt.run is None:
            self._say_closed(device_id, door, attempt)
            self._start_reconnect(device_id)
            return Settled.RETRYING
        verdict = self._retry_goes_on(device_id, code, attempt.run)
        if verdict is Settled.RETRYING:
            self._say_closed(device_id, door, attempt)
        return verdict
