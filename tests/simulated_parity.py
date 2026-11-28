"""Whether a driver and the simulator built from its own file agree on what
the device holds, for the tests that run one against the other.

The round trip the simulator is judged by: the driver sends, the simulator
answers, and the driver's own rules read the answer. So once the driver has
polled, and again after the commands that take no value and that the
platform may send unasked (``command_model``'s ``sendable_without_asking``,
less one that puts the device to sleep) and a poll after them, every state
variable the driver has read, its own and each child's, holds what the
simulator holds. Anything else is the driver showing a value the simulated
device does not hold: a reply misread, an echo read as the answer, a refusal
nothing corrects.

Three differences are kept on purpose. A simulator written by hand models
the device in its own terms, so:

- a variable the two already read differently after the first polls is
  compared no further (``differing``'s ``kept``): the simulator keeps it
  under another key, as another type, or as the device's own code, and what
  is judged after that is whether a command moves the two apart;
- a variable the driver's ``simulator:`` section never names
  (``unnamed_by_simulator``) is not compared: a simulator with a section of
  its own holds only what it names, and the driver alone works the rest out
  from a reply (a model name, a count, the last error).

And a variable that only poll entries held back now report (``held_back``:
their ``when_state`` or ``when`` gate shut, as the running driver judges it)
keeps its last reading by the driver's own design, until the gate opens.

A simulator with no section of its own is generated from the driver's rules
and names every variable.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from openavc.drivers.command_model import read_command


def unnamed_by_simulator(definition: dict[str, Any]) -> set[str]:
    """The declared state variables, the device's and its children's, that
    the ``simulator:`` section never names."""
    section = definition.get("simulator")
    if not isinstance(section, dict) or not section:
        return set()
    text = yaml.safe_dump(section)
    return {
        name for name in _declared_names(definition)
        if not re.search(rf"(?<!\w){re.escape(str(name))}(?!\w)", text)
    }


def held_back(driver: Any, definition: dict[str, Any]) -> set[str]:
    """The variables only poll entries the running driver holds back now
    report (``query_for``, behind a shut gate)."""
    held: set[str] = set()
    read: set[str] = set()
    for entry in (definition.get("polling") or {}).get("queries") or []:
        if not isinstance(entry, dict) or not entry.get("query_for"):
            continue
        names = entry["query_for"]
        names = {names} if isinstance(names, str) else set(names)
        (read if driver._query_enabled(entry) else held).update(names)
    return held - read


def unasked_commands(definition: dict[str, Any]) -> list[str]:
    """The commands that take no value and that the platform may send on a
    person's behalf, less one that puts the device to sleep, in the file's
    order."""
    commands = definition.get("commands") or {}
    return [
        name for name, cdef in commands.items()
        if isinstance(cdef, dict) and not cdef.get("params")
        and read_command(name, cdef).sendable_without_asking
        and not cdef.get("sleeps_device")
    ]


def differing(
    driver: Any, simulator: Any, definition: dict[str, Any], kept: set[str] = frozenset(),
) -> dict[str, tuple[Any, Any]]:
    """Each judged state key whose driver value is not the simulator's, as
    (driver, simulator)."""
    found = {}
    for key in compared(driver, definition, kept):
        held = driver.get_state(key)
        if held != simulator.get_state(key):
            found[key] = (held, simulator.get_state(key))
    return found


def compared(driver: Any, definition: dict[str, Any], kept: set[str] = frozenset()) -> list[str]:
    """The state keys judged now: each declared variable the driver has read
    (a child's as ``<type>.<id>.<variable>``), less the keys in ``kept``, the
    variables the simulator never names and those only a held-back poll
    entry reports."""
    left_out = unnamed_by_simulator(definition) | held_back(driver, definition)
    return [
        key for key, name in _read_keys(driver, definition)
        if key not in kept and name not in left_out
    ]


def _read_keys(driver: Any, definition: dict[str, Any]) -> list[tuple[str, str]]:
    """(state key, variable name) for each declared variable the driver
    holds a reading of."""
    held = driver.state.get_namespace(f"device.{driver.device_id}")
    keys = [(name, name) for name in definition.get("state_variables") or {}]
    child_types = definition.get("child_entity_types") or {}
    for key in sorted(held):
        parts = key.split(".")
        if len(parts) == 3 and parts[2] in _child_variables(child_types, parts[0]):
            keys.append((key, parts[2]))
    return [(key, name) for key, name in keys if held.get(key) is not None]


def _child_variables(child_types: Any, child_type: str) -> dict[str, Any]:
    declared = child_types.get(child_type) if isinstance(child_types, dict) else None
    return (declared or {}).get("state_variables") or {} if isinstance(declared, dict) else {}


def _declared_names(definition: dict[str, Any]) -> set[str]:
    names = set(definition.get("state_variables") or {})
    for child_type in definition.get("child_entity_types") or {}:
        names |= set(_child_variables(definition["child_entity_types"], child_type))
    return names
