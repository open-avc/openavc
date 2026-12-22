"""A device's own protocol read row by row: the reading the runtime, the
device page's editor and the save doors share.

Platform tests with an invented device (``acme_widget``) and synthetic rows.
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from openavc.api import rest, ws
from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.engine import Engine
from openavc.core.own_protocol_edits import OwnProtocolRowError, device_rows
from openavc.core.project_diff import ProjectOrigin
from openavc.core.project_loader import (
    DeviceConfig,
    ProjectConfig,
    ProjectMeta,
    load_project,
    save_project,
)
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.inline_merge import own_rows
from openavc.drivers.inline_protocol import normalize_config_responses
from openavc.drivers.own_protocol_rows import rows_by_section
from openavc.drivers.pattern_fill import safe_substitute
from openavc.drivers.registry import register_driver, unregister_driver
from openavc.main import app
from openavc.transport.binary_helpers import encode_escape_sequences


def test_a_reply_rows_group_that_is_not_a_number_skips_that_row_and_never_raises(caplog):
    rows = [
        {"mode": "regex", "pattern": r"P(\d)", "group": "x", "state": "p"},
        {"mode": "contains", "text": "ON", "state": "power", "value": "on"},
    ]
    with caplog.at_level(logging.WARNING):
        out = normalize_config_responses(rows)
    assert out == [{"match": "ON", "mappings": [{"state": "power", "value": "on", "type": "string"}]}]
    assert "response 1" in caplog.text.lower()


# ── the case file: the server's reading of every row ──

CASES = json.loads((Path(__file__).parent / "fixtures" / "own_protocol_rows_cases.json").read_text())["cases"]


def _generic(transport: str) -> dict[str, Any]:
    """An invented driver that takes a protocol of the device's own."""
    return {
        "id": "acme_widget_generic", "name": "Acme Widget", "manufacturer": "Acme", "category": "utility",
        "transport": transport, "inline_protocol": True,
        "default_config": {"host": "", "port": 80 if transport == "http" else 23},
        "state_variables": {}, "commands": {}, "responses": [],
    }


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_server_reads_each_case_as_the_case_file_says(case):
    definition = _generic(case["transport"])
    settings = {**definition["default_config"], **case["config"]}
    assert rows_by_section(own_rows(definition, settings)) == case["rows"]


def test_the_case_file_saves_what_it_reads():
    """What the editor writes back with no row edited reads as the device's
    settings did: the 'saved' sections are rows the server reads the same."""
    for case in CASES:
        definition = _generic(case["transport"])
        before = own_rows(definition, {**definition["default_config"], **case["config"]})
        after = own_rows(definition, {**definition["default_config"], **case["saved"]})
        assert [r.problems for r in after] == [r.problems for r in before], case["name"]
        assert [(r.form, r.fields, r.kept) for r in after] == [(r.form, r.fields, r.kept) for r in before]


# ── the doors ──

ACME_GENERIC = _generic("tcp")
GOOD_REPLY = {"mode": "contains", "text": "PWR ON", "state": "power", "value": "on"}
NO_VARIABLE = {"mode": "contains", "text": "PWR OFF"}


def _seed_project() -> ProjectConfig:
    return ProjectConfig(
        project=ProjectMeta(id="proj1", name="Test Project"),
        devices=[
            # Saved before the rule, a reply row its device cannot use.
            DeviceConfig(id="held", driver="acme_widget_generic", name="Held",
                         config={"responses": [dict(GOOD_REPLY), dict(NO_VARIABLE)]}),
            DeviceConfig(id="gen", driver="acme_widget_generic", name="Generic",
                         config={"responses": [dict(GOOD_REPLY)]}),
        ],
        # A closed local port: each device is refused at once rather than waiting out a dial.
        connections={d: {"host": "127.0.0.1", "port": 1} for d in ("held", "gen")},
    )


@pytest.fixture
async def engine(tmp_path):
    register_driver(create_configurable_driver_class(copy.deepcopy(ACME_GENERIC)))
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
        unregister_driver(ACME_GENERIC["id"])


def _saved(engine, device_id: str) -> DeviceConfig:
    return next(d for d in load_project(engine.project_path).devices if d.id == device_id)


REFUSED_GEN = (
    "Device 'Generic' cannot use this row of its own protocol: Response 2 sets no variable. "
    "Correct or remove it, then save again."
)


async def test_the_device_route_refuses_a_row_the_edit_adds_naming_it(engine):
    response = TestClient(app).patch(
        "/api/devices/gen", json={"config": {"responses": [dict(GOOD_REPLY), dict(NO_VARIABLE)]}},
    )
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == REFUSED_GEN
    assert _saved(engine, "gen").config["responses"] == [GOOD_REPLY]


@pytest.mark.parametrize("responses", [
    [dict(GOOD_REPLY), dict(NO_VARIABLE), {**GOOD_REPLY, "text": "PWR STANDBY", "value": "standby"}],
    [{**GOOD_REPLY, "text": "PWR STANDBY", "value": "standby"}, dict(GOOD_REPLY), dict(NO_VARIABLE)],
], ids=["a_row_added_after_it", "a_row_added_before_it"])
async def test_a_row_the_device_already_holds_takes_every_other_edit(engine, responses):
    response = TestClient(app).patch("/api/devices/held", json={"config": {"responses": responses}})
    assert response.status_code == 200, response.text
    assert _saved(engine, "held").config["responses"] == responses


async def test_the_ais_device_tool_is_refused_in_the_same_words(engine):
    handler = AIToolHandler(MagicMock(), engine.devices, MagicMock())
    result = await handler._update_device(
        {"device_id": "gen", "config": {"responses": [dict(GOOD_REPLY), dict(NO_VARIABLE)]}},
    )
    assert result == {"error": REFUSED_GEN}
    result = await handler._add_device(
        {"id": "new", "name": "New", "driver": "acme_widget_generic", "config": {"commands": {"x": 5}}},
    )
    assert result == {"error": (
        "Device 'New' cannot use this row of its own protocol: Command 'x' is neither text to send "
        "nor a command's settings. Correct or remove it, then save again."
    )}


def _command_problems(command: Any, transport: str = "tcp") -> tuple[str, ...]:
    definition = _generic(transport)
    settings = {**definition["default_config"], "commands": {"vol": command}}
    (row,) = own_rows(definition, settings)
    return row.problems


@pytest.mark.parametrize("typed", ["{1}", "{2nd}", "{1:02d}", "{\u00e9t\u00e9}"])
def test_a_placeholder_no_name_can_carry_is_named_where_the_command_is_typed(typed):
    """It is sent as typed, braces included, so the device ignores the command."""
    said = (
        f"Command 'vol' sends {typed} as typed, so no value is filled in; to name the value, use only "
        "letters, digits and underscores, starting with a letter or underscore."
    )
    braces = "To send the braces themselves, type \\x7B for {."
    assert _command_problems({"label": "Volume", "send": f"VOL {typed}"}) == (f"{said} {braces}",)
    assert _command_problems(f"VOL {typed}") == (f"{said} {braces}",)
    assert _command_problems({"method": "GET", "path": f"/vol/{typed}"}, "http") == (said,)
    assert _command_problems({"method": "POST", "path": "/v", "body": f'{{"v": {typed}}}'}, "http") == (said,)


def test_every_misnamed_placeholder_is_listed_once():
    (problem,) = _command_problems({"send": "XPT {1},{2},{1}"})
    assert problem.startswith("Command 'vol' sends {1} and {2} as typed, so no value is filled in;")


@pytest.mark.parametrize("send", [
    "VOL {level}", "VOL {level:02d}", "VOL {_1}", "PWR ON", "X {} Y", "X \\x7B1}",
    "SET 1 NAME {Lead Vox}", "SET 1 NAME {Mic-1}", "GET {550e8400-e29b-41d4-a716-446655440000}",
])
def test_a_named_placeholder_and_a_protocols_own_braces_draw_nothing(send):
    """A protocol may put a name or an id in braces of its own, so only what a
    release before 0.41.0 would have asked a value for is named."""
    assert _command_problems({"send": send}) == ()


def test_a_json_body_draws_nothing():
    for body in ('{"level": 1}', '{"a": {"b": [1, 2]}}', '{"level": {level}}', '{1: 2}'):
        assert _command_problems({"method": "POST", "path": "/v", "body": body}, "http") == ()


def test_the_braces_can_be_sent_the_way_the_message_says():
    assert encode_escape_sequences(safe_substitute("X \\x7B1}", {"1": "no"})) == b"X {1}"


async def test_a_save_is_refused_it_and_a_project_that_holds_it_is_told(engine):
    def mutate(project):
        project.devices[1].config["commands"] = {"vol": {"send": "VOL {1}"}}

    with pytest.raises(OwnProtocolRowError, match=r"Command 'vol' sends \{1\} as typed"):
        await engine.apply_project_edit(mutate)

    project = _seed_project()
    mutate(project)
    await engine.apply_project(project, origin=ProjectOrigin.LOAD)
    (problem,) = engine.devices.get_device_info("gen")["own_protocol_problems"]
    assert problem.startswith("Command 'vol' sends {1} as typed")


async def test_every_edit_door_asks_it(engine):
    def mutate(project):
        project.devices[1].config["commands"] = {"poll_level": {"send": "LVL {n}", "poll": True}}

    with pytest.raises(OwnProtocolRowError, match="Command 'poll_level' is polled, but a poll has no value for"):
        await engine.apply_project_edit(mutate)


async def test_a_load_keeps_the_rows_and_the_device_page_lists_them(engine):
    project = _seed_project()
    project.devices[1].config["responses"].append({"mode": "regex", "pattern": "X(\\d)", "group": "two", "state": "x"})
    await engine.apply_project(project, origin=ProjectOrigin.LOAD)
    info = engine.devices.get_device_info("gen")
    assert info["own_protocol_problems"] == ["Response 2 names a capture group that is not a whole number."]
    assert engine.devices.get_device_info("held")["own_protocol_problems"] == ["Response 2 sets no variable."]
    # The rows the device can use still run.
    assert engine.devices._devices["gen"]._definition["responses"][-1]["match"] == "PWR\\ ON"


async def test_the_editor_reads_the_rows_from_the_server(engine):
    client = TestClient(app)
    saved = client.post("/api/devices/held/own-protocol", json={}).json()
    assert [r["form"] for r in saved["responses"]] == ["contains", "contains"]
    assert saved["problems"] == ["Response 2 sets no variable."]
    sent = client.post("/api/devices/held/own-protocol", json={"config": {"commands": {"x": 5}}}).json()
    assert sent["commands"][0]["problems"] == ["Command 'x' is neither text to send nor a command's settings."]
    assert sent["responses"] == [] and sent["problems"] == sent["commands"][0]["problems"]
    assert client.post("/api/devices/nope/own-protocol", json={}).status_code == 404


STARTERS = sorted(Path("openavc/templates").glob("*.avc"))


@pytest.mark.parametrize("starter", STARTERS, ids=[p.stem for p in STARTERS])
def test_every_starter_device_can_use_every_row_it_authors(starter):
    from openavc.drivers.driver_loader import load_driver_file

    project = json.loads(starter.read_text())
    for device in project["devices"]:
        path = Path("openavc/drivers/definitions") / f"{device['driver']}.avcdriver"
        if not path.exists():
            continue
        definition = load_driver_file(path)
        settings = {**(definition.get("default_config") or {}), **(device.get("config") or {})}
        assert [p for r in own_rows(definition, settings) for p in r.problems] == [], device["id"]


def test_a_device_on_a_driver_this_system_does_not_have_is_read_not_judged():
    rows = device_rows("acme_not_installed", {"responses": [{"mode": "regex", "pattern": "(", "state": "x"}]})
    assert [r.problems for r in rows] == [()]
