"""Sending a command to a device: the order its checks run in, and the one
rule for whether a command goes out now.

``send_command`` is the one door every caller passes (a panel press, a macro, a
script, the cloud, REST). It refuses a command name the driver does not declare,
and a file command sent from a door that cannot give or take a file, BEFORE it
asks whether the device is connected: the sentence that helps there is about
the name or the door, not the network. A send the driver raises on is published
as ``device.error.<id>`` and raised again; a parameter the checks refuse is
raised with no event, since nothing reached the device. The checks read off
the driver's own declaration are core/command_gates.py. A return is a plain
success; a send that went nowhere or only partly worked raises
``CommandOutcomeError`` with its code, which is how a caller tells them apart
(drivers/command_outcome.py).

A step or a control's action that saved a secret parameter on this system
names it in ``saved``, and the value is filled in here from this system's
login file, against the live driver, before anything else reads the
parameters (``command_gates.fill_saved_params``); a marker any other door
sends is refused.

What a secret parameter's value may reach is decided here, since this door
holds the declaration: the device's masking learns the value before the
checks run, a refusal names the parameter without it, a ``device.error`` the
send publishes is masked with the device's secrets, and a door that logs or
announces a command asks ``params_shown`` for the copy it may show
(``core/command_gates.py``).

The rule worth knowing before changing it: whether a command goes out now is
one rule, ``command_goes_out``. Nothing goes out to a paused device, a command
declaring ``available_offline`` included: the pause holds it for Live Test or a
Device Audit, and a Wake-on-LAN Power On would switch the equipment on under
it. Otherwise the device accepts commands (connected, or its connection held
open until it answers, ``accepts_commands``, which is also the gate a setting
write passes), or the command declares ``available_offline``. send_command's
gate, a macro's "skip if offline" and a group command's offline skip all ask
it, so a skip never drops a command the send would have let through: the
Wake-on-LAN Power On is needed exactly while the device is offline.

Mixed into DeviceManager (core/device_manager.py).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any, TYPE_CHECKING

from openavc.core import saved_params
from openavc.core.command_gates import (
    available_offline,
    check_command_declared,
    check_file_door,
    coerce_child_id_params,
    fill_saved_params,
    refuse_not_connected,
    refuse_saved_where_not_secret,
    register_secret_values,
    send_file_command,
    shown_params,
    validate_command_params,
)
from openavc.core.connection_fault import is_own_side_fault
from openavc.core.device_errors import (
    device_asleep,
    device_error_text,
    device_paused,
    device_restarting,
    mark_failed_command,
    not_connected,
)
from openavc.core.device_presence import TAKES_COMMANDS, TAKES_NO_COMMAND
from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.secret_audience import Exit

if TYPE_CHECKING:
    from openavc.core.device_sleep import SleepBook
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore
    from openavc.drivers.base import BaseDriver


def _saved_value(name: str) -> str | None:
    """A command parameter saved on this system, by its marker's name."""
    from openavc.core.device_logins import device_logins, param_owner

    return device_logins().secret(param_owner(name), saved_params.FIELD)


def _checked_params(
    driver: BaseDriver, device_id: str, command: str, params: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """The command's parameters as the driver gets them: child ids coerced,
    then checked against the declaration.

    A parameter refused here never reached the device, so the device reported
    nothing and send_command publishes no device.error for it. The refusal is
    still marked with its command, so a control's script call words it as a
    press on that command does.

    The device's masking learns each secret value twice: as it was given,
    before the checks, so a refused one is masked too, and as the driver
    gets it (trimmed, a label as its wire value).
    """
    register_secret_values(driver, device_id, command, params)
    try:
        params = coerce_child_id_params(driver, command, params)
        checked = validate_command_params(driver, command, params)
    except Exception as exc:
        mark_failed_command(exc, device_id, command)
        raise
    register_secret_values(driver, device_id, command, checked)
    return checked


def _error_announced(device_id: str, exc: BaseException) -> str:
    """What ``device.error.<id>`` says of a failed send: ``device_error_text``
    with this device's secrets masked, a secret parameter the driver echoed
    included."""
    return get_secret_registry().masked(Exit.SENTENCE, device_error_text(exc), device_id)


class DeviceCommandsMixin:
    """The command door and the rule for whether a command goes out.

    Holds no state of its own. From its host (DeviceManager) it reads
    ``state``, ``events``, ``_devices``, ``_device_configs`` and ``_sleep``
    (core/device_away.py),
    and asks ``_live_driver``, ``_require_control_target``,
    ``restart_seconds_left``, ``presence_of`` and ``_note_command_sent``
    (core/device_away.py), ``is_paused`` and ``pause_holder``
    (core/device_pause.py) and ``kick_reconnect`` (core/device_reconnect.py).
    """

    state: StateStore
    events: EventBus
    _devices: dict[str, BaseDriver]
    _device_configs: dict[str, dict[str, Any]]
    _sleep: SleepBook

    async def send_command(
        self,
        device_id: str,
        command: str,
        params: dict[str, Any] | None = None,
        *,
        files_allowed: bool = False,
        saved: Collection[str] = (),
    ) -> Any:
        """Send a command to a device by ID.

        Any exception raised by the driver's ``send_command`` is published as
        ``device.error.<device_id>`` (payload: ``{"device_id", "error"}``, the
        error in ``device_error_text``'s words, the device's secrets masked)
        and then re-raised. A refusal before sending (an undeclared name, the
        wrong door, offline, a parameter the declaration refuses) is raised
        with no event. Transport-level loss is reported separately as
        ``device.disconnected.<device_id>`` from the transport callback; the
        two events are complementary — see ``event_bus.py`` for the policy.

        ``files_allowed`` is the caller saying it can give and take files:
        Send Command's background runs (``core/command_runs.py``) and the
        Device Audit. A command that takes a file or hands one back
        (``spec.is_file_command``) is refused everywhere else with
        :class:`FileCommandError`; this method is the one gate every door
        passes, so no door can run one by accident.

        ``saved`` is a macro step or a control's action naming the parameters
        it saved on this system, or the command route's ``saved`` list, which
        the Programmer's Test of an action fills in (``core/saved_params.py``);
        their values are filled in here where the driver marks the parameter
        secret. Any other saved-on-this-system marker is refused with
        CommandParamError.
        """
        refuse_not_connected(device_id, command, params)
        driver = self._live_driver(device_id)
        # Before the connected-gate on purpose: a command name the driver does
        # not declare is wrong whether or not the device happens to be online,
        # and "Device 'x' is not connected" would send the author to look at
        # the network instead of at the name they typed.
        check_command_declared(driver, device_id, command)
        # The same for a file command sent from a door with no file: the
        # sentence that helps is where it runs from, not that the device is
        # offline.
        file_command = check_file_door(driver, command, params, files_allowed)
        # And for a saved value: what helps is where to enter it.
        refuse_saved_where_not_secret(driver, command, params, self._device_name(device_id))
        params = fill_saved_params(driver, command, params, saved_params.filler(saved, _saved_value))
        self._require_control_target(device_id)
        # The connected-gate is skipped for commands the driver declares
        # available_offline — a handler that needs no live connection (e.g. a
        # Wake-on-LAN power_on) so a macro, panel button, or schedule can wake a
        # device that has gone fully off the network, but not one paused for
        # somebody else's session. Param validation below still runs for every
        # command. A connection held offline until the device answers is open,
        # so it takes commands (accepts_commands).
        if not self.command_goes_out(device_id, command):
            # Someone just asked for this device by name. That is the clearest
            # signal we ever get that it's wanted back, and most of the people
            # who send it are standing at a panel with no access to the IDE —
            # so retry now instead of leaving them to wait out the interval.
            self.kick_reconnect(device_id)
            raise self._offline_refusal(device_id)
        # Outside the try below on purpose: a refused parameter emits no
        # device.error (_checked_params).
        params = _checked_params(driver, device_id, command, params)
        try:
            if file_command is None:
                result = await driver.send_command(command, params)
            else:
                result = await send_file_command(driver, device_id, file_command, params)
        except Exception as exc:
            mark_failed_command(exc, device_id, command)
            await self.events.emit(
                f"device.error.{device_id}",
                {"device_id": device_id, "error": _error_announced(device_id, exc)},
            )
            raise
        # Armed only on a send that did not raise. A command that never left
        # the building has not restarted anything, and arming on the attempt
        # would suppress the very fault that stopped it.
        self._note_command_sent(device_id, driver, command)
        return result

    def params_shown(self, device_id: str, command: str, params: Any) -> Any:
        """``params`` as a door may log or announce them: each secret
        parameter's value as ``***``, by the device's live declaration; every
        value, for a device with no live driver (``command_gates.shown_params``)."""
        return shown_params(self._devices.get(device_id), command, params)

    def _device_name(self, device_id: str) -> str:
        """The device's name in the project, else its id."""
        return (self._device_configs.get(device_id) or {}).get("name") or device_id

    def _offline_refusal(self, device_id: str) -> ConnectionError:
        """Why a command to this device cannot go out now.

        Inside a commanded-restart window the refusal is the same refusal but a
        different sentence: "not connected" sends the reader to look at the
        device, and the honest instruction there is to wait. The same for a
        device we put to sleep, which its wake command brings back. A pause
        comes first: it refuses the wake command too, and it outlasts a
        restart window, since nothing reconnects a paused device. A fault on
        OpenAVC's own side (a missing login) is the reason whatever window or
        sleep is kept under it, so it is refused as not connected.
        """
        if self.is_paused(device_id):
            return device_paused(device_id, self.pause_holder(device_id))
        if is_own_side_fault(self.state.get(f"device.{device_id}.offline_reason")):
            return not_connected(device_id)
        remaining = self.restart_seconds_left(device_id)
        if remaining is not None:
            return device_restarting(device_id, remaining)
        sleep = self._sleep.get(device_id)
        if sleep is not None and sleep.asleep:
            return device_asleep(device_id, sleep.wake_label)
        return not_connected(device_id)

    def command_works_offline(self, device_id: str, command: Any) -> bool:
        """Whether ``command`` goes out to ``device_id`` with no live
        connection (``available_offline``). False for an unknown device or
        command. Asked by ui/action_devices.py for the panel's press marks."""
        driver = self._devices.get(device_id)
        if driver is None or not isinstance(command, str):
            return False
        return available_offline(driver, command)

    def accepts_commands(self, device_id: str) -> bool:
        """Whether a command sent to this device now would go out.

        True while its presence word takes commands (core/device_presence.py
        ``TAKES_COMMANDS``: connected), and also while its connection is open
        but held offline until it answers a poll or a liveness probe
        (BaseDriver.held_offline, after the poll loop's silence check or the probe
        dropped it). A device that goes quiet in standby is held like that,
        and the Power On that wakes it has to reach it: refusing it there
        would leave the device off for good. The word stays ``offline`` while
        such a connection opens and closes, so the hold is asked of the
        driver. The one rule for the setting gate; a command asks
        command_goes_out, which adds the commands that need no connection.
        """
        if self.presence_of(device_id) in TAKES_COMMANDS:
            return True
        return getattr(self._devices.get(device_id), "held_offline", False) is True

    def command_goes_out(self, device_id: str, command: str) -> bool:
        """Whether this command sent to this device now would go out.

        None under a word that takes no command (core/device_presence.py
        ``TAKES_NO_COMMAND``: paused, whoever holds the pause), a command
        declaring available_offline included. The pause is asked as well
        (``is_paused``), because a device asleep or restarting when it was
        paused keeps that word, and its wake command is the one that must not
        go out. Otherwise the device accepts commands (accepts_commands), or
        the command declares available_offline. The one rule for
        send_command's gate, a macro's "skip if offline" and a group
        command's offline skip, so a skip never drops a command the send
        would have let through: the Wake-on-LAN Power On is needed exactly
        while the device is offline.
        """
        if self.is_paused(device_id) or self.presence_of(device_id) in TAKES_NO_COMMAND:
            return False
        if self.accepts_commands(device_id):
            return True
        driver = self._devices.get(device_id)
        return driver is not None and available_offline(driver, command)
