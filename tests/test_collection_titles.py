"""What a collection's headings, pages and stand-in words say in another project."""

import pytest

from tests.collection_helpers import added, control, device, page, press, project, saved, send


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
