"""What does not work once a collection is on another make of device, read from
the project as it is, and what a person has to look at besides."""

import pytest

from openavc.core.collection_problems import problems_in
from openavc.core.collection_room import Installed
from openavc.core.project_loader import UIElement
from tests.collection_helpers import control, device, element, files, press, send, shows
from tests.collection_makes import (
    INSTALLED, RIVAL, command, go, in_room, piece_of, problems, put_in, questions, recorded, rival_room, tell,
)

MASTER = {"do:lights:set_master?level=%24": "set_master"}


def on(name, *, driver=RIVAL, control_=None, **params):
    """What is said of a button that sends the Rival ``name``."""
    room = rival_room()
    record = recorded(piece_of(go(tell("power_on"))), room)
    room.ui.pages[-1].elements = [UIElement.model_validate(control_ or control("go", bindings=press(send("hall", name, **params))))]
    return [one.note for one in problems_in(in_room(room, Installed(lambda one: driver)), record)]


# --- As the running system has it ---


@pytest.mark.parametrize("name, params, said", [
    ("select_source", {"input": "2"}, []),
    ("fade", {}, []),  # nothing it has to be given
    ("fade", {"curve": ""}, []),
    ("set_master", {"level": "80"}, []),
    ("set_master", {"level": "$var.wanted"}, []),
    ("set_master", {"level": 300}, ["Set Master: Level must be at most 255, got 300."]),
    ("set_master", {}, ["Set Master: Level is required."]),
    ("select_source", {"input": "7"}, ["Select Source on Hall Lights does not list 7. Choose another value for it."]),
    ("blackout_on", {"speed": 1}, ["Blackout On on Hall Lights has no Speed."]),
    ("dim", {}, ["Hall Lights has no Dim. Choose another command for it."]),
])
def test_a_button_is_said_when_the_device_would_not_do_it(name, params, said):
    assert on(name, **params) == said


@pytest.mark.parametrize("definition, value", [
    ({"type": "string", "values": [{"value": "a", "label": "Aux"}]}, "a"),
    ({"type": "boolean"}, "on"), ({"type": "boolean"}, True), ({"type": "string", "pattern": "[0-9A-F]{6}"}, " FF0000 "),
])
def test_a_value_the_running_system_takes_is_never_said(definition, value):
    driver = {**RIVAL, "commands": {"tint": command("Tint", to=definition)}}
    assert on("tint", driver=driver, to=value) == []


def test_fixed_or_taken_away_it_is_not_said_any_more():
    room = rival_room()
    record = recorded(piece_of(go(tell("fade", seconds=1))), room, {"do:lights:fade?seconds=1": ""})
    assert [one[:] for one in problems_in(in_room(room), record)] == [("Go", "Fade on Hall Lights has no Seconds.", "control", "go")]
    element(room, "go").bindings["do"]["press"][0]["params"] = {"curve": 1}
    assert problems_in(in_room(room), record) == []
    room.ui.pages[-1].elements = []
    assert problems_in(in_room(room), record) == []


def test_what_is_on_the_make_it_was_saved_with_is_not_read():
    room = rival_room(device("own", "acme_dimmer", "Own"))
    record = recorded(piece_of(go(tell("power_on"))), room, {"device:lights": "own"})
    element(room, "go").bindings["do"]["press"][0]["command"] = "gone"
    assert record.made_for == {} and problems_in(in_room(room), record) == []


# --- Everywhere it is used ---


def test_a_macro_and_a_script_are_said_by_their_names():
    macro = {"id": "m", "name": "Doors", "steps": [tell("fade", seconds=1)]}
    script = 'from openavc import devices\n\n\nasync def up():\n    await devices.send("lights", "fade", {"seconds": 2})\n'
    calls = {"action": "script.call", "script": "room", "function": "up"}
    piece = piece_of(go({"action": "macro", "macro": "m"}, calls), macros=[macro], scripts={"room": script})
    room = rival_room()
    answers = {"do:lights:fade?seconds=1": "", "do:lights:fade?seconds=2": ""}
    done = put_in(piece, room, answers)
    record = recorded(piece, rival_room(), answers)
    there = in_room(room)
    there.files = files({"room": done.scripts["room.py"]})
    assert [tuple(one) for one in problems_in(there, record)] == [
        ("Doors, step 1", "Fade on Hall Lights has no Seconds.", "macro", "m"), ("room.py", "Fade on Hall Lights has no Seconds.", "script", "room")]


def test_a_status_the_device_does_not_have_and_one_it_never_says():
    hours = control("hours", "label", bindings=shows("device.lights.lamp_hours"))
    dark = go(tell("power_on"), look={"key": "device.lights.blackout", "condition": {"equals": True}})
    piece, room = piece_of(hours, dark), rival_room()
    assert questions(piece).keys() == {"reading:lights:lamp_hours", "value:lights:blackout=true"}
    assert problems(piece, room, {"reading:lights:lamp_hours": "", "value:lights:blackout=true": ""}) == [
        ("Hours", "Hall Lights has no Lamp Hours to show."),
        ("Go", "Blackout on Hall Lights is never true. Choose another value for it."),
    ]


def test_a_status_the_device_reports_all_the_same_is_there():
    room = rival_room()
    record = recorded(piece_of(control("hours", "label", bindings=shows("device.lights.lamp_hours"))), room, {"reading:lights:lamp_hours": ""})
    reports = Installed(INSTALLED.info, reports=lambda id_, reading: (id_, reading) == ("hall", "lamp_hours"))
    assert problems_in(in_room(room, reports), record) == []


def test_a_group_with_a_device_that_does_not_have_the_command():
    room = rival_room(device("hall", "rival_lights", "Hall Lights"), device("own", "acme_dimmer", "Own"))
    room.device_groups.append(type(room).model_fields["device_groups"].annotation.__args__[0](id="all", name="All Lights", device_ids=["hall", "own"]))
    dim = control("dim", bindings=press({"action": "group.command", "group": "all", "command": "fade_all", "params": {}}))
    record = recorded(piece_of(go(tell("power_on"))), room)
    room.ui.pages[-1].elements.append(UIElement.model_validate({**dim, "id": "go"}))
    assert [one.note for one in problems_in(in_room(room), record)] == ["Hall Lights, Own in All Lights has no Fade All."]


def test_a_slider_that_goes_further_than_the_command_takes():
    slider = control("go", "slider", min=0, max=400, bindings={"do": {"change": [send("hall", "set_master", level="$value")]}})
    assert on("", control_=slider) == ["Set Master takes 0 to 255, and this control sends 0 to 400."]
    assert on("", control_={**slider, "output_min": 0, "output_max": 255}) == []
    assert on("", control_={**slider, "max": 50}) == []  # kept short on purpose


# --- What the project does not show ---


def noted(piece, answers=None):
    room = rival_room()
    return [(one.name, one.note) for one in put_in(piece, room, answers).to_check]


def test_a_number_and_a_slider_keep_the_scale_they_were_saved_with():
    slider = control("level", "slider", min=0, max=100, bindings={"do": {"change": [tell("set_master", level="$value")]}})
    assert noted(piece_of(slider, go(tell("set_master", level=50)))) == [
        ("Level", "Sends 0 to 100. Set Master on Hall Lights takes 0 to 255."),
        ("Go", "Sends 50, which was on a scale of 0 to 100. Set Master on Hall Lights takes 0 to 255."),
    ]


def test_one_of_so_many_is_no_level():
    assert noted(piece_of(go(tell("recall_look", look=3)))) == []


def test_text_in_the_other_make_s_own_words_is_said():
    assert noted(piece_of(go(tell("send_raw", text="BLK 1")))) == [
        ("Go", "Sends BLK 1 to Send Raw on Hall Lights. Check that this is what Text takes.")]


def test_a_slider_made_short_is_not_said():
    slider = control("level", "slider", min=0, max=40, bindings={"do": {"change": [tell("set_master", level="$value")]}})
    assert noted(piece_of(slider)) == []


def test_a_script_written_for_the_other_make_is_said_by_its_name_here():
    script = 'from openavc import devices\n\n\nasync def up():\n    await devices.send("lights", "power_on")\n'
    piece, room = piece_of(go({"action": "script.call", "script": "room", "function": "up"}), scripts={"room": script}), rival_room()
    record = recorded(piece, room)
    assert record.to_check == [{
        "name": "room.py", "note": "Written for Acme Dimmer. Check that it works with Hall Lights.", "kind": "script", "id": "room"}]


def test_a_status_with_no_list_is_said_to_check():
    named = go(tell("power_on"), look={"key": "device.lights.name", "condition": {"equals": "Foyer"}})
    assert noted(piece_of(named)) == [("Go", "Looks for Foyer in Name. Check that Hall Lights says it that way.")]


def test_one_list_for_two_devices_on_other_child_entities_is_said():
    from openavc.core.collection_add import add
    from openavc.core.collection_match import match
    from openavc.core.collection_needs import needs_of
    from openavc.core.collection_place import Spot
    from openavc.core.collection_save import Picked, save
    from tests.collection_helpers import page, project

    pick = control("pick", "select", options=[{"value": 1, "label": "Bar"}], bindings={"do": {"change": [
        tell("set_area_level", area="$value", level=5), {**tell("set_area_level", area="$value", level=5), "device": "other"},
    ]}})
    two = (device("lights", "acme_dimmer", "Lights", count=4), device("other", "acme_dimmer", "Other", count=4))
    room = project(page("main", pick), devices=two)
    piece, there = save(in_room(room), Picked("main"), "Piece").collection, project(devices=two)
    answers = {"child:lights:area:01": "02", "child:other:area:01": "03"}
    done = add(in_room(there), piece, match(piece, in_room(there), needs_of(piece), answers=answers), Spot("main"))
    assert element(there, "pick").options[0]["value"] == 2
    assert [one.note for one in done.to_check] == ["Its list goes to Lights and to Other, which need different values. The list has those for Lights."]


def test_a_sent_list_lit_by_something_else_is_said():
    pick = control("pick", "select", options=[{"value": "1", "label": "Show"}], bindings={
        "do": {"change": [tell("recall_scene", scene="$value")]}, **shows("device.lights.source"),
    })
    said = problems(piece_of(pick), rival_room(), {
        "do:lights:recall_scene?scene=1": "activate_preset?preset=10"})
    assert said == [("Pick", "Source on Hall Lights has none of its choices, so it does not show which one is on.")]


