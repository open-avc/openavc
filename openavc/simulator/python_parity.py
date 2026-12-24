"""Whether a Python driver and its companion ``_sim.py`` agree: the Python
half of ``python -m openavc.simulator.validate``.

Both files are read from their source, never imported (a driver may need
dependencies this tool does not have, and importing runs its code): the
driver's ``DRIVER_INFO`` through ``scaffold.extract_driver_info``, the
platform's own reader, which refuses a file it cannot honestly read; the
simulator's ``SIMULATOR_INFO`` through the contract's reader
(``drivers/simulator_info.read_simulator_info``), each key written as a null
read as absent, as the simulator reads it. A value either reader cannot
resolve arrives as the ``UNEVALUATED`` marker, and a check that meets one says
it could not check it rather than checking an invention.

Whether each ``SIMULATOR_INFO`` key is one the contract declares, holding the
kind of value it declares, is the contract check's
(``drivers/simulator_info.check_simulator_info``), which the command line runs
first. The pair's checks, in the order they report: the simulator's required
fields; its declared capacity and single_client (``settings_checks``, as for a
YAML driver); its declared controls (``control_checks``, as for a YAML driver,
never against the state keys: a Python simulator fills its state in code, so
its seeds are not the whole set); the two ids; state coverage, counted; each
seed's type (``settings_checks``, as for a YAML driver); whether it writes its
state through ``set_state``, which holds a number to the driver's declared
range (``state_write_checks``); the two transports, any the driver offers
counted (``transport_choice.offered_transports``); whether each command's
name appears in the simulator's source; its declared state machines
(``state_machine_checks``, as for a YAML driver, but for what fires a
transition, which a Python simulator's code decides).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from openavc.drivers.avcdriver_semantic import UNEVALUATED_KEY
from openavc.drivers.python_info import UNEVALUATED, ExtractError, holds_unread
from openavc.drivers.python_source import python_source
from openavc.drivers.simulator_info import companion_simulator, read_simulator_info
from openavc.drivers.spec import simulator_stand_in, transport_traits, without_null_settings
from openavc.drivers.transport_choice import declared_transport, offered_transports
from openavc.simulator.control_checks import check_controls
from openavc.simulator.settings_checks import check_declared_settings, check_initial_state_types
from openavc.simulator.state_machine_checks import check_state_machines
from openavc.simulator.state_write_checks import check_state_writes
from openavc.simulator.validation_result import ValidationResult, examples

#: The fields a ``SIMULATOR_INFO`` must declare, in the order they are reported.
_REQUIRED_FIELDS = ("driver_id", "name", "initial_state")

# How many unseeded variable names the grouped state-coverage line lists.
_STATE_EXAMPLES = 6

# How many unmentioned command names the command-coverage line lists.
_COMMAND_EXAMPLES = 5


def validate_python_driver(driver_path: Path) -> ValidationResult:
    """Validate a Python driver and its companion _sim.py simulator."""
    driver_info, refused = _read_driver(driver_path)
    if refused is not None:
        return refused
    result = ValidationResult(str(driver_path), _driver_id(driver_info, driver_path), "python")
    if not driver_info:
        result.error("driver_info", "Could not extract DRIVER_INFO from driver file")
        return result

    sim_path = companion_simulator(driver_path)
    if not sim_path.exists():
        result.warning("simulator_file", f"No simulator file found at {sim_path.name}")
        return result
    sim_info = without_null_settings(read_simulator_info(sim_path))
    if not sim_info:
        result.error("simulator_info", "Could not extract SIMULATOR_INFO from simulator file")
        return result

    _check_pair(result, driver_info, sim_info, sim_path)
    return result


def _read_driver(driver_path: Path) -> tuple[dict | None, ValidationResult | None]:
    """The driver's ``DRIVER_INFO`` (None when it declares no id), or the
    finding that it could not be read.

    The reader refuses a file it cannot honestly read — a syntax error, or a
    DRIVER_INFO that is not a class attribute (the runtime loads it off a
    BaseDriver subclass, so a module-level dict of that name is a driver that
    will never load). That is reported as a finding rather than coming out of a
    validator as a traceback.
    """
    from openavc.simulator.scaffold import extract_driver_info

    try:
        return extract_driver_info(driver_path), None
    except ExtractError as exc:
        return None, _refused(driver_path, str(exc))
    except SyntaxError as exc:
        return None, _refused(driver_path, f"{driver_path.name} does not parse: {exc}")


def _refused(driver_path: Path, message: str) -> ValidationResult:
    result = ValidationResult(str(driver_path), driver_path.stem, "python")
    result.error("driver_info", message)
    return result


def _driver_id(driver_info: dict | None, driver_path: Path) -> str:
    """The driver's id, or its file's name when it declares none as text."""
    driver_id = driver_info.get("id", driver_path.stem) if driver_info else driver_path.stem
    return driver_id if isinstance(driver_id, str) else driver_path.stem


def _check_pair(
    result: ValidationResult, driver_info: dict, sim_info: dict, sim_path: Path,
) -> None:
    """The pair's checks, in the order they report. A simulated chip is
    asked for no seeds and no command names (``_simulates_a_chip``)."""
    driver_transport = _declared(driver_info)
    chip = _simulates_a_chip(driver_transport)
    _check_required_fields(result, sim_info, _CHIP_UNASKED if chip else ())
    check_declared_settings(result, sim_info, 'SIMULATOR_INFO["{}"]', driver_transport)
    check_controls(result, sim_info, set())
    _check_ids(result, driver_info.get("id"), sim_info.get("driver_id"))
    if not chip:
        _check_state(result, driver_info, sim_info)
    source = python_source(sim_path)
    check_state_writes(
        result, source, driver_info.get("state_variables", {}),
        driver_info.get("child_entity_types", {}),
    )
    _check_transports(result, driver_info, _declared(sim_info))
    if not chip:
        _check_command_names(result, source, driver_info.get("commands", {}))
    _check_machines(result, sim_info)


def _check_machines(result: ValidationResult, sim_info: dict) -> None:
    """The simulator's state machines, each one written out in full; one
    built in code, whole or in part, is named instead."""
    where = 'SIMULATOR_INFO["state_machines"]'
    machines = sim_info.get("state_machines")
    if machines is UNEVALUATED:
        result.info("state_machine", f"{where} is computed, so it could not be checked.")
        return
    unread: list = []
    if isinstance(machines, dict):
        unread = [name for name, machine in machines.items() if holds_unread({name: machine})]
        machines = {name: machine for name, machine in machines.items() if name not in unread}
    check_state_machines(result, {"state_machines": machines}, {}, where)
    for name in unread:
        machine = where if name == UNEVALUATED_KEY else f"state_machine '{name}'"
        result.info("state_machine", f"Part of {machine} is computed, so it could not be checked.")


# What a simulated chip's SIMULATOR_INFO need not hold.
_CHIP_UNASKED = ("initial_state",)


def _simulates_a_chip(transport: Any) -> bool:
    """Whether the driver's simulator is a simulated GPIO chip: the base
    serves every line the driver claims, and the driver's state comes from
    those lines, so the simulator seeds no state and answers no command by
    name (the transport table's ``simulator`` column)."""
    traits = transport_traits(transport)
    return traits is not None and traits.simulator == "gpio"


def _declared(info: dict) -> Any:
    """A side's declared transport by the rule (``transport_choice``: tcp
    when it names none, a null too), or the ``UNEVALUATED`` marker for one
    built in code, which no check judges."""
    if info.get("transport") is UNEVALUATED:
        return UNEVALUATED
    return declared_transport(info)


def _check_required_fields(
    result: ValidationResult, sim_info: dict, unasked: tuple[str, ...] = (),
) -> None:
    """Each required field the table leaves out, but those in ``unasked``:
    an error, unless the table is merged from another mapping
    (``UNEVALUATED_KEY``), which may hold it, and it is named as not
    checked."""
    merged = UNEVALUATED_KEY in sim_info
    for field in [f for f in _REQUIRED_FIELDS if f not in sim_info and f not in unasked]:
        if merged:
            result.info(
                "simulator_info",
                f"SIMULATOR_INFO is merged from another mapping, so '{field}' could not be checked",
            )
        else:
            result.error("simulator_info", f"SIMULATOR_INFO missing required field: '{field}'")


def _check_ids(result: ValidationResult, driver_id: Any, sim_driver_id: Any) -> None:
    """The driver's id against the one its simulator names, when both name one."""
    if not (driver_id and sim_driver_id):
        return
    if driver_id != sim_driver_id:
        result.error(
            "driver_id_match",
            f"DRIVER_INFO id ({driver_id!r}) != SIMULATOR_INFO driver_id ({sim_driver_id!r})",
        )


def _check_state(result: ValidationResult, driver_info: dict, sim_info: dict) -> None:
    """State coverage and each seed's type, each side named when it is computed.

    A value the reader could not resolve statically arrives as the
    UNEVALUATED marker rather than a dict, and it is named rather than skipped
    — the old reader's regex fallback always produced *something*, so a
    computed block used to be checked against an invention instead of reported
    as unreadable.
    """
    # A table merged from another mapping may hold initial_state, so one it
    # leaves out is as unreadable as one built in code.
    absent = UNEVALUATED if UNEVALUATED_KEY in sim_info else {}
    sim_initial = _readable(
        result, sim_info.get("initial_state", absent),
        "SIMULATOR_INFO initial_state is computed, so state coverage and "
        "initial-state types could not be checked.",
    )
    driver_state_vars = _readable(
        result, driver_info.get("state_variables", {}),
        "DRIVER_INFO state_variables are computed, so state coverage and "
        "initial-state types could not be checked.",
    )
    if sim_initial is not None:
        check_state_coverage(result, driver_state_vars or {}, sim_initial)
    check_initial_state_types(result, driver_state_vars or {}, sim_initial or {})


def _readable(result: ValidationResult, value: Any, unreadable: str) -> dict | None:
    """``value`` when it is a mapping; otherwise None, and the ``unreadable``
    line."""
    if isinstance(value, dict):
        return value
    result.info("state_coverage", unreadable)
    return None


def check_state_coverage(
    result: ValidationResult,
    driver_state_vars: dict,
    sim_initial: dict,
) -> None:
    """Compare a Python driver's state variables against its simulator's seeds.

    Reported as one counted line, not as a warning per name, because the two
    sides are **different namespaces** — the same reason
    ``settings_checks.check_initial_state_types`` reports at info, and the
    same reason the YAML half of this check was downgraded years earlier.

    ``SIMULATOR_INFO.initial_state`` seeds what the device puts on the wire.
    ``DRIVER_INFO.state_variables`` are what the driver publishes after
    reading it, and a driver that does any work at all between the two has
    names that cannot match. Measured over the shipped corpus on 2026-07-31,
    this check produced 268 warnings and every one inspected was that:

      viewsonic_cde   sim seeds power_code / mute_code / freeze_code /
                      hub_temp; driver publishes power / mute / freeze /
                      amb_temperature_c. 21 warnings, 21 correct pairs.
      pjlink_class1   sim answers the lamp query from one lamp_hours key;
                      the driver fans it into lamp1_hours..lamp8_hours plus
                      six error_* flags. 17 warnings, nothing to seed.
      epson_escvp     sim seeds the ESC/VP command tokens themselves (PWR,
                      LAMP, ERR); driver publishes power_state, lamp_hours,
                      error_status. 11 warnings, zero name overlap, correct.

    Telling those apart from a simulator that genuinely models nothing needs
    the driver's parsing code, which is not readable here — and every
    threshold that looked promising (name overlap, seeds-per-variable ratio)
    put pjlink_class1 on the wrong side of it. So the numbers are stated and
    the judgement is left with the author, which is the honest shape: a
    simulator seeding 3 keys against 33 state variables is visible in the
    line without the tool having to assert what it cannot know.

    The one case worth a finding needs no threshold: a simulator that seeds
    nothing at all while the driver declares state. There is no naming
    convention under which that models the device.
    """
    unseeded = [
        name
        for name in driver_state_vars
        if isinstance(name, str) and name not in sim_initial
    ]
    if not unseeded:
        return

    if not sim_initial:
        result.warning(
            "state_coverage",
            f"SIMULATOR_INFO seeds no initial_state at all, but the driver "
            f"declares {len(driver_state_vars)} state variable(s). The "
            f"simulator models none of this device, so nothing it answers "
            f"can exercise the driver's parsing."
        )
        return

    result.info(
        "state_coverage",
        f"SIMULATOR_INFO seeds {len(sim_initial)} state key(s); "
        f"{len(unseeded)} of the driver's {len(driver_state_vars)} state "
        f"variable(s) are not among them BY NAME: "
        f"{examples(unseeded, _STATE_EXAMPLES, ' (+{} more)')}. Usually that is correct. "
        f"The simulator seeds what goes on the wire and the driver publishes "
        f"what it computes from that, so the names differ. Worth a look only "
        f"if the counts say the simulator models far less than the driver "
        f"reads."
    )


def _check_transports(result: ValidationResult, driver_info: dict, sim_transport: Any) -> None:
    """The driver's transport against its simulator's.

    A simulator on the server that stands in for the driver's transport is
    the supported substitution: a raw byte pipe with no simulator server of
    its own (serial, ssh) is simulated over TCP, and the platform points the
    device at TCP for the run (``spec.simulator_stand_in``, the transport
    table's ``simulator`` column, which ``core/simulation.py`` asks too). A
    driver declaring ``serial`` or ``ssh`` beside a ``tcp`` simulator is
    therefore correct, and erroring on it would ask the author to break a
    working simulator. So is a simulator on another transport the driver
    offers (``transport_choice.offered_transports``), or on its stand-in: a
    device set to that one is answered. Any other difference is a simulator
    its device never reaches.
    """
    driver_transport = _declared(driver_info)
    if driver_transport == sim_transport:
        return
    if UNEVALUATED in (driver_transport, sim_transport):
        _say_computed(result, driver_transport, sim_transport)
    elif simulator_stand_in(driver_transport) == sim_transport:
        result.info(
            "transport_match",
            f"Driver transport {driver_transport!r} has no simulator server, "
            f"so it is simulated over {sim_transport.upper()}. That is the supported "
            f"substitution, not a mismatch."
        )
    else:
        _check_offered(result, driver_info, driver_transport, sim_transport)


def _say_computed(result: ValidationResult, driver_transport: Any, sim_transport: Any) -> None:
    """The two transports, one or both of them built in code."""
    computed = [
        side for side, value in (("DRIVER_INFO", driver_transport), ("SIMULATOR_INFO", sim_transport))
        if value is UNEVALUATED
    ]
    result.info(
        "transport_match",
        f"{' and '.join(computed)} transport {'is' if len(computed) == 1 else 'are'} "
        f"computed, so the two transports could not be compared."
    )


def _check_offered(
    result: ValidationResult, driver_info: dict, driver_transport: str, sim_transport: str,
) -> None:
    """A simulator that is not on the driver's own transport: noted when a
    device can be set to the one it serves, an error when none can."""
    offered = offered_transports(driver_info)
    reached = [t for t in offered if sim_transport in (t, simulator_stand_in(t))]
    if reached:
        result.info(
            "transport_match",
            f"The simulator serves {sim_transport!r}, which answers a device set to "
            f"{_either(reached)}. A device left on the driver's own transport, "
            f"{driver_transport!r}, is not answered in simulation."
        )
    elif holds_unread([driver_info.get("transports"), driver_info.get("config_schema")]):
        result.info(
            "transport_match",
            f"The transports DRIVER_INFO offers beside {driver_transport!r} are computed, so "
            f"SIMULATOR_INFO transport ({sim_transport!r}) could not be compared with them."
        )
    elif len(offered) > 1:
        result.error(
            "transport_match",
            f"SIMULATOR_INFO transport ({sim_transport!r}) is none of the transports "
            f"DRIVER_INFO offers ({', '.join(map(repr, offered))})"
        )
    else:
        result.error(
            "transport_match",
            f"DRIVER_INFO transport ({driver_transport!r}) != "
            f"SIMULATOR_INFO transport ({sim_transport!r})"
        )


def _either(names: list[str]) -> str:
    return " or ".join(map(repr, names))


def _check_command_names(result: ValidationResult, sim_source: str, driver_commands: Any) -> None:
    """Whether each command's name appears in the simulator's source.

    A Python simulator's dispatch cannot be proven statically — a binary
    protocol answers raw bytes and never writes a logical command name
    anywhere — so this is a heads-up, not a finding, and it reports at
    ``info``.

    It used to be a single warning gated on ``not exact_mentions``: one
    command name appearing anywhere in the file silenced the check for every
    other command. ``verillon_beacon`` validated with zero warnings because
    the string ``set_bitrate`` occurred inside ``"stream.set_bitrate"`` and its
    other three commands were never looked at. Reporting which names were not
    found is the same evidence without the cliff.
    """
    if not isinstance(driver_commands, dict):
        result.info(
            "command_coverage",
            "DRIVER_INFO commands are computed, so command coverage could not "
            "be checked.",
        )
        return
    command_names = [name for name in driver_commands if isinstance(name, str)]
    unmentioned = [name for name in command_names if not _mentioned(name, sim_source)]
    if unmentioned:
        names = [repr(name) for name in unmentioned]
        result.info(
            "command_coverage",
            f"{len(unmentioned)} of {len(command_names)} DRIVER_INFO command "
            f"name(s) do not appear in the simulator source: "
            f"{examples(names, _COMMAND_EXAMPLES, ', … (+{} more)')}. A "
            "simulator that dispatches on raw protocol bytes will never "
            "mention them, so this is only worth checking when the simulator "
            "does dispatch by name."
        )


def _mentioned(name: str, source: str) -> bool:
    """``name`` as a standalone token, so ``power`` does not satisfy ``power_on``."""
    return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", source))
