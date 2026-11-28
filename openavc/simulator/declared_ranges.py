"""THE range a simulated device holds a number to: the ``min`` and ``max`` its
driver declares on a state variable, a child type's alike.

``BaseSimulator.set_state`` holds a number to it (``held``), for a generated
simulator and a hand-written one alike. The server hands a hand-written
simulator its driver's (``driver_ranges``, in the start payload: the bounds
alone, so the launch config stays JSON whatever else a driver declares, a set
or a date YAML read unquoted). The simulator validator's ``state_write_checks``
asks which keys have one. Nothing here starts a server, so the server imports
it as it is.
"""

from __future__ import annotations

import math
from typing import Any

from openavc.drivers.declared_names import child_variables
from openavc.drivers.usable_number import usable_number

_BOUNDS = ("min", "max")


def declared_variable(state_variables: Any, child_types: Any, state_key: str) -> dict:
    """The declared variable a state key holds: a flat key's own, or for a
    dotted child key ("<type>.<id>.<prop>") the child's variable as the
    runtime reads it (``declared_names.child_variables``: its type's own
    declaration, or a property every child has). Empty when none."""
    parts = state_key.split(".")
    if len(parts) == 3 and isinstance(child_types, dict):
        var_def = child_variables(child_types.get(parts[0])).get(parts[2])
        if isinstance(var_def, dict):
            return var_def
    var_def = state_variables.get(state_key) if isinstance(state_variables, dict) else None
    return var_def if isinstance(var_def, dict) else {}


def declared_bounds(var_def: dict) -> tuple[float | None, float | None]:
    """A declared variable's ``min`` and ``max``, each None when it is no
    usable number (``usable_number``: text, a boolean, an infinity a
    malformed driver could author), so a bound that is not one is no bound
    and a write never raises on ``value < min``."""
    return usable_number(var_def.get("min")), usable_number(var_def.get("max"))


def held(value: Any, var_def: dict) -> Any:
    """``value`` as a device declared by ``var_def`` holds it: a number raised
    to its ``min`` and lowered to its ``max``, every other value as it came.
    For an integer value a fractional bound is rounded inward (ceil a lower
    bound, floor an upper bound) so the held value still respects the bound
    instead of truncating past it."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return value
    low, high = declared_bounds(var_def)
    return _lowered_to(_raised_to(value, low), high)


def driver_ranges(driver_info: Any) -> dict[str, dict]:
    """What a hand-written simulator is declared from its driver's
    ``DRIVER_INFO`` (``BaseSimulator.declare_driver_state``): each
    ``state_variables`` entry with a usable bound, and each
    ``child_entity_types`` type's, holding those bounds and nothing else."""
    info = driver_info if isinstance(driver_info, dict) else {}
    return {
        "state_variables": _ranges(info.get("state_variables")),
        "child_entity_types": _child_ranges(info.get("child_entity_types")),
    }


def _child_ranges(child_types: Any) -> dict[str, dict]:
    if not isinstance(child_types, dict):
        return {}
    ranges = {
        name: _ranges(type_def.get("state_variables"))
        for name, type_def in child_types.items()
        if isinstance(name, str) and isinstance(type_def, dict)
    }
    return {name: {"state_variables": held_ranges} for name, held_ranges in ranges.items() if held_ranges}


def _ranges(variables: Any) -> dict[str, dict[str, float]]:
    """Each variable named by text with a usable bound: the bounds that are
    numbers."""
    if not isinstance(variables, dict):
        return {}
    ranges = {
        name: _usable(var_def) for name, var_def in variables.items()
        if isinstance(name, str) and isinstance(var_def, dict)
    }
    return {name: bounds for name, bounds in ranges.items() if bounds}


def _usable(var_def: dict) -> dict[str, float]:
    bounds = zip(_BOUNDS, declared_bounds(var_def))
    return {key: bound for key, bound in bounds if bound is not None}


def _raised_to(value: Any, low: float | None) -> Any:
    """``value`` raised to a lower bound; an integer to the bound rounded up,
    so it still respects a fractional bound."""
    if low is None or not value < low:
        return value
    return math.ceil(low) if isinstance(value, int) else low


def _lowered_to(value: Any, high: float | None) -> Any:
    """``value`` lowered to an upper bound; an integer to the bound rounded
    down."""
    if high is None or not value > high:
        return value
    return math.floor(high) if isinstance(value, int) else high
