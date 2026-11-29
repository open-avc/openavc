"""The driver/simulator parity check the driver library's sweep runs
(``tests/simulated_parity.py``), proven on invented devices: it reports a
driver showing a value its simulated device does not hold, and keeps the two
differences it is meant to keep.

The case it exists for: a device that echoes every command and refuses most
of them while it is off. A driver that reads the echo as the answer shows the
command as done; the device never did it, and the poll that would correct it
is refused too, so nothing ever does.
"""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.simulator.yaml_auto import YAMLAutoSimulator
from tests.simulated_parity import (
    compared,
    count_poll_cycles,
    differing,
    first_polls,
    held_back,
    poll_cycles,
    replies_in,
    unasked_commands,
    unnamed_by_simulator,
    watch_writes,
)

# Echoes each line in lower case, then answers it; while off it answers only
# the power lines, and BLOCKED to the rest.
_DEVICE = """
line = match.group(0)
echo = line.lower() + "\\r"
if line == "POW=?":
    respond("POW=" + str(state["power_code"]) + "\\r")
elif line.startswith("POW="):
    state["power_code"] = "01" if line == "POW=ON" else "00"
    respond(echo)
elif state["power_code"] != "01":
    respond(echo + "BLOCKED\\r")
elif line == "MUTE=?":
    respond("MUTE=" + ("ON" if state["mute"] else "OFF") + "\\r")
elif line.startswith("MUTE="):
    state["mute"] = line == "MUTE=ON"
    respond(echo)
elif line == "MODEL=?":
    respond("MODEL=X1\\r")
"""

_PROJECTOR: dict[str, Any] = {
    "id": "acme_projector",
    "name": "Acme Projector",
    "manufacturer": "Acme",
    "category": "projector",
    "version": "1.0.0",
    "transport": "tcp",
    "delimiter": "\r",
    "default_config": {"host": "", "port": 4999},
    "state_variables": {
        "power_code": {"type": "string", "label": "Power"},
        "mute": {"type": "boolean", "label": "Mute"},
        "model": {"type": "string", "label": "Model"},
    },
    "commands": {
        "power_on": {"label": "Power On", "send": "POW=ON\r"},
        "mute_on": {"label": "Mute On", "send": "MUTE=ON\r"},
    },
    "responses": [
        {"match": r"^POW=(\d\d)$", "set": {"power_code": "$1"}},
        # Reads the echo too: the device's echo of MUTE=ON is mute=on.
        {"match": r"(?i:^mute=on$)", "set": {"mute": "true"}},
        {"match": r"(?i:^mute=off$)", "set": {"mute": "false"}},
        {"match": r"^MODEL=(\w+)$", "set": {"model": "$1"}},
    ],
    "polling": {"queries": ["POW=?\r", "MUTE=?\r", "MODEL=?\r"]},
    "simulator": {
        "initial_state": {"power_code": "00", "mute": False},
        "command_handlers": [{"match": r".+", "handler": _DEVICE}],
    },
}


def _count_answers(sim: YAMLAutoSimulator) -> dict[str, int]:
    """The lines ``sim`` has handled from now on, and the messages its
    answers to them hold, filled as it runs."""
    counts = {"lines": 0, "messages": 0}
    handle = sim.handle_command

    def counting(data: bytes) -> bytes | None:
        answer = handle(data)
        counts["lines"] += 1
        counts["messages"] += (answer or b"").count(b"\r")
        return answer

    sim.handle_command = counting  # type: ignore[method-assign]
    return counts


async def _read_out(driver: Any, answers: dict[str, int], within: float = 10) -> None:
    """Stop polling, then wait until the device has handled every line the
    driver sent and the driver has framed every message it answered with. A
    poll cycle is judged when the next one starts, which on a loaded machine
    can come before its replies are read, so the cycles counted after a
    command do not prove its read-back has arrived."""
    await driver.stop_polling()
    sent = driver.transport.send_count
    loop = asyncio.get_running_loop()
    deadline = loop.time() + within
    while answers["lines"] < sent or driver._framed_count() < answers["messages"]:
        assert loop.time() < deadline, (
            f"{answers['lines']} of {sent} lines handled and "
            f"{driver._framed_count()} of {answers['messages']} messages read in {within} s"
        )
        await asyncio.sleep(0.01)


async def _session(
    definition: dict[str, Any], commands: list[str],
) -> tuple[set[str], dict[str, tuple]]:
    """Poll, note what is kept, send ``commands`` with a poll after each, and
    return what was kept and what differs once every reply is read."""
    sim = YAMLAutoSimulator(definition["id"], {}, driver_def=definition)
    await sim.start(0)
    config = {"host": "127.0.0.1", "port": sim.port, "poll_interval": 0.05}
    driver = create_configurable_driver_class(definition)("acme1", config, StateStore(), EventBus())
    written = watch_writes(sim)
    answers = _count_answers(sim)
    judged = count_poll_cycles(driver)
    try:
        await driver.connect()
        await poll_cycles(judged, 2, 10)
        kept = first_polls(driver, sim, definition, written)
        for name in commands:
            await driver.send_command(name, {})
            await poll_cycles(judged, 2, 10)
        await _read_out(driver, answers)
        return kept, differing(driver, sim, definition, kept, written)
    finally:
        await driver.disconnect()
        await sim.stop()


async def test_an_echo_read_as_the_answer_to_a_refused_command_is_reported():
    assert await _session(_PROJECTOR, ["mute_on"]) == (set(), {"mute": (True, False)})


@pytest.mark.parametrize("answer_delay", [0, 0.07], ids=["at_once", "slow_to_answer"])
async def test_a_driver_that_reads_only_the_answer_agrees(answer_delay):
    """Also when the device answers each line later than the next poll is
    due, as it can seem to on a loaded machine."""
    definition = copy.deepcopy(_PROJECTOR)
    definition["responses"][1:3] = [
        {"match": r"^MUTE=ON$", "set": {"mute": "true"}},
        {"match": r"^MUTE=OFF$", "set": {"mute": "false"}},
    ]
    definition["simulator"]["delays"] = {"command_response": answer_delay}
    assert await _session(definition, ["mute_on", "power_on", "mute_on"]) == (set(), {})


async def test_a_value_kept_in_the_devices_own_terms_is_kept_from_the_first_polls():
    """The simulator holds the power code; a driver that reads it as a word
    differs from the first poll on, and is judged only on what moves."""
    definition = copy.deepcopy(_PROJECTOR)
    definition["state_variables"]["power_code"] = {
        "type": "enum", "values": ["on", "off"], "label": "Power",
    }
    definition["responses"][0] = {
        "match": r"^POW=(\d\d)$",
        "mappings": [{"group": 1, "state": "power_code", "map": {"01": "on", "00": "off"}}],
    }
    assert await _session(definition, ["power_on"]) == ({"power_code"}, {})


def test_a_variable_the_simulator_never_names_or_writes_is_not_compared():
    assert unnamed_by_simulator(_PROJECTOR) == {"model"}
    driver = create_configurable_driver_class(_PROJECTOR)(
        "acme1", {"host": "", "port": 4999}, StateStore(), EventBus(),
    )
    driver.set_state("model", "X1")
    assert compared(driver, _PROJECTOR) == []
    assert compared(driver, _PROJECTOR, written={"model"}) == ["model"]


_GENERATED: dict[str, Any] = {
    **{key: value for key, value in _PROJECTOR.items() if key != "simulator"},
    "state_variables": {"mute": {"type": "boolean", "label": "Mute"}},
    "commands": {
        "mute_on": {"label": "Mute On", "send": "MUTE=ON\r", "sets": {"mute": True}},
        "mute_off": {"label": "Mute Off", "send": "MUTE=OFF\r", "sets": {"mute": False}},
    },
    "responses": [
        {"match": r"^MUTE=ON$", "set": {"mute": "true"}},
        {"match": r"^MUTE=OFF$", "set": {"mute": "false"}},
    ],
    "polling": {"queries": [{"send": "MUTE=?\r", "query_for": "mute"}]},
}


async def test_a_generated_simulator_is_held_from_the_first_polls():
    """Nothing is kept: the simulator is the driver's own rules inverted."""
    assert unnamed_by_simulator(_GENERATED) == set()
    assert await _session(_GENERATED, ["mute_on", "mute_off", "mute_on"]) == (set(), {})


def test_a_variable_only_a_held_back_poll_entry_reports_is_not_compared():
    """While the gate is shut the driver keeps its last reading by design."""
    definition = copy.deepcopy(_PROJECTOR)
    definition["polling"]["queries"][1] = {
        "send": "MUTE=?\r", "query_for": "mute", "when_state": {"power_code": "01"},
    }
    driver = create_configurable_driver_class(definition)(
        "acme1", {"host": "", "port": 4999}, StateStore(), EventBus(),
    )
    driver.set_state("power_code", "00")
    assert held_back(driver, definition) == {"mute"}
    driver.set_state("power_code", "01")
    assert held_back(driver, definition) == set()


def test_a_childs_variables_are_judged_by_their_state_keys():
    definition = {
        **copy.deepcopy(_PROJECTOR),
        "child_entity_types": {
            "zone": {"label": "Zone", "state_variables": {"level": {"type": "integer", "label": "Level"}}},
        },
    }
    definition["simulator"]["initial_state"]["zone.1.level"] = 3
    driver = create_configurable_driver_class(definition)(
        "acme1", {"host": "", "port": 4999}, StateStore(), EventBus(),
    )
    driver.state.set("device.acme1.zone.1.level", 5)
    driver.state.set("device.acme1.zone.1.other", 1)
    assert compared(driver, definition) == ["zone.1.level"]


@pytest.mark.parametrize(
    ("cdef", "sent"),
    [
        ({"send": "A\r"}, True),
        ({"send": "A\r", "confirm": True}, False),
        ({"send": "A\r", "restarts_device_for": 30}, False),
        ({"send": "A\r", "sleeps_device": {"wake_with": "power_on"}}, False),
        ({"send": "A {x}\r", "params": {"x": {"type": "integer", "required": True}}}, False),
        ({"send": "A {x}\r", "params": {"x": {"type": "integer"}}}, False),
    ],
)
def test_only_a_command_that_takes_no_value_and_may_go_unasked_is_sent(cdef, sent):
    assert unasked_commands({"commands": {"c": cdef}}) == (["c"] if sent else [])


async def test_the_replies_to_a_burst_on_connect_are_in_before_a_reading():
    """A device that answers each line later than the driver sends the next
    is still answering what the driver sent on connect when two poll cycles
    have been judged. ``replies_in`` holds a reading until every line sent is
    answered and every answer read."""
    definition = copy.deepcopy(_PROJECTOR)
    definition["on_connect"] = ["MODEL=?\r"] * 10
    definition["simulator"]["delays"] = {"command_response": 0.08}
    sim = YAMLAutoSimulator(definition["id"], {}, driver_def=definition)
    await sim.start(0)
    config = {"host": "127.0.0.1", "port": sim.port, "poll_interval": 0.05}
    driver = create_configurable_driver_class(definition)("acme1", config, StateStore(), EventBus())
    answers = _count_answers(sim)
    judged = count_poll_cycles(driver)
    try:
        await driver.connect()
        await poll_cycles(judged, 2, 10)
        assert answers["lines"] < driver.transport.send_count
        await replies_in(driver)
        assert answers["lines"] == driver.transport.send_count
        assert driver._framed_count() == answers["messages"]
    finally:
        await driver.disconnect()
        await sim.stop()
