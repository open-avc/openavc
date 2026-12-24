"""A ``map`` belongs on a command's own parameter: an action hands the value as
picked to the command, which maps it through its own. One on an action's
parameter is refused where a driver is written and named where one loads, as
its ``scale`` and ``offset`` are refused.

Synthetic throughout: an invented ``acme_widget``, never a real product.
"""

from __future__ import annotations

import copy
from typing import Any

from openavc.drivers.avcdriver_semantic import check_driver_definition

SENTENCE = (
    "Action 'pick' param 'input': put map on the command's own parameter; an action's "
    "parameters are not converted"
)

BASE: dict[str, Any] = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "version": "1.0.0",
    "transport": "tcp",
    "commands": {
        "set_input": {
            "label": "Set Input",
            "send": "INP {input}\\r",
            "params": {"input": {"type": "string", "label": "Input", "map": {"hdmi1": "1"}}},
        },
    },
}


def _definition(**param: Any) -> dict[str, Any]:
    definition = copy.deepcopy(BASE)
    params = {"input": {"type": "string", "label": "Input", **param}}
    definition["actions"] = [
        {"id": "pick", "label": "Pick", "kind": "command", "command": "set_input", "params": params},
    ]
    return definition


def test_a_map_on_an_action_s_parameter_is_refused_where_a_driver_is_written() -> None:
    verdict = check_driver_definition(_definition(map={"hdmi1": "1"}), strict=True)
    assert verdict.errors == [SENTENCE]


def test_a_driver_already_installed_with_one_still_loads_and_says_so() -> None:
    verdict = check_driver_definition(_definition(map={"hdmi1": "1"}), strict=False)
    assert (verdict.errors, list(verdict.notices)) == ([], [SENTENCE])


def test_a_map_on_the_command_s_own_parameter_draws_nothing() -> None:
    verdict = check_driver_definition(_definition(), strict=True)
    assert (verdict.errors, list(verdict.notices)) == ([], [])
