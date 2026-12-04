"""An IR code's rule: its shape in the driver contract, the one reading of
a code's repeat, and every door that reads a code.

A repeat is a whole number from 1 to 50. The runtime reads any other value
as the nearest the rule allows, a fraction rounded down, and the device page
says so; an edit that adds such a code, or one with no code to send, is
refused naming it; a project that already holds one keeps running. A
driver's file is held to the contract's shape for an ``ir:`` block and a
shipped code, and a driver that rides a bridge (``transport: bridge``)
declares nothing that needs a connection of its own.

Platform tests with invented devices (``acme_ir``, ``acme_bridge_widget``)
and synthetic Pronto text.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import openavc.api._engine as engine_mod
from openavc.api import rest, ws
from openavc.api.routes import devices as devices_routes
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core import bridge_binding as route
from openavc.core.bridge_binding import ROUTE_KEY
from openavc.core.engine import Engine
from openavc.core.event_bus import EventBus
from openavc.core.own_protocol_edits import OwnProtocolRowError
from openavc.core.project_diff import ProjectOrigin
from openavc.core.project_loader import DeviceConfig, ProjectConfig, ProjectMeta, load_project, save_project
from openavc.core.state_store import StateStore
from openavc.drivers.avcdriver_semantic import check_driver_definition, validate_driver_warnings
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.inline_merge import own_rows
from openavc.drivers.inline_protocol import normalize_ir_codes
from openavc.drivers.ir_code import IR_REPEAT_MAX, IR_REPEAT_MIN, ir_repeat, ir_repeat_problem
from openavc.drivers.own_protocol_rows import rows_by_section
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.main import app

PRONTO = "0000 006D 0000 0001 0060 0018"
LEFT_OUT = object()


# ── the reading of a repeat ──

@pytest.mark.parametrize(("written", "read", "said"), [
    (LEFT_OUT, 1, None),
    (None, 1, None),
    (1, 1, None),
    (50, 50, None),
    (3.0, 3, None),
    ("3", 3, None),
    (2.5, 2, "has a repeat of 2.5, but a repeat is a whole number from 1 to 50, so it is read as 2"),
    (2.99, 2, "has a repeat of 2.99, but a repeat is a whole number from 1 to 50, so it is read as 2"),
    (0, 1, "has a repeat of 0, but a repeat is a whole number from 1 to 50, so it is read as 1"),
    (-3, 1, "has a repeat of -3, but a repeat is a whole number from 1 to 50, so it is read as 1"),
    (80, 50, "has a repeat of 80, but a repeat is a whole number from 1 to 50, so it is read as 50"),
    ("2.5", 2, 'has a repeat of "2.5", but a repeat is a whole number from 1 to 50, so it is read as 2'),
    ("a", 1, 'has a repeat of "a", but a repeat is a whole number from 1 to 50, so it is read as 1'),
    (True, 1, "has a repeat of true, but a repeat is a whole number from 1 to 50, so it is read as 1"),
    (float("nan"), 1, "has a repeat of nan, but a repeat is a whole number from 1 to 50, so it is read as 1"),
    (float("inf"), 1, "has a repeat of inf, but a repeat is a whole number from 1 to 50, so it is read as 1"),
    ([2], 1, "has a repeat of [2], but a repeat is a whole number from 1 to 50, so it is read as 1"),
], ids=lambda v: "left_out" if v is LEFT_OUT else repr(v))
def test_a_repeat_is_read_by_the_one_rule(written, read, said):
    raw = None if written is LEFT_OUT else written
    assert ir_repeat(raw) == read
    assert ir_repeat_problem(raw) == said


def test_the_range_is_the_contracts():
    assert (IR_REPEAT_MIN, IR_REPEAT_MAX) == (1, 50)


@pytest.mark.parametrize(("written", "sent"), [(2.5, 2), (80, 50), (0, 1), (1e999, 1), ("4", 4)])
def test_the_runtime_sends_a_repeat_as_the_rule_reads_it(written, sent, caplog):
    with caplog.at_level(logging.WARNING):
        commands = normalize_ir_codes({"vol_up": {"pronto": PRONTO, "repeat": written}})
    assert commands["vol_up"]["ir"] == {"pronto": PRONTO, "repeat": sent}


# ── a device's IR codes on the running driver ──

def _acme_ir(default_codes: dict[str, Any] | None = None) -> dict[str, Any]:
    """An invented IR driver: the ir_codes opt-in, riding a bridge."""
    return {
        "id": "acme_ir", "name": "Acme IR", "manufacturer": "Acme", "category": "display",
        "transport": "bridge", "ir_codes": True,
        "default_config": {"ir_codes": default_codes or {}},
        "commands": {}, "state_variables": {},
    }


def _bound(codes: dict[str, Any]) -> dict[str, Any]:
    return {
        "transport": "bridge", "bridge": "b1", "bridge_port": "ir:1", ROUTE_KEY: route.EMITTER,
        "ir_codes": codes,
    }


CASES = json.loads((Path(__file__).parent / "fixtures" / "ir_code_rows_cases.json").read_text())["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_server_reads_each_code_as_the_case_file_says(case):
    answer = rows_by_section(own_rows(_acme_ir(), case["config"]))
    assert answer["ir_codes"] == case["rows"]
    assert answer["problems"] == case["problems"]


def test_the_case_file_saves_what_it_reads():
    """What the editor writes back with no row edited reads as the device's
    settings did."""
    for case in CASES:
        before = own_rows(_acme_ir(), case["config"])
        after = own_rows(_acme_ir(), {"ir_codes": case["saved"]})
        assert [(r.key, r.form, r.fields, r.kept, r.problems) for r in after] == [
            (r.key, r.form, r.fields, r.kept, r.problems) for r in before
        ], case["name"]


def test_a_device_sends_a_repeat_above_the_range_as_its_top():
    cls = create_configurable_driver_class(_acme_ir())
    dev = cls("tv1", _bound({"vol_up": {"pronto": PRONTO, "repeat": 80}}), StateStore(), EventBus())
    calls: list[tuple] = []

    async def router(bridge_id, port_id, kind, payload):
        calls.append((bridge_id, port_id, kind, payload))
        return "ok"

    dev._bridge_router = router
    assert asyncio.run(dev.send_command("vol_up")) == "ok"
    assert calls == [("b1", "ir:1", "ir", {"pronto": PRONTO, "repeat": 50})]
    assert dev.own_protocol_problems == (
        "IR code 'vol_up' has a repeat of 80, but a repeat is a whole number from 1 to 50, so it is read as 50.",
    )


def test_a_code_with_no_code_to_send_is_listed_and_the_rest_still_run():
    cls = create_configurable_driver_class(_acme_ir())
    dev = cls("tv1", _bound({
        "power": {"pronto": PRONTO},
        "mute": {"label": "Mute"},
        "odd": "0000 006D",
    }), StateStore(), EventBus())
    assert set(dev.DRIVER_INFO["commands"]) == {"power"}
    assert dev.own_protocol_problems == (
        "IR code 'mute' has no code to send; learn or paste its code, or remove it.",
        "IR code 'odd' is not a code's settings (its label, code and repeat).",
    )


def test_a_files_ir_command_sends_its_repeat_as_the_rule_reads_it():
    definition = _acme_ir()
    definition["commands"] = {"power": {"label": "Power", "ir": {"pronto": PRONTO, "repeat": 80}}}
    cls = create_configurable_driver_class(definition)
    dev = cls("tv1", _bound({}), StateStore(), EventBus())
    calls: list[tuple] = []

    async def router(bridge_id, port_id, kind, payload):
        calls.append(payload)
        return "ok"

    dev._bridge_router = router
    asyncio.run(dev.send_command("power"))
    assert calls == [{"pronto": PRONTO, "repeat": 50}]


# ── the contract and the checker ──

def _messages(verdict) -> list[tuple[str, str]]:
    return list(zip(verdict.errors.tags, verdict.errors))


def _notices(verdict) -> list[tuple[str, str]]:
    return list(zip(verdict.notices.tags, verdict.notices))


def test_a_files_ir_command_is_a_command_form_the_contract_declares():
    definition = _acme_ir()
    definition["commands"] = {"power": {"label": "Power", "ir": {"pronto": PRONTO, "repeat": 2}}}
    assert list(check_driver_definition(definition, strict=True).errors) == []


def test_a_files_ir_command_is_held_to_the_shape():
    definition = _acme_ir()
    definition["commands"] = {
        "power": {"label": "Power", "ir": {"pronto": PRONTO, "repeat": 2.5}},
        "mute": {"label": "Mute", "ir": {"repeat": 1}},
    }
    said = [
        ("commands.mute.ir", "commands.mute.ir: missing required 'pronto'"),
        ("commands.power.ir.repeat", "commands.power.ir.repeat: must be a whole number from 1 to 50, not 2.5"),
    ]
    assert _messages(check_driver_definition(definition, strict=True)) == said
    # A door that loads the driver names them and still loads it.
    loaded = check_driver_definition(definition)
    assert list(loaded.errors) == [] and _notices(loaded) == said


def test_a_drivers_shipped_codes_are_held_to_the_shape():
    definition = _acme_ir({
        "power": {"label": "Power", "pronto": PRONTO, "repeat": 80},
        "mute": {"label": "Mute"},
        "input": {"label": "Input", "pronto": " "},
    })
    assert _messages(check_driver_definition(definition, strict=True)) == [
        ("default_config.ir_codes.mute", "default_config.ir_codes.mute: missing required 'pronto'"),
        ("default_config.ir_codes.power.repeat",
         "default_config.ir_codes.power.repeat: must be a whole number from 1 to 50, not 80"),
        ("default_config.ir_codes.input.pronto",
         "default_config.ir_codes.input.pronto: is empty; write the code as Pronto hex, or remove it"),
    ]


def test_a_bridge_driver_declares_nothing_that_needs_a_connection_of_its_own():
    definition = _acme_ir()
    definition["id"] = "acme_bridge_widget"
    definition["commands"] = {
        "power": {"label": "Power", "ir": {"pronto": PRONTO}},
        "status": {"label": "Status", "send": "STATUS?"},
    }
    definition["polling"] = {"queries": ["STATUS?"]}
    strict = _messages(check_driver_definition(definition, strict=True))
    assert strict == [
        ("commands.status", (
            "commands.status: a driver on the 'bridge' transport has no connection of its own, "
            "so a command sends an 'ir' code or a 'udp' datagram, not a 'send' line"
        )),
        ("polling.queries", (
            "polling.queries: a driver on the 'bridge' transport has no connection of its own "
            "to poll over; remove the queries"
        )),
    ], strict
    loaded = check_driver_definition(definition)
    assert list(loaded.errors) == [] and [t for t, _ in _notices(loaded)] == ["commands.status", "polling.queries"]


def test_an_ir_code_set_driver_on_a_transport_of_its_own_is_warned():
    definition = _acme_ir()
    definition["transport"] = "tcp"
    definition["default_config"]["host"] = ""
    warnings = validate_driver_warnings(definition)
    assert list(zip(warnings.tags, warnings)) == [("ir_codes", (
        "An IR code-set device (ir_codes: true) emits through an IR bridge port and has no "
        "address of its own. Set the transport to bridge so it is added from a bridge's IR port."
    ))]
    assert list(validate_driver_warnings(_acme_ir())) == []


# ── the doors ──

ACME_IR = _acme_ir({"input": {"label": "Input", "pronto": PRONTO, "repeat": 0}})
GOOD = {"label": "Power", "pronto": PRONTO, "repeat": 1}
TOO_MANY = {"label": "Volume Up", "pronto": PRONTO, "repeat": 80}


def _seed_project() -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="proj1", name="Test Project"),
        devices=[
            # Saved before the rule: a code the rule reads as 50.
            DeviceConfig(id="held", driver="acme_ir", name="Held",
                         config={"ir_codes": {"power": dict(GOOD), "vol_up": dict(TOO_MANY)}}),
            DeviceConfig(id="tv", driver="acme_ir", name="TV", config={"ir_codes": {"power": dict(GOOD)}}),
        ],
        connections={},
    )


@pytest.fixture
async def engine(tmp_path):
    register_driver(create_configurable_driver_class(copy.deepcopy(ACME_IR)))
    engine = Engine(str(tmp_path / "project.avc"))
    engine.project = _seed_project()
    save_project(engine.project_path, engine.project)
    for device in engine.project.devices:
        await engine.devices.add_device(engine.resolved_device_config(device))
    rest.set_engine(engine)
    ws.set_engine(engine)
    try:
        yield engine
    finally:
        await engine.devices.disconnect_all()
        rest.set_engine(None)
        ws.set_engine(None)
        unregister_driver(ACME_IR["id"])


def _saved(engine, device_id: str) -> DeviceConfig:
    return next(d for d in load_project(engine.project_path).devices if d.id == device_id)


SHIPPED = "IR code 'input' has a repeat of 0, but a repeat is a whole number from 1 to 50, so it is read as 1."
HELD = "IR code 'vol_up' has a repeat of 80, but a repeat is a whole number from 1 to 50, so it is read as 50."


async def test_the_ais_device_tool_is_refused_a_code_naming_it(engine):
    handler = AIToolHandler(MagicMock(), engine.devices, MagicMock())
    result = await handler._update_device(
        {"device_id": "tv", "config": {"ir_codes": {"power": dict(GOOD), "vol_up": dict(TOO_MANY)}}},
    )
    assert result == {"error": (
        "Device 'TV' cannot use this row of its own protocol: IR code 'vol_up' has a repeat of 80, but a "
        "repeat is a whole number from 1 to 50, so it is read as 50. Correct or remove it, then save again."
    )}
    result = await handler._update_device(
        {"device_id": "tv", "config": {"ir_codes": {"power": dict(GOOD), "mute": {"label": "Mute"}}}},
    )
    assert "IR code 'mute' has no code to send" in result["error"]
    assert _saved(engine, "tv").config["ir_codes"] == {"power": GOOD}


async def test_the_device_route_refuses_it_the_same_way(engine):
    response = TestClient(app).patch(
        "/api/devices/tv", json={"config": {"ir_codes": {"power": {**GOOD, "repeat": 2.5}}}},
    )
    assert response.status_code == 422, response.text
    assert "IR code 'power' has a repeat of 2.5" in response.json()["detail"]


async def test_a_code_the_device_already_holds_takes_every_other_edit(engine):
    codes = {"power": dict(GOOD), "vol_up": dict(TOO_MANY), "mute": {**GOOD, "label": "Mute"}}
    response = TestClient(app).patch("/api/devices/held", json={"config": {"ir_codes": codes}})
    assert response.status_code == 200, response.text
    assert _saved(engine, "held").config["ir_codes"] == codes


async def test_a_code_the_driver_ships_is_never_the_edits(engine):
    """The driver's own shipped code is listed on every device of it, and no
    edit to a device's own codes is refused for it."""
    response = TestClient(app).patch(
        "/api/devices/tv", json={"config": {"ir_codes": {"power": dict(GOOD), "mute": {**GOOD, "label": "Mute"}}}},
    )
    assert response.status_code == 200, response.text
    assert engine.devices.get_device_info("tv")["own_protocol_problems"] == [SHIPPED]


async def test_every_edit_door_asks_it(engine):
    def mutate(project):
        project.devices[1].config["ir_codes"] = {"power": {**GOOD, "repeat": -1}}

    with pytest.raises(OwnProtocolRowError, match="IR code 'power' has a repeat of -1"):
        await engine.apply_project_edit(mutate)


async def test_a_load_keeps_the_codes_and_the_device_page_lists_them(engine):
    project = _seed_project()
    project.devices[1].config["ir_codes"]["mute"] = {"label": "Mute"}
    await engine.apply_project(project, origin=ProjectOrigin.LOAD)
    assert engine.devices.get_device_info("held")["own_protocol_problems"] == [SHIPPED, HELD]
    assert engine.devices.get_device_info("tv")["own_protocol_problems"] == [
        SHIPPED, "IR code 'mute' has no code to send; learn or paste its code, or remove it.",
    ]
    assert engine.devices._devices["held"]._definition["commands"]["vol_up"]["ir"]["repeat"] == 50


async def test_the_editor_reads_the_devices_own_codes_from_the_server(engine):
    """The device's own codes, judged as the running driver reads them; a
    code only its driver ships is not the device's to edit."""
    client = TestClient(app)
    held = client.post("/api/devices/held/own-protocol", json={}).json()
    rows = {row["key"]: row for row in held["ir_codes"]}
    assert list(rows) == ["power", "vol_up"]
    assert held["problems"] == [HELD]
    assert rows["vol_up"] == {
        "key": "vol_up", "written": TOO_MANY, "form": "ir_code",
        "fields": {"label": "Volume Up", "pronto": PRONTO, "repeat": 50}, "kept": {},
        "problems": [HELD],
    }
    sent = client.post(
        "/api/devices/tv/own-protocol",
        json={"config": {"ir_codes": {"PowerOn": {"pronto": PRONTO, "note": "front"}}}},
    ).json()
    assert [row["key"] for row in sent["ir_codes"]] == ["PowerOn"]
    assert sent["ir_codes"][0]["fields"] == {"label": "PowerOn", "pronto": PRONTO, "repeat": 1}
    assert sent["ir_codes"][0]["kept"] == {"note": "front"}


# ── the bridge's IR test ──

class _Bridge:
    is_bridge = True
    _connected = True

    def __init__(self):
        self.emitted: list[tuple] = []

    async def bridge_emit(self, port, kind, payload):
        self.emitted.append((port, kind, payload))
        return {"port": port}


class _Devices:
    def __init__(self, drivers):
        self._d = drivers

    def get_driver(self, device_id):
        return self._d.get(device_id)


@pytest.fixture
def emit_client():
    bridge = _Bridge()
    engine = MagicMock()
    engine.devices = _Devices({"b1": bridge})
    previous = engine_mod._engine
    engine_mod._engine = engine
    test_app = FastAPI()
    test_app.include_router(devices_routes.router, prefix="/api")
    try:
        yield TestClient(test_app), bridge
    finally:
        engine_mod._engine = previous


@pytest.mark.parametrize("repeat", [0, -3, 51, 2.5, True, "a"])
def test_the_bridges_ir_test_takes_a_repeat_only_by_the_rule(emit_client, repeat):
    client, bridge = emit_client
    response = client.post("/api/devices/b1/ir-emit", json={"port": "ir:1", "pronto": PRONTO, "repeat": repeat})
    assert response.status_code == 422, response.text
    assert bridge.emitted == []


def test_the_bridges_ir_test_sends_a_repeat_in_the_range(emit_client):
    client, bridge = emit_client
    response = client.post("/api/devices/b1/ir-emit", json={"port": "ir:1", "pronto": PRONTO, "repeat": 50})
    assert response.status_code == 200, response.text
    assert bridge.emitted == [("ir:1", "ir", {"pronto": PRONTO, "repeat": 50})]
