"""An IR device is simulated exactly when the bridge it sends through is.

An IR device has no connection of its own: it sends its codes through the live
bridge (``transport: bridge``, an emitter binding). Simulating it means
simulating that bridge, so a selection that names either one names both, and
the bridge's other IR devices with it. The device gets no simulator server of
its own (nothing would ever dial one). A serial device on the bridge's
pass-through port is the other kind: it dials the pass-through itself, so it
keeps a simulator of its own and is chosen on its own.

Pinned through a real ``Engine.start()`` with only the simulator subprocess and
its HTTP answers stubbed, on invented Acme devices: a bridge with an IR port
and a serial pass-through, two IR devices on the IR port, a serial device on
the pass-through, and an unrelated device.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

import openavc.core.simulation as simulation
from openavc.core.engine import Engine
from openavc.core.project_loader import DeviceConfig
from openavc.drivers.base import BaseDriver
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.middleware.startup_splash import RunState

SIM_HOST = "127.0.0.1"
RACK_HOST = "10.0.0.40"
RACK_PORT = 4998
PASSTHROUGH = 4999

# Each device's simulator port, when it gets one.
PORTS = {"rack": 19001, "rack2": 19002, "deck": 19003, "screen": 19004, "later": 19005}


class _Rack(BaseDriver):
    """A bridge with an IR port and a serial pass-through. Its connect opens
    nothing; it remembers where each IR code went out."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_sp_bridge",
        "name": "Acme Rack Bridge",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "tcp",
        "default_config": {"port": RACK_PORT},
        "config_schema": {
            "host": {"type": "string", "label": "Host"},
            "port": {"type": "integer", "label": "Port"},
        },
        "commands": {},
        "state_variables": {},
        "bridge": {"ports": [
            {"id": "ir_1", "kind": "ir", "label": "IR 1"},
            {"id": "serial_1", "kind": "serial", "label": "Serial 1", "passthrough_port": PASSTHROUGH},
        ]},
    }

    emitted: list[tuple[str, str, int, str]] = []

    async def connect(self) -> None:
        self._declare_up()
        await self.events.emit(f"device.connected.{self.device_id}")

    async def disconnect(self) -> None:
        self._connected = False
        self.set_state("connected", False)
        await self.events.emit(f"device.disconnected.{self.device_id}")

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def bridge_emit(self, port_id: str, kind: str, payload: dict[str, Any]) -> Any:
        type(self).emitted.append(
            (self.device_id, self.config.get("host"), self.config.get("port"), port_id)
        )
        return True


class _Remote(BaseDriver):
    """An IR device: no connection of its own, every command an IR code sent
    through its bridge."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_sp_ir",
        "name": "Acme IR Device",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "bridge",
        "default_config": {},
        "config_schema": {},
        "commands": {"power_on": {"label": "Power On", "params": {}}},
        "state_variables": {},
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return await self.emit_via_bridge("ir", {"pronto": "0000 006D 0000 0002 0001 0001 0001 0001", "repeat": 1})


class _Plain(BaseDriver):
    """A device that dials an address of its own (tcp, or serial)."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_sp_plain",
        "name": "Acme Plain",
        "manufacturer": "Acme",
        "category": "display",
        "transport": "tcp",
        "transports": ["tcp", "serial"],
        "default_config": {"port": 5000},
        "config_schema": {
            "host": {"type": "string", "label": "Host"},
            "port": {"type": "integer", "label": "Port"},
        },
        "commands": {},
        "state_variables": {},
    }

    async def connect(self) -> None:
        self._declare_up()

    async def disconnect(self) -> None:
        self._connected = False
        self.set_state("connected", False)

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


_DRIVERS = (_Rack, _Remote, _Plain)


# ── The simulator, stubbed at the process and HTTP edges ────────────────────

class _Pipe:
    async def readline(self):
        return b""


class _Stdin:
    def __init__(self):
        self.data = bytearray()
        self.closed = False

    def write(self, data: bytes) -> None:
        self.data += data

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _Process:
    def __init__(self):
        self.stdin = _Stdin()
        self.stdout = _Pipe()
        self.stderr = _Pipe()
        self.returncode = None

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    async def wait(self):
        return self.returncode

    def launched(self) -> list[str]:
        """The devices the simulator was started with."""
        return [d["device_id"] for d in json.loads(bytes(self.stdin.data))["devices"]]


class _Resp:
    def __init__(self, data, status=200):
        self.status = status
        self._data = data

    async def json(self):
        return self._data

    async def text(self):
        return json.dumps(self._data)


class _Session:
    def __init__(self, rig):
        self._rig = rig

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json=None, timeout=None):
        if url.endswith("/start"):
            device_id = url.rsplit("/", 2)[-2]
            self._rig.started.append(device_id)
            return _Resp({"port": PORTS[device_id]})
        if url.endswith("/stop"):
            self._rig.stopped.append(url.rsplit("/", 2)[-2])
        return _Resp({})

    async def get(self, url, timeout=None):
        launched = self._rig.processes[-1].launched()
        return _Resp({"devices": [
            {"device_id": did, "port": PORTS[did]}
            for did in launched if did not in self._rig.refused
        ]})


class _Rig:
    def __init__(self, tmp_path):
        self.tmp_path = tmp_path
        self.record = tmp_path / "data" / simulation.RECORD_NAME
        self.processes: list[_Process] = []
        self.started: list[str] = []
        self.stopped: list[str] = []
        self.refused: set[str] = set()

    async def spawn(self, *args, **kwargs):
        process = _Process()
        self.processes.append(process)
        return process

    def launched(self) -> list[str]:
        return self.processes[-1].launched()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    rig = _Rig(tmp_path)
    monkeypatch.setattr(simulation, "_record_path", lambda: rig.record)
    monkeypatch.setattr(simulation, "_choose_ui_port", lambda preferred: preferred)
    monkeypatch.setattr(simulation.asyncio, "create_subprocess_exec", rig.spawn)

    async def ready(self, process, ui_port):
        return None

    monkeypatch.setattr(simulation.SimulationManager, "_await_simulator_ready", ready)
    import aiohttp
    monkeypatch.setattr(aiohttp, "ClientSession", lambda: _Session(rig))
    _Rack.emitted = []
    for cls in _DRIVERS:
        register_driver(cls)
    try:
        yield rig
    finally:
        for cls in _DRIVERS:
            unregister_driver(cls.DRIVER_INFO["id"])
        _Rack.emitted = []


def _device(device_id: str, driver: str) -> dict:
    return {"id": device_id, "name": device_id.title(), "driver": driver, "enabled": True, "config": {}}


def _write_project(rig) -> str:
    """The rack and what is wired to it, plus a device on its own address."""
    path = rig.tmp_path / "project.avc"
    path.write_text(json.dumps({
        "openavc_version": "0.8.0",
        "project": {"id": "p", "name": "P"},
        "variables": [], "macros": [], "device_groups": [], "scripts": [], "plugins": {},
        "devices": [
            _device("rack", "acme_sp_bridge"),
            _device("tv", "acme_sp_ir"),
            _device("box", "acme_sp_ir"),
            _device("deck", "acme_sp_plain"),
            _device("screen", "acme_sp_plain"),
        ],
        "connections": {
            "rack": {"host": RACK_HOST, "port": RACK_PORT},
            "tv": {"bridge": "rack", "bridge_port": "ir_1"},
            "box": {"bridge": "rack", "bridge_port": "ir_1"},
            "deck": {"transport": "serial", "bridge": "rack", "bridge_port": "serial_1"},
            "screen": {"host": "10.0.0.50", "port": 5000},
        },
        "ui": {"settings": {}, "pages": []},
        "isc": {"enabled": False, "shared_state": [], "peers": [], "auth_key": ""},
    }), encoding="utf-8")
    return str(path)


async def _boot(rig) -> Engine:
    engine = Engine(_write_project(rig))
    engine.attach_server(run_state=RunState())
    await asyncio.wait_for(engine.start(), timeout=20)
    return engine


async def _press(engine: Engine, device_id: str) -> Any:
    return await engine.devices.send_command(device_id, "power_on", {})


def _simulated(engine: Engine) -> set[str]:
    """Every device the running simulation counts as simulated."""
    return {
        did for did in engine.devices.get_device_configs()
        if engine.simulation.is_redirected(did)
    }


# ── Choosing one chooses both ───────────────────────────────────────────────

async def test_an_ir_device_chosen_alone_brings_its_bridge_and_sends_to_the_simulator(rig):
    """The IR device's codes reach the bridge's simulator, never the real
    bridge; the bridge's other IR device goes with it; neither IR device is
    given a simulator of its own, which nothing would dial."""
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["tv"])
        assert rig.launched() == ["rack"]
        assert _simulated(engine) == {"rack", "tv", "box"}
        assert engine.state.get("device.tv.connected") is True

        await _press(engine, "tv")
        assert _Rack.emitted == [("rack", SIM_HOST, PORTS["rack"], "ir_1")]
        assert json.loads(rig.record.read_text())["device_ids"] == ["tv", "rack", "box"]
    finally:
        await engine.stop()


async def test_a_bridge_chosen_alone_takes_its_ir_devices_with_it(rig):
    """An IR device sending into a simulated bridge is listed as simulated,
    not as live."""
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["rack"])
        assert rig.launched() == ["rack"]
        assert _simulated(engine) == {"rack", "tv", "box"}
        status = engine.simulation.status()
        assert status["simulated_with"] == {"tv": "rack", "box": "rack"}
        assert status["devices"] == {"rack": PORTS["rack"]}
    finally:
        await engine.stop()


async def test_the_status_names_each_ir_device_and_its_bridge_before_a_start(rig):
    """The start dialog reads it to choose them together."""
    engine = await _boot(rig)
    try:
        assert engine.simulation.status()["simulated_with"] == {"tv": "rack", "box": "rack"}
    finally:
        await engine.stop()


async def test_a_serial_device_on_the_pass_through_keeps_a_simulator_of_its_own(rig):
    """It dials the bridge's pass-through itself: chosen on its own, and not
    taken along with the bridge."""
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["deck"])
        assert rig.launched() == ["deck"]
        assert _simulated(engine) == {"deck"}
        deck = engine.devices.get_driver("deck")
        assert (deck.config["host"], deck.config["port"]) == (SIM_HOST, PORTS["deck"])
        await engine.simulation.stop()

        await engine.simulation.start(["rack"])
        assert "deck" not in _simulated(engine)
    finally:
        await engine.stop()


async def test_everything_chosen_gives_no_ir_device_a_simulator_of_its_own(rig):
    engine = await _boot(rig)
    try:
        await engine.simulation.start()
        assert sorted(rig.launched()) == ["deck", "rack", "screen"]
        assert _simulated(engine) == {"rack", "tv", "box", "deck", "screen"}
    finally:
        await engine.stop()


# ── What the run leaves, and what it refuses ────────────────────────────────

async def test_stop_leaves_an_ir_devices_settings_as_they_were(rig):
    """It was never pointed anywhere, so nothing is written back into it."""
    engine = await _boot(rig)
    try:
        before = dict(engine.devices.get_driver("tv").config)
        await engine.simulation.start(["tv"])
        await engine.simulation.stop()
        assert engine.devices.get_driver("tv").config == before
        assert not _simulated(engine)

        await _press(engine, "tv")
        assert _Rack.emitted == [("rack", RACK_HOST, RACK_PORT, "ir_1")]
    finally:
        await engine.stop()


async def test_an_ir_device_whose_bridge_has_no_simulator_sends_nothing_anywhere(rig):
    """The bridge is refused a simulator, so it is kept off its equipment; the
    IR device waits on it, and a code it is asked to send goes nowhere."""
    rig.refused.add("rack")
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["tv"])
        assert engine.state.get("device.rack.offline_reason") == "no_simulator"
        assert engine.state.get("device.tv.connected") is False
        with pytest.raises(ConnectionError):
            await _press(engine, "tv")
        assert _Rack.emitted == []
    finally:
        await engine.stop()


async def test_an_ir_device_with_no_bridge_chosen_is_given_no_simulator(rig):
    """It has nothing to be simulated with: it keeps its own reason for not
    connecting, never one the simulation gives it."""
    engine = await _boot(rig)
    try:
        await engine.apply_project_edit(lambda p: p.devices.append(
            DeviceConfig(id="loose", name="Loose", driver="acme_sp_ir", config={}),
        ))
        await engine.wait_for_device_bringup()
        reason = engine.state.get("device.loose.offline_reason")
        await engine.simulation.start(["loose", "screen"])
        assert rig.launched() == ["screen"]
        assert engine.state.get("device.loose.offline_reason") == reason != "no_simulator"
    finally:
        await engine.stop()


# ── While it runs ───────────────────────────────────────────────────────────

async def test_an_ir_device_added_to_a_simulated_bridge_is_simulated_with_it(rig):
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["rack"])

        def add_projector(project):
            project.devices.append(DeviceConfig(id="projector", name="Projector", driver="acme_sp_ir", config={}))
            project.connections["projector"] = {"bridge": "rack", "bridge_port": "ir_1"}

        await engine.apply_project_edit(add_projector)
        await engine.wait_for_device_bringup()
        assert "projector" in _simulated(engine)
        assert rig.started == []
        await _press(engine, "projector")
        assert _Rack.emitted == [("rack", SIM_HOST, PORTS["rack"], "ir_1")]
    finally:
        await engine.stop()


async def test_an_ir_device_moved_to_another_bridge_takes_that_bridge_into_the_simulation(rig):
    """What was simulated stays simulated: the device it was chosen with
    keeps simulating, and the bridge it moved to joins, so no code it sends
    reaches equipment."""
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["tv"])

        def move_tv(project):
            project.devices.append(DeviceConfig(id="rack2", name="Rack 2", driver="acme_sp_bridge", config={}))
            project.connections["rack2"] = {"host": "10.0.0.41", "port": RACK_PORT}
            project.connections["tv"] = {"bridge": "rack2", "bridge_port": "ir_1"}

        await engine.apply_project_edit(move_tv)
        await engine.wait_for_device_bringup()
        assert rig.started == ["rack2"]
        assert _simulated(engine) == {"rack", "rack2", "tv", "box"}
        await _press(engine, "tv")
        assert _Rack.emitted == [("rack2", SIM_HOST, PORTS["rack2"], "ir_1")]
    finally:
        await engine.stop()


def _add_later(project):
    project.devices.append(DeviceConfig(id="later", name="Later", driver="acme_sp_plain", config={}))
    project.connections["later"] = {"host": "10.0.0.60", "port": 5000}


async def test_a_chosen_device_not_in_the_project_yet_joins_when_it_comes(rig):
    """The record keeps every id the start was given, with each IR device's
    bridge added, not only the ones the project has now."""
    engine = await _boot(rig)
    try:
        await engine.simulation.start(["later", "tv"])
        assert json.loads(rig.record.read_text())["device_ids"] == ["later", "tv", "rack", "box"]
        await engine.apply_project_edit(_add_later)
        await engine.wait_for_device_bringup()
        assert rig.started == ["later"]
        assert "later" in _simulated(engine)
    finally:
        await engine.stop()


async def test_a_chosen_device_not_in_the_project_yet_joins_after_a_restart(rig):
    engine = await _boot(rig)
    await engine.simulation.start(["later", "tv"])
    await engine.stop()

    engine = await _boot(rig)
    try:
        assert engine.simulation.active
        assert json.loads(rig.record.read_text())["device_ids"] == ["later", "tv", "rack", "box"]
        await engine.apply_project_edit(_add_later)
        await engine.wait_for_device_bringup()
        assert rig.started == ["later"]
        assert "later" in _simulated(engine)
    finally:
        await engine.stop()
