"""The rules a rebuild's hold on ``device.<id>.connected`` follows, one by one.

core/connection_hold.py: from a rebuild's start to its first connect's
outcome, a device's ``connected`` changes are not judged; at the settle the
triggers watching it are judged once, on before and outcome, when they
differ. tests/test_device_edit_keeps_readings.py drives the whole path on a
real engine; here each ending and guard is pinned on its own, and the device
manager's endings with no connect through a real DeviceManager.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from openavc.core import device_sleep
from openavc.core.connection_hold import ConnectionHold
from openavc.core.device_manager import DeviceManager
from openavc.core.device_settle import BRING_UP as _BRING_UP
from openavc.core.device_sleep import SleepBook
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver, ConnectionFaultError
from openavc.drivers.registry import _DRIVER_REGISTRY

KEY = "device.w.connected"
WORD = "device.w.presence"


class _Judged:
    """A hold whose judge records each change it is handed, reading
    ``read`` (a store of its own, ``published``, by default)."""

    def __init__(self, read=None, hold_seconds: float = 60.0) -> None:
        self.changes: list[tuple[str, Any, Any]] = []
        self.live = True
        self.published: dict[str, Any] = {}
        self.hold = ConnectionHold(
            lambda key, before, outcome: self.changes.append((key, before, outcome)),
            lambda: self.live,
            read or self.published.get,
            hold_seconds=hold_seconds,
        )

    def now(self, connected: Any, word: Any) -> None:
        self.published.update({KEY: connected, WORD: word})


def test_a_device_that_comes_back_is_judged_nothing_and_one_left_offline_once():
    j = _Judged()
    j.now(True, "online")
    j.hold.begin("w")
    assert j.hold.holds(KEY) and j.hold.holds(WORD)
    assert not j.hold.holds("device.w.power")
    assert not j.hold.holds("device.other.connected")
    j.now(False, "connecting")
    j.now(True, "online")
    j.hold.settle("w")
    assert j.changes == [] and not j.hold.holds(KEY)

    j.hold.begin("w")
    j.now(False, "offline")
    j.hold.settle("w")
    assert j.changes == [(KEY, True, False), (WORD, "online", "offline")]


def test_connected_is_compared_as_true_or_false():
    j = _Judged()
    j.now(False, "offline")
    j.hold.begin("w")
    j.now(None, "offline")
    j.hold.settle("w")
    assert j.changes == []


def test_a_second_rebuild_keeps_the_values_before_the_first():
    j = _Judged()
    j.now(True, "online")
    j.hold.begin("w")
    j.now(False, "connecting")
    j.hold.begin("w")
    j.now(False, "offline")
    j.hold.settle("w")
    assert j.changes == [(KEY, True, False), (WORD, "online", "offline")]


def test_an_instance_a_newer_one_replaced_settles_nothing():
    j = _Judged()
    j.now(True, "online")
    old, new = object(), object()
    j.hold.begin("w")
    j.hold.own("w", old)
    j.hold.own("w", new)
    j.now(False, "offline")
    j.hold.settle("w", old)
    assert j.hold.holds(KEY) and j.changes == []
    j.now(True, "online")
    j.hold.settle("w", new)
    assert not j.hold.holds(KEY) and j.changes == []


def test_a_settle_while_the_triggers_are_paused_waits_for_their_start():
    j = _Judged()
    j.live = False
    j.now(True, "online")
    j.hold.begin("w")
    j.now(False, "offline")
    j.hold.settle("w")
    j.hold.begin("w")
    j.hold.settle("w")
    assert j.changes == []

    j.live = True
    j.hold.flush()

    assert j.changes == [(KEY, True, False), (WORD, "online", "offline")]
    j.hold.flush()
    assert len(j.changes) == 2


def test_a_removal_and_a_stop_judge_nothing():
    j = _Judged()
    j.now(True, "online")
    j.hold.begin("w")
    j.hold.drop("w")
    j.hold.begin("x")
    j.hold.clear()
    j.now(False, "offline")
    j.hold.settle("w")
    j.hold.settle("x")
    assert j.changes == []
    assert not j.hold.holds(KEY)


async def test_a_hold_nobody_settles_is_settled_from_the_published_values():
    j = _Judged(hold_seconds=0.05)
    j.now(True, "online")
    j.hold.begin("w")
    j.now(False, "offline")
    await asyncio.sleep(0.15)
    assert j.changes == [(KEY, True, False), (WORD, "online", "offline")]
    assert not j.hold.holds(KEY)


# --- the device manager's endings with no connect ----------------------------

DRIVER = "acme_hold_widget"


class _Widget(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": DRIVER, "name": "Acme Hold Widget", "manufacturer": "Acme",
        "category": "utility", "transport": "tcp", "default_config": {},
        "commands": {}, "state_variables": {}, "config_schema": {},
    }
    fail_next: BaseException | None = None

    async def connect(self) -> None:
        failure, type(self).fail_next = type(self).fail_next, None
        if failure is not None:
            raise failure
        self._connected = True
        self.set_state("connected", True)

    async def disconnect(self) -> None:
        self._connected = False

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def stop_polling(self) -> None:
        return None


@pytest.fixture
async def dm(tmp_path, monkeypatch):
    _DRIVER_REGISTRY[DRIVER] = _Widget
    path = tmp_path / device_sleep.RECORD_NAME
    monkeypatch.setattr(device_sleep, "_default_path", lambda: path)
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    manager._sleep = SleepBook(device_sleep._default_path)
    judged = _Judged(read=state.get)
    manager.connection_hold = judged.hold
    manager.judged = judged
    await manager.add_device(_cfg())
    yield manager
    await manager.disconnect_all()
    _DRIVER_REGISTRY.pop(DRIVER, None)
    _Widget.fail_next = None


def _cfg(**extra: Any) -> dict[str, Any]:
    return {"id": "w", "driver": DRIVER, "name": "Widget",
            "config": {"host": "192.0.2.50", "port": 4300}, **extra}


async def test_a_rebuild_left_for_the_bring_up_round_settles_at_its_first_attempt(dm):
    await dm.update_device("w", _cfg(name="Renamed"), defer_connect=True)
    assert dm.connection_hold.is_held("w")

    _Widget.fail_next = ConnectionFaultError("", code="unreachable")
    await dm.bring_up()

    assert not dm.connection_hold.is_held("w")
    assert dm.judged.changes == [(KEY, True, False), (WORD, "online", "offline")]


async def test_a_rebuild_paused_before_its_connect_settles_as_published(dm):
    await dm.pause_device("w", purpose="audit")
    dm.judged.changes.clear()

    await dm.update_device("w", _cfg(name="Renamed"))

    assert not dm.connection_hold.is_held("w")
    assert dm.judged.changes == []


async def test_removing_a_device_mid_rebuild_judges_nothing(dm):
    await dm.update_device("w", _cfg(name="Renamed"), defer_connect=True)

    await dm.remove_device("w")

    assert not dm.connection_hold.is_held("w")
    assert dm.judged.changes == []


async def test_a_bare_device_manager_holds_nothing():
    manager = DeviceManager(StateStore(), EventBus())
    assert not manager.connection_hold.is_held("w")


async def test_a_bring_up_a_reconnect_ended_leaves_the_hold_to_the_reconnect(dm):
    """The Reconnect's own attempt is on the same instance and settles the
    rebuild; settling as the bring-up ended would judge the moment between."""
    await dm.update_device("w", _cfg(name="Renamed"), defer_connect=True)
    driver = dm.get_driver("w")

    await dm._settle_first("w", driver, None)

    assert dm.connection_hold.is_held("w")
    await dm._attempt_through("w", driver, _BRING_UP)  # the Reconnect's dial
    assert not dm.connection_hold.is_held("w")
    assert dm.judged.changes == []


async def test_a_bring_up_a_pause_ended_settles_as_published(dm):
    await dm.update_device("w", _cfg(name="Renamed"), defer_connect=True)
    driver = dm.get_driver("w")
    await dm.pause_device("w", purpose="audit")

    await dm._settle_first("w", driver, None)

    assert not dm.connection_hold.is_held("w")
