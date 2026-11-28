"""No shipped YAML driver trips the unread-replies check against its own
simulator.

The poll loop reports a device whose replies arrive while no response rule
reads any of them (test_unread_replies.py). That is a finding only if a
healthy device never looks like that. A driver whose poll draws nothing but
replies it deliberately leaves unread (an arming send, an acknowledgement no
rule needs) would be reported on every healthy unit, so every polling YAML
driver on a transport the check watches runs here against the simulator
built from its own definition, for several judged poll cycles, and must stay
quiet. No response rule may fail on those replies either: one that does is
skipped and its reply still counts as read, so the check above cannot see it.

The same session then judges the round trip the simulator is built for
(``tests/simulated_parity.py``): after those polls, and after the commands
the platform may send unasked and two more poll cycles, every variable the
driver has read holds what its simulator holds, but for the three
differences that helper keeps on purpose (a hand-written simulator's own
terms, what it never names, and what only a held-back poll entry reads). A
difference is the driver showing a value the simulated device does not hold.

The same carve-out as tests/test_driver_round_trip_parity.py: a corpus-wide
sweep of a platform property that names no product. It cannot live in
openavc-drivers, whose CI carries no ``openavc`` package.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import yaml

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import RULE_FAILED
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.simulator.yaml_auto import YAMLAutoSimulator
from tests import gates
from tests.driver_library import DRIVERS_ROOT, yaml_driver_files
from tests.simulated_parity import compared, differing, unasked_commands

# The transports whose connections keep the counts the check reads.
_WATCHED = ("tcp", "udp", "osc")
_JUDGED_CYCLES = 2
_INTERVAL = 0.2


def _polling_definitions() -> list[Path]:
    found = []
    for path in yaml_driver_files():
        definition = yaml.safe_load(path.read_text(encoding="utf-8"))
        if definition.get("transport") not in _WATCHED:
            continue
        polling = definition.get("polling") or {}
        if not polling.get("queries"):
            continue
        if not (definition.get("responses") or definition.get("osc_responses")):
            continue
        found.append(path)
    return found


DEFINITIONS = _polling_definitions()

# Each case starts its own simulator on a free port, and the slowest take half
# a minute of real poll cycles: a parallel run spreads them (tests/conftest.py).
XDIST_SPREAD = True


@gates.skipif_missing(
    gates.DRIVER_CORPUS,
    None if DEFINITIONS else f"no community drivers found at {DRIVERS_ROOT}",
)
@pytest.mark.parametrize("path", DEFINITIONS, ids=lambda p: p.stem)
@pytest.mark.asyncio
async def test_a_healthy_simulated_device_is_never_reported_and_reads_as_it_is(path: Path) -> None:
    definition: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    sim_config = dict(definition.get("default_config") or {})
    sim = YAMLAutoSimulator(definition["id"], config=sim_config, driver_def=definition)
    await sim.start(0)
    cls = create_configurable_driver_class(definition)
    config = dict(definition.get("default_config") or {})
    config.update({
        "host": "127.0.0.1",
        "port": sim.port,
        "poll_interval": _INTERVAL,
        "max_missed_polls": 1,
    })
    drv = cls("acme1", config, StateStore(), EventBus())

    judged: list[bool] = []
    judge = drv._judge_reading

    def counting(parse_pending, cycles, limit):
        result = judge(parse_pending, cycles, limit)
        judged.append(drv._unread_replies_hold)
        return result

    drv._judge_reading = counting
    # A reply a rule matched counts as read even when the rule then fails on
    # it, so a rule failing on its own simulator's reply is caught here.
    failed: list[dict[str, Any]] = []
    drv.contract_observer = lambda kind, detail: failed.append(detail) if kind == RULE_FAILED else None
    try:
        await drv.connect()
        await _poll_cycles(judged, _JUDGED_CYCLES, 60)
        assert not any(judged), (
            f"{path.name}: its own simulator's replies matched no response rule "
            f"in a poll cycle (last: {drv._unread_sample()!r})"
        )
        assert not failed, (
            f"{path.name}: a response rule failed on its own simulator's reply: {failed[0]}"
        )
        kept = set(differing(drv, sim, definition))
        # Each command goes out at the driver's own pace, and its reply is in
        # before the next; the polls after the last are whole cycles.
        settle = float(config.get("inter_command_delay") or 0) + 0.1
        for name in unasked_commands(definition):
            await drv.send_command(name, {})
            await asyncio.sleep(settle)
        await _poll_cycles(judged, _JUDGED_CYCLES, 60)
        assert compared(drv, definition, kept), (
            f"{path.name}: the driver read no variable its simulator holds in its terms"
        )
        moved = differing(drv, sim, definition, kept)
        assert not moved, (
            f"{path.name}: after its commands and a poll, the driver shows what its "
            f"simulator does not hold, as (driver, simulator): {moved}"
        )
    finally:
        await drv.disconnect()
        await sim.stop()


async def _poll_cycles(judged: list[bool], count: int, within: float) -> None:
    """Wait for ``count`` more judged poll cycles, failing past ``within`` s."""
    loop = asyncio.get_running_loop()
    target = len(judged) + count
    deadline = loop.time() + within
    while len(judged) < target and loop.time() < deadline:
        await asyncio.sleep(0.05)
    assert len(judged) >= target, f"only {count - (target - len(judged))} of {count} poll cycles judged in {within} s"
