"""Whether a collection goes with a driver: what it does and shows is held
against what the driver has, and a device of any other driver is refused."""

import pytest

from openavc.core.collection_fit import NotForDriver, misfits, refuse_other_devices
from tests.collection_helpers import DISPLAY, MIXER, control, device, page, press, project, saved, send, shows

SCRIPT = 'from openavc import devices\n\n\nasync def loud():\n    await devices.send("mixer", "set_level", {"zone": 1, "level": 5})\n'
LISTED = {**DISPLAY, "commands": {**DISPLAY["commands"], "set_input": {"params": {"input": {"type": "enum", "values": ["hdmi1", "usb"]}}}},
          "state_variables": {"power": {"type": "enum", "values": ["on", "off"]}}}


def _mixer(*controls, **parts):
    return saved(project(page("main", *controls), devices=(device("mixer", "acme_mixer", zones=4),), **parts)).collection


def _display(*controls, **parts):
    return saved(project(page("main", *controls), devices=(device("display", "acme_display"),), **parts)).collection


def _said(collection, driver):
    return [(check.name, check.note) for check in misfits(collection, "The Driver", driver)]


def _without(driver, part, name):
    return {**driver, part: {key: value for key, value in driver[part].items() if key != name}}


def test_one_fits_the_driver_it_was_saved_on_and_a_copy_of_it_under_another_name():
    level = control("level", "fader", bindings={
        "do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}, "show": {"value": {"key": "device.mixer.zone.02.level"}}})
    collection = _mixer(level, control("mute", bindings=press(send("mixer", "set_mute", zone=1, muted=True))))
    assert _said(collection, MIXER) == _said(collection, {**MIXER, "id": "my_mixer", "name": "Mine"}) == []


def test_a_command_the_driver_does_not_have_is_said_of_each_control_and_macro():
    collection = _display(control("on", bindings=press(send("display", "power_on"), {"action": "macro", "macro": "start"})),
                          macros=[{"id": "start", "name": "Start", "steps": [send("display", "power_on")]}])
    said = _said(collection, _without(DISPLAY, "commands", "power_on"))
    assert [name for name, _note in said] == ["On", "Start (step 1)"]
    # What could be chosen instead is for whoever changes the collection, and no use in the refusal.
    assert {note for _name, note in said} == {"The Driver has no Power On."}


def test_a_value_the_driver_never_takes_is_said():
    collection = _display(control("source", bindings=press(send("display", "set_input", input="hdmi9"))))
    assert _said(collection, DISPLAY) == []
    assert [name for name, _note in _said(collection, LISTED)] == ["Source"]


def test_a_status_the_driver_does_not_report_is_said():
    collection = _display(control("lamp", "label", bindings=shows("device.display.power")))
    assert _said(collection, _without(DISPLAY, "state_variables", "power")) == [("Lamp", "The Driver has no Power to show.")]


def test_a_child_entity_status_and_the_type_itself_are_held_against_the_driver():
    collection = _mixer(control("level", "label", bindings=shows("device.mixer.zone.02.level")))
    assert _said(collection, MIXER) == []
    assert [name for name, _note in _said(collection, {**MIXER, "child_entity_types": {}})] == ["Level"]


def test_nothing_is_said_of_a_status_no_driver_declared_when_it_was_saved():
    collection = _display(control("lamp", "label", bindings=shows("device.display.made_up")))
    assert _said(collection, DISPLAY) == []


def test_a_script_is_read_too():
    room = project(page("main", control("go", bindings=press({"action": "script.call", "function": "loud"}))),
                   devices=(device("mixer", "acme_mixer", zones=4),), scripts=[{"id": "room", "file": "room.py"}])
    from tests.collection_helpers import files
    collection = saved(room, held=files({"room": SCRIPT})).collection
    assert collection.scripts
    assert _said(collection, MIXER) == []
    assert _said(collection, _without(MIXER, "commands", "set_level"))


def test_one_that_uses_another_driver_names_what_does():
    both = saved(project(
        page("main", control("on", bindings=press(send("display", "power_on"))), control("mute", bindings=press(send("mixer", "set_mute", zone=1, muted=True)))),
        devices=(device("display", "acme_display"), device("mixer", "acme_mixer", zones=4)),
    )).collection
    with pytest.raises(NotForDriver) as refused:
        refuse_other_devices(both, "acme_mixer")
    assert [other.name for other in refused.value.others] == ["On"]
    with pytest.raises(NotForDriver) as refused:
        refuse_other_devices(both, "acme_display")
    assert [other.name for other in refused.value.others] == ["Mute"]


def test_two_devices_on_one_driver_are_its_own_and_no_device_is_nobodys():
    two = saved(project(
        page("main", *(control(id_, bindings=press(send(id_, "power_on"))) for id_ in ("left", "right"))),
        devices=(device("left", "acme_display"), device("right", "acme_display")),
    )).collection
    refuse_other_devices(two, "acme_display")
    refuse_other_devices(two, "my_display")
    with pytest.raises(NotForDriver, match="uses no device"):
        refuse_other_devices(saved(project(page("main", control("title", "label")))).collection, "acme_display")
