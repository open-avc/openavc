"""A script's own commands and readings, on another make of device: written as
they are there where the whole of a command can be, else so that it sends nothing."""

import pytest

from tests.collection_helpers import control, element, shows
from tests.collection_makes import go, piece_of, put_in, rival_room, tell

HEAD = "from openavc import devices, state\n\n\n"


def rewritten(line, answers=None, **params):
    """One line of a function that a button calls, on the Rival."""
    source = f"{HEAD}async def up(level=1, area=1):\n    {line}\n"
    call = {"action": "script.call", "script": "room", "function": "up", "params": params}
    done = put_in(piece_of(go(tell("power_on"), call), scripts={"room": source}), rival_room(), answers)
    return done.scripts["room.py"].splitlines()[-1].strip()


def sent(rest):
    return f"await devices.send({rest})"


BLACKOUT = {"do:lights:set_blackout?state=1": "blackout_on"}
SCENE = {"do:lights:recall_scene?scene=1": "activate_preset?preset=10"}


@pytest.mark.parametrize("before, answers, after", [
    ('"lights", "select_source", {"source": "1"}', {}, """"hall", "select_source", {'input': '2'}"""),
    ('"lights", "recall_look", {"look": level}', {}, '"hall", "look_recall", {"number": level}'),
    ("'lights', 'recall_look', params={'look': level}", {}, "'hall', 'look_recall', params={'number': level}"),
    ('"lights", "set_blackout", {"state": "1"}', BLACKOUT, '"hall", "blackout_on", {}'),
    ('"lights", "recall_scene", {"scene": "1"}', {}, '"hall", "not_connected_recall_scene", {"scene": "1"}'),
    ('"lights", "fade", {"seconds": 5}', {"do:lights:fade?seconds=5": "fade", "setting:lights:fade>fade:seconds": "curve"}, '"hall", "fade", {"curve": 5}'),
    ('"lights", "set_volume", {"volume": level}', {}, '"hall", "set_volume", {"volume": level}'),
    ('"lights", "power_on"', {"do:lights:power_on": "activate_preset?preset=10"}, """"hall", "activate_preset", {'preset': '10'}"""),
    ('"lights", command="power_on"', {"do:lights:power_on": "activate_preset?preset=10"},
     """"hall", command="activate_preset", params={'preset': '10'}"""),
])
def test_a_command_is_written_as_it_is_there(before, answers, after):
    assert rewritten(sent(before), answers) == sent(after)


def test_a_setting_the_script_works_out_is_never_dropped():
    line = sent('"lights", "fade", {"seconds": level}')
    after = line.replace("lights", "hall").replace("fade", "not_connected_fade")
    assert rewritten(line, {"do:lights:fade?seconds=%24": "blackout_on"}) == after


@pytest.mark.parametrize("before, after", [
    ('state.get(f"device.lights.area.{area}.level")', 'state.get(f"device.hall.area.{area}.level")'),
    ('log = f"{state.get(\'device.lights.lamp_hours\')} hours"', 'log = f"{state.get(\'device.hall.lamp_time\')} hours"'),
    ('state.get("device.lights.lamp_hours", 0)', 'state.get("device.hall.lamp_time", 0)'),
])
def test_what_it_reads_is_what_was_picked(before, after):
    assert rewritten(before, {"reading:lights:lamp_hours": "lamp_time"}) == after


def test_the_values_of_a_list_that_does_something_for_each_follow_what_lights_it():
    pick = control("pick", "select", options=[{"value": "on", "label": "On"}, {"value": "off", "label": "Off"}], bindings={
        "do": {"change": [{"action": "value_map", "map": {"on": tell("power_on"), "off": tell("set_master", level=0)}}]},
        **shows("device.lights.power"),
    })
    room = rival_room()
    put_in(piece_of(pick), room)
    now = element(room, "pick")
    assert [row["value"] for row in now.options] == ["active", "standby"]
    assert list(now.bindings["do"]["change"][0]["map"]) == ["active", "standby"]
