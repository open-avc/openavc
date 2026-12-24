"""A driver's conditions take every operator the platform's own conditions do.

``visible_when`` on an action and ``only_when`` on a response rule are read by
the condition evaluator (``core/condition_eval``), which knows each operator
under several spellings. The driver contract lists them again because it may
import nothing, so the two lists are held together here, and a spelling an
older release refuses names the release that takes it.
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.core.condition_eval import OPERATOR_ALIASES, OPERATORS
from openavc.drivers import spec
from openavc.drivers.avcdriver_semantic import check_driver_definition, validate_driver_definition

_SPELLED_OUT = ("equal", "not_equal", "greater_than", "less_than", "greater_or_equal", "less_or_equal")


def _definition(operator: str) -> dict[str, Any]:
    condition = {"key": "level", "operator": operator, "value": 1}
    return {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "min_platform_version": "0.43.0",
        "state_variables": {"level": {"type": "integer", "label": "Level"}},
        "commands": {"reset": {"label": "Reset", "send": "RST\r"}},
        "actions": [{
            "id": "reset", "label": "Reset", "kind": "command", "command": "reset",
            "visible_when": {**condition, "key": "device.$id.level"},
        }],
        "responses": [{"match": r"^L=(\d+)$", "set": {"level": "$1"}, "only_when": condition}],
    }


def test_the_contract_lists_every_operator_the_evaluator_reads() -> None:
    assert spec.VISIBLE_WHEN_OPERATORS == (*OPERATORS, *OPERATOR_ALIASES)


@pytest.mark.parametrize("operator", spec.VISIBLE_WHEN_OPERATORS)
def test_a_driver_may_write_each_of_them(operator: str) -> None:
    assert validate_driver_definition(_definition(operator), strict=True) == []
    assert check_driver_definition(_definition(operator)).errors == []


@pytest.mark.parametrize("operator", spec.VISIBLE_WHEN_OPERATORS)
def test_a_spelling_older_releases_refuse_asks_for_the_one_that_takes_it(operator: str) -> None:
    named = {
        where: floor for where, floor in spec.platform_requirements(_definition(operator))
        if where.endswith(f"operator: {operator}")
    }
    if operator in _SPELLED_OUT:
        assert set(named.values()) == {"0.43.0"}
        assert len(named) == 2
    else:
        assert named == {}


def test_a_word_that_is_no_operator_is_still_refused() -> None:
    errors = validate_driver_definition(_definition("bigger"), strict=True)
    assert [e for e in errors if "unknown operator 'bigger'" in e]
