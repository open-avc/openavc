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
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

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


@dataclass(frozen=True)
class Simulated:
    """What a check reads of the simulated device: the driver's
    ``simulator:`` section, and the state the simulator built from it holds
    before any check sends it a line (None when its build raised), which a
    reply rule's ``only_when:`` gate is judged against."""

    section: dict
    starting_state: Mapping[str, Any] | None = None

    @property
    def handlers(self) -> list:
        """The section's ``command_handlers``."""
        return self.section.get("command_handlers", [])

    @property
    def initial(self) -> dict:
        """The section's ``initial_state``."""
        return self.section.get("initial_state", {})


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
