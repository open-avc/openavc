"""The simulator the simulator validator asks: built once per YAML driver.

``validate.validate_yaml_driver`` builds one ``yaml_auto.YAMLAutoSimulator``
from the definition, on every transport, before its checks run, and every
check that asks a simulator rather than reading the definition (the reply
framing, ``reply_framing``) asks that one. A build that raises is the
validator's error (``simulator_build``), naming the exception: a driver whose
simulator cannot be built validates, installs and then never simulates, so
the author is told here rather than when a simulated device will not start.

The platform's log is muted while the simulator is built and asked
(``muted_log``): a build logs what it generated and what it read of the file
(a seed the validator's own checks name already), and a handler that raises on
a sample value logs a traceback, which is ``handler_syntax``'s to report, not
a wall to bury the validator's findings under.

A check that sends the simulator lines puts it back as it started before each
one (``rewinder``), so what one line changed never decides another's answer.

What a check reads of the simulated device comes from that simulator too
(``simulated``): the state it starts in, its conversion of a value to the
device's own number, its reading of a key's variable (a child's among them),
and the keys it holds (``StateKeys``), so a ``{state.key}`` reference is
judged and filled as the simulator fills it (``template_handler``).
"""

from __future__ import annotations

import contextlib
import copy
import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.drivers.transport_choice import declared_transport
from openavc.simulator.child_roster import seeded_children
from openavc.simulator.push_channels import notices_are_text
from openavc.simulator.send_templates import as_it_arrives
from openavc.simulator.template_handler import ToWire, as_held, fill, value_as_it_is
from openavc.simulator.validation_result import ValidationResult

#: The platform's log, and the simulator's own, which a caller may have set a
#: level on of its own.
_MUTED_LOGS = ("openavc", "openavc.simulator.yaml_auto")


@contextlib.contextmanager
def muted_log() -> Iterator[None]:
    """The platform's log held to its critical lines while the validator
    builds and asks its simulator, each level put back after."""
    logs = [logging.getLogger(name) for name in _MUTED_LOGS]
    previous = [log.level for log in logs]
    for log in logs:
        log.setLevel(logging.CRITICAL)
    try:
        yield
    finally:
        for log, level in zip(logs, previous):
            log.setLevel(level)


def _no_variable(_key: str) -> dict:
    return {}


@dataclass(frozen=True)
class Simulated:
    """What a check reads of the simulated device: the driver's
    ``simulator:`` section; the state the simulator built from it holds
    before any check sends it a line (None when its build raised), which a
    reply rule's ``only_when:`` gate is judged against and a template is
    filled from; its conversion of a value to the device's own number; its
    reading of the variable behind a key; and whether its replies, and its
    notifications, go out as the text they are written as, where the escapes
    in a line's are the bytes they name."""

    section: dict
    starting_state: Mapping[str, Any] | None = None
    to_wire: ToWire = as_held
    var_def: Callable[[str], dict] = field(default=_no_variable)
    replies_are_text: bool = False
    notices_are_text: bool = False

    def reply_text(self, template: str) -> str:
        """What a ``respond:`` template sends from the starting state, as it
        reads at the driver: a capture group left as written."""
        put_in = str if self.replies_are_text else value_as_it_is
        text = fill(template, None, self.state, self.to_wire, put_in)
        return text if self.replies_are_text else as_it_arrives(text)

    @property
    def handlers(self) -> list:
        """The section's ``command_handlers``."""
        return self.section.get("command_handlers", [])

    @property
    def initial(self) -> dict:
        """The section's ``initial_state``."""
        return self.section.get("initial_state", {})

    @property
    def state(self) -> Mapping[str, Any]:
        """The state a template is filled from: the simulator's starting
        state, or the section's seeds when it could not be built."""
        return self.starting_state if self.starting_state is not None else self.initial

    def var_type(self, key: str) -> Any:
        """The declared type of the variable behind ``key``, or None."""
        return self.var_def(key).get("type")


def simulated(section: dict, simulator: Any | None, driver_def: dict) -> Simulated:
    """What the checks read of the device ``simulator`` simulates, or of
    ``section`` alone (each value as held, a flat key's variable as
    declared) when it could not be built."""
    as_text = {
        "replies_are_text": declared_transport(driver_def) == "http",
        "notices_are_text": notices_are_text(driver_def),
    }
    if simulator is None:
        variables = driver_def.get("state_variables")
        flat = variables if isinstance(variables, dict) else {}
        return Simulated(section, None, as_held, lambda key: _as_dict(flat.get(key)), **as_text)
    return Simulated(
        section, simulator.state, simulator._to_wire, simulator._var_def_for_key, **as_text,
    )


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


@dataclass(frozen=True)
class StateKeys:
    """The keys a simulated device holds, as a check judges a reference to
    one: the declared variables, the section's seeds and state machines,
    what the simulator starts holding (the children its roster seeds among
    them), and any key of a child the project may add (``<type>.<id>.<prop>``
    naming a declared child variable, read as the roster reads a seeded one).
    Empty when the device has no keys to compare with, and then nothing is
    said to be missing."""

    keys: frozenset[str]
    child_key: Callable[[str], bool] = field(default=lambda _key: False)

    def __contains__(self, key: object) -> bool:
        return key in self.keys or (isinstance(key, str) and self.child_key(key))

    def __bool__(self) -> bool:
        return bool(self.keys)


def state_keys(declared: Iterable[str], simulator: Any | None) -> StateKeys:
    """The keys ``declared`` names and the built ``simulator`` holds."""
    if simulator is None:
        return StateKeys(frozenset(declared))
    types = simulator._child_types()

    def held(key: str) -> bool:
        """Not a child's key with its id written padded: the device holds that
        child's value under the unpadded one."""
        return all(seed.held_key == key for seed in seeded_children([key], types, simulator._child_vars))

    def child_key(key: str) -> bool:
        return held(key) and any(seeded_children([key], types, simulator._child_vars))

    return StateKeys(frozenset(filter(held, declared)) | frozenset(simulator.state), child_key)


def built_simulator(result: ValidationResult, driver_def: dict) -> Any | None:
    """The simulator built from ``driver_def``, or None after reporting the
    exception its build raised."""
    # Imported here: the simulator pulls in its server bases, which a caller
    # of the validator's other modules should not pay for.
    from openavc.simulator import yaml_auto

    with muted_log():
        try:
            return yaml_auto.YAMLAutoSimulator(
                driver_def.get("id", result.driver_id), {}, driver_def=driver_def
            )
        except Exception as exc:
            result.error(
                "simulator_build",
                f"The simulator cannot be built from this driver, so it cannot "
                f"be simulated: {type(exc).__name__}: {exc}. Correct the part of "
                f"the file this names; if the driver passes python -m "
                f"openavc.drivers.check, report this message as an OpenAVC problem.",
            )
            return None


def rewinder(simulator: Any) -> Callable[[], None]:
    """A function that puts ``simulator`` back as it is now: its state, where
    each state machine stands, and the settings a script handler can write
    to. Everything a handled line can change that a later answer reads is one
    of these; building the simulator again would answer the same and costs a
    large driver seconds."""
    state = copy.deepcopy(simulator._state)
    config = copy.deepcopy(simulator.config)
    standing = {name: machine.current for name, machine in simulator._state_machines.items()}

    def rewind() -> None:
        simulator._cancel_state_machine_timers()
        for held, started in ((simulator._state, state), (simulator.config, config)):
            held.clear()
            held.update(copy.deepcopy(started))
        for name, current in standing.items():
            simulator._state_machines[name].current = current

    return rewind
