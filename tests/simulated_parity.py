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

A simulator generated from the driver's rules alone is held to that from the
first polls on. One whose ``simulator:`` section writes command handlers of
its own models the device in the author's terms, so two differences are kept
there on purpose:

- a variable the two already read differently after the first polls is
  compared no further (``first_polls``): the simulator keeps it under another
  key, as another type, or as the device's own code. The first polls are the
  baseline there, not judged, and what is judged is whether a command moves
  the two apart;
- a variable the section never names and the simulator never writes in the
  session (``unnamed_by_simulator``, ``watch_writes``): the driver alone
  works it out from a reply (a model name, a count, the last error).

And on either kind, a variable that only poll entries held back now report
(``held_back``: their ``when_state`` or ``when`` gate shut, as the running
driver judges it) keeps its last reading by the driver's own design, until
the gate opens.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import yaml

from openavc.drivers.command_model import read_command


def count_poll_cycles(driver: Any) -> list[bool]:
    """One entry per poll cycle ``driver`` judges from now on: whether its
    replies went unread that cycle."""
    judged: list[bool] = []
    judge = driver._judge_reading

    def counting(*args: Any) -> Any:
        result = judge(*args)
        judged.append(driver._unread_replies_hold)
        return result

    driver._judge_reading = counting
    return judged


async def poll_cycles(judged: list[bool], count: int, within: float) -> None:
    """Wait for ``count`` more judged poll cycles, failing past ``within`` s."""
    loop = asyncio.get_running_loop()
    target = len(judged) + count
    deadline = loop.time() + within
    while len(judged) < target and loop.time() < deadline:
        await asyncio.sleep(0.05)
    assert len(judged) >= target, (
        f"only {count - (target - len(judged))} of {count} poll cycles judged in {within} s"
    )


async def replies_in(driver: Any, quiet: float = 0.3, within: float = 30.0) -> None:
    """Stop polling, then wait until the replies to what the driver has sent
    are in: no message framed for ``quiet`` seconds. A poll cycle is judged
    when the next one starts, which can come long before a device that
    answers each line in turn has answered a burst (the lines a driver sends
    on connect), so the cycles counted do not prove the replies are in. A
    device that keeps pushing is waited on for ``within`` seconds at most.
    The caller starts polling again if it polls on."""
    await driver.stop_polling()
    if driver._framed_count() is None:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + within
    last, since = driver._framed_count(), loop.time()
    while loop.time() < deadline:
        await asyncio.sleep(0.05)
        framed = driver._framed_count()
        if framed != last:
            last, since = framed, loop.time()
        elif loop.time() - since >= quiet:
            return


def hand_written(definition: dict[str, Any]) -> bool:
    """Whether the ``simulator:`` section writes command handlers of its own."""
    section = definition.get("simulator")
    return isinstance(section, dict) and bool(section.get("command_handlers"))


def watch_writes(simulator: Any) -> set[str]:
    """The state keys ``simulator`` writes from now on, filled as it runs."""
    written: set[str] = set()
    set_state = simulator.set_state

    def recording(key: str, value: Any) -> None:
        written.add(key)
        set_state(key, value)

    simulator.set_state = recording
    return written


def first_polls(driver: Any, simulator: Any, definition: dict[str, Any], written: set[str]) -> set[str]:
    """The state keys kept from here on: those a hand-written simulator
    already reads differently; none for a generated one."""
    if not hand_written(definition):
        return set()
    return set(differing(driver, simulator, definition, written=written))


def unnamed_by_simulator(definition: dict[str, Any]) -> set[str]:
    """The declared state variables, the device's and its children's, that a
    hand-written ``simulator:`` section never names."""
    if not hand_written(definition):
        return set()
    text = yaml.safe_dump(definition["simulator"])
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
    driver: Any, simulator: Any, definition: dict[str, Any],
    kept: set[str] = frozenset(), written: set[str] = frozenset(),
) -> dict[str, tuple[Any, Any]]:
    """Each judged state key whose driver value is not the simulator's, as
    (driver, simulator)."""
    found = {}
    for key in compared(driver, definition, kept, written):
        held = driver.get_state(key)
        if held != simulator.get_state(key):
            found[key] = (held, simulator.get_state(key))
    return found


def compared(
    driver: Any, definition: dict[str, Any],
    kept: set[str] = frozenset(), written: set[str] = frozenset(),
) -> list[str]:
    """The state keys judged now: each declared variable the driver has read
    (a child's as ``<type>.<id>.<variable>``), less the keys in ``kept``, a
    variable a hand-written section never names whose key the simulator has
    not written, and those only a held-back poll entry reports."""
    unnamed = unnamed_by_simulator(definition)
    held = held_back(driver, definition)
    return [
        key for key, name in _read_keys(driver, definition)
        if key not in kept and name not in held
        and not (name in unnamed and key not in written)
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
