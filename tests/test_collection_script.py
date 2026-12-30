"""The part of a script a collection takes, and the names changed in it."""

import pytest

from openavc.core.collection_refs import CHILD, References, Shape
from openavc.core.collection_script import ScriptNames
from openavc.core.collection_script_part import ScriptUnreadable, functions_in, handlers_in, part_of
from tests.collection_helpers import MIXER

SHAPES = {"mixer": Shape.of(MIXER["commands"], MIXER["child_entity_types"])}


def rewritten(source: str) -> tuple[str, ScriptNames]:
    """The script with every name in it given an ``x``, and zone 2 made 7."""
    def visit(ref, where):
        if ref.kind == CHILD:
            return "07" if ref.name == "02" else ref.name
        return f"{ref.name}x"

    names = ScriptNames(source, References(visit, lambda id_: SHAPES.get(id_, Shape())), lambda n: n in ("mixer", "lamp"), "room.py")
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


def test_a_zone_the_script_works_out_stays_the_one_it_was_written_for():
    names = rewritten('async def go(n):\n    await devices.send("mixer", "set_level", {"zone": n + 1})\n')[1]
    assert names.pinned == {("mixer", "zone")}


@pytest.mark.parametrize("line", [
    'macros.execute(name)', 'state.get(f"var.{name}")', 'import openavc', 'from openavc import devices as d',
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
