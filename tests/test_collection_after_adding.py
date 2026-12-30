"""After an add: taking it out again, and connecting later what the project did not have."""

import pytest

from openavc.core.collection_add import add, outside
from openavc.core.collection_connect import connect, waiting
from openavc.core.collection_match import match
from openavc.core.collection_place import Spot
from openavc.core.collection_record import parts_of, record_of
from openavc.core.collection_refs import IMAGE, SCRIPT
from openavc.core.collection_room import Room
from openavc.core.collection_take_out import plan, take_out
from openavc.core.project_loader import PageGroup, ProjectConfig
from tests.collection_helpers import (
    INSTALLED, control, device, element, files, page, press, project, saved, send, shows,
)

SCRIPT_TEXT = """from openavc import devices, on_event, state


@on_event("custom.ready")
async def hear(event):
    state.set("var.status", "on")
    await devices.send("display", "power_on")
"""


class Place:
    """A project and the files beside it, added to and taken from as the server does."""

    def __init__(self, room: ProjectConfig, scripts=None, images=None):
        self.project, self.scripts, self.images = room, dict(scripts or {}), dict(images or {})

    @property
    def room(self) -> Room:
        return Room(self.project, INSTALLED, files(self.scripts, self.images))

    def add(self, piece, id_: str = "one", spot: Spot | None = None, **answers: str):
        given = {key.replace("__", ":"): value for key, value in answers.items()}
        added = add(self.room, piece, match(piece, self.room, outside=outside(piece), answers=given), spot or Spot("main"))
        self.scripts |= {name.removesuffix(".py"): source for name, source in added.scripts.items()}
        self.images |= added.images
        record = record_of(self.room, id_, piece.name, added)
        self.project.added_collections.append(record)
        return record

    def take_out(self, record):
        done = take_out(self.room, record)
        for part in done.goes:
            {SCRIPT: self.scripts, IMAGE: self.images}.get(part.kind, {}).pop(part.id, None)
        return done

    def connect(self, record, **answers: str):
        self.scripts |= connect(self.room, record, {key.replace("__", ":"): value for key, value in answers.items()})

    def dump(self) -> dict:
        return self.project.model_dump(mode="json")


def _whole():
    """A control whose macro, variable, script and picture are all its own, with a control in it."""
    ready = {"action": "event.emit", "event": "custom.ready"}
    return Place(
        project(
            page("main", control("box", "group"),
                 control("go", parent="box", icon="assets://go.png", bindings=press({"action": "macro", "macro": "start"}) | shows("var.status"))),
            devices=(device("display", "acme_display"),), variables=[{"id": "status", "type": "string", "label": "Status"}],
            scripts=[{"id": "room", "file": "room.py"}],
            macros=[{"id": "start", "name": "Start", "steps": [send("display", "power_on"), ready]}],
        ), {"room": SCRIPT_TEXT}, {"go.png": b"\x89PNG one"},
    )


def _piece():
    held = _whole()
    return saved(held.project, "box", held=held.room.files).collection


def _empty(*devices, **parts) -> Place:
    return Place(project(devices=devices or (device("display", "acme_display"),), **parts))


# --- Taking out ---


def test_taken_out_the_project_is_as_it_was():
    place = _empty()
    before = place.dump()
    record = place.add(_piece())
    assert {part.kind for part in parts_of(record)} == {"control", "macro", "variable", "script", "image"}
    done = place.take_out(record)
    assert done.stays == [] and place.dump() == before and (place.scripts, place.images) == ({}, {})


def test_a_whole_page_goes_with_everything_on_it():
    held, place = _whole(), _empty()
    before = place.dump()
    record = place.add(saved(held.project, held=held.room.files).collection)
    assert record.parts["page"].keys() == {"main_2"} and "control" not in record.parts
    assert place.take_out(record).stays == [] and place.dump() == before


def test_one_of_two_is_taken_out_and_the_other_keeps_working():
    place = _empty()
    first = place.add(_piece())
    alone = place.dump()
    second = place.add(_piece(), "two")
    place.take_out(second)
    assert place.dump() == alone
    assert place.take_out(first).stays == [] and place.project.macros == []


def test_moving_a_control_does_not_make_it_somebodys_own():
    place = _empty()
    record = place.add(_piece())
    for layout in place.project.ui.pages[0].layouts:
        layout.placements["box"] = layout.placements["box"].model_copy(update={"x": 50})
    assert place.take_out(record).stays == []


def test_what_somebody_changed_stays_with_what_it_uses():
    place = _empty()
    record = place.add(_piece())
    element(place.project, "go").label = "Projector"
    done = place.take_out(record)
    stays = {stay.name: stay.why for stay in done.stays}
    assert stays["Projector"] == "It has been changed since it was added."
    assert stays["Box"] == stays["Start"] == stays["Status"] == stays["go.png"] == "Projector uses it."
    assert place.project.added_collections == [] and element(place.project, "go").label == "Projector"


@pytest.mark.parametrize("change, kinds", [
    ("macro", {"macro", "variable", "script"}), ("variable", {"variable"}), ("script", {"variable", "script"}),
])
def test_one_changed_part_keeps_only_what_it_needs(change, kinds):
    """The macro sends the event the script hears, and the script sets the variable."""
    place = _empty()
    record = place.add(_piece())
    if change == "macro":
        place.project.macros[0].name = "Begin"
    elif change == "variable":
        place.project.variables[0].label = "State"
    else:
        place.scripts["room"] += "\n# mine\n"
    done = place.take_out(record)
    assert {part.kind for part in done.goes} == {"control", "image", "macro", "variable", "script"} - kinds
    assert bool(place.project.macros) == ("macro" in kinds) and bool(place.scripts) == ("script" in kinds)


def test_what_something_else_now_uses_stays_and_says_who():
    place = _empty()
    record = place.add(_piece())
    own = control("mine", bindings=press({"action": "macro", "macro": "start"}))
    place.project.ui.pages.append(project(page("other", own)).ui.pages[0])
    done = place.take_out(record)
    assert ("Start", "Mine uses it.") in done.stays and [part.kind for part in done.goes] == ["control", "control", "image"]
    assert [macro.id for macro in place.project.macros] == ["start"]


def test_a_page_that_is_the_home_page_stays():
    held, place = _whole(), _empty()
    record = place.add(saved(held.project, held=held.room.files).collection)
    place.project.ui.settings.idle_page = "main_2"
    assert "Main 2" in {stay.name for stay in place.take_out(record).stays}
    assert place.project.macros and place.scripts and place.images


@pytest.mark.parametrize("named, who", [
    (lambda ui: ui.page_groups.append(PageGroup(name="Evening", pages=["main_2"])), "Page group Evening uses it."),
    (lambda ui: setattr(ui.settings, "idle_page", "main_2"), "Panel Settings uses it."),
])
def test_what_keeps_a_page_is_named(named, who):
    held, place = _whole(), _empty()
    record = place.add(saved(held.project, held=held.room.files).collection)
    named(place.project.ui)
    assert ("Main 2", who) in place.take_out(record).stays


def test_somebodys_own_control_put_in_an_added_container_keeps_the_container():
    place = _empty()
    record = place.add(_piece())
    place.project.ui.pages[0].elements.append(project(page("main", control("mine", parent="box"))).ui.pages[0].elements[0])
    done = place.take_out(record)
    assert [(stay.name, stay.why) for stay in done.stays if stay.name == "Box"] == [("Box", "Mine uses it.")]
    assert [e.id for e in place.project.ui.pages[0].elements] == ["box", "mine"]


def test_what_a_kept_control_sets_off_stays_too():
    """The macro is named by no control: its trigger names the button."""
    pressed = {"id": "t", "type": "event", "event_pattern": "ui.press.go"}
    held = project(page("main", control("go")), macros=[{"id": "start", "name": "Start", "steps": [], "triggers": [pressed]}])
    place = _empty()
    record = place.add(saved(held, "go").collection)
    assert record.parts.keys() == {"control", "macro"}
    element(place.project, "go").label = "Mine"
    assert [stay.name for stay in place.take_out(record).stays] == ["Mine", "Start"]


def test_an_event_of_the_projects_own_never_keeps_what_hears_it():
    ready = {"action": "event.emit", "event": "custom.ready"}
    place = _empty(macros=[{"id": "own", "name": "Own", "steps": [ready]}])
    record = place.add(_piece())
    assert place.take_out(record).stays == [] and place.scripts == {}


def test_something_of_your_own_that_uses_a_control_on_an_added_page_keeps_the_page():
    held, place = _whole(), _empty()
    record = place.add(saved(held.project, held=held.room.files).collection)
    place.project.macros += project(macros=[{"id": "own", "name": "Own", "steps": [
        {"action": "state.set", "key": "ui.go.label", "value": "x"}]}]).macros
    assert ("Main 2", "Own uses it.") in place.take_out(record).stays


def test_a_part_already_deleted_is_not_missed():
    place = _empty()
    record = place.add(_piece())
    place.project.macros = []
    assert "Start" not in plan(place.room, record).names
    assert place.take_out(record).stays == []


def test_what_the_project_had_already_is_never_part_of_the_add():
    held = _whole()
    images = dict(held.images)
    record = held.add(_piece(), "two")
    assert "image" not in record.parts
    held.take_out(record)
    assert held.images == images


# --- Connecting later ---


def _fader():
    level = control("level", "fader", bindings={
        "do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}, "show": {"value": {"key": "device.mixer.zone.02.level"}}})
    return saved(project(page("main", level), devices=(device("mixer", "acme_mixer", zones=4),)), "level").collection


def _uses(place: Place, id_: str = "level") -> tuple:
    bindings = element(place.project, id_).bindings
    action = bindings["do"]["change"][0]
    return action["device"], action["params"]["zone"], bindings["show"]["value"]["key"]


def _join(place: Place, *devices) -> None:
    place.project.devices += project(devices=devices).devices


def test_a_device_added_later_is_connected_where_it_waited():
    place = _empty()
    place.project.devices = []
    record = place.add(_piece())
    assert [choice.key for choice in waiting(place.room, record)] == ["device:display"]
    _join(place, device("lobby", "acme_display"))
    choice, = waiting(place.room, record)
    assert (choice.chosen, [option.id for option in choice.options]) == ("lobby", ["lobby"])
    place.connect(record, device__display="lobby")
    assert waiting(place.room, record) == [] and record.waiting == {}
    assert place.project.macros[0].steps[0].device == "lobby" and 'send("lobby"' in place.scripts["room"]


def test_naming_the_device_brings_up_its_zones_and_both_are_connected():
    place = Place(project())
    record = place.add(_fader())
    _join(place, device("dsp", "acme_mixer", zones=3))
    assert [c.key for c in waiting(place.room, record, {"device:mixer": "dsp"})] == ["device:mixer", "child:mixer:zone:02"]
    place.connect(record, device__mixer="dsp", child__mixer__zone__02="03")
    assert _uses(place) == ("dsp", 3, "device.dsp.zone.03.level") and record.waiting == {}


def test_a_zone_left_open_waits_under_the_device_it_is_now_on():
    place = Place(project())
    record = place.add(_fader())
    _join(place, device("dsp", "acme_mixer", zones=3))
    place.connect(record, device__mixer="dsp")
    assert _uses(place) == ("dsp", 2, "device.dsp.zone.02.level")
    choice, = waiting(place.room, record)
    assert choice.key == "child:dsp:zone:02"
    place.connect(record, child__dsp__zone__02="01")
    assert _uses(place) == ("dsp", 1, "device.dsp.zone.01.level") and waiting(place.room, record) == []


def test_the_same_one_added_twice_is_connected_apart():
    place = Place(project())
    first, second = place.add(_fader()), place.add(_fader(), "two")
    _join(place, device("dsp", "acme_mixer", zones=4))
    place.connect(first, device__mixer="dsp", child__mixer__zone__02="01")
    other = waiting(place.room, second)[0].key
    assert _uses(place)[0] == "dsp" and _uses(place, "level_2")[0] != "dsp"
    zone = waiting(place.room, second, {other: "dsp"})[1].key
    place.connect(second, **{other.replace(":", "__"): "dsp", zone.replace(":", "__"): "02"})
    assert _uses(place, "level_2") == ("dsp", 2, "device.dsp.zone.02.level") and _uses(place)[1] == 1


def test_connected_later_it_can_still_be_taken_out_whole():
    place = _empty()
    place.project.devices = []
    record = place.add(_piece())
    _join(place, device("lobby", "acme_display"))
    place.connect(record, device__display="lobby")
    assert place.take_out(record).stays == [] and place.project.macros == [] and place.scripts == {}


def test_connecting_does_not_hide_that_somebody_changed_it():
    place = _empty()
    place.project.devices = []
    record = place.add(_piece())
    place.project.macros[0].name = "Begin"
    _join(place, device("lobby", "acme_display"))
    place.connect(record, device__display="lobby")
    assert "Begin" in {stay.name for stay in place.take_out(record).stays}


def test_a_script_with_something_to_connect_is_never_shared():
    place = _empty()
    place.project.devices = []
    first, second = place.add(_piece()), place.add(_piece(), "two")
    assert set(place.scripts) == {"room", "room_2"}
    _join(place, device("left", "acme_display"), device("right", "acme_display"))
    place.connect(first, device__display="left")
    place.connect(second, **{waiting(place.room, second)[0].key.replace(":", "__"): "right"})
    assert 'send("left"' in place.scripts["room"] and 'send("right"' in place.scripts["room_2"]


def test_a_page_it_goes_to_is_connected_later():
    link = control("go", "page_nav", target_page="presets")
    piece = saved(project(page("main", link), page("presets")), "go").collection
    place = Place(project())
    record = place.add(piece, page__presets="")
    key, = record.waiting
    place.project.ui.pages.append(project(page("cameras")).ui.pages[0])
    place.connect(record, **{key.replace(":", "__"): "cameras"})
    assert element(place.project, "go").target_page == "cameras" and waiting(place.room, record) == []


def test_a_device_with_one_zone_is_connected_whole():
    place = Place(project())
    record = place.add(_fader())
    _join(place, device("dsp", "acme_mixer", zones=1))
    place.connect(record, device__mixer="dsp")
    assert _uses(place) == ("dsp", 1, "device.dsp.zone.01.level") and record.waiting == {}


def test_under_that_very_name_only_its_zone_is_left_to_say():
    """The zone the control has now is the likeliest: its own use of it is not another's."""
    place = Place(project())
    record = place.add(_fader())
    _join(place, device("mixer", "acme_mixer", zones=4))
    choice, = waiting(place.room, record)
    assert (choice.key, choice.chosen) == ("child:mixer:zone:02", "02")
    place.connect(record, child__mixer__zone__02="04")
    assert _uses(place) == ("mixer", 4, "device.mixer.zone.04.level") and record.waiting == {}


def test_a_device_since_added_under_that_very_name_is_connected_already():
    place = _empty()
    place.project.devices = []
    record = place.add(_piece())
    _join(place, device("display", "acme_display"))
    assert waiting(place.room, record) == []


def test_what_a_page_or_a_control_left_behind_was_called_is_said_until_it_is_connected():
    go = control("go", bindings=press({"action": "ui.navigate", "page": "cam"}))
    source = project(page("main", go), page("cam", name="Cameras"))
    piece = saved(source, "go").collection
    assert piece.outside["page:cam"].model_dump() == {"name": "Cameras", "used_by": ["Go"]}
    place = Place(project(page("main"), page("two")))
    record = place.add(piece)
    choice, = waiting(place.room, record)
    assert (choice.name, choice.note) == ("Cameras (page)", "Used by Go.")


def test_a_zone_left_open_keeps_the_name_it_had():
    piece = _fader()
    piece.devices["mixer"].children["zone"].used["02"] = "Balcony"
    place = Place(project())
    record = place.add(piece)
    _join(place, device("dsp", "acme_mixer", zones=3))
    place.connect(record, device__mixer="dsp")
    assert [choice.name for choice in waiting(place.room, record)] == ["Balcony (zone 02)"]
