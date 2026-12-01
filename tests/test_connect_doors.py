"""What follows a connect attempt is the same whichever door made it.

Seven doors try to connect a device: its bring-up, a drop, the retry loop,
Reconnect, a resume after a pause, a setup action's own reconnect, and the
end of a setup action, which hands the device back to the retry. Each one is
run here against each outcome an attempt can have, and each has to leave the
device in the same place: a refused login sends no further login and waits
for a person; a fault only a person can clear stops once the retry has had
its own tries; a device that is only away is retried; and one that connects
has the settings queued while it was away sent, with nothing left on its
card. An invented device that opens no socket.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest

from openavc.core.connection_fault import (
    AUTH_FAILED,
    CONNECTION_REFUSED,
    HOST_KEY_REJECTED,
    NO_RESPONSE,
)
from openavc.core.device_manager import DeviceManager
from openavc.core.device_reconnect import _MAX_PERMANENT_FAULT_ATTEMPTS
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver, ConnectionFaultError
from openavc.drivers.registry import _DRIVER_REGISTRY

DRIVER = "acme_door_widget"
QUEUED = {"label_text": "Lobby"}

# What one connect does: raise one of these, come up ("up"), or come up and
# close again while the driver is still starting up, with why.
REFUSED = "refused"
PERMANENT = "permanent"
AWAY = "away"
UP = "up"
REFUSED_AT_START_UP = "refused at start-up"
CLOSED_AT_START_UP = "closed at start-up"

_RAISED = {
    REFUSED: lambda: ConnectionFaultError("Login rejected", code=AUTH_FAILED),
    PERMANENT: lambda: ConnectionFaultError("The host key changed", code=HOST_KEY_REJECTED),
    AWAY: lambda: ConnectionRefusedError("refused by 192.0.2.40:4200"),
}
_CLOSED = {
    REFUSED_AT_START_UP: (AUTH_FAILED, "Login rejected"),
    CLOSED_AT_START_UP: (NO_RESPONSE, ""),
}
# The code a drop carries for each outcome, as the driver stashes it.
_DROPPED_FOR = {REFUSED: AUTH_FAILED, PERMANENT: HOST_KEY_REJECTED, AWAY: CONNECTION_REFUSED}
_REASON = {
    REFUSED: AUTH_FAILED, PERMANENT: HOST_KEY_REJECTED, AWAY: CONNECTION_REFUSED,
    REFUSED_AT_START_UP: AUTH_FAILED, CLOSED_AT_START_UP: NO_RESPONSE,
}


class _Widget(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": DRIVER, "name": "Acme Door Widget", "manufacturer": "Acme",
        "transport": "tcp", "default_config": {}, "commands": {},
        "state_variables": {}, "config_schema": {},
        "device_settings": {
            "label_text": {"type": "string", "label": "Label", "setup": False},
        },
    }
    # What each connect does, in order; the last one repeats. The class's is
    # the first instance's; a test then sets the instance's own.
    plan: list[str] = [UP]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.logins = 0
        self.written: list[tuple[str, Any]] = []

    async def connect(self) -> None:
        self.logins += 1
        step = self.plan[min(self.logins, len(self.plan)) - 1]
        if step in _RAISED:
            raise _RAISED[step]()
        self._connected = True
        self.set_state("connected", True)
        if step in _CLOSED:
            self._force_disconnect(*_CLOSED[step])

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def set_device_setting(self, key: str, value: Any) -> Any:
        self.written.append((key, value))
        return True

    async def stop_polling(self) -> None:
        return None


class _Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.said.append(record.getMessage())

    def paused(self) -> int:
        return sum("auto-reconnect paused" in line for line in self.said)


@pytest.fixture
def dm():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    manager._reconnect_delay = lambda device_id, attempt: 0.001
    _DRIVER_REGISTRY[DRIVER] = _Widget
    yield manager
    _DRIVER_REGISTRY.pop(DRIVER, None)
    _Widget.plan = [UP]


@pytest.fixture
def lines():
    handler = _Lines()
    logger = logging.getLogger("openavc")
    logger.addHandler(handler)
    yield handler
    logger.removeHandler(handler)


def _config(queued: bool = False) -> dict[str, Any]:
    config: dict[str, Any] = {
        "id": "dev", "driver": DRIVER, "name": "Dev",
        "config": {"host": "192.0.2.40", "port": 4200},
    }
    if queued:
        config["pending_settings"] = dict(QUEUED)
    return config


async def _added(dm: DeviceManager, first: str) -> _Widget:
    """The device added with its first connect doing ``first``, any retry
    that started stood down again, and its login count back at nought."""
    _Widget.plan = [first]
    await dm.add_device(_config())
    driver = dm._devices["dev"]
    await _closes_settled(driver)
    await dm._cancel_reconnect("dev")
    driver.logins = 0
    return driver


async def _closes_settled(driver: BaseDriver) -> None:
    """Let a drop's deferred clean-up run, which emits the disconnect event."""
    for _ in range(3):
        if driver._drop_cleanups:
            await asyncio.gather(*list(driver._drop_cleanups), return_exceptions=True)
        await asyncio.sleep(0)


async def _through_door(dm: DeviceManager, door: str, outcome: str, lines: _Lines) -> _Widget:
    """Run ``door`` on a device that is away for an unrelated reason, its
    attempt doing ``outcome``, with a setting queued while it was away."""
    if door == "bring_up":
        _Widget.plan = [outcome]
        lines.said.clear()
        await dm.add_device(_config(queued=True))
        return dm._devices["dev"]
    if door == "drop":
        driver = await _added(dm, UP)
        # Held as a keeper hands it over: the intake would send a connected
        # device its queue at once.
        dm.take_pending("dev", dict(QUEUED))
        driver.plan = [outcome]
        lines.said.clear()
        driver._force_disconnect(_DROPPED_FOR[outcome], "Dropped")
        return driver
    if door == "setup_end":
        # The run's end has no attempt of its own: it hands back the device
        # whose standing reason is the outcome of the attempt before it.
        driver = await _added(dm, outcome)
        await dm.store_pending_settings("dev", dict(QUEUED))
        lines.said.clear()
        await dm.begin_setup("dev", driver)
        await dm.end_setup("dev", driver)
        return driver
    driver = await _added(dm, AWAY)
    await dm.store_pending_settings("dev", dict(QUEUED))
    driver.plan = [outcome]
    lines.said.clear()
    if door == "retry":
        dm._start_reconnect("dev")
    elif door == "reconnect":
        await dm.reconnect_device("dev")
    elif door == "resume":
        await dm.pause_device("dev")
        await dm.resume_device("dev")
    elif door == "setup_reconnect":
        await dm.begin_setup("dev", driver)
        try:
            await dm.reconnect_in_place("dev", driver)
        except ConnectionError:
            pass  # the handler is told; the run's end hands the device back
        await dm.end_setup("dev", driver)
    return driver


async def _settled(dm: DeviceManager, driver: _Widget, enough: int) -> None:
    """Let the retry run until it stops, or has dialed ``enough`` times."""
    for _ in range(400):
        await _closes_settled(driver)
        if "dev" not in dm._reconnect_tasks or driver.logins >= enough:
            return
        await asyncio.sleep(0.002)


def _left(dm: DeviceManager, driver: _Widget) -> dict[str, Any]:
    key = "device.dev."
    return {
        "connected": dm.state.get(f"{key}connected"),
        "reason": dm.state.get(f"{key}offline_reason"),
        "stopped": dm.state.get(f"{key}reconnect_failed"),
        "retrying": "dev" in dm._reconnect_tasks,
        "queued": dict(dm.get_device_config("dev").get("pending_settings") or {}),
        "sent": list(driver.written),
    }


DOORS = ("bring_up", "drop", "retry", "reconnect", "resume", "setup_reconnect", "setup_end")
# Logins each door sends itself: the retry's first attempt is its own; a drop
# and the end of a setup run make none.
OWN_LOGINS = {
    "bring_up": 1, "drop": 0, "retry": 1, "reconnect": 1, "resume": 1,
    "setup_reconnect": 1, "setup_end": 0,
}
# A drop has nothing that comes up, and the end of a setup run on a device
# that is connected does nothing.
_CASES = [
    (door, outcome)
    for outcome in (REFUSED, PERMANENT, AWAY, UP)
    for door in DOORS
    if not (outcome == UP and door in ("drop", "setup_end"))
]


@pytest.mark.parametrize(("door", "outcome"), _CASES, ids=[f"{d}-{o}" for d, o in _CASES])
async def test_every_door_settles_an_attempt_alike(dm, lines, door, outcome):
    driver = await _through_door(dm, door, outcome, lines)
    try:
        # A permanent fault: the retry stops after its own tries. Anything
        # else: enough dials to see the retry is still going.
        await _settled(dm, driver, enough=OWN_LOGINS[door] + _MAX_PERMANENT_FAULT_ATTEMPTS + 2)
        left = _left(dm, driver)
        if outcome == UP:
            assert left == {
                "connected": True, "reason": None, "stopped": None, "retrying": False,
                "queued": {}, "sent": [("label_text", "Lobby")],
            }
            assert dm.state.get("device.dev.reconnect_attempt") is None
            assert driver.logins == 1
            return
        assert left["connected"] is False
        assert left["reason"] == _REASON[outcome]
        assert left["queued"] == QUEUED and left["sent"] == []
        if outcome == REFUSED:
            # One login per person's action: the door's own, or none. The
            # pause is said once: the end of a setup run hands back a device
            # its attempt before the run already paused, and says nothing new.
            assert driver.logins == OWN_LOGINS[door]
            assert (left["stopped"], left["retrying"]) == (True, False)
            assert lines.paused() == (0 if door == "setup_end" else 1)
        elif outcome == PERMANENT:
            # The retry gets its own tries; the retry door's first is one.
            before = 0 if door == "retry" else OWN_LOGINS[door]
            assert driver.logins == before + _MAX_PERMANENT_FAULT_ATTEMPTS
            assert (left["stopped"], left["retrying"]) == (True, False)
        else:
            assert (left["stopped"], left["retrying"]) == (None, True)
    finally:
        await dm._cancel_reconnect("dev")
        dm._cancel_all_pause_expiries()


# A connect that returns with the device already down again: the link came
# up, then closed while the driver was still starting up. Every door that
# dials reads that as the failed attempt it is, as the retry loop always has:
# nothing is sent to the closed connection, and a login refused there is the
# attempt's one login, a setup action's reconnect included.
_START_UP_DOORS = ("bring_up", "retry", "reconnect", "resume", "setup_reconnect")
_START_UP_CASES = [
    (door, outcome)
    for outcome in (REFUSED_AT_START_UP, CLOSED_AT_START_UP)
    for door in _START_UP_DOORS
]


@pytest.mark.parametrize(
    ("door", "outcome"), _START_UP_CASES, ids=[f"{d}-{o}" for d, o in _START_UP_CASES],
)
async def test_a_connection_closed_during_start_up_is_a_failed_attempt_at_every_door(
    dm, lines, door, outcome,
):
    driver = await _through_door(dm, door, outcome, lines)
    try:
        await _settled(dm, driver, enough=4)
        left = _left(dm, driver)
        assert left["connected"] is False
        assert left["reason"] == _REASON[outcome]
        assert left["queued"] == QUEUED and left["sent"] == []
        if outcome == REFUSED_AT_START_UP:
            assert driver.logins == 1
            assert (left["stopped"], left["retrying"]) == (True, False)
            assert lines.paused() == 1
        else:
            assert (left["stopped"], left["retrying"]) == (None, True)
    finally:
        await dm._cancel_reconnect("dev")
        dm._cancel_all_pause_expiries()


async def test_a_setup_actions_reconnect_that_closes_during_start_up_says_why(dm):
    """The handler hears that its reconnect failed, and why, rather than
    carrying on as if the device were up."""
    driver = await _added(dm, AWAY)
    driver.plan = [REFUSED_AT_START_UP]
    await dm.begin_setup("dev", driver)
    try:
        with pytest.raises(ConnectionFaultError) as raised:
            await dm.reconnect_in_place("dev", driver)
    finally:
        await dm.end_setup("dev", driver)
        await dm._cancel_reconnect("dev")
    # Typed, as a connect that raised the refusal itself would be: a handler
    # that defers a plain connection failure still stops on this one.
    assert raised.value.fault_code == AUTH_FAILED
    assert str(raised.value) == "Login rejected"


async def test_a_device_handed_back_to_the_retry_reads_as_retrying(dm, lines):
    """A device stopped for a fault only a person can clear, handed back to
    the retry by the end of a setup action: it does not read "not retrying"
    while the retry runs, and a login the retry then finds refused is said."""
    driver = await _added(dm, PERMANENT)
    dm._stop_reconnect_for_permanent_fault("dev", HOST_KEY_REJECTED)
    driver.plan = [REFUSED]
    lines.said.clear()
    await dm.begin_setup("dev", driver)
    await dm.end_setup("dev", driver)
    try:
        assert "dev" in dm._reconnect_tasks
        assert dm.state.get("device.dev.reconnect_failed") is None
        await _settled(dm, driver, enough=3)
        assert driver.logins == 1
        assert dm.state.get("device.dev.reconnect_failed") is True
        assert lines.paused() == 1
    finally:
        await dm._cancel_reconnect("dev")
