"""Saving a collection: what comes along, what is offered, and what stays behind."""

import json

import pytest

from openavc.core.collection.file import open_one, write_file
from openavc.core.collection.room import Room
from openavc.core.collection.save import Picked, save
from tests.collection_helpers import (
    INSTALLED, control, device, files, page, press, project, saved, send, shows,
)

MIXER = device("mixer", "acme_mixer", zones=4)
DISPLAY = device("display", "acme_display")


def _text(piece) -> str:
    return write_file([piece]).decode()


def test_a_control_brings_everything_behind_it():
    room = project(
        page("main", control("go", icon="assets://go.svg", bindings=press({"action": "macro", "macro": "start"})),
             control("other")),
        devices=(MIXER, DISPLAY),
        macros=[
            {"id": "start", "name": "Start", "steps": [{"action": "macro", "macro": "route"}, send("display", "power_on")]},
            {"id": "route", "name": "Route", "steps": [{"action": "state.set", "key": "var.source", "value": "pc"}]},
            {"id": "unrelated", "name": "Unrelated", "steps": []},
        ],
        variables=[{"id": "source", "type": "string"}, {"id": "unused", "type": "string"}],
    )
    piece = saved(room, "go", held=files(images={"go.svg": b"<svg xmlns='http://www.w3.org/2000/svg'/>"})).collection
    assert [e.id for e in piece.controls.elements] == ["go"]
    assert {m.id for m in piece.macros} == {"start", "route"}
    assert [v.id for v in piece.variables] == ["source"]
    assert list(piece.images) == ["go.svg"]
    assert piece.devices["display"].commands == ["power_on"]
    assert "mixer" not in piece.devices


@pytest.mark.parametrize("key, reading", [
    ("device.display.connected", "connected"),
    ("device.display.offline_reason", "offline_reason"),
    ("device.mixer.zone.02.online", "zone.*.online"),
])
def test_a_value_openavc_gives_every_device_is_a_reading_like_any_other(key, reading):
    room = project(page("main", control("light", "status_led", bindings=shows(key))), devices=(MIXER, DISPLAY))
    result = saved(room, "light")
    assert [role.readings for role in result.collection.devices.values()] == [[reading]]
    assert result.left_out == []


def test_what_a_step_does_not_read_is_not_saved():
    room = project(
        page("main", control("go", bindings=press({"action": "macro", "macro": "wait"}))), devices=(DISPLAY,),
        macros=[{"id": "wait", "name": "Wait", "steps": [
            {"action": "delay", "seconds": 1, "device": "display", "somebody_elses": "display"},
        ]}],
    )
    piece = saved(room, "go").collection
    assert piece.devices == {}
    assert "display" not in _text(piece)


def test_a_matrix_and_a_color_picker_come_with_their_devices():
    matrix = control("routes", "matrix", matrix_config={
        "sources": [{"value": 1, "label": "PC"}],
        "destinations": [{"value": 1, "label": "Left", "route_key": "device.mixer.zone.01.level"}],
    })
    picker = control("color", "color_picker", bindings=shows("device.display.color"))
    piece = saved(project(page("main", matrix, picker), devices=(MIXER, DISPLAY))).collection
    assert set(piece.devices) == {"mixer", "display"}
    assert set(piece.devices["mixer"].children["zone"].used) == {"01"}


def test_a_device_group_is_something_to_match():
    room = project(
        page("main", control("off", bindings=press({"action": "macro", "macro": "off"}))), devices=(DISPLAY,),
        device_groups=[{"id": "displays", "name": "Displays", "device_ids": ["display"]}],
        macros=[{"id": "off", "name": "Off", "steps": [{"action": "group.command", "group": "displays", "command": "power_off"}]}],
    )
    piece = saved(room, "off").collection
    assert (piece.groups["displays"].name, piece.groups["displays"].commands) == ("Displays", ["power_off"])


def test_one_zone_in_any_form_is_one_zone():
    room = project(
        page("main", control("level", "fader", bindings={
            "do": {"change": [send("mixer", "set_level", zone=2, level="$value")]},
            "show": {"value": {"key": "device.mixer.zone.02.level"}},
        }), control("mute", bindings=press(send("mixer", "set_mute", zone="2", muted=True)))),
        devices=({**MIXER, "child_entities": {"zone": {"02": {"label": "Balcony"}}}},),
    )
    assert saved(room).collection.devices["mixer"].children["zone"].used == {"02": "Balcony"}


def test_a_private_value_never_leaves_the_project():
    room = project(page("main", control("sign_in", bindings=press(send("mixer", "sign_in", pin="4821")))), devices=(MIXER,))
    result = saved(room, "sign_in")
    assert "4821" not in _text(result.collection)
    assert "pin" in result.left_out[0].why


def test_a_private_value_sent_to_a_group_never_leaves_the_project():
    unlock = {"action": "group.command", "group": "all", "command": "sign_in", "params": {"pin": "4821"}}
    room = project(page("main", control("go", bindings=press({"action": "macro", "macro": "unlock"}))), devices=(MIXER,),
                   device_groups=[{"id": "all", "name": "All", "device_ids": ["mixer"]}],
                   macros=[{"id": "unlock", "name": "Unlock", "steps": [unlock]}])
    result = saved(room, "go")
    assert "4821" not in _text(result.collection) and [left.where for left in result.left_out] == ["Unlock"]


def test_a_login_in_a_web_address_is_left_out_and_said():
    room = project(page("main", control("cam", "image", src="http://admin:s3cret@cam.local/live?size=2"),
                        background={"image": "https://a:b@cdn.local/x.png"}))
    result = saved(room, "cam")
    assert result.collection.controls.elements[0].src == "http://cam.local/live?size=2"
    assert "s3cret" not in _text(result.collection) and "login" in result.left_out[0].why
    assert saved(room).collection.pages[0].background.image == "https://cdn.local/x.png"


@pytest.mark.parametrize("key, said", [("plugin.sip.state", "comes from a plugin"), ("isc.lobby.var.on", "comes from another system")])
def test_a_value_from_a_plugin_or_another_system_is_said(key, said):
    left, = saved(project(page("main", control("light", "status_led", bindings=shows(key)))), "light").left_out
    assert left.where == "Light" and key in left.why and said in left.why


def _started_by(pattern: str):
    """A button that runs a macro, and another macro that starts on ``pattern``."""
    return project(
        page("main", control("source_1", bindings=press({"action": "macro", "macro": "start"}))), macros=[
            {"id": "start", "name": "Start", "steps": []},
            {"id": "after", "name": "After", "steps": [], "triggers": [{"id": "t", "type": "event", "event_pattern": pattern}]}])


@pytest.mark.parametrize("pattern", ["macro.completed.start", "ui.press.source_1", "ui.*.source_1", "state.changed.ui.source_1.label"])
def test_what_starts_on_a_macro_or_a_control_here_comes_with_it(pattern):
    assert {m.id for m in saved(_started_by(pattern), "source_1").collection.macros} == {"start", "after"}


def test_what_starts_on_several_controls_by_one_pattern_is_said():
    """Taken along, it would hear the controls of every other add too."""
    result = saved(_started_by("ui.press.source_*"), "source_1")
    assert [m.id for m in result.collection.macros] == ["start"]
    assert [left.where for left in result.left_out] == ["After"] and "ui.press.source_*" in result.left_out[0].why


@pytest.mark.parametrize("pattern", ["ui.press.*", "*", "macro.completed.*", "custom.ready"])
def test_what_listens_to_everything_has_nothing_to_do_with_it(pattern):
    result = saved(_started_by(pattern), "source_1")
    assert [m.id for m in result.collection.macros] == ["start"] and result.left_out == []


def test_custom_html_and_plugin_controls_stay_behind_and_the_rest_is_saved():
    room = project(
        page("main", control("map", "custom"), control("tiles", "plugin"), control("go", css_class="hero"),
             custom_file="map/index.html", grant={"devices": ["display"]}),
        devices=(DISPLAY,),
    )
    result = saved(room)
    assert [e.id for e in result.collection.pages[0].elements] == ["go"]
    assert {left.where for left in result.left_out} == {"Map", "Tiles", "Go"}
    assert "display" not in _text(result.collection) and "map/index" not in _text(result.collection)


def test_saving_changes_nothing_in_the_project():
    room = project(
        page("main", control("go", css_class="hero", bindings=press({"action": "macro", "macro": "a"}))), devices=(DISPLAY,),
        macros=[{"id": "a", "name": "A", "steps": [send("display", "power_on")], "triggers": [{"id": "t", "type": "startup"}]}],
    )
    before = room.model_dump_json()
    saved(room, "go")
    assert room.model_dump_json() == before


def test_a_dialog_comes_along_and_another_page_is_offered():
    room = project(
        page("main", control("ask", bindings=press({"action": "ui.navigate", "page": "sure"})),
             control("more", bindings=press({"action": "ui.navigate", "page": "advanced"}))),
        page("sure", control("yes"), page_type="overlay"), page("advanced", control("knob")),
    )
    result = saved(room, "ask", "more")
    assert [p.id for p in result.collection.pages] == ["sure"]
    assert [(o.kind, o.id) for o in result.offers] == [("page", "advanced")]
    taken = saved(room, "ask", "more", also=(("page", "advanced"),))
    assert {p.id for p in taken.collection.pages} == {"sure", "advanced"} and taken.offers == []


def test_a_control_another_one_needs_is_offered():
    room = project(page("main", control("mode", "select"), control("name", "label", bindings=shows("ui.mode.value"))))
    assert [(o.kind, o.id) for o in saved(room, "name").offers] == [("control", "mode")]
    assert saved(room, "name", also=(("control", "mode"),)).offers == []


ROOM_SCRIPT = '''"""The room."""
from openavc import devices, on_event, on_state_change, state

STEP = 5
NAMES = {"on": "Ready"}


async def louder():
    await devices.send("mixer", "set_level", {"zone": 2, "level": STEP})


@on_event("ui.press.bell")
async def ring(event):
    await louder()


# What the label says.
@on_state_change("device.display.power")
async def say(key, old, new):
    state.set("var.status", NAMES.get(new, "Off"))


@on_state_change("device.mixer.power")
async def protect(key, old, new):
    state.set("var.status", "Protecting")
    await devices.send("display", "power_off")
'''


def _script_room(**parts):
    return project(
        page("main", control("up", bindings=press({"action": "script.call", "script": "room", "function": "louder"})),
             control("bell"), control("status", "label", bindings=shows("var.status"))),
        devices=(MIXER, DISPLAY), scripts=[{"id": "room", "file": "room.py"}],
        variables=[{"id": "status", "type": "string"}], **parts,
    )


def test_a_script_brings_only_what_the_control_uses():
    source = saved(_script_room(), "up", held=files({"room": ROOM_SCRIPT})).collection.scripts["room"].source
    assert "STEP = 5" in source and "async def louder" in source
    assert "ring" not in source and "NAMES" not in source


def test_what_listens_to_a_control_comes_with_it():
    source = saved(_script_room(), "bell", held=files({"room": ROOM_SCRIPT})).collection.scripts["room"].source
    assert '@on_event("ui.press.bell")' in source and "async def louder" in source


def test_what_keeps_a_value_right_comes_and_what_acts_by_itself_is_offered():
    result = saved(_script_room(), "status", held=files({"room": ROOM_SCRIPT}))
    source = result.collection.scripts["room"].source
    assert "# What the label says." in source and "protect" not in source
    assert [o.id for o in result.offers] == ["room:protect"]


def test_a_macros_schedule_is_offered_and_one_picked_by_name_keeps_it():
    room = project(
        page("main", control("off", bindings=press({"action": "macro", "macro": "off"}))), devices=(DISPLAY,),
        macros=[{"id": "off", "name": "Off", "steps": [send("display", "power_off")],
                 "triggers": [{"id": "night", "type": "schedule", "cron": "0 22 * * *"}]}],
    )
    result = saved(room, "off")
    assert result.collection.macros[0].triggers == []
    assert [(o.kind, o.id) for o in result.offers] == [("macro", "off")]
    alone = save(Room(room, INSTALLED, files()), Picked(macros=("off",)), "Off").collection
    assert alone.controls is None and [t.id for t in alone.macros[0].triggers] == ["night"]


def test_a_macro_that_follows_a_variable_the_control_changes_comes_with_its_trigger():
    room = project(
        page("main", control("level", "fader", bindings=shows("var.level") | {
            "do": {"change": [{"action": "state.set", "key": "var.level", "value": "$value"}]}})),
        devices=(MIXER,), variables=[{"id": "level", "type": "number"}],
        macros=[{"id": "apply", "name": "Apply", "steps": [send("mixer", "set_level", zone=1, level="$var.level")],
                 "triggers": [{"id": "t", "type": "state_change", "state_key": "var.level"}]}],
    )
    assert [t.id for t in saved(room, "level").collection.macros[0].triggers] == ["t"]


def test_a_script_that_cannot_be_read_does_not_stop_the_save():
    result = saved(_script_room(), "up", held=files({"room": "def louder(:"}))
    assert [e.id for e in result.collection.controls.elements] == ["up"]
    assert "louder" in result.left_out[0].why


def test_an_image_that_cannot_come_is_said():
    room = project(page("main", control("go", icon="assets://gone.png")))
    assert "gone.png" in saved(room, "go").left_out[0].why


def test_the_same_save_is_the_same_file():
    room = _script_room()
    held = files({"room": ROOM_SCRIPT})
    pieces = [saved(room, held=held).collection for _ in range(2)]
    pieces[1].id = pieces[0].id
    assert write_file([pieces[0]]) == write_file([pieces[1]]) == write_file([open_one(write_file([pieces[0]]))])
    assert json.loads(write_file([pieces[0]]))["format_version"] == 1


@pytest.mark.parametrize("address, kept", [
    ("http://admin:p@ss@cam.local/live", "http://cam.local/live"),
    ("rtsp://admin:pa/ss@10.0.0.5/s", "rtsp://10.0.0.5/s"),
    ("http://admin:pa ss@cam/", "http://cam/"),
    ("https://token123@host/x", "https://host/x"),
    ("//admin:pw@cam/x", "//cam/x"),
    ("https://cam/live?user=admin&password=s3cret&size=2", "https://cam/live?user=&password=&size=2"),
    ("https://maps.local/api?key=AIza#access_token=ab", "https://maps.local/api?key=#access_token="),
])
def test_every_way_a_login_is_written_into_an_address_is_left_out(address, kept):
    result = saved(project(page("main", control("cam", "web", url=address))), "cam")
    assert result.collection.controls.elements[0].url == kept
    assert [left.why for left in result.left_out] == ["The login in its web address is not saved. Enter it after adding."]


@pytest.mark.parametrize("address", [
    "http://host/image@2x.png", "http://host:8080/x@y", "http://[fe80::1]/a@b", "sip:room@acme.example", "see http://host/a or b@c",
    "see http://cam:x/y or email help@acme.example", "//host:abc;" * 3,
])
def test_an_address_with_no_login_is_saved_as_it_is(address):
    result = saved(project(page("main", control("cam", "web", url=address))), "cam")
    assert result.collection.controls.elements[0].url == address and result.left_out == []


def test_a_macro_that_is_not_here_is_said():
    room = project(page("main", control("go", bindings=press({"action": "macro", "macro": "gone"}))))
    assert [tuple(left) for left in saved(room, "go").left_out] == [("Go", "It uses the macro gone, which is not in this project.")]


def test_a_macro_whose_progress_is_shown_comes_along():
    room = project(page("main", control("bar", "label", bindings=shows("system.macro.start.progress"))),
                   macros=[{"id": "start", "name": "Start", "steps": []}])
    assert [m.id for m in saved(room, "bar").collection.macros] == ["start"]


def _on_zone(id_: str, zone: int):
    return control(id_, "fader", bindings={
        "do": {"change": [send("mixer", "set_level", zone=zone, level="$value")]}, "show": {"value": {"key": f"device.mixer.zone.{zone:02}.level"}}})


def _picks_zones(*zones: int):
    return control("pick", "select", options=[{"label": f"Z{z}", "value": str(z)} for z in zones],
                   bindings={"do": {"change": [send("mixer", "set_mute", zone="$value", muted=True)]}})


@pytest.mark.parametrize("controls, picked", [
    ([_picks_zones(2, 3)], ["02", "03"]), ([_picks_zones(2, 3), _on_zone("a", 2)], ["03"]), ([_on_zone("a", 2), _picks_zones(2)], []),
])
def test_a_zone_a_control_works_is_not_one_only_picked_from(controls, picked):
    room = project(page("main", *controls), devices=(device("mixer", "acme_mixer", zones=4),))
    assert sorted(saved(room).collection.devices["mixer"].children["zone"].picked) == picked


def test_what_a_matrix_shows_of_the_outputs_it_lists_is_part_of_picking_them():
    rows = [{"value": n, "label": f"R{n}", "route_key": f"device.router.output.{n:02}.input"} for n in (1, 2)]
    matrix = control("routes", "matrix", matrix_config={"sources": [{"value": 1, "label": "PC"}], "destinations": rows},
                     bindings={"do": {"route": [send("router", "route", output="$output", input="$input")]}})
    room = project(page("main", matrix), devices=(device("router", "acme_router", outputs=4, inputs=4),))
    assert saved(room).collection.devices["router"].children["output"].picked == ["01", "02"]
