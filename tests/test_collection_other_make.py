"""A collection added to another make of device: which device, what is the same
and used without asking, what is asked, and what is written."""

import pytest

from openavc.core.collection_connect import connect, waiting
from openavc.core.collection_connect import questions as later_questions
from openavc.core.collection_match import match
from openavc.core.collection_needs import needs_of
from openavc.core.collection_place import Spot
from openavc.core.collection_add import add
from openavc.core.collection_problems import problems_in
from openavc.core.collection_record import record_of
from openavc.core.collection_room import Installed
from openavc.core.collection_save import Picked, save
from tests.collection_helpers import control, device, element, page, project, shows
from tests.collection_makes import (
    ACME, INSTALLED, LIGHTS, RIVAL, asked, command, does, go, in_room, listing, number, piece_of, problems, put_in, questions,
    recorded, rival_room, tell,
)

DO = "do:lights:"
ON, OFF = f"{DO}set_blackout?state=1", f"{DO}set_blackout?state=0"
AREA = f"{DO}set_area_level?level=%24&area="
CHILD = "child:lights:area:02"


def saved_from(room, installed=INSTALLED):
    return save(in_room(room, installed), Picked("main"), "Piece").collection


def lights_like(**commands):
    """The Rival, with these commands and no others."""
    held = {**RIVAL, "commands": commands}
    return Installed(lambda one: {"acme_dimmer": ACME, "rival_lights": held}[one.driver])


def level_slider(**more):
    return control("level", "slider", min=0, max=100, bindings={
        "do": {"change": [tell("set_area_level", area=2, level="$value")]}, **shows("device.lights.area.02.level"), **more,
    })


# --- Which device ---


def device_choice(piece, room, installed=INSTALLED, **answers):
    return match(piece, in_room(room, installed), needs_of(piece), answers=answers).choices[LIGHTS]


def test_every_device_is_there_to_pick_with_its_make():
    piece = piece_of(go(tell("power_on"), tell("set_blackout", state="1")))
    room = rival_room(device("hall", "rival_lights", "Hall"), device("own", "acme_dimmer", "Own"))
    choice = device_choice(piece, room)
    assert [(o.id, o.note) for o in choice.options] == [("own", "Acme Dimmer"), ("hall", "Rival Lights, a different brand or model")]
    assert (choice.chosen, choice.ask) == ("own", False)


def test_the_other_make_can_be_picked_while_one_of_the_same_is_there():
    piece = piece_of(go(tell("power_on")))
    room = rival_room(device("hall", "rival_lights", "Hall"), device("own", "acme_dimmer", "Own"))
    done = match(piece, in_room(room), needs_of(piece), answers={LIGHTS: "hall"})
    assert done.chosen(LIGHTS) == "hall" and "lights" in done.stand_ins


@pytest.mark.parametrize("category, whole, part", [("lighting", "hall", "hall"), ("", "hall", ""), ("audio", "", "")])
def test_another_make_of_the_same_sort_is_picked_to_be_looked_at_and_one_of_another_sort_never_is(category, whole, part):
    """One that does not say its sort is where it does all of it."""
    installed = Installed(lambda one: {**RIVAL, "category": category})
    all_of_it = device_choice(piece_of(go(tell("power_on"))), rival_room(), installed)
    some = device_choice(piece_of(go(tell("power_on"), tell("fade", seconds=1))), rival_room(), installed)
    assert (all_of_it.chosen, all_of_it.ask, some.chosen, some.ask) == (whole, True, part, True)


def test_one_of_another_sort_comes_last_and_says_what_it_is():
    installed = Installed(lambda one: {**RIVAL, "category": "audio"} if one.id == "amp" else RIVAL)
    choice = device_choice(piece_of(go(tell("power_on"))), rival_room(device("amp", "rival_lights"), device("hall", "rival_lights")), installed)
    assert [(one.id, one.note) for one in choice.options] == [
        ("hall", "Rival Lights, a different brand or model"), ("amp", "Rival Lights, a different kind of device")]


@pytest.mark.parametrize("category, chosen, ask", [("lighting", "hall", True), ("audio", "", False), ("", "", False)])
def test_one_with_nothing_in_common_is_picked_to_be_looked_at_when_it_is_the_only_one_of_the_same_sort(category, chosen, ask):
    installed = Installed(lambda one: {**RIVAL, "category": category})
    choice = device_choice(piece_of(go(tell("fade", seconds=1))), rival_room(), installed)
    assert (choice.chosen, choice.ask, [o.id for o in choice.options]) == (chosen, ask, ["hall"])


def test_of_several_of_the_same_sort_none_is_picked_when_nothing_says_which():
    room = rival_room(device("hall", "rival_lights"), device("bar", "rival_lights"))
    choice = device_choice(piece_of(go(tell("fade", seconds=1))), room, Installed(lambda one: {**RIVAL, "category": "lighting"}))
    assert (choice.chosen, choice.ask) == ("", True)


def test_two_that_are_of_no_other_sort_are_not_of_the_same():
    piece = piece_of(go(tell("fade", seconds=1)))
    piece.devices["lights"].category = "utility"
    choice = device_choice(piece, rival_room(), Installed(lambda one: {**RIVAL, "category": "utility"}))
    assert (choice.chosen, choice.ask) == ("", True)


def test_one_whose_driver_is_not_installed_is_not_offered():
    assert device_choice(piece_of(go(tell("fade"))), rival_room(), Installed(lambda one: {})).options == []


def test_the_one_with_the_most_of_it_comes_first():
    less = {**RIVAL, "commands": {"power_on": {}}}
    installed = Installed(lambda one: {"rival_lights": RIVAL, "less": less}[one.driver])
    piece = piece_of(go(tell("power_on"), tell("set_master", level=1), tell("fade", seconds=1)))
    room = rival_room(device("a", "less"), device("b", "rival_lights"))
    assert [o.id for o in device_choice(piece, room, installed).options] == ["b", "a"]


# --- The same, used without asking ---


def test_a_listed_value_goes_by_its_label_and_not_by_its_code():
    room, piece = rival_room(), piece_of(go(tell("select_source", source="1")))
    assert questions(piece) == {} and problems(piece, room) == []
    assert does(room) == [("select_source", {"input": "2"})]


def test_a_value_only_the_codes_agree_on_is_asked():
    other = lights_like(select_source=command("Select Source", source=listing(("1", "Aux"), ("2", "DVI"), required=True)))
    choice = asked(piece_of(go(tell("select_source", source="1"))), rival_room(), installed=other).choices[f"{DO}select_source?source=1"]
    assert (choice.chosen, choice.ask, [o.name for o in choice.options][:2]) == ("", True, ["Select Source: Aux", "Select Source: DVI"])


@pytest.mark.parametrize("there, sure", [
    ({"look": number(1, 50)}, True),
    ({"number": number(1, 50)}, True),  # says no more than the command does
    ({"fade_ms": number(1, 50)}, False),  # the only one left, and something else
    ({"look": listing(("3", "Three"))}, False),
    ({"look": number(1, 50), "bank": number(1, 9, required=True)}, False),  # needs what nothing gives it
    ({"look": number(1, 50), "bank": number(1, 9)}, True),
])
def test_a_command_of_the_same_name_is_the_same_only_with_a_place_for_everything(there, sure):
    piece, installed = piece_of(go(tell("recall_look", look=3))), lights_like(look_recall=command("Look Recall", **there))
    choice = asked(piece, rival_room(), installed=installed).choices[f"{DO}recall_look?look=3"]
    assert (choice.chosen, choice.ask) == (("look_recall", False) if sure else ("", choice.options != []))


def test_the_order_of_the_sides_of_a_route_is_never_guessed():
    acme = {**ACME, "commands": {"route": command("Route", source=number(1, 9), output=number(1, 9))}}
    rival = {**RIVAL, "commands": {"route": command("Route", output=number(1, 9), input=number(1, 9))}}
    installed = Installed(lambda one: {"acme_dimmer": acme, "rival_lights": rival}[one.driver])
    piece = saved_from(project(page("main", go(tell("route", source=1, output=2))), devices=(device("lights", "acme_dimmer"),)), installed)
    room = rival_room()
    add(in_room(room, installed), piece, asked(piece, room, installed=installed), Spot("main"))
    assert does(room) == [("route", {"input": 1, "output": 2})]


# --- What is asked ---


def test_each_thing_the_buttons_do_is_asked_once_with_the_buttons_it_is_for():
    macro = {"id": "m", "name": "Doors", "steps": [tell("set_blackout", state="1")]}
    piece = piece_of(
        go(tell("set_blackout", state="1"), {"action": "macro", "macro": "m"}), go(tell("set_blackout", state="1"), id_="dark"),
        go(tell("set_blackout", state="0"), id_="light"), macros=[macro],
    )
    choices = {one.key: one for one in asked(piece, rival_room()).questions}
    assert {key: (one.name, one.used_by) for key, one in choices.items()} == {
        ON: ("Set Blackout: On", ["Go", "Dark", "Doors (step 1)"]), OFF: ("Set Blackout: Off", ["Light"])}
    assert [o.name for o in choices[OFF].options][:2] == ["Blackout Off", "Blackout On"]


def test_one_command_for_on_and_off_can_be_two_and_two_can_be_one():
    piece = piece_of(go(tell("set_blackout", state="1")), go(tell("set_blackout", state="0"), id_="light"))
    room = rival_room()
    assert problems(piece, room, {ON: "blackout_on", OFF: "blackout_off"}) == []
    assert does(room) + does(room, "light") == [("blackout_on", {}), ("blackout_off", {})]
    back = Installed(lambda one: {"acme_dimmer": RIVAL, "rival_lights": ACME}[one.driver])
    offered = asked(piece_of(go(tell("power_on"))), rival_room(), installed=back)
    assert offered.questions == []


def test_a_scene_can_be_a_preset_with_another_code():
    room = rival_room()
    put_in(piece_of(go(tell("recall_scene", scene="1"))), room, {f"{DO}recall_scene?scene=1": "activate_preset?preset=10"})
    assert does(room) == [("activate_preset", {"preset": "10"})]


def test_the_other_values_of_what_was_picked_come_first_for_the_next():
    piece = piece_of(go(tell("recall_scene", scene="1"), tell("recall_scene", scene="2")))
    done = asked(piece, rival_room(), {f"{DO}recall_scene?scene=2": "activate_preset?preset=11"})
    choice = done.choices[f"{DO}recall_scene?scene=1"]
    assert (choice.chosen, {o.name for o in choice.options[:2]}) == ("", {"Activate Preset: Bright", "Activate Preset: Movie"})
    third = asked(piece_of(go(tell("select_source", source="2"), tell("fade", seconds=1))), rival_room()).choices[f"{DO}fade?seconds=1"]
    assert third.options[0].name == "Fade"


def test_of_eight_numbers_the_first_is_asked_and_the_rest_take_its_answer():
    buttons = [go(tell("recall_look", look=n), id_=f"look_{n}") for n in range(1, 9)]
    installed = lights_like(go_to=command("Go To", step=number(1, 99, required=True)), power_on=command("Power On"))
    piece, room = piece_of(*buttons), rival_room()
    first, = asked(piece, room, installed=installed).questions
    assert first.name == "Recall Look: 1"
    given = {first.key: "go_to"}
    place, = asked(piece, room, given, installed).questions
    assert (place.name, place.chosen, len(place.used_by)) == ("Recall Look: Look", "step", 8)
    add(in_room(room, installed), piece, asked(piece, room, {**given, place.key: "step"}, installed), Spot("main"))
    assert [does(room, f"look_{n}")[0] for n in (1, 8)] == [("go_to", {"step": 1}), ("go_to", {"step": 8})]


def test_everything_the_device_can_do_is_there_to_pick_with_what_it_asks_for():
    choice = asked(piece_of(go(tell("set_blackout", state="1"))), rival_room()).choices[ON]
    assert {o.id.partition("?")[0] for o in choice.options} == RIVAL["commands"].keys()
    assert {("Set Zone Level", "Also asks for Zone and Value."), ("Look Recall", "Also asks for Number.")} <= {(o.name, o.note) for o in choice.options}


def test_the_answer_is_used_everywhere():
    macro = {"id": "m", "name": "Start", "steps": [tell("fade", seconds=2)]}
    script = 'from openavc import devices\n\n\nasync def up():\n    await devices.send("lights", "fade", {"seconds": 2})\n'
    piece = piece_of(
        go(tell("fade", seconds=2), {"action": "macro", "macro": "m"}, {"action": "script.call", "script": "room", "function": "up"}),
        macros=[macro], scripts={"room": script})
    room = rival_room()
    done = put_in(piece, room, {f"{DO}fade?seconds=2": "blackout_on"})
    pressed = element(room, "go").bindings["do"]["press"][0]
    assert (pressed["command"], pressed["params"]) == ("blackout_on", {})
    assert (room.macros[0].steps[0].command, room.macros[0].steps[0].params) == ("blackout_on", {})
    assert 'devices.send("hall", "blackout_on", {})' in done.scripts["room.py"]


def test_left_without_an_answer_it_sends_nothing_and_is_kept_as_it_was_saved():
    room = rival_room()
    done = put_in(piece_of(go(tell("fade", seconds=2), tell("power_on"))), room, {f"{DO}fade?seconds=2": ""})
    assert does(room) == [("not_connected_fade", {"seconds": 2}), ("power_on", {})] and done.waiting == []


# --- Child entities ---


def test_a_child_entity_can_be_one_of_another_type_and_the_next_free_one_is_suggested():
    piece, room = piece_of(level_slider()), rival_room()
    given = {AREA: "set_zone_level"}
    choice, = asked(piece, room, given).questions
    assert (choice.key, choice.chosen, choice.options[0].name) == ("child:lights:area:02", "zone:01", "Zone 01")
    put_in(piece, room, {**given, choice.key: "zone:03"})
    assert does(room, "level", "change") == [("set_zone_level", {"zone": 3, "value": "$value"})]
    assert element(room, "level").bindings["show"]["value"]["key"] == "device.hall.zone.03.level"


def test_left_for_later_with_everything_about_it_a_child_entity_keeps_its_id():
    piece, room = piece_of(level_slider()), rival_room()
    done = put_in(piece, room, {CHILD: "", AREA: "", "reading:lights:area.*.level": ""})
    assert does(room, "level", "change") == [("not_connected_set_area_level", {"area": 2, "level": "$value"})]
    assert [one.key for one in done.waiting] == [CHILD]
    assert element(room, "level").bindings["show"]["value"]["key"] == "device.hall.not_connected_area.02.level"


@pytest.mark.parametrize("name, count, chosen", [("Stage", 4, "zone:04"), ("Balcony", 4, "zone:01"), ("Balcony", 1, "zone:01")])
def test_a_child_entity_is_known_by_its_name_or_as_the_only_one(name, count, chosen):
    acme = {**device("lights", "acme_dimmer", "Lights", count=4), "child_entities": {"area": {"02": {"label": name}}}}
    piece = saved_from(project(page("main", level_slider()), devices=(acme,)))
    names = {"zone": {"04": {"label": "Stage"}}} if count > 1 else {}
    room = rival_room({**device("hall", "rival_lights", "Hall", count=count), "child_entities": names})
    choice = asked(piece, room, {AREA: "set_zone_level"}).choices[CHILD]
    assert (choice.chosen, choice.ask) == (chosen, (name, count) == ("Balcony", 4))


# --- What a status is compared with ---


def looks_at(reading, value, **more):
    return go(tell("power_on"), look={"key": f"device.lights.{reading}", "condition": {"equals": value}, **more})


def equals(room):
    look = element(room, "go").bindings["show"]["look"]
    return look["key"], look["condition"]["equals"]


def test_a_status_value_goes_by_its_label():
    room = rival_room()
    assert problems(piece_of(looks_at("power", "on")), room) == []
    assert equals(room) == ("device.hall.power", "active")


def test_one_it_does_not_say_is_asked_and_can_be_picked():
    piece, room = piece_of(looks_at("blackout", True)), rival_room()
    key = "value:lights:blackout=true"
    assert questions(piece) == {key: ("Blackout is On", "")}
    put_in(piece, room, {key: "dark"})
    assert equals(room) == ("device.hall.blackout", "dark")


def test_what_a_status_is_compared_with_follows_the_command_that_sets_it():
    look = {"key": "device.lights.scene", "states": {"1": {"text": "Show"}, "2": {"text": "Bright"}}}
    piece, room = piece_of(go(tell("recall_scene", scene="1"), look=look)), rival_room()
    put_in(piece, room, {f"{DO}recall_scene?scene=1": "activate_preset?preset=10", "reading:lights:scene": "preset"})
    assert element(room, "go").bindings["show"]["look"] == {
        "key": "device.hall.preset", "states": {"10": {"text": "Show"}, "11": {"text": "Bright"}}}


def test_two_values_that_are_one_there_keep_both_looks():
    look = {"key": "device.lights.blackout", "states": {"true": {"text": "Dark"}, "false": {"text": "Lit"}}}
    room = rival_room()
    put_in(piece_of(go(tell("power_on"), look=look)), room, {"value:lights:blackout=true": "dark", "value:lights:blackout=false": "dark"})
    assert element(room, "go").bindings["show"]["look"]["states"] == {"dark": {"text": "Dark"}, "false": {"text": "Lit"}}


def test_the_values_a_macro_waits_for_and_starts_on_and_a_toggle_follow():
    macro = {"id": "m", "name": "Start", "steps": [
        {"action": "wait_until", "condition": {"key": "device.lights.power", "operator": "eq", "value": "on"}, "timeout": 5},
    ], "triggers": [{"id": "t", "type": "state_change", "state_key": "device.lights.power", "state_operator": "eq", "state_value": "off"}]}
    toggle = {**tell("power_on"), "mode": "toggle", "toggle_key": "device.lights.power", "toggle_value": "on", "off_action": tell("power_on")}
    room = rival_room()
    put_in(piece_of(go(toggle, {"action": "macro", "macro": "m"}), macros=[macro]), room)
    step, trigger = room.macros[0].steps[0], room.macros[0].triggers
    assert step.condition.value == "active" and [one.state_value for one in trigger] in ([], ["standby"])
    now = element(room, "go").bindings["do"]["press"][0]
    assert (now["toggle_key"], now["toggle_value"]) == ("device.hall.power", "active")


# --- What a control lists ---


def dropdown(*values, id_="pick", type_="select", field="options", send_="select_source", name="source", **show):
    rows = [{"value": value, "label": f"Row {value}"} for value in values]
    return control(id_, type_, **{field: rows}, bindings={"do": {"change": [tell(send_, **{name: "$value"})]}, "show": show})


@pytest.mark.parametrize("type_, field", [("select", "options"), ("list", "items")])
def test_the_choices_of_a_list_follow_what_it_sends(type_, field):
    room = rival_room()
    put_in(piece_of(dropdown("1", "2", type_=type_, field=field, value={"key": "device.lights.source"})), room)
    now = element(room, "pick").model_dump()
    assert [row["value"] for row in now[field]] == ["2", "1"]
    assert does(room, "pick", "change") == [("select_source", {"input": "$value"})]


def test_choices_that_would_each_need_a_command_of_their_own_send_nothing_and_are_said():
    piece, room = piece_of(dropdown("1", "0", send_="set_blackout", name="state")), rival_room()
    assert problems(piece, room, {ON: "blackout_on", OFF: "blackout_off"}) == [
        ("Pick", "One list cannot send what you chose for Set Blackout on Hall Lights. Use a button for each choice.")]
    assert does(room, "pick", "change") == [("not_connected_set_blackout", {"state": "$value"})]


def test_a_list_for_two_devices_goes_to_the_one_that_takes_it_as_it_is():
    pick = dropdown("1", "2")
    pick["bindings"]["do"]["change"].append({**tell("select_source", source="$value"), "device": "own"})
    held = device("own", "acme_dimmer", "Own")
    piece = saved_from(project(page("main", pick), devices=(device("lights", "acme_dimmer", "Lights"), held)))
    there = rival_room(device("hall", "rival_lights", "Hall Lights"), held)
    record = recorded(piece, there, {"device:own": "own"})
    assert [row["value"] for row in element(there, "pick").options] == ["1", "2"]
    assert [name for name, _params in does(there, "pick", "change")] == ["not_connected_select_source", "select_source"]
    assert [one.note for one in problems_in(in_room(there), record)] == [
        "One list cannot send what you chose for Select Source on Hall Lights. Use a button for each choice."]


# --- The same driver, and later ---


def test_the_same_driver_asks_nothing_more():
    piece = piece_of(go(tell("set_blackout", state="1"), tell("fade", seconds=1)), level_slider())
    room = project(devices=(device("other", "acme_dimmer", count=4),))
    result = match(piece, in_room(room), needs_of(piece))
    assert ([one.key for one in result.questions], result.stand_ins) == (["child:lights:area:02"], {})


def test_the_same_driver_without_one_of_the_commands_asks_only_about_that():
    less = {**ACME, "commands": {name: held for name, held in ACME["commands"].items() if name != "fade"}}
    room = project(devices=(device("other", "acme_dimmer", "Other", count=4),))
    piece = piece_of(go(tell("select_source", source="1"), tell("fade", seconds=1)), level_slider())
    done = asked(piece, room, {LIGHTS: "other"}, Installed(lambda one: less))
    assert [one.name for one in done.questions] == ["Area 02", "Fade: 1"]


def later(piece):
    """Added to a project without the lights, which are then there."""
    room = project()
    done = add(in_room(room), piece, match(piece, in_room(room), needs_of(piece)), Spot("main"))
    record = record_of(in_room(room), "one", "Piece", done)
    room.devices.append(rival_room().devices[0])
    return room, record


OPEN = "device:not_connected_lights"


def test_connected_later_it_is_the_same_as_connected_on_adding():
    piece = piece_of(go(tell("select_source", source="1"), look={"key": "device.lights.power", "condition": {"equals": "on"}}),
                     go(tell("set_blackout", state="1"), id_="dark"), level_slider())
    answers = {ON: "blackout_on", AREA: "set_zone_level", CHILD: "zone:03"}
    at_once = rival_room()
    at_once_record = recorded(piece, at_once, answers)
    room, record = later(piece)
    given = {OPEN: "hall", **{key.replace(":lights:", ":not_connected_lights:"): value for key, value in answers.items()}}
    connect(in_room(room), record, given)
    assert [e.model_dump() for e in room.ui.pages[0].elements] == [e.model_dump() for e in at_once.ui.pages[0].elements]
    assert record.waiting == {} and list(record.made_for) == ["hall"] and record.made_for == at_once_record.made_for


def test_what_was_answered_stays_on_the_list_until_it_is_connected():
    room, record = later(piece_of(go(tell("power_on"), tell("set_blackout", state="1"), tell("fade", seconds=1))))
    given = {OPEN: "hall", "do:not_connected_lights:set_blackout?state=1": "blackout_on", "do:not_connected_lights:fade?seconds=1": ""}
    held = {one.key: (one.chosen, one.ask) for one in later_questions(in_room(room), record, given)}
    assert {key: held[key][0] for key in given} == given and [one.key for one in waiting(in_room(room), record)] == [OPEN]


# --- What was left for later ---


@pytest.mark.parametrize("scenes, picked", [(2, ""), (150, "s7")])
def test_a_value_of_too_many_to_list_with_the_command_is_asked_once_it_is_picked(scenes, picked):
    values = [(f"s{n}", f"Scene {n}") for n in range(1, scenes + 1)]
    installed = lights_like(set_scene=command("Set Scene", scene=listing(*values, required=True)))
    piece, room = piece_of(go(tell("fade", seconds=2))), rival_room()
    offered = sorted(one.id for one in asked(piece, room, installed=installed).questions[0].options)
    if not picked:
        assert offered == ["set_scene?scene=s1", "set_scene?scene=s2"]
        return
    assert offered == ["set_scene"]
    given = {f"{DO}fade?seconds=2": "set_scene"}
    value, = asked(piece, room, given, installed).questions
    assert (value.name, value.used_by, value.chosen) == ("Set Scene: Scene", ["Go"], "")
    add(in_room(room, installed), piece, asked(piece, room, {**given, value.key: picked}, installed), Spot("main"))
    assert does(room) == [("set_scene", {"scene": picked})]


def test_a_setting_that_goes_nowhere_can_be_left_out():
    installed = lights_like(go_to=command("Go To", step=number(1, 99), bank=number(1, 99)))
    piece, room = piece_of(go(tell("recall_look", look=3))), rival_room()
    given = {f"{DO}recall_look?look=3": "go_to"}
    place, = asked(piece, room, given, installed).questions
    assert [one.name for one in place.options] == ["Step", "Bank", "Leave it out"]
    add(in_room(room, installed), piece, asked(piece, room, {**given, place.key: place.options[-1].id}, installed), Spot("main"))
    assert does(room) == [("go_to", {})]


def test_a_family_takes_the_first_answer_only_where_that_has_a_place_for_the_number():
    piece = piece_of(*(go(tell("recall_look", look=n), id_=f"look_{n}") for n in (1, 2)))
    first, second = f"{DO}recall_look?look=1", f"{DO}recall_look?look=2"
    given = asked(piece, rival_room(), {first: "blackout_on"}, lights_like(blackout_on=command("Blackout On"), dim=command("Dim")))
    assert (given.chosen(second), given.choices[second].ask) == ("", True)


def test_on_by_itself_is_asked_where_the_device_says_a_word():
    """A light that is lit while a status is on, on a device whose word for off is as good as on."""
    piece = piece_of({**go(tell("power_on")), "visible_when": {"key": "device.lights.blackout", "operator": "truthy"}})
    room, key = rival_room(), "value:lights:blackout=true"
    assert questions(piece) == {key: ("Blackout is On", "")}
    put_in(piece, room, {key: "dark"})
    seen = element(room, "go").visible_when
    assert (seen["key"], seen["operator"], seen["value"]) == ("device.hall.blackout", "eq", "dark")


def left(record, room, answers=None):
    """What there is still to choose, by its key."""
    return {one.key: one.chosen for one in later_questions(in_room(room), record, answers) if one.ask}


def test_what_was_left_for_later_is_asked_again_and_is_then_as_if_it_was_answered_at_once():
    look = {"key": "device.lights.blackout", "condition": {"equals": True}}
    hours = control("hours", "label", bindings=shows("device.lights.lamp_hours"))
    piece = piece_of(go(tell("fade", seconds=2), tell("power_on"), look=look), hours, level_slider())
    answers = {
        f"{DO}fade?seconds=2": "blackout_on", AREA: "set_zone_level", CHILD: "zone:03",
        "value:lights:blackout=true": "dark", "reading:lights:lamp_hours": "lamp_time",
    }
    at_once, room = rival_room(), rival_room()
    whole = recorded(piece, at_once, answers)
    record = recorded(piece, room, dict.fromkeys(answers, "") | {"reading:lights:area.*.level": ""})
    assert equals(room) == ("device.hall.blackout", "not_connected_true")
    given = {key.replace(":lights:", ":hall:"): value for key, value in answers.items()}
    # What it reports has the very same name, and so is known.
    assert left(record, room).keys() == given.keys()
    connect(in_room(room), record, given)
    assert left(record, room) == {} and problems_in(in_room(room), record) == problems_in(in_room(at_once), whole)
    assert room.ui.model_dump() == at_once.ui.model_dump() and record.made_for == whole.made_for


def test_only_what_is_left_is_asked_and_what_is_settled_stays_as_somebody_changed_it():
    piece, room = piece_of(go(tell("fade", seconds=2)), go(tell("set_blackout", state="1"), id_="dark")), rival_room()
    record = recorded(piece, room, {ON: "blackout_on", f"{DO}fade?seconds=2": ""})
    element(room, "dark").bindings["do"]["press"][0]["command"] = "blackout_off"
    assert left(record, room) == {"do:hall:fade?seconds=2": ""}
    connect(in_room(room), record, {"do:hall:fade?seconds=2": "power_on"})
    assert does(room) + does(room, "dark") == [("power_on", {}), ("blackout_off", {})]


def test_what_was_set_by_hand_or_deleted_is_not_asked_any_more():
    piece, room = piece_of(go(tell("fade", seconds=2)), go(tell("set_blackout", state="1"), id_="dark")), rival_room()
    record = recorded(piece, room, {ON: "", f"{DO}fade?seconds=2": ""})
    element(room, "go").bindings["do"]["press"][0].update(command="power_on", params={})
    assert left(record, room).keys() == {"do:hall:set_blackout?state=1"}
    room.ui.pages[-1].elements = [one for one in room.ui.pages[-1].elements if one.id != "dark"]
    assert left(record, room) == {} and problems_in(in_room(room), record) == []


def test_an_answer_taken_back_is_asked_again():
    """One of a list answered and the other not, so none of it is written, and then the first is cleared."""
    piece, room = piece_of(dropdown("1", "0", send_="set_blackout", name="state")), rival_room()
    record = recorded(piece, room, {ON: "blackout_on", OFF: ""})
    on, off = (key.replace(":lights:", ":hall:") for key in (ON, OFF))
    assert left(record, room).keys() == {off}
    connect(in_room(room), record, {on: ""})
    assert left(record, room).keys() == {on, off} and [name for name, _params in does(room, "pick", "change")] == ["not_connected_set_blackout"]


def test_a_device_with_a_colon_in_its_id_is_asked_about_and_finished_like_any_other():
    lights = project(page("main", go({**tell("fade", seconds=2), "device": "rack:1"})), devices=(device("rack:1", "acme_dimmer", "Lights"),))
    piece, room = saved_from(lights), rival_room(device("hall:2", "rival_lights", "Hall"))
    choice, = [key for key in match(piece, in_room(room), needs_of(piece)).choices if key.startswith("device:")]
    record = record_of(in_room(room), "one", "Piece", add(
        in_room(room), piece, match(piece, in_room(room), needs_of(piece), answers={choice: "hall:2"}), Spot("main")))
    fade, = left(record, room)
    connect(in_room(room), record, {fade: "blackout_on"})
    assert does(room) == [("blackout_on", {})] and left(record, room) == {}


def test_half_an_answer_sets_nothing_and_the_rest_is_asked_later():
    """The command is picked, and which setting the number goes to is not."""
    installed = lights_like(go_to=command("Go To", step=number(1, 99), bank=number(1, 99)))
    piece, room = piece_of(go(tell("recall_look", look=3))), rival_room()
    given = {f"{DO}recall_look?look=3": "go_to"}
    done = add(in_room(room, installed), piece, asked(piece, room, given, installed), Spot("main"))
    record = record_of(in_room(room, installed), "one", "Piece", done)
    assert does(room) == [("not_connected_recall_look", {"look": 3})]
    # What was picked is there to go on from.
    asks = {one.key: (one.chosen, one.unsure) for one in later_questions(in_room(room, installed), record, {})}
    assert asks["do:hall:recall_look?look=3"] == ("go_to", True) and "setting:hall:recall_look>go_to:look" in asks
    again = {"do:hall:recall_look?look=3": "go_to", "setting:hall:recall_look>go_to:look": "bank"}
    connect(in_room(room, installed), record, again)
    assert does(room) == [("go_to", {"bank": 3})]


def test_a_child_entity_left_open_waits_under_the_command_that_is_set():
    piece, room = piece_of(level_slider()), rival_room()
    record = recorded(piece, room, {AREA: "set_zone_level", CHILD: ""})
    assert does(room, "level", "change") == [("set_zone_level", {"zone": "not_connected_02", "value": "$value"})]
    choice, = waiting(in_room(room), record)
    assert (choice.key, choice.name) == ("child:hall:area:02", "Area 02")
    connect(in_room(room), record, {choice.key: "zone:04"})
    assert does(room, "level", "change") == [("set_zone_level", {"zone": 4, "value": "$value"})]
    assert waiting(in_room(room), record) == []


def test_the_answers_make_the_very_same_add_again():
    piece = piece_of(go(tell("set_blackout", state="1"), tell("power_on"), tell("fade", seconds=1)), level_slider())
    first, second = rival_room(), rival_room()
    done = put_in(piece, first, {ON: "blackout_on", AREA: "set_zone_level"})
    again = match(piece, in_room(second), needs_of(piece), answers=done.connected)
    assert again.questions == []
    add(in_room(second), piece, again, Spot("main"))
    assert first.model_dump() == second.model_dump()
