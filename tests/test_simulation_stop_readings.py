"""Stop Simulation hands a device back with nothing the simulator reported.

The same driver goes on to the equipment, and anything the equipment does not
report on its first connection -- a unit in standby holding its queries, a
value only a command reply sets -- used to keep the simulator's number, shown
as the equipment's own until something replaced it.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.simulation import SimulationManager
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver


class _AcmeMatrix(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_matrix",
        "name": "Acme Matrix",
        "transport": "tcp",
        "commands": {},
        "state_variables": {
            "outputs_reported": {"type": "integer", "label": "Outputs Reported"},
            "standby": {"type": "boolean", "label": "Standby"},
        },
        "child_entity_types": {
            "output": {
                "label": "Output",
                "id_format": {"type": "integer", "min": 1, "max": 4},
                "state_variables": {
                    "input": {"type": "integer", "label": "Routed Input"},
                },
            },
        },
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


class _Devices:
    """The part of the DeviceManager the restore step drives. A reconnect
    records what the device's readings were as it began."""

    def __init__(self, *drivers: _AcmeMatrix):
        self._devices = {d.device_id: d for d in drivers}
        self.simulation_gap = None
        self.at_reconnect: dict[str, dict[str, Any]] = {}

    async def reconnect_device(self, device_id: str) -> None:
        driver = self._devices[device_id]
        self.at_reconnect[device_id] = {
            "outputs_reported": driver.get_state("outputs_reported"),
            "standby": driver.get_state("standby"),
            "output": driver.get_child_state("output", 1),
        }

    def is_connect_deferred(self, device_id: str) -> bool:
        return False

    def is_paused(self, device_id: str) -> bool:
        return False

    def drop_unlisted(self, device_id: str) -> None:
        """No reading is kept for a child here."""


def _simulated(state: StateStore, device_id: str) -> _AcmeMatrix:
    """A matrix as the simulator left it: connected, every reading taken."""
    driver = _AcmeMatrix(device_id, {"host": "127.0.0.1", "port": 19000}, state, EventBus())
    driver.register_child("output", 1, initial_state={"label": "Projector"})
    driver.set_state("connected", True)
    driver.set_states({"outputs_reported": 0, "standby": False})
    driver.set_child_state("output", 1, "input", 0)
    return driver


@pytest.mark.asyncio
async def test_the_simulators_readings_are_gone_before_the_equipment_connects():
    state = StateStore()
    driver = _simulated(state, "mx1")
    devices = _Devices(driver)
    sim = SimulationManager(SimpleNamespace(devices=devices, state=state))
    sim._original_configs["mx1"] = {"host": "10.0.0.9", "port": 5000}

    await sim._restore_connections()

    seen = devices.at_reconnect["mx1"]
    assert seen["outputs_reported"] is None
    assert seen["standby"] is None
    assert seen["output"]["input"] is None
    # The output stays, under the name the project gave it, so what is bound
    # to it is still there when the equipment reports.
    assert seen["output"]["label"] == "Projector"
    assert driver.is_child_registered("output", 1)
    assert driver.get_state("connected") is True


@pytest.mark.asyncio
async def test_a_device_the_simulator_never_reached_keeps_its_readings():
    """A driver with no simulator is held offline for the run, so what it
    shows was read from the equipment before the run started."""
    state = StateStore()
    driver = _simulated(state, "mx2")
    devices = _Devices(driver)
    sim = SimulationManager(SimpleNamespace(devices=devices, state=state))
    sim._sim_payloads["mx2"] = {}

    await sim._restore_connections()

    assert devices.at_reconnect["mx2"]["outputs_reported"] == 0
    assert devices.at_reconnect["mx2"]["output"]["input"] == 0


# ── What a driver says of a child as it registers it ──


class _AcmeDsp(_AcmeMatrix):
    """A driver whose blocks come from its settings: it names each one as it
    registers it, on every connect, and reads their levels from the device."""

    DRIVER_INFO: dict[str, Any] = {
        **_AcmeMatrix.DRIVER_INFO,
        "id": "acme_dsp",
        "name": "Acme DSP",
        "child_entity_types": {
            "block": {
                "label": "Block",
                "dynamic": True,
                "id_format": {"type": "string"},
                "state_variables": {},
            },
        },
    }

    SCHEMA = {
        "name": {"type": "string", "label": "Name"},
        "channels": {"type": "integer", "label": "Channels"},
        "level": {"type": "number", "label": "Level"},
    }

    def register_blocks(self) -> None:
        self.register_child(
            "block", "main", schema=self.SCHEMA,
            initial_state={"name": "Main Level", "channels": 2},
        )


async def _handed_back(state: StateStore) -> _AcmeDsp:
    """A simulated DSP with every reading taken, after Stop Simulation."""
    driver = _AcmeDsp("dsp1", {"host": "127.0.0.1", "port": 19000}, state, EventBus())
    driver.register_blocks()
    driver.set_state("connected", True)
    driver.set_child_state("block", "main", "level", -12.0)
    sim = SimulationManager(SimpleNamespace(devices=_Devices(), state=state))
    sim._forget_simulated_readings(driver)
    return driver


def _block(driver: _AcmeDsp) -> dict[str, Any]:
    child = driver.get_child_state("block", "main")
    return {prop: child[prop] for prop in ("name", "channels", "level")}


@pytest.mark.asyncio
async def test_a_child_registered_again_after_the_run_gets_its_names_back():
    driver = await _handed_back(StateStore())
    assert _block(driver) == {"name": None, "channels": None, "level": None}

    driver.register_blocks()

    assert _block(driver) == {"name": "Main Level", "channels": 2, "level": None}


@pytest.mark.asyncio
async def test_what_the_equipment_already_reported_is_kept():
    """A report that arrives before the driver registers its children again is
    newer than what the registration says."""
    driver = await _handed_back(StateStore())
    driver.set_child_state("block", "main", "channels", 8)

    driver.register_blocks()

    assert _block(driver) == {"name": "Main Level", "channels": 8, "level": None}


@pytest.mark.asyncio
async def test_only_the_first_registration_after_the_run_fills_a_child():
    """After that a registration is the no-op it always is, so a driver that
    registers from its poll cannot undo a reading the device took back."""
    driver = await _handed_back(StateStore())
    driver.register_blocks()
    driver.set_child_state("block", "main", "name", None)

    driver.register_blocks()

    assert _block(driver)["name"] is None


@pytest.mark.asyncio
async def test_a_child_removed_after_the_run_registers_as_a_new_one():
    driver = await _handed_back(StateStore())
    driver.deregister_child("block", "main")
    driver.register_blocks()
    driver.set_child_state("block", "main", "name", None)

    driver.register_blocks()

    assert _block(driver)["name"] is None


def test_an_ordinary_reconnect_leaves_a_childs_readings_alone():
    driver = _AcmeDsp("dsp2", {"host": "127.0.0.1", "port": 5000}, StateStore(), EventBus())
    driver.register_blocks()
    driver.set_state("connected", True)
    driver.set_child_state_batch("block", "main", {"name": "Renamed", "level": -3.0})
    driver.set_state("connected", False)
    driver.set_state("connected", True)

    driver.register_blocks()

    assert _block(driver) == {"name": "Renamed", "channels": 2, "level": -3.0}


# ── Which children the equipment itself has ──


class _AcmeHub(_AcmeMatrix):
    """A hub whose senders it lists by address, with nothing else read of them."""

    DRIVER_INFO: dict[str, Any] = {
        **_AcmeMatrix.DRIVER_INFO,
        "id": "acme_hub",
        "name": "Acme Hub",
        "child_entity_types": {
            "sender": {"label": "Sender", "id_format": {"type": "string"}, "state_variables": {}},
        },
    }


def _own(driver: BaseDriver, child_type: str) -> list[int | str]:
    assert set(driver.list_own_children(child_type)) <= set(driver.list_children(child_type))
    return driver.list_own_children(child_type)


def _stopped(driver: BaseDriver, *children: tuple[str, int | str]) -> BaseDriver:
    for child_type, local_id in children:
        driver.register_child(child_type, local_id)
    driver.forget_child_readings()
    return driver


def test_a_child_only_the_simulator_had_is_not_the_equipments_until_it_is_listed():
    driver = _stopped(_AcmeHub("hub1", {}, StateStore(), EventBus()), ("sender", "aa1"), ("sender", "aa2"))
    assert driver.list_children("sender") == ["aa1", "aa2"] and _own(driver, "sender") == []

    driver.register_child("sender", "aa2")
    driver.register_child("sender", "s1")

    assert _own(driver, "sender") == ["aa2", "s1"]


def test_a_child_the_equipment_reports_on_is_its_own_without_being_listed():
    """A driver that registers what its settings say does so once, before the
    first connection, so its reports are all that is heard of them."""
    driver = _stopped(_AcmeMatrix("mx3", {}, StateStore(), EventBus()), ("output", 1), ("output", 2))
    assert _own(driver, "output") == []

    driver.set_child_state("output", 2, "input", 0)
    driver.set_child_state("output", 1, "online", True)

    assert _own(driver, "output") == [2]
