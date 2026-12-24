"""The placeholders the platform fills by itself, judged where each is filled.

A driver may write four names it never declares: ``{child_id}``, the child a
per-child query line reads, and the three push tokens. Each is filled in some
templates and in no other, and one written where nothing fills it goes to the
device as the text itself. Each test here runs the driver beside the check, so
what the check passes is what the device is sent. Where a driver is written
the name is refused; a door loading the driver only says so, since a driver
that carried one loaded before. An invented device (Acme) throughout.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.avcdriver_semantic import (
    check_driver_definition,
    validate_driver_definition,
)
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.unjudged_placeholders import unjudged_placeholder_issues

LEVEL = {"level": {"type": "integer", "label": "Level", "required": True}}


def _acme(**over: Any) -> dict[str, Any]:
    definition: dict[str, Any] = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "manufacturer": "Acme",
        "category": "utility",
        "version": "1.0.0",
        "transport": "tcp",
        "delimiter": "\r",
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "child_entity_types": {
            "output": {
                "label": "Output",
                "id_format": {"type": "integer", "min": 1, "max": 8},
                "instances": {"count": 2},
                "state_variables": {"gain": {"type": "integer", "label": "Gain"}},
            },
        },
        "commands": {"noop": {"send": "NOOP\r"}},
        "responses": [{"match": r"^PWR(\d)$", "set": {"power": "$1"}}],
    }
    definition.update(over)
    return definition


def _command(**fields: Any) -> dict[str, Any]:
    return _acme(commands={"set_level": {"label": "Set Level", "params": LEVEL, **fields}})


def _refused(definition: dict[str, Any], name: str) -> list[str]:
    said = [m for m in validate_driver_definition(definition, strict=True)]
    assert all(f"'{{{name}}}' resolves to nothing" in m for m in said), said
    return said


def _started(definition: dict[str, Any]) -> Any:
    cls = create_configurable_driver_class(definition)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    drv = cls("acme1", {"host": "127.0.0.1", "port": 23}, state, events)
    drv._register_declared_children()
    drv.transport = AsyncMock(connected=True)
    return drv


async def _polled(definition: dict[str, Any]) -> list[bytes]:
    drv = _started(definition)
    for entry in definition["polling"]["queries"]:
        for line in drv._expand_query(entry):
            await drv._dispatch_query(line)
    return [call.args[0] for call in drv.transport.send.await_args_list]


# --- the child a per-child line reads ----------------------------------------


async def test_a_command_never_fills_the_child_id_and_is_refused_for_it():
    definition = _command(send="G{child_id} {level}\r")
    assert _started(definition).build_wire("set_level", {"level": 5}) == b"G{child_id} 5\r"
    assert _refused(definition, "child_id") == [
        "commands.set_level.send: '{child_id}' resolves to nothing. It names no parameter "
        "of this command and no config field, so it would be sent to the device as written"
    ]


def test_a_command_that_declares_the_child_id_fills_it():
    params = {
        **LEVEL,
        "child_id": {"type": "child_id", "child_type": "output", "label": "Output", "required": True},
    }
    definition = _command(send="G{child_id} {level}\r", params=params)
    assert _refused(definition, "child_id") == []
    wire = _started(definition).build_wire("set_level", {"level": 5, "child_id": 2})
    assert wire == b"G2 5\r"


def test_a_child_id_parameter_the_send_names_is_one_the_command_needs():
    """Left out by the caller it went out as the text itself; it is asked for
    like any other parameter the send names."""
    params = {"child_id": {"type": "child_id", "child_type": "output", "label": "Output"}}
    cls = create_configurable_driver_class(
        _acme(commands={"mute": {"send": "M{child_id}\r", "params": params}})
    )
    assert cls.DRIVER_INFO["commands"]["mute"]["params"]["child_id"]["required"] is True


def test_a_command_with_no_parameters_that_names_the_child_id_is_said():
    definition = _acme(commands={"mute": {"send": "M{child_id}\r"}})
    assert [i["message"] for i in unjudged_placeholder_issues(definition)] == [
        'Command "mute" references {child_id} but no parameter or config field of that name '
        "is declared."
    ]


async def test_a_line_sent_once_never_fills_the_child_id_and_is_refused_for_it():
    definition = _acme(polling={"queries": ["GAIN? {child_id}\r"]})
    assert await _polled(definition) == [b"GAIN? {child_id}\r"]
    assert len(_refused(definition, "child_id")) == 1


async def test_a_per_child_line_fills_it():
    definition = _acme(
        polling={"queries": [{"each_child": "output", "send": "GAIN? {child_id}\r"}]},
        on_connect=[{"each_child": "output", "send": "SUB {child_id:02d}\r"}],
    )
    assert await _polled(definition) == [b"GAIN? 1\r", b"GAIN? 2\r"]
    assert _refused(definition, "child_id") == []


def test_a_follow_up_fills_it_with_the_child_its_rule_writes():
    definition = _acme(responses=[{
        "match": r"^BACK(\d)$",
        "child_set": [{"type": "output", "id": "$1", "state": {"online": True}}],
        "then_query": ["GAIN? {child_id}\r"],
    }])
    assert _refused(definition, "child_id") == []


@pytest.mark.parametrize("over", [
    {"on_connect": ["SUB {child_id}\r"]},
    {"responses": [{"match": r"^PWR{child_id} (\d)$", "set": {"power": "$1"}}]},
    {"device_settings": {"trim": {
        "type": "integer", "label": "Trim", "state_key": "power",
        "write": {"send": "T{child_id} {value}\r"},
    }}},
], ids=["on_connect", "match", "setting write"])
def test_every_other_place_that_never_fills_it_is_refused(over):
    assert len(_refused(_acme(**over), "child_id")) == 1


# --- the push tokens -----------------------------------------------------------


@pytest.mark.parametrize("token", ["push_callback_url", "push_session"])
async def test_a_query_line_never_fills_a_push_token_a_command_does(token):
    """A registration command is what carries the callback address or the
    session's id: a line of the poll is filled from the config alone."""
    definition = _acme(polling={"queries": [f"REG {{{token}}}\r"]})
    assert await _polled(definition) == [f"REG {{{token}}}\r".encode()]
    assert len(_refused(definition, token)) == 1
    assert _refused(_command(send=f"REG {{{token}}} {{level}}\r"), token) == []


async def test_the_listener_s_port_is_config_once_it_is_open_so_any_line_fills_it():
    definition = _acme(polling={"queries": ["REG {listener_port}\r"]})
    drv = _started(definition)
    drv.config["listener_port"] = 4100
    await drv._dispatch_query("REG {listener_port}\r")
    drv.transport.send.assert_awaited_once_with(b"REG 4100\r")
    assert _refused(definition, "listener_port") == []


# --- where a driver is loaded ----------------------------------------------------


@pytest.mark.parametrize("over", [
    {"commands": {"set_level": {"send": "G{child_id} {level}\r", "params": LEVEL}}},
    {"commands": {"wake": {"params": LEVEL, "udp": {"payload": "W{level}", "port": "{child_id}"}}}},
    {"polling": {"queries": ["GAIN? {child_id}\r"]}},
    {"polling": {"queries": ["REG {push_session}\r"]}},
    {"responses": [{"match": r"^PWR{child_id} (\d)$", "set": {"power": "$1"}}]},
], ids=["command", "udp port", "poll line", "push token in a poll line", "match"])
def test_a_driver_that_loaded_with_one_still_loads_and_says_so(over):
    definition = _acme(**over)
    verdict = check_driver_definition(definition)
    assert verdict.errors == []
    assert verdict.notices == validate_driver_definition(definition, strict=True)
    assert len(verdict.notices) == 1


def test_a_name_nothing_ever_fills_is_still_refused_at_load():
    definition = _command(send="G{lvel}\r")
    assert check_driver_definition(definition).errors == [
        "commands.set_level.send: '{lvel}' resolves to nothing (did you mean 'level'?). It names "
        "no parameter of this command and no config field, so it would be sent to the device "
        "as written"
    ]
