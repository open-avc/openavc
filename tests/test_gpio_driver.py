"""A Python driver on the GPIO transport, connected the way the platform
connects every device, against the simulator's GPIO server as simulation
points it there.

What a GPIO driver author relies on: ``self.transport`` is open by
``_post_connect``, an input change reaches the driver's state, a command sets
an output, and the driver's file passes the contract check.
"""

from __future__ import annotations

import asyncio
import textwrap
from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver
from openavc.simulator.gpio_simulator import GPIOSimulator, line_key


class AcmeIODriver(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_io",
        "name": "Acme IO",
        "manufacturer": "Acme",
        "category": "utility",
        "version": "1.0.0",
        "transport": "gpio",
        "default_config": {"chip": "/dev/gpiochip0", "input_line": 17, "relay_line": 27},
        "state_variables": {
            "door": {"type": "boolean", "label": "Door"},
            "relay": {"type": "boolean", "label": "Relay"},
        },
        "commands": {
            "relay_on": {"label": "Relay On", "params": {}},
            "relay_pulse": {"label": "Pulse Relay", "params": {"seconds": {"type": "number"}}},
        },
    }

    async def _post_connect(self) -> None:
        door = await self.transport.watch_input(self.config["input_line"], self._door_moved, bias="pull_up")
        self.set_state("door", door)
        await self.transport.claim_output(self.config["relay_line"])
        self.set_state("relay", False)

    def _door_moved(self, line: int, value: bool) -> None:
        self.set_state("door", value)

    async def send_command(self, command: str, params: dict[str, Any] | None = None) -> Any:
        line = self.config["relay_line"]
        if command == "relay_on":
            await self.transport.set(line, True)
            self.set_state("relay", True)
        elif command == "relay_pulse":
            await self.transport.pulse(line, (params or {}).get("seconds", 0.5))


class AcmeIOSimulator(GPIOSimulator):
    SIMULATOR_INFO = {"driver_id": "acme_io", "name": "Acme IO", "transport": "gpio"}


async def _until(predicate, seconds: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.01)


@pytest.fixture
async def simulated():
    simulator = AcmeIOSimulator("io1")
    await simulator.start(0)
    state = StateStore()
    config = {**AcmeIODriver.DRIVER_INFO["default_config"], "host": "127.0.0.1", "port": simulator.port}
    driver = AcmeIODriver("io1", config, state, EventBus())
    await driver.connect()
    yield simulator, driver, state
    await driver.disconnect()
    await simulator.stop()


async def test_the_driver_connects_and_claims_its_lines(simulated):
    simulator, driver, state = simulated
    assert state.get("device.io1.connected") is True
    assert state.get("device.io1.door") is False
    assert [c["key"] for c in simulator.to_info_dict()["controls"]] == ["line_17", "line_27"]


async def test_an_input_change_reaches_the_drivers_state(simulated):
    simulator, _, state = simulated
    simulator.set_state(line_key(17), True)
    await _until(lambda: state.get("device.io1.door") is True)


async def test_a_command_sets_the_output(simulated):
    simulator, driver, _ = simulated
    await driver.send_command("relay_on")
    assert simulator.get_state(line_key(27)) is True


async def test_a_pulse_puts_the_output_back(simulated):
    simulator, driver, _ = simulated
    await driver.send_command("relay_pulse", {"seconds": 0.03})
    assert simulator.get_state(line_key(27)) is True
    await _until(lambda: simulator.get_state(line_key(27)) is False)


def test_a_gpio_driver_file_passes_the_contract_check(tmp_path):
    from openavc.drivers.check import check_driver_file

    result = check_driver_file(_driver_file(tmp_path))
    assert (result.kind, result.errors) == ("python", [])


def test_a_scaffolded_gpio_simulator_validates_with_nothing_to_report(tmp_path):
    """A simulated chip seeds no state and answers no command by name, so
    the validator asks it for neither."""
    from openavc.simulator.python_parity import validate_python_driver
    from openavc.simulator.scaffold import extract_driver_info, generate_skeleton

    driver_file = _driver_file(tmp_path)
    (tmp_path / "acme_io_sim.py").write_text(
        generate_skeleton(extract_driver_info(driver_file), "acme_io"), encoding="utf-8"
    )
    result = validate_python_driver(driver_file)
    assert result.issues == []


def _driver_file(tmp_path):
    driver_file = tmp_path / "acme_io.py"
    driver_file.write_text(textwrap.dedent('''
        from openavc.drivers.base import BaseDriver


        class AcmeIODriver(BaseDriver):
            DRIVER_INFO = {
                "id": "acme_io",
                "name": "Acme IO",
                "manufacturer": "Acme",
                "category": "utility",
                "version": "1.0.0",
                "description": "Reads a door contact and drives a relay on the server's own GPIO pins.",
                "transport": "gpio",
                "default_config": {"chip": "/dev/gpiochip0", "input_line": 17, "relay_line": 27},
                "state_variables": {"door": {"type": "boolean", "label": "Door"}},
                "commands": {"relay_on": {"label": "Relay On", "params": {}}},
            }

            async def send_command(self, command, params=None):
                return None
    '''))
    return driver_file
