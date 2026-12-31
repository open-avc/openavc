"""What is left to do is found from the control it is on: a control itself, and
what it runs, and what there is to choose for that control alone."""

from openavc.core.collection_connect import connect, questions, waiting
from openavc.core.collection_controls import Controls
from openavc.core.collection_needs import needs_of
from openavc.core.collection_problems import left_in
from openavc.core.collection_room import Room
from openavc.core.collection_told import Use
from tests.collection_helpers import control, device, files, press, project
from tests.collection_makes import INSTALLED, does, go, in_room, piece_of, recorded, rival_room, tell

RUN = {"action": "macro", "macro": "start"}
MACROS = {"macros": [
    {"id": "start", "name": "Start", "steps": [{"action": "macro", "macro": "look"}]},
    {"id": "look", "name": "Look", "steps": [tell("fade", seconds=1)]},
]}
FADE = "do:lights:fade?seconds=1"


def _on_rival(piece, *cleared):
    """Added on the other make with these left for later, and its record."""
    room = rival_room()
    return room, recorded(piece, room, dict.fromkeys(cleared, ""))


def _left_on(room, record):
    """Each control that something is left to do on, with what it is."""
    controls = Controls(in_room(room), record)
    return {(one.name, tuple(controls.of([(one.kind, one.id)]))) for one in left_in(in_room(room), record).problems}


def test_a_control_is_marked_for_itself_and_for_every_macro_it_runs():
    piece = piece_of(go(RUN), go(RUN, id_="again"), go(tell("power_on"), id_="on"), go(tell("dim"), id_="dim"), **MACROS)
    room, record = _on_rival(piece, FADE, "do:lights:dim")
    assert _left_on(room, record) == {("Look (step 1)", ("go", "again")), ("Dim", ("dim",))}


def test_a_macro_whose_status_is_only_shown_is_not_run_by_the_control():
    piece = piece_of(go(RUN), control("lamp", "status_led", bindings={"show": {"color": {"key": "macro.start.running"}}}), **MACROS)
    room, record = _on_rival(piece, FADE)
    assert _left_on(room, record) == {("Look (step 1)", ("go",))}


LISTENS = """from openavc import devices, on_event, on_state_change, state


@on_event("ui.change.level")
async def moved(event):
    await _send(event.get("value"))


async def _send(value):
    await devices.send("lights", "set_master", {"level": value})


@on_state_change("var.scene")
async def scene_changed(key, old, new):
    await devices.send("lights", "dim")


async def unused():
    await devices.send("lights", "power_on")
"""


def _scripted(*controls, **parts):
    piece = piece_of(*controls, scripts={"room": LISTENS}, **parts)
    room = rival_room()
    record = recorded(piece, room, {"device:lights": ""})
    return Room(room, INSTALLED, files({"room": piece.scripts["room"].source})), record


def test_a_control_a_script_listens_to_is_the_one_that_runs_it_and_names_what_it_asks_for():
    level = control("level", "slider", label="Volume", min=0, max=100)
    scene = control("scene", "button", label="Scene", bindings={"do": {"press": [{"action": "state.set", "key": "var.scene", "value": 1}]}})
    room, record = _scripted(level, scene, variables=[{"id": "scene", "type": "number", "label": "Scene"}])
    controls = Controls(room, record)
    assert controls.behind("level") == {("control", "level"), ("script", "room:moved"), ("script", "room:_send")}
    assert controls.of([("script", "room:_send")]) == ["level"]
    assert controls.of([("script", "room:scene_changed")]) == ["scene"]
    assert controls.of([("script", "room")]) == ["level", "scene"]
    by = {use.command: names for use, names in needs_of(piece_of(level, scripts={"room": LISTENS})).by["lights"].does.items()}
    assert by == {"set_master": ["Volume"]}


def test_a_function_nothing_runs_goes_by_its_own_name():
    room, _record = _scripted(control("level", "slider", min=0, max=100))
    called = room.runs.called("room")
    assert [called(name) for name in ("unused", "")] == ["unused in room.py", "room.py"]


def test_the_closest_control_names_it_and_many_are_counted():
    call = {"action": "script.call", "script": "room", "function": "unused"}
    piece = piece_of(*(control(f"b{n}", label=f"Button {n}", bindings=press(call)) for n in range(5)), scripts={"room": LISTENS})
    assert needs_of(piece).by["lights"].does[Use("power_on")] == ["Button 0, Button 1, Button 2 and 2 more"]


def test_macros_that_run_each_other_are_followed_once():
    macros = [{"id": one, "name": one, "steps": [{"action": "macro", "macro": other}]} for one, other in (("start", "look"), ("look", "start"))]
    room = rival_room()
    record = recorded(piece_of(go(RUN), macros=macros), room)
    assert Controls(in_room(room), record).behind("go") == {("control", "go"), ("macro", "start"), ("macro", "look")}


def test_only_what_a_control_needs_is_asked_for_it():
    piece = piece_of(go(RUN), go(tell("dim"), id_="dim"), **MACROS)
    room, record = _on_rival(piece, FADE, "do:lights:dim")
    behind = Controls(in_room(room), record).behind
    asked = {name: [one.key for one in questions(in_room(room), record, parts=behind(name)) if one.ask] for name in ("go", "dim")}
    assert asked == {"go": ["do:hall:fade?seconds=1"], "dim": ["do:hall:dim"]}
    connect(in_room(room), record, {"do:hall:dim": "blackout_on"})
    assert does(room, "dim") == [("blackout_on", {})]
    assert _left_on(room, record) == {("Look (step 1)", ("go",))}


def test_what_waits_for_a_device_is_on_each_control_that_uses_it():
    piece = piece_of(go(tell("power_on")), go(RUN, id_="run"), control("note", "label", text="Hello"), **MACROS)
    room = project(devices=(device("other", "acme_nothing", "Other"),))
    record = recorded(piece, room, {"device:lights": ""})
    there = Room(room, INSTALLED, files({}))
    [lights] = waiting(there, record)
    assert Controls(there, record).of(lights.waits_in) == ["go", "run"]


def test_another_controls_child_entity_is_still_used_when_only_one_is_asked_for():
    """The first control of an add does not offer itself what the second was given."""
    piece = piece_of(go(tell("set_area_level", area=1, level=5)), go(tell("set_area_level", area=2, level=5), id_="two"))
    room, record = _on_rival(piece, "child:lights:area:01")
    controls = Controls(in_room(room), record)
    whole, one = (
        {choice.key: choice.chosen for choice in questions(in_room(room), record, parts=parts)}
        for parts in (None, controls.behind("go"))
    )
    assert {key: whole[key] for key in one} == one
