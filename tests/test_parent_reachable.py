"""Whether a device counts as reachable for its children: one read, the
``connected`` value the driver last published.

A held connection (the reconnect after the device stopped answering) is up
but not announced: the link is open and replies are read, while
``connected`` stays False until the device answers. The children follow the
published value, so a child registered during the hold reads offline, as
its parent does. On an invented Acme device.
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.drivers.configurable import create_configurable_driver_class


def _driver(config: dict[str, Any] | None = None) -> Any:
    """A YAML driver that can be held (it declares a liveness probe), with a
    roster sized from the device's reported output count."""
    definition: dict[str, Any] = {
        "id": "acme_matrix",
        "name": "Acme Matrix",
        "manufacturer": "Acme",
        "category": "switchers",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\\r\\n",
        "default_config": {"host": "", "port": 5000},
        "config_schema": {},
        "state_variables": {
            "num_outputs": {"type": "integer", "label": "Outputs"},
        },
        "liveness": {"send": "PING\\r", "interval": 30},
        "child_entity_types": {
            "output": {
                "label": "Output",
                "id_format": {"type": "integer", "min": 1},
                "state_variables": {"level": {"type": "integer", "label": "Level"}},
                "instances": {"count_from_state": "num_outputs", "count_from": "outputs"},
            },
        },
        "commands": {},
        "responses": [],
    }
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    cls = create_configurable_driver_class(definition)
    cfg = {"host": "127.0.0.1", "port": 5000, "outputs": 2}
    cfg.update(config or {})
    driver = cls("dev1", cfg, state, events)
    # As the device manager does once the driver is built: the roster
    # registers when the project's labels are handed over.
    driver.set_project_child_entities({})
    return driver


def _presence(driver: Any, local_id: int) -> tuple[Any, Any]:
    child = driver.get_child_state("output", local_id)
    return child["online"], child["offline_reason"]


@pytest.mark.asyncio
async def test_a_held_connection_is_not_reachable_until_the_device_answers():
    driver = _driver()
    assert driver.reachable is False
    await driver._connect_declare(True, "tcp")
    assert (driver._connected, driver._held) == (True, True)
    assert driver.reachable is False
    await driver._announce_held()
    assert driver.reachable is True
    await driver.disconnect()
    assert driver.reachable is False


@pytest.mark.asyncio
async def test_an_announced_connection_is_reachable():
    driver = _driver()
    await driver._connect_declare(False, "tcp")
    assert driver.get_state("connected") is True
    assert driver.reachable is True


def test_either_door_that_writes_connected_moves_the_read():
    driver = _driver()
    driver.set_states({"connected": True})
    assert driver.reachable is True
    driver.set_state("connected", False)
    assert driver.reachable is False


@pytest.mark.asyncio
async def test_children_a_held_connection_registers_read_offline_until_it_answers():
    driver = _driver()
    assert _presence(driver, 1) == (False, "parent_offline")
    await driver._connect_declare(True, "tcp")
    assert driver.get_state("connected") is False

    # A reply read while held reports four outputs: the roster grows.
    driver.set_state("num_outputs", 4)
    assert sorted(driver.list_children("output")) == [1, 2, 3, 4]
    for local_id in (1, 2, 3, 4):
        assert _presence(driver, local_id) == (False, "parent_offline"), local_id

    await driver._announce_held()
    for local_id in (1, 2, 3, 4):
        assert _presence(driver, local_id) == (True, None), local_id


@pytest.mark.asyncio
async def test_a_roster_rebuilt_from_changed_settings_waits_while_held():
    """A changed count setting rebuilds the roster as Refresh from Device
    does, and only while the device is reachable; a held one builds it when
    it answers and the next connect runs."""
    driver = _driver()
    await driver._connect_declare(True, "tcp")
    driver.config["outputs"] = 3
    driver._rebuild_rosters_from_config()
    assert not driver._bg_tasks


class _AcmeOutputs(BaseDriver):
    """A Python driver that registers its outputs itself, and supplies a
    liveness probe so a connection of it can be held."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_outputs",
        "name": "Acme Outputs",
        "transport": "tcp",
        "state_variables": {},
        "commands": {},
        "child_entity_types": {
            "output": {
                "label": "Output",
                "id_format": {"type": "integer", "min": 1},
                "state_variables": {"level": {"type": "integer"}},
            },
            "slot": {
                "label": "Slot",
                "id_format": {"type": "integer", "min": 1},
                "state_variables": {},
                "instances": {"count": 0, "presence": "reported"},
            },
        },
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None

    async def _liveness_probe(self) -> None:
        return None


def _python_driver() -> _AcmeOutputs:
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    return _AcmeOutputs("dev2", {}, state, events)


def _python_presence(driver: Any, ctype: str, local_id: int) -> tuple[Any, Any]:
    child = driver.get_child_state(ctype, local_id)
    return child["online"], child["offline_reason"]


@pytest.mark.asyncio
async def test_a_child_a_python_driver_registers_while_held_reads_offline_until_it_answers():
    driver = _python_driver()
    await driver._connect_declare(True, "tcp")
    driver.register_child("output", 1, {"level": 3})
    assert _python_presence(driver, "output", 1) == (False, "parent_offline")
    assert driver.get_child_state("output", 1)["level"] == 3

    await driver._announce_held()
    assert _python_presence(driver, "output", 1) == (True, None)


@pytest.mark.asyncio
async def test_a_child_registered_while_reachable_is_in_service():
    driver = _python_driver()
    await driver._connect_declare(False, "tcp")
    driver.register_child("output", 1)
    assert _python_presence(driver, "output", 1) == (True, None)


def test_a_child_registered_before_the_first_connect_reads_offline():
    driver = _python_driver()
    driver.register_child("output", 1)
    assert _python_presence(driver, "output", 1) == (False, "parent_offline")
    driver.set_state("connected", True)
    assert _python_presence(driver, "output", 1) == (True, None)


def test_a_drivers_own_presence_claim_is_kept_while_unreachable():
    driver = _python_driver()
    driver.register_child(
        "output", 1, {"online": False, "offline_reason": "not_responding"},
    )
    driver.register_child("output", 2, {"online": True})
    assert _python_presence(driver, "output", 1) == (False, "not_responding")
    assert _python_presence(driver, "output", 2) == (True, None)


def test_an_empty_slot_registered_while_unreachable_stays_not_fitted():
    driver = _python_driver()
    driver.register_child("slot", 1)
    assert _python_presence(driver, "slot", 1) == (False, "not_fitted")
