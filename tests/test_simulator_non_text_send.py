"""A command whose send is not text never reaches the wire, so the simulator
builds without it and answers the device's other commands.

A device's own command table (a Generic device's Commands & Responses) is
accepted by the project with a numeric send in it, and the running driver loads
and sends every other command; the simulator's build stopped on it instead, so
the simulated device could not start at all. A driver file with one is refused
by the contract check, and the validator's direct door builds it the same way.
"""

from __future__ import annotations

from typing import Any

from openavc.simulator.yaml_auto import YAMLAutoSimulator

_INLINE: dict[str, Any] = {
    "id": "acme_generic",
    "name": "Acme Generic",
    "transport": "tcp",
    "inline_protocol": True,
    "default_config": {"host": "", "port": 23, "delimiter": "\r\n"},
}


def test_a_devices_own_non_text_send_does_not_stop_its_simulator() -> None:
    config = {
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {
            "power_on": {"send": "PWR ON", "sets": {"power": True}},
            "odd": {"send": 123},
        },
    }
    sim = YAMLAutoSimulator("dev1", config, driver_def=_INLINE)
    sim.handle_command(b"PWR ON")
    assert sim.get_state("power") is True


def test_a_files_non_text_send_does_not_stop_its_simulator() -> None:
    definition = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "delimiter": "\r\n",
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {
            "odd": {"send": 5},
            "power_on": {"send": "PWR 1\r\n", "sets": {"power": True}},
        },
    }
    sim = YAMLAutoSimulator("dev1", {}, driver_def=definition)
    sim.handle_command(b"PWR 1")
    assert sim.get_state("power") is True
