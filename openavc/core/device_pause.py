"""A device paused on purpose: held disconnected for somebody who needs its
port, the part of DeviceManager behind ``pause_device`` and ``resume_device``.

Two callers pause a device: the Driver Builder's Live Test (through POST
/devices/{id}/pause), which opens its own session to a device that takes one
connection at a time, and a device audit. While paused the device is on the
intentional-disconnect list, so nothing reconnects it behind the holder's back,
and ``device.<id>.paused`` and ``device.<id>.paused_for`` (who holds it) say so
on the device page.

The rule worth knowing before changing it: a pause belongs to whoever took it,
and ends only when they resume it, a Reconnect overrides it, or its backstop
runs out (``PAUSE_TTL``, renewed while the holder stays open, so a closed tab
cannot leave a production device offline for good). Replacing the device's
instance (an edit, a driver reload: core/device_manager.py ``_replace_device``)
is none of those, so the pause is carried across with the time its backstop
had left and when it began (``_pause_to_carry``, then ``_hold_carried_pause``).
A replacement whose driver cannot set the device up leaves nothing to hold
off the wire, so the pause is kept for the replacement that runs the device
again (``_keep_pause``), its backstop's deadline with it; meanwhile the holder
can renew it or let it go, and a Reconnect or a removal ends it.

A paused device is away on purpose, so no offline alert fires for it for an
hour (core/device_presence.py ``on_purpose``, asked by the alert monitor with
``pause_held``). Its flags therefore go up before the disconnect, whose
``connected`` false is the first write the monitor judges.

Mixed into DeviceManager (core/device_manager.py), which re-exports the
constants. Logs under the device manager's name, which is how the log view
files a line as the device's.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from openavc.core.disconnect_marks import DisconnectMarks
from openavc.core.device_settle import RESUME
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.state_store import StateStore

log = get_logger("openavc.core.device_manager")


# Backstop for a test-panel pause whose owner never resumes it (tab closed or
# crashed, request lost). The panel refreshes the pause while it stays open,
# so expiry only fires for genuinely abandoned pauses — without it a paused
# production device stays offline indefinitely with auto-reconnect suppressed.
PAUSE_TTL = 600.0

# Who holds a pause, published as ``device.<id>.paused_for`` so the device page
# can name it: the Driver Builder's Live Test (through POST /devices/{id}/pause)
# or a device audit. Set by the first pause and kept until the device resumes.
PAUSED_FOR_LIVE_TEST = "live_test"
PAUSED_FOR_AUDIT = "audit"

# Who holds a pause, in the words the IDE's device page uses (pausedText.ts).
PAUSE_HOLDERS = {PAUSED_FOR_LIVE_TEST: "Live Test", PAUSED_FOR_AUDIT: "a Device Audit"}


@dataclass(frozen=True)
class HeldPause:
    """A pause as the alert monitor reads it: when it began (wall clock,
    ``time.time()``) and who holds it (``paused_for``)."""

    since: float
    held_for: str | None

    def seconds(self, now: float) -> float:
        """How long the device has been paused at ``now``."""
        return max(0.0, now - self.since)

    def sentence(self) -> str:
        """What an alert says about it: "paused for Live Test since 14:02",
        in this server's local time."""
        at = time.strftime("%H:%M", time.localtime(self.since))
        holder = PAUSE_HOLDERS.get(self.held_for or "")
        return f"paused for {holder} since {at}" if holder else f"paused since {at}"


@dataclass(frozen=True)
class CarriedPause:
    """The pause a device keeps across a replacement (``_pause_to_carry``):
    the seconds its backstop had left, who held it and when it began."""

    seconds_left: float
    held_for: str | None
    since: float | None


@dataclass(frozen=True)
class _KeptPause:
    """The pause of a device no driver runs now (``_keep_pause``): when its
    backstop runs out (monotonic), who holds it and when it began."""

    deadline: float
    held_for: str | None
    since: float | None

    def carried(self) -> CarriedPause:
        """The pause as the replacement that runs the device again carries it."""
        return CarriedPause(max(0.0, self.deadline - time.monotonic()), self.held_for, self.since)


class DevicePauseMixin:
    """Pausing and resuming a device, the backstop that ends an abandoned
    pause, and the pause a device keeps across being re-added.

    Its state is set up by ``_init_pause``. From its host (DeviceManager) it
    reads ``state`` and ``_intentional_disconnect``, and asks ``_live_driver``
    and ``_set_device_state``; ``_cancel_reconnect`` and ``_forget_stopped_retry``
    (core/device_reconnect.py); and ``_attempt_through``, the settle step a
    resume's attempt goes through (core/device_settle.py).
    """

    state: StateStore
    _intentional_disconnect: DisconnectMarks

    def _init_pause(self) -> None:
        self._pause_expiry_tasks: dict[str, asyncio.Task] = {}  # pause TTL backstops
        # When each armed pause expires (monotonic). Kept beside the task
        # because a task can't be asked how much of its sleep is left, and a
        # pause carried across an instance replacement has to carry the time
        # it had remaining rather than restart its term.
        self._pause_deadlines: dict[str, float] = {}
        # When each pause began (wall clock), kept across renewals and a
        # replacement: how long it has been away on purpose, and the time an
        # alert past the hour names.
        self._pause_since: dict[str, float] = {}
        # The pause of each device a replacement left with no driver running
        # it, for the replacement that runs it again (_keep_pause).
        self._kept_pauses: dict[str, _KeptPause] = {}

    async def pause_device(
        self, device_id: str, ttl: float | None = None, purpose: str = PAUSED_FOR_LIVE_TEST,
    ) -> None:
        """Cleanly disconnect a device and suppress auto-reconnect.

        Used by the driver test panel before it opens a competing TCP session
        against the same host:port on single-session devices, and by a device
        audit. The device stays paused until ``resume_device`` is called — or
        until ``ttl`` seconds pass without a re-pause (the holder keeps the
        pause alive while it runs), at which point the device auto-resumes so a
        closed/crashed tab can't strand it offline forever.
        ``device.<id>.paused`` is set so the UI can surface the state, and
        ``device.<id>.paused_for`` names the holder (``purpose``). Re-pausing an
        already-paused device just resets the TTL; the first holder's name stays.
        A device kept paused with no driver running it (``_keep_pause``) has
        its backstop renewed.
        """
        ttl = PAUSE_TTL if ttl is None else ttl
        kept = self._kept_pauses.get(device_id)
        if kept is not None:
            self._kept_pauses[device_id] = replace(kept, deadline=time.monotonic() + ttl)
            return
        driver = self._live_driver(device_id)
        await self._cancel_reconnect(device_id)
        # Add to intentional_disconnect BEFORE disconnect so the disconnected
        # event handler doesn't kick off a reconnect_loop.
        self._intentional_disconnect.add(device_id)
        # Paused BEFORE the disconnect too: the driver writes ``connected``
        # false (and its children's ``online``) as it closes, and the alert
        # monitor judges that write as it is made.
        if not self.state.get(f"device.{device_id}.paused_for"):
            self.state.set(f"device.{device_id}.paused_for", purpose, source="device_manager")
        self._pause_since.setdefault(device_id, time.time())
        self._set_device_state(device_id, "paused", True)
        try:
            await driver.disconnect()
        except Exception as e:
            log.warning(f"pause_device: disconnect raised for {device_id}: {e}")
        self._set_device_state(device_id, "connected", False)
        self._schedule_pause_expiry(device_id, ttl)
        log.info(f"Paused device: {device_id}")

    def _hold_carried_pause(self, device_id: str, carried: CarriedPause) -> None:
        """Re-arm the pause a re-added device carried (``_pause_to_carry``): it
        stays off the wire, whoever held the pause still holds the session it
        was taken to protect, it began when it began, and the backstop gets
        the time it had left."""
        self._intentional_disconnect.add(device_id)
        if carried.since is not None:
            self._pause_since[device_id] = carried.since
        self._set_device_state(device_id, "paused", True)
        self.state.set(f"device.{device_id}.paused_for", carried.held_for, source="device_manager")
        self._set_device_state(device_id, "connected", False)
        self._schedule_pause_expiry(device_id, carried.seconds_left)
        log.info(
            f"Device '{device_id}' was re-added while paused — staying "
            f"paused ({carried.seconds_left:.0f}s left on the backstop)"
        )

    def _schedule_pause_expiry(self, device_id: str, ttl: float) -> None:
        """(Re)arm the auto-resume backstop for a paused device."""
        self._cancel_pause_expiry(device_id)
        task = asyncio.create_task(self._pause_expiry(device_id, ttl))
        self._pause_expiry_tasks[device_id] = task
        self._pause_deadlines[device_id] = time.monotonic() + ttl

    def _cancel_pause_expiry(self, device_id: str) -> None:
        self._pause_deadlines.pop(device_id, None)
        task = self._pause_expiry_tasks.pop(device_id, None)
        if task is not None:
            task.cancel()

    def _forget_pause(self, device_id: str) -> None:
        """Drop a pause's bookkeeping as its device is taken down: the
        backstop, when it began, and a pause kept with no driver running the
        device. A replacement read them first."""
        self._cancel_pause_expiry(device_id)
        self._pause_since.pop(device_id, None)
        self._kept_pauses.pop(device_id, None)

    def _keep_pause(self, device_id: str, carried: CarriedPause) -> None:
        """A replacement carried ``carried`` and its driver could not set
        the device up: the pause is kept for the replacement that runs the
        device again, which takes it as it does any carried pause."""
        self._kept_pauses[device_id] = _KeptPause(
            time.monotonic() + carried.seconds_left, carried.held_for, carried.since,
        )
        log.info(f"Device '{device_id}' stays paused until a driver runs it again")

    def _let_go_of_kept_pause(self, device_id: str) -> bool:
        """End a pause kept while no driver runs the device. True when there
        was one."""
        return self._kept_pauses.pop(device_id, None) is not None

    def _cancel_all_pause_expiries(self) -> None:
        """Cancel every backstop, so none fires a resume mid-shutdown."""
        for device_id in list(self._pause_expiry_tasks.keys()):
            self._cancel_pause_expiry(device_id)

    def is_paused(self, device_id: str) -> bool:
        """True while this device is held disconnected by a pause.

        One reader for the flag, so a caller deciding whether it may reconnect
        a device asks the same question the pause itself answers.
        """
        return bool(self.state.get(f"device.{device_id}.paused"))

    def pause_holder(self, device_id: str) -> str:
        """Who holds this device's pause, in the device page's words ("a
        Device Audit"), or "" when it names nobody: what a refused command
        says (core/device_commands.py ``_offline_refusal``)."""
        return PAUSE_HOLDERS.get(self.state.get(f"device.{device_id}.paused_for") or "", "")

    def pause_held(self, device_id: str) -> HeldPause | None:
        """The device's pause, when it began and who holds it, or None when
        it is not paused: what the alert monitor asks how long the absence
        has been on purpose (core/device_presence.py ``on_purpose``)."""
        since = self._pause_since.get(device_id)
        if since is None:
            return None
        return HeldPause(since, self.state.get(f"device.{device_id}.paused_for"))

    def _pause_to_carry(self, device_id: str) -> CarriedPause | None:
        """The pause a device keeps across a replacement (an edit, a driver
        reload: ``_replace_device``): the seconds its backstop has left, who
        holds it and when it began, or None when it is not paused. Read
        before the take-down, which deletes them.

        The pause belongs to whoever took it, still holding the competing
        session (the Driver Builder's Live Test, an audit), and ends when they
        release it or its backstop runs out. An edit or a driver reload is
        neither, so reconnecting there would put a production device back on a
        port under test without anyone asking. A driver reload is the likelier
        of the two: saving the driver from the Builder is what the Live Test's
        own user does next. A pause kept while no driver ran the device
        (``_keep_pause``) is carried the same way.
        """
        seconds_left = self._pause_remaining(device_id)
        if seconds_left is None:
            kept = self._kept_pauses.pop(device_id, None)
            return kept.carried() if kept is not None else None
        return CarriedPause(
            seconds_left, self.state.get(f"device.{device_id}.paused_for"),
            self._pause_since.get(device_id),
        )

    def _end_pause(self, device_id: str) -> None:
        """The pause is over: its backstop cancelled and both flags cleared."""
        self._cancel_pause_expiry(device_id)
        self._pause_since.pop(device_id, None)
        self._set_device_state(device_id, "paused", False)
        self.state.set(f"device.{device_id}.paused_for", None, source="device_manager")


    def _pause_remaining(self, device_id: str) -> float | None:
        """Seconds left on this device's pause backstop, or None if unpaused.

        Never negative: a deadline already past means the backstop is mid-fire,
        and a carried pause of zero resumes immediately — which is what would
        have happened anyway.
        """
        deadline = self._pause_deadlines.get(device_id)
        if deadline is None:
            return None
        return max(0.0, deadline - time.monotonic())

    async def _pause_expiry(self, device_id: str, ttl: float) -> None:
        try:
            await asyncio.sleep(ttl)
            # Drop our own registration BEFORE resuming, so resume_device's
            # _cancel_pause_expiry doesn't cancel the very task running it.
            self._pause_expiry_tasks.pop(device_id, None)
            self._pause_deadlines.pop(device_id, None)
            log.warning(
                f"[{device_id}] Pause not renewed within {ttl:.0f} s; reconnecting"
            )
            await self.resume_device(device_id)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            # resume_device handles connect failures itself; this guards the
            # device-removed race (ValueError) and anything unexpected.
            log.warning(f"[{device_id}] Pause-expiry auto-resume failed: {e}")
        finally:
            # current_task() raises if the loop is already gone (cancellation
            # during shutdown/teardown) — nothing to clean up in that case.
            try:
                current = asyncio.current_task()
            except RuntimeError:
                current = None
            if current is not None and self._pause_expiry_tasks.get(device_id) is current:
                self._pause_expiry_tasks.pop(device_id, None)
                self._pause_deadlines.pop(device_id, None)

    async def resume_device(self, device_id: str) -> None:
        """Resume a paused device — clear the pause flag and reconnect.

        Idempotent: resuming a device that isn't paused just runs reconnect.
        On connect failure the normal auto-reconnect loop takes over, unless
        the device refused the login: then it waits for a person. A device
        kept paused with no driver running it (``_keep_pause``) is let go,
        with nothing to reconnect.
        """
        if self._let_go_of_kept_pause(device_id):
            return
        driver = self._live_driver(device_id)
        self._intentional_disconnect.discard(device_id)
        self._end_pause(device_id)
        # Of a device that was not paused: its retry would dial again over
        # the connection made here.
        await self._cancel_reconnect(device_id)
        self._forget_stopped_retry(device_id)
        # Settled as every door's attempt is (core/device_settle.py): up
        # drops the stale reason and sends what was queued while it was away;
        # the resume is this login's one try, as a first connect and Reconnect
        # count theirs, so a refused one waits for a person.
        await self._attempt_through(device_id, driver, RESUME)
