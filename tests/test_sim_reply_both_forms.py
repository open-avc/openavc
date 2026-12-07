"""A text rule carrying both ``set:`` and ``mappings:``: the simulator answers
every variable the rule writes, as the runtime reads both forms.

The runtime keeps both forms (``reply_rule``), so a reply ``P=1 I=hdmi2``
writes power from the ``mappings:`` entry and input from the ``set:`` item.
The simulator used to read the ``mappings:`` only when there was no ``set:``,
so it had no reply for power at all. Invented Acme device.
"""

from __future__ import annotations

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.simulator.yaml_auto import YAMLAutoSimulator

_DEFINITION = {
    "id": "acme_switcher",
    "name": "Acme Switcher",
    "transport": "tcp",
    "delimiter": "\r",
    "commands": {},
    "state_variables": {
        "power": {"type": "boolean"},
        "input": {"type": "string"},
    },
    "responses": [
        {
            "match": r"P=(\d) I=(\w+)",
            "mappings": [{"group": 1, "state": "power", "map": {"1": True, "0": False}}],
            "set": {"input": "$2"},
        }
    ],
}


def _sim() -> YAMLAutoSimulator:
    return YAMLAutoSimulator("s1", {}, driver_def=_DEFINITION)


def test_the_simulator_has_a_reply_for_each_variable_the_rule_writes():
    tables = _sim()._state_responses
    assert set(tables) == {"power", "input"}


def test_the_mapped_variable_replies_with_its_wire_token():
    sim = _sim()
    sim.set_state("input", "hdmi2")
    power = sim._state_responses["power"]
    # the line also reports the input, from the device's state
    assert power.format(True, sim._state.get) == "P=1 I=hdmi2"
    assert power.format(False, sim._state.get) == "P=0 I=hdmi2"
    # with nothing to read the input from, the line is not sent
    assert power.format(True) is None


async def test_the_runtime_reads_the_simulated_reply_back_as_the_value_it_was():
    sim = _sim()
    sim.set_state("input", "hdmi2")
    reply = sim._format_state_reply("power", True)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    drv = create_configurable_driver_class(_DEFINITION)("acme1", {}, state, events)
    await drv.on_data_received(reply.encode())
    assert state.get("device.acme1.power") is True
    assert state.get("device.acme1.input") == "hdmi2"


# A broad status rule with both forms, ahead of a rule that reads one of its
# variables alone: the simulator reports that variable with the narrow rule, so
# reading the reply writes nothing else (the broad line would also report
# input 0).
_NARROW_AFTER_BROAD = {
    **_DEFINITION,
    "state_variables": {
        "input": {"type": "integer"},
        "audio_mute": {"type": "boolean"},
        "video_mute": {"type": "boolean"},
    },
    "responses": [
        {
            "match": r"In(\d+) A([01]) V([01])",
            "set": {"input": "$1"},
            "mappings": [
                {"group": 2, "state": "audio_mute", "map": {"1": True, "0": False}},
                {"group": 3, "state": "video_mute", "map": {"1": True, "0": False}},
            ],
        },
        {"match": r"A([01])", "mappings": [{"group": 1, "state": "audio_mute", "map": {"1": True, "0": False}}]},
    ],
}


def test_a_rule_reading_one_variable_reports_it_before_a_broader_rule():
    sim = YAMLAutoSimulator("s1", {}, driver_def=_NARROW_AFTER_BROAD)
    audio = sim._state_responses["audio_mute"]
    assert (audio.format(True), audio.format(False)) == ("A1", "A0")
    # the broad line reports the input and audio mute the device holds
    assert sim._format_state_reply("video_mute", True) == "In0 A0 V1"
    sim.set_state("input", 3)
    sim.set_state("audio_mute", True)
    assert sim._format_state_reply("video_mute", True) == "In3 A1 V1"


async def test_the_narrow_reply_writes_only_its_own_variable():
    reply = YAMLAutoSimulator("s1", {}, driver_def=_NARROW_AFTER_BROAD)._format_state_reply("audio_mute", True)
    state, events = StateStore(), EventBus()
    state.set_event_bus(events)
    drv = create_configurable_driver_class(_NARROW_AFTER_BROAD)("acme1", {}, state, events)
    written: dict = {}
    drv.set_state = lambda key, value: written.__setitem__(key, value)
    drv._read_text_reply(reply)
    assert written == {"audio_mute": True}
