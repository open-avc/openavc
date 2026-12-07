"""
OpenAVC DeviceManager — manages all device driver instances.

What it keeps itself: each device's lifecycle (add, the deferred bring-up,
edit, remove, shutdown), the config it was handed and the live driver it built
from it, a driver reload, the connect and drop events, and the one dial every
door goes through (``_connect_driver``): a missing simulator never falls
through to physical control, and a USB-serial device is dialled only through
its own adapter. What a device keeps when its instance is swapped (an edit, a
driver reload, a retry) is ``_replace_device``; ``remove_device`` forgets it.

The rule worth knowing before changing it: a driver gets its OWN copy of its
config, because the copy kept here is what the project reconcile compares
against, and a live driver writes into its own. A caller that changes a running
device's connection or protocol config, and writes it into the project, moves
both copies (``merge_live_config``), or the next reconcile reads the skew as an
edit and re-adds the device; a driver follows what changed in its own copy.

Its other jobs live in their own modules, mixed in so every name stays on the
manager: sending a command (device_commands.py), retrying a dropped device
(device_reconnect.py), Reconnect and a setup action's hold on the connection
(device_manual_reconnect.py), ending the work that holds an instance before
it goes (device_retire.py), saying why a device is away (device_away.py),
writing settings, live or queued (pending_settings.py), the Open Web UI page
(device_web_ui.py), devices on a bridge port (device_bridges.py), a device
paused on purpose (device_pause.py), the one record of every project device
and its state, a device whose settings could not be worked out included
(device_records.py, which every reader asks), devices waiting for their driver
(device_orphans.py), devices their driver could not set up
(device_build_failures.py) and what the manager says about its devices, their
settings included (device_info.py). The checks a command passes before its
driver are core/command_gates.py, and what the doors raise is
core/device_errors.py, whose names this module re-exports.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TYPE_CHECKING

from openavc.core.bridge_binding import bridge_binding
from openavc.core.connection_fault import (
    INVALID_CONFIG,
    ConnectionFault,
    ConnectionFaultError,
    SimulatorGap,
    no_simulator_fault,
)
from openavc.core.device_away import DeviceAwayMixin
from openavc.core.device_bridges import DeviceBridgesMixin
from openavc.core.device_build_failures import DeviceBuildFailuresMixin
from openavc.core.device_commands import DeviceCommandsMixin
from openavc.core.device_errors import (  # noqa: F401  (re-exported: the path the platform imports)
    DeviceNotFoundError,
    DriverBuildError,
    NoSimulatorError,
    device_asleep,
    device_restarting,
    failed_command,
    mark_failed_command,
    not_connected,
)
from openavc.core.device_info import DeviceInfoMixin
from openavc.core.device_manual_reconnect import DeviceManualReconnectMixin
from openavc.core.device_orphans import DeviceOrphansMixin
from openavc.core.device_records import DISABLED, DRIVER_FAILED, RUNNING, DeviceRecordsMixin
from openavc.core.device_retire import (
    RETIRED_REMOVED,
    RETIRED_REPLACED,
    RETIRED_STOPPING,
    DeviceRetireMixin,
)
from openavc.core.device_pause import (  # noqa: F401  (the constants re-exported)
    PAUSE_TTL,
    PAUSED_FOR_AUDIT,
    PAUSED_FOR_LIVE_TEST,
    CarriedPause,
    DevicePauseMixin,
)
from openavc.core.device_reconnect import DeviceReconnectMixin
from openavc.core.device_settle import (
    BRING_UP, CLOSED, DROP, RETURNED, Attempt, DeviceSettleMixin,
)
from openavc.core.device_web_ui import DeviceWebUiMixin
from openavc.core.pending_settings import PendingSettingsMixin
from openavc.drivers.base import ConnectEndedError
from openavc.drivers.registry import get_driver_class
from openavc.drivers.transport_choice import declared_transport
from openavc.core.device_sync import bridges_first
from openavc.core.event_bus import EventBus
from openavc.core.installed_equipment import driver_label
from openavc.core.state_store import StateStore
from openavc.core.device_traffic import get_traffic_recorder
from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.logger import get_logger

log = get_logger(__name__)


if TYPE_CHECKING:
    from openavc.drivers.base import BaseDriver


def _device_id_of(event: str) -> str | None:
    """The device id that ends a ``device.<what>.<id>`` event name."""
    parts = event.split(".", 2)
    return parts[2] if len(parts) == 3 else None


def _log_bring_up_failures(failures) -> None:
    """Log each (device id, error) a bring-up round could not dial."""
    for did, error in failures:
        log.error(f"Bringing up device '{did}' failed: {error}")


class DeviceManager(
    DeviceAwayMixin, DeviceReconnectMixin, DeviceSettleMixin, PendingSettingsMixin,
    DeviceWebUiMixin,
    DeviceBridgesMixin, DevicePauseMixin, DeviceRecordsMixin, DeviceOrphansMixin,
    DeviceBuildFailuresMixin, DeviceInfoMixin, DeviceCommandsMixin, DeviceManualReconnectMixin,
    DeviceRetireMixin,
):
    """Manages all device driver instances."""

    def __init__(self, state: StateStore, events: EventBus):
        self.state = state
        self.events = events
        self.installed_equipment = None
        # What the loaded project says the retry interval should be, or None
        # when it says nothing. Set by the Engine wherever a project is
        # applied, so it follows a save or a cloud push without a restart.
        self.project_reconnect_interval: float | None = None
        self._devices: dict[str, BaseDriver] = {}
        self._device_configs: dict[str, dict[str, Any]] = {}
        self._init_reconnect()
        self._init_records()
        self._intentional_disconnect: set[str] = set()  # suppress auto-reconnect
        # The device a stop's disconnect_all is waiting on, and what it is
        # doing there (stop_waits_on).
        self._stop_waiting: tuple[str, str] | None = None
        # Registered but not yet dialed — see add_device(defer_connect=True)
        # and bring_up(). A project save registers its devices inside the
        # request and connects them after it has answered.
        self._deferred_connects: set[str] = set()
        self._init_pause()
        self._init_retire()
        self._init_web_ui()
        self._init_pending()
        self._init_away()
        # Set by SimulationManager while a simulated bench is running: given a
        # device id, returns why that device has no simulator (and so was
        # never redirected), else None. Such a device fails against its REAL
        # address, which classifies as a perfectly accurate connection_refused
        # and sends the author to check a port that was never the problem.
        # A callable rather than an import, so the device manager goes on
        # knowing nothing about simulation; None whenever it isn't running.
        self.simulation_gap: Callable[[str], SimulatorGap | None] | None = None
        # Set by the engine to SimulationManager.is_redirected: given a device
        # id, True while that device connects to the simulator rather than to
        # its own address. Asked before probing for a web page; None in a bare
        # manager.
        self.redirected_to_simulator: Callable[[str], bool] | None = None
        # Set by the engine to SimulationManager.redirect_of: given a device
        # id, the connection settings the simulation redirect wrote into its
        # live driver, or None when it is not redirected. Where a running
        # device connects now is read through it (dialled_record); None in a
        # bare manager.
        self.simulation_redirect: Callable[[str], dict[str, Any] | None] | None = None
        # Set by the engine to SimulationManager.real_connection_of: given a
        # device id, the connection settings the simulation redirect replaced,
        # or None when it is not redirected. Open Web UI links are built from
        # them; None in a bare manager.
        self.real_connection: Callable[[str], dict[str, Any] | None] | None = None
        # Set by the engine to its bring-up scheduler. reload_driver re-adds a
        # driver's devices registered-but-not-dialed and asks for a round, so
        # the engine puts the simulation redirect in place BEFORE the first
        # connect, the same order a project save gets; without it (tests, a
        # bare manager) reload_driver dials the devices itself.
        self.request_bringup: Callable[[], None] | None = None
        # Set by the engine: called after reload_driver, since a new version
        # of a driver can listen for pushes on a port the old one did not
        # (core/push_ports.py). None in a bare manager.
        self.on_driver_reloaded: Callable[[], None] | None = None

        # Auto-reconnect when a device transport drops mid-session
        self.events.on(
            "device.disconnected.*", self._on_device_disconnected
        )
        # Mirror a bridge's online state onto the bridge-routed devices bound to
        # it (an IR device on an emitter port has no transport of its own).
        self.events.on(
            "device.connected.*", self._on_device_connected
        )

    async def add_device(
        self,
        device_config: dict[str, Any],
        carry_pause: CarriedPause | None = None,
        *,
        defer_connect: bool = False,
    ) -> None:
        """
        Instantiate a driver, register its state variables, and connect.

        Args:
            device_config: Dict with id, driver, name, config keys.
            carry_pause: The pause this device is being re-added under. The
                driver is registered but not connected, and the pause is
                re-armed with what it had. Only :meth:`_replace_device`
                passes it; a genuine add is never paused.
            defer_connect: Register the device but leave it on the deferred
                list for :meth:`bring_up` to dial. The project reconcile uses
                this so a save answers before the fleet is on the wire.
        """
        device_id = device_config["id"]
        driver_id = device_config["driver"]
        name = device_config.get("name", device_id)
        # The driver gets its OWN dict, never the one we keep in
        # _device_configs. A live driver writes into its config — the
        # simulation redirect swaps host/port/transport, an inbound-push
        # driver records the listener port it bound, a YAML driver zeroes
        # poll_interval across a login — and _device_configs is what
        # Engine._sync_devices compares against the project to decide which
        # devices actually changed. Sharing one dict made every one of those
        # runtime writes read as a config edit, so the next save removed and
        # re-added the device for a change nobody made: under simulation that
        # is the WHOLE fleet on every save, which is where renaming one
        # device on a 107-device project came to cost 109 seconds.
        config = dict(device_config.get("config", {}))

        # Adding a device is a fresh start, so it must not inherit a
        # suppress-auto-reconnect mark left by whatever happened to this id
        # before — a shutdown, or a removal. remove_device says the same thing
        # about its own discard: a stale entry silently disables auto-reconnect
        # for the device added under that id next.
        self._intentional_disconnect.discard(device_id)

        if not device_config.get("enabled", True):
            self._register_disabled(device_id, device_config, name)
            return
        driver_class = get_driver_class(driver_id)
        if driver_class is None:
            await self._register_orphan(device_id, device_config, name)
            return

        # Create driver instance, then hand it the project-side
        # child_entities map (user labels, per-child config) which
        # register_child consults to seed the platform-managed `label`
        # state key. Done post-construction so existing driver subclasses
        # with a fixed __init__ signature don't need to change. A driver that
        # raises doing either leaves the device kept with why
        # (core/device_build_failures.py) and raises DriverBuildError.
        self._publish_word_before_build(device_id, paused=carry_pause is not None)
        driver = self._build_driver(device_config, driver_class, config)
        # A device a driver runs has no record of another state.
        self._not_running.pop(device_id, None)
        self._devices[device_id] = driver
        self._device_configs[device_id] = device_config

        self._attach_bridge_router(driver, config)
        self._attach_restart_window(device_id, driver)
        self._attach_presence(device_id, driver)

        # Set device name in state
        self.state.set(
            f"device.{device_id}.name", name, source=f"device.{device_id}"
        )

        self._set_device_state(device_id, "enabled", True, source="config")
        log.info(f"Added device '{device_id}' ({name}) using {driver_label(driver_id)}")

        if carry_pause is not None:
            # A device re-added while paused stays paused: registered, its
            # bridge port prepared and its web page probed, but not connected,
            # which is the whole harm. remove_device dropped the detected page
            # on the way through.
            self._hold_carried_pause(device_id, carry_pause)
            await self._prepare_bridge_for(device_id, config)
            self._schedule_web_ui_probe(device_id)
            return

        if defer_connect:
            # Registered, not yet dialed. The caller runs bring_up() once the
            # rest of the reconcile has settled — which is what lets a project
            # save answer before the fleet is on the wire, and what lets the
            # simulation redirect land before the first connect instead of
            # after a failed one.
            self._set_device_state(device_id, "connected", False)
            self._deferred_connects.add(device_id)
            return

        await self._bring_up_device(device_id)

    def _register_disabled(
        self, device_id: str, device_config: dict[str, Any], name: str,
    ) -> None:
        """Keep a disabled device's record and publish it, connecting nothing."""
        self._keep_record(device_id, DISABLED, device_config)
        self.state.set(f"device.{device_id}.name", name, source="config")
        self._set_device_state(device_id, "connected", False, source="config")
        self._set_device_state(device_id, "enabled", False, source="config")
        log.info(f"Device {device_id} is disabled, skipping connection")


    async def _bring_up_device(self, device_id: str) -> None:
        """Prepare the bridge port, connect, and probe for a web UI.

        The second half of ``add_device``, split out so it can run later (and
        concurrently with its peers) than the registration. Never raises: a
        failed connect is normal, and the settle step reports it through
        ``offline_reason`` and the reconnect loop (core/device_settle.py).
        A connect that succeeded also ends a sleep or restart window the
        device was replaced in, or one recorded before a restart.
        """
        driver = self._devices.get(device_id)
        if driver is None:
            return
        attempt = await self._first_attempt(device_id, driver)
        if not await self._discard_if_superseded(device_id, driver):
            return
        if attempt is not None:
            await self._settle_attempt(device_id, driver, BRING_UP, attempt)
        # Auto-detect an Open Web UI for the device. Runs whether or not the
        # control protocol connected — a device can be offline for control yet
        # still serve a reachable admin page.
        self._schedule_web_ui_probe(device_id)

    async def _first_attempt(self, device_id: str, driver: Any) -> Attempt | None:
        """Dial a device being brought up, its bridge port prepared first
        (line settings such as baud and parity pushed, so the pass-through
        carries bytes at the right ones). None when a Reconnect, a pause or a
        removal ended it while it waited: the door that ended it owns the
        device now."""
        try:
            self._require_control_target(device_id)
            await self._prepare_bridge_for(device_id, driver.config or {})
            await self._connect_driver(device_id, driver)
        except ConnectEndedError:
            return None
        except Exception as e:
            return Attempt(error=e)
        return RETURNED

    async def _discard_if_superseded(self, device_id: str, driver: Any) -> bool:
        """True if ``driver`` is still this device's instance.

        A bring-up runs outside the reconcile lock, so a second save can
        remove the device — or replace its driver — while a connect is still
        in flight. Whatever that connect opened belongs to nobody: close it,
        and leave nothing behind about a device that has moved on. Returns
        False (and disconnects) when the instance has been superseded.

        Both the connect that just ran and the disconnect below write state
        under this device's id, which is not theirs to write any more, so the
        namespace is put right afterwards: emptied when the device was removed
        outright (remove_device already cleared it once), and re-stated from
        the live instance when the device was merely replaced: the
        ``connected`` it published (``reachable``), which a held connection
        has not, though its link is open. It is restated through the live
        instance's own door, so its children follow it: the two instances
        share the children's keys too, and the stale disconnect marked every
        one under it offline.
        """
        current = self._devices.get(device_id)
        if current is driver:
            return True
        log.info(
            f"Device '{device_id}' changed while it was being brought up — "
            f"discarding the connection that was in flight"
        )
        try:
            await driver.disconnect()
        except Exception:
            log.debug(f"Error discarding superseded '{device_id}'", exc_info=True)
        prefix = f"device.{device_id}."
        if self.device_record(device_id) is None:
            for key in self.state.get_namespace(prefix):
                self.state.delete(f"{prefix}{key}")
        elif current is not None:
            current.set_state("connected", current.reachable)
        return False

    def is_connect_deferred(self, device_id: str) -> bool:
        """True while this device is registered but not yet dialed.

        Asked by anything that would otherwise reconnect a device on its
        behalf — the simulation redirect most of all, which has no reason to
        cycle a transport that has never been opened.
        """
        return device_id in self._deferred_connects

    async def bring_up(self) -> None:
        """Connect every device registered with ``defer_connect=True``.

        Bridges first, then their dependents (a bridge-bound device's port prep
        needs its bridge live), and concurrently within each batch — sequential
        awaits here would serialize one connect timeout per device, which is
        the cost this whole split exists to take out of the save. A device
        whose driver cannot say whether it is a bridge (``bridges_first``) is
        logged with why and not dialed; the others still are.
        """
        pending = [d for d in self._deferred_connects if d in self._devices]
        self._deferred_connects.clear()
        configs = {
            did: self._device_configs[did]
            for did in pending
            if did in self._device_configs
        }
        batches, unsplit = bridges_first(configs)
        _log_bring_up_failures(unsplit.items())
        for batch in batches:
            results = await asyncio.gather(
                *(self._bring_up_device(did) for did in batch),
                return_exceptions=True,
            )
            _log_bring_up_failures(
                (did, result) for did, result in zip(batch, results)
                if isinstance(result, Exception)
            )
        # A queue handed to a connected device in place, sent once the
        # change that handed it has answered (core/pending_settings.py).
        await self._send_handed_queues(set(pending))

    async def remove_device(self, device_id: str) -> None:
        """Disconnect and remove a device for good, in any state, why it was
        away on purpose included: a device added under this id later is another
        device. The same device on a new instance is :meth:`_replace_device`."""
        await self._take_down(device_id, RETIRED_REMOVED)
        self._forget_away(device_id)

    async def _take_down(self, device_id: str, why: str) -> None:
        """Disconnect a device and drop what its instance had."""
        await self._retire(device_id, why)
        # Cancel reconnect if running — await so reconnect loop finishes
        await self._cancel_reconnect(device_id)
        # Drop pause bookkeeping: the TTL backstop must not fire a resume for
        # a device that no longer exists, and a stale intentional-disconnect
        # entry would suppress auto-reconnect for a future device re-added
        # under the same id.
        self._forget_pause(device_id)
        self._intentional_disconnect.discard(device_id)
        # A device removed before the deferred bring-up reached it must not be
        # dialed afterwards — bring_up re-checks the registry, but dropping the
        # entry here keeps a removed id from surviving in the set at all.
        self._deferred_connects.discard(device_id)
        # Forget the flap history too — a fresh instance, and inheriting a
        # backoff it never earned would make its first reconnect mysteriously
        # slow.
        self._forget_flap_history(device_id)
        driver = self._devices.pop(device_id, None)
        if driver:
            try:
                await driver.disconnect()
            except Exception:
                log.exception(f"Error disconnecting '{device_id}'")
        # Forget this device's credentials once its instance is done with
        # them: its disconnect still signs out with them, and that traffic is
        # masked like the rest. Forgotten, a password no longer configured
        # anywhere stops masking text in an unrelated device's log.
        get_secret_registry().forget(device_id)

        # And its record when no driver ran it: waiting for its driver, or
        # one its driver or its settings failed.
        self._not_running.pop(device_id, None)
        # And its recent traffic, after the disconnect's last bytes: a device
        # re-added under this id starts a fresh record (a reader still
        # subscribed keeps its subscription).
        get_traffic_recorder().forget(device_id)

        self._device_configs.pop(device_id, None)
        # Drop the detected web UI URL so a re-add under the same id re-detects
        # (config may have changed the host/scheme), and cancel any in-flight probe.
        self._forget_web_ui(device_id)

        # Clear all state keys for this device
        device_keys = self.state.get_namespace(f"device.{device_id}.")
        for key in device_keys:
            self.state.delete(f"device.{device_id}.{key}")

        log.info(f"Removed device '{device_id}'")

    async def update_device(
        self,
        device_id: str,
        new_config: dict[str, Any],
        *,
        defer_connect: bool = False,
    ) -> None:
        """
        Update a device by disconnecting and re-adding with new config.

        Handles every device the system has (``device_record``): a running
        one, one waiting for its driver (driver reassignment), one its driver
        or its settings failed, which this tries again, and a disabled one
        (:meth:`_replace_device`).

        Args:
            new_config: Full device config dict (id, driver, name, config).
            defer_connect: leave the re-added device for :meth:`bring_up` to dial.
        """
        await self._replace_device(device_id, new_config, defer_connect=defer_connect)

    async def _replace_device(
        self, device_id: str, config: dict[str, Any], *, defer_connect: bool = False,
    ) -> None:
        """Replace a device with a fresh instance from ``config`` (an edit, a
        driver reload, its driver arriving, a retry), held while a file command
        runs on it (``_hold_rebuild``): THE rule for what it keeps, below."""
        # What the same device keeps: its pause and who holds it, when a driver
        # runs it after; its sleep and commanded-restart window while it stays
        # on the driver whose commands declared them, each ending by its own
        # rules (core/device_away.py); its queue, in ``config``, checked before
        # it is sent (core/pending_settings.py). The rest of the instance starts
        # fresh (_take_down). Raises DriverBuildError when the driver cannot set
        # the device up (it is kept, with why).
        before = self.device_record(device_id)
        if before is None:
            raise DeviceNotFoundError(f"Device '{device_id}' not found")
        if self._hold_rebuild(device_id, config):
            return
        carried = self._pause_to_carry(device_id)
        if before.status == DISABLED:
            self._forget_record(device_id)
        else:
            await self._take_down(device_id, RETIRED_REPLACED)
        if before.config.get("driver") != config.get("driver"):
            self._forget_away(device_id)
        if not config.get("enabled", True):
            # The disabled path builds nothing to hold paused; the backstop
            # stays cancelled.
            carried = None
        await self.add_device(config, carry_pause=carried, defer_connect=defer_connect)

    def get_device_configs(self) -> dict[str, dict[str, Any]]:
        """Return a shallow copy of the device config dict (device_id → config)."""
        return dict(self._device_configs)

    def get_device_config(self, device_id: str) -> dict[str, Any] | None:
        """Return a single device's config dict, or None if not tracked."""
        return self._device_configs.get(device_id)

    def merge_live_config(self, device_id: str, delta: dict[str, Any]) -> None:
        """Apply a connection/protocol delta to the live driver AND to the
        stored config the reconcile compares against.

        Both halves or neither. The driver's copy is what the next connect
        dials; the stored copy is what ``Engine._sync_devices`` compares to
        the project, so a caller that writes a setting straight into the
        project has to move this one too — otherwise the very next reconcile
        reads the skew as an edit and tears the device down for a change that
        is already live. (A setup action does exactly that mid-wizard, which
        would invalidate the running handler's ``self``.)
        """
        driver = self._devices.get(device_id)
        if driver is not None and driver.config is not None:
            driver._take_config_change(delta)
        stored = self._device_configs.get(device_id)
        if stored is not None:
            stored.setdefault("config", {}).update(delta)


    def _live_driver(self, device_id: str) -> BaseDriver:
        """The device's live driver, for a door that acts on it.

        :class:`DeviceNotFoundError` when no device by that id has one: never
        added, removed, disabled, waiting for its driver to be installed, or
        kept because its driver could not set it up.
        """
        driver = self._devices.get(device_id)
        if driver is None:
            raise DeviceNotFoundError(f"Device '{device_id}' not found")
        return driver

    def get_driver(self, device_id: str) -> BaseDriver | None:
        """Return the live driver instance for a device, or ``None`` if the
        device is unknown, orphaned (driver not installed), disabled, or kept
        because its driver could not set it up.

        Exposes the driver for callers that need to read driver-declared
        schema (child_entity_types, commands) or invoke public driver
        introspection helpers (``get_child_state``, ``format_child_id``,
        ``refresh_children``). Callers must not mutate driver internals.
        """
        return self._devices.get(device_id)

    async def reload_driver(self, driver_id: str) -> list[str]:
        """
        Reconnect all devices using a given driver after it has been reloaded.

        Finds all active devices using the specified driver_id, disconnects them,
        and re-adds them so they pick up the new driver class from the registry.
        A device the driver could not set up before is set up again, and one
        whose settings could not be worked out is worked out again (its
        driver's declarations are part of them). Also retries any orphaned
        devices that were waiting for this driver.

        Returns a list of device IDs that were reconnected.
        """
        from openavc.drivers.registry import is_reserved_driver
        if is_reserved_driver(driver_id):
            from openavc.core.installed_equipment import InstalledEquipmentError
            raise InstalledEquipmentError("The manufacturer manages this integration. Use Reconnect to restore its connection.")
        reconnected = await self._readd_for_new_driver(driver_id)
        if reconnected:
            if self.request_bringup is not None:
                self.request_bringup()
            else:
                await self.bring_up()
        reconnected += await self._activate_orphans(
            lambda waiting_for: waiting_for == driver_id, note="after driver reload",
        )
        reconnected += await self._retry_settings_on(driver_id)
        if self.on_driver_reloaded is not None:
            self.on_driver_reloaded()
        return reconnected

    async def _readd_for_new_driver(self, driver_id: str) -> list[str]:
        """Replace every live device on ``driver_id`` so it picks up the
        reloaded class (:meth:`_replace_device`), and every device the driver
        could not set up before. The ids a driver runs again; a device that
        fails is logged (one the driver cannot set up is kept with why), one
        left waiting for a driver is not named, and the rest still run.

        Registered, not dialed: the caller asks for the bring-up round, which
        the engine runs after re-applying any simulation redirect to the new
        instance. Dialing here sent a simulated device to its REAL address on
        every driver update.
        """
        affected = [
            (record.device_id, record.config)
            for record in self.device_records()
            if record.config.get("driver") == driver_id
            and record.status in (RUNNING, DRIVER_FAILED)
        ]
        readded: list[str] = []
        for device_id, config in affected:
            try:
                await self._replace_device(device_id, config, defer_connect=True)
                if self.status_of(device_id) != RUNNING or device_id in self._held_rebuilds:
                    continue
                readded.append(device_id)
                log.info(
                    f"Device '{device_id}' picked up the reloaded driver and stayed paused"
                    if self.is_paused(device_id)
                    else f"Reconnected device '{device_id}' after driver reload"
                )
            except DriverBuildError as error:
                # Its traceback is already in the log, with the device kept.
                log.error(f"Failed to reconnect '{device_id}' after driver reload: {error}")
            except Exception:
                log.exception(f"Failed to reconnect '{device_id}' after driver reload")
        return readded

    def get_devices_using_driver(self, driver_id: str) -> list[str]:
        """The ids of every device on ``driver_id``, in any state (its record)."""
        return [
            record.device_id for record in self.device_records()
            if record.config.get("driver") == driver_id
        ]

    async def disconnect_all(self) -> None:
        """Disconnect all devices gracefully (called at shutdown), one at a
        time. Which device it is waiting on, while it runs, is
        ``stop_waits_on``'s answer: a stop that leaves it at its bound names
        the device that held it."""
        for device_id in list(self._devices):
            await self._stop_step(
                device_id, "ending what it was running", self._retire(device_id, RETIRED_STOPPING),
            )
        # Cancel all reconnect tasks first — await each so loops finish cleanly
        for device_id in list(self._reconnect_tasks):
            await self._stop_step(device_id, "ending its reconnect", self._cancel_reconnect(device_id))
        self._cancel_all_pause_expiries()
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

        for device_id, driver in self._devices.items():
            try:
                await self._stop_step(device_id, "disconnecting", driver.disconnect())
            except Exception:
                log.exception(f"Error disconnecting '{device_id}'")

    async def _stop_step(self, device_id: str, doing: str, step: Awaitable[Any]) -> None:
        """Await one device's part of the stop, noted for ``stop_waits_on``."""
        self._stop_waiting = (device_id, doing)
        try:
            await step
        finally:
            self._stop_waiting = None

    def stop_waits_on(self) -> str | None:
        """The device ``disconnect_all`` is waiting on and what it is doing
        there (``Hall Display (d1) was still disconnecting``), or None."""
        if self._stop_waiting is None:
            return None
        device_id, doing = self._stop_waiting
        name = (self._device_configs.get(device_id) or {}).get("name") or device_id
        label = device_id if name == device_id else f"{name} ({device_id})"
        return f"{label} was still {doing}"

    # --- Reconnection ---

    async def _on_device_disconnected(self, event: str, payload: dict[str, Any]) -> None:
        """Handle device.disconnected.* events — trigger auto-reconnect."""
        device_id = _device_id_of(event)
        if device_id is None:
            return

        # Before the intentional-disconnect / still-connected guards below, so
        # a bridge being removed or updated still takes its dependents offline.
        await self._bridge_went_down(device_id)

        # Only reconnect if device still exists and isn't being removed
        driver = self._devices.get(device_id)
        if driver is None:
            return

        # A bridge-routed device has no transport to reconnect — its connected
        # state is a pure mirror of its bridge (see _mirror_bridge_state), so
        # the transport auto-reconnect machinery doesn't apply to it.
        dev_cfg = self._device_configs.get(device_id, {}).get("config", {})
        if bridge_binding(dev_cfg).emits:
            return

        # Skip if this is an intentional disconnect (reconnect_device, remove, update)
        if device_id in self._intentional_disconnect:
            return

        # Skip a stale/deferred disconnect event for a device that's already
        # back online. The transport schedules its drop emit via create_task
        # (base.py:_handle_transport_disconnect), so it can fire AFTER a manual
        # reconnect_device has already reconnected and cleared the intentional
        # flag — without this guard that stale event would spin up a redundant
        # reconnect loop against a live connection.
        if driver.get_state("connected"):
            return

        # A drop while the retry runs is its own attempt's close, which it
        # settles itself.
        if device_id in self._reconnect_tasks:
            return

        # Classified from the transport's stashed last error (no connect
        # exception on this path), so the card shows an actionable reason. A
        # credential refused on the live connection pauses: the driver's own
        # login there was this drop's one attempt.
        await self._settle_attempt(device_id, driver, DROP, CLOSED)

    def _reason_outlived(self, device_id: str) -> bool:
        """Connected, and still publishing why it was not."""
        driver = self._devices.get(device_id)
        if driver is None or driver.get_state("connected") is not True:
            return False
        return self.state.get(f"device.{device_id}.offline_reason") is not None

    async def _on_device_connected(self, event: str, payload: dict[str, Any]) -> None:
        """Handle device.connected.* events — mirror a bridge coming online onto
        the bridge-routed devices bound to it.

        Fires for every device connect (cheap: a no-op unless the connected
        device is a bridge with bridge-routed dependents). Covers the case where
        a bridge connects *after* its dependents were added; the add-time seed
        in ``BaseDriver.connect`` covers the reverse order.
        """
        device_id = _device_id_of(event)
        if device_id is None:
            return
        # A held connection (see _reconnect_loop) is announced by the driver
        # when the device answers, and the loop that opened it clears the
        # offline reason. If that loop was stopped meanwhile (a setup action
        # cancels it and leaves the connection up), nothing else would.
        if device_id not in self._reconnect_tasks and self._reason_outlived(device_id):
            self._clear_offline_reason(device_id)
        # A bridge that was down when a downstream was added, and heals now,
        # would carry that downstream's bytes at whatever its NVRAM holds -- the
        # factory default, or the last job's baud -- while the device reads
        # connected and every indicator is green.
        await self._bridge_came_up(device_id)
        # A device that was unreachable at add time may only now be serving its
        # web UI; the probe's own "already detected" guard makes this idempotent.
        self._schedule_web_ui_probe(device_id)

    def _simulation_gap(self, device_id: str) -> SimulatorGap | None:
        return self.simulation_gap(device_id) if self.simulation_gap else None

    def _no_simulator_fault(self, device_id: str, gap: SimulatorGap) -> ConnectionFault:
        """The card's sentence for a device a running simulation could not
        simulate, worded from why; product hardware, whose installed
        integration the programmer cannot edit, is never told to change it."""
        product = bool(self.installed_equipment and self.installed_equipment.owns(device_id))
        return no_simulator_fault(gap, product=product)

    def _require_control_target(self, device_id: str) -> None:
        """A missing simulator must never fall through to physical control."""
        gap = self._simulation_gap(device_id)
        if gap is not None:
            raise NoSimulatorError(device_id, self._no_simulator_fault(device_id, gap).message)

    async def _connect_driver(self, device_id: str, driver: Any) -> None:
        """Dial a device: the one door bring-up, the reconnect loop,
        Reconnect, Resume and a setup action's reconnect all go through."""
        self._require_control_target(device_id)
        self._refuse_unresolved_bridge(device_id)
        self._follow_usb_adapter(device_id, driver)
        await driver.connect()

    def bridge_problem(self, device_id: str) -> str:
        """Why a running device's bridge binding cannot be completed where its
        driver dials now (``dialled_record``: a running simulation points it
        at the simulator, where no binding applies), or "" when it can, or
        it goes through no bridge. The bridge is named as its card is."""
        record = self.dialled_record(device_id)
        binding = bridge_binding((record or {}).get("config"))
        if not binding.unresolved:
            return ""
        return binding.problem(str(self.state.get(f"device.{binding.bridge}.name") or ""))

    def _refuse_unresolved_bridge(self, device_id: str) -> None:
        """A device whose bridge binding did not resolve is refused before
        anything is dialled (``core/bridge_binding.py``), never left to dial
        an address or a serial port of its own."""
        problem = self.bridge_problem(device_id)
        if problem:
            raise ConnectionFaultError(problem, code=INVALID_CONFIG)

    @staticmethod
    def _follow_usb_adapter(device_id: str, driver: Any) -> None:
        """Point a USB-serial device at the port its adapter has now, or
        refuse the dial when the adapter is not plugged in.

        The rule is ``require_usb_adapter`` (transport/serial_transport.py).
        Asked at every dial because a replug can move the adapter
        (ttyUSB0 -> ttyUSB1) while the server runs, and an unplugged
        adapter's old name can be given to another one. No-op for anything
        but a local usb_serial-bound serial device.
        """
        from openavc.transport.serial_transport import require_usb_adapter

        driver_transport = declared_transport(getattr(driver, "DRIVER_INFO", None))
        try:
            followed = require_usb_adapter(driver.config, driver_transport)
        except ConnectionFaultError:
            raise
        except Exception:
            # Listing the ports failed: nothing to compare the stored port with.
            log.debug(f"[{device_id}] Could not list the serial ports", exc_info=True)
            return
        if followed is not driver.config:
            log.info(
                f"[{device_id}] Serial adapter moved: port "
                f"{driver.config.get('port')!r} -> {followed.get('port')!r}"
            )
            driver.config = followed
