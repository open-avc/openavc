"""What is suggested on another make of device: the likeliest first and picked
where it is clear, everything else still there, and nothing used that a person
did not see."""

import pytest

from openavc.core.collection_add import add
from openavc.core.collection_connect import connect
from openavc.core.collection_place import Spot
from openavc.core.collection_record import record_of
from openavc.core.collection_room import Installed
from openavc.core.collection_save import Picked, save
from tests.collection_helpers import control, device, element, page, project, shows
from tests.collection_makes import asked, child, children, command, does, go, in_room, listing, number, rival_room, tell

DO, CHILD = "do:lights:", "child:lights:area:02"


def makes(mine, its):
    """Two makes that can do these things, and report what they set."""
    held = {"acme_dimmer": {"name": "Acme Dimmer", **mine}, "rival_lights": {"name": "Rival Lights", **its}}
    return Installed(lambda one: held[one.driver])


def saved_with(installed, *controls):
    room = project(page("main", *controls), devices=(device("lights", "acme_dimmer", "Lights", count=4),))
    return save(in_room(room, installed), Picked("main"), "Piece").collection


def both(mine, its, action, given=None):
    """The choice for one thing a button does, between two makes."""
    installed = makes(mine, its)
    return asked(saved_with(installed, go(action)), rival_room(), given, installed)


def one_of(mine, its, action):
    choice, = [one for key, one in both(mine, its, action).choices.items() if key.startswith("do:")]
    return choice


def only(**commands):
    return {"commands": commands}


# --- By what it is called ---


@pytest.mark.parametrize("mine, its, is_suggested", [
    ("Dim Lamp", "Dim Lamps All", False),
    ("Dim Lamp", "Dim Lamp Slowly", True),
    ("Start Show", "Read Start Show", False),
    ("Start Show", "Toggle Start Show", False),
    ("Start Show", "Stop Show", False),
    ("Home", "Set Home", False),
    ("Shade", "Shade On", True),
    ("Unshade Lamp", "Shade Lamp Off", True),
    ("Fan Level", "Fan Volume", True),
    ("Recall Scene", "Activate Preset", True),
    ("Recall Scene", "Save Preset", False),
    ("Start Show", "Wash", False),
])
def test_one_that_says_as_much_is_suggested_and_one_about_something_else_is_not(mine, its, is_suggested):
    choice = one_of(only(mine=command(mine)), only(its=command(its), other=command("Shade Everything Else")), tell("mine"))
    assert (choice.chosen, choice.ask) == ("its" if is_suggested else "", True)
    assert {one.id for one in choice.options} == {"its", "other"}


def test_the_word_for_the_child_entity_says_nothing_and_what_every_command_says_says_little():
    mine = {**only(dim=command("Dim Area", area=child("area"))), "child_entity_types": {"area": children()}}
    its = {"child_entity_types": {"circuit": children()}, **only(
        lamp_circuit=command("Lamp Circuit", circuit=child("circuit")), dim_circuit=command("Dim Circuit", circuit=child("circuit")),
        fan_circuit=command("Fan Circuit", circuit=child("circuit")))}
    choice = one_of(mine, its, tell("dim", area=2))
    assert (choice.chosen, choice.ask, choice.options[0].name) == ("dim_circuit", True, "Dim Circuit")


def test_two_that_are_as_close_are_first_and_neither_is_picked_unless_the_driver_puts_one_forward():
    its = only(dim_warm=command("Dim Warm"), wash=command("Wash"), dim_cold=command("Dim Cold"))
    choice = one_of(only(dim=command("Dim")), its, tell("dim"))
    assert (choice.chosen, [one.id for one in choice.options]) == ("", ["dim_cold", "dim_warm", "wash"])
    assert one_of(only(dim=command("Dim")), {**its, "quick_actions": ["dim_warm"]}, tell("dim")).chosen == "dim_warm"


def test_one_that_is_asked_about_before_it_is_sent_is_suggested_only_for_the_very_same():
    careful = {**command("Restart Lamps Now"), "confirm": "Restart it?"}
    choice = one_of(only(restart=command("Restart Lamps")), only(now=careful), tell("restart"))
    assert (choice.chosen, choice.options[0].id) == ("", "now")


def test_a_code_of_one_make_is_never_sent_to_the_other_unasked():
    mine = only(pick=command("Pick Look Source", source=listing("1", "2", required=True)))
    choice = one_of(mine, only(pick_look=command("Pick Look", source=number(1, 20, required=True))), tell("pick", source="2"))
    assert (choice.chosen, choice.options[0].name) == ("", "Pick Look: 2")


# --- By what the drivers say it changes ---


def sets(label, reading, value):
    return {**command(label), "sets": {reading: value}}


def test_what_a_command_is_declared_to_change_says_what_it_is():
    mine = {**only(dark=sets("Dark", "blackout", True)), "state_variables": {"blackout": {"type": "boolean"}}}
    its = {"state_variables": {"blackout": listing("closed", "open")}, **only(
        shut=sets("Shut", "blackout", "closed"), black=command("Black"), blackout_on=command("Blackout On"))}
    assert one_of(mine, its, tell("dark")).chosen == "blackout_on"


def test_a_status_is_the_one_that_the_command_picked_sets():
    looks = {"key": "device.lights.dimmed", "condition": {"equals": True}}
    mine = {**only(dim=sets("Dim", "dimmed", True)), "state_variables": {"dimmed": {"type": "boolean"}}}
    its = {**only(wash=sets("Wash", "low", True), burn=sets("Burn", "high", True)),
           "state_variables": {"high": {"type": "boolean"}, "low": {"type": "boolean"}}}
    installed = makes(mine, its)
    piece, reading = saved_with(installed, go(tell("dim"), look=looks)), "reading:lights:dimmed"
    assert asked(piece, rival_room(), installed=installed).choices[reading].chosen == ""
    for picked, status in (("wash", "low"), ("burn", "high")):
        choice = asked(piece, rival_room(), {f"{DO}dim": picked}, installed).choices[reading]
        assert (choice.chosen, choice.ask, len(choice.options)) == (status, True, 2)


# --- What it needs besides ---


def test_a_value_the_collection_has_nothing_for_is_written_in_and_has_to_be_one_it_takes():
    installed = makes(only(dim=command("Dim")), only(fade_to=command("Fade To", amount=number(0, 100, required=True))))
    piece, room = saved_with(installed, go(tell("dim"))), rival_room()
    given = {f"{DO}dim": "fade_to"}
    done = asked(piece, room, given, installed)
    choice, = done.questions
    assert (choice.name, choice.options, choice.typed) == ("Fade To: Amount", [], (True, 0, 100))
    assert [choice.can_be(text) for text in ("40", "101", "low")] == [True, False, False]
    add(in_room(room, installed), piece, asked(piece, room, {**given, choice.key: "40"}, installed), Spot("main"))
    assert does(room) == [("fade_to", {"amount": 40})]


# --- Child entities ---


def level_of(type_):
    return {"commands": {f"set_{type_}": command(f"Set {type_.title()} Level", **{type_: child(type_)}, level=number(0, 100, required=True))},
            "child_entity_types": {type_: children(level={"type": "integer"})}}


def two_types():
    """A make with two types of child entity that are as likely."""
    lamp, fan = level_of("lamp"), level_of("fan")
    return {name: {**lamp[name], **fan[name]} for name in lamp}


def slider():
    return control("level", "slider", min=0, max=100, bindings={
        "do": {"change": [tell("set_area", area=2, level="$value")]}, **shows("device.lights.area.02.level")})


def test_the_child_entity_is_asked_first_and_its_type_says_what_the_rest_are():
    installed = makes(level_of("area"), two_types())
    piece, room = saved_with(installed, slider()), rival_room()
    first = asked(piece, room, installed=installed)
    choice = first.questions[0]
    assert (choice.key, choice.chosen, len(choice.options)) == (CHILD, "", 8)
    given = {CHILD: "fan:03"}
    assert {key: one.chosen for key, one in asked(piece, room, given, installed).choices.items() if key != "device:lights"} == {
        CHILD: "fan:03", f"{DO}set_area?level=%24&area=": "set_fan", "reading:lights:area.*.level": "fan.*.level"}
    add(in_room(room, installed), piece, asked(piece, room, given, installed), Spot("main"))
    assert does(room, "level", "change") == [("set_fan", {"fan": 3, "level": "$value"})]
    assert element(room, "level").bindings["show"]["value"]["key"] == "device.hall.fan.03.level"


def test_the_first_one_says_the_type_whichever_was_answered_first():
    """The second was picked as a lamp, and then the first as a fan: the lamp is no answer any more."""
    installed = makes(level_of("area"), two_types())
    second = control("other", "slider", min=0, max=100, bindings={"do": {"change": [tell("set_area", area=3, level="$value")]}})
    piece, room = saved_with(installed, slider(), second), rival_room()
    other = CHILD.replace(":02", ":03")
    choices = asked(piece, room, {other: "lamp:01", CHILD: "fan:03"}, installed).choices
    assert (choices[CHILD].chosen, choices[f"{DO}set_area?level=%24&area="].chosen) == ("fan:03", "set_fan")
    assert {option.id.partition(":")[0] for option in choices[other].options} == {"fan"}


def test_the_next_one_that_nothing_uses_is_suggested_and_the_used_are_last():
    installed = makes(level_of("area"), level_of("lamp"))
    piece, room = saved_with(installed, slider()), rival_room()
    add(in_room(room, installed), piece, asked(piece, room, installed=installed), Spot("main"))
    choice = asked(piece, room, installed=installed).choices[CHILD]
    assert (choice.chosen, choice.ask) == ("lamp:02", True)
    assert [(one.id, one.note) for one in choice.options] == [
        ("lamp:02", ""), ("lamp:03", ""), ("lamp:04", ""), ("lamp:01", "Used in this project already")]


def test_a_status_of_another_type_can_be_picked_and_says_which_one():
    installed = makes(level_of("area"), two_types())
    piece, room = saved_with(installed, slider()), rival_room()
    given = {CHILD: "fan:03", "reading:lights:area.*.level": "lamp.*.level"}
    which, = [one for one in asked(piece, room, given, installed).questions if one.key.startswith("with:")]
    assert (which.chosen, len(which.options)) == ("", 4)
    add(in_room(room, installed), piece, asked(piece, room, {**given, which.key: "04"}, installed), Spot("main"))
    assert element(room, "level").bindings["show"]["value"]["key"] == "device.hall.lamp.04.level"


# --- Nothing unseen ---


def test_what_is_only_likely_is_never_connected_without_a_person():
    """Left for later with everything else, and then only the child entity is chosen."""
    installed = makes(level_of("area"), two_types())
    piece, room = saved_with(installed, slider(), go(tell("set_area", area=2, level=5))), rival_room()
    keys = asked(piece, room, installed=installed).choices.keys() - {"device:lights"}
    done = add(in_room(room, installed), piece, asked(piece, room, dict.fromkeys(keys, ""), installed), Spot("main"))
    record = record_of(in_room(room, installed), "one", "Piece", done)
    connect(in_room(room, installed), record, {CHILD.replace("lights", "hall"): "fan:03"})
    assert [name for name, _params in does(room)] == ["not_connected_set_area"]
