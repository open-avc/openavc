"""The audit's own pass on a loopback fake device: it tries each command it can check and put back,
puts each back, stops when one does not go back, puts back what it changed when the driver stops, and
keeps the person's Send out while it runs.
"""

from __future__ import annotations

import asyncio

import pytest

from openavc.audit.auto_pass import DONE, LABEL
from openavc.audit.auto_plan import ASKS_FIRST
from openavc.audit.commands import DONE as TRIAL_DONE, commands_for
from openavc.audit.driver_choice import DriverChoice
from openavc.audit.listen import start_listen
from openavc.audit.passes import DriverRun
from openavc.audit.confidence import _commands_reason
from openavc.audit.report import _render_commands
from openavc.audit.session import AuditError, AuditOptions, AuditSession, AuditTarget
from openavc.core.device_traffic import get_traffic_recorder
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.utils.log_redaction import get_secret_registry

DRIVER = {
    "id": "acme_auto",
    "name": "Acme Auto",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "default_config": {"port": 1, "poll_interval": 30},
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "volume": {"type": "integer", "label": "Volume"},
        "input": {"type": "enum", "values": ["hdmi1", "hdmi2"], "label": "Input"},
    },
    "commands": {
        "power_on": {"label": "Power On", "send": "PWR 1\\r", "sets": {"power": True}},
        "power_off": {"label": "Power Off", "send": "PWR 0\\r", "sets": {"power": False}},
        "set_volume": {
            "label": "Set Volume", "send": "VOL {level}\\r",
            "params": {"level": {"type": "integer", "min": 0, "max": 100, "required": True}},
            "sets": {"volume": "{level}"},
        },
        "set_input": {
            "label": "Set Input", "send": "INP {source}\\r",
            "params": {"source": {"type": "enum", "values": ["hdmi1", "hdmi2"], "required": True}},
            "sets": {"input": "{source}"},
        },
        "query_all": {"label": "Query All", "send": "ALL?\\r"},
        "reboot": {"label": "Reboot", "send": "REBOOT\\r", "restarts_device_for": 5},
    },
    "quick_actions": ["set_input"],
    "polling": {"queries": ["query_all"]},
    "responses": [
        {"match": r"PWR=(\w+)", "set": {"power": "$1"}},
        {"match": r"VOL=(\d+)", "set": {"volume": "$1"}},
        {"match": r"INP=(\w+)", "set": {"input": "$1"}},
    ],
}
FAST = {"min_seconds": 0.3, "min_cycles": 1, "max_seconds": 5.0, "flush_seconds": 0.05}
WINDOW = {"window_seconds": 0.3, "query_window_seconds": 0.2, "flush_seconds": 0.05, "max_window_seconds": 1.0}


@pytest.fixture
def driver():
    _DRIVER_REGISTRY["acme_auto"] = create_configurable_driver_class(DRIVER)
    yield
    _DRIVER_REGISTRY.pop("acme_auto", None)
    get_traffic_recorder().clear()
    get_secret_registry().clear()


# What each line the fake device takes sets: (prefix, state key, the value or None for the rest).
_SETS = (("PWR 1", "power", "on"), ("PWR 0", "power", "off"), ("VOL ", "volume", None), ("INP ", "input", None))


def _answer(state: dict, line: str, stuck_on: bool) -> bytes:
    """Apply one line to the fake device and say every value back; nothing for a line it does not know."""
    known = [(key, value if value is not None else line[len(prefix):])
             for prefix, key, value in _SETS if line.startswith(prefix)]
    if not known and line != "ALL?":
        return b""
    for key, value in known:
        if not (stuck_on and line == "PWR 0"):
            state[key] = value
    return f"PWR={state['power']}\rVOL={state['volume']}\rINP={state['input']}\r".encode()


# The servers a blipping fake device opened again, closed by the test that used it.
_REOPENED: list = []


class _Cut:
    """When the fake device goes off the network, after applying a line without answering it: for
    good on a line starting with ``drop_on``; for two seconds on the first starting with ``blip_on``
    (a port closed for a moment by an input change)."""

    def __init__(self, drop_on: str, blip_on: str) -> None:
        self.drop_on, self.blip_on = drop_on, blip_on
        self.server = None
        self.reopen = None
        self.blipped: list = []

    def after(self, line: str) -> bool:
        """Is the device gone after ``line``?"""
        if self._starts(line, self.drop_on):
            self.server.close()
            return True
        if not self._starts(line, self.blip_on) or self.blipped:
            return False
        self.blipped.append(asyncio.create_task(self._back_soon()))
        self.server.close()
        return True

    @staticmethod
    def _starts(line: str, prefix: str) -> bool:
        return bool(prefix) and line.startswith(prefix)

    async def _back_soon(self) -> None:
        await asyncio.sleep(2.0)
        _REOPENED.append(await self.reopen())


async def _fake_device(*, stuck_on: bool = False, drop_on: str = "", blip_on: str = ""):
    """A device with a power flag, a volume and two inputs. ``stuck_on``: once on, it refuses to
    turn off (a projector still warming up). ``drop_on`` and ``blip_on``: when it goes off the
    network (``_Cut``)."""
    state = {"power": "off", "volume": "20", "input": "hdmi1"}
    cut = _Cut(drop_on, blip_on)

    async def handle(reader, writer):
        try:
            while True:
                line = (await reader.readuntil(b"\r")).decode().strip()
                reply = _answer(state, line, stuck_on)
                if cut.after(line):
                    return
                if reply:
                    writer.write(reply)
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = cut.server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    cut.reopen = lambda: asyncio.start_server(handle, "127.0.0.1", port)
    return server, port, state


async def _until(predicate, timeout: float = 20.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


async def _connected(port: int):
    return await _connected_when(port, "input")


async def _connected_when(port: int, reported: str):
    """Connected, once the device has reported ``reported``."""
    session = AuditSession("auto1", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    run = DriverRun(index=0, choice=DriverChoice(
        driver_id="acme_auto", identity={"name": "Acme Auto", "version": "1.0.0"},
    ))
    run.config = {"host": "127.0.0.1", "port": port}
    session.runs.append(run)
    listen = await start_listen(session, run, **FAST)
    await _until(lambda: listen.sandbox.device_state().get(reported) is not None)
    commands = commands_for(session, run, **WINDOW)
    commands.auto.back_retry_seconds = 0.1
    return session, run, commands


def _roles(commands):
    return [((t.extra.get("audit_pass") or {}).get("role"), t.command) for t in commands.trials]


async def test_the_pass_tries_each_command_and_puts_each_back(driver):
    server, port, device = await _fake_device()
    session, run, commands = await _connected(port)
    try:
        assert commands.auto.to_dict()["can_try"] == 3
        await commands.auto.start()
        await _until(lambda: commands.auto.status == DONE)
        assert _roles(commands) == [
            ("try", "set_input"), ("put_back", "set_input"),
            ("try", "set_volume"), ("put_back", "set_volume"),
            ("try", "power_on"), ("put_back", "power_off"),
        ]
        assert [s["put_back"] for s in commands.auto.steps] == [True, True, True]
        assert device == {"power": "off", "volume": "20", "input": "hdmi1"}
        tried = [t for t in commands.trials if t.extra["audit_pass"]["role"] == "try"]
        assert all(e["outcome"] == "confirmed" for t in tried for e in t.effects)
        assert commands.trials[1].extra["audit_pass"] == {"role": "put_back", "of": 1}
        assert {n.command: n.why for n in commands.auto.not_tried}["reboot"] == ASKS_FIRST
        assert any(e.text == "Sent Set Input (Source hdmi2) automatically." for e in session.timeline)
        record = commands.report_record()
        assert record["auto"]["steps"][0]["put_back"] is True
        html = "".join(_render_commands(record))
        assert "2. Set Input (Source hdmi1), sent automatically to put command 1 back" in html
        assert "3 commands were tried automatically, 3 put back." in html
        # Each one counts toward the suggested confidence: its declared value came back.
        reason, any_confirmed = _commands_reason({"commands": record})
        assert any_confirmed and reason == {"held": True, "text": "Every command tried was confirmed (4)."}
        assert "Reboot: Needs a confirmation, a restart or a file first." in html
    finally:
        await run.stop()
        server.close()


async def test_a_put_back_that_does_not_read_back_stops_the_pass_and_says_what_is_left(driver):
    server, port, device = await _fake_device(stuck_on=True)
    session, run, commands = await _connected(port)
    try:
        await commands.auto.start()
        await _until(lambda: commands.auto.status == DONE)
        # Power Off was sent twice (once more after the retry wait), then the pass stopped: last,
        # since a command put back by another goes after the rest.
        assert _roles(commands)[4:] == [("try", "power_on"), ("put_back", "power_off"), ("put_back", "power_off")]
        assert commands.auto.steps[-1]["put_back"] is False
        assert commands.auto.ended == "Power was not put back: it is Yes and was No. Set it back at the device."
        assert commands.auto.left_changed[0]["state_key"] == "power"
        assert device["power"] == "on"
    finally:
        await run.stop()
        server.close()


async def test_stopping_the_driver_puts_back_what_the_pass_changed(driver):
    server, port, device = await _fake_device()
    session, run, commands = await _connected(port)
    try:
        commands.window_seconds = 2.0
        await commands.auto.start()
        await _until(lambda: device["input"] == "hdmi2")
        await run.stop()
        assert device["input"] == "hdmi1"
        assert _roles(commands)[-1] == ("put_back", "set_input")
        assert commands.auto.status == DONE
        assert all(t.status == TRIAL_DONE for t in commands.trials)
    finally:
        server.close()


async def test_a_command_the_device_dropped_on_is_reported_as_not_put_back(driver):
    server, port, device = await _fake_device(drop_on="INP ")
    session, run, commands = await _connected(port)
    try:
        commands.window_seconds = 2.0
        await commands.auto.start()
        await _until(lambda: device["input"] == "hdmi2")
        await _until(lambda: not run.listen.sandbox.connected())
        await run.stop()
        auto = commands.auto.to_dict()
        assert [s["put_back"] for s in auto["steps"]] == [False]
        assert "Set Input was not put back. Check it at the device." in auto["summary"]
        assert "0 put back" in auto["summary"] and "nothing to put back" not in auto["summary"]
    finally:
        server.close()


async def test_a_device_that_drops_for_a_moment_is_put_back_once_it_is_reachable_again(driver):
    server, port, device = await _fake_device(blip_on="INP ")
    session, run, commands = await _connected(port)
    try:
        commands.auto.back_retry_seconds = 10.0
        await commands.auto.start()
        await _until(lambda: commands.auto.status == DONE, 40.0)
        auto = commands.auto.to_dict()
        assert auto["steps"][0]["command"] == "set_input" and auto["steps"][0]["put_back"] is True
        assert device["input"] == "hdmi1"
        assert "not put back" not in auto["summary"]
    finally:
        await run.stop()
        server.close()
        for again in _REOPENED:
            again.close()
        _REOPENED.clear()


async def test_a_person_cannot_send_while_the_pass_runs(driver):
    server, port, _ = await _fake_device()
    session, run, commands = await _connected(port)
    try:
        commands.window_seconds = 2.0
        await commands.auto.start()
        with pytest.raises(AuditError, match=f"Wait for {LABEL} to finish"):
            await commands.send("power_on")
        await commands.auto.stop()
        assert commands.auto.status == DONE and commands.auto.ended == "Stopped before every command was tried."
    finally:
        await run.stop()
        server.close()


MATRIX = {
    "id": "acme_auto_matrix",
    "name": "Acme Auto Matrix",
    "manufacturer": "Acme",
    "category": "switcher",
    "transport": "tcp",
    "default_config": {"port": 1, "poll_interval": 30},
    "child_entity_types": {
        "output": {
            "label": "Output",
            "id_format": {"type": "integer", "min": 1, "max": 2},
            "state_variables": {"input": {"type": "integer", "label": "Input"}},
            "instances": {"count": 2, "label": "Output {id}"},
        },
    },
    "commands": {
        "route": {"label": "Route", "send": "{input}*{output}!\\r", "params": {
            "output": {"type": "child_id", "child_type": "output", "required": True},
            "input": {"type": "integer", "min": 1, "max": 3, "required": True},
        }},
        "query_routes": {"label": "Query Routes", "send": "ROUTES?\\r"},
    },
    "routing": {"destination_child_type": "output", "command": "route",
                "planes": [{"label": "Video", "route_property": "input"}]},
    "polling": {"queries": ["query_routes"]},
    "responses": [
        {"match": r"OUT(\d)=(\d)", "child_set": [{"type": "output", "id": "$1", "state": {"input": "$2"}}]},
    ],
}


async def _fake_matrix():
    """Two outputs; Output 1 shows input 2, Output 2 input 1."""
    routes = {"1": "2", "2": "1"}

    async def handle(reader, writer):
        try:
            while True:
                line = (await reader.readuntil(b"\r")).decode().strip()
                if line.endswith("!") and "*" in line:
                    source, output = line[:-1].split("*")
                    routes[output] = source
                reply = "".join(f"OUT{o}={i}\r" for o, i in routes.items())
                writer.write(reply.encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1], routes


async def test_a_declared_route_goes_to_another_input_and_back():
    _DRIVER_REGISTRY["acme_auto"] = create_configurable_driver_class({**MATRIX, "id": "acme_auto"})
    server, port, routes = await _fake_matrix()
    try:
        session, run, commands = await _connected_when(port, "output.1.input")
        try:
            await commands.auto.start()
            await _until(lambda: commands.auto.status == DONE)
            assert _roles(commands) == [("try", "route"), ("put_back", "route")]
            tried, back = commands.trials
            assert tried.params == {"output": 1, "input": 1} and back.params == {"output": 1, "input": 2}
            assert [(e["state_key"], e["outcome"]) for e in tried.effects] == [("output.1.input", "confirmed")]
            assert routes == {"1": "2", "2": "1"}
            # A route has no declared sets; what it was expected to change is what the report counts.
            reason, any_confirmed = _commands_reason({"commands": commands.report_record()})
            assert any_confirmed and reason == {"held": True, "text": "Every command tried was confirmed (1)."}
        finally:
            await run.stop()
    finally:
        server.close()
        _DRIVER_REGISTRY.pop("acme_auto", None)
        get_traffic_recorder().clear()
