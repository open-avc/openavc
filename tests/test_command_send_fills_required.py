"""A parameter a command's send fills, with no default, is one it cannot go
without.

A YAML command whose send names ``{level}`` and whose ``level`` declared
neither ``required: true`` nor a ``default`` counted as optional everywhere.
Sent without it, the line went to the device with the placeholder in it
(``VOL {level}``) and the send answered True; on OSC the typed argument raised
a bare ``ValueError`` from the encoder. Every gate called the command
"sendable without asking", so nothing asked.

Pinned here: such a parameter counts as required in the ``DRIVER_INFO`` every
reader asks (the runtime gate, the dispatch gate, the macro lint and the
command model alike), the file's own declaration is left as written, the
checker asks the author to say so, and a parameter something else fills
stays optional.

Every device, driver and command below is invented.
"""

from __future__ import annotations

import copy
from unittest.mock import MagicMock

import pytest

from openavc.core.command_gates import validate_command_params
from openavc.core.command_params import missing_params
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.avcdriver_semantic import validate_driver_issues
from openavc.drivers.base import CommandParamError
from openavc.drivers.command_model import read_command
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.driver_loader import validate_driver_definition
from openavc.drivers.needed_params import needed_unmarked

ACME_WIDGET = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "version": "1.0.0",
    "transport": "tcp",
    "delimiter": "\r",
    "config_schema": {"zone": {"type": "integer", "label": "Zone"}},
    "default_config": {"zone": 1},
    "state_variables": {},
    "commands": {
        "set_volume": {
            "label": "Set Volume",
            "send": "VOL {level}\r",
            "params": {"level": {"type": "integer", "label": "Level", "min": 0, "max": 100}},
        },
        "set_name": {
            "label": "Set Name",
            "send": "NAME {name}\r",
            "params": {"name": {"type": "string", "label": "Name"}},
        },
        "step_up": {
            "label": "Step Up",
            "send": "UP {step}\r",
            "params": {"step": {"type": "integer", "label": "Step", "default": 1}},
        },
        "zone_mute": {
            "label": "Zone Mute",
            "send": "MUTE {zone}\r",
            "params": {"zone": {"type": "integer", "label": "Zone"}},
        },
        "recall": {
            "label": "Recall",
            "send": "RECALL\r",
            "params": {"fade": {"type": "number", "label": "Fade"}},
        },
        "said_optional": {
            "label": "Said Optional",
            "send": "SRC {source}\r",
            "params": {"source": {"type": "integer", "label": "Source", "required": False}},
        },
        "read_zone": {
            "label": "Read Zone",
            "send": "ZONE\r",
            "read_back": "ZONE? {which}\r",
            "params": {"which": {"type": "integer", "label": "Which"}},
        },
    },
}

ACME_DESK = {
    "id": "acme_desk",
    "name": "Acme Desk",
    "manufacturer": "Acme",
    "category": "audio",
    "version": "1.0.0",
    "transport": "osc",
    "default_config": {},
    "state_variables": {},
    "commands": {
        "recall_scene": {
            "label": "Recall Scene",
            "address": "/scene/recall",
            "args": [{"type": "i", "value": "{scene}"}],
            "params": {"scene": {"type": "integer", "label": "Scene", "min": 0, "max": 99}},
        },
        "set_bus": {
            "label": "Set Bus",
            "address": "/bus/{bus:02d}/level",
            "args": [{"type": "f", "value": "0.5"}],
            "params": {"bus": {"type": "integer", "label": "Bus"}},
        },
    },
}


class _Transport:
    connected = True

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    async def send(self, data: bytes) -> None:
        self.sent.append(data)


def _driver(definition=ACME_WIDGET):
    assert validate_driver_definition(definition) == []
    cls = create_configurable_driver_class(definition)
    driver = cls("widget_1", {"host": "127.0.0.1", "port": 4000}, StateStore(), EventBus())
    driver.transport = _Transport()
    return driver


def _params(driver, command):
    return driver.DRIVER_INFO["commands"][command]["params"]


# --- A send left without its value ---------------------------------------------


@pytest.mark.asyncio
async def test_a_text_send_left_without_its_value_is_refused_and_nothing_goes_out():
    driver = _driver()
    with pytest.raises(CommandParamError) as refused:
        await driver.send_command("set_volume", {})
    assert str(refused.value) == "Set Volume: Level is required."
    assert refused.value.param == "level"
    assert driver.transport.sent == []


@pytest.mark.asyncio
async def test_an_osc_argument_left_without_its_value_is_refused_by_name():
    driver = _driver(ACME_DESK)
    with pytest.raises(CommandParamError) as refused:
        await driver.send_command("recall_scene", {})
    assert str(refused.value) == "Recall Scene: Scene is required."


@pytest.mark.asyncio
async def test_a_value_supplied_still_goes_out():
    driver = _driver()
    await driver.send_command("set_volume", {"level": 40})
    assert driver.transport.sent == [b"VOL 40\r"]


# --- Every reader asks the same answer -----------------------------------------


def test_driver_info_marks_it_required_and_the_file_is_left_as_written():
    written = copy.deepcopy(ACME_WIDGET)
    driver = _driver(written)
    assert _params(driver, "set_volume")["level"]["required"] is True
    assert written == ACME_WIDGET


def test_an_osc_address_placeholder_counts_too():
    driver = _driver(ACME_DESK)
    assert _params(driver, "set_bus")["bus"]["required"] is True


def test_a_read_back_query_placeholder_counts_too():
    driver = _driver()
    assert _params(driver, "read_zone")["which"]["required"] is True


def test_a_udp_payload_placeholder_counts_too():
    definition = copy.deepcopy(ACME_WIDGET)
    definition["commands"]["wake"] = {
        "label": "Wake",
        "udp": {"payload": "WAKE {mac}", "port": 9},
        "params": {"mac": {"type": "string", "label": "MAC"}},
    }
    cls = create_configurable_driver_class(definition)
    assert cls.DRIVER_INFO["commands"]["wake"]["params"]["mac"]["required"] is True


def test_required_false_does_not_make_a_sent_placeholder_optional():
    driver = _driver()
    assert _params(driver, "said_optional")["source"]["required"] is True


def test_the_command_model_no_longer_calls_it_sendable_without_asking():
    driver = _driver()
    reading = read_command("set_volume", driver.DRIVER_INFO["commands"]["set_volume"])
    assert reading.needs_input is True
    assert reading.sendable_without_asking is False


def test_the_dispatch_gate_refuses_it():
    driver = _driver()
    with pytest.raises(CommandParamError, match="Set Volume: Level is required."):
        validate_command_params(driver, "set_volume", {})


def test_the_static_gates_name_it():
    devices = MagicMock()
    devices.get_driver.side_effect = lambda device_id: _driver() if device_id == "widget_1" else None
    action = {"action": "device.command", "device": "widget_1", "command": "set_volume", "params": {}}
    assert missing_params(action, devices=devices) == ["level"]


def test_a_device_authored_command_asks_for_its_placeholder():
    """A device's own command (the friendly editor's ``VOL {level}``) declares
    a text parameter for each placeholder; that one is needed too."""
    cls = create_configurable_driver_class(copy.deepcopy(ACME_WIDGET))
    driver = cls(
        "widget_1",
        {"host": "127.0.0.1", "port": 4000, "commands": {"gain": "GAIN {amount}\r"}},
        StateStore(), EventBus(),
    )
    assert driver.DRIVER_INFO["commands"]["gain"]["params"]["amount"]["required"] is True


# --- What stays optional -------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "param"),
    [
        pytest.param("step_up", "step", id="a default fills it"),
        pytest.param("zone_mute", "zone", id="a config field of its name fills it"),
        pytest.param("recall", "fade", id="no template names it"),
    ],
)
def test_a_parameter_something_else_fills_stays_optional(command, param):
    driver = _driver()
    assert "required" not in _params(driver, command)[param]


@pytest.mark.asyncio
async def test_a_blank_on_free_text_is_still_a_value():
    driver = _driver()
    await driver.send_command("set_name", {"name": ""})
    assert driver.transport.sent == [b"NAME \r"]


def test_a_command_nothing_needs_marking_keeps_its_declared_mapping():
    definition = copy.deepcopy(ACME_WIDGET)
    cls = create_configurable_driver_class(definition)
    assert cls.DRIVER_INFO["commands"]["step_up"]["params"] is definition["commands"]["step_up"]["params"]


# --- The author is told --------------------------------------------------------


def test_the_checker_asks_the_author_to_say_it_is_required():
    issues = validate_driver_issues(copy.deepcopy(ACME_WIDGET))
    asked = [i for i in issues if "a send that leaves it out is refused" in i["message"]]
    assert [(i["severity"], i["path"]) for i in asked] == [
        ("warning", "commands.set_volume.params.level"),
        ("warning", "commands.set_name.params.name"),
        ("warning", "commands.said_optional.params.source"),
        ("warning", "commands.read_zone.params.which"),
    ]
    assert asked[0]["message"] == (
        "Command 'set_volume' sends parameter 'level', which has no default, so "
        "a send that leaves it out is refused. Say required: true, or give it a "
        "default."
    )


def test_the_checker_is_quiet_once_the_file_says_so():
    definition = copy.deepcopy(ACME_WIDGET)
    for cmd in definition["commands"].values():
        for pdef in cmd["params"].values():
            if "default" not in pdef:
                pdef["required"] = True
    assert needed_unmarked(definition) == []
    assert not [
        i for i in validate_driver_issues(definition)
        if "a send that leaves it out is refused" in i["message"]
    ]


# --- A query line runs a command with no values of its own -------------------


def _polled(command: dict) -> dict:
    definition = copy.deepcopy(ACME_WIDGET)
    definition["commands"]["read_level"] = command
    definition["polling"] = {"queries": ["read_level"]}
    return definition


def test_a_poll_that_runs_a_command_it_cannot_fill_is_named():
    definition = _polled({
        "label": "Read Level",
        "send": "LVL? {channel}\r",
        "params": {"channel": {"type": "integer", "label": "Channel", "required": True}},
    })
    asked = [i for i in validate_driver_issues(definition) if "a query line passes no values" in i["message"]]
    assert [(i["severity"], i["path"], i["message"]) for i in asked] == [(
        "warning",
        "polling.queries[0]",
        "polling.queries[0] runs command 'read_level', which requires 'channel', so it is "
        "refused every time this line is sent: a query line passes no values. Give it a "
        "default, or send a line of its own here.",
    )]


def test_a_poll_whose_command_fills_itself_is_quiet():
    definition = _polled({
        "label": "Read Level",
        "send": "LVL? {channel}\r",
        "params": {"channel": {"type": "integer", "label": "Channel", "default": 1}},
    })
    assert not [i for i in validate_driver_issues(definition) if "a query line passes no values" in i["message"]]


@pytest.mark.asyncio
async def test_the_poll_reports_the_refusal_and_sends_nothing():
    definition = _polled({
        "label": "Read Level",
        "send": "LVL? {channel}\r",
        "params": {"channel": {"type": "integer", "label": "Channel"}},
    })
    driver = _driver(definition)
    driver._link_open = lambda: True
    errors: list[dict] = []

    async def heard(_event, payload):
        errors.append(payload)

    driver.events.on("device.error.widget_1", heard)
    await driver._poll_line(definition["polling"], "read_level", "read_level", False)
    assert driver.transport.sent == []
    assert [e["error"] for e in errors] == ["Read Level: Channel is required."]
