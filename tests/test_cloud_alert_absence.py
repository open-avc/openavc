"""An absence rule asks when a device was last heard from.

That is when its driver last wrote a reading, whether or not the value moved: a
projector polled every few seconds that answers the same thing all afternoon is
reporting. The platform's own words about a device (offline, its reconnect
count) are not the device reporting, and a device that is deleted is not one
that went quiet.

Driven through a real DeviceManager and driver, with the monitor's tick handed
the time.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from openavc.cloud import alert_absence, alert_monitor, alert_quiet
from openavc.cloud.alert_monitor import AlertMonitor
from openavc.cloud.protocol import ALERT, ALERT_RESOLVED, RESOLVED_READING_REMOVED
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers import state_writes
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver

WIDGET = "acme_absence_widget"
TIMEOUT = 120
RULE = {
    "id": "silent", "name": "Not reporting", "rule_type": "absence", "enabled": True,
    "severity": "warning", "category": "device",
    "condition": {"key_prefix": "device.", "threshold_seconds": TIMEOUT},
}
CONFIG = {"id": "widget", "driver": WIDGET, "name": "Widget",
          "config": {"host": "192.0.2.60", "port": 4300}}


class _Widget(BaseDriver):
    DRIVER_INFO = {
        "id": WIDGET, "name": "Widget", "manufacturer": "Acme", "category": "utility",
        "transport": "tcp", "commands": {},
        "state_variables": {"power": {"type": "string", "label": "Power"}},
        "child_entity_types": {
            "zone": {
                "label": "Zone", "id_format": {"type": "integer", "min": 1, "max": 8},
                "state_variables": {"level": {"type": "integer", "label": "Level"}},
            },
        },
    }

    async def connect(self) -> None:
        self._connected = True
        self.set_state("connected", True)

    async def disconnect(self) -> None:
        self._connected = False
        self.set_state("connected", False)

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


class _Agent:
    connected = True


class _Room:
    """A device manager with one device, watched by an absence rule, on a clock
    the test moves."""

    def __init__(self, monkeypatch):
        # Whole seconds, so the seconds added to it come out exact: a message
        # that counts them would otherwise now and then say one fewer.
        self._now = float(int(time.monotonic()))
        # The modules' own clock, never the one the event loop runs on.
        clock = SimpleNamespace(monotonic=lambda: self._now, time=time.time)
        for module in (alert_absence, alert_monitor, alert_quiet, state_writes):
            monkeypatch.setattr(module, "time", clock)
        self.dm = DeviceManager(state=StateStore(), events=EventBus())
        self.monitor = AlertMonitor(_Agent(), self.dm.state, EventBus())
        self.monitor.read_pauses_from(self.dm.pause_held)
        self.monitor.read_reports_from(self.dm.last_report)
        self.monitor._rules = [RULE]
        self.sent: list[tuple[str, dict]] = []
        self.monitor._queue_send = lambda kind, payload: self.sent.append((kind, payload))
        self.dm.state.subscribe("*", self.monitor._on_state_change)

    @property
    def driver(self) -> BaseDriver:
        return self.dm.get_driver("widget")

    async def after(self, seconds: float) -> list[str]:
        """What the monitor has sent once this long has passed and it has ticked."""
        self._now += seconds
        await self.monitor._run_periodic_checks(self._now)
        return [kind for kind, _ in self.sent]


@pytest.fixture
async def room(monkeypatch):
    register_driver(_Widget)
    room = _Room(monkeypatch)
    await room.dm.add_device(dict(CONFIG), defer_connect=True)
    await room.driver.connect()
    room.dm._deferred_connects.discard("widget")
    room.driver.set_state("power", "on")
    try:
        yield room
    finally:
        await room.dm._cancel_reconnect("widget")
        unregister_driver(WIDGET)


async def test_a_device_that_answers_the_same_thing_is_reporting(room):
    for _ in range(10):
        room.driver.set_state("power", "on")
        assert await room.after(60) == []


async def test_so_is_one_whose_child_does(room):
    room.driver.register_child("zone", 1)
    for _ in range(10):
        room.driver.set_child_state("zone", 1, "level", 4)
        assert await room.after(60) == []


async def test_a_device_that_says_nothing_is_not(room):
    assert await room.after(TIMEOUT - 10) == []
    assert await room.after(20) == [ALERT]
    assert room.sent[0][1]["message"] == "Not reporting: widget not reporting for 130s"


async def test_it_clears_when_the_device_answers_the_same_thing_again(room):
    await room.after(TIMEOUT + 10)
    room.driver.set_state("power", "on")

    assert await room.after(10) == [ALERT, ALERT_RESOLVED]


async def test_the_platform_trying_to_reach_it_is_not_the_device_reporting(room):
    """Its reconnect count and its fault are written while it is dead."""
    await room.driver.disconnect()
    sent: list[str] = []
    for attempt in range(1, 6):
        room.dm.state.set("device.widget.reconnect_attempt", attempt, source="device_manager")
        room.dm.state.set("device.widget.offline_reason", f"no_answer_{attempt}", source="device_manager")
        sent = await room.after(60)

    assert sent == [ALERT]


async def test_a_device_that_never_reported_is_timed_from_when_it_was_added(monkeypatch):
    register_driver(_Widget)
    room = _Room(monkeypatch)
    try:
        await room.dm.add_device(dict(CONFIG), defer_connect=True)
        assert await room.after(TIMEOUT - 10) == []
        assert await room.after(20) == [ALERT]
    finally:
        unregister_driver(WIDGET)


async def test_a_day_of_silence_is_still_one_alert(room):
    """The device was forgotten after a day, and the next reconnect attempt
    then read as it reporting again."""
    await room.after(TIMEOUT + 10)
    await room.after(90_000)
    room.dm.state.set("device.widget.reconnect_attempt", 900, source="device_manager")

    assert await room.after(30) == [ALERT]


async def test_a_deleted_device_is_not_one_that_went_quiet(room):
    await room.dm.remove_device("widget")

    assert await room.after(TIMEOUT + 600) == []


async def test_deleting_a_quiet_device_clears_its_alert(room):
    await room.after(TIMEOUT + 10)
    await room.dm.remove_device("widget")

    assert [kind for kind, _ in room.sent] == [ALERT, ALERT_RESOLVED]
    raised, cleared = (payload for _, payload in room.sent)
    assert cleared["alert_id"] == raised["alert_id"]
    assert cleared["reason"] == RESOLVED_READING_REMOVED


async def test_a_device_turned_off_in_the_project_is_not_watched(room):
    await room.dm.update_device("widget", {**CONFIG, "enabled": False})
    assert room.dm.state.get("device.widget.presence") == "disabled"

    assert ALERT not in await room.after(TIMEOUT + 600)
