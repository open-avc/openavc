"""What a State Change trigger on a device's connection sees of an edit or a
driver update: THE rule for holding a rebuilt device's ``connected`` and
``presence`` changes.

An edit or a driver update is one change to a device's connection. The device
manager rebuilds the device on a new driver instance, and on the way both keys
step through the rebuild: the old instance's disconnect writes ``connected``
false and ``presence`` connecting, both are cleared and written again, and the
new connection writes true and online. A trigger that saw those steps fired
"went offline" for a device that came straight back, and missed one that an
edit left offline while the save had the triggers paused.

So from the start of a rebuild (``begin``, which reads both as they were) to
its first connect's outcome (``settle``, which reads them again), the trigger
engine does not judge the device's changes to either key (``holds``). At the
settle it judges the triggers watching each once, on the value before and the
outcome, and only when they differ: a device that comes back fires nothing,
one left offline fires "went offline" once, one asleep before and after fires
nothing. ``connected`` is compared as true or false. The keys themselves are
never held: panels and scripts still see the device dial again. The
``device.connected.<id>`` event still fires on every new connection, which is
where setup a device needs on each connection belongs.

Each way a rebuild can end settles it: the new instance's first attempt by any
door (core/device_settle.py), and, with no attempt, a rebuild that leaves the
device waiting for its driver, paused or not set up, or a bring-up that skips
it. A removal, and a rebuild that turns the device off, drop it without
judging: the device is gone, or switched off on purpose. A second rebuild before the first settles keeps the first's values
before, and an instance a newer one replaced settles nothing (``owner``). A
hold nobody settles is settled from the published values after
``HOLD_SECONDS``, so a hold left behind by mistake cannot silence a device's
triggers for good. A settle while a save has the triggers paused waits for
them (``flush`` at their start), and is judged against the triggers as now
saved.

The trigger engine owns one (core/trigger_engine.py), which outlives every
rebuild of the triggers; the engine wires it to the device manager, so a
device manager on its own holds nothing (``NO_HOLD``).
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Callable

from openavc.core.pattern_index import matches

# How long a rebuild's hold waits for its first connect to settle before the
# published values settle it: past a connect's own timeout and a save's
# reconcile, with room to spare.
HOLD_SECONDS = 120.0

# The keys a hold covers, ``device.<id>.<prop>``.
HELD_PROPS = ("connected", "presence")


_HELD_KEY = re.compile(rf"device\.([^.]+)\.(?:{'|'.join(HELD_PROPS)})")


def _held_device(key: str) -> str | None:
    """The device id of a held key, else None."""
    match = _HELD_KEY.fullmatch(key)
    return match.group(1) if match else None


def _settles(held: _Held, owner: Any) -> bool:
    """Whether ``owner`` (None for an ending with no attempt) may settle."""
    if owner is None:
        return True
    return held.owner in (None, owner)


def _value(prop: str, value: Any) -> Any:
    """How a held key's value is compared: ``connected`` as true or false."""
    return bool(value) if prop == "connected" else value


@dataclass
class _Held:
    before: dict[str, Any]
    owner: Any = None
    timer: asyncio.TimerHandle | None = None


@dataclass
class _Waiting:
    """A settle the paused triggers have not judged yet."""

    before: dict[str, Any]
    outcome: dict[str, Any] = field(default_factory=dict)


class ConnectionHold:
    """The rebuilds whose connection changes are held, by device id.

    ``judge(key, before, outcome)`` is the trigger engine's: it judges the
    triggers watching ``key`` as one change, and ``live()`` says whether they
    are running. ``read(key)`` reads the store."""

    def __init__(
        self,
        judge: Callable[[str, Any, Any], None],
        live: Callable[[], bool],
        read: Callable[[str], Any],
        hold_seconds: float = HOLD_SECONDS,
    ) -> None:
        self._judge = judge
        self._live = live
        self._read = read
        self._hold_seconds = hold_seconds
        self._held: dict[str, _Held] = {}
        self._waiting: dict[str, _Waiting] = {}

    def begin(self, device_id: str) -> None:
        """A rebuild of ``device_id`` starts. One already held keeps the
        values it had before its first rebuild."""
        if device_id in self._held:
            return
        held = _Held(before=self._values(device_id))
        self._held[device_id] = held
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        held.timer = loop.call_later(self._hold_seconds, self._expire, device_id, held)

    def own(self, device_id: str, owner: Any) -> None:
        """The instance the rebuild built: only its attempts settle it."""
        held = self._held.get(device_id)
        if held is not None:
            held.owner = owner

    def holds(self, key: str) -> bool:
        """Whether a change to ``key`` is held: a held device's connection."""
        device_id = _held_device(key)
        return device_id is not None and device_id in self._held

    def is_held(self, device_id: str) -> bool:
        return device_id in self._held

    def settle(self, device_id: str, owner: Any = None) -> None:
        """The rebuild's first connect has come to what the store now holds.
        With ``owner``, only the instance the rebuild built settles it."""
        held = self._held.get(device_id)
        if held is None or not _settles(held, owner):
            return
        self._release(device_id, held)
        self._hand_on(device_id, _Waiting(held.before, self._values(device_id)))

    def flush(self) -> None:
        """The triggers run again: judge what settled while they were paused."""
        waiting, self._waiting = self._waiting, {}
        for device_id, settled in waiting.items():
            self._hand_on(device_id, settled)

    def drop(self, device_id: str) -> None:
        """The device is gone: its hold ends with nothing judged."""
        held = self._held.get(device_id)
        if held is not None:
            self._release(device_id, held)
        self._waiting.pop(device_id, None)

    def clear(self) -> None:
        """Every hold and every settle waiting, for a stop."""
        for device_id, held in list(self._held.items()):
            self._release(device_id, held)
        self._waiting.clear()

    def _values(self, device_id: str) -> dict[str, Any]:
        return {prop: _value(prop, self._read(f"device.{device_id}.{prop}")) for prop in HELD_PROPS}

    def _hand_on(self, device_id: str, settled: _Waiting) -> None:
        if not self._live():
            # A second rebuild settled in the same pause keeps the first's before.
            first = self._waiting.get(device_id, settled).before
            self._waiting[device_id] = _Waiting(first, settled.outcome)
            return
        for prop in HELD_PROPS:
            before, outcome = settled.before.get(prop), settled.outcome.get(prop)
            if before != outcome:
                self._judge(f"device.{device_id}.{prop}", before, outcome)

    def _release(self, device_id: str, held: _Held) -> None:
        if held.timer is not None:
            held.timer.cancel()
        self._held.pop(device_id, None)

    def _expire(self, device_id: str, held: _Held) -> None:
        if self._held.get(device_id) is held:
            self.settle(device_id)


def watches(trigger: dict[str, Any], key: str) -> bool:
    """Whether ``trigger`` is an enabled State Change trigger on ``key``, its
    key written out or a pattern, matched as the state store matches one."""
    from openavc.core.project_loader import TriggerConfig, reads_as

    if not trigger.get("enabled", True):
        return False
    if reads_as(TriggerConfig, "type", trigger.get("type")) != "state_change":
        return False
    pattern = trigger.get("state_key", "")
    return bool(pattern) and (pattern == key or matches(key, pattern))


class HeldConnections:
    """The trigger engine's side (core/trigger_engine.py): its hold, made on
    first use and kept across every rebuild of the triggers, and the judging
    of what a hold hands on, through the same path as a change to the key."""

    @cached_property
    def connection_hold(self) -> ConnectionHold:
        return ConnectionHold(self._judge_held_change, lambda: self._running, self.state.get)

    def _judge_held_change(self, key: str, before: Any, outcome: Any) -> None:
        """A rebuilt device's connection, judged as one change from before to
        its outcome, by every State Change trigger watching ``key``."""
        for ts in list(self._triggers.values()):
            if watches(ts.trigger, key):
                self._on_state_change(ts, key, before, outcome, "device_manager")

    def _hold_nothing(self) -> None:
        """A stop: no fire waits for a start, and no rebuild is held."""
        self._unpaused.set()
        self.connection_hold.clear()

    def _resume_held(self) -> None:
        """The triggers run again after a pause: a fire whose wait ended goes
        on, and what settled meanwhile is judged."""
        self.connection_hold.flush()
        self._unpaused.set()


class _NoHold:
    """A device manager with no trigger engine wired holds nothing."""

    def begin(self, device_id: str) -> None:
        pass

    def own(self, device_id: str, owner: Any) -> None:
        pass

    def is_held(self, device_id: str) -> bool:
        return False

    def settle(self, device_id: str, owner: Any = None) -> None:
        pass

    def drop(self, device_id: str) -> None:
        pass


NO_HOLD = _NoHold()
