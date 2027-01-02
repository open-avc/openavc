"""A device that says which source an output is on says one of its child
entities. What a button lights for is that one, so it is another one here
wherever the one the button sends is."""

from __future__ import annotations

import pytest

from openavc.core.collection.add import add
from openavc.core.collection.choice import child_key
from openavc.core.collection.match import match
from openavc.core.collection.names import Shape
from openavc.core.collection.needs import needs_of
from openavc.core.collection.place import Spot
from openavc.core.collection.room import Room
from openavc.core.collection.save import Picked, save
from openavc.ui.matrix_inference import declared_routes
from tests.collection_helpers import NO_FILES, control, element, page, project
from tests.collection_hub import HUBS, having, hub, hub_driver, on, says, source


def _piece(*controls, driver="acme_hub", knows=having("aa1 aa2", "bb1"), **parts):
    room = project(page("main", *controls), devices=(hub(driver),), **parts)
    return save(Room(room, knows, NO_FILES), Picked("main", None), "Piece").collection


def _there(piece, knows, driver="acme_hub", **answers):
    """The project it is in, ``answers`` naming what becomes of each, by its type."""
    room = Room(project(devices=(hub(driver),)), knows, NO_FILES)
    given = {child_key("hub", type_, was): now for type_, both in answers.items() for was, now in both.items()}
    add(room, piece, match(piece, room, needs_of(piece), answers=given), Spot("main"))
    return room.project


def test_what_a_button_lights_for_is_the_one_it_sends():
    piece = _piece(source("aa1", "bb1", id_="go"))
    assert piece.devices["hub"].child_readings == {"receiver.*.source": "sender"}
    room = _there(piece, having("s1 s2", "r1"), sender={"aa1": "s2"}, receiver={"bb1": "r1"})
    assert says(element(room, "go")) == on("s2", "r1")


@pytest.mark.parametrize("written, here", [(1, 7), ("1", "7"), ("01", "07")])
def test_a_number_is_written_as_it_was(written, here):
    look = {"condition": {"equals": written}, "states": {}}
    piece = _piece(source(1, 1, id_="go", **look), driver="numbered_hub", knows=having("01", "01"))
    room = _there(piece, having("05 07", "01"), "numbered_hub", sender={"01": "07"}, receiver={"01": "01"})
    assert element(room, "go").bindings["show"]["look"]["condition"] == {"equals": here}


def test_one_that_is_only_looked_for_is_asked_about_as_any_other():
    lamp = control("lamp", "status_led", bindings={"show": {"look": {"key": "device.hub.receiver.bb1.source", "states": {"aa2": {}}}}})
    piece = _piece(lamp)
    held = piece.devices["hub"].children
    assert held["sender"].used == {"aa2": "Room aa2"} and held["sender"].picked == ["aa2"]
    room = _there(piece, having("s1 s2", "r1"), sender={"aa2": "s1"}, receiver={"bb1": "r1"})
    assert list(element(room, "lamp").bindings["show"]["look"]["states"]) == ["s1"]


def test_a_word_for_none_of_them_is_no_child_entity():
    look = {"states": {"aa1": {}, "none": {}, "": {}}}
    piece = _piece(source("aa1", "bb1", id_="go", **look))
    assert list(piece.devices["hub"].children["sender"].used) == ["aa1"]
    room = _there(piece, having("s1", "r1"), sender={"aa1": "s1"}, receiver={"bb1": "r1"})
    assert list(element(room, "go").bindings["show"]["look"]["states"]) == ["s1", "none", ""]


def test_a_macro_that_asks_what_is_on_follows_too():
    step = {"action": "device.command", "device": "hub", "command": "route", "params": {"tx": "aa1", "rx": "bb1"},
            "skip_if": {"key": "device.hub.receiver.bb1.source", "operator": "eq", "value": "aa1"}}
    go = control("go", bindings={"do": {"press": [{"action": "macro", "macro": "start"}]}})
    piece = _piece(go, macros=[{"id": "start", "name": "Start", "steps": [step]}])
    room = _there(piece, having("s1", "r1"), sender={"aa1": "s1"}, receiver={"bb1": "r1"})
    (found,) = room.macros[0].steps
    assert (found.skip_if.key, found.skip_if.value) == ("device.hub.receiver.r1.source", "s1")


def test_only_what_a_driver_declares_says_one():
    plain = {name: held for name, held in hub_driver().items() if name != "routing"}
    shapes = [Shape.of(info["commands"], info["child_entity_types"], declared_routes(info)) for info in (HUBS["acme_hub"], plain)]
    assert [dict(shape.child_readings) for shape in shapes] == [{"receiver.*.source": "sender"}, {}]


def test_a_route_to_the_device_itself_and_one_that_takes_no_child_entity():
    def says_of(source_param: dict) -> dict:
        info = hub_driver(commands={"show": {"params": {"input": source_param}}}, routing={"command": "show", "planes": [{"route_property": "showing"}]})
        return dict(Shape.of(info["commands"], info["child_entity_types"], declared_routes(info)).child_readings)

    assert says_of({"type": "child_id", "child_type": "sender"}) == {"showing": "sender"}
    assert says_of({"type": "enum", "values": ["HDMI1"]}) == {}


# --- What is suggested for it ---


def _suggested(knows, shown="", worked=""):
    """What is picked already for two sources of one receiver, in a project that has something the senders ``shown``
    report, and the same two sources for each receiver ``worked``."""
    piece = _piece(source("aa1", "bb1", 1), source("aa2", "bb1", 2))
    there = [control(f"on_{id_}", "label", bindings={"show": {"value": {"key": f"device.hub.sender.{id_}.signal"}}}) for id_ in shown.split()]
    there += [source(tx, rx) for rx in worked.split() for tx in ("dd1", "dd2")]
    room = Room(project(page("main", *there), devices=(hub(),)), knows, NO_FILES)
    choices = match(piece, room, needs_of(piece)).choices
    assert all(choice.ask for key, choice in choices.items() if key.startswith("child:"))
    assert not any(option.note for option in choices[child_key("hub", "sender", "aa1")].options)
    return [choices[child_key("hub", type_, id_)].chosen for type_, id_ in (("sender", "aa1"), ("sender", "aa2"), ("receiver", "bb1"))]


@pytest.mark.parametrize("has, project_has, suggested", [
    (("dd1 dd2 dd3", "ee1 ee2"), {}, ["dd1", "dd2", "ee1"]),
    (("dd1 dd2 dd3", "ee1 ee2"), {"shown": "dd1 dd2"}, ["dd1", "dd2", "ee1"]),
    (("dd1 dd2 dd3", "ee1 ee2"), {"worked": "ee1"}, ["dd1", "dd2", "ee2"]),
    (("dd1 dd2 dd3", "ee1 ee2"), {"worked": "ee1 ee2"}, ["dd1", "dd2", "ee1"]),
    (("dd1", "ee1 ee2"), {}, ["dd1", "", "ee1"]),
    (("aa2 dd1", "ee1 ee2"), {}, ["dd1", "aa2", "ee1"]),
], ids=["in order", "a source is not used up", "the next receiver", "every receiver has it", "fewer than it uses", "one that is there stays"])
def test_on_a_system_with_others_the_ones_it_has_are_suggested_in_order(has, project_has, suggested):
    assert _suggested(having(*has), **project_has) == suggested
