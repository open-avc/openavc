"""A collection used with another make of device: what is worked out, what is
asked, and what is said not to work."""

import pytest

from openavc.core.collection_add import add, outside
from openavc.core.collection_alike import alike, closest_first
from openavc.core.collection_connect import connect, waiting
from openavc.core.collection_match import match
from openavc.core.collection_place import Spot
from openavc.core.collection_record import record_of
from openavc.core.collection_room import Installed, Room
from openavc.core.collection_save import Picked, save
from tests.collection_helpers import NO_FILES, control, device, element, files, page, press, project, send


def values(*listed):
    return {"type": "enum", "values": [{"value": value, "label": label} for value, label in listed]}


def children(**readings):
    return {"id_format": {"type": "integer", "pad_width": 2}, "instances": {"count_from": "count"},
            "state_variables": {name: {"type": "number"} for name in readings}}


ACME = {
    "name": "Acme TV", "category": "display",
    "commands": {
        "power_on": {"label": "Power On"},
        "set_input": {"label": "Set Input", "params": {"input": values(("hdmi1", "HDMI 1"), ("vga", "VGA"), ("dp", "DisplayPort"))}},
        "recall_preset": {"label": "Recall Preset", "params": {"preset": {"type": "integer"}}},
        "mute_on": {"label": "Mute On"},
        "focus_in": {"label": "Focus In"},
        "set_volume": {"label": "Set Volume", "params": {"level": {"type": "integer", "min": 0, "max": 100}}},
        "set_level": {"label": "Set Level", "params": {
            "zone": {"type": "child_id", "child_type": "zone"}, "level": {"type": "number"}}},
    },
    "state_variables": {"power": {"type": "string"}, "input": {"type": "string"}, "lamp_hours": {"type": "integer"}},
    "child_entity_types": {"zone": children(level=1)},
}
RIVAL = {
    "name": "Rival TV", "category": "display",
    "commands": {
        "power_on": {"label": "Power On"},
        "set_input": {"label": "Set Input", "params": {"source": values(("31", "HDMI 1"), ("15", "PC"), ("90", "USB"))}},
        "preset_recall": {"label": "Preset Recall", "params": {"number": {"type": "integer", "required": True}}},
        "audio_mute_on": {"label": "Audio Mute On"}, "audio_mute_off": {"label": "Audio Mute Off"},
        "set_volume": {"label": "Set Volume", "params": {"level": {"type": "integer", "min": 0, "max": 50}}},
        "output_level": {"label": "Output Level", "params": {
            "output": {"type": "child_id", "child_type": "output"}, "level": {"type": "number"}}},
    },
    "state_variables": {"power": {"type": "string"}, "input": {"type": "string"}, "lamp_time": {"type": "integer"}},
    "child_entity_types": {"output": children(gain=1)},
}
INSTALLED = Installed(lambda one: {"acme_tv": ACME, "rival_tv": RIVAL}.get(one.driver, {}))
TV = "device:tv"


def button(*actions, **show):
    return control("go", bindings=press(*actions, **show))


def piece_of(*controls, scripts=None, **parts):
    """The controls saved from a project whose TV is an Acme."""
    room = project(page("main", *controls), devices=(device("tv", "acme_tv", "TV", count=4),), **parts)
    return save(Room(room, INSTALLED, files(scripts or {})), Picked("main"), "Piece").collection


def rival_room(*devices):
    return project(devices=devices or (device("wall", "rival_tv", "Wall TV", count=4),))


def asked(piece, room, **answers):
    given = {key.replace("__", ":"): value for key, value in answers.items()}
    return match(piece, Room(room, INSTALLED, NO_FILES), outside=outside(piece), answers=given)


def put_in(piece, room, **answers):
    return add(Room(room, INSTALLED, NO_FILES), piece, asked(piece, room, device__tv="wall", **answers), Spot("main"))


def pressed(room, id_="go"):
    action = element(room, id_).bindings["do"]["press"][0]
    return action["command"], action["params"]


# --- Names ---


@pytest.mark.parametrize("name, others, found", [
    ("recall_preset", ["preset_recall", "save_preset"], ("preset_recall", True)),
    ("HDMI 1", ["hdmi_1", "hdmi_2"], ("hdmi_1", True)),
    ("setInput", ["set_input"], ("set_input", True)),
    ("input_01", ["input_1"], ("input_1", True)),
    ("mute_on", ["audio_mute_on", "audio_mute_off"], ("audio_mute_on", False)),
    ("mute_on", ["mute_off"], ("", False)),
    ("volume", ["volume_up", "volume_down"], ("", False)),
    ("hdmi2", ["02", "2"], ("", False)),
    ("2", ["02"], ("", False)),
])
def test_a_name_is_known_by_its_words(name, others, found):
    assert tuple(alike([name], dict.fromkeys(others, ""))) == found


def test_the_closest_are_listed_first():
    assert closest_first(["focus_in"], {"mute": "Mute", "focus_near": "Focus Near"}) == ["focus_near", "mute"]


# --- Which device ---


def test_a_device_that_can_do_some_of_it_is_offered_with_what_it_lacks_and_never_chosen():
    piece = piece_of(button(send("tv", "power_on"), send("tv", "focus_in")))
    choice = asked(piece, rival_room()).choices[TV]
    assert (choice.chosen, choice.ask) == ("", True)
    assert [(o.id, o.note) for o in choice.options] == [("wall", "It uses another driver, with no Focus In.")]


@pytest.mark.parametrize("category, ask", [("display", True), ("audio", False), ("", False)])
def test_a_device_with_nothing_in_common_can_be_picked_and_is_asked_about_when_it_is_the_same_sort(category, ask):
    piece = piece_of(button(send("tv", "focus_in")))
    assert piece.devices["tv"].category == "display"
    room = Room(rival_room(), Installed(lambda one: {**RIVAL, "category": category}), NO_FILES)
    choice = match(piece, room).choices[TV]
    assert (choice.chosen, choice.ask) == ("", ask)
    assert [(o.id, o.note) for o in choice.options] == [("wall", "It uses another driver, with no Focus In.")]
    picked = match(piece, room, answers={TV: "wall", "command:tv:focus_in": "audio_mute_on"})
    assert picked.questions == [] and picked.stand_ins


def test_one_whose_driver_is_not_installed_is_not_offered():
    piece = piece_of(button(send("tv", "focus_in")))
    assert match(piece, Room(rival_room(), Installed(lambda _one: {}), NO_FILES)).choices[TV].options == []


def test_the_one_that_can_do_the_most_comes_first():
    piece = piece_of(button(send("tv", "power_on"), send("tv", "set_volume", level=1), send("tv", "focus_in")))
    less = {**RIVAL, "commands": {"power_on": {}}}
    installed = Installed(lambda one: {"rival_tv": RIVAL, "less_tv": less}[one.driver])
    room = Room(rival_room(device("a", "less_tv"), device("b", "rival_tv")), installed, NO_FILES)
    assert [o.id for o in match(piece, room).choices[TV].options] == ["b", "a"]


# --- What stands for what ---


def test_what_says_the_same_is_used_without_asking():
    room = rival_room()
    piece = piece_of(button(send("tv", "recall_preset", preset=3)))
    assert [c.key for c in asked(piece, room, device__tv="wall").questions] == []
    assert put_in(piece, room).to_check == []
    assert pressed(room) == ("preset_recall", {"number": 3})


def test_a_close_one_is_named_and_listed_first_and_never_chosen():
    room = rival_room()
    piece = piece_of(button(send("tv", "mute_on"), send("tv", "power_on")))
    question, = asked(piece, room, device__tv="wall").questions
    assert (question.key, question.name, question.chosen) == ("command:tv:mute_on", "Instead of Mute On", "")
    assert question.note == "Wall TV has no Mute On. The closest is Audio Mute On."
    assert question.options[0].id == "audio_mute_on"
    put_in(piece, room, command__tv__mute_on="audio_mute_on")
    assert pressed(room)[0] == "audio_mute_on"


def test_the_answer_is_used_everywhere():
    macro = {"id": "m", "name": "Start", "steps": [send("tv", "focus_in")]}
    script = 'from openavc import devices\n\n\nasync def go():\n    await devices.send("tv", "focus_in")\n'
    piece = piece_of(
        button(send("tv", "focus_in"), {"action": "macro", "macro": "m"}, {"action": "script.call", "script": "room", "function": "go"},
               send("tv", "power_on")),
        macros=[macro], scripts={"room": script}, **{})
    room = rival_room()
    done = put_in(piece, room, command__tv__focus_in="power_on")
    assert pressed(room)[0] == "power_on" and room.macros[0].steps[0].command == "power_on"
    assert 'devices.send("wall", "power_on")' in done.scripts["room.py"]
    assert [tuple(c) for c in done.to_check] == [("room.py", "It was written for Acme TV. Check that it works with Wall TV.")]


def test_left_without_an_answer_it_stays_and_is_said_by_the_control_it_is_on():
    room = rival_room()
    piece = piece_of(button(send("tv", "focus_in"), send("tv", "power_on")))
    done = put_in(piece, room, command__tv__focus_in="")
    assert pressed(room)[0] == "focus_in" and done.waiting == []
    assert [tuple(c) for c in done.to_check] == [("Go", "Wall TV has no Focus In. Choose another command for it.")]


def test_an_input_goes_by_its_label_and_so_does_what_it_is_compared_with():
    look = {"key": "device.tv.input", "condition": {"equals": "hdmi1"}}
    room = rival_room()
    piece = piece_of(button(send("tv", "set_input", input="hdmi1"), look=look))
    assert put_in(piece, room).to_check == []
    assert pressed(room) == ("set_input", {"source": "31"})
    assert element(room, "go").bindings["show"]["look"] == {"key": "device.wall.input", "condition": {"equals": "31"}}


def test_an_input_the_other_make_does_not_have_is_asked():
    room = rival_room()
    piece = piece_of(button(send("tv", "set_input", input="dp"), send("tv", "power_on")))
    question, = asked(piece, room, device__tv="wall").questions
    assert (question.name, question.chosen, question.note) == ("Instead of DisplayPort (Set Input)", "", "Wall TV has no DisplayPort.")
    assert [o.name for o in question.options] == ["HDMI 1", "PC", "USB"]
    put_in(piece, room, **{"option__tv__set_input.input.dp": "90"})
    assert pressed(room) == ("set_input", {"source": "90"})


def test_the_choices_of_a_dropdown_and_the_states_of_a_look_follow():
    pick = control("pick", "select", options=[{"value": "hdmi1", "label": "Laptop"}, {"value": "vga", "label": "Doc cam"}], bindings={
        "do": {"change": [send("tv", "set_input", input="$value")]},
        "show": {"look": {"key": "device.tv.input", "states": {"hdmi1": {"label": "Laptop"}, "other": {}}}},
    })
    room = rival_room()
    put_in(piece_of(pick), room, **{"option__tv__set_input.input.vga": "15"})
    now = element(room, "pick")
    assert [(o["value"], o["label"]) for o in now.model_dump()["options"]] == [("31", "Laptop"), ("15", "Doc cam")]
    assert list(now.bindings["show"]["look"]["states"]) == ["31", "other"]


def test_a_value_it_does_not_report_is_asked_and_said():
    room = rival_room()
    piece = piece_of(control("lamp", "label", bindings={"show": {"value": {"key": "device.tv.lamp_hours"}}}), button(send("tv", "power_on")))
    question, = asked(piece, room, device__tv="wall").questions
    assert (question.name, question.chosen) == ("Instead of Lamp Hours", "")
    done = put_in(piece, room, reading__tv__lamp_hours="")
    assert [tuple(c) for c in done.to_check] == [("Lamp", "Wall TV has no Lamp Hours. Choose another value for it.")]
    again = rival_room()
    put_in(piece, again, reading__tv__lamp_hours="lamp_time")
    assert element(again, "lamp").bindings["show"]["value"]["key"] == "device.wall.lamp_time"


def test_child_entities_called_something_else_follow_the_command():
    level = control("level", "slider", min=0, max=10, bindings={
        "do": {"change": [send("tv", "set_level", zone=2, level="$value")]}, "show": {"value": {"key": "device.tv.zone.02.level"}},
    })
    room = rival_room()
    piece = piece_of(level, button(send("tv", "power_on")))
    chosen = {"command__tv__set_level": "output_level", "reading__tv__zone.*.level": "gain"}
    child = asked(piece, room, device__tv="wall", **chosen).choices["child:tv:zone:02"]
    assert [o.id for o in child.options] == ["01", "02", "03", "04"] and child.options[0].name == "Output 01"
    put_in(piece, room, **chosen, child__tv__zone__02="03")
    now = element(room, "level").bindings
    assert (now["do"]["change"][0]["command"], now["do"]["change"][0]["params"]) == ("output_level", {"output": 3, "level": "$value"})
    assert now["show"]["value"]["key"] == "device.wall.output.03.gain"


def test_a_slider_with_another_range_is_said():
    fader = control("vol", "slider", min=0, max=100, bindings={"do": {"change": [send("tv", "set_volume", level="$value")]}})
    done = put_in(piece_of(fader), rival_room())
    assert [tuple(c) for c in done.to_check] == [("Vol", "Set Volume takes 0 to 50, and this control goes from 0 to 100.")]


def test_a_value_out_of_range_is_said_in_the_words_it_is_refused_with():
    done = put_in(piece_of(button(send("tv", "set_volume", level=80))), rival_room())
    assert [tuple(c) for c in done.to_check] == [("Go", "Set Volume: Level must be at most 50, got 80.")]


# --- The same driver, and later ---


def test_the_same_driver_asks_nothing_more():
    piece = piece_of(button(send("tv", "set_input", input="dp"), send("tv", "focus_in")))
    room = project(devices=(device("other", "acme_tv", count=4),))
    result = asked(piece, room)
    assert (result.questions, result.stand_ins) == ([], {})


def test_connected_later_to_another_make_it_is_worked_out_the_same_way():
    room = project()
    piece = piece_of(button(send("tv", "set_input", input="hdmi1"), send("tv", "focus_in")))
    done = add(Room(room, INSTALLED, NO_FILES), piece, asked(piece, room), Spot("main"))
    record = record_of(Room(room, INSTALLED, NO_FILES), "one", "Piece", done)
    room.devices.append(rival_room().devices[0])
    now = Room(room, INSTALLED, NO_FILES)
    given = {"device:not_connected_tv": "wall"}
    assert [c.name for c in waiting(now, record, given)] == ["TV (Acme TV)", "Instead of Focus In"]
    linked = connect(now, record, given)
    assert pressed(room) == ("set_input", {"source": "31"}) and record.waiting == {}
    assert [tuple(c) for c in linked.to_check] == [("Go", "Wall TV has no Focus In. Choose another command for it.")]


def test_what_was_answered_stays_on_the_list_until_it_is_connected():
    room = project()
    piece = piece_of(button(send("tv", "power_on"), send("tv", "mute_on"), send("tv", "focus_in")))
    done = add(Room(room, INSTALLED, NO_FILES), piece, asked(piece, room), Spot("main"))
    record = record_of(Room(room, INSTALLED, NO_FILES), "one", "Piece", done)
    room.devices.append(rival_room().devices[0])
    given = {
        "device:not_connected_tv": "wall", "command:not_connected_tv:mute_on": "audio_mute_on", "command:not_connected_tv:focus_in": "",
    }
    assert {c.key: c.chosen for c in waiting(Room(room, INSTALLED, NO_FILES), record, given)} == given


def test_the_answers_make_the_very_same_add_again():
    piece = piece_of(button(send("tv", "mute_on"), send("tv", "power_on"), send("tv", "focus_in")))
    first, second = rival_room(), rival_room()
    done = put_in(piece, first, command__tv__focus_in="")
    again = match(piece, Room(second, INSTALLED, NO_FILES), answers=done.connected)
    assert again.questions == []
    add(Room(second, INSTALLED, NO_FILES), piece, again, Spot("main"))
    assert first.model_dump() == second.model_dump()
