"""A paused device whose driver cannot set it up keeps its pause.

The Driver Builder's Live Test pauses a device that takes one connection at a
time and opens its own session; saving the driver is what its user does next,
and a save with a mistake in it leaves the device with no driver running it.
The pause still belongs to the Live Test, so the save that fixes the driver
sets the device up still paused, under the same holder and the time it began,
rather than dialing it while the Live Test holds the port. While no driver
runs it, the holder can still renew the pause or let it go, and a Reconnect
or a removal ends it as for any paused device.

An invented ``acme_pause_widget`` driver that opens no socket and can be made
to raise as it is built.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

import pytest

from openavc.core import device_pause
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import _DRIVER_REGISTRY

DRIVER = "acme_pause_widget"


class _Widget(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": DRIVER,
        "name": "Acme Pause Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "tcp",
        "default_config": {},
        "commands": {},
        "state_variables": {},
        "config_schema": {},
    }
    broken = False
    connects = 0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if type(self).broken:
            raise ValueError("a mistake in the driver")
        super().__init__(*args, **kwargs)

    async def connect(self) -> None:
        type(self).connects += 1
        self._connected = True
        self.state.set(f"device.{self.device_id}.connected", True, source="driver")

    async def disconnect(self) -> None:
        self._connected = False

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def stop_polling(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _driver():
    _DRIVER_REGISTRY[DRIVER] = _Widget
    _Widget.broken = False
    _Widget.connects = 0
    yield
    _DRIVER_REGISTRY.pop(DRIVER, None)
    _Widget.broken = False


class _StillClock:
    """The pause code's clock, held still and moved by hand.

    A pause's time left is a deadline minus the clock. On a clock that has not
    ticked between two readings (Windows' often has not), adding the time and
    taking it away again can come back a hair over it, so these tests set the
    clock rather than race it. They start at a reading where 900 seconds does
    come back over."""

    def __init__(self) -> None:
        self.now = 7924.042682740895

    def monotonic(self) -> float:
        return self.now

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


@pytest.fixture
def clock(monkeypatch) -> _StillClock:
    still = _StillClock()
    monkeypatch.setattr(device_pause, "time", still)
    return still


@pytest.fixture
async def dm():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    manager = DeviceManager(state, events)
    yield manager
    await manager.disconnect_all()


def _cfg() -> dict[str, Any]:
    return {"id": "w", "driver": DRIVER, "name": "Widget", "config": {"host": "192.0.2.60", "port": 4400}}


async def _paused_then_broken(dm: DeviceManager) -> float:
    """The device paused for Live Test, then its driver saved with a mistake
    in it. Returns when the pause began."""
    await dm.add_device(_cfg())
    await dm.pause_device("w")
    since = dm.pause_held("w").since
    _Widget.broken = True
    await dm.reload_driver(DRIVER)
    assert dm.build_failed("w")
    return since


async def _fixed(dm: DeviceManager) -> None:
    _Widget.broken = False
    await dm.reload_driver(DRIVER)
    assert dm.runs("w")


async def test_the_reload_that_fixes_the_driver_leaves_it_paused_for_the_same_holder(dm):
    since = await _paused_then_broken(dm)
    connects = _Widget.connects

    await _fixed(dm)

    assert dm.is_paused("w")
    assert dm.state.get("device.w.paused_for") == "live_test"
    assert dm.pause_held("w").since == since
    assert _Widget.connects == connects
    assert not dm.state.get("device.w.connected")


async def test_its_backstop_keeps_the_time_it_had_left(dm, clock):
    await _paused_then_broken(dm)
    clock.now += 100

    await _fixed(dm)

    assert dm._pause_remaining("w") == pytest.approx(device_pause.PAUSE_TTL - 100)


async def test_the_holder_can_renew_it_while_no_driver_runs_the_device(dm, clock):
    await _paused_then_broken(dm)
    clock.now += 100

    await dm.pause_device("w", ttl=900)
    await _fixed(dm)

    assert dm.is_paused("w")
    assert dm._pause_remaining("w") == pytest.approx(900)


async def test_the_holder_letting_go_while_no_driver_runs_it_ends_the_pause(dm):
    await _paused_then_broken(dm)

    await dm.resume_device("w")
    await _fixed(dm)
    await dm.bring_up()

    assert not dm.is_paused("w")
    assert dm.state.get("device.w.connected") is True


async def test_a_reconnect_ends_it(dm):
    await _paused_then_broken(dm)
    _Widget.broken = False

    await dm.reconnect_device("w")
    await dm.bring_up()

    assert dm.runs("w")
    assert not dm.is_paused("w")


async def test_a_removal_ends_it(dm):
    await _paused_then_broken(dm)

    await dm.remove_device("w")
    _Widget.broken = False
    await dm.add_device(_cfg())
    await dm.reload_driver(DRIVER)
    await dm.bring_up()

    assert not dm.is_paused("w")
    assert dm.state.get("device.w.connected") is True


def _live_test_doors(dm, monkeypatch):
    """The routes Live Test renews and releases its pause through, on an
    engine whose project has the device."""
    from types import SimpleNamespace

    from openavc.api.routes import devices as device_routes
    from openavc.core.project_loader import DeviceConfig

    project = SimpleNamespace(devices=[DeviceConfig(id="w", driver=DRIVER, name="Widget")])
    monkeypatch.setattr(device_routes, "_get_engine", lambda: SimpleNamespace(project=project, devices=dm))
    return device_routes


async def test_live_test_s_renewal_reaches_it_through_its_route(dm, monkeypatch):
    doors = _live_test_doors(dm, monkeypatch)
    await _paused_then_broken(dm)
    # Its backstop already past, so only the renewal can keep it paused.
    dm._kept_pauses["w"] = replace(dm._kept_pauses["w"], deadline=0.0)

    assert await doors.pause_device("w") == {"status": "paused", "device_id": "w"}
    await _fixed(dm)

    assert dm.is_paused("w")
    assert dm._pause_remaining("w") > 500


async def test_leaving_the_test_tab_releases_it_through_its_route(dm, monkeypatch):
    doors = _live_test_doors(dm, monkeypatch)
    await _paused_then_broken(dm)

    assert await doors.resume_device("w") == {"status": "resuming", "device_id": "w"}
    await _fixed(dm)
    await dm.bring_up()

    assert not dm.is_paused("w")
    assert dm.state.get("device.w.connected") is True
