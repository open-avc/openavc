"""The part of a script a collection takes, and the names changed in it."""

import pytest

from openavc.core.collection.names import CHILD, READING, Shape
from openavc.core.collection.refs import References
from openavc.core.collection.script import ScriptNames, to_check
from openavc.core.collection.script_part import ScriptUnreadable, functions_in, handlers_in, part_of
from tests.collection_helpers import MIXER

SHAPES = {"mixer": Shape.of(MIXER["commands"], MIXER["child_entity_types"])}


def rewritten(source: str) -> tuple[str, ScriptNames]:
    """The script with every name in it given an ``x``, and zone 2 made 7."""
    def visit(ref, where):
        if ref.kind == CHILD:
            return "07" if ref.name == "02" else ref.name
        if ref.kind == READING:
            return ref.name
        return f"{ref.name}x"

    names = ScriptNames(source, References(visit, lambda id_: SHAPES.get(id_, Shape())), lambda n: n in ("mixer", "lamp"), lambda function: "room.py")
    return names.rewritten(), names


@pytest.mark.parametrize("before, after", [
    ('devices.send("mixer", "power")', 'devices.send("mixerx", "power")'),
    ("devices.send('mixer', 'set_level', {'zone': 2})", "devices.send('mixerx', 'set_level', {'zone': 7})"),
    ('devices.send("mixer", "set_level", params={"zone": "02"})', 'devices.send("mixerx", "set_level", params={"zone": \'07\'})'),
    ('state.get("device.mixer.zone.02.level", 0)', 'state.get("device.mixerx.zone.07.level", 0)'),
    ('state.set("var.on", True)', 'state.set("var.onx", True)'),
    ('state.set("ui.go.label", "var.on")', 'state.set("ui.gox.label", "var.onx")'),
    ('macros.execute("start")', 'macros.execute("startx")'),
    ('events.emit("custom.ready")', 'events.emit("custom.readyx")'),
    ('log.info("the mixer is on")', 'log.info("the mixer is on")'),
    ('log.info("mixer")', 'log.info("mixer")'),
    ('state.get(f"device.mixer.zone.{n}.level")', 'state.get(f"device.mixerx.zone.{n}.level")'),
    ('after(600, macros.start, "off")', 'after(600, macros.start, "offx")'),
    ('every(5, devices.send, "mixer", "set_level", {"zone": 2})', 'every(5, devices.send, "mixerx", "set_level", {"zone": 7})'),
    ('after(9, state.set, "var.on", False)', 'after(9, state.set, "var.onx", False)'),
    ('log.info(f"{device.id} {var.name}")', 'log.info(f"{device.id} {var.name}")'),
    ("log.info(f\"{state.get('var.on')} {{var.on}}\")", "log.info(f\"{state.get('var.onx')} {{var.onx}}\")"),
    ('x = "é"; state.get("var.on")', 'x = "é"; state.get("var.onx")'),
])
def test_a_name_changes_where_it_stands(before, after):
    assert rewritten(before + "\n")[0] == after + "\n"


def test_devices_kept_in_a_table_change_with_the_loop_that_sends_to_them():
    source = 'ALL = ["mixer", "lamp"]\n\nasync def off():\n    for one in ALL:\n        await devices.send(one, "power_off")\n'
    assert 'ALL = ["mixerx", "lampx"]' in rewritten(source)[0]


@pytest.mark.parametrize("before, after", [
    ('AMP = "mixer"\ndevices.send(AMP, "set_level", {"zone": 2})', 'AMP = "mixerx"\ndevices.send(AMP, "set_level", {"zone": 7})'),
    ('AMP = "mixer"\nstate.get(f"device.{AMP}.power")', 'AMP = "mixerx"\nstate.get(f"device.{AMP}.power")'),
    ('SHOW = "start"\nmacros.execute(SHOW)', 'SHOW = "startx"\nmacros.execute(SHOW)'),
    ('ON = "var.on"\nstate.get(ON)', 'ON = "var.onx"\nstate.get(ON)'),
])
def test_a_name_set_once_at_the_top_changes_there(before, after):
    source, names = rewritten(before + "\n")
    assert source == after + "\n" and (names.unclear, names.pinned) == ([], set())


def test_a_name_that_is_set_again_is_not_one_that_can_be_followed():
    assert rewritten('AMP = "mixer"\nAMP = pick()\ndevices.send(AMP, "power")\n')[1].unclear == []
    assert rewritten('AMP = "one"\nAMP = pick()\ndevices.send(AMP, "power")\n')[1].unclear == [3]


@pytest.mark.parametrize("line", [
    'devices.send("mixer", "set_level", {"zone": zone})', 'devices.send(device, "set_level", {"zone": zone})',
    'state.get(f"device.mixer.zone.{zone}.level")', 'state.get(f"device.{device}.zone.{zone}.level")',
])
def test_what_a_control_gives_a_function_is_followed_from_the_control(line):
    function = f"async def go(device, zone):\n    {line}\n"
    names = rewritten(function)[1]
    assert (names.unclear, names.pinned) == ([], set())
    # Called by the script too, the zone may be another one.
    if '"mixer"' in line or "device.mixer" in line:
        assert rewritten(function + '\nasync def other():\n    await go("mixer", 3)\n')[1].pinned == {("mixer", "zone")}


@pytest.mark.parametrize("line", [
    'for n in ZONES: devices.send("mixer", "set_level", {"zone": n})', 'for n in ZONES: state.get(f"device.mixer.zone.{n}.level")',
    'for one in ["mixer", "lamp"]: devices.send(one, "set_level", {"zone": 2})', 'for one in ["mixer"]: state.get(f"device.{one}.zone.02.level")',
    'devices.send("mixer", "set_level", {**more})', 'devices.send("mixer", "set_level", what)',
    'AMP = "mixer"; state.get(f"device.{AMP}.zone.02.level")',
])
def test_a_zone_a_script_reaches_some_other_way_stays(line):
    names = rewritten(line + "\n")[1]
    assert (names.unclear, names.pinned) == ([], {("mixer", "zone")})


def test_a_command_sent_with_no_zone_keeps_none():
    assert rewritten('devices.send("mixer", "set_level", {"level": 5})\n')[1].pinned == set()


def test_what_stays_as_written_is_said():
    names = rewritten('for n in ZONES: devices.send("mixer", "set_level", {"zone": n})\nmacros.execute(name)\n')[1]
    assert [one[:2] for one in to_check(names, "room", {"mixer": "Bar Mixer"}.get)] == [
        ("room.py", "This script works out which zone of Bar Mixer it uses. Check in it that it is the right one."),
        ("room.py", "OpenAVC cannot tell what this line uses, so it stays as written: macros.execute(name)"),
    ]
    names = rewritten("macros.execute(one)\nmacros.execute(two)\n")[1]
    assert [one.note for one in to_check(names, "room", str)] == [
        "OpenAVC cannot tell what 2 of its lines use, so they stay as written. The first is: macros.execute(one)"]


def test_a_zone_the_script_works_out_stays_the_one_it_was_written_for():
    names = rewritten('async def go(n):\n    await devices.send("mixer", "set_level", {"zone": n + 1})\n')[1]
    assert names.pinned == {("mixer", "zone")}


@pytest.mark.parametrize("line", [
    'macros.execute(name)', 'state.get(f"var.{name}")', 'import openavc', 'from openavc import devices as d',
    'devices.send(state.get("var.which"), "power")', 'devices.send("mix" + "er", "power")', 'devices.send(f"mixer_{n}", "power")',
    'devices.send(which, "power")', 'state.get("device." + which + ".power")', 'state.get(f"device.{which}.power")',
    'state.get(state.get("var.key"))',
])
def test_a_line_that_cannot_be_followed_is_pointed_at(line):
    assert rewritten("x = 1\n" + line + "\n")[1].unclear == [2]


@pytest.mark.parametrize("source", [
    '"""device.mixer.power"""\n', '"""It reads device.mixer.power."""\n', '# device.mixer.power\nx = 1\n',
])
def test_a_docstring_and_a_comment_keep_their_words(source):
    assert rewritten(source)[0] == source


SCRIPT = '''from openavc import devices, every, log
import math

# How far one press goes.
STEP = 3
_last = None


def _clip(value):
    return math.floor(value)


@log
async def up():
    global _last
    _last = _clip(STEP)


async def down():
    pass


def poll():
    down()


every(5, poll)
'''


def test_a_part_has_the_helpers_tables_and_comments_it_needs():
    part = part_of(SCRIPT, ["up"])
    assert list(functions_in(part)) == ["_clip", "up"]
    assert "# How far one press goes.\nSTEP = 3" in part and "@log\nasync def up" in part and "_last = None" in part
    assert "every(5" not in part


def test_what_runs_on_load_follows_the_function_it_runs():
    assert "every(5, poll)" in part_of(SCRIPT, ["poll"])


def test_the_whole_script_is_left_exactly_as_it_was():
    assert part_of(SCRIPT, ["up", "poll"]) == SCRIPT


def test_a_line_break_only_python_ignores_does_not_shift_the_lines():
    source = 'NOTE = "a\x0cb\u2028c"\n\ndef one():\n    return NOTE\n\ndef two():\n    pass\n'
    assert list(functions_in(part_of(source, ["one"]))) == ["one"]


def test_a_listener_says_what_it_listens_for():
    source = '@on_event("ui.press.go")\n@on_state_change("var.a")\nasync def hear(*a): pass\n\ndef plain(): pass\n'
    assert [(h.name, h.listens) for h in handlers_in(source)] == [
        ("hear", (("on_event", "ui.press.go"), ("on_state_change", "var.a"))),
    ]


def test_a_script_nested_past_what_python_reads_says_so():
    with pytest.raises(ScriptUnreadable):
        part_of(f"def go():\n    return {'(' * 900}1{')' * 900}\n", ["go"])


def test_a_script_that_is_not_python_says_so():
    with pytest.raises(ScriptUnreadable):
        part_of("def (", ["a"])
