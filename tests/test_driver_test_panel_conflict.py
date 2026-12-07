"""Tests for the driver test panel's production-conflict protection (A81).

When the test panel is about to open a competing TCP session against a
host:port that a production device already owns, the platform exposes:

- ``GET /driver-test-conflicts`` — pre-flight check that lists matching
  production devices so the UI can warn the user.
- ``POST /devices/{id}/pause`` and ``/resume`` — cleanly disconnect the
  production driver before the test, then reconnect it after.

These tests cover the DeviceManager methods and the route helpers using
the same in-memory MockDriver pattern used elsewhere.
"""

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest

from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver


class MockTCPDriver(BaseDriver):
    DRIVER_INFO = {
        "id": "mock_a81_tcp",
        "name": "Mock TCP",
        "manufacturer": "Test",
        "category": "utility",
        "transport": "tcp",
        "default_config": {"host": "127.0.0.1", "port": 9999},
        "commands": {},
        "state_variables": {},
        "config_schema": {},
    }

    def __init__(self, device_id, config, state, events):
        super().__init__(device_id, config, state, events)
        self.connect_calls = 0
        self.disconnect_calls = 0
        self.fail_next_connect = False

    async def connect(self):
        self.connect_calls += 1
        if self.fail_next_connect:
            self.fail_next_connect = False
            raise ConnectionError("simulated connect failure")
        self._connected = True
        self.state.set(f"device.{self.device_id}.connected", True, source="driver")

    async def disconnect(self):
        self.disconnect_calls += 1
        self._connected = False
        self.state.set(f"device.{self.device_id}.connected", False, source="driver")

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def stop_polling(self):
        return None


_DRIVER_REGISTRY["mock_a81_tcp"] = MockTCPDriver


@pytest.fixture
def core():
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return state, events


@pytest.fixture
def dm(core):
    state, events = core
    return DeviceManager(state, events)


# ---------------------------------------------------------------------------
# pause_device / resume_device
# ---------------------------------------------------------------------------


async def test_pause_device_disconnects_and_sets_paused_flag(dm, core):
    state, _ = core
    driver = MockTCPDriver("dev1", {}, state, events=core[1])
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1")

    assert driver.disconnect_calls == 1
    assert state.get("device.dev1.paused") is True
    assert state.get("device.dev1.connected") is False
    assert "dev1" in dm._intentional_disconnect

    # Tidy the default-TTL backstop so the test loop closes cleanly.
    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_pause_device_suppresses_auto_reconnect(dm, core):
    """Pausing must add the device to _intentional_disconnect BEFORE the
    disconnect, so the disconnected event handler doesn't kick off a
    reconnect_loop the user didn't ask for."""
    _, events = core
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1")
    # Emitting the disconnect event after pause must NOT trigger a reconnect
    # task.
    await events.emit("device.disconnected.dev1", {})
    # Give any spurious reconnect task a chance to start.
    await asyncio.sleep(0)
    assert "dev1" not in dm._reconnect_tasks

    # Tidy the default-TTL backstop so the test loop closes cleanly.
    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_resume_device_reconnects_and_clears_paused_flag(dm, core):
    state, _ = core
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = False
    dm._devices["dev1"] = driver
    dm._intentional_disconnect.add("dev1")
    state.set("device.dev1.paused", True, source="device_manager")

    await dm.resume_device("dev1")

    assert driver.connect_calls == 1
    assert state.get("device.dev1.paused") is False
    assert state.get("device.dev1.connected") is True
    assert "dev1" not in dm._intentional_disconnect


async def test_resume_device_falls_back_to_reconnect_loop_on_failure(dm, core):
    """If the immediate reconnect fails, the normal exponential-backoff
    reconnect loop should take over rather than leaving the device stranded."""
    state, _ = core
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = False
    driver.fail_next_connect = True
    dm._devices["dev1"] = driver

    # Patch _start_reconnect (sync method, schedules a task) so we can
    # detect it was called without actually spinning up a long-running task.
    dm._start_reconnect = MagicMock()

    await dm.resume_device("dev1")

    assert driver.connect_calls == 1
    assert state.get("device.dev1.connected") is False
    dm._start_reconnect.assert_called_once_with("dev1")


async def test_pause_unknown_device_raises(dm):
    with pytest.raises(ValueError, match="not found"):
        await dm.pause_device("nope")


async def test_resume_unknown_device_raises(dm):
    with pytest.raises(ValueError, match="not found"):
        await dm.resume_device("nope")


# ---------------------------------------------------------------------------
# Pause TTL backstop — a pause whose owner never resumes must not strand a
# production device offline forever (tab closed/crashed, request lost).
# ---------------------------------------------------------------------------


async def test_pause_ttl_auto_resumes(dm, core):
    state, _ = core
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1", ttl=0.05)
    assert state.get("device.dev1.paused") is True

    await asyncio.sleep(0.2)

    # The TTL fired: device resumed, flag cleared, backstop task gone.
    assert state.get("device.dev1.paused") is False
    assert state.get("device.dev1.connected") is True
    assert driver.connect_calls == 1
    assert "dev1" not in dm._pause_expiry_tasks
    assert "dev1" not in dm._intentional_disconnect


async def test_pause_schedules_default_ttl_and_resume_cancels_it(dm, core):
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1")
    task = dm._pause_expiry_tasks.get("dev1")
    assert task is not None and not task.done()

    await dm.resume_device("dev1")
    await asyncio.sleep(0)
    assert "dev1" not in dm._pause_expiry_tasks
    assert task.cancelled()


async def test_re_pause_rearms_ttl(dm, core):
    """The test panel keeps a pause alive by re-pausing; each re-pause must
    replace the running backstop, not stack a second one."""
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1", ttl=30)
    first = dm._pause_expiry_tasks["dev1"]
    await dm.pause_device("dev1", ttl=30)
    second = dm._pause_expiry_tasks["dev1"]
    await asyncio.sleep(0)

    assert second is not first
    assert first.cancelled()
    assert not second.done()
    assert len(dm._pause_expiry_tasks) == 1
    second.cancel()
    await asyncio.sleep(0)  # let the cancellation land before the loop closes


async def test_reconnect_device_clears_pause(dm, core):
    """A manual reconnect overrides a test-panel pause — the paused flag and
    the TTL backstop must both be cleared, or the flag goes stale and the
    backstop later fires a redundant resume."""
    state, _ = core
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1", ttl=30)
    await dm.reconnect_device("dev1")

    assert state.get("device.dev1.paused") is False
    assert state.get("device.dev1.connected") is True
    assert "dev1" not in dm._pause_expiry_tasks
    await asyncio.sleep(0)  # let the cancellation land before the loop closes


async def test_remove_device_clears_pause_bookkeeping(dm, core):
    """Removing a paused device must cancel the TTL backstop (no resume for a
    device that no longer exists) and drop the intentional-disconnect entry
    (a stale one would suppress auto-reconnect for a re-added same-id
    device)."""
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1", ttl=0.05)
    await dm.remove_device("dev1")

    assert "dev1" not in dm._pause_expiry_tasks
    assert "dev1" not in dm._intentional_disconnect
    # Past the TTL: nothing fires (no resume attempt on the removed device).
    connect_calls_before = driver.connect_calls
    await asyncio.sleep(0.2)
    assert driver.connect_calls == connect_calls_before


async def test_disconnect_all_cancels_pause_ttl(dm, core):
    driver = MockTCPDriver("dev1", {}, *core)
    driver._connected = True
    dm._devices["dev1"] = driver

    await dm.pause_device("dev1", ttl=30)
    task = dm._pause_expiry_tasks["dev1"]
    await dm.disconnect_all()
    await asyncio.sleep(0)

    assert "dev1" not in dm._pause_expiry_tasks
    assert task.cancelled()


# ---------------------------------------------------------------------------
# A pause survives driver-instance replacement
#
# The pause exists so the test panel can hold the only session a single-session
# device allows. Both paths that swap the driver instance under a live device id
# — a project save that touches the device's row, and the driver hot-reload the
# panel's own Save fires — used to drop the pause and reconnect the production
# device into the middle of the test.
# ---------------------------------------------------------------------------


DEVICE_CFG = {
    "id": "dev1",
    "driver": "mock_a81_tcp",
    "name": "Dev 1",
    "config": {"port": 9999},
}


async def _add_and_pause(dm, config=None, ttl=30):
    """Add a device through the real path and pause it, as the panel does."""
    await dm.add_device(dict(config or DEVICE_CFG))
    await dm.pause_device("dev1", ttl=ttl)
    return dm._devices["dev1"]


async def test_project_save_does_not_release_a_pause(dm, core):
    """A devices-section save re-adds the driver instance. The pause is owned by
    the test panel, which still holds the competing session — the save must not
    silently reconnect the production device underneath it."""
    state, _ = core
    paused_driver = await _add_and_pause(dm)
    assert paused_driver.connect_calls == 1  # the add, before the pause

    await dm.update_device("dev1", {**DEVICE_CFG, "name": "Renamed"})

    new_driver = dm._devices["dev1"]
    assert new_driver is not paused_driver  # the instance really was replaced
    assert new_driver.connect_calls == 0
    assert state.get("device.dev1.paused") is True
    assert state.get("device.dev1.connected") is False
    assert "dev1" in dm._intentional_disconnect
    assert "dev1" in dm._pause_expiry_tasks

    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_driver_reload_does_not_release_a_pause(dm, core):
    """Saving the driver from the Driver Builder hot-reloads every device using
    it — which is the panel's own workflow, so this is the likelier collision of
    the two."""
    state, _ = core
    paused_driver = await _add_and_pause(dm)

    await dm.reload_driver("mock_a81_tcp")

    new_driver = dm._devices["dev1"]
    assert new_driver is not paused_driver
    assert new_driver.connect_calls == 0
    assert state.get("device.dev1.paused") is True
    assert state.get("device.dev1.connected") is False
    assert "dev1" in dm._intentional_disconnect
    assert "dev1" in dm._pause_expiry_tasks

    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_carried_pause_keeps_the_remaining_ttl(dm, core):
    """The TTL is the backstop for an abandoned pause. A save must carry what is
    left of it, not hand an abandoned pause a fresh full term."""
    await _add_and_pause(dm, ttl=30)
    await asyncio.sleep(0.05)

    await dm.update_device("dev1", {**DEVICE_CFG, "name": "Renamed"})

    remaining = dm._pause_remaining("dev1")
    assert remaining is not None
    assert 0 < remaining < 30

    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_carried_pause_still_expires(dm, core):
    """Carrying the pause must carry a live backstop, not a dead marker: an
    abandoned pause that survived a save must still auto-resume."""
    state, _ = core
    await _add_and_pause(dm, ttl=0.05)

    await dm.update_device("dev1", {**DEVICE_CFG, "name": "Renamed"})
    await asyncio.sleep(0.25)

    assert state.get("device.dev1.paused") is False
    assert state.get("device.dev1.connected") is True
    assert dm._devices["dev1"].connect_calls == 1
    assert "dev1" not in dm._intentional_disconnect


async def test_a_device_that_is_not_paused_still_reconnects_on_save(dm, core):
    """Guard the guard: the carry must be conditional on an actual pause, or a
    save would stop reconnecting every device it touches."""
    state, _ = core
    await dm.add_device(dict(DEVICE_CFG))

    await dm.update_device("dev1", {**DEVICE_CFG, "name": "Renamed"})

    assert dm._devices["dev1"].connect_calls == 1
    assert state.get("device.dev1.connected") is True
    assert "dev1" not in dm._intentional_disconnect
    assert "dev1" not in dm._pause_expiry_tasks


async def test_disabling_a_paused_device_drops_the_pause(dm, core):
    """A disabled device has no driver instance to resume into, so the pause has
    nothing left to protect — carrying it would leave a device that reads paused
    forever and a backstop firing at a device that isn't there."""
    state, _ = core
    await _add_and_pause(dm)

    await dm.update_device("dev1", {**DEVICE_CFG, "enabled": False})

    # Falsy, not literally False: remove_device deletes the namespace, and an
    # absent key is how every never-paused device reads.
    assert not state.get("device.dev1.paused")
    assert state.get("device.dev1.enabled") is False
    assert "dev1" not in dm._intentional_disconnect
    assert "dev1" not in dm._pause_expiry_tasks


# ---------------------------------------------------------------------------
# Who holds the pause
#
# Live Test and a device audit both pause a project device, and the device page
# names the one holding it (device.<id>.paused_for).
# ---------------------------------------------------------------------------


async def test_a_pause_names_who_holds_it(dm, core):
    state, _ = core
    await dm.add_device(dict(DEVICE_CFG))

    await dm.pause_device("dev1", ttl=30)
    assert state.get("device.dev1.paused_for") == "live_test"
    await dm.resume_device("dev1")

    await dm.pause_device("dev1", ttl=30, purpose="audit")
    assert state.get("device.dev1.paused_for") == "audit"

    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_a_second_pause_keeps_the_first_holders_name(dm, core):
    """Live Test re-pauses on a timer and an audit re-arms its own: the name
    stays with whoever paused it first, which is the one whose resume ends it."""
    state, _ = core
    await dm.add_device(dict(DEVICE_CFG))

    await dm.pause_device("dev1", ttl=30, purpose="audit")
    await dm.pause_device("dev1", ttl=30)
    assert state.get("device.dev1.paused_for") == "audit"

    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


async def test_resume_and_reconnect_clear_who_held_it(dm, core):
    state, _ = core
    await dm.add_device(dict(DEVICE_CFG))

    await dm.pause_device("dev1", ttl=30, purpose="audit")
    await dm.resume_device("dev1")
    assert state.get("device.dev1.paused_for") is None

    await dm.pause_device("dev1", ttl=30, purpose="audit")
    await dm.reconnect_device("dev1")
    assert state.get("device.dev1.paused_for") is None
    await asyncio.sleep(0)


async def test_an_expired_pause_clears_who_held_it(dm, core):
    state, _ = core
    await dm.add_device(dict(DEVICE_CFG))

    await dm.pause_device("dev1", ttl=0.05, purpose="audit")
    await asyncio.sleep(0.25)

    assert state.get("device.dev1.paused") is False
    assert state.get("device.dev1.paused_for") is None


async def test_a_carried_pause_keeps_who_holds_it(dm, core):
    state, _ = core
    await dm.add_device(dict(DEVICE_CFG))
    await dm.pause_device("dev1", ttl=30, purpose="audit")

    await dm.update_device("dev1", {**DEVICE_CFG, "name": "Renamed"})
    assert state.get("device.dev1.paused_for") == "audit"

    await dm.reload_driver("mock_a81_tcp")
    assert state.get("device.dev1.paused_for") == "audit"

    dm._cancel_pause_expiry("dev1")
    await asyncio.sleep(0)


# ---------------------------------------------------------------------------
# /driver-test-conflicts endpoint
# ---------------------------------------------------------------------------


class MockSerialDriver(MockTCPDriver):
    DRIVER_INFO = {
        **MockTCPDriver.DRIVER_INFO,
        "id": "mock_a81_serial",
        "transport": "serial",
        "default_config": {"port": "COM9", "baudrate": 9600},
    }


class MockBridgeDriver(MockTCPDriver):
    DRIVER_INFO = {
        **MockTCPDriver.DRIVER_INFO,
        "id": "mock_a81_bridge",
        "default_config": {"host": "10.0.0.60", "port": 4998},
        "bridge": {"ports": [{"id": "serial1", "kind": "serial", "passthrough_port": 4999}]},
    }


_DRIVER_REGISTRY["mock_a81_serial"] = MockSerialDriver
_DRIVER_REGISTRY["mock_a81_bridge"] = MockBridgeDriver


@pytest.fixture
def conflict_engine():
    """A minimal engine stub with a real project model: two TCP devices, one
    disabled, for conflict checks."""
    from types import SimpleNamespace

    from openavc.core.project_loader import DeviceConfig

    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)

    devices = [
        DeviceConfig(
            id="proj_main",
            driver="mock_a81_tcp",
            name="Main Projector",
            config={"host": "10.0.0.50", "port": 4352},
        ),
        DeviceConfig(
            id="proj_disabled",
            driver="mock_a81_tcp",
            name="Spare (Disabled)",
            config={"host": "10.0.0.50", "port": 4352},
            enabled=False,
        ),
        DeviceConfig(
            id="display1",
            driver="mock_a81_tcp",
            name="Hallway Display",
            config={"host": "10.0.0.99", "port": 23},
        ),
    ]
    project = SimpleNamespace(
        devices=devices,
        connections={},
    )
    return SimpleNamespace(project=project, state=state, devices=None)


async def test_check_conflict_returns_matching_device(monkeypatch, conflict_engine):
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.state.set("device.proj_main.connected", True, source="test")

    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="4352", transport="tcp"
    )
    assert len(result["conflicts"]) == 1
    c = result["conflicts"][0]
    assert c["device_id"] == "proj_main"
    assert c["device_name"] == "Main Projector"
    assert c["connected"] is True
    assert c["paused"] is False


async def test_check_conflict_skips_disabled_devices(monkeypatch, conflict_engine):
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="4352", transport="tcp"
    )
    # The disabled spare must not appear.
    ids = [c["device_id"] for c in result["conflicts"]]
    assert "proj_disabled" not in ids


async def test_check_conflict_no_match(monkeypatch, conflict_engine):
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="9999", transport="tcp"
    )
    assert result["conflicts"] == []


async def test_check_conflict_sessionless_transports_return_empty(monkeypatch, conflict_engine):
    """HTTP, UDP and OSC hold no session to poach, so they return [] and the
    UI raises no false alarm."""
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    for transport in ("http", "udp", "osc"):
        result = await driver_test_routes.check_connection_conflict(
            host="10.0.0.50", port="4352", transport=transport
        )
        assert result["conflicts"] == [], f"transport={transport}"


async def test_check_conflict_finds_a_device_on_its_drivers_default_port(
    monkeypatch, conflict_engine,
):
    """A device that saved only its host connects on the driver's default
    port, and that is where the conflict is."""
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.project.devices.append(
        DeviceConfig(id="bare", driver="mock_a81_tcp", name="Bare", config={"host": "10.0.0.70"})
    )
    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.70", port="9999", transport="tcp"
    )
    assert [c["device_id"] for c in result["conflicts"]] == ["bare"]


async def test_check_conflict_honors_a_transport_override(monkeypatch, conflict_engine):
    """A TCP driver whose connection is switched to serial no longer holds a
    TCP session, and it does hold the serial port."""
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.project.connections["proj_main"] = {"transport": "serial", "port": "COM4"}
    tcp = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="4352", transport="tcp"
    )
    assert tcp["conflicts"] == []
    serial = await driver_test_routes.check_connection_conflict(
        port="COM4", transport="serial"
    )
    assert [c["device_id"] for c in serial["conflicts"]] == ["proj_main"]


async def test_check_conflict_finds_a_serial_device_on_its_port(monkeypatch, conflict_engine):
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.project.devices.append(
        DeviceConfig(id="relay", driver="mock_a81_serial", name="Relay", config={})
    )
    hit = await driver_test_routes.check_connection_conflict(port="COM9", transport="serial")
    assert [c["device_id"] for c in hit["conflicts"]] == ["relay"]
    miss = await driver_test_routes.check_connection_conflict(port="COM8", transport="serial")
    assert miss["conflicts"] == []


async def test_check_conflict_finds_a_device_behind_a_bridge(monkeypatch, conflict_engine):
    """A serial device bound to a bridge's pass-through port connects to the
    bridge's host on the pass-through port, so a test of that host and port
    meets it there."""
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.project.devices.extend([
        DeviceConfig(id="gc", driver="mock_a81_bridge", name="Bridge", config={}),
        DeviceConfig(
            id="bridged", driver="mock_a81_serial", name="Bridged Display",
            config={"bridge": "gc", "bridge_port": "serial1"},
        ),
    ])
    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.60", port="4999", transport="tcp"
    )
    assert [c["device_id"] for c in result["conflicts"]] == ["bridged"]


async def test_check_conflict_invalid_port(monkeypatch, conflict_engine):
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="not-a-port", transport="tcp"
    )
    assert result["conflicts"] == []


async def test_check_conflict_honors_connection_overrides(monkeypatch, conflict_engine):
    """connections[device_id] overrides device.config — the conflict check
    must compare against the merged effective host:port."""
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.project.connections["proj_main"] = {
        "host": "10.0.0.77",
        "port": 4352,
    }
    # Match against the override, not the bare config.
    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.77", port="4352", transport="tcp"
    )
    assert len(result["conflicts"]) == 1
    assert result["conflicts"][0]["device_id"] == "proj_main"


async def test_check_conflict_surfaces_paused_state(monkeypatch, conflict_engine):
    from openavc.api.routes import driver_test as driver_test_routes

    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: conflict_engine)
    conflict_engine.state.set("device.proj_main.paused", True, source="test")

    result = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="4352", transport="tcp"
    )
    assert len(result["conflicts"]) == 1
    assert result["conflicts"][0]["paused"] is True


def test_serial_port_names_compare_the_way_the_os_does(monkeypatch):
    from openavc.core import device_config

    monkeypatch.setattr(device_config.sys, "platform", "win32")
    assert device_config.same_serial_port("COM3", " com3 ")
    monkeypatch.setattr(device_config.sys, "platform", "linux")
    assert device_config.same_serial_port("/dev/ttyUSB0", "/dev/ttyUSB0")
    assert not device_config.same_serial_port("/dev/ttyUSB0", "/dev/ttyusb0")


# ---------------------------------------------------------------------------
# A device a running simulation points at the simulator
# ---------------------------------------------------------------------------


async def _simulated_engine(core, device, connections: dict, sim_port: int):
    """An engine as a running simulation leaves it: the device manager running
    ``device`` from its resolved record, and the simulation's redirect on that
    driver, wired the way ``Engine`` wires the two."""
    from types import SimpleNamespace

    from openavc.core.device_config import resolve_device_config
    from openavc.core.simulation import SimulationManager

    state, events = core
    project = SimpleNamespace(devices=[device], connections=connections)
    manager = DeviceManager(state, events)
    engine = SimpleNamespace(project=project, state=state, devices=manager)
    simulation = SimulationManager(engine)
    manager.redirected_to_simulator = simulation.is_redirected
    manager.simulation_redirect = simulation.redirect_of
    await manager.add_device(resolve_device_config(device, project))
    simulation._sim_ports[device.id] = sim_port
    simulation._apply_sim_redirect(manager._devices[device.id], device.id, sim_port)
    return engine


async def test_a_simulated_serial_device_holds_no_serial_port(monkeypatch, core):
    """Connected to the simulator over TCP, a serial device has let its port
    go: a test of a real adapter on that port meets nobody, and a test of the
    simulator's own port meets the device."""
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    device = DeviceConfig(id="acme1", driver="mock_a81_serial", name="Acme Relay", config={})
    engine = await _simulated_engine(core, device, {"acme1": {"port": "/dev/ttyACME0"}}, 19401)
    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: engine)

    serial = await driver_test_routes.check_connection_conflict(
        port="/dev/ttyACME0", transport="serial",
    )
    assert serial["conflicts"] == []
    simulator = await driver_test_routes.check_connection_conflict(
        host="127.0.0.1", port="19401", transport="tcp",
    )
    assert [c["device_id"] for c in simulator["conflicts"]] == ["acme1"]


async def test_a_simulated_tcp_device_holds_no_session_at_its_own_address(monkeypatch, core):
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    device = DeviceConfig(
        id="proj_main", driver="mock_a81_tcp", name="Main Projector",
        config={"host": "10.0.0.50", "port": 4352},
    )
    engine = await _simulated_engine(core, device, {}, 19400)
    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: engine)

    equipment = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="4352", transport="tcp",
    )
    assert equipment["conflicts"] == []
    simulator = await driver_test_routes.check_connection_conflict(
        host="127.0.0.1", port="19400", transport="tcp",
    )
    assert [c["device_id"] for c in simulator["conflicts"]] == ["proj_main"]


async def test_an_edit_not_applied_yet_does_not_hide_the_port_the_driver_holds(
    monkeypatch, core,
):
    """The port a running driver holds is the one a test would fight it for,
    whatever the saved project has moved the device to since."""
    from types import SimpleNamespace

    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.device_config import resolve_device_config
    from openavc.core.project_loader import DeviceConfig

    state, events = core
    device = DeviceConfig(id="relay", driver="mock_a81_serial", name="Relay", config={})
    project = SimpleNamespace(devices=[device], connections={"relay": {"port": "COM4"}})
    manager = DeviceManager(state, events)
    await manager.add_device(resolve_device_config(device, project))
    project.connections["relay"] = {"port": "COM5"}  # saved, not applied yet
    engine = SimpleNamespace(project=project, state=state, devices=manager)
    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: engine)

    held = await driver_test_routes.check_connection_conflict(port="COM4", transport="serial")
    assert [c["device_id"] for c in held["conflicts"]] == ["relay"]


async def _held_engine(core, device, connections: dict):
    """An engine as a running simulation leaves a device it selected and has
    no simulator for: the device manager running it from its resolved record,
    held offline by the run (``simulation_gap``), never redirected."""
    from types import SimpleNamespace

    from openavc.core.device_config import resolve_device_config
    from openavc.core.simulation import SimulationManager

    state, events = core
    project = SimpleNamespace(devices=[device], connections=connections)
    manager = DeviceManager(state, events)
    engine = SimpleNamespace(project=project, state=state, devices=manager)
    simulation = SimulationManager(engine)
    manager.redirected_to_simulator = simulation.is_redirected
    manager.simulation_redirect = simulation.redirect_of
    manager.simulation_gap = simulation.simulation_gap
    await manager.add_device(resolve_device_config(device, project))
    simulation._run.redirected = True
    simulation._sim_payloads[device.id] = {"device_id": device.id}
    assert manager.simulation_gap(device.id) is not None
    return engine


async def test_a_device_the_simulation_holds_offline_holds_no_serial_port(monkeypatch, core):
    """No simulator for its driver, so the run holds it offline: it is not on
    its serial port, and a test of a real adapter there meets nobody."""
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    device = DeviceConfig(id="acme1", driver="mock_a81_serial", name="Acme Relay", config={})
    engine = await _held_engine(core, device, {"acme1": {"port": "/dev/ttyACME0"}})
    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: engine)

    serial = await driver_test_routes.check_connection_conflict(
        port="/dev/ttyACME0", transport="serial",
    )
    assert serial["conflicts"] == []


async def test_a_device_the_simulation_holds_offline_holds_no_session_at_its_address(
    monkeypatch, core,
):
    from openavc.api.routes import driver_test as driver_test_routes
    from openavc.core.project_loader import DeviceConfig

    device = DeviceConfig(
        id="proj_main", driver="mock_a81_tcp", name="Main Projector",
        config={"host": "10.0.0.50", "port": 4352},
    )
    engine = await _held_engine(core, device, {})
    monkeypatch.setattr(driver_test_routes, "_get_engine", lambda: engine)

    equipment = await driver_test_routes.check_connection_conflict(
        host="10.0.0.50", port="4352", transport="tcp",
    )
    assert equipment["conflicts"] == []
