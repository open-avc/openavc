"""Driver <-> simulator parity over a real loopback socket.

The same driver definition powers both sides here: a real ConfigurableDriver
connects over TCP to the auto-generated simulator built from the identical
definition, with no stubs in between. Every test drives the full loop —
command -> framed wire -> simulator dispatch -> simulated state change ->
reply -> driver response matching -> state store — and the closing assertion
is always parity: the driver's view of a variable equals the simulator's.

Invented devices only (platform-feature tests). The two fixtures split the
corpus idioms between them:

  acme_display  terminated protocol (CRLF), command_suffix framing, declared
                sets/query_for with a hex format spec, boolean value maps,
                terminated poll queries (string + mapping form)
  acme_matrix   unterminated protocol (bare wires, no trailing CR),
                command_prefix framing, declared literal sets, bare poll
                queries answered through the QueryHandler path, on_connect
                query_for
  acme_zone_amp controller-of-children (declared instances: roster, child_id
                params, child_set response rules with a value map, each_child
                polling with query_for) — every child modeled independently
                on both sides
"""

import asyncio
import time

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.driver_loader import validate_driver_definition
from openavc.simulator.yaml_auto import YAMLAutoSimulator


def _display_def() -> dict:
    return {
        "id": "acme_display",
        "name": "Acme Display",
        "manufacturer": "Acme",
        "category": "display",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\r\n",
        "command_suffix": "\r\n",
        "default_config": {"host": "", "port": 4999},
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 4999, "label": "Port"},
        },
        "state_variables": {
            "power": {"type": "boolean", "label": "Power"},
            "input": {"type": "integer", "label": "Input"},
            # Hex-code protocol idiom: the 2-digit wire code IS the state
            # value, so the variable is a string and keeps the wire form.
            "volume": {"type": "string", "label": "Volume Code"},
            "mute": {"type": "boolean", "label": "Mute"},
        },
        "commands": {
            "power_on": {"send": "PWR ON"},
            "power_off": {"send": "PWR OFF"},
            "set_input": {
                "send": "INP{input}",
                "params": {"input": {"type": "integer", "min": 1, "max": 8, "required": True}},
            },
            "get_input": {"send": "INP?"},
            "set_volume": {
                "send": "VOL{level:02X}",
                "params": {"level": {"type": "integer", "min": 0, "max": 255, "required": True}},
                "sets": {"volume": "{level}"},
                "query_for": "volume",
            },
            "mute_on": {"send": "MUTE 1"},
            "mute_off": {"send": "MUTE 0"},
        },
        "responses": [
            {"match": "^PWR ON$", "set": {"power": True}},
            {"match": "^PWR OFF$", "set": {"power": False}},
            {"match": r"^SRC(\d+)$", "set": {"input": "$1"}},
            {"match": "^VOL([0-9A-F]{2})$", "set": {"volume": "$1"}},
            {"match": "^MUTE ON$", "set": {"mute": True}},
            {"match": "^MUTE OFF$", "set": {"mute": False}},
        ],
        "polling": {
            "queries": [
                # Answered via the command-handler path: same send as the
                # param-free get_input command (the framed wire matches its
                # inverted pattern).
                "INP?\r\n",
                # Answered via the QueryHandler path: mapping form declares
                # what the reply reports. The query text carries its own
                # terminator, exactly like the corpus majority — the handler
                # pattern must match the stripped line it arrives as.
                {"send": "PWR ?\r\n", "query_for": "power"},
                {"send": "VOL ?\r\n", "query_for": "volume"},
                {"send": "MUTE ?\r\n", "query_for": "mute"},
            ],
        },
    }


def _matrix_def() -> dict:
    return {
        "id": "acme_matrix",
        "name": "Acme Matrix",
        "manufacturer": "Acme",
        "category": "switcher",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\r",
        "command_prefix": "*",
        "default_config": {
            "host": "",
            "port": 5000,
        },
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 5000, "label": "Port"},
        },
        "state_variables": {
            "route": {"type": "integer", "label": "Route"},
            "locked": {"type": "boolean", "label": "Front Panel Lock"},
            "label": {"type": "string", "label": "Unit Label"},
        },
        "commands": {
            # No terminators anywhere: SIS-style protocol.
            "set_route": {
                "send": "R{route}",
                "params": {"route": {"type": "integer", "min": 1, "max": 16, "required": True}},
            },
            "get_route": {"send": "R?"},
            "lock": {"send": "LK1", "sets": {"locked": True}, "query_for": "locked"},
            "unlock": {"send": "LK0", "sets": {"locked": False}, "query_for": "locked"},
        },
        "responses": [
            {"match": r"^ROUTE (\d+)$", "set": {"route": "$1"}},
            {"match": "^LOCKED$", "set": {"locked": True}},
            {"match": "^UNLOCKED$", "set": {"locked": False}},
            {"match": "^LABEL:(.+)$", "set": {"label": "$1"}},
        ],
        "polling": {
            "queries": [
                # Bare query. The driver sends it raw (no prefix, no
                # terminator); the framed command pattern for get_route
                # carries the "*" prefix so this line falls through to the
                # QueryHandler built from the same send text.
                "R?",
                {"send": "L?", "query_for": "locked"},
            ],
        },
        "on_connect": [
            {"send": "N?", "query_for": "label"},
        ],
    }


def _zone_amp_def() -> dict:
    return {
        "id": "acme_zone_amp",
        "name": "Acme Zone Amp",
        "manufacturer": "Acme",
        "category": "audio",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\r\n",
        "command_suffix": "\r",
        "default_config": {"host": "", "port": 6000, "zone_count": 2},
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 6000, "label": "Port"},
            "zone_count": {"type": "integer", "default": 2, "label": "Zones"},
        },
        "state_variables": {
            "power": {"type": "boolean", "label": "Power"},
        },
        "child_entity_types": {
            "zone": {
                "label": "Zone",
                "label_plural": "Zones",
                "id_format": {"type": "integer", "min": 1, "max": 8},
                "state_variables": {
                    "level": {"type": "integer", "min": 0, "max": 100, "label": "Level"},
                    "mute": {"type": "boolean", "label": "Mute"},
                },
                "instances": {"count_from": "zone_count", "label": "Zone {id}"},
            },
        },
        "commands": {
            "power_on": {"send": "PWR ON", "sets": {"power": True}, "query_for": "power"},
            "power_off": {"send": "PWR OFF", "sets": {"power": False}, "query_for": "power"},
            "set_zone_level": {
                "send": "ZL {zone} {level}",
                "params": {
                    "zone": {"type": "child_id", "child_type": "zone", "required": True},
                    "level": {"type": "integer", "min": 0, "max": 100, "required": True},
                },
                "sets": {"level": "{level}"},
                "query_for": "level",
            },
            "zone_mute_on": {
                "send": "ZM {zone} 1",
                "params": {
                    "zone": {"type": "child_id", "child_type": "zone", "required": True},
                },
                "sets": {"mute": True},
                "query_for": "mute",
            },
            "zone_mute_off": {
                "send": "ZM {zone} 0",
                "params": {
                    "zone": {"type": "child_id", "child_type": "zone", "required": True},
                },
                "sets": {"mute": False},
                "query_for": "mute",
            },
        },
        "responses": [
            {"match": "^PWR ON$", "set": {"power": True}},
            {"match": "^PWR OFF$", "set": {"power": False}},
            {
                "match": r"^ZL (\d+) (\d+)$",
                "child_set": [
                    {"type": "zone", "id": "$1", "state": {"level": "$2"}},
                ],
            },
            {
                "match": r"^ZM (\d+) (ON|OFF)$",
                "child_set": [
                    {
                        "type": "zone",
                        "id": "$1",
                        "state": {
                            "mute": {"group": 2, "map": {"ON": "true", "OFF": "false"}},
                        },
                    },
                ],
            },
        ],
        "polling": {
            "queries": [
                {"send": "PWR?\r", "query_for": "power"},
                {"each_child": "zone", "send": "ZL? {child_id}\r", "query_for": "level"},
                {"each_child": "zone", "send": "ZM? {child_id}\r", "query_for": "mute"},
            ],
        },
    }


def _make_driver(definition: dict, port: int, device_id: str = "dev1", **device_config):
    cls = create_configurable_driver_class(definition)
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    config = dict(definition.get("default_config") or {})
    config.update(device_config)
    config.update({"host": "127.0.0.1", "port": port, "poll_interval": 0})
    return cls(device_id, config, state, events)


async def _start_sim(definition: dict) -> tuple[YAMLAutoSimulator, int]:
    sim = YAMLAutoSimulator(definition["id"], config={}, driver_def=definition)
    await sim.start(0)
    return sim, sim.port


async def _wait_for(predicate, timeout: float = 3.0) -> None:
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met within timeout")


def _assert_parity(drv, sim, var_names) -> None:
    """The core property: both sides agree on every exercised variable."""
    for name in var_names:
        assert drv.get_state(name) == sim.get_state(name), (
            f"parity broken for {name!r}: "
            f"driver={drv.get_state(name)!r} sim={sim.get_state(name)!r}"
        )


@pytest.mark.parametrize(
    "definition", [_display_def(), _matrix_def(), _zone_amp_def()]
)
def test_fixture_definitions_are_valid(definition):
    assert validate_driver_definition(definition) == []


# ===========================================================================
# Terminated protocol (acme_display)
# ===========================================================================


async def test_display_command_round_trips():
    definition = _display_def()
    sim, port = await _start_sim(definition)
    drv = _make_driver(definition, port)
    try:
        await drv.connect()

        await drv.send_command("power_on")
        await _wait_for(lambda: drv.get_state("power") is True)
        assert sim.get_state("power") is True

        await drv.send_command("set_input", {"input": 3})
        await _wait_for(lambda: drv.get_state("input") == 3)
        assert sim.get_state("input") == 3

        # Declared sets with a hex format spec on a string variable: the
        # 2-digit wire code round-trips verbatim on both sides.
        await drv.send_command("set_volume", {"level": 26})
        await _wait_for(lambda: drv.get_state("volume") == "1A")
        assert sim.get_state("volume") == "1A"

        await drv.send_command("mute_on")
        await _wait_for(lambda: drv.get_state("mute") is True)

        _assert_parity(drv, sim, ["power", "input", "volume", "mute"])
    finally:
        await drv.disconnect()
        await sim.stop()


async def test_display_poll_reports_simulator_state():
    definition = _display_def()
    sim, port = await _start_sim(definition)
    # Simulated device state the poll cycle must carry across the wire.
    sim.set_state("power", True)
    sim.set_state("input", 7)
    sim.set_state("volume", "3F")
    sim.set_state("mute", False)
    drv = _make_driver(definition, port)
    try:
        await drv.connect()
        await drv.poll()
        await _wait_for(
            lambda: drv.get_state("input") == 7 and drv.get_state("volume") == "3F"
        )
        await _wait_for(
            lambda: drv.get_state("power") is True and drv.get_state("mute") is False
        )
        _assert_parity(drv, sim, ["power", "input", "volume", "mute"])
    finally:
        await drv.disconnect()
        await sim.stop()


async def test_display_fragmented_command_still_one_message():
    """A terminated line split across TCP writes coalesces into one message."""
    definition = _display_def()
    sim, port = await _start_sim(definition)
    sim.set_state("input", 5)
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"INP")
        await writer.drain()
        await asyncio.sleep(0.02)
        writer.write(b"?\r\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(256), timeout=2.0)
        assert data == b"SRC5\r\n"
        writer.close()
    finally:
        await sim.stop()


@pytest.mark.parametrize("stall", [0.075, 0.1, 0.3])
async def test_display_fragments_either_side_of_a_stall_are_one_message(stall):
    """A busy computer can hold up the simulator between the two halves of a
    line. The time it was held up is not silence from the client, so the
    halves are still one command."""
    sim, port = await _start_sim(_display_def())
    sim.set_state("input", 5)
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"INP")
        await writer.drain()
        # The whole loop stops, after the first half was read.
        asyncio.get_running_loop().call_later(0.01, time.sleep, stall)
        await asyncio.sleep(0.02)
        writer.write(b"?\r\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(256), timeout=2.0)
        assert data == b"SRC5\r\n"
        writer.close()
    finally:
        await sim.stop()


# ===========================================================================
# Unterminated protocol (acme_matrix)
# ===========================================================================


async def test_matrix_on_connect_query_populates_state():
    definition = _matrix_def()
    sim, port = await _start_sim(definition)
    sim.set_state("label", "Main Rack")
    drv = _make_driver(definition, port)
    try:
        # connect() runs the on_connect query itself; the bare unterminated
        # wire dispatches via the simulator's quiet-window flush.
        await drv.connect()
        await _wait_for(lambda: drv.get_state("label") == "Main Rack")
        _assert_parity(drv, sim, ["label"])
    finally:
        await drv.disconnect()
        await sim.stop()


async def test_matrix_command_round_trips():
    definition = _matrix_def()
    sim, port = await _start_sim(definition)
    drv = _make_driver(definition, port)
    try:
        await drv.connect()

        # Prefixed, unterminated command wire ("*R4").
        await drv.send_command("set_route", {"route": 4})
        await _wait_for(lambda: drv.get_state("route") == 4)
        assert sim.get_state("route") == 4

        # Declared literal sets coerce to the variable's type on the sim
        # side and come back through the boolean value map.
        await drv.send_command("lock")
        await _wait_for(lambda: drv.get_state("locked") is True)
        assert sim.get_state("locked") is True

        await drv.send_command("unlock")
        await _wait_for(lambda: drv.get_state("locked") is False)

        _assert_parity(drv, sim, ["route", "locked"])
    finally:
        await drv.disconnect()
        await sim.stop()


async def test_matrix_bare_poll_queries_answered():
    """poll() writes its bare queries back-to-back with no pacing; each
    write must dispatch as its own message, not merge with the next."""
    definition = _matrix_def()
    sim, port = await _start_sim(definition)
    sim.set_state("route", 12)
    sim.set_state("locked", True)
    drv = _make_driver(definition, port)
    try:
        await drv.connect()
        await drv.poll()
        await _wait_for(
            lambda: drv.get_state("route") == 12 and drv.get_state("locked") is True
        )
        _assert_parity(drv, sim, ["route", "locked"])
    finally:
        await drv.disconnect()
        await sim.stop()


async def test_matrix_back_to_back_bare_wires_stay_separate():
    """Two unterminated commands written moments apart on one connection
    are answered individually (one message per client write)."""
    definition = _matrix_def()
    sim, port = await _start_sim(definition)
    sim.set_state("route", 3)
    sim.set_state("locked", True)
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"R?")
        await writer.drain()
        await asyncio.sleep(0.01)
        writer.write(b"L?")
        await writer.drain()
        received = b""
        deadline = asyncio.get_event_loop().time() + 2.0
        while (
            b"ROUTE 3\r" not in received or b"LOCKED\r" not in received
        ) and asyncio.get_event_loop().time() < deadline:
            try:
                received += await asyncio.wait_for(reader.read(256), timeout=0.5)
            except asyncio.TimeoutError:
                continue
        assert b"ROUTE 3\r" in received and b"LOCKED\r" in received, received
        writer.close()
    finally:
        await sim.stop()


# ===========================================================================
# Controller-of-children (acme_zone_amp)
# ===========================================================================


def _assert_child_parity(drv, sim, child_type, child_ids, var_names) -> None:
    """Both sides agree on every exercised child variable, per child."""
    for cid in child_ids:
        for name in var_names:
            key = f"{child_type}.{cid}.{name}"
            # Guard the guard: the driver only holds a reading it was told, so
            # a variable the test never exercised would compare an absence
            # against the simulator's seeded wire value and pass for free.
            assert drv.get_state(key) is not None, (
                f"{key!r} was never reported to the driver, so parity here "
                f"would not be comparing anything"
            )
            assert drv.get_state(key) == sim.get_state(key), (
                f"child parity broken for {key!r}: "
                f"driver={drv.get_state(key)!r} sim={sim.get_state(key)!r}"
            )


async def test_zone_amp_child_command_round_trips():
    """A child-addressed command updates exactly the addressed child on both
    sides — the other child's state never moves (the shared-flat-state bug
    class the per-child model exists to prevent)."""
    definition = _zone_amp_def()
    sim, port = await _start_sim(definition)
    drv = _make_driver(definition, port)
    try:
        # connect() registers the declared roster (zone_count = 2).
        await drv.connect()
        assert drv.list_children("zone") == [1, 2]
        assert sim._child_roster.get("zone") == ["1", "2"]

        await drv.send_command("set_zone_level", {"zone": 2, "level": 55})
        await _wait_for(lambda: drv.get_state("zone.2.level") == 55)
        assert sim.get_state("zone.2.level") == 55
        assert sim.get_state("zone.1.level") == 0
        # The simulator holds a wire value it can serve; the driver holds no
        # reading for a zone it has not been told about.
        assert drv.get_state("zone.1.level") is None

        # Value-mapped child reply ("ZM 1 ON" <-> mute True).
        await drv.send_command("zone_mute_on", {"zone": 1})
        await _wait_for(lambda: drv.get_state("zone.1.mute") is True)
        assert sim.get_state("zone.1.mute") is True
        assert sim.get_state("zone.2.mute") is False

        await drv.send_command("zone_mute_off", {"zone": 1})
        await _wait_for(lambda: drv.get_state("zone.1.mute") is False)

        # Exercise the two variables the sweep at the end has not touched, so
        # it compares reported readings on both children rather than a pair of
        # absences -- which is what it used to do, and which passed for free.
        await drv.send_command("set_zone_level", {"zone": 1, "level": 20})
        await _wait_for(lambda: drv.get_state("zone.1.level") == 20)
        await drv.send_command("zone_mute_on", {"zone": 2})
        await _wait_for(lambda: drv.get_state("zone.2.mute") is True)

        # Flat fallback keeps working alongside the child model.
        await drv.send_command("power_on")
        await _wait_for(lambda: drv.get_state("power") is True)

        _assert_parity(drv, sim, ["power"])
        _assert_child_parity(drv, sim, "zone", ["1", "2"], ["level", "mute"])
    finally:
        await drv.disconnect()
        await sim.stop()


async def test_zone_amp_each_child_poll_reports_per_child_state():
    """each_child poll queries answer from each child's own state — two
    children with distinct values arrive distinctly."""
    definition = _zone_amp_def()
    sim, port = await _start_sim(definition)
    sim.set_state("zone.1.level", 11)
    sim.set_state("zone.2.level", 22)
    sim.set_state("zone.1.mute", True)
    sim.set_state("zone.2.mute", False)
    sim.set_state("power", True)
    drv = _make_driver(definition, port)
    try:
        await drv.connect()
        await drv.poll()
        await _wait_for(
            lambda: drv.get_state("zone.1.level") == 11
            and drv.get_state("zone.2.level") == 22
        )
        await _wait_for(
            lambda: drv.get_state("zone.1.mute") is True
            and drv.get_state("zone.2.mute") is False
        )
        await _wait_for(lambda: drv.get_state("power") is True)
        _assert_parity(drv, sim, ["power"])
        _assert_child_parity(drv, sim, "zone", ["1", "2"], ["level", "mute"])
    finally:
        await drv.disconnect()
        await sim.stop()


def test_zone_amp_child_tables():
    """Table-level pins: per-child query handlers exist per rostered child,
    and the reply formats derive from the child_set rules."""
    definition = _zone_amp_def()
    sim = YAMLAutoSimulator("acme_zone_amp", config={}, driver_def=definition)
    assert sim._child_roster == {"zone": ["1", "2"]}
    patterns = sorted(h.pattern.pattern for h in sim._child_query_handlers)
    assert len(patterns) == 4  # 2 queries x 2 zones
    level_resp = sim._child_state_responses[("zone", "level")]
    assert level_resp.template == "ZL {child_id} {value}"
    mute_resp = sim._child_state_responses[("zone", "mute")]
    assert mute_resp.value_map == {
        "true": "ZM {child_id} ON",
        "false": "ZM {child_id} OFF",
    }


# ===========================================================================
# Query-handler wire-form normalization (table-level pins)
# ===========================================================================


def test_query_handler_pattern_matches_stripped_line():
    """Handlers built from terminated / escape-text query entries must match
    the line the wire actually arrives as (terminators stripped)."""
    definition = _display_def()
    sim = YAMLAutoSimulator("acme_display", config={}, driver_def=definition)
    matched = [h.pattern.pattern for h in sim._query_handlers]
    assert any(h.pattern.match("PWR ?") for h in sim._query_handlers), matched
    assert any(h.pattern.match("VOL ?") for h in sim._query_handlers), matched
    # Escape-sequence spelling of the same terminator normalizes identically
    # (single-quoted YAML authors "\r" as two characters).
    escaped = _display_def()
    escaped["polling"]["queries"] = [{"send": "PWR ?\\r\\n", "query_for": "power"}]
    sim2 = YAMLAutoSimulator("acme_display", config={}, driver_def=escaped)
    assert any(h.pattern.match("PWR ?") for h in sim2._query_handlers)


def test_query_handler_substitutes_config_placeholders():
    definition = _matrix_def()
    definition["default_config"]["unit_id"] = 2
    definition["polling"]["queries"] = [{"send": "U{unit_id}R?", "query_for": "route"}]
    sim = YAMLAutoSimulator("acme_matrix", config={}, driver_def=definition)
    assert any(h.pattern.match("U2R?") for h in sim._query_handlers)


# ===========================================================================
# A command's framing: what the driver wraps around a send, the simulator
# answers
# ===========================================================================


def _framed_def(commands: dict | None = None, **framing) -> dict:
    """A small terminated protocol with ``framing`` (command_prefix,
    command_suffix) laid over it, and ``commands`` over its own."""
    definition = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\r",
        "default_config": {"host": "", "port": 5100},
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 5100, "label": "Port"},
        },
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {"power_on": {"send": "PWR ON"}, "power_off": {"send": "PWR OFF"}},
        "responses": [
            {"match": "^PWR ON$", "set": {"power": True}},
            {"match": "^PWR OFF$", "set": {"power": False}},
        ],
    }
    definition.update(framing)
    definition["commands"].update(commands or {})
    return definition


#: A device that authors commands declares its variables too, as a Generic
#: device does.
_OWN_VARS = {"state_variables": {"power": "boolean"}}

#: Each case: the driver file, and the device's own settings, which the
#: driver and its simulated device are both given.
FRAMINGS = {
    "a_prefixed_send": (_framed_def(command_prefix="*"), {}),
    "a_prefix_set_on_the_device_only": (_framed_def(), {"command_prefix": "#"}),
    "the_device_prefix_over_the_driver_prefix": (
        _framed_def(command_prefix="*"), {"command_prefix": "#"}),
    "a_suffix_that_is_not_whitespace": (_framed_def(command_suffix=";\r"), {}),
    "a_suffix_set_on_the_device_only": (_framed_def(), {"command_suffix": ";\r"}),
    "a_suffix_written_as_a_hex_escape": (_framed_def(command_suffix="\\x0D"), {}),
    "a_suffix_written_as_a_lower_case_hex_escape": (_framed_def(command_suffix="\\x0d"), {}),
    "a_send_that_starts_with_the_prefix": (
        _framed_def({"power_on": {"send": "!1PWR ON"}}, command_prefix="!1"), {}),
    "a_device_command_with_the_device_prefix": (
        _framed_def(), {"command_prefix": "#", "commands": {"power_on": "PWR ON"}, **_OWN_VARS}),
    "a_device_command_that_starts_with_the_prefix": (
        _framed_def(command_prefix="*"), {"commands": {"power_on": "*PWR ON"}, **_OWN_VARS}),
}


@pytest.mark.parametrize("definition, device_config", FRAMINGS.values(), ids=list(FRAMINGS))
async def test_the_simulator_answers_the_command_as_the_driver_frames_it(definition, device_config):
    sim = YAMLAutoSimulator(definition["id"], config=dict(device_config), driver_def=definition)
    await sim.start(0)
    drv = _make_driver(definition, sim.port, **device_config)
    try:
        await drv.connect()
        await drv.send_command("power_on")
        await _wait_for(lambda: drv.get_state("power") is True)
        assert sim.get_state("power") is True
        _assert_parity(drv, sim, ["power"])
    finally:
        await drv.disconnect()
        await sim.stop()
