"""Adding a collection: what it connects to by itself, what is asked, and that every add stands alone."""

import pytest

from openavc.core.collection.children import child_words
from openavc.core.collection.match import match
from openavc.core.collection.needs import needs_of
from openavc.core.collection.place import Spot, spans
from openavc.core.collection.room import Files, Installed, Room
from openavc.ui.page_geometry import absolute_placements
from openavc.ui.page_structure import page_issues
from tests.collection_helpers import (
    DISPLAY, DRIVERS, INSTALLED, Place, added, control, device, element, files, matched, page, press, project, saved, send, shows,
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


def _pair(left: str = "acme_display"):
    room = project(
        page("main", control("a", bindings=press(send("left", "power_on"))), control("b", bindings=press(send("right", "power_on")))),
        devices=(device("left", left), device("right", "acme_display")),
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


def test_the_same_device_can_be_picked_for_two_and_neither_is_emptied():
    """The one device is taken by itself for the first; picking it for the second as well leaves the first on it."""
    room = project(devices=(device("x", "acme_display"),))
    before = matched(_pair(), room)
    assert (before.chosen("device:left"), before.chosen("device:right")) == ("x", "")
    after = matched(_pair(), room, answers={"device:right": "x"})
    assert (after.chosen("device:left"), after.chosen("device:right"), after.questions) == ("x", "x", [])


def test_added_again_it_starts_at_a_device_nothing_works_yet():
    room = project(devices=(device("a", "acme_display", "Projector"), device("b", "acme_display", "Other")))
    added(_one(), room, answers={"device:display": "a"})
    question, = matched(_one(), room).questions
    assert (question.key, question.chosen) == ("device:display", "b")


@pytest.mark.parametrize("driver", ["acme_display", "rival_display"])
def test_another_collection_is_for_the_device_the_first_one_is_for(driver):
    """Power and then inputs for one display, and the two again for the other, of its own make or not."""
    inputs = [control(f"input_{n}", bindings=press(send("display", "set_input", input=str(n)))) for n in (1, 2)]
    sources = saved(project(page("main", *inputs), devices=(device("display", "acme_display"),))).collection
    room = project(devices=(device("a", driver), device("b", driver)))
    place = Place(room)
    for number, piece in enumerate((_one(), sources, _one(), sources)):
        place.add(piece, f"add_{number}")
    done = [element(room, id_).bindings["do"]["press"][0]["device"] for id_ in ("go", "input_1", "go_2", "input_1_2")]
    assert done == ["a", "a", "b", "b"]


def test_another_driver_that_can_do_it_all_is_chosen_and_asked_about():
    room = project(devices=(device("mixer", "acme_mixer"), device("rival", "rival_display")))
    question, = matched(_one(), room).questions
    assert ([o.id for o in question.options][0], question.chosen) == ("rival", "rival")


def test_a_device_goes_to_what_is_on_its_own_driver_before_another_make_takes_it():
    """The other make comes first in the collection, and is still asked about first."""
    piece = _pair(left="rival_display")
    one = matched(piece, project(devices=(device("x", "acme_display"),)))
    two = matched(piece, project(devices=(device("x", "acme_display"), device("y", "acme_display"))))
    assert [one.chosen(key) for key in ("device:left", "device:right")] == ["", "x"]
    assert [two.chosen(key) for key in ("device:left", "device:right")] == ["y", "x"]
    assert list(two.choices)[:2] == ["device:left", "device:right"]


@pytest.mark.parametrize("reading, chosen", [("connected", "rival"), ("offline_reason", "rival"), ("lamp_hours", "")])
def test_another_driver_has_what_openavc_reads_for_every_device(reading, chosen):
    lamp = control("lamp", "label", bindings=shows(f"device.display.{reading}"))
    collection = saved(project(page("main", lamp), devices=(device("display", "acme_display"),))).collection
    choice = matched(collection, project(devices=(device("rival", "rival_display"),))).choices["device:display"]
    assert ([o.id for o in choice.options], choice.chosen) == (["rival"], chosen)


def test_a_device_on_the_driver_without_the_command_is_not_taken():
    class_wide = {**DISPLAY, "commands": {}}
    installed = Installed(lambda d: DISPLAY if d.id == "able" else class_wide if d.driver == "acme_display" else {})
    room = project(devices=(device("bare", "acme_display"), device("able", "acme_display")))
    result = matched(_one(), room, installed)
    assert result.chosen("device:display") == "able" and result.questions == []
    assert result.choices["device:display"].options[1].note == "Acme Display"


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


def _mute(zone: int = 2):
    """A mute for a zone, which a level for it does not have."""
    on, off = (send("mixer", "set_mute", zone=zone, muted=muted) for muted in (True, False))
    toggle = {**on, "mode": "toggle", "toggle_key": f"device.mixer.zone.0{zone}.muted", "toggle_value": True, "off_action": off}
    button = control("mute", bindings=press(toggle))
    return saved(project(page("main", button), devices=(device("mixer", "acme_mixer", zones=4),)), "mute").collection


def test_another_collection_is_for_the_zone_the_first_one_is_for():
    room = project(devices=(device("mixer", "acme_mixer", zones=4),))
    for piece in (_level(), _mute(), _level(), _mute()):
        added(piece, room)
    assert [_zones_in(room, id_)[0] for id_ in ("level", "level_2")] == [2, 1]
    mutes = [element(room, id_).bindings["do"]["press"][0]["params"]["zone"] for id_ in ("mute", "mute_2")]
    assert mutes == [2, 1]


def test_added_again_it_goes_to_another_device_once_every_zone_of_the_first_has_it():
    room = project(devices=(device("a", "acme_mixer", zones=2), device("b", "acme_mixer", zones=2)))
    for _ in range(4):
        added(_level(), room)
    where = [element(room, id_).bindings["do"]["change"][0] for id_ in ("level", "level_2", "level_3", "level_4")]
    assert [(one["device"], one["params"]["zone"]) for one in where] == [("a", 2), ("a", 1), ("b", 2), ("b", 1)]


def test_a_device_that_has_not_said_its_zones_is_never_offered_a_made_up_one():
    room = project(devices=(device("mixer", "acme_mixer"),))
    choice = matched(_level(), room).choices["child:mixer:zone:02"]
    assert (choice.chosen, choice.options, choice.unsure) == ("02", [], True) and "Mixer has not reported any zone yet" in choice.note
    assert list(added(_level(), room).unsure) == ["child:mixer:zone:02"]


@pytest.mark.parametrize("zones, chosen, asks", [(4, "02", False), (None, "02", False), (1, "", True), ("others", "", True)])
def test_one_that_always_stays_the_same_is_asked_only_when_the_device_has_others(zones, chosen, asks):
    """Also where the project has the same for it already."""
    piece = _level()
    piece.devices["mixer"].children["zone"].fixed = "It always uses the one it was saved with."
    own = page("main", *(one.model_dump() for one in piece.controls.elements))
    has = {"others": {"05": "Balcony", "06": ""}}.get(zones, {})
    live = Installed(lambda d: DRIVERS[d.driver], lambda id_, type_: has)
    mixer = device("mixer", "acme_mixer", **({"zones": zones} if isinstance(zones, int) else {}))
    choice = matched(piece, project(own, devices=(mixer,)), live).choices["child:mixer:zone:02"]
    assert (choice.chosen, choice.ask, choice.unsure) == (chosen, asks, False)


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


@pytest.mark.parametrize("function, params", [
    ('async def up(zone):\n    await devices.send("mixer", "set_level", {"zone": zone, "level": 1})\n', {"zone": 2}),
    ('async def up(device, zone):\n    await devices.send(device, "set_level", {"zone": zone, "level": 1})\n', {"device": "mixer", "zone": 2}),
    ('MIXER = "mixer"\n\n\nasync def up():\n    await devices.send(MIXER, "set_level", {"zone": 2, "level": 1})\n', {}),
])
def test_a_button_whose_script_works_a_zone_is_added_for_another_zone(function, params):
    script = "from openavc import devices\n\n\n" + function
    call = {"action": "script.call", "script": "room", "function": "up", "params": params}
    room = project(page("main", control("go", bindings=press(call))), devices=(device("mixer", "acme_mixer", zones=4),),
                   scripts=[{"id": "room", "file": "room.py"}])
    result = saved(room, "go", held=files({"room": script}))
    assert result.to_check == [] and result.left_out == []
    other = project(devices=(device("dsp", "acme_mixer", zones=4),))
    asked = matched(result.collection, other).questions
    assert [q.key for q in asked] == ["child:mixer:zone:02"]
    done = added(result.collection, other, answers={"child:mixer:zone:02": "04"})
    given = element(other, "go").bindings["do"]["press"][0]["params"]
    assert given.get("zone") == 4 if params else '{"zone": 4,' in done.scripts["room.py"]
    assert given.get("device", "dsp") == "dsp" and '"mixer"' not in "".join(done.scripts.values())
    assert done.to_check == []


def test_what_a_script_keeps_as_written_is_said_by_the_name_of_the_device_it_is_on_now():
    script = 'from openavc import devices\n\n\nasync def off():\n    for zone in [1, 2]:\n        await devices.send("mixer", "set_level", {"zone": zone})\n'
    room = project(page("main", control("go", bindings=press({"action": "script.call", "script": "room", "function": "off"}))),
                   devices=(device("mixer", "acme_mixer", zones=4),), scripts=[{"id": "room", "file": "room.py"}])
    result = saved(room, "go", held=files({"room": script}))
    assert [one[:2] for one in result.to_check] == [("room.py", "This script works out which zone of Mixer it uses. Check in it that it is the right one.")]
    other = project(devices=(device("dsp", "acme_mixer", zones=4),))
    other.devices[0].name = "Lobby Mixer"
    assert [one[:2] for one in added(result.collection, other).to_check] == [("room.py", "This script works out which zone of Lobby Mixer it uses. Check in it that it is the right one.")]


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
    assert result.pages == ["main_2"] and room.ui.pages[-1].name == "Piece"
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


def test_a_second_one_goes_beside_the_first():
    room = project(devices=(device("display", "acme_display"),))
    piece = _one()
    added(piece, room)
    added(piece, room)
    (x, y, w, h), second = _box(room, "go"), _box(room, "go_2")
    assert second == (x + w + 2.5, y, w, h)


def test_with_no_room_beside_the_first_it_goes_under_it_and_clear_of_it():
    room = project(devices=(device("display", "acme_display"),))
    piece = _one()
    added(piece, room)
    added(piece, room)
    (x, y, w, h), second = _box(room, "go", "tall"), _box(room, "go_2", "tall")
    assert second == (x, y + h + 2.5, w, h)


@pytest.mark.parametrize("left, lands", [(25, 1), (21, 0)])
def test_it_keeps_clear_of_what_is_there_and_of_the_edge_where_it_can(left, lands):
    """All the page is taken but a column at the left, for a control of 20 percent."""
    room = project(page("main", control("a")), devices=(device("display", "acme_display"),))
    room.ui.pages[0].layouts = [_placed(room, {"a": (left, 0, 100 - left, 100)}).ui.pages[0].layouts[0]]
    assert added(_one(), room).is_apart is False
    assert _box(room, "go")[0] == lands


def _placed(room, places):
    for layout in room.ui.pages[0].layouts:
        for id_, (x, y, w, h) in places.items():
            layout.placements[id_] = layout.placements[id_].model_copy(update={"x": x, "y": y, "w": w, "h": h})
    return room


@pytest.mark.parametrize("title, is_apart", [((3, 4, 60, 11), False), ((3, 4, 70, 11), True)])
def test_where_it_was_saved_it_goes_round_what_is_there(title, is_apart):
    """A whole page of controls with nothing at the top left, where the page has its title."""
    places = {"on": (66, 0, 34, 25), "level": (0, 25, 100, 75)}
    piece = saved(_placed(project(page("main", control("on"), control("level"))), places), "on", "level").collection
    room = _placed(project(page("main", control("title"))), {"title": title})
    assert added(piece, room).is_apart is is_apart
    assert is_apart or {id_: _box(room, id_) for id_ in places} == places


def test_with_no_room_on_the_page_it_is_on_one_of_its_own():
    room = project(page("main", control("a")), devices=(device("display", "acme_display"),))
    for layout in room.ui.pages[0].layouts:
        layout.placements["a"] = layout.placements["a"].model_copy(update={"x": 0, "y": 0, "w": 100, "h": 95})
    result = added(_one(), room)
    own = room.ui.pages[-1]
    assert (result.is_apart, result.pages, own.id, own.name, [e.id for e in own.elements]) == (True, ["piece"], "piece", "Piece", ["go"])
    assert [e.id for e in room.ui.pages[0].elements] == ["a"] and page_issues(room.ui.pages) == []
    dropped = added(_one(), room, spot=Spot("main", 10, 10))
    assert (dropped.is_apart, dropped.pages, dropped.controls) == (False, [], ["go_2"])


def _full_when_tall():
    """A page that follows its main arrangement when tall, with one control moved to cover it all there."""
    main = page("main", control("a"))
    main["layouts"][1] |= {"inherits": "wide", "placements": {"a": {"x": 0, "y": 0, "w": 100, "h": 95}}}
    return project(main, devices=(device("display", "acme_display"),))


def test_no_room_one_way_round_is_said_and_is_no_place_to_cover_anything():
    room = _full_when_tall()
    result = added(_one(), room)
    assert (result.is_apart, result.no_room, [e.id for e in room.ui.pages[0].elements]) == (True, ["portrait"], ["a"])


@pytest.mark.parametrize("layout, at, no_room", [("", (50, 50), ["portrait"]), ("tall", (10, 40), [])])
def test_dropped_it_is_where_it_was_dropped_and_what_it_covers_the_other_way_round_is_said(layout, at, no_room):
    room = _full_when_tall()
    result = added(_one(), room, spot=Spot("main", *at, layout=layout))
    assert (result.is_apart, result.no_room) == (False, no_room)
    assert _box(room, "go", layout or "wide")[:2] == at


def test_dropped_it_goes_round_what_is_there_in_the_other_arrangement():
    """Over nothing where it was dropped, that place is taken when the screen is tall."""
    room = project(page("main", control("a")), devices=(device("display", "acme_display"),))
    room.ui.pages[0].layouts[1].placements["a"] = room.ui.pages[0].layouts[1].placements["a"].model_copy(update={"y": 50})
    result = added(_one(), room, spot=Spot("main", 10, 50))
    (_, top, _, high), (_, y, _, h) = _box(room, "a", "tall"), _box(room, "go", "tall")
    assert result.no_room == [] and _box(room, "go")[:2] == (10, 50) and (y >= top + high or y + h <= top)


@pytest.mark.parametrize("name, taken, called", [("Page 1", False, "Piece"), ("Lights", False, "Lights"), ("Lights", True, "Piece")])
def test_a_page_with_no_name_of_its_own_here_is_called_what_the_collection_is(name, taken, called):
    piece = saved(project(page("lights", control("go"), name=name)), page_id="lights").collection
    room = project(page("main", name=name if taken else "Main"))
    added(piece, room)
    assert room.ui.pages[-1].name == called


@pytest.mark.parametrize("name, answer, called", [
    ("Screen", "display", "Bar TV"), ("Acme Display", "patio", "Patio TV"), ("Screen", "", "Screen"), ("Lights", "display", "Lights"),
    ("Lights Example", "display", "Lights Example"), ("Screen Examples", "display", "Screen Examples"),
])
def test_a_page_named_after_its_device_is_named_after_the_one_here(name, answer, called):
    """By the name the device had, or what its driver is called. Its title says the same."""
    title = control("title", "label", text=name)
    held = project(page("tv", control("go", bindings=press(send("tv", "power_on"))), title, name=name), devices=(device("tv", "acme_display", "Screen"),))
    room = project(devices=(device("display", "acme_display", "Bar TV"), device("patio", "acme_display", "Patio TV")))
    added(saved(held, page_id="tv").collection, room, answers={"device:tv": answer})
    assert (room.ui.pages[-1].name, room.ui.pages[-1].elements[1].text) == (called, called)


def test_an_example_page_keeps_saying_so_when_it_is_named_after_the_device_here():
    title = control("title", "label", text="Screen")
    held = project(page("tv", control("go", bindings=press(send("tv", "power_on"))), title, name="Screen Example"), devices=(device("tv", "acme_display", "Screen"),))
    room = project(devices=(device("display", "acme_display", "Bar TV"),))
    added(saved(held, page_id="tv").collection, room)
    assert (room.ui.pages[-1].name, room.ui.pages[-1].elements[1].text) == ("Bar TV Example", "Bar TV")


# --- What it is headed ---


def _headed(**named: str):
    """A level with the name of its zone over it, on a mixer that calls its zones what is given."""
    mixer = device("mixer", "acme_mixer", zones=4)
    mixer["child_entities"] = {"zone": {id_.removeprefix("z"): {"label": name} for id_, name in named.items()}}
    level = control("level", "fader", label="Bar level", bindings={"do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}})
    return project(page("main", control("title", "label", text="Bar"), level), devices=(mixer,))


def test_a_heading_with_the_name_of_a_zone_says_what_the_one_here_is_called():
    piece, room = saved(_headed(z02="Bar"), "title", "level").collection, _headed(z01="Lobby", z02="Hall")
    for answer, says in (("02", "Hall"), ("01", "Lobby"), ("03", "Zone 03"), ("", "Bar")):
        room.ui.pages[0].elements = []
        added(piece, room, answers={"child:mixer:zone:02": answer})
        title, level = room.ui.pages[0].elements
        assert (title.text, level.label) == (says, "Bar level")


def _names_of(zone: int, words: str):
    """A heading, a button and a list's row that show the name of one zone live, over ``words``."""
    key = f"device.mixer.zone.{zone:02d}.label"
    live = {"show": {"label": {"source": "state", "key": key}}}
    return (
        control(f"title_{zone}", "label", text=words, bindings=live),
        control(f"go_{zone}", label=words, bindings={**press(send("mixer", "set_level", zone=zone, level=1)), **live}),
        control(f"pick_{zone}", "select", options=[{"label": words, "value": "1", "label_key": key}]),
    )


def _words_of(room, id_: str) -> set[str]:
    page_ = room.ui.pages[-1].elements
    named = {one.id.rpartition(f"_{id_}")[0]: one for one in page_ if one.id.endswith(f"_{id_}")}
    return {named["title"].text, named["go"].label, named["pick"].options[0]["label"]}


@pytest.mark.parametrize("words, here, says", [
    ("Bar", "02", "Bar"), ("Bar", "01", "Lobby"), ("Bar", "03", "Zone 03"), ("Bar", "", "Bar"),
    ("Room 2", "02", "Room 2"), ("Room 2", "01", "Room 1"), ("Room 2", "03", "Room 3"), ("Room 02", "03", "Room 03"),
    ("Room 2", "", "Room 2"), ("Room 1", "03", "Room 1"), ("Patio", "03", "Patio"),
])
def test_what_stands_in_for_a_live_name_follows_to_another_zone_and_stays_on_the_same_one(words, here, says):
    piece = saved(project(page("main", *_names_of(2, words)), devices=_headed(z02="Bar").model_dump()["devices"]), "title_2", "go_2", "pick_2").collection
    room = _headed(z01="Lobby", z02="Hall")
    room.ui.pages[0].elements = []
    added(piece, room, answers={"child:mixer:zone:02": here})
    assert _words_of(room, "2") == {says}


def test_a_numbered_name_it_was_saved_with_has_the_number_of_the_one_here():
    piece = saved(project(page("main", *_names_of(2, "Room 2")), devices=_headed(z02="Room 2").model_dump()["devices"])).collection
    for named, here in (({}, "03"), ({"z03": "Lobby"}, "03")):
        room = _headed(**named)
        added(piece, room, answers={"child:mixer:zone:02": here})
        assert _words_of(room, "2") == {"Room 3"}


def test_two_that_are_one_here_each_have_its_number():
    mixer = (device("mixer", "acme_mixer", zones=4),)
    piece = saved(project(page("main", *_names_of(1, "Room 1"), *_names_of(2, "Room 2")), devices=mixer)).collection
    room = project(page("main"), devices=mixer)
    added(piece, room, answers={"child:mixer:zone:01": "02", "child:mixer:zone:02": "01"})
    assert [_words_of(room, "1"), _words_of(room, "2")] == [{"Room 2"}, {"Room 1"}]
    room = project(page("main"), devices=mixer)
    added(piece, room, answers={"child:mixer:zone:01": "03", "child:mixer:zone:02": "03"})
    assert [_words_of(room, "1"), _words_of(room, "2")] == [{"Room 3"}, {"Room 3"}]


def test_what_stands_in_for_something_else_a_device_says_stays():
    """A preset's own number is not the zone's it is on."""
    live = {"show": {"label": {"source": "state", "key": "device.mixer.zone.02.level"}}}
    mixer = (device("mixer", "acme_mixer", zones=4),)
    piece = saved(project(page("main", control("go", label="Level 2", bindings=live)), devices=mixer)).collection
    room = project(page("main"), devices=mixer)
    added(piece, room, answers={"child:mixer:zone:02": "03"})
    only = room.ui.pages[-1].elements[0]
    assert (only.label, only.bindings["show"]["label"]["key"]) == ("Level 2", "device.mixer.zone.03.level")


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


# --- A name the project has for something else ---


def test_a_name_with_nothing_behind_it_never_becomes_the_projects_own():
    """Its macro was gone when it was saved; the project's of that name is another."""
    call = {"action": "script.call", "script": "room", "function": "on", "params": {}}
    piece = saved(project(page("main", control("go", icon="assets://go.png", bindings=press({"action": "macro", "macro": "off"}, call)))), "go").collection
    room = project(macros=[{"id": "off", "name": "All Off", "steps": []}], scripts=[{"id": "room", "file": "room.py"}])
    added(piece, room, files({"room": "def on():\n    pass\n"}, {"go.png": b"\x89PNG"}))
    go = element(room, "go")
    assert ([step.get("macro") or step["script"] for step in go.bindings["do"]["press"]], go.icon) == (["off_2", "room_2"], "assets://go_2.png")


def test_a_macros_progress_is_that_of_the_macro_that_came():
    shown = control("go", bindings=press({"action": "macro", "macro": "start"}, active={"key": "system.macro.start.running"}))
    piece = saved(project(page("main", shown), macros=[{"id": "start", "name": "Start", "steps": []}]), "go").collection
    room = project(macros=[{"id": "start", "name": "Other", "steps": []}])
    added(piece, room)
    assert element(room, "go").bindings["show"]["active"]["key"] == "system.macro.start_2.running"


@pytest.mark.parametrize("source", [
    'WHEN = {"am": "start"}\n', 'for name in ("start", "stop"):\n    pass\n', "it is not python: start\n",
])
def test_a_word_a_script_may_mean_something_by_is_never_given_to_something_new(source):
    piece = saved(project(page("main", control("go", bindings=press({"action": "macro", "macro": "start"}))),
                          macros=[{"id": "start", "name": "Start", "steps": []}]), "go").collection
    assert added(piece, project(scripts=[{"id": "room", "file": "room.py"}]), files({"room": source})).macros == ["start_2"]


def test_a_call_of_the_projects_own_that_names_no_script_still_reaches_the_one_it_did():
    script = "from openavc import log\n\n\nasync def recall(preset):\n    log.info(preset)\n"
    calls = [{"action": "script.call", "function": name, "params": {}} for name in ("recall", "other")]
    own = project(page("main", control("go", bindings=press(*calls))), scripts=[{"id": "room", "file": "room.py"}])
    piece = saved(own, "go", held=files({"room": script})).collection
    added(piece, own, files({"room": script + "\n\nasync def other():\n    pass\n"}))
    assert [call.get("script") for call in element(own, "go").bindings["do"]["press"]] == ["room", None]
    assert element(own, "go_2").bindings["do"]["press"][0]["script"] == "room_2"


# --- Zones, added again ---


def _faders_and_a_dropdown(*listed: int):
    def fader(n: int):
        return control(f"level_{n}", "fader", bindings={"do": {"change": [send("mixer", "set_level", zone=n, level="$value")]}})

    pick = control("pick", "select", options=[{"label": f"Z{z}", "value": z} for z in listed],
                   bindings={"do": {"change": [send("mixer", "set_mute", zone="$value", muted=True)]}})
    mixer = device("mixer", "acme_mixer", zones=8)
    return saved(project(page("main", fader(2), fader(3), pick), devices=(mixer,))).collection, project(devices=(mixer,))


def test_a_dropdown_of_the_same_zones_moves_on_with_them():
    piece, room = _faders_and_a_dropdown(2, 3)
    added(piece, room)
    assert [(q.key, q.chosen) for q in matched(piece, room).questions] == [("child:mixer:zone:02", "01"), ("child:mixer:zone:03", "04")]


def test_a_dropdown_of_more_zones_keeps_its_list_and_the_ones_in_use_are_asked():
    piece, room = _faders_and_a_dropdown(2, 3, 4, 5)
    added(piece, room)
    again = matched(piece, room)
    assert [(q.key, q.chosen) for q in again.questions] == [("child:mixer:zone:02", "02"), ("child:mixer:zone:03", "03")]
    assert again.chosen("child:mixer:zone:05") == "05"


@pytest.mark.parametrize("call", [
    {"action": "script.call", "script": "room", "function": "up", "params": {"zone": 2}},
    {"action": "script.call", "function": "up", "params": {"zone": 2}},
])
def test_a_zone_a_script_works_is_in_use(call):
    script = 'from openavc import devices\n\n\nasync def up(zone):\n    await devices.send("mixer", "set_level", {"zone": zone, "level": 1})\n'
    fader = control("level", "fader", bindings={"do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}})
    mixer = device("mixer", "acme_mixer", zones=4)
    piece = saved(project(page("main", fader), devices=(mixer,))).collection
    room = project(page("main", control("mine", bindings=press(call))), devices=(mixer,), scripts=[{"id": "room", "file": "room.py"}])
    chosen = match(piece, Room(room, INSTALLED, files({"room": script})), needs_of(piece)).questions
    assert [(q.key, q.chosen) for q in chosen] == [("child:mixer:zone:02", "01")]
