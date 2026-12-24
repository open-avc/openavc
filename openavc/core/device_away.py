"""Why a device is away, said in state: the part of DeviceManager that publishes it.

Five ``device.<id>.`` keys say it: ``offline_reason`` (the stable code automation
matches on), ``offline_detail`` (the device card's sentence), ``restarting``,
``asleep`` and ``wake_command``. Every status is written as all five in one batch
(``_AwayStatus``), so none is left over from the status before it.

What the device's state adds up to is published here too, as ``presence``, one
word (core/device_presence.py holds the words and their order). It goes out in
the same batch as every change to a part of it: the manager's own writes pass
``_set_device_state``, the away statuses carry it, and the driver asks
``presence_of`` whenever it writes ``connected`` (drivers/state_writes.py). The alert monitor judges a drop the moment
``connected`` is written, so the word that goes with it has to be there by then.

The rule worth knowing before changing it: absence we asked for is not a fault.
A command declaring ``restarts_device_for`` opens a commanded-restart window, and
one declaring ``sleeps_device`` puts the device to sleep (core/device_sleep.py).
While either holds, a failure that is only the device's absence publishes the
window or the sleep instead, with ``offline_reason`` left None, so alerts and
``offline_reason`` triggers stay quiet. A fault that means the device answered
(it refused the login, or a certificate) ends both, and is published as itself.
A fault on OpenAVC's own side (its driver could not set the device up, a
missing login) is published as itself and ends neither, since the device never
answered: the word is ``offline`` while it is published, so it alerts, and the
sleep or the window is there again once it clears.

Which fault it is follows one order: a device a running simulation cannot
simulate, then a fault already typed (the exception chain, then the driver's
stash), then a down bridge under a bridged device, then the shared classifier in
core/connection_fault.py.

The sentence is an exit: state reaches the Programmer, the panels, scripts and
the cloud relay, and a sentence can quote the device. So it is masked with this
device's secrets (the redaction registry) as it is written, whoever composed it.

Mixed into DeviceManager (core/device_manager.py). Logs under the device
manager's name, which is how the log view files a line as the device's.
"""

from __future__ import annotations

import functools
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, TYPE_CHECKING

from openavc.core.command_gates import command_definition
from openavc.core.connection_fault import (
    BRIDGE_OFFLINE,
    NO_RESPONSE,
    UNREACHABLE,
    ConnectionFault,
    classify_connection_fault,
    is_own_side_fault,
    means_device_answered,
    restarting_message,
    typed_fault_from_exc,
)
from openavc.core.failed_connect import link_local_fault
from openavc.core.device_config import driver_connection
from openavc.core.device_presence import PresenceParts, presence_word
from openavc.core.device_records import DISABLED, DRIVER_FAILED, ORPHANED, SETTINGS_FAILED
from openavc.core.device_sleep import SleepBook, asleep_message, command_label, wake_command_of
from openavc.drivers.restart_window import restart_seconds
from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.secret_audience import Exit
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver

# The device manager's logger: utils/log_buffer.py files a line under the
# device category by this name, and the device page shows that category.
log = get_logger("openavc.core.device_manager")


@dataclass(frozen=True)
class _AwayStatus:
    """Why a device is away, as the six ``device.<id>.`` keys that say it.

    Each status a device moves to (a fault, a commanded-restart window,
    asleep, back online) is written as all six at once, so none is left
    over from the status it moved from: a fault published after a window
    leaves no ``restarting``, a device that wakes keeps no ``wake_command``.
    The default is the device back online, all six cleared.

    ``restart_seconds`` is the number the restart's sentence says: how long
    the device may still be away, and None outside a window.

    ``sleep_first`` is for the two writes about a sleep (falling asleep,
    waking): they change ``asleep`` and ``wake_command`` before
    ``restarting``. The batch notifies in key order, so a project's
    state_change triggers on these keys fire in that order.
    """

    restarting: bool | None = None
    restart_seconds: int | None = None
    asleep: bool | None = None
    wake_command: str | None = None
    offline_reason: str | None = None
    offline_detail: str | None = None
    sleep_first: bool = False
    # Whether the driver holds what has to change (ConnectionFault.from_driver):
    # kept by the manager for the device's page, never a state key.
    driver_at_fault: bool = False

    def state_keys(self, device_id: str) -> dict[str, Any]:
        restarting = {
            f"device.{device_id}.restarting": self.restarting,
            f"device.{device_id}.restart_seconds": self.restart_seconds,
        }
        sleep = {
            f"device.{device_id}.asleep": self.asleep,
            f"device.{device_id}.wake_command": self.wake_command,
        }
        lead = {**sleep, **restarting} if self.sleep_first else {**restarting, **sleep}
        return {
            **lead,
            f"device.{device_id}.offline_reason": self.offline_reason,
            f"device.{device_id}.offline_detail": self.offline_detail,
        }


def _typed_fault(
    driver: Any, exc: BaseException | None, host: str, port: Any,
) -> ConnectionFault | None:
    """The fault already named before anything is classified, or None.

    Typed faults win over string matching: first a ConnectionFaultError in
    the exception chain (the freshest signal), then a fault the driver
    stashed before forcing a disconnect (liveness watchdogs).
    """
    fault = typed_fault_from_exc(exc, host=host, port=port)
    if fault is None and driver is not None:
        fault = getattr(driver, "last_fault", None)
    return fault


def _kept_silence_verdict(fault: ConnectionFault, driver: Any) -> ConnectionFault:
    """A device dropped because it stopped answering, whose reconnect gets no
    answer either, keeps the sentence the drop gave. The attempt's own failure
    reads as a generic no_response ("check the driver, transport and port"),
    which is wrong advice for a device that was working."""
    if fault.code != NO_RESPONSE or driver is None:
        return fault
    return getattr(driver, "silence_verdict", None) or fault


def connection_descriptor(driver: BaseDriver) -> tuple[str, Any, str]:
    """Return (host, port, transport) for where a driver dials now
    (``core/device_config.driver_connection``): what the connection-fault
    classifier's message names, and what the reconnect check dials. A
    serial device has no host; its port is the COM or tty path.
    """
    conn = driver_connection(driver)
    return conn.host, conn.port, conn.transport


class DeviceAwayMixin:
    """Publishing why a device is away, and the windows and sleeps that change it.

    Its state is set up by ``_init_away``. From its host (DeviceManager) it reads
    ``state`` and ``_devices`` and asks ``status_of``, ``_simulation_gap``,
    ``_no_simulator_fault`` and ``_carrier_bridge_if_offline``.
    """

    state: StateStore
    _devices: dict[str, BaseDriver]

    def _init_away(self) -> None:
        # Commanded-restart windows: device id -> monotonic deadline, armed by
        # a successful send of a command declaring `restarts_device_for`.
        #
        # A LATENT permission, not a state: arming writes nothing, and the
        # `restarting` key only appears if the device actually goes away
        # (_set_offline_reason). A driver that over-declares the field on a
        # command the device shrugs off therefore costs nothing visible, which
        # is the right way round for a number an author is estimating.
        self._restart_windows: dict[str, float] = {}
        # The restart windows a wake command opened (sleeps_device): the same
        # window, worded "Waking up" rather than "Restarting".
        self._waking: set[str] = set()
        # Devices armed or asleep after a command declaring `sleeps_device`
        # (core/device_sleep.py): in memory and in {data_dir}/device_sleep.json.
        self._sleep = SleepBook()
        # The devices offline for something only a new version of their driver
        # clears (driver_at_fault).
        self._drivers_at_fault: set[str] = set()

    def driver_at_fault(self, device_id: str) -> bool:
        """Whether the fault the device is offline for is in its driver's own
        file, where the device's settings cannot reach (a line ending the
        driver sets that is not text). What the device's page offers Report a
        problem on beside the reasons that may be the driver's; the reason
        itself, which automation matches on, stays the one it is."""
        return device_id in self._drivers_at_fault

    def _forget_away(self, device_id: str) -> None:
        """Drop the device's window, sleep and fault: it was removed, or
        replaced onto another driver (core/device_manager.py
        ``_replace_device``)."""
        self._end_restart_window(device_id)
        self._sleep.end(device_id)
        self._drivers_at_fault.discard(device_id)

    def _note_sleep_command(self, device_id: str, driver: BaseDriver, command: str) -> bool:
        """Arm the device after a command declaring ``sleeps_device``, or end
        its sleep after the wake command. True when the wake command ended a
        sleep the device was actually in (core/device_sleep.py)."""
        info = getattr(driver, "DRIVER_INFO", {}) or {}
        commands = info.get("commands") or {}
        wake = wake_command_of(commands, command)
        if wake is not None:
            self._sleep.arm(
                device_id, wake, command_label(commands, wake), str(info.get("id") or ""),
            )
            log.info("[%s] %s puts the device to sleep; %s wakes it", device_id, command, wake)
            return False
        sleep = self._sleep.get(device_id)
        if sleep is not None and command == sleep.wake:
            self._sleep.end(device_id)
            if sleep.asleep:
                self._waking.add(device_id)
                return True
        return False

    def _note_command_sent(self, device_id: str, driver: BaseDriver, command: str) -> None:
        """After a send that did not raise: arm what the command declares (a
        sleep, a restart window), and when it was the wake command that ended
        a sleep, say the device is waking."""
        woke = self._note_sleep_command(device_id, driver, command)
        self._arm_restart_window(device_id, driver, command)
        if woke:
            self._publish_waking(device_id)

    def _publish_waking(self, device_id: str) -> None:
        """Right after the wake command: the sleep is over, and the device is
        coming back for as long as the wake command's window says."""
        if self.state.get(f"device.{device_id}.connected"):
            return
        remaining = self.restart_seconds_left(device_id)
        self._publish_status(device_id, _AwayStatus(
            restarting=True if remaining is not None else None,
            restart_seconds=remaining,
            offline_detail=(
                restarting_message(remaining, waking=True) if remaining is not None else None
            ),
            sleep_first=True,
        ))

    def sleep_of(self, device_id: str):
        """The device's sleep (core/device_sleep.Sleep), or None."""
        return self._sleep.get(device_id)

    def away_on_purpose(self, device_id: str) -> bool:
        """True while the device is, or is about to be, away because we asked:
        a commanded-restart window is open, or a sleeping command was sent and
        the device has not stayed awake past it. Arming writes nothing, so a
        drop's ``connected`` write, before any flag is published, reads its
        word from here (``presence_of``)."""
        return self.restart_seconds_left(device_id) is not None or self._sent_to_sleep(device_id)

    def _sent_to_sleep(self, device_id: str) -> bool:
        """A sleeping command was sent and the device has not stayed awake past it."""
        return self._sleep.get(device_id) is not None and not self._sleep.stayed_awake(device_id)

    def presence_of(self, device_id: str, pending: Mapping[str, Any] | None = None) -> str:
        """The device's presence word (core/device_presence.py), from its
        record, what the manager holds in memory (a restart window or a sleep
        armed before the drop publishes either flag) and its published keys,
        with ``pending`` (each
        property about to be written in the same batch, and its value) read
        over the store. THE answer every reader asks: the published
        ``presence`` key is this, written with each change to a part of it."""
        pending = pending or {}
        driver = self._devices.get(device_id)

        def part(prop: str) -> Any:
            if prop in pending:
                return pending[prop]
            return self.state.get(f"device.{device_id}.{prop}")

        # Whether it is connected, as its driver reads it while one runs it.
        connected = pending["connected"] if "connected" in pending else (
            driver.get_state("connected") if driver is not None else part("connected")
        )
        status = self.status_of(device_id)
        restarting, asleep = self._on_purpose_parts(device_id, part, status)
        return presence_word(PresenceParts(
            # Turned off in the project, whatever else keeps it from running
            # (settings that could not be worked out keep the record's state).
            disabled=status == DISABLED or part("enabled") is False,
            waiting_for_driver=status == ORPHANED,
            online=bool(connected),
            restarting=restarting,
            asleep=asleep,
            paused=bool(part("paused")),
            offline=bool(part("offline_reason")) or status in (DRIVER_FAILED, SETTINGS_FAILED),
        ))

    def _on_purpose_parts(
        self, device_id: str, part: Callable[[str], Any], status: str | None,
    ) -> tuple[bool, bool]:
        """Whether the device is restarting and asleep on purpose, for its
        word. A fault on OpenAVC's own side is ours to fix whatever the device
        is doing, so it comes before a window or a sleep kept under it."""
        if is_own_side_fault(part("offline_reason")) or status in (DRIVER_FAILED, SETTINGS_FAILED):
            return False, False
        restarting = bool(part("restarting")) or self.restart_seconds_left(device_id) is not None
        return restarting, bool(part("asleep")) or self._sent_to_sleep(device_id)

    def _set_device_state(
        self, device_id: str, prop: str, value: Any, source: str = "device_manager",
    ) -> None:
        """Write one of the keys the manager owns for a device (``connected``,
        ``paused``, ``enabled``, ``orphaned``) with the presence word it
        makes in the same batch: the manager's one door for a part of it."""
        self.state.set_batch({
            f"device.{device_id}.{prop}": value,
            f"device.{device_id}.presence": self.presence_of(device_id, {prop: value}),
        }, source=source)

    def _publish_word_before_build(self, device_id: str, paused: bool) -> None:
        """Publish the word of a device about to be built, with its ``paused``
        flag when it is re-added under a pause. Its driver writes its first
        ``connected`` as it is built, before it can ask (``_attach_presence``),
        and the alert monitor judges that write as it is made: a pause, a
        sleep or a restart window kept across a replacement is already the
        word then. A build that fails clears the device's keys
        (core/device_build_failures.py), the flag with them."""
        if paused:
            self._set_device_state(device_id, "paused", True)
            return
        self.state.set(
            f"device.{device_id}.presence",
            self.presence_of(device_id, {"connected": False}),
            source="device_manager",
        )

    def _attach_presence(self, device_id: str, driver: BaseDriver) -> None:
        """Let the driver ask this device's presence word, which it writes
        with every ``connected`` (drivers/state_writes.py), then publish it:
        the driver wrote its first ``connected`` while it was built, before
        it could ask."""
        driver._presence = functools.partial(self.presence_of, device_id)
        self.state.set(
            f"device.{device_id}.presence", self.presence_of(device_id), source="device_manager",
        )

    def _arm_restart_window(
        self, device_id: str, driver: BaseDriver, command: str
    ) -> None:
        """Open the commanded-restart window for a command that declares one.

        Reads the instance-level DRIVER_INFO (core/command_gates.py), so a
        runtime-populated command set is covered too.
        """
        cmd_def = command_definition(driver, command)
        if cmd_def is None:
            return
        # The one reading (drivers/restart_window.py): whole seconds, held to
        # the contract's ceiling, so a driver dropped straight into the driver
        # folder, which no author's door checked, cannot hide a dead device
        # for longer, nor open a window no clock ends.
        seconds = restart_seconds(cmd_def.get("restarts_device_for"))
        if seconds is None:
            return
        self._restart_windows[device_id] = time.monotonic() + seconds
        log.info(
            "[%s] %s restarts the device; holding the offline fault for %ds",
            device_id, command, seconds,
        )

    def _attach_restart_window(self, device_id: str, driver: BaseDriver) -> None:
        """Let the driver ask this device's commanded-restart window, so the
        polls and probes it misses inside one log as expected, not as a fault
        (drivers/liveness.py, _silence_log)."""
        driver._restart_window = functools.partial(self.restart_seconds_left, device_id)

    def restart_seconds_left(self, device_id: str) -> int | None:
        """Seconds remaining in this device's commanded-restart window.

        ``None`` when no window is open, which is the answer every caller
        branches on. Expiry is read from the clock rather than fired by a
        timer: the only thing that happens at the end of a window is that the
        next classification stops being suppressed, and the reconnect loop is
        already the thing that produces one.
        """
        deadline = self._restart_windows.get(device_id)
        if deadline is None:
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self._restart_windows.pop(device_id, None)
            self._waking.discard(device_id)
            return None
        return max(1, int(round(remaining)))

    def _end_restart_window(self, device_id: str) -> None:
        """Drop the window without waiting for it to expire."""
        self._restart_windows.pop(device_id, None)
        self._waking.discard(device_id)

    def _failure_text(self, device_id: str, exc: BaseException) -> str:
        """What a failed connect's log line says after the colon: the
        exception's own text, else the card's sentence (so classify with
        _set_offline_reason first), else the exception's type. A timeout, or a
        product that did not answer, raises with no text and left the line
        ending in a colon while the card gave the reason."""
        return (
            str(exc)
            or self.state.get(f"device.{device_id}.offline_detail")
            or type(exc).__name__
        )

    def _set_offline_reason(
        self,
        device_id: str,
        driver: BaseDriver | None,
        exc: BaseException | None = None,
        fault: ConnectionFault | None = None,
    ) -> str:
        """Classify why a device is offline and publish both the stable code
        (``device.<id>.offline_reason``, for triggers/automation) and the human
        message (``device.<id>.offline_detail``, for the device card).
        Returns the classified code so callers can branch on THIS failure
        (never on possibly-stale state) — the reconnect policy hinges on it.

        Reads the transport's last error from the driver — preferring the live
        transport, falling back to the value BaseDriver stashes before tearing
        a failed transport down — plus the connect exception, and runs the one
        shared classifier. No per-transport branching here. Typed faults win
        over string matching: first a ConnectionFaultError in the exception
        chain (the freshest signal), then a fault the driver stashed before
        forcing a disconnect (liveness watchdogs), then the classifier.
        ``fault``, when given, is the reason and nothing is classified.
        """
        given = fault is not None
        last_error, host, port, transport = self._link_signals(driver)

        # A device a running simulation could not simulate is failing against
        # its real address, so every signal below is about a socket that was
        # never meant to be reached. Answer the question the author is actually
        # asking before the classifier answers a different one correctly.
        gap = self._simulation_gap(device_id)
        if gap is not None:
            fault = self._no_simulator_fault(device_id, gap)
        if fault is None:
            fault = _typed_fault(driver, exc, host, port)
        # Before the classifier describes the socket: a device bound through a
        # bridge dials the BRIDGE's pass-through address, so what the classifier
        # would report is a host and port the integrator never typed ("Connection
        # refused on 127.0.0.1:4999"). When the bridge carrying this device is
        # down, that is the answer, and it is the same answer an IR device on the
        # same bridge has always got -- including its precedence over a commanded
        # restart window, which is why this delegates rather than building a
        # fault of its own. It sits AFTER the typed faults deliberately: those
        # mean the device itself answered, which pins a real failure to the
        # device rather than to its carrier, and one of them (auth_failed) steers
        # the reconnect policy.
        if fault is None:
            bridge_id = self._carrier_bridge_if_offline(device_id)
            if bridge_id is not None:
                self._set_bridge_offline_reason(device_id, bridge_id)
                return BRIDGE_OFFLINE
            fault = classify_connection_fault(
                last_error=last_error, exc=exc,
                host=host, port=port, transport=transport,
            )
        if not given:
            fault = _kept_silence_verdict(fault, driver)
        # A device at a 169.254 address, unreachable while the adapter chosen
        # in Reach devices through holds no 169.254 address of its own: say
        # that, not "check the IP address" (the address is right).
        if fault.code == UNREACHABLE:
            fault = link_local_fault(host, port) or fault
        return self._publish_offline(device_id, driver, fault)

    def _link_signals(self, driver: BaseDriver | None) -> tuple[str, str, Any, str]:
        """What the classifier reads about a device's link: the transport's
        last error, then the (host, port, transport) its message names.

        The live transport's error wins over the one BaseDriver keeps from a
        transport it tore down.
        """
        if driver is None:
            return "", "", None, ""
        last_error = getattr(driver, "last_transport_error", "") or ""
        live = getattr(driver, "transport", None)
        if live is not None:
            last_error = getattr(live, "last_error", "") or last_error
        host, port, transport = connection_descriptor(driver)
        return last_error, host, port, transport

    def _publish_offline(
        self, device_id: str, driver: BaseDriver | None, fault: ConnectionFault,
    ) -> str:
        """Publish a classified fault, unless the device is away because we
        asked it to be: then the window or the sleep is published instead.

        Returns the fault's code either way, because the reconnect policy
        hinges on this failure rather than on what is published about it.
        """
        if self._publish_restarting(device_id, fault):
            return fault.code
        if self._publish_asleep(device_id, driver, fault):
            return fault.code
        self._publish_status(device_id, _AwayStatus(
            offline_reason=fault.code, offline_detail=fault.message,
            driver_at_fault=fault.from_driver,
        ))
        return fault.code

    def _publish_restarting(self, device_id: str, fault: ConnectionFault) -> bool:
        """Publish the commanded-restart window in place of ``fault``, while
        one is open. True when it did.

        A commanded restart is absence we asked for, so for as long as the
        driver said it would last the device reports a window instead of a
        fault: a sentence in `offline_detail`, `restarting` true, and
        `offline_reason` left None. None is what does the work — the cloud's
        error tally, every alert rule and every `offline_reason` condition go
        quiet without one of them learning a new value.

        A fault that means the device answered breaks the window on the spot:
        it is REACHABLE and refusing us (a rejected login, a certificate
        nobody trusts), which is positive evidence that it is not still
        booting. A fault on OpenAVC's own side is published as itself and
        leaves the window open, since the device never answered.
        """
        remaining = self.restart_seconds_left(device_id)
        if remaining is None or is_own_side_fault(fault.code):
            return False
        if means_device_answered(fault.code):
            self._end_restart_window(device_id)
            return False
        self._publish_status(device_id, _AwayStatus(
            restarting=True,
            restart_seconds=remaining,
            offline_detail=restarting_message(
                remaining, waking=device_id in self._waking,
            ),
        ))
        return True

    def _publish_asleep(
        self, device_id: str, driver: BaseDriver | None, fault: ConnectionFault,
    ) -> bool:
        """Publish the device asleep in place of ``fault``, when we put it to
        sleep. True when it did.

        A device we put to sleep (sleeps_device) is asleep, not faulty, for
        every failure that is only its absence: the same None offline_reason
        the restart window relies on. A fault that means it answered, and a
        device still connected long after the sleeping command stayed awake,
        each end the sleep and the fault is published as itself. A fault on
        OpenAVC's own side is published as itself with the sleep kept: the
        device never answered.
        """
        sleep = self._sleep.get(device_id, self._driver_id(device_id, driver))
        if sleep is None:
            return False
        if is_own_side_fault(fault.code):
            return False
        if means_device_answered(fault.code) or self._sleep.stayed_awake(device_id):
            self._sleep.end(device_id)
            return False
        if not sleep.asleep:
            log.info("[%s] Asleep; %s wakes it", device_id, sleep.wake_label)
        self._sleep.mark_asleep(device_id)
        self._publish_status(device_id, _AwayStatus(
            asleep=True,
            wake_command=sleep.wake,
            offline_detail=asleep_message(sleep.wake_label),
            sleep_first=True,
        ))
        return True

    def _driver_id(self, device_id: str, driver: BaseDriver | None) -> str | None:
        """The id of the driver behind ``device_id``, or None when unknown."""
        drv = driver if driver is not None else self._devices.get(device_id)
        info = getattr(drv, "DRIVER_INFO", None) or {}
        return str(info.get("id")) if info.get("id") else None

    def _clear_offline_reason(self, device_id: str) -> None:
        """Clear the offline-reason keys after a successful (re)connect.

        Also ends any commanded-restart window and any sleep: the device came
        back, which is the outcome both existed to wait for.

        A device with none of the keys holding anything has nothing to clear,
        and nothing is written: writing ``None`` to a key the store does not
        hold creates it, so every device's first connect would add six empty
        rows to its page and fire a trigger watching any of them.
        """
        self._end_restart_window(device_id)
        self._sleep.end(device_id)
        back = _AwayStatus()
        if any(self.state.get(key) is not None for key in back.state_keys(device_id)):
            self._publish_status(device_id, back)

    def _publish_status(self, device_id: str, status: _AwayStatus) -> None:
        """Write why a device is away, all six keys in one batch with the
        presence word they make, the sentence masked with this device's
        secrets first. Whether its driver is at fault is noted before the
        write, for a page that reads the device again on hearing it."""
        note = self._drivers_at_fault.add if status.driver_at_fault else self._drivers_at_fault.discard
        note(device_id)
        if status.offline_detail:
            status = replace(status, offline_detail=get_secret_registry().masked(
                Exit.SENTENCE, status.offline_detail, device_id,
            ))
        word = self.presence_of(device_id, {
            "restarting": status.restarting, "asleep": status.asleep,
            "offline_reason": status.offline_reason,
        })
        self.state.set_batch(
            {**status.state_keys(device_id), f"device.{device_id}.presence": word},
            source="device_manager",
        )

    def _set_bridge_offline_reason(self, device_id: str, bridge_id: str) -> None:
        """Publish the offline-reason keys for a bridge-routed device whose
        bridge is down (a direct taxonomy entry, not classified from an error).
        """
        from openavc.core.connection_fault import bridge_offline_fault

        bridge_name = self.state.get(f"device.{bridge_id}.name") or bridge_id
        fault = bridge_offline_fault(str(bridge_name))
        # The bridge being down is about a different box, so it outranks any
        # window this device happened to have open: no amount of waiting for
        # this device to finish booting fixes the one carrying its traffic.
        self._end_restart_window(device_id)
        self._publish_status(device_id, _AwayStatus(
            offline_reason=fault.code, offline_detail=fault.message,
        ))
