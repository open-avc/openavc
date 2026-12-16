"""The plan of the audit's own pass: which command it tries next, with what value, and how it goes back.

On an invented driver's command list, no device: a value the device does not have now, a number one
step from where it reads, a pair (Power On, put back by Power Off), the commands it never sends and why,
a label the device reports that matches two choices, a key already moving, and a declared route.
"""

from __future__ import annotations

from openavc.audit.auto_plan import (
    ALREADY, ASKS_FIRST, MOVING, NO_WAY_BACK, NOT_REPORTED, SAYS_NOTHING, SECRET, SLEEPS, Device, count, plan,
)
from openavc.audit.command_catalog import command_catalog
from openavc.audit.driver_reading import reading_of
from openavc.drivers.configurable import create_configurable_driver_class

DRIVER = {
    "id": "acme_plan",
    "name": "Acme Plan",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "default_config": {"port": 1},
    "state_variables": {
        "power": {"type": "boolean", "label": "Power"},
        "volume": {"type": "integer", "label": "Volume"},
        "input": {"type": "enum", "values": ["hdmi1", "hdmi2", "dp"], "label": "Input"},
        "mute": {"type": "boolean", "label": "Mute"},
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
            "params": {"source": {"type": "enum", "values": ["hdmi1", "hdmi2", "dp"], "required": True}},
            "sets": {"input": "{source}"},
        },
        "set_mute": {
            "label": "Set Mute", "send": "MUTE {on}\\r",
            "params": {"on": {"type": "boolean", "required": True}},
            "sets": {"mute": "{on}"},
        },
        "query_power": {"label": "Query Power", "send": "PWR?\\r", "query_for": "power"},
        "reboot": {"label": "Reboot", "send": "REBOOT\\r", "restarts_device_for": 5},
        "set_code": {
            "label": "Set Code", "send": "CODE {pin}\\r",
            "params": {"pin": {"type": "string", "secret": True, "required": True}},
            "sets": {"power": True},
        },
        "blip": {"label": "Blip", "send": "BLIP\\r"},
    },
    "quick_actions": ["set_input"],
}
STATE = {"power": False, "volume": 40, "input": "hdmi1", "mute": False}


def _device(info=DRIVER, state=STATE, **more) -> Device:
    reading = reading_of(create_configurable_driver_class(info))
    return Device(catalog=command_catalog(reading), state=dict(state), driver=reading, **more)


def _sleeping_off():
    """The driver, with Power Off closing the device's control port until Power On wakes it."""
    commands = dict(DRIVER["commands"])
    commands["power_off"] = {**commands["power_off"], "sleeps_device": "power_on"}
    return {**DRIVER, "commands": commands}


def _why(skipped, command):
    return next(n.why for n in skipped if n.command == command)


def test_the_suggested_command_goes_first_with_a_value_the_device_does_not_have():
    step, _ = plan(_device(), set())
    assert step.send.command == "set_input"
    assert step.send.params == {"source": "hdmi2"}
    assert step.back.params == {"source": "hdmi1"}
    assert step.before == {"input": "hdmi1"}


def test_a_number_moves_one_step_and_goes_back_to_where_it_read():
    step, _ = plan(_device(), {"set_input"})
    assert (step.send.command, step.send.params, step.back.params) == ("set_volume", {"level": 39}, {"level": 40})


def test_a_number_at_its_bound_steps_the_other_way():
    step, _ = plan(_device(state={**STATE, "volume": 0}), {"set_input"})
    assert step.send.params == {"level": 1}


def test_a_flag_goes_to_its_other_state_and_back():
    step, _ = plan(_device(), {"set_input", "set_volume", "power_on", "power_off"})
    assert (step.send.command, step.send.params, step.back.params) == ("set_mute", {"on": True}, {"on": False})


def test_a_command_that_sets_one_value_is_put_back_by_the_one_that_sets_the_other():
    # Put back by another command, so tried after every command that is put back by itself.
    assert plan(_device(), {"set_input"})[0].send.command == "set_volume"
    step, skipped = plan(_device(), {"set_input", "set_volume", "set_mute"})
    assert (step.send.command, step.back.command) == ("power_on", "power_off")
    # Power Off already reads what it sets: it is tried as Power On's way back.
    assert _why(skipped, "power_off") == ALREADY
    on = plan(_device(state={**STATE, "power": True}), {"set_input", "set_volume", "set_mute"})[0]
    assert (on.send.command, on.back.command) == ("power_off", "power_on")


def test_the_commands_it_never_sends_say_why():
    _, skipped = plan(_device(), set())
    assert _why(skipped, "reboot") == ASKS_FIRST
    assert _why(skipped, "set_code") == SECRET
    assert _why(skipped, "blip") == SAYS_NOTHING
    assert "query_power" not in {n.command for n in skipped}


def test_a_value_the_device_has_not_reported_or_that_moves_on_its_own_is_not_tried():
    _, skipped = plan(_device(state={**STATE, "volume": None}), set())
    assert _why(skipped, "set_volume") == NOT_REPORTED.format(label="Volume")
    _, skipped = plan(_device(moving={"input"}), set())
    assert _why(skipped, "set_input") == MOVING.format(label="Input")


def test_an_old_value_two_choices_read_as_has_no_way_back():
    info = {**DRIVER, "commands": {"set_input": {
        **DRIVER["commands"]["set_input"],
        "params": {"source": {"type": "enum", "values": ["HDMI", "hdmi", "dp"], "required": True}},
    }}}
    step, skipped = plan(_device(info, state={**STATE, "input": "hdmi"}), set())
    assert step is None
    assert _why(skipped, "set_input") == NO_WAY_BACK.format(label="Input")


def test_the_count_is_what_could_be_tried_now():
    # Input, volume, mute, and Power On (Power Off is its way back, not a try of its own).
    assert count(_device()) == 4


ROUTED = {
    "id": "acme_matrix",
    "name": "Acme Matrix",
    "manufacturer": "Acme",
    "category": "switcher",
    "transport": "tcp",
    "default_config": {"port": 1},
    "child_entity_types": {
        "output": {"label": "Output", "id_format": {"type": "integer", "min": 1, "max": 4},
                   "state_variables": {"input": {"type": "integer", "label": "Input"}}},
    },
    "commands": {
        "route": {"label": "Route", "send": "{input}*{output}!\\r", "params": {
            "output": {"type": "child_id", "child_type": "output", "required": True},
            "input": {"type": "integer", "min": 1, "max": 4, "required": True},
        }},
    },
}


def _route(device_id="audit"):
    return {
        "device_id": device_id, "command": "route", "route_property": "input",
        "route": [{"action": "device.command", "params": {"output": "$output", "input": "$input"}}],
        "destinations": [{"value": 1, "route_key": f"device.{device_id}.output.1.input"}],
        "sources": [{"value": 1}, {"value": 2}, {"value": 3}],
    }


def test_a_declared_route_goes_to_another_input_and_back():
    device = _device(ROUTED, state={"output.1.input": 2}, children={"output": [1]}, routes=[_route()])
    step, _ = plan(device, set())
    assert step.send.route and step.send.params == {"output": 1, "input": 1}
    assert step.back.params == {"output": 1, "input": 2}
    assert [e["state_key"] for e in step.send.expects] == ["output.1.input"]


def test_a_route_reads_back_the_value_the_device_reports_and_skips_an_offline_output():
    route = _route()
    route["destinations"] = [
        {"value": 1, "route_key": "device.audit.output.1.input", "offline": True},
        {"value": 2, "route_key": "device.audit.output.2.input"},
    ]
    route["sources"] = [{"value": 0, "report_value": "Mic"}, {"value": 1, "report_value": "Line"}]
    device = _device(ROUTED, state={"output.2.input": "Line"}, children={"output": [1, 2]}, routes=[route])
    step, _ = plan(device, set())
    assert step.send.params == {"output": 2, "input": 0} and step.back.params == {"output": 2, "input": 1}
    assert [(e["state_key"], e["expected"]) for e in step.send.expects] == [("output.2.input", "Mic")]
    assert step.before == {"output.2.input": "Line"}


def test_a_route_with_no_declared_plane_is_a_command_that_says_nothing():
    _, skipped = plan(_device(ROUTED, state={"output.1.input": 2}, children={"output": [1]}), set())
    assert _why(skipped, "route") == SAYS_NOTHING


def test_only_a_declared_routing_plane_is_offered_to_the_audit():
    from openavc.ui.matrix_inference import propose_matrices

    declared = {**ROUTED, "routing": {"destination_child_type": "output", "command": "route",
                                      "planes": [{"label": "Video", "route_property": "input"}]}}
    rows = {"output": [{"local_id": 1, "local_id_padded": "1"}]}
    assert propose_matrices("audit", ROUTED, rows)                       # a guess, for a panel
    assert propose_matrices("audit", ROUTED, rows, declared_only=True) == []
    (plane,) = propose_matrices("audit", declared, rows, declared_only=True)
    assert plane["command"] == "route"


def test_a_command_that_puts_the_device_to_sleep_is_never_tried_nor_used_to_put_back():
    device = _device(_sleeping_off())
    step, skipped = plan(device, {"set_input", "set_volume", "set_mute"})
    # Power On would be put back with Power Off, which would take the device off the network.
    assert step is None
    assert _why(skipped, "power_off") == SLEEPS
    assert _why(skipped, "power_on") == NO_WAY_BACK.format(label="Power")

