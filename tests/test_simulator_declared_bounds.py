"""A simulated device holds a number to the range its driver declares.

Platform test: invented driver ("acme_widget"), no real device.

The range is the driver's own declaration (``state_variables``' ``min`` and
``max``, a child type's alike), and it holds for every simulator: one the
platform generates from a definition, and one written by hand beside a
driver, which the server hands the declaration when it starts the device.
A command parameter out of range is refused before any simulator sees it, so
what this holds is a value written another way: the Simulator UI, the
simulator's API, and the simulator's own code.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openavc.simulator import api as sim_api
from openavc.simulator.engine import SimulatorManager
from openavc.simulator.tcp_simulator import TCPSimulator

_STATE_VARIABLES = {
    "volume": {"type": "integer", "label": "Volume", "min": 0, "max": 100},
    "gain": {"type": "number", "label": "Gain", "min": -12.5, "max": 6.5},
    "trim": {"type": "integer", "label": "Trim", "min": 2.5, "max": 7.5},
    "name": {"type": "string", "label": "Name"},
}
_CHILD_TYPES = {
    "zone": {
        "label": "Zone",
        "state_variables": {"level": {"type": "number", "label": "Level", "min": -80, "max": 10}},
    },
}

_SIMULATOR = (
    "from openavc.simulator.tcp_simulator import TCPSimulator\n\n"
    "class AcmeWidgetSimulator(TCPSimulator):\n"
    "    SIMULATOR_INFO = {\n"
    "        'driver_id': 'acme_widget',\n"
    "        'name': 'Acme Widget',\n"
    "        'transport': 'tcp',\n"
    "        'initial_state': {'volume': 50, 'gain': 0.0, 'trim': 5, 'name': 'w'},\n"
    "    }\n\n"
    "    def handle_command(self, data):\n"
    "        if data.startswith(b'VOL '):\n"
    "            self.set_state('volume', int(data[4:]))\n"
    "            return b'OK\\r'\n"
    "        return None\n"
)

_DEFINITION = (
    "id: acme_widget\n"
    "name: Acme Widget\n"
    "manufacturer: Acme\n"
    "category: utility\n"
    "transport: tcp\n"
    "default_config:\n"
    "  port: 4001\n"
    "state_variables:\n"
    "  volume:\n"
    "    type: integer\n"
    "    label: Volume\n"
    "    min: 0\n"
    "    max: 100\n"
    "commands:\n"
    "  set_volume:\n"
    "    label: Set Volume\n"
    "    send: \"VOL {level}\\r\"\n"
    "    params:\n"
    "      level:\n"
    "        type: integer\n"
)


@pytest.fixture
def all_ports_bindable(monkeypatch):
    monkeypatch.setattr(SimulatorManager, "_port_is_bindable", lambda self, port: True)


def _manager(tmp_path, *, definition: bool = False) -> SimulatorManager:
    (tmp_path / "acme_widget_sim.py").write_text(_SIMULATOR, encoding="utf-8")
    if definition:
        (tmp_path / "acme_widget.avcdriver").write_text(_DEFINITION, encoding="utf-8")
    manager = SimulatorManager()
    manager.discover([str(tmp_path)])
    return manager


def _started(manager: SimulatorManager, **declared):
    async def start():
        sim = await manager.start_device("acme_widget", "w1", **declared)
        await sim.stop()
        return sim
    return asyncio.run(start())


def test_a_hand_written_simulator_holds_a_write_to_the_declared_range(tmp_path, all_ports_bindable):
    sim = _started(
        _manager(tmp_path), state_variables=_STATE_VARIABLES, child_entity_types=_CHILD_TYPES,
    )

    sim.set_state("volume", 500)
    assert sim.get_state("volume") == 100
    sim.set_state("volume", -3)
    assert sim.get_state("volume") == 0
    sim.set_state("gain", 20.0)
    assert sim.get_state("gain") == 6.5
    # An integer meets a fractional bound rounded inward, as on a generated one.
    sim.set_state("trim", 100)
    assert sim.get_state("trim") == 7
    sim.set_state("trim", 0)
    assert sim.get_state("trim") == 3
    # What declares no range, or is no number, is stored as written.
    sim.set_state("name", "lounge")
    assert sim.get_state("name") == "lounge"
    sim.set_state("volume", True)
    assert sim.get_state("volume") is True


def test_a_child_value_is_held_to_its_type_s_declared_range(tmp_path, all_ports_bindable):
    sim = _started(
        _manager(tmp_path), state_variables=_STATE_VARIABLES, child_entity_types=_CHILD_TYPES,
    )

    sim.set_state("zone.1.level", 50)
    assert sim.get_state("zone.1.level") == 10
    sim.set_state("zone.2.level", -200)
    assert sim.get_state("zone.2.level") == -80


def test_the_simulator_s_own_code_is_held_too(tmp_path, all_ports_bindable):
    sim = _started(_manager(tmp_path), state_variables=_STATE_VARIABLES)

    assert sim.handle_command(b"VOL 500") == b"OK\r"
    assert sim.get_state("volume") == 100


def test_a_write_held_to_the_range_tells_the_simulator_ui_what_it_holds(tmp_path, all_ports_bindable):
    sim = _started(_manager(tmp_path), state_variables=_STATE_VARIABLES)
    told = []
    sim.add_change_listener(lambda kind, data: told.append((kind, data)))

    sim.set_state("volume", 500)
    sim.set_state("volume", 900)  # still 100: nothing changed

    assert [data["value"] for kind, data in told if kind == "state"] == [100]


def test_the_simulator_api_holds_a_write_to_the_declared_range(tmp_path, all_ports_bindable, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(sim_api, "_manager", manager)
    app = FastAPI()
    app.include_router(sim_api.router)
    # One event loop for every request: the device's server is started on
    # it and closed on it (a Windows proactor loop refuses a server closed
    # from a loop that has already gone).
    with TestClient(app) as client:
        started = client.post("/api/devices/w1/start", json={
            "driver_id": "acme_widget",
            "state_variables": _STATE_VARIABLES,
            "child_entity_types": _CHILD_TYPES,
        })
        assert started.status_code == 200, started.text
        try:
            client.post("/api/devices/w1/state", json={"key": "volume", "value": 500})
            assert manager.get_instance("w1").get_state("volume") == 100
        finally:
            client.post("/api/devices/w1/stop")


def test_a_launch_config_hands_the_declaration_over(tmp_path, all_ports_bindable):
    manager = _manager(tmp_path)

    async def launch():
        await manager.start_requested([{
            "driver_id": "acme_widget",
            "device_id": "w1",
            "state_variables": _STATE_VARIABLES,
            "child_entity_types": _CHILD_TYPES,
        }])
        sim = manager.get_instance("w1")
        await sim.stop()
        return sim

    sim = asyncio.run(launch())
    sim.set_state("volume", 500)
    assert sim.get_state("volume") == 100


def test_a_definition_s_hand_written_simulator_is_held_to_its_range(tmp_path, all_ports_bindable):
    """A definition with a hand-written simulator of the same id: the
    hand-written one is served, and holds the definition's range."""
    manager = _manager(tmp_path, definition=True)
    assert manager.list_available()["acme_widget"].source == "python"

    sim = _started(manager, state_variables={"volume": _STATE_VARIABLES["volume"]})
    sim.set_state("volume", 500)
    assert sim.get_state("volume") == 100


def test_with_nothing_declared_a_hand_written_simulator_stores_what_it_is_given(tmp_path, all_ports_bindable):
    sim = _started(_manager(tmp_path))

    sim.set_state("volume", 500)
    assert sim.get_state("volume") == 500


class _Widget(TCPSimulator):
    SIMULATOR_INFO = {"driver_id": "acme_widget", "name": "Acme", "initial_state": {"volume": 50}}

    def handle_command(self, data):
        return None


def test_a_simulator_built_by_hand_holds_what_it_is_declared():
    sim = _Widget("w1")
    sim.declare_driver_state(_STATE_VARIABLES, _CHILD_TYPES)
    sim.set_state("volume", 500)
    assert sim.get_state("volume") == 100
    # A declaration that is not a mapping declares nothing.
    sim.declare_driver_state(["volume"], "zone")
    sim.set_state("volume", 500)
    assert sim.get_state("volume") == 500


def test_the_seed_is_not_held_to_the_range():
    """A seed is the device as its author starts it; the range holds what is
    written after (a generated simulator seeds the same way)."""
    class Seeded(_Widget):
        SIMULATOR_INFO = {"driver_id": "acme_widget", "name": "Acme", "initial_state": {"volume": 127}}

    sim = Seeded("w1")
    sim.declare_driver_state(_STATE_VARIABLES)
    assert sim.get_state("volume") == 127


def test_the_server_hands_each_device_its_driver_s_declaration(monkeypatch):
    from openavc.core.simulation import SimulationManager
    from openavc.drivers import registry

    class AcmeWidgetDriver:
        DRIVER_INFO = {
            "id": "acme_widget",
            "state_variables": _STATE_VARIABLES,
            "child_entity_types": _CHILD_TYPES,
        }

    monkeypatch.setattr(registry, "get_driver_class", lambda driver_id: AcmeWidgetDriver if driver_id == "acme_widget" else None)
    mgr = SimulationManager(engine=object())

    payload = mgr._device_sim_payload("w1", {"driver": "acme_widget", "config": {}})
    # Only what the simulator holds a number to: each usable min and max.
    assert payload["state_variables"] == {
        "volume": {"min": 0, "max": 100},
        "gain": {"min": -12.5, "max": 6.5},
        "trim": {"min": 2.5, "max": 7.5},
    }
    assert payload["child_entity_types"] == {
        "zone": {"state_variables": {"level": {"min": -80, "max": 10}}},
    }

    unknown = mgr._device_sim_payload("w2", {"driver": "acme_missing", "config": {}})
    assert unknown["state_variables"] == {}
    assert unknown["child_entity_types"] == {}


def test_a_declaration_that_is_not_json_still_starts_every_device(monkeypatch):
    """A driver may declare what JSON cannot carry (a set, a date YAML read
    unquoted); the launch config is JSON for every device, so the payload
    carries the bounds alone, and a bound that is no number is no bound."""
    import datetime
    import json

    from openavc.core.simulation import SimulationManager
    from openavc.drivers import registry

    class AcmeOddDriver:
        DRIVER_INFO = {
            "id": "acme_odd",
            "state_variables": {
                "volume": {"type": "integer", "min": 0, "max": 100, "values": {"a", "b"}},
                "since": {"type": "string", "default": datetime.date(2024, 1, 1)},
                "level": {"type": "number", "min": datetime.date(2024, 1, 1), "max": "10"},
                7: {"type": "integer", "min": 0},
                "broken": "not a mapping",
            },
            "child_entity_types": {"zone": "not a mapping", "bus": {"state_variables": {"x": {"max": 3}}}},
        }

    monkeypatch.setattr(registry, "get_driver_class", lambda driver_id: AcmeOddDriver)
    payload = SimulationManager(engine=object())._device_sim_payload("w1", {"driver": "acme_odd", "config": {}})

    json.dumps(payload)
    assert payload["state_variables"] == {"volume": {"min": 0, "max": 100}, "level": {"max": 10.0}}
    assert payload["child_entity_types"] == {"bus": {"state_variables": {"x": {"max": 3}}}}
