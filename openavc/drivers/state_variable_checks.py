"""A state variable's own fields, checked when a driver loads.

Two blocks declare state variables: the driver's ``state_variables`` and each
child type's (``child_entity_types.<type>.state_variables``). A field both may
carry (``type``, ``unit``, ``control``, ``cloud_priority``, ``color_form``) is one function
here, so the two blocks say the same thing about it. Each block asks its own list, which says which fields it checks and in what order: only the driver's
own variables need a ``label`` (a child's properties are named by the child),
and the two lists keep the order each block has always reported in. A field a
variable may gain is one function and a line in each list that takes it.

The message opens with ``where``, which each caller words its own way
(``State variable 'power'``, ``child_entity_types.zone.state_variables.level``),
and the caller checks that the variable is a mapping at all.

``secret`` is asked apart from the lists (``secret_mark_issues``): it is
refused only where a driver is written, since a driver that says it of a
state variable loaded before the field meant anything.

A device variable's name is judged too (``platform_key_errors``): the
platform writes keys of its own under every device, and a driver's variable
of the same name shares the key with it.

Purity contract, as for ``avcdriver_semantic``: standard library and the
sibling ``spec`` table only. The module is vendored with the rest of the
driver contract (openavc-drivers' catalog CI, openavc-sdk).
"""

from __future__ import annotations

import difflib
from collections.abc import Callable, Iterator
from typing import Any

from openavc.drivers.spec import (
    CLOUD_PRIORITIES,
    COLOR_BRIGHTNESS,
    COLOR_READING_FORMS,
    NUMERIC_TYPES,
    PLATFORM_DEVICE_KEYS,
    PLATFORM_STATE_PROPS,
    VALUE_TYPES,
    refused_secret_mark,
)
from openavc.drivers.usable_number import number_value

# A set, so a type YAML reads as a list (``type: [number]``) raises at the
# lookup, as it always has.
_VALUE_TYPES = set(VALUE_TYPES)


def _type_error(var_def: dict[str, Any]) -> str | None:
    var_type = var_def.get("type", "")
    if not isinstance(var_type, str):
        return f"unknown type {var_type!r}" if var_type else None
    if var_type and var_type not in _VALUE_TYPES:
        return f"unknown type '{var_type}'; {_type_fix(var_type)}"
    return None


def _type_fix(var_type: str) -> str:
    """What to write instead of a type the contract does not have: the one
    it is nearest (``bool`` is ``boolean``), else every type there is."""
    near = difflib.get_close_matches(var_type.lower(), VALUE_TYPES, n=1, cutoff=0.6)
    if near:
        return f"use '{near[0]}'"
    return "use one of " + ", ".join(f"'{name}'" for name in VALUE_TYPES)


def _label_error(var_def: dict[str, Any]) -> str | None:
    return None if var_def.get("label") else "missing 'label'"


def _unit_error(var_def: dict[str, Any]) -> str | None:
    unit = var_def.get("unit")
    if unit is not None and not isinstance(unit, str):
        return f"unit must be a string (got {unit!r})"
    return None


def _control_error(var_def: dict[str, Any]) -> str | None:
    control = var_def.get("control")
    if control is not None and not isinstance(control, bool):
        return f"control must be true or false (got {control!r})"
    return None


def _cloud_priority_error(var_def: dict[str, Any]) -> str | None:
    # The cloud state relay reads this tag to pick the forwarding tier; a
    # typo would silently fall back to the default cadence.
    priority = var_def.get("cloud_priority")
    if priority is not None and priority not in CLOUD_PRIORITIES:
        return (
            f"cloud_priority must be 'low' or 'high' (got {priority!r}); "
            f"omit it for the default cadence"
        )
    return None


def _color_form_error(var_def: dict[str, Any]) -> str | None:
    form = var_def.get("color_form")
    if form is None:
        return None
    if form not in COLOR_READING_FORMS:
        return f"color_form must be one of {list(COLOR_READING_FORMS)} (got {form!r})"
    var_type = var_def.get("type", "string")
    if form == COLOR_BRIGHTNESS:
        return _brightness_error(var_type, var_def)
    if var_type != "string":
        return f"color_form '{form}' needs type: string, not {var_type}"
    return None


def _brightness_error(var_type: Any, var_def: dict[str, Any]) -> str | None:
    """A brightness is a number, and means nothing without the two it is between."""
    if var_type not in NUMERIC_TYPES:
        return f"color_form '{COLOR_BRIGHTNESS}' needs type: integer or number, not {var_type}"
    bounds = [number_value(var_def.get(bound)) for bound in ("min", "max")]
    if None in bounds or bounds[0] >= bounds[1]:
        return f"color_form '{COLOR_BRIGHTNESS}' needs min and max, the light's lowest and highest brightness"
    return None


VariableCheck = Callable[[dict[str, Any]], str | None]

#: The driver's own state variables, in the order they are reported.
DEVICE_VARIABLE: tuple[VariableCheck, ...] = (
    _type_error,
    _label_error,
    _unit_error,
    _control_error,
    _cloud_priority_error,
    _color_form_error,
)

#: A child type's state variables, in the order they are reported.
CHILD_VARIABLE: tuple[VariableCheck, ...] = (
    _type_error,
    _cloud_priority_error,
    _unit_error,
    _control_error,
    _color_form_error,
)


def state_variable_errors(
    where: str, var_def: dict[str, Any], checks: tuple[VariableCheck, ...],
) -> list[str]:
    """What is wrong with one state variable's fields, in ``checks``' order."""
    found = (check(var_def) for check in checks)
    return [f"{where}: {message}" for message in found if message]


def secret_mark_issues(
    definition: Any, judged: Callable[[str, Any], bool] = lambda _place, _value: True,
) -> list[tuple[str, str]]:
    """Each state variable, a child type's included, whose ``secret`` is not
    the ``false`` it may only be, by its place, with THE sentence saying so.
    ``judged(place, value)`` skips one a Python driver's source does not show."""
    return [
        (f"{place}.secret", f"{where}: secret can only be false, which says the value is not "
         "a login or a key whatever its name reads like. Leave it out for a value that is one")
        for place, where, var_def in _every_variable(definition)
        if refused_secret_mark(var_def) and judged(place, var_def)
    ]


def _every_variable(definition: Any) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """Every state variable declared as a mapping: its place, how a message
    names it, and its declaration."""
    for name, var_def in _mappings_in(definition, "state_variables"):
        yield f"state_variables.{name}", f"State variable '{name}'", var_def
    for child_type, type_def in _mappings_in(definition, "child_entity_types"):
        for name, var_def in _mappings_in(type_def, "state_variables"):
            place = f"child_entity_types.{child_type}.state_variables.{name}"
            yield place, place, var_def


def _mappings_in(holder: Any, section: str) -> list[tuple[Any, dict[str, Any]]]:
    block = holder.get(section) if isinstance(holder, dict) else None
    entries = block.items() if isinstance(block, dict) else ()
    return [(name, entry) for name, entry in entries if isinstance(entry, dict)]


# The device keys no driver may declare: the platform writes them, and
# ``connected`` is the one it shares with the driver.
_PLATFORM_NAMES = PLATFORM_DEVICE_KEYS - PLATFORM_STATE_PROPS


def platform_key_errors(name: Any) -> list[str]:
    """A device state variable named as one of the platform's own device keys
    (``spec.PLATFORM_DEVICE_KEYS``). Both would write ``device.<id>.<name>``:
    a driver's ``paused`` holds its device as if a Live Test had paused it,
    and every command is refused. The author's doors refuse it; a driver that
    loads with one is told so. A child type's variables have keys of their
    own and are not asked."""
    if not isinstance(name, str) or name not in _PLATFORM_NAMES:
        return []
    return [
        f"State variable '{name}': OpenAVC writes '{name}' itself on every device, so "
        f"the driver's value and OpenAVC's would replace each other. Name it for what "
        f"it reports, such as 'unit_{name}'"
    ]
