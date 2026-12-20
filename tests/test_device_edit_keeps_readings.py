"""What an edit to a device does to the triggers watching it, on a real engine.

Editing a device so it is rebuilt (its poll interval, a login, a protocol
setting) gives it a new driver instance and a new connection. When the edit
keeps its driver and its address, the new instance is the same device on the
same unit, so it keeps what the device last reported: a reading that comes
back the same changes nothing, and no State Change trigger on it runs. An
edit that moves the address (or changes the driver) may now reach another
unit, so its readings start again from nothing, as a new device's do.

An edit or a driver update is one change to the device's connection: a
trigger on ``connected`` is judged once, on the connection before the rebuild
and the outcome of its first connect (core/connection_hold.py). A device that
comes back fires nothing; one left offline fires "went offline" once.

The edit goes through ``Engine.apply_project_edit``, the door the
Programmer's device save takes, with the invented Acme Display and its
simulator on a real socket.
"""

from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import pytest

from openavc.core.device_config import reaches_same_unit
from openavc.core.device_manager import DeviceManager
from openavc.core.engine import Engine
from openavc.core.event_bus import EventBus
from openavc.core.project_migration import CURRENT_VERSION
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver
from tests.simulators.acme_display_simulator import AcmeDisplaySimulator

DEVICE = "proj1"
POWER = f"device.{DEVICE}.power"


def _trigger(trigger_id: str, key: str, operator: str, value: Any = None) -> dict[str, Any]:
    return {
        "id": trigger_id,
        "type": "state_change",
        "state_key": key,
        "state_operator": operator,
        "state_value": value,
    }


def _project(port: int) -> dict[str, Any]:
    connected = f"device.{DEVICE}.connected"
    return {
        "openavc_version": CURRENT_VERSION,
        "project": {"id": "edit_keeps_readings", "name": "Edit Keeps Readings"},
        "devices": [{
            "id": DEVICE,
            "driver": "acme_display",
            "name": "Display",
            "config": {"host": "127.0.0.1", "port": port, "poll_interval": 0.3},
        }],
        "macros": [{
            "id": "watch",
            "name": "Watch",
            "steps": [],
            "triggers": [
                _trigger("came_online", connected, "eq", True),
                _trigger("went_offline", connected, "eq", False),
                _trigger("power_off", POWER, "eq", "off"),
                _trigger("power_changed", POWER, "any"),
                _trigger("presence_changed", f"device.{DEVICE}.presence", "any"),
            ],
        }],
    }


async def _until(condition, what: str, timeout: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not condition():
        if loop.time() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        await asyncio.sleep(0.01)


async def _simulator() -> AcmeDisplaySimulator:
    sim = AcmeDisplaySimulator(port=0, warmup_time=0.2, cooldown_time=0.1)
    await sim.start()
    return sim


@pytest.fixture
async def sim():
    s = await _simulator()
    yield s
    await s.stop()


@pytest.fixture
async def engine(sim, tmp_path):
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(_project(sim.port)), encoding="utf-8")
    eng = Engine(str(path))
    await eng.start()
    try:
        await _until(lambda: eng.state.get(POWER) == "off", "the display's first reading")
        yield eng
    finally:
        await eng.stop()


class _Watch:
    """Every trigger fire, and every change the store makes to the reading."""

    def __init__(self, engine: Engine) -> None:
        self.fired: list[str] = []
        self.power_changes: list[tuple[Any, Any]] = []
        engine.events.on("trigger.fired", self._fired)
        engine.state.subscribe(POWER, self._changed)

    async def _fired(self, _event: str, payload: dict[str, Any]) -> None:
        self.fired.append(payload["trigger_id"])

    def _changed(self, _key, old, new, _source) -> None:
        self.power_changes.append((old, new))


async def _rebuilt(engine: Engine, old_driver: Any, watch: _Watch, expected: list[str]) -> None:
    """Once the device's new instance has polled the display (its seed is one
    write of the reading, its first poll the next) and every trigger expected
    to run has, with a moment more for one that should not."""
    await _until(lambda: engine.devices.get_driver(DEVICE) not in (None, old_driver), "the new instance")
    new_driver = engine.devices.get_driver(DEVICE)
    await _until(lambda: new_driver.writes_made("power") >= 2, "the new instance's first poll")
    await _until(lambda: set(expected) <= set(watch.fired), f"the triggers {expected}")
    await asyncio.sleep(0.2)
    await engine.state.flush_pending_events()


def _set_poll(seconds: float):
    def mutate(project) -> None:
        device = next(d for d in project.devices if d.id == DEVICE)
        device.config["poll_interval"] = seconds
    return mutate


async def test_an_edit_that_keeps_the_driver_and_address_fires_no_trigger(engine):
    old_driver = engine.devices.get_driver(DEVICE)
    watch = _Watch(engine)

    await engine.apply_project_edit(_set_poll(0.5))
    await _rebuilt(engine, old_driver, watch, [])

    # Connected before, connected after: nothing changed for a trigger, and
    # nothing the display reports changed.
    assert watch.fired == []
    assert watch.power_changes == []
    assert engine.state.get(POWER) == "off"
    assert engine.state.get(f"device.{DEVICE}.connected") is True


async def test_the_same_edit_outside_a_save_fires_nothing_either(engine):
    """Called on the device manager, where no save pauses the triggers: the
    old instance's disconnect and the key written again are steps of the
    rebuild, not its outcome."""
    old_driver = engine.devices.get_driver(DEVICE)
    config = copy.deepcopy(engine.devices.get_device_config(DEVICE))
    config["config"]["poll_interval"] = 0.5
    watch = _Watch(engine)

    await engine.devices.update_device(DEVICE, config)
    await _rebuilt(engine, old_driver, watch, [])

    assert watch.fired == []
    assert watch.power_changes == []


async def test_a_driver_update_that_brings_the_device_back_fires_nothing(engine):
    old_driver = engine.devices.get_driver(DEVICE)
    watch = _Watch(engine)

    await engine.devices.reload_driver("acme_display")
    await _rebuilt(engine, old_driver, watch, [])

    assert watch.fired == []


async def _settled_offline(engine: Engine, watch: _Watch) -> None:
    """Once "went offline" has run, with a moment more for a second one."""
    await _until(lambda: "went_offline" in watch.fired, "went offline", timeout=10.0)
    await asyncio.sleep(0.5)
    await engine.state.flush_pending_events()


async def test_a_saved_edit_that_leaves_the_device_offline_fires_went_offline_once(engine):
    watch = _Watch(engine)

    def nowhere(project) -> None:
        device = next(d for d in project.devices if d.id == DEVICE)
        device.config["port"] = _unused_port()

    await engine.apply_project_edit(nowhere)
    await _settled_offline(engine, watch)

    # The presence word too, once: online to offline.
    assert sorted(watch.fired) == ["presence_changed", "went_offline"]
    assert engine.state.get(f"device.{DEVICE}.presence") == "offline"


async def test_a_saved_edit_that_turns_the_device_off_fires_nothing(engine):
    """Switched off on purpose, which is not the device going offline."""
    watch = _Watch(engine)

    def turn_off(project) -> None:
        next(d for d in project.devices if d.id == DEVICE).enabled = False

    await engine.apply_project_edit(turn_off)
    await _until(lambda: engine.state.get(f"device.{DEVICE}.presence") == "disabled", "disabled")
    await asyncio.sleep(0.5)
    await engine.state.flush_pending_events()

    assert watch.fired == []
    assert not engine.triggers.connection_hold.is_held(DEVICE)


async def test_a_driver_update_its_driver_cannot_set_up_fires_went_offline_once(engine, monkeypatch):
    from openavc.drivers.registry import get_driver_class

    def cannot(self, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the display's driver could not start")

    monkeypatch.setattr(get_driver_class("acme_display"), "__init__", cannot)
    watch = _Watch(engine)

    await engine.devices.reload_driver("acme_display")
    await _settled_offline(engine, watch)

    # Its readings go with the instance its driver could not build.
    assert sorted(f for f in watch.fired if f != "power_changed") == ["presence_changed", "went_offline"]
    assert engine.state.get(f"device.{DEVICE}.offline_reason") == "driver_failed"


async def test_a_real_drop_still_fires_and_a_driver_update_while_offline_adds_nothing(engine, sim):
    watch = _Watch(engine)
    await sim.stop()
    await _settled_offline(engine, watch)
    dropped = sorted(watch.fired)
    assert dropped == ["presence_changed", "went_offline"]

    await engine.devices.reload_driver("acme_display")
    await asyncio.sleep(1.0)
    await engine.state.flush_pending_events()

    assert sorted(watch.fired) == dropped


def _unused_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def test_an_edit_that_moves_the_address_starts_the_readings_again(engine):
    """Another address may be another unit: what the old one reported is not
    carried to it, and its first reading is a real change."""
    other = await _simulator()
    try:
        old_driver = engine.devices.get_driver(DEVICE)
        watch = _Watch(engine)

        def move(project) -> None:
            device = next(d for d in project.devices if d.id == DEVICE)
            device.config["port"] = other.port

        await engine.apply_project_edit(move)
        await _rebuilt(engine, old_driver, watch, ["power_changed", "power_off"])

        assert sorted(watch.fired) == ["power_changed", "power_off"]
        assert watch.power_changes[0] == ("off", None)
        assert watch.power_changes[-1] == (None, "off")
    finally:
        await other.stop()


# --- what a replacement keeps, on the device manager ----------------------------

MIXER = "acme_mixer_carry"


class _AcmeMixer(BaseDriver):
    """An invented mixer: zones listed from its settings as the driver is
    built, a wireless remote only once the device says one is there."""

    DRIVER_INFO: dict[str, Any] = {
        "id": MIXER,
        "name": "Acme Mixer",
        "manufacturer": "Acme",
        "category": "audio",
        "transport": "tcp",
        "config_schema": {
            "host": {"type": "string", "label": "Host"},
            "port": {"type": "integer", "label": "Port"},
        },
        "state_variables": {
            "level": {"type": "integer", "label": "Level"},
            "scene": {"type": "string", "label": "Scene"},
        },
        "commands": {},
        "child_entity_types": {
            "zone": {
                "label": "Zone",
                "id_format": {"type": "integer", "min": 1, "max": 8, "pad_width": 2},
                "state_variables": {"gain": {"type": "integer", "label": "Gain"}},
            },
            "remote": {
                "label": "Remote",
                "id_format": {"type": "integer", "min": 1, "max": 4},
                "state_variables": {"battery": {"type": "integer", "label": "Battery"}},
            },
        },
    }

    def __init__(self, device_id, config, state, events):
        super().__init__(device_id, config, state, events)
        self.register_child("zone", 1)

    async def connect(self):
        self._connected = True

    async def disconnect(self):
        self._connected = False

    async def send_command(self, command, params=None):
        return None


class _AcmeMixerWithoutScenes(_AcmeMixer):
    """The same driver after an update that no longer reports a scene."""

    DRIVER_INFO = {
        **_AcmeMixer.DRIVER_INFO,
        "state_variables": {"level": {"type": "integer", "label": "Level"}},
    }


class _AcmeOtherMixer(_AcmeMixer):
    DRIVER_INFO = {**_AcmeMixer.DRIVER_INFO, "id": "acme_other_mixer_carry"}


@pytest.fixture
def mixer_drivers():
    register_driver(_AcmeMixer)
    register_driver(_AcmeOtherMixer)
    yield
    unregister_driver(MIXER)
    unregister_driver("acme_other_mixer_carry")


def _mixer(**changes: Any) -> dict[str, Any]:
    record = {
        "id": "mix", "driver": MIXER, "name": "Mixer", "enabled": True,
        "config": {"host": "192.0.2.10", "port": 7000, "poll_interval": 5},
    }
    record["config"].update(changes.pop("config", {}))
    record.update(changes)
    return record


@pytest.fixture
async def mixer(mixer_drivers):
    """A running mixer that has reported its level, scene, a zone's gain
    and a remote's battery; and every change the store makes under it."""
    manager = DeviceManager(StateStore(), EventBus())
    await manager.add_device(_mixer(), defer_connect=True)
    driver = manager.get_driver("mix")
    driver.set_states({"level": 40, "scene": "talk"})
    driver.set_child_state("zone", 1, "gain", -6)
    driver.register_child("remote", 1)
    driver.set_child_state("remote", 1, "battery", 80)
    changes: list[str] = []
    manager.state.subscribe("device.mix.*", lambda key, *_: changes.append(key))
    try:
        yield manager, changes
    finally:
        await manager.disconnect_all()


async def test_a_replacement_keeps_the_readings_and_those_of_the_children_listed_as_it_is_built(mixer):
    manager, changes = mixer

    await manager.update_device("mix", _mixer(config={"poll_interval": 10}), defer_connect=True)

    state = manager.state
    assert state.get("device.mix.level") == 40
    assert state.get("device.mix.scene") == "talk"
    assert state.get("device.mix.zone.01.gain") == -6
    reading_changes = [k for k in changes if k.rsplit(".", 1)[-1] in ("level", "scene", "gain")]
    assert reading_changes == []
    # A child the driver lists only once the device answers starts again
    # with no reading: nothing would ever take back one kept for it.
    assert not state.has("device.mix.remote.1.battery")


async def test_a_driver_update_keeps_the_readings_and_drops_one_it_no_longer_declares(mixer):
    """The update's own door (``reload_driver``), with a version of the
    driver that no longer reports a scene."""
    manager, changes = mixer
    register_driver(_AcmeMixerWithoutScenes)

    assert await manager.reload_driver(MIXER) == ["mix"]

    assert manager.state.get("device.mix.level") == 40
    assert "device.mix.level" not in changes
    assert not manager.state.has("device.mix.scene")


@pytest.mark.parametrize("edit", [
    {"config": {"host": "192.0.2.11"}},
    {"config": {"port": 7001}},
    {"driver": "acme_other_mixer_carry"},
    {"enabled": False},
], ids=["another host", "another port", "another driver", "disabled"])
async def test_an_edit_that_may_reach_another_unit_or_stops_the_device_keeps_no_reading(mixer, edit):
    manager, _ = mixer

    await manager.update_device("mix", _mixer(**copy.deepcopy(edit)), defer_connect=True)

    assert manager.state.get("device.mix.level") is None
    assert manager.state.get("device.mix.zone.01.gain") is None


def test_the_same_unit_is_the_same_driver_at_the_same_address_and_bridge_port():
    on_bridge = {"bridge": "rack", "bridge_port": "ir_1", "bridge_route": "emitter"}
    screen = {"id": "screen", "driver": MIXER, "name": "Screen", "config": dict(on_bridge)}

    assert reaches_same_unit(screen, {**screen, "name": "Lobby Screen"})
    assert not reaches_same_unit(screen, {**screen, "config": {**on_bridge, "bridge_port": "ir_2"}})


def test_a_gateway_path_names_the_unit_behind_it():
    def at(host: str) -> dict[str, Any]:
        return {"id": "amp", "driver": MIXER, "name": "Amp", "config": {"host": host}}

    assert reaches_same_unit(at("http://gw.local/unit3"), at("http://gw.local/unit3/"))
    assert not reaches_same_unit(at("http://gw.local/unit3"), at("http://gw.local/unit4"))
