"""Adding a collection: what it connects to by itself, what is asked, and that every add stands alone."""

import pytest

from openavc.core.collection_children import child_words
from openavc.core.collection_place import Spot, spans
from openavc.core.collection_room import Files, Installed
from openavc.ui.page_geometry import absolute_placements
from openavc.ui.page_structure import page_issues
from tests.collection_helpers import (
    DISPLAY, DRIVERS, added, control, device, element, files, matched, page, press, project, saved, send, shows,
)

GO = control("go", bindings=press(send("display", "power_on")) | shows("device.display.power"))


def _one(*devices, **parts):
    """A Power button saved off an Acme display."""
    return saved(project(page("main", GO), devices=devices or (device("display", "acme_display", "Projector"),), **parts), "go").collection


def _level(zones: int = 4):
    fader = control("level", "fader", bindings={
        "do": {"change": [send("mixer", "set_level", zone=2, level="$value")]},
        "show": {"value": {"key": "device.mixer.zone.02.level"}},
    })
    return saved(project(page("main", fader), devices=(device("mixer", "acme_mixer", zones=zones),)), "level").collection


# --- Devices ---


def test_the_only_device_on_the_driver_is_the_one():
    room = project(devices=(device("main_screen", "acme_display"), device("mixer", "acme_mixer")))
    result = added(_one(), room)
    bindings = element(room, "go").bindings
    assert bindings["do"]["press"][0]["device"] == "main_screen"
    assert bindings["show"]["value"]["key"] == "device.main_screen.power"
    assert result.waiting == [] and matched(_one(), room).questions == []


def test_several_on_the_driver_is_one_question_with_the_likeliest_first():
    room = project(devices=(device("left", "acme_display"), device("right", "acme_display", "Projector")))
    question, = matched(_one(), room).questions
    assert (question.key, question.name, question.chosen) == ("device:display", "Projector (Acme Display)", "right")
    assert matched(_one(), room, answers={"device:display": "left"}).questions == []


def test_dropped_under_a_device_it_is_that_device():
    room = project(devices=(device("left", "acme_display"), device("right", "acme_display")))
    result = matched(_one(), room, under="right")
    assert (result.chosen("device:display"), result.questions) == ("right", [])


def _pair():
    room = project(
        page("main", control("a", bindings=press(send("left", "power_on"))), control("b", bindings=press(send("right", "power_on")))),
        devices=(device("left", "acme_display"), device("right", "acme_display")),
    )
    return saved(room).collection


def test_two_devices_under_their_own_names_need_no_question():
    room = project(devices=(device("x", "acme_display", "Right"), device("y", "acme_display", "Left")))
    result = matched(_pair(), room)
    assert (result.chosen("device:left"), result.chosen("device:right"), result.questions) == ("y", "x", [])


@pytest.mark.parametrize("answered, other", [("device:left", "device:right"), ("device:right", "device:left")])
def test_answering_one_of_two_settles_the_other(answered, other):
    room = project(devices=(device("x", "acme_display"), device("y", "acme_display")))
    assert len(matched(_pair(), room).questions) == 2
    result = matched(_pair(), room, answers={answered: "y"})
    assert (result.chosen(other), result.questions) == ("x", [])


def test_another_driver_that_can_do_it_all_is_offered_and_one_that_cannot_is_not():
    room = project(devices=(device("rival", "rival_display"), device("mixer", "acme_mixer")))
    question, = matched(_one(), room).questions
    assert ([o.id for o in question.options], question.chosen) == (["rival"], "rival")


@pytest.mark.parametrize("reading, offered", [("connected", ["rival"]), ("offline_reason", ["rival"]), ("lamp_hours", [])])
def test_another_driver_has_what_openavc_reads_for_every_device(reading, offered):
    lamp = control("lamp", "label", bindings=shows(f"device.display.{reading}"))
    collection = saved(project(page("main", lamp), devices=(device("display", "acme_display"),))).collection
    choice = matched(collection, project(devices=(device("rival", "rival_display"),))).choices["device:display"]
    assert [o.id for o in choice.options] == offered


def test_a_device_on_the_driver_without_the_command_is_not_taken():
    class_wide = {**DISPLAY, "commands": {}}
    installed = Installed(lambda d: DISPLAY if d.id == "able" else class_wide if d.driver == "acme_display" else {})
    room = project(devices=(device("bare", "acme_display"), device("able", "acme_display")))
    result = matched(_one(), room, installed)
    assert result.chosen("device:display") == "able" and result.questions == []
    assert "power_on" in result.choices["device:display"].options[1].note


def test_with_no_device_it_waits_and_never_takes_one_of_that_name():
    room = project(devices=(device("display", "acme_mixer"),))
    result = added(_one(), room)
    assert [choice.key for choice in result.waiting] == ["device:display"]
    assert element(room, "go").bindings["do"]["press"][0]["device"] == "not_connected_display"


# --- Zones ---


def _zones_in(room, id_: str) -> tuple:
    bindings = element(room, id_).bindings
    return bindings["do"]["change"][0]["params"]["zone"], bindings["show"]["value"]["key"]


def test_a_device_with_one_zone_has_only_one_answer():
    room = project(devices=(device("mixer", "acme_mixer", zones=1),))
    piece = _level()
    assert matched(piece, room).questions == []
    added(piece, room)
    assert _zones_in(room, "level") == (1, "device.mixer.zone.01.level")


def test_a_zone_is_one_question_however_many_places_use_it():
    room = project(devices=(device("mixer", "acme_mixer", zones=4),))
    question, = matched(_level(), room).questions
    assert (question.key, question.chosen, [o.id for o in question.options]) == ("child:mixer:zone:02", "02", ["01", "02", "03", "04"])
    added(_level(), room, answers={"child:mixer:zone:02": "03"})
    assert _zones_in(room, "level") == (3, "device.mixer.zone.03.level")


def test_added_again_it_starts_at_the_next_zone_nothing_uses():
    room = project(devices=(device("mixer", "acme_mixer", zones=4),))
    piece = _level()
    added(piece, room)
    assert matched(piece, room).questions[0].chosen == "01"
    added(piece, room)
    assert _zones_in(room, "level") == (2, "device.mixer.zone.02.level")
    assert _zones_in(room, "level_2") == (1, "device.mixer.zone.01.level")


def test_a_device_that_has_not_said_its_zones_is_never_offered_a_made_up_one():
    room = project(devices=(device("mixer", "acme_mixer"),))
    choice = matched(_level(), room).choices["child:mixer:zone:02"]
    assert (choice.chosen, choice.options, choice.unsure) == ("02", [], True) and "Check it once Mixer is online" in choice.note
    assert [c.key for c in added(_level(), room).unsure] == ["child:mixer:zone:02"]


def test_the_zones_a_device_has_now_are_the_ones_offered():
    live = Installed(lambda d: DRIVERS[d.driver], lambda id_, type_: {"05": "Balcony", "06": ""})
    choice = matched(_level(), project(devices=(device("mixer", "acme_mixer"),)), live).choices["child:mixer:zone:02"]
    assert [(o.id, o.name) for o in choice.options] == [("05", "Balcony (zone 05)"), ("06", "Zone 06")]


@pytest.mark.parametrize("name, words", [
    ("Bar", "Bar (zone 02)"), ("", "Zone 02"), ("Zone 2", "Zone 2"), ("ZONE 02", "ZONE 02"), ("Zone 20", "Zone 20 (zone 02)"),
])
def test_a_zone_is_called_by_its_name_and_its_number_once(name, words):
    assert child_words("zone", "02", name) == words


# --- Every add stands alone ---


def _busy_room():
    """A control whose macro, variable, event, script and picture are all its own."""
    script = ('from openavc import on_event, state\n\n\n@on_event("custom.ready")\nasync def hear(event):\n'
              '    state.set("var.status", "on")\n    state.set("ui.go.label", "Ready")\n')
    room = project(
        page("main", control("go", icon="assets://go.png", bindings=press({"action": "macro", "macro": "start"}) | shows("var.status"))),
        devices=(device("display", "acme_display"),), variables=[{"id": "status", "type": "string"}],
        scripts=[{"id": "room", "file": "room.py"}],
        macros=[{"id": "start", "name": "Start", "cancel_group": "power",
                 "steps": [send("display", "power_on"), {"action": "event.emit", "event": "custom.ready"}],
                 "triggers": [{"id": "t1", "type": "event", "event_pattern": "ui.press.go"}]}],
    )
    held = files({"room": script}, {"go.png": b"\x89PNG one"})
    return room, held, saved(room, held=held, page_id="main").collection, saved(room, "go", held=held).collection


def test_added_twice_neither_touches_the_other():
    room, held, _page, piece = _busy_room()
    result = added(piece, room, held)
    assert (result.controls, result.macros, result.variables) == (["go_2"], ["start_2"], ["status_2"])
    macro = room.macros[-1]
    assert (macro.name, macro.cancel_group, macro.steps[1].event) == ("Start 2", "power_2", "custom.ready_2")
    assert (macro.triggers[0].id, macro.triggers[0].event_pattern) == ("t1_2", "ui.press.go_2")
    source = result.scripts["room_2.py"]
    assert all(name in source for name in ('"custom.ready_2"', '"var.status_2"', '"ui.go_2.label"'))
    assert element(room, "go_2").bindings["show"]["value"]["key"] == "var.status_2"
    assert element(room, "go_2").label == "Go"


def test_the_same_picture_is_used_again_and_a_different_one_gets_its_own_name():
    room, held, _page, piece = _busy_room()
    assert added(piece, room, held).images == {}
    other = files(images={"go.png": b"\x89PNG two"})
    fresh = project(devices=(device("display", "acme_display"),))
    assert list(added(piece, fresh, other).images) == ["go_2.png"]
    assert element(fresh, "go").icon == "assets://go_2.png"


def test_the_same_script_is_used_again():
    script = "from openavc import devices\n\n\nasync def on(device_id):\n    await devices.send(device_id, 'power_on')\n"
    call = {"action": "script.call", "script": "room", "function": "on", "params": {"device_id": "display"}}
    room = project(page("main", control("go", bindings=press(call))), devices=(device("display", "acme_display"),),
                   scripts=[{"id": "room", "file": "room.py"}])
    held = files({"room": script})
    piece = saved(room, "go", held=held).collection
    result = added(piece, room, held)
    assert result.scripts == {} and len(room.scripts) == 1
    other = project(devices=(device("screen", "acme_display"),))
    added(piece, other)
    assert element(other, "go").bindings["do"]["press"][0]["params"] == {"device_id": "screen"}


def test_an_event_the_project_answers_keeps_its_name():
    ready = {"action": "event.emit", "event": "custom.all_off"}
    listener = {"id": "off", "name": "Off", "steps": [], "triggers": [{"id": "t", "type": "event", "event_pattern": "custom.all_off"}]}
    piece = saved(project(page("main", control("go", bindings=press({"action": "macro", "macro": "m"}))),
                          macros=[{"id": "m", "name": "M", "steps": [ready]}]), "go").collection
    room = project(macros=[listener])
    added(piece, room)
    assert room.macros[-1].steps[0].event == "custom.all_off"


def test_a_whole_page_comes_as_a_page_of_its_own():
    room, held, piece, _control = _busy_room()
    result = added(piece, room, held)
    assert result.pages == ["main_2"] and room.ui.pages[-1].name == "Main 2"
    assert set(room.ui.pages[-1].layouts[0].placements) == {"go_2"}
    assert page_issues(room.ui.pages) == []


def test_a_page_never_takes_a_name_the_project_already_uses_for_one_it_does_not_have():
    """Panel Settings says which page the panel goes back to, and a page group
    lists its pages: neither may come to mean a page that was just added."""
    ui = {"settings": {"idle_page": "main"}, "page_groups": [{"name": "Evening", "pages": ["main_2"]}]}
    room = project(page("home"), devices=(device("display", "acme_display"),), ui=ui)
    assert added(saved(project(page("main", control("go")))).collection, room).pages == ["main_3"]


def test_a_link_goes_to_the_page_of_that_name_or_is_asked():
    link = control("go", "page_nav", target_page="presets")
    piece = saved(project(page("main", link), page("presets")), "go").collection
    room = project(page("main"), page("presets"))
    assert matched(piece, room).questions == []
    other = project(page("main"), page("cameras"))
    assert [(q.key, q.chosen) for q in matched(piece, other).questions] == [("page:presets", "")]
    added(piece, other, answers={"page:presets": "cameras"})
    assert element(other, "go").target_page == "cameras"


# --- Where it lands ---


def _box(room, id_: str, layout: str = "wide", page_at: int = 0) -> tuple:
    return tuple(round(v, 1) for v in absolute_placements(room.ui.pages[page_at], layout)[id_].values())


def test_it_goes_where_it_is_dropped_and_stays_on_the_page():
    room = project(devices=(device("display", "acme_display"),))
    added(_one(), room, spot=Spot("main", 95, 40))
    assert _box(room, "go") == (80, 40, 20, 10) and _box(room, "go", "tall") == (40, 40, 60, 10)


def test_with_no_portrait_arrangement_of_its_own_each_control_keeps_its_shape_there():
    only_wide = page("main", control("box", "group"), control("go", parent="box"))
    del only_wide["layouts"][1]
    piece = saved(project(only_wide), "box").collection
    room = project()
    added(piece, room, spot=Spot("main", 10, 10))
    # 20% by 10% of 1280 by 800 is 256 by 80, on 800 by 1280 the other way round.
    assert _box(room, "box") == (10, 10, 20, 10) and _box(room, "box", "tall") == (10, 10, 32, 6.2)
    inside = [layout.placements["go"].model_dump() for layout in room.ui.pages[0].layouts]
    assert inside[0] == inside[1]
    assert {way: (box["w"], box["h"]) for way, box in spans(piece.controls).items()} == {"landscape": (20, 10), "portrait": (32, 6.25)}


def test_added_with_no_place_given_it_covers_nothing():
    room = project(page("main", control("a"), control("b")), devices=(device("display", "acme_display"),))
    added(_one(), room)
    x, y, w, h = _box(room, "go")
    assert all(y >= oy + oh or y + h <= oy or x >= ox + ow or x + w <= ox
               for ox, oy, ow, oh in (_box(room, "a"), _box(room, "b")))


def test_dropped_in_a_container_it_keeps_its_size_and_moves_with_it():
    room = project(page("main", control("box", "group")), devices=(device("display", "acme_display"),))
    for layout in room.ui.pages[0].layouts:
        layout.placements["box"] = layout.placements["box"].model_copy(update={"x": 50, "y": 50, "w": 50, "h": 50})
    added(_one(), room, spot=Spot("main", 60, 60, container="box"))
    assert element(room, "go").parent == "box"
    assert _box(room, "go") == (60, 60, 20, 10)


def test_a_control_off_a_dialog_keeps_its_size_on_the_screen():
    dialog = page("ask", control("yes"), page_type="overlay", overlay={"width": 50, "height": 50})
    piece = saved(project(page("main"), dialog), "yes", page_id="ask").collection
    room = project()
    added(piece, room, spot=Spot("main", 0, 0))
    assert _box(room, "yes") == (0, 0, 10, 5)


def test_a_group_comes_with_what_is_in_it():
    inside = control("inner", parent="box")
    piece = saved(project(page("main", control("box", "group"), inside, control("other"))), "box").collection
    room = project(page("main", control("box", "group")))
    result = added(piece, room)
    assert result.controls == ["box_2", "inner"] and element(room, "inner").parent == "box_2"


def test_controls_need_a_page_to_go_on():
    room = project()
    before = room.model_dump_json()
    with pytest.raises(ValueError, match="page"):
        added(_one(), room, spot=Spot("gone"))
    assert room.model_dump_json() == before


# --- Everything else ---


def test_a_device_group_is_matched_by_name_or_asked():
    group = {"id": "displays", "name": "Displays", "device_ids": ["display"]}
    macro = {"id": "off", "name": "Off", "steps": [{"action": "group.command", "group": "displays", "command": "power_off"}]}
    source = project(page("main", control("off", bindings=press({"action": "macro", "macro": "off"}))),
                     devices=(device("display", "acme_display"),), device_groups=[group], macros=[macro])
    piece = saved(source, "off").collection
    room = project(device_groups=[{**group, "id": "screens", "device_ids": []}])
    assert matched(piece, room).questions == []
    added(piece, room)
    assert room.macros[0].steps[0].group == "screens"
    other = project(device_groups=[{**group, "id": "amps", "name": "Amps", "device_ids": []}])
    assert [q.key for q in matched(piece, other).questions] == ["group:displays"]


def test_a_control_it_reads_and_does_not_hold_is_a_question():
    piece = saved(project(page("main", control("mode", "select"), control("name", "label", bindings=shows("ui.mode.value")))), "name").collection
    room = project(page("main", control("mode", "select")))
    assert [(q.key, q.chosen) for q in matched(piece, room).questions] == [("control:mode", "mode")]
    assert [c.key for c in added(piece, project()).waiting] == ["control:mode"]


def test_a_script_never_runs_from_a_file_another_script_runs_from():
    """Two of one file would be loaded twice, and hear everything twice."""
    call = control("go", bindings=press({"action": "script.call", "script": "room", "function": "go"}))
    source = "def go():\n    pass\n"
    piece = saved(project(page("main", call), scripts=[{"id": "room", "file": "room.py"}]), "go", held=files({"room": source})).collection
    room = project(scripts=[{"id": "mine", "file": "Room.py"}])
    held = Files({"mine": source}.get, {}.get, beside={"room.py": source}.get)
    added(piece, room, held)
    assert [script.file for script in room.scripts] == ["Room.py", "room_2.py"]
