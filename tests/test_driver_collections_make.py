"""Making a driver's collections from a terminal: a project to start from, what
is saved of it, what is said about it, and what is refused with nothing written."""

from __future__ import annotations

import base64
import json
import shlex
from pathlib import Path

import pytest

import openavc
from openavc.core.collection.file import open_file
from openavc.core.collection.driver_make import main
from openavc.drivers.check import check_driver_file
from openavc.drivers.registry import unregister_driver
from tests.collection_helpers import control, page, press, send, shows, theme

ID = "acme_amp"
YAML = """id: acme_amp
name: Acme Amp
manufacturer: Acme
category: audio
version: 1.0.0
transport: tcp
state_variables:
  power: {type: enum, values: ["on", "off"], label: Power}
commands:
  power_on: {label: Power On, send: "ON"}
  power_off: {label: Power Off, send: "OFF"}
  set_level:
    label: Set Level
    send: "LEVEL {output} {level}"
    params:
      output: {type: child_id, child_type: output, required: true}
      level: {type: number, min: -60, max: 0, required: true}
child_entity_types:
  output:
    label: Output
    id_format: {type: integer, min: 1, max: 4, pad_width: 2}
    instances: {count: 4}
    state_variables:
      level: {type: number, min: -60, max: 0, unit: dB, label: Level}
"""
PYTHON = '''"""Acme Amp."""
from openavc.drivers.base import BaseDriver

POWER = {"power": {"type": "string", "label": "Power"}}


class AcmeAmp(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_amp", "name": "Acme Amp", "manufacturer": "Acme", "category": "audio", "version": "1.0.0",
        "transport": "tcp", "state_variables": POWER,
        "commands": {name: {"label": name.replace("_", " ").title()} for name in ("power_on", "power_off")},
    }

    async def send_command(self, command, params=None):
        return None
'''
PNG = base64.b64decode(b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
SCRIPT = 'from openavc import devices\n\n\nasync def wake():\n    await devices.send("acme_amp", "power_on")\n'
LIT = {"key": "device.acme_amp.power", "condition": {"equals": "on"}, "style_active": {}, "style_inactive": {}}
ON = control("on", bindings=press(send(ID, "power_on"), look=LIT))
OFF = control("off", bindings=press(send(ID, "power_off")))
LEVEL = control("level", "fader", min=-60, max=0, unit="dB", bindings={
    "do": {"change": [send(ID, "set_level", output=1, level="$value")]}, "show": {"value": {"key": "device.acme_amp.output.01.level"}}})


class Bench:
    """A driver file and a project beside it, and the command run on the two."""

    def __init__(self, folder: Path, capsys) -> None:
        self.folder, self.capsys = folder, capsys
        self.driver, self.project = folder / f"{ID}.avcdriver", folder / "work" / "room.avc"
        self.driver.write_text(YAML, encoding="utf-8")

    @property
    def file(self) -> Path:
        return self.folder / f"{ID}_collections.json"

    @property
    def collections(self) -> list:
        return open_file(self.file.read_bytes()).collections

    def run(self, *words: str, code: int = 0) -> str:
        assert main([str(word) for word in words]) == code
        said = self.capsys.readouterr()
        return said.err if code else said.out

    def start(self) -> str:
        return self.run("start", self.driver, self.project)

    def write(self, *pages: dict, **parts) -> None:
        """The started project with these pages, and more ``parts`` of one."""
        held = json.loads(self.project.read_text(encoding="utf-8"))
        held["ui"]["pages"] = list(pages) or held["ui"]["pages"]
        self.project.write_text(json.dumps(held | parts), encoding="utf-8")

    def save(self, *wanted: str, code: int = 0) -> str:
        return self.run("save", self.driver, self.project, *wanted, code=code)


POWER = ("--controls", "power", "Power", "On and off.")
MIX = ("--page", "mix", "Mix Example", "A fader.")


@pytest.fixture
def bench(tmp_path, capsys):
    held = Bench(tmp_path, capsys)
    held.start()
    held.write(page("power", ON, OFF), page("mix", LEVEL))
    yield held
    unregister_driver(ID)


def test_a_project_to_start_from_has_a_device_on_the_driver_and_a_page_for_both_ways_round(tmp_path, capsys):
    bench = Bench(tmp_path, capsys)
    assert "one device on Acme Amp, acme_amp" in bench.start()
    held = json.loads(bench.project.read_text(encoding="utf-8"))
    assert [(one["id"], one["driver"]) for one in held["devices"]] == [(ID, ID)]
    assert [[one["orientation"] for one in held["layouts"]] for held in held["ui"]["pages"]] == [["landscape", "portrait"]]
    unregister_driver(ID)


def test_controls_and_a_whole_page_are_put_in_the_driver(bench):
    assert "2 saved, 2 in the driver" in bench.save(*MIX, *POWER)
    mix, power = bench.collections
    assert (mix.name, mix.controls, [(one.id, one.name) for one in mix.pages]) == ("Mix Example", None, [("mix", "Mix Example")])
    assert (power.name, power.description, power.pages) == ("Power", "On and off.", [])
    assert [one.id for one in power.controls.elements] == ["on", "off"]
    assert mix.devices[ID].children["output"].used == {"01": ""}
    assert mix.devices[ID].children["output"].examples and not mix.devices[ID].children["output"].fixed
    assert check_driver_file(bench.driver).errors == []
    assert sorted(one.name for one in bench.folder.iterdir()) == ["acme_amp.avcdriver", "acme_amp_collections.json", "work"]


def test_a_whole_page_is_to_say_that_it_is_an_example(bench):
    assert 'Call it "Mix Example"' in bench.save("--page", "mix", "Mix", "A fader.")
    assert "look at" not in bench.save(*MIX, "--controls", "power", "Power", "On and off.")


def test_controls_are_for_whichever_output_somebody_picks(bench):
    bench.save("--controls", "mix", "Mix", "A fader.")
    held = bench.collections[0].devices[ID].children["output"]
    assert (held.fixed, held.examples) == ("", False)


def test_a_page_with_a_theme_of_its_own_brings_it_and_it_is_beside_the_project_it_is_opened_in(bench):
    look, themes = theme(page_defaults={"background_image": "assets://go.png"}), bench.project.parent / "themes"
    for path, data in ((themes / "acme-look.json", json.dumps(look).encode()), (bench.project.parent / "assets" / "go.png", PNG)):
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    bench.write(page("mix", LEVEL, theme_id="acme-look"))
    bench.save(*MIX)
    (mix,) = bench.collections
    assert mix.themes == {"acme-look": look} and mix.images.keys() == {"go.png"}
    for path in (bench.project, themes / "acme-look.json"):
        path.unlink()
    bench.start()
    assert json.loads((themes / "acme-look.json").read_text(encoding="utf-8")) == look


def test_what_a_control_uses_comes_too_and_a_macro_or_a_script_can_be_one(bench):
    (bench.folder / "work/scripts").mkdir()
    (bench.folder / "work/scripts/amp.py").write_text(SCRIPT, encoding="utf-8")
    (bench.folder / "work/assets").mkdir()
    (bench.folder / "work/assets/go.png").write_bytes(PNG)
    call = {"action": "script.call", "script": "amp", "function": "wake"}
    go = control("go", icon="assets://go.png", bindings=press({"action": "macro", "macro": "wake"}, call))
    macro = {"id": "wake", "name": "Wake", "steps": [send(ID, "power_on")]}
    bench.write(page("power", go), macros=[macro], scripts=[{"id": "amp", "file": "amp.py"}])
    bench.save(*POWER, "--macro", "wake", "Wake it", "One step.", "--script", "amp", "Amp script", "One function.")
    script, power, wake = bench.collections
    assert (list(power.scripts), [one.id for one in power.macros], list(power.images)) == (["amp"], ["wake"], ["go.png"])
    assert ([one.id for one in wake.macros], wake.scripts, wake.controls) == (["wake"], {}, None)
    assert (list(script.scripts), script.macros) == (["amp"], [])


def test_one_of_the_same_name_is_replaced_and_keeps_its_id_and_the_others_stay(bench):
    bench.save(*MIX, *POWER)
    before = {one.name: one.id for one in bench.collections}
    bench.write(page("power", ON))
    assert "1 saved, 2 in the driver" in bench.save(*POWER)
    assert {one.name: one.id for one in bench.collections} == before
    assert [one.id for one in bench.collections[1].controls.elements] == ["on"]


def test_those_the_driver_has_are_started_with_and_go_back_as_they_were(bench):
    (bench.folder / "work/assets").mkdir()
    (bench.folder / "work/assets/go.png").write_bytes(PNG)
    bench.write(
        page("power", {**ON, "icon": "assets://go.png"}), page("mix", LEVEL),
        macros=[{"id": "wake", "name": "Wake", "steps": [send(ID, "power_on")]}],
    )
    bench.save(*POWER, *MIX, "--macro", "wake", "Wake it's amp", "One step.")
    before = bench.collections
    bench.project = bench.folder / "again" / "room.avc"
    command = shlex.split(bench.start().splitlines()[-1])
    assert command[:3] == ["python", "-m", "openavc.core.collection.driver_make"]
    assert (bench.folder / "again/assets/go.png").read_bytes() == PNG
    bench.run(*command[3:])
    after = bench.collections
    assert [(one.id, one.name, one.description) for one in after] == [(one.id, one.name, one.description) for one in before]
    drawn = [[[(e.type, e.label, e.bindings) for e in p.elements] for p in one.all_pages()] for one in (*before, *after)]
    assert drawn[:3] == drawn[3:]


def test_a_python_driver_is_read_as_it_runs_what_it_works_out_included(tmp_path, capsys):
    bench = Bench(tmp_path, capsys)
    bench.driver.unlink()
    bench.driver = tmp_path / f"{ID}.py"
    bench.driver.write_text(PYTHON, encoding="utf-8")
    bench.start()
    bench.write(page("power", ON, control("bad", bindings=press(send(ID, "power_onn")))))
    assert "Power: Bad: Acme Amp has no Power Onn." in bench.save(*POWER, code=1)
    bench.write(page("power", ON, OFF))
    bench.save(*POWER)
    assert bench.collections[0].devices[ID].command_info["power_on"].label == "Power On"
    unregister_driver(ID)


def test_the_one_the_driver_guide_shows_is_made_as_it_says(tmp_path, capsys):
    guide = (Path(openavc.__file__).parents[1] / "docs/creating-drivers.md").read_text(encoding="utf-8")

    def block(heading: str, kind: str) -> str:
        return guide.partition(f"{heading}\n")[2].partition(f"```{kind}\n")[2].partition("```")[0]

    driver, project = tmp_path / "acme_sw4.avcdriver", tmp_path / "work/room.avc"
    driver.write_text(block("### Full Example: Text-Protocol Switcher", "yaml"), encoding="utf-8")
    bench = Bench(tmp_path, capsys)
    bench.driver, bench.project = driver, project
    bench.start()
    bench.write(json.loads(block("#### Ready-made controls from a terminal", "json")))
    save = guide.partition("driver_make save ")[2].partition("```")[0].replace("\\\n", " ")
    assert "note" not in bench.save(*shlex.split(save)[2:])
    made, = open_file((tmp_path / "acme_sw4_collections.json").read_bytes()).collections
    assert (made.name, len(made.controls.elements), sorted(made.devices["acme_sw4"].readings)) == ("Sources and volume", 3, ["input", "mute", "volume"])
    unregister_driver("acme_sw4")


# --- What is said, and stops nothing ---


@pytest.mark.parametrize(("change", "said"), [
    (lambda e, p: e["bindings"]["show"]["look"].update(key="device.acme_amp.powr"), "Acme Amp declares no status powr"),
    (lambda e, p: e["bindings"]["show"]["look"].update(key="device.acme_amp.output.01.lvl"), "declares no status output.*.lvl"),
    (lambda e, p: e.update(type="knob"), "on has type 'knob'"),
    (lambda e, p: e["bindings"]["do"]["press"].append({"action": "macro", "macro": "gone"}), "left out: On: It uses the macro gone"),
    (lambda e, p: e["bindings"]["show"]["look"].update(style_active={"bg_color": "accent"}), 'on has the color "accent", which draws nothing. For the theme\'s own, write var(--panel-accent).'),
    (lambda e, p: p["layouts"][0]["placements"]["on"].update(w=1, h=1), "touch minimum"),
    (lambda e, p: p["layouts"][1]["placements"]["on"].update(y=22), "overlap"),
], ids=["status", "child status", "type", "macro", "color", "too small", "over another"])
def test_what_would_not_work_or_draw_is_said(bench, change, said):
    held = page("power", json.loads(json.dumps(ON)), OFF)
    change(held["elements"][0], held)
    bench.write(held)
    assert said in bench.save(*POWER)
    assert bench.file.is_file()


def test_the_page_it_opens_over_itself_is_looked_at_too_and_no_other(bench):
    opens = control("more", bindings=press({"action": "ui.navigate", "page": "extra"}))
    small = page("extra", control("tiny"), page_type="overlay")
    small["layouts"][0]["placements"]["tiny"].update(w=1, h=1)
    bench.write(page("power", ON, OFF), page("mix", LEVEL, opens), small)
    assert "tiny" in bench.save(*MIX)
    assert "tiny" not in bench.save(*POWER)


def test_a_fader_outside_what_the_driver_takes_is_refused_and_a_right_one_has_nothing_said(bench):
    def mix(**fields) -> dict:
        held = page("mix", {**LEVEL, **fields})
        for layout in held["layouts"]:
            layout["placements"]["level"].update(h=60)
        return held

    bench.write(page("power", ON, OFF), mix())
    assert "note" not in bench.save(*MIX, *POWER)
    bench.write(mix(min=0, max=100))
    assert "Mix Example: Level: Set Level takes -60 to 0, and this control sends 0 to 100." in bench.save(*MIX, code=1)
    assert bench.collections[0].pages[0].elements[0].min == -60


# --- What is refused ---


@pytest.mark.parametrize(("wanted", "said"), [
    (("--controls", "nope", "Other", "x"), "Other: the project has no page nope. It has: power, mix."),
    (("--macro", "nope", "Other", "x"), "Other: the project has no macro nope. It has: none."),
    ((), "Name what to save"),
])
def test_what_is_not_there_is_named(bench, wanted, said):
    assert said in bench.save(*wanted, code=1)
    assert not bench.file.exists()


def test_with_one_that_is_not_for_the_driver_none_is_put_in(bench):
    bench.write(page("power", ON), page("mix", LEVEL, control("up", bindings=press(send("screen", "up")))))
    said = bench.save(*POWER, *MIX, code=1)
    assert "error: Mix Example: Up: It uses screen." in said and "Power" not in said
    assert not bench.file.exists()


@pytest.mark.parametrize(("text", "said"), [
    ("{ no", "line 1"), ("[]", "does not hold a project"), ('{"ui": 3}', "room.avc"),
])
def test_a_project_that_cannot_be_read_is_said_in_a_line(bench, text, said):
    bench.project.write_text(text, encoding="utf-8")
    assert said in bench.save(*POWER, code=1)


def test_a_driver_that_does_not_load_and_a_file_that_is_not_there(bench):
    assert "there is no such file" in bench.run("save", bench.folder / "gone.py", bench.project, *POWER, code=1)
    assert "there is no such file" in bench.run("save", bench.driver, bench.folder / "gone.avc", *POWER, code=1)
    bench.driver.write_text("id: acme_amp\n", encoding="utf-8")
    assert "acme_amp.avcdriver: Missing required field: name" in bench.save(*POWER, code=1)


def test_a_collections_file_that_cannot_be_used_is_said_and_kept(bench):
    bench.file.write_text("{ no", encoding="utf-8")
    assert "acme_amp_collections.json: " in bench.save(*POWER, code=1)
    assert "acme_amp_collections.json: " in bench.run("start", bench.driver, bench.folder / "again.avc", code=1)
    assert bench.file.read_text(encoding="utf-8") == "{ no"


def test_a_project_that_is_there_is_not_written_over(bench):
    before = bench.project.read_bytes()
    assert "is there already" in bench.run("start", bench.driver, bench.project, code=1)
    assert bench.project.read_bytes() == before


def test_bindings_that_only_show(bench):
    bench.write(page("power", control("state", "label", bindings=shows("device.acme_amp.power"))))
    bench.save(*POWER)
    assert bench.collections[0].devices[ID].readings == ["power"]
