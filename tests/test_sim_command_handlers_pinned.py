"""Pins for how the auto-simulator reads a driver's commands.

Each command becomes a handler: the pattern its send template matches (the
driver's prefix, a ``udp:`` payload, a passthrough left out), which capture
writes which state variable and how its text decodes (a format spec's base, a
parameter's scale), the variable the reply reports, and whether the command
is addressed to one child. A command that declares ``sets:`` / ``query_for:``
is wired as written; one that does not is read from its parameter names and
its own name. Recorded from the code as it is, on an invented device.
"""

from __future__ import annotations

import logging

from openavc.simulator.yaml_auto import YAMLAutoSimulator

LOGGER = "openavc.simulator.yaml_auto"

FIELDS = ("name", "pattern", "state_changes", "response_var", "group_bases",
          "group_conversions", "group_value_maps", "child_type", "child_id_group",
          "child_wire_map", "child_state_keys", "response_is_child")


def _sim(commands: dict, **overrides) -> YAMLAutoSimulator:
    d = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "delimiter": "\r",
        "state_variables": {
            "power": {"type": "enum", "values": ["on", "off"]},
            "level": {"type": "integer"},
            "mute": {"type": "boolean"},
            "input": {"type": "integer"},
        },
        "commands": commands,
        "responses": [
            {"match": r"LVL(\d+)", "set": {"level": "$1"}},
            {"match": r"PWR (on|off)", "set": {"power": "$1"}},
        ],
    }
    d.update(overrides)
    return YAMLAutoSimulator("w1", {}, driver_def=d)


def _view(handler) -> dict:
    out = {}
    for f in FIELDS:
        v = getattr(handler, f)
        out[f] = v.pattern if f == "pattern" else v
    return out


def _views(sim) -> list[dict]:
    return [_view(h) for h in sim._command_handlers]


def _one(commands: dict, **overrides) -> dict:
    views = _views(_sim(commands, **overrides))
    assert len(views) == 1, views
    return views[0]


def _h(name, pattern, **kw) -> dict:
    out = {"name": name, "pattern": pattern, "state_changes": {}, "response_var": None,
           "group_bases": {}, "group_conversions": {}, "group_value_maps": {},
           "child_type": None, "child_id_group": 0, "child_wire_map": None,
           "child_state_keys": set(), "response_is_child": False}
    out.update(kw)
    return out


# ── the pattern ──


def test_the_prefix_frames_every_command_but_raw_and_side_sends():
    views = _views(_sim({
        "power_on": {"send": "PWR ON"},
        "raw_one": {"send": "RAW", "raw": True},
        "framed": {"send": "!X"},
        "wake": {"udp": {"payload": "WAKE", "magic_packet": False}},
    }, command_prefix="!"))
    # A send that already starts with the prefix takes it again, as the
    # driver sends it.
    assert [(v["name"], v["pattern"]) for v in views] == [
        ("power_on", r"^!PWR ON$"), ("raw_one", r"^RAW$"), ("framed", r"^!!X$"), ("wake", r"^WAKE$")]


def test_a_command_with_no_send_or_a_passthrough_builds_nothing(caplog):
    caplog.set_level(logging.WARNING, logger=LOGGER)
    sim = _sim({
        "http_only": {"method": "GET", "path": "/x"},
        "empty": {"send": ""},
        "passthru": {"send": "{command}\r", "params": {"command": {"type": "string"}}},
        "udp_no_payload": {"udp": {"magic_packet": True}},
    })
    # An HTTP command is matched by its request, whatever its body.
    assert [(v["name"], v["pattern"]) for v in _views(sim)] == [("http_only", r"^GET /x(?:\|.*)?$")]
    assert [(r.name, r.getMessage()) for r in caplog.records if r.levelno >= logging.WARNING] == []


# ── declared semantics ──


def test_declared_sets_read_captures_in_template_order():
    view = _one({"route": {
        "send": "R{input}*{level}",
        "params": {"level": {"type": "integer"}, "input": {"type": "integer"}},
        "sets": {"level": "{level}", "input": "{input}", "mute": True, "power": "on",
                 "x": "{nope}"},
    }})
    assert view == _h(
        "route", r"^R(-?\d+)\*(-?\d+)$",
        state_changes={"level": 2, "input": 1, "mute": ("literal", True), "power": ("literal", "on")},
        response_var="level",
    )


def test_declared_query_for_names_the_reply_and_sets_nothing():
    view = _one({"get_mode": {"send": "MODE?", "query_for": "power"}})
    assert view == _h("get_mode", r"^MODE\?$", response_var="power")


def test_declared_param_bases_and_conversions_follow_template_order():
    view = _one({"set": {
        "send": "S{b:02X}{a:03d}",
        "params": {"a": {"type": "integer", "scale": 0.5}, "b": {"type": "integer"},
                   "c": {"type": "integer", "scale": 2}},
        "sets": {"level": "{a}", "input": "{b}"},
    }})
    assert view["state_changes"] == {"level": 2, "input": 1}
    assert view["group_bases"] == {1: 16}
    assert view["group_conversions"] == {2: {"scale": 0.5}}


def test_a_declared_command_addressed_to_a_child():
    sim = _sim({"route": {
        "send": "{output}*{input}!",
        "params": {"output": {"type": "child_id", "child_type": "output",
                              "map": {"1": "A", "2": "B"}},
                   "input": {"type": "integer"}},
        "sets": {"input": "{input}", "level": 7},
    }}, child_entity_types={"output": {"state_variables": {"input": {"type": "integer"}}}})
    assert _views(sim) == [_h(
        # the id capture takes the map's words, and an id the map does not
        # name, which goes out as itself
        "route", r"^(A|B|\d+)\*(-?\d+)!$",
        state_changes={"input": 2, "level": ("literal", 7)}, response_var="input",
        child_type="output", child_id_group=1, child_wire_map={"A": "1", "B": "2"},
        child_state_keys={"input"}, response_is_child=True,
    )]


def test_a_property_every_child_has_is_the_addressed_childs():
    """A command addressed to one child may name the properties every child
    has (``online``, ``label``, ...) in ``sets:`` and ``query_for``, as the
    checker allows: the simulator writes and answers the child's, never a
    device variable of the same name."""
    sim = _sim({
        "mark_online": {
            "send": "ON{output}",
            "params": {"output": {"type": "child_id", "child_type": "output"}},
            "sets": {"online": True},
        },
        "query_online": {
            "send": "Q{output}",
            "params": {"output": {"type": "child_id", "child_type": "output"}},
            "query_for": "online",
        },
    }, child_entity_types={"output": {"state_variables": {"input": {"type": "integer"}}}})
    assert _views(sim) == [
        _h("mark_online", r"^ON(\d+)$", state_changes={"online": ("literal", True)},
           response_var="online", child_type="output", child_id_group=1,
           child_state_keys={"online"}, response_is_child=True),
        _h("query_online", r"^Q(\d+)$", response_var="online", child_type="output",
           child_id_group=1, response_is_child=True),
    ]


def test_a_declared_child_command_whose_id_is_not_in_the_template_routes_flat():
    sim = _sim({"set_in": {
        "send": "IN {input}",
        "params": {"output": {"type": "child_id", "child_type": "output"},
                   "input": {"type": "integer"}},
        "sets": {"input": "{input}"},
    }}, child_entity_types={"output": {"state_variables": {"input": {"type": "integer"}}}})
    assert _views(sim) == [_h("set_in", r"^IN (-?\d+)$", state_changes={}, response_var="input")]


def test_a_declared_query_for_a_child_variable_answers_for_the_child():
    sim = _sim({"q": {
        "send": "Q{output}",
        "params": {"output": {"type": "child_id", "child_type": "output"}},
        "query_for": "input",
    }}, child_entity_types={"output": {"state_variables": {"input": {"type": "integer"}}}})
    assert _views(sim) == [_h("q", r"^Q(\d+)$", response_var="input", child_type="output",
                              child_id_group=1, response_is_child=True)]


def test_two_child_id_params_route_nothing_to_a_child():
    sim = _sim({"tie": {
        "send": "{a}*{b}",
        "params": {"a": {"type": "child_id", "child_type": "output"},
                   "b": {"type": "child_id", "child_type": "output"}},
        "sets": {"input": "{a}"},
    }}, child_entity_types={"output": {"state_variables": {"input": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["state_changes"], view["child_type"], view["child_id_group"]) == ({"input": 1}, None, 0)


# ── read from names ──


def test_a_param_named_after_a_variable_writes_it_from_its_own_capture():
    # The template puts {input} first and the params declare level first:
    # each param reads the capture its placeholder makes, in template order,
    # as a declared command's do. The reply variable is still the first param
    # declared that names one.
    sim = _sim({"route": {
        "send": "R{input}*{level:02X}",
        "params": {"level": {"type": "integer", "scale": 2}, "input": {"type": "integer"}},
    }})
    assert _views(sim) == [_h(
        "route", r"^R(-?\d+)\*([0-9a-fA-F]+)$",
        state_changes={"level": 2, "input": 1}, response_var="level",
        group_bases={2: 16}, group_conversions={2: {"scale": 2}},
    )]
    assert sim.handle_command(b"R3*0A") == b"LVL20\r"
    assert (sim._state["input"], sim._state["level"]) == (3, 20)


def test_a_param_missing_from_the_template_takes_no_capture():
    sim = _sim({"set_level": {
        "send": "L{level}",
        "params": {"ghost": {"type": "string"}, "level": {"type": "integer"}},
    }}, state_variables={"ghost": {"type": "string"}, "level": {"type": "integer"}})
    view = _views(sim)[0]
    assert view["state_changes"] == {"level": 1}
    assert view["response_var"] == "level"
    assert sim.handle_command(b"L7") == b"LVL7\r"


def test_a_name_that_switches_sets_its_value():
    views = _views(_sim({
        "power_on": {"send": "PWR ON"},
        "mute_off": {"send": "MUTE 0"},
        "power_toggle": {"send": "PWR T"},
    }))
    assert [(v["name"], v["state_changes"], v["response_var"]) for v in views] == [
        # the switching word's value is the variable's own: this enum's member
        ("power_on", {"power": ("literal", "on")}, "power"),
        ("mute_off", {"mute": False}, "mute"),
        ("power_toggle", {}, "power"),
    ]


def _after(var: dict, command: str) -> dict:
    """What a device whose ``power`` is ``var`` holds after a command that
    declares nothing."""
    sim = _sim({command: {"send": "GO"}}, state_variables={"power": var}, responses=[])
    sim.set_state("power", "before")
    sim.handle_command(b"GO")
    return sim.state["power"]


def test_a_switching_name_sets_the_word_the_variable_holds():
    labeled = {"type": "enum", "values": [{"value": 1, "label": "On"}, {"value": 0, "label": "Off"}]}
    assert (_after(labeled, "power_on"), _after(labeled, "power_off")) == ("1", "0")
    upper = {"type": "enum", "values": ["STANDBY", "ON", "OFF"]}
    assert (_after(upper, "enable_power"), _after(upper, "disable_power")) == ("ON", "OFF")
    assert (_after({"type": "string"}, "power_on"), _after({"type": "string"}, "power_off")) == ("on", "off")
    assert (_after({"type": "integer"}, "power_on"), _after({"type": "integer"}, "power_off")) == (1, 0)
    assert (_after({"type": "boolean"}, "power_on"), _after({"type": "boolean"}, "power_off")) == (True, False)


def test_a_switching_name_no_member_fits_sets_nothing():
    """The reply reports the value the device holds, not one it never does."""
    assert _after({"type": "enum", "values": ["on", "standby"]}, "power_off") == "before"
    assert _after({"type": "enum"}, "power_on") == "before"


def test_a_driver_reads_the_reply_to_a_switching_command_that_declares_nothing():
    sim = _sim({"power_on": {"send": "PWR ON"}, "power_off": {"send": "PWR OFF"}})
    assert sim.handle_command(b"PWR ON") == b"PWR on\r"
    assert sim.handle_command(b"PWR OFF") == b"PWR off\r"


def test_a_switching_name_sets_the_word_of_the_child_variable_it_names():
    sim = _sim({"mute_on": {"send": "M {ch} 1", "params": {"ch": {"type": "child_id", "child_type": "zone"}}}},
               child_entity_types={"zone": {"state_variables": {"mute": {"type": "enum", "values": ["on", "off"]}}}})
    assert _views(sim)[0]["state_changes"] == {"mute": ("literal", "on")}


def test_a_set_name_with_params_takes_the_first_param_that_is_not_the_child_id():
    view = _one({"set_level": {"send": "VOL {v}", "params": {"v": {"type": "integer"}}}})
    assert (view["state_changes"], view["response_var"]) == ({"level": 1}, "level")
    # the first one the template carries, at its own capture
    view = _one({"set_level": {"send": "VOL {b} {a}", "params": {
        "ghost": {"type": "integer"}, "a": {"type": "integer"}, "b": {"type": "integer"}}}})
    assert (view["state_changes"], view["response_var"]) == ({"level": 2}, "level")
    sim = _sim({"set_input": {
        "send": "IN {out}",
        "params": {"out": {"type": "child_id", "child_type": "output"}},
    }}, child_entity_types={"output": {"state_variables": {"gain": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["state_changes"], view["response_var"], view["child_type"]) == ({}, "input", None)


def test_a_child_variable_name_is_read_against_the_child_type_first():
    sim = _sim({
        "set_gain": {"send": "G{out} {val}",
                     "params": {"out": {"type": "child_id", "child_type": "output"},
                                "val": {"type": "integer"}}},
        "mute_on": {"send": "M{out}",
                    "params": {"out": {"type": "child_id", "child_type": "output"}}},
        "level_query": {"send": "L{out}?",
                        "params": {"out": {"type": "child_id", "child_type": "output"}}},
    }, child_entity_types={"output": {"state_variables": {"gain": {"type": "integer"},
                                                           "mute": {"type": "boolean"}}}})
    assert [(v["name"], v["state_changes"], v["response_var"], v["child_type"],
             v["child_id_group"], v["child_state_keys"], v["response_is_child"])
            for v in _views(sim)] == [
        ("set_gain", {"gain": 2}, "gain", "output", 1, {"gain"}, True),
        ("mute_on", {"mute": True}, "mute", "output", 1, {"mute"}, True),
        # "_query" is no suffix the name is read by: nothing is inferred
        ("level_query", {}, None, None, 1, set(), False),
    ]


def test_a_child_param_named_after_a_child_variable():
    # level is declared but not in the template: it has no capture to write
    sim = _sim({"route": {
        "send": "{output}*{gain}",
        "params": {"output": {"type": "child_id", "child_type": "output"},
                   "gain": {"type": "integer"}, "level": {"type": "integer"}},
    }}, child_entity_types={"output": {"state_variables": {"gain": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["state_changes"], view["response_var"], view["child_state_keys"],
            view["response_is_child"], view["child_id_group"]) == (
        {"gain": 2}, "gain", {"gain"}, True, 1)


def test_a_query_name_with_no_params_reports_its_variable(caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    views = _views(_sim({"get_level": {"send": "L?"}, "mystery": {"send": "ZZZ"},
                         "frobnicate": {"send": "F {n}", "params": {"n": {"type": "integer"}}}}))
    assert [(v["name"], v["state_changes"], v["response_var"]) for v in views] == [
        ("get_level", {}, "level"), ("mystery", {}, None), ("frobnicate", {}, None)]
    debug = [r.getMessage() for r in caplog.records if r.name == LOGGER and r.levelno == logging.DEBUG]
    assert "Auto-sim acme_widget: could not infer behavior for command 'mystery'" in debug
    assert "Auto-sim acme_widget: could not infer behavior for command 'frobnicate'" in debug


def test_a_heuristic_child_command_with_no_id_capture_drops_its_child_writes():
    # The child_id param is not in the template, so no capture holds the id:
    # the child's own write is dropped and the command routes flat. level is
    # not in the template either, so it writes nothing.
    sim = _sim({"set_gain": {
        "send": "GAIN {gain}",
        "params": {"out": {"type": "child_id", "child_type": "output"},
                   "gain": {"type": "integer"}, "level": {"type": "integer"}},
    }}, child_entity_types={"output": {"state_variables": {"gain": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["state_changes"], view["response_var"], view["child_type"],
            view["child_state_keys"], view["response_is_child"], view["child_id_group"]) == (
        {}, "gain", None, set(), False, 0)
    assert sim.handle_command(b"GAIN 5") is None


def test_a_child_id_param_whose_type_is_not_declared_is_a_plain_param():
    view = _one({"set_level": {
        "send": "L{o} {level}",
        "params": {"o": {"type": "child_id", "child_type": "nope"}, "level": {"type": "integer"}},
    }})
    assert (view["state_changes"], view["child_type"], view["group_bases"]) == ({"level": 2}, None, {})


def test_a_hex_child_id_and_a_boolean_param():
    sim = _sim({"set_mute": {
        "send": "M{o:02X}={mute}",
        "params": {"o": {"type": "child_id", "child_type": "output"},
                   "mute": {"type": "boolean"}},
    }}, child_entity_types={"output": {"state_variables": {"x": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["group_bases"], view["state_changes"], view["child_type"]) == ({1: 16}, {"mute": 2}, None)


# ── answering ──


def test_a_command_writes_state_and_answers_with_its_reply():
    sim = _sim({"set_level": {"send": "VOL {v:02X}", "params": {"v": {"type": "integer"}}}})
    assert sim.handle_command(b"VOL 1F") == b"LVL31\r"
    assert sim._state["level"] == 31


def test_a_command_addressed_to_a_child_reads_its_id_through_the_type():
    # The captured id is read the way the roster holds it: a text-id type's
    # "001" is that child, an integer type's "001" is child 1.
    for id_format, instances, held in (
        ({"type": "string"}, {"ids": ["001", "B2"]}, "001"),
        ({"type": "integer"}, {"count": 2}, "1"),
    ):
        sim = _sim({"route": {
            "send": "R{output}={input}",
            "params": {"output": {"type": "child_id", "child_type": "output"},
                       "input": {"type": "integer"}},
            "sets": {"input": "{input}"},
        }}, child_entity_types={"output": {
            "id_format": id_format, "instances": instances,
            "state_variables": {"input": {"type": "integer"}}}})
        sim.handle_command(b"R001=5")
        assert sim._state[f"output.{held}.input"] == 5, id_format


def test_settings_handlers_follow_the_commands():
    sim = _sim({"set_level": {"send": "VOL {v}", "params": {"v": {"type": "integer"}}}},
               device_settings={"bright": {"type": "integer", "state_key": "level",
                                           "write": {"send": "BRT {value:02X}"}}})
    assert [v["name"] for v in _views(sim)] == ["set_level", "setting:bright"]
    assert _views(sim)[1] == _h("setting:bright", r"^BRT ([0-9a-fA-F]+)$",
                                state_changes={"level": 1}, response_var="level",
                                group_bases={1: 16})


# ── what the round's deliberate breaks found unwatched ──


def test_a_declared_hex_param_decodes_at_its_own_capture():
    view = _one({"set": {
        "send": "S{a:03d}{b:02X}",
        "params": {"b": {"type": "integer"}, "a": {"type": "integer", "scale": 2}},
        "sets": {"level": "{a}", "input": "{b}"},
    }})
    assert view["state_changes"] == {"level": 1, "input": 2}
    assert view["group_bases"] == {2: 16}
    assert view["group_conversions"] == {1: {"scale": 2}}


def test_a_child_command_whose_only_param_is_the_child_id_writes_nothing():
    sim = _sim({"set_gain": {
        "send": "G{out}",
        "params": {"out": {"type": "child_id", "child_type": "output"}},
    }}, child_entity_types={"output": {"state_variables": {"gain": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["state_changes"], view["response_var"], view["child_type"],
            view["child_state_keys"], view["response_is_child"], view["child_id_group"]) == (
        {}, "gain", "output", set(), True, 1)


def test_a_declared_query_for_wins_the_reply_over_what_the_command_sets():
    view = _one({"set_level": {
        "send": "L{v}", "params": {"v": {"type": "integer"}},
        "sets": {"level": "{v}"}, "query_for": "power",
    }})
    assert (view["state_changes"], view["response_var"]) == ({"level": 1}, "power")


def test_a_param_no_placeholder_can_name_writes_nothing():
    # A child variable named "" has no placeholder ("{}" is literal text), so
    # it has no capture: the flat param after it takes the reply variable,
    # and nothing marks the reply as the child's.
    sim = _sim({"set_x": {
        "send": "X {o} {} {level}",
        "params": {"o": {"type": "child_id", "child_type": "out"},
                   "": {"type": "integer"}, "level": {"type": "integer"}},
    }}, child_entity_types={"out": {"state_variables": {"": {"type": "integer"}}}})
    view = _views(sim)[0]
    assert (view["state_changes"], view["response_var"], view["response_is_child"],
            view["child_type"], view["child_state_keys"]) == ({"level": 2}, "level", False, None, set())


def test_a_declared_param_missing_from_the_template_decodes_nothing():
    view = _one({"set": {
        "send": "S{a}",
        "params": {"a": {"type": "integer"}, "b": {"type": "integer", "scale": 2}},
        "sets": {"level": "{a}", "input": "{b}"},
    }})
    assert (view["state_changes"], view["group_bases"], view["group_conversions"]) == (
        {"level": 1}, {}, {})


def test_a_setting_write_takes_the_segment_that_carries_its_value():
    sim = _sim({}, default_config={"unit": "07"}, device_settings={"bright": {
        "type": "integer", "state_key": "level",
        "write": {"send": "UNIT {unit}\\rSET {value}\\rGET?"}}})
    assert [(v["name"], v["pattern"]) for v in _views(sim)] == [
        ("setting:bright", r"^SET (-?\d+)$")]
    sim = _sim({}, default_config={"unit": "07"}, device_settings={"bright": {
        "type": "integer", "state_key": "level",
        "write": {"send": "U{unit} {value:02X}"}}})
    assert [v["pattern"] for v in _views(sim)] == [r"^U07 ([0-9a-fA-F]+)$"]


# ── a parameter's map, read back ──


def test_a_mapped_param_is_read_back_to_the_value_it_stands_for():
    # The integrator picks "none" and the device is sent "2": the simulator
    # stores "none", which the reply rule reads back as the device writes it.
    sim = _sim({
        "set_source": {
            "send": "SRC {source}",
            "params": {"source": {"type": "enum", "values": ["original", "dsp", "none"],
                                  "map": {"original": "0", "dsp": "1", "none": "2"}}},
            "sets": {"power": "{source}"},
        },
    }, state_variables={"power": {"type": "enum", "values": ["original", "dsp", "none"]}},
        responses=[{"match": r"SRC ([0-2])", "mappings": [
            {"group": 1, "state": "power", "map": {"0": "original", "1": "dsp", "2": "none"}}]}])
    view = _views(sim)[0]
    assert view["group_value_maps"] == {1: {"original": "0", "dsp": "1", "none": "2"}}
    assert sim.handle_command(b"SRC 2") == b"SRC 2\r"
    assert sim._state["power"] == "none"


def test_a_mapped_param_read_by_its_name_and_a_word_the_map_lacks():
    # read from its name, at its own capture; a value the map has no word for
    # goes out as itself (the runtime's map_word), and is stored as it came
    sim = _sim({"set_input": {
        "send": "IN {out}*{input}",
        "params": {"out": {"type": "integer"},
                   "input": {"type": "string", "map": {"1": "A", "2": "B"}}},
    }})
    assert _views(sim)[0]["group_value_maps"] == {2: {"1": "A", "2": "B"}}
    sim.handle_command(b"IN 1*B")
    assert sim._state["input"] == 2
    sim.handle_command(b"IN 1*7")
    assert sim._state["input"] == 7


def test_a_mapped_boolean_param_stores_a_boolean():
    sim = _sim({"set_mute": {
        "send": "MUTE {state}",
        "params": {"state": {"type": "enum", "values": ["on", "off"],
                             "map": {"on": "1", "off": "0"}}},
        "sets": {"mute": "{state}"},
    }})
    sim.handle_command(b"MUTE 1")
    assert sim._state["mute"] is True
    sim.handle_command(b"MUTE 0")
    assert sim._state["mute"] is False


def test_a_child_id_sent_as_a_mapped_word_addresses_its_child():
    sim = _sim({"route": {
        "send": "{output}*{input}!",
        "params": {"output": {"type": "child_id", "child_type": "output",
                              "map": {"1": "A", "2": "B"}},
                   "input": {"type": "integer"}},
        "sets": {"input": "{input}"},
    }}, child_entity_types={"output": {"instances": {"count": 3},
                                       "state_variables": {"input": {"type": "integer"}}}})
    sim.handle_command(b"B*5!")
    sim.handle_command(b"3*6!")
    assert (sim._state["output.2.input"], sim._state["output.3.input"]) == (5, 6)


def test_a_typed_param_sent_as_a_mapped_word_is_matched_and_read_back():
    sim = _sim({"set_input": {
        "send": "IN {input}",
        "params": {"input": {"type": "integer", "map": {"1": "HDMI", "2": "DP"}}},
        "sets": {"input": "{input}"},
    }})
    assert _views(sim)[0]["pattern"] == r"^IN (HDMI|DP|-?\d+)$"
    sim.handle_command(b"IN DP")
    assert sim._state["input"] == 2


# ── a child type with text ids ──


def test_a_command_addressed_to_a_text_id_child_is_answered():
    sim = _sim({"route": {
        "send": "R{output}={input}",
        "params": {"output": {"type": "child_id", "child_type": "output"},
                   "input": {"type": "integer"}},
        "sets": {"input": "{input}"},
    }}, child_entity_types={"output": {
        "id_format": {"type": "string"}, "instances": {"ids": ["B2", "dante_1"]},
        "state_variables": {"input": {"type": "integer"}}}})
    assert _views(sim)[0]["pattern"] == r"^R([A-Za-z0-9_-]+)=(-?\d+)$"
    sim.handle_command(b"RB2=5")
    sim.handle_command(b"Rdante_1=6")
    assert (sim._state["output.B2.input"], sim._state["output.dante_1.input"]) == (5, 6)


def test_the_validator_reads_a_text_id_child_as_the_simulator_does():
    from openavc.simulator.send_coverage import auto_handler_pattern

    params = {"output": {"type": "child_id", "child_type": "output"},
              "input": {"type": "integer"}}
    types = {"output": {"id_format": {"type": "string"}, "instances": {"ids": ["B2"]},
                        "state_variables": {"input": {"type": "integer"}}}}
    sim = _sim({"route": {"send": "R{output}={input}", "params": params,
                          "sets": {"input": "{input}"}}}, child_entity_types=types)
    assert auto_handler_pattern("R{output}={input}", params, types).pattern == _views(sim)[0]["pattern"]
    # an integer-id type, or none declared, keeps the digits
    assert auto_handler_pattern("R{output}={input}", params).pattern == r"^R(\d+)=(-?\d+)$"
