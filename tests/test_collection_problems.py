"""What does not work once a collection is on another make of device, read from
the project as it is, and what a person has to look at besides."""

import pytest

from openavc.core.collection_add import add
from openavc.core.collection_match import match
from openavc.core.collection_needs import needs_of
from openavc.core.collection_place import Spot
from openavc.core.collection_problems import left_in, problems_in
from openavc.core.collection_record import record_of
from openavc.core.collection_room import Installed
from openavc.core.collection_save import Picked, save
from openavc.core.project_loader import UIElement
from tests.collection_helpers import control, device, element, files, page, press, project, send, shows
from tests.collection_makes import (
    ACME, INSTALLED, RIVAL, asked, command, does, go, in_room, number, piece_of, problems, put_in, questions, recorded, rival_room, tell,
)

MASTER = {"do:lights:set_master?level=%24": "set_master"}


def shows_look(one):
    """What a control shows, without what it does."""
    return {"show": one["bindings"]["show"]}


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
    left = left_in(in_room(room), record)
    assert [one[:4] for one in left.problems] == [("Go", "Choose what Fade: 1 does on Hall Lights.", "control", "go")]
    assert left.to_choose == set(left.problems)
    element(room, "go").bindings["do"]["press"][0].update(command="fade", params={"curve": 1})
    left = left_in(in_room(room), record)
    assert (left.problems, left.to_check, left.to_choose) == ([], [], frozenset())
    room.ui.pages[-1].elements = []
    assert problems_in(in_room(room), record) == []


def test_what_is_on_the_make_it_was_saved_with_is_not_read():
    room = rival_room(device("own", "acme_dimmer", "Own"))
    record = recorded(piece_of(go(tell("power_on"))), room, {"device:lights": "own"})
    element(room, "go").bindings["do"]["press"][0]["command"] = "gone"
    assert record.made_for == {} and problems_in(in_room(room), record) == []


# --- A child entity kept as it was saved, by a device that had not said which it has ---


def _areas(**named):
    """A level of area 01, on lights that call it what is given."""
    lights = device("lights", "acme_dimmer", "Lights", count=4)
    lights["child_entities"] = {"area": {"01": {"label": named.get("called", "")}}}
    level = control("level", "slider", bindings={"do": {"change": [tell("set_area_level", area=1, level="$value")]}})
    return save(in_room(project(page("main", level), devices=(lights,))), Picked("main"), "Piece").collection


BAR = "Bar (area 01)"


@pytest.mark.parametrize("called, has, to_check, problems", [
    ("Bar", {}, [(BAR, "Hall has not reported any area yet. Check that this is the right one.")], []),
    ("Bar", {"01": "Bar", "02": ""}, [], []),
    ("Bar", {"01": ""}, [], []),
    ("", {"01": "Patio"}, [], []),
    ("Bar", {"01": "Patio"}, [(BAR, "Bar (area 01) is Patio (area 01) on Hall. Check that this is the right one.")], []),
    ("Bar", {"02": "Bar"}, [], [("Level", "Hall has no area 01. Choose another area for it.")]),
])
def test_it_is_said_until_the_device_says_it_is_there(called, has, to_check, problems):
    piece, room, said = _areas(called=called), project(page("main"), devices=(device("hall", "acme_dimmer", "Hall"),)), {}
    live = Installed(INSTALLED.info, lambda device, type_: said)
    done = add(in_room(room, live), piece, match(piece, in_room(room, live), needs_of(piece)), Spot("main"))
    record = record_of(in_room(room, live), "one", piece, done)
    said |= has
    left = left_in(in_room(room, live), record)
    assert [(one.name, one.note) for one in left.to_check] == to_check
    assert [(one.name, one.note) for one in left.problems] == problems
    # It is on the control that works it, and no more once that works another.
    assert all(left.parts(one) == {("control", "level")} for one in [*left.to_check, *left.problems])
    element(room, "level").bindings["do"]["change"][0]["params"]["area"] = 2
    left = left_in(in_room(room, live), record)
    assert (left.to_check, left.problems) == ([], [])


def test_a_driver_with_none_of_them_is_said_for_as_long_as_it_has_none():
    piece, room = _areas(called="Bar"), project(page("main"), devices=(device("hall", "acme_dimmer", "Hall"),))
    older = Installed(lambda one: {**ACME, "child_entity_types": {}})
    done = add(in_room(room, older), piece, match(piece, in_room(room, older), needs_of(piece)), Spot("main"))
    record = record_of(in_room(room, older), "one", piece, done)
    assert [one.note for one in left_in(in_room(room, older), record).to_check] == ["Hall has no area to use for it."]


# --- Everywhere it is used ---


def _in_script(line, answers):
    """What is said of one line of a function that a button calls."""
    script = f"from openavc import devices\n\n\nasync def up(level=1):\n    {line}\n"
    piece = piece_of(go({"action": "script.call", "script": "room", "function": "up"}), scripts={"room": script})
    room = rival_room()
    record = recorded(piece, room, answers)
    there = in_room(room)
    there.files = files({"room": put_in(piece, rival_room(), answers).scripts["room.py"]})
    return [one[:2] for one in problems_in(there, record)]


def test_a_command_a_script_cannot_be_given_says_which_was_picked_and_where_to_write_it():
    line = 'await devices.send("lights", "fade", {"seconds": level})'
    assert _in_script(line, {"do:lights:fade?seconds=%24": "blackout_on"}) == [
        ("Go", "up in room.py works out what it sends with Fade. Change it there to send Blackout On to Hall Lights.")]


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
    assert [one[:4] for one in problems_in(there, record)] == [
        ("Doors (step 1)", "Choose what Fade: 1 does on Hall Lights.", "macro", "m"),
        ("Go", "Choose what Fade: 2 does on Hall Lights.", "script", "room")]


def test_a_status_and_a_value_left_for_later():
    hours = control("hours", "label", bindings=shows("device.lights.lamp_hours"))
    dark = go(tell("power_on"), look={"key": "device.lights.blackout", "condition": {"equals": True}})
    piece, room = piece_of(hours, dark), rival_room()
    assert questions(piece).keys() == {"reading:lights:lamp_hours", "value:lights:blackout=true"}
    assert problems(piece, room, {"reading:lights:lamp_hours": "", "value:lights:blackout=true": ""}) == [
        ("Hours", "Choose which status of Hall Lights is Lamp Hours."),
        ("Go", "Choose which Blackout on Hall Lights means On."),
    ]


def test_a_status_the_device_does_not_have_and_one_it_never_says():
    hours = control("hours", "label", bindings=shows("device.hall.lamp_hours"))
    dark = go(tell("power_on"), look={"key": "device.hall.blackout", "condition": {"equals": True}})
    assert on("", control_=hours) == ["Hall Lights has no Lamp Hours to show."]
    assert on("", control_={**dark, "bindings": shows_look(dark)}) == ["Blackout on Hall Lights is never true. Choose another value for it."]


def test_a_status_the_device_reports_all_the_same_is_there():
    room = rival_room()
    record = recorded(piece_of(go(tell("power_on"))), room)
    room.ui.pages[-1].elements = [UIElement.model_validate(control("go", "label", bindings=shows("device.hall.lamp_hours")))]
    reports = Installed(INSTALLED.info, reports=lambda id_, reading: (id_, reading) == ("hall", "lamp_hours"))
    assert problems_in(in_room(room, reports), record) == []


def test_a_group_with_a_device_that_does_not_have_the_command():
    room = rival_room(device("hall", "rival_lights", "Hall Lights"), device("own", "acme_dimmer", "Own"))
    room.device_groups.append(type(room).model_fields["device_groups"].annotation.__args__[0](id="all", name="All Lights", device_ids=["hall", "own"]))
    dim = control("dim", bindings=press({"action": "group.command", "group": "all", "command": "fade_all", "params": {}}))
    record = recorded(piece_of(go(tell("power_on"))), room)
    room.ui.pages[-1].elements.append(UIElement.model_validate({**dim, "id": "go"}))
    assert [one.note for one in problems_in(in_room(room), record)] == ["Hall Lights, Own in All Lights have no Fade All."]


def test_a_slider_that_goes_further_than_the_command_takes():
    slider = control("go", "slider", min=0, max=400, bindings={"do": {"change": [send("hall", "set_master", level="$value")]}})
    assert on("", control_=slider) == ["Set Master takes 0 to 255, and this control sends 0 to 400. Change its Min and Max."]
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
    assert noted(piece_of(named)) == [("Go", "Depends on Name being Foyer. Check that Hall Lights reports exactly that.")]


def test_one_list_for_two_devices_on_other_child_entities_is_said():
    pick = control("pick", "select", options=[{"value": 1, "label": "Bar"}], bindings={"do": {"change": [
        tell("set_area_level", area="$value", level=5), {**tell("set_area_level", area="$value", level=5), "device": "other"},
    ]}})
    two = (device("lights", "acme_dimmer", "Lights", count=4), device("other", "acme_dimmer", "Other", count=4))
    room = project(page("main", pick), devices=two)
    piece, there = save(in_room(room), Picked("main"), "Piece").collection, project(devices=two)
    answers = {"child:lights:area:01": "02", "child:other:area:01": "03"}
    done = add(in_room(there), piece, match(piece, in_room(there), needs_of(piece), answers=answers), Spot("main"))
    # The list has the numbers of one of them, and the other is sent nothing.
    assert element(there, "pick").options[0]["value"] == 2
    assert [name for name, _params in does(there, "pick", "change")] == ["set_area_level", "not_connected_set_area_level"]
    assert done.to_check == []


def test_a_sent_list_lit_by_something_else_is_said():
    pick = control("pick", "select", options=[{"value": "1", "label": "Show"}], bindings={
        "do": {"change": [tell("recall_scene", scene="$value")]}, **shows("device.lights.source"),
    })
    said = problems(piece_of(pick), rival_room(), {
        "do:lights:recall_scene?scene=1": "activate_preset?preset=10"})
    assert said == [("Pick", "Source on Hall Lights has none of its choices, so it does not show which one is on.")]


# --- What a control draws, and what is no longer so ---


def meter(low, high, reading="hall.master", type_="gauge"):
    return control("go", type_, min=low, max=high, bindings=shows(f"device.{reading}"))


LOUD = {**RIVAL, "state_variables": {**RIVAL["state_variables"], "master": number(-80, 0)}}


def test_a_level_that_goes_past_what_shows_it_is_said():
    assert on("", driver=LOUD, control_=meter(0, 100)) == ["Master on Hall Lights goes from -80 to 0, and this control shows 0 to 100."]
    assert on("", driver=LOUD, control_=meter(-80, 0)) == []
    # A level meter that says nothing goes from -60 to 0.
    assert on("", driver=LOUD, control_=control("go", "level_meter", bindings=shows("device.hall.master"))) == [
        "Master on Hall Lights goes from -80 to 0, and this control shows -60 to 0."]


def test_a_list_says_which_of_its_choices_never_show():
    pick = control("go", "select", options=[{"value": "2", "label": "PC"}, {"value": "9", "label": "Aux"}], bindings={
        "do": {"change": [{"action": "state.set", "key": "var.x", "value": "$value"}]}, **shows("device.hall.source")})
    assert on("", control_=pick) == ["Source on Hall Lights is never Aux, so it does not show when that is on."]


def test_what_a_person_had_to_look_at_goes_once_the_control_does_something_else():
    room = rival_room()
    record = recorded(piece_of(go(tell("set_master", level=50))), room)
    assert [one.note for one in left_in(in_room(room), record).to_check] == [
        "Sends 50, which was on a scale of 0 to 100. Set Master on Hall Lights takes 0 to 255."]
    element(room, "go").bindings["do"]["press"][0]["params"] = {"level": 128}
    assert left_in(in_room(room), record).to_check == []


def test_a_level_a_condition_waits_for_on_another_scale_is_said():
    acme = {**ACME, "state_variables": {**ACME["state_variables"], "master": number(0, 100)}}
    both = Installed(lambda one: {"acme_dimmer": acme, "rival_lights": LOUD}[one.driver])
    loud = {**go(tell("power_on")), "visible_when": {"key": "device.lights.master", "operator": "gt", "value": 50}}
    room = project(page("main", loud), devices=(device("lights", "acme_dimmer", "Lights"),))
    piece = save(in_room(room, both), Picked("main"), "Piece").collection
    done = add(in_room(rival_room(), both), piece, asked(piece, rival_room(), installed=both), Spot("main"))
    assert [one.note for one in done.to_check] == [
        "Compares Master with 50, which was on a scale of 0 to 100. On Hall Lights it goes from -80 to 0."]


def test_a_group_is_sent_what_each_of_its_devices_takes():
    room = rival_room()
    group = type(room).model_fields["device_groups"].annotation.__args__[0]
    room.device_groups.append(group(id="all", name="All Lights", device_ids=["hall"]))
    record = recorded(piece_of(go(tell("power_on"))), room)
    sent = {"action": "group.command", "group": "all", "command": "select_source", "params": {"source": "1"}}
    room.ui.pages[-1].elements = [UIElement.model_validate(control("go", bindings=press(sent)))]
    assert [one.note for one in problems_in(in_room(room), record)] == [
        "Select Source: Input is required.", "Select Source on Hall Lights has no Source."]
