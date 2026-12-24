"""What the simulator validator says of a hand-written ``command_handlers``
entry is what the simulator does with it.

Each entry is given to both: the simulator keeps it or skips it, and the
validator reports an error or a warning exactly when it is skipped. Beside
them, the two state machine rules the validator's words rest on, run on the
simulator's own machine.

Invented device (``acme_widget``) and synthetic lines throughout.
"""

from __future__ import annotations

import asyncio

import pytest
import yaml

from openavc.simulator.base import StateMachine
from openavc.simulator.validate import validate_yaml_driver
from openavc.simulator.yaml_auto import YAMLAutoSimulator


def _driver(entry: dict) -> dict:
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "transport": "tcp",
        "delimiter": "\\r\\n",
        "state_variables": {"level": {"type": "integer", "label": "Level"}},
        "responses": [{"match": "^LVL (\\d+)$", "set": {"level": "$1"}}],
        "simulator": {"initial_state": {"level": 1}, "command_handlers": [entry]},
    }


_KEPT = {
    "template": {"receive": "LVL (\\d+)", "respond": "LVL {1}"},
    "template_by_match": {"match": "LVL\\?", "respond": "LVL {state.level}"},
    "template_with_a_local_flag": {"receive": "(?i:lvl) (\\d+)", "respond": "LVL {1}"},
    "template_beside_an_address": {"address": "/lvl", "receive": "LVL\\?", "respond": "LVL 1"},
    "script": {"receive": "LVL\\?", "handler": "respond('LVL 1')"},
    "osc_script": {"address": "/lvl", "handler": "respond('/lvl', [1.0])"},
    "osc_script_whose_pattern_is_not_read": {"address": "/lvl", "receive": "(", "handler": "pass"},
}
_SKIPPED = {
    "template_flag_not_first": {"receive": "(?i)LVL (\\d+)", "respond": "LVL {1}"},
    "template_bad_pattern": {"receive": "(LVL", "respond": "LVL 1"},
    "template_no_pattern": {"respond": "LVL 1"},
    "address_without_a_handler": {"address": "/lvl", "respond": "LVL 1"},
    "address_with_a_bad_pattern": {"address": "/lvl", "receive": "(LVL", "respond": "LVL 1"},
    "script_bad_pattern": {"receive": "(LVL", "handler": "respond('LVL 1')"},
    "script_flag_not_first": {"receive": "(?i)LVL", "handler": "respond('LVL 1')"},
    "script_no_pattern": {"handler": "respond('LVL 1')"},
    "script_indented": {"receive": "LVL\\?", "handler": "  respond('LVL 1')"},
    "script_a_number": {"receive": "LVL\\?", "handler": 5},
    "script_null": {"receive": "LVL\\?", "handler": None},
    "osc_script_a_number": {"address": "/lvl", "handler": 5},
}


@pytest.mark.parametrize("name", [*_KEPT, *_SKIPPED])
def test_the_validator_reports_exactly_the_entries_the_simulator_skips(name, tmp_path):
    definition = _driver({**_KEPT, **_SKIPPED}[name])
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(yaml.safe_dump(definition), encoding="utf-8")
    said = [
        issue for issue in validate_yaml_driver(path).issues
        if issue.check in ("handler_syntax", "command_handlers")
    ]

    simulator = YAMLAutoSimulator("t", driver_def=definition)
    kept = (
        simulator._explicit_handlers + simulator._script_handlers + simulator._osc_script_handlers
    )

    assert (len(kept), bool(said)) == ((1, False) if name in _KEPT else (0, True))


def _entered(transitions: list[dict], *, initial: str = "off") -> list[str]:
    machine: StateMachine
    states: list[str] = []
    machine = StateMachine(
        "pwr", ["off", "warm", "on"], initial, transitions, lambda _name, state: states.append(state),
    )

    async def run() -> None:
        machine.trigger("power_on")
        await asyncio.sleep(0.05)
        machine.cancel_timers()

    asyncio.run(run())
    return states


def test_the_first_listed_of_two_transitions_for_one_command_wins():
    first = {"from": "off", "to": "warm", "trigger": "power_on"}
    second = {"from": "off", "to": "on", "trigger": "power_on"}
    assert _entered([first, second]) == ["warm"]
    assert _entered([second, first]) == ["on"]


def test_the_delay_of_a_repeated_transition_still_runs():
    """What the repeat warning says of one with a delay."""
    assert _entered([
        {"from": "off", "to": "warm", "trigger": "power_on"},
        {"from": "warm", "to": "off", "trigger": "power_off"},
        {"from": "warm", "to": "on", "trigger": "power_off", "after_seconds": 0},
    ]) == ["warm", "on"]


def test_a_rejecting_delay_needs_somewhere_to_go():
    """Why the validator refuses one with no ``to``: entering its ``from``
    state arms it."""
    cool = [
        {"from": "off", "to": "warm", "trigger": "power_on"},
        {"from": "warm", "trigger": "power_on", "after_seconds": 0, "reject": True},
    ]
    with pytest.raises(KeyError):
        _entered(cool)
    cool[1]["to"] = "on"
    assert _entered(cool) == ["warm", "on"]
