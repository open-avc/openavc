"""A control's live name: what counts as one, what a panel is sent beside its
key, whose names a control is offered, and what becomes of one in a collection.

``tests/fixtures/live_name_cases.json`` holds the panel's copy of the rule
(``web/panel/modules/live_name.js``) to the platform's.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from openavc.core.collection_room import Installed
from openavc.core.device_references import find_device_references
from openavc.core.live_name_choices import choices_for, chosen_name, name_choices, row_names
from openavc.core.project_diff import ProjectDiff
from openavc.ui.control_references import find_control_references
from openavc.ui.live_names import beside_key, is_name, plain, resolve_live_names
from tests import gates
from tests import collection_makes as makes
from tests.collection_helpers import control, device, element, page, press, project, send
from tests.collection_makes import go, in_room, piece_of, put_in, questions, rival_room, tell
from tests.collections_running import ok
from tests import collections_running as running

folder, engine, client = running.folder, running.engine, running.client

ROOT = Path(__file__).resolve().parents[1]
PANEL_RULE = ROOT / "openavc" / "web" / "panel" / "modules" / "live_name.js"
CASES = json.loads((ROOT / "tests" / "fixtures" / "live_name_cases.json").read_text(encoding="utf-8"))

#: A switcher whose sources have a name of their own variable, and whose
#: outputs have only the one every child entity may have.
SWITCH = {
    "name": "Acme Switch",
    "commands": {"route": {"params": {
        "output": {"type": "child_id", "child_type": "output"}, "input": {"type": "child_id", "child_type": "input"},
    }}},
    "child_entity_types": {
        "input": {"label": "Source", "label_field": "name", "id_format": {"type": "integer", "pad_width": 3},
                  "instances": {"count_from": "inputs"}, "state_variables": {"name": {"type": "string"}, "signal": {"type": "boolean"}}},
        "output": {"label": "Display", "id_format": {"type": "integer", "pad_width": 3},
                   "instances": {"count_from": "outputs"}, "state_variables": {"input": {"type": "integer"}}},
    },
}
ONE = "device.switch.input.001.name"
INSTALLED = Installed(lambda one: SWITCH if one.driver == "acme_switch" else {})


def _live(key: str) -> dict:
    return {"label": {"source": "state", "key": key}}


def _switch(**typed: str) -> dict:
    """The switch, with a name typed in the project for some of its sources."""
    entities = {"input": {id_.removeprefix("n"): {"label": label} for id_, label in typed.items()}}
    return {**device("switch", "acme_switch", "Switch", inputs=4, outputs=2), "child_entities": entities}


def _room(*controls: dict, **typed: str):
    return project(page("main", *controls), devices=(_switch(**typed),))


def _types(driver_id: str) -> dict:
    return SWITCH["child_entity_types"] if driver_id == "acme_switch" else {}


# --- What counts as a name ---


@pytest.mark.parametrize("case", CASES["is_name"], ids=lambda case: case["name"])
def test_what_counts_as_a_name(case):
    assert is_name(case["value"], case["not_names"]) is case["is_name"]


@pytest.mark.parametrize("case", CASES["plain"], ids=lambda case: repr(case["words"]))
def test_how_words_are_compared(case):
    assert plain(case["words"]) == case["plain"]


def test_the_panel_answers_every_case_the_same():
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    script = """
        const { isName, plain } = await import(process.argv[1]);
        const cases = JSON.parse(process.argv[2]);
        process.stdout.write(JSON.stringify({
            is_name: cases.is_name.map((c) => isName(c.value, c.not_names)), plain: cases.plain.map((c) => plain(c.words)),
        }));
    """
    ran = subprocess.run(
        ["node", "--input-type=module", "-e", script, PANEL_RULE.as_uri(), json.dumps(CASES)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert ran.returncode == 0, ran.stderr
    panel = json.loads(ran.stdout)
    assert panel["is_name"] == [case["is_name"] for case in CASES["is_name"]]
    assert panel["plain"] == [case["plain"] for case in CASES["plain"]]


# --- What a panel is sent ---


def test_a_panel_is_sent_the_words_that_are_no_name():
    devices = {one.id: one for one in _room().devices}
    assert beside_key(ONE, devices, _types) == {"not_names": ["input 1", "source 1"]}


def test_the_name_typed_in_the_project_is_sent_beside_the_key():
    devices = {one.id: one for one in _room(n001=" Laptop ", n002="Source 002").devices}
    assert beside_key(ONE, devices, _types)["typed"] == "Laptop"
    assert "typed" not in beside_key("device.switch.input.002.name", devices, _types)


@pytest.mark.parametrize("key", [
    "device.switch.input.001.signal", "device.switch.power", "device.gone.input.001.name", "device.switch.camera.001.name",
    "var.source", "device.switch.input.001", "", None,
])
def test_nothing_is_sent_beside_a_key_that_is_no_child_entitys_name(key):
    devices = {one.id: one for one in _room(n001="Laptop").devices}
    assert beside_key(key, devices, _types) == {}


def test_each_live_name_on_a_page_or_a_master_or_in_a_row_is_answered():
    held = _room(
        control("go", bindings={"show": _live(ONE)}),
        control("pick", "select", options=[{"label": "1", "value": "1", "label_key": ONE}, {"label": "2", "value": "2"}]),
        control("rows", "list", items=[{"label": "1", "value": "1", "label_key": "var.one"}]),
        n001="Laptop",
    )
    ui = held.ui.model_dump(mode="json")
    ui["master_elements"] = [{"id": "bar", "type": "label", "bindings": {"show": _live(ONE)}}]
    resolve_live_names(ui, held.devices, _types)
    sent = {"typed": "Laptop", "not_names": ["input 1", "source 1"]}
    go_, pick, rows = ui["pages"][0]["elements"]
    assert go_["bindings"]["show"]["label"] == {"source": "state", "key": ONE, **sent}
    assert pick["options"] == [{"label": "1", "value": "1", "label_key": ONE, **sent}, {"label": "2", "value": "2"}]
    assert rows["items"] == [{"label": "1", "value": "1", "label_key": "var.one"}]
    assert ui["master_elements"][0]["bindings"]["show"]["label"]["typed"] == "Laptop"


@pytest.mark.parametrize("ui", [None, {}, {"pages": [None, {"elements": [None, 3, {"options": [None, 3, {"label_key": 4}]}]}]}])
def test_any_json_is_read_without_raising(ui):
    assert resolve_live_names(ui, [], _types) is ui


@pytest.mark.parametrize("held", [
    control("go", bindings={"show": _live(ONE)}), control("pick", "select", options=[{"label": "1", "value": "1", "label_key": ONE}]),
])
def test_a_name_typed_for_something_a_control_shows_goes_to_the_panels(held):
    was = _room(held)
    assert ProjectDiff.compute(was, _room(held, n001="Laptop")).live_names
    assert not ProjectDiff.compute(was, _room(held, n002="Camera")).live_names


def test_a_driver_that_arrives_sends_open_panels_its_words_for_a_live_name(engine, monkeypatch):
    sent = []

    async def broadcast(frame):
        sent.append(frame)

    monkeypatch.setattr(engine, "broadcast_ws", broadcast)
    asyncio.run(engine.follow_driver_change())
    assert sent == []  # the page shows no live name
    go_ = engine.project.ui.pages[0].elements[0]
    go_.bindings = {"show": _live("device.mixer.zone.02.label")}
    asyncio.run(engine.follow_driver_change())
    frame, = sent
    assert frame["type"] == "ui.definition"
    assert frame["ui"]["pages"][0]["elements"][0]["bindings"]["show"]["label"]["not_names"] == ["zone 2"]


# --- Whose names a control is offered ---


def _offered(held: dict, **typed: str) -> list[tuple[str, str]]:
    return [(one.key, one.words) for one in name_choices(in_room(_room(held, **typed), INSTALLED), held)]


ROUTE = send("switch", "route", output=2, input=3)
IN_3 = ("device.switch.input.003.name", "Source 003")
OUT_2 = ("device.switch.output.002.label", "Display 002")


def test_a_button_is_offered_the_source_it_sends_before_the_output():
    assert _offered(control("go", bindings=press(ROUTE))) == [IN_3, OUT_2]
    assert _offered(control("go", bindings=press(ROUTE)), n003="Camera")[0] == (IN_3[0], "Camera (Source 003)")


def test_a_dropdown_is_offered_the_output_it_feeds_and_each_option_its_source():
    sends = {"do": {"change": [send("switch", "route", output=2, input="$value")]}}
    held = control("pick", "select", bindings=sends, options=[{"label": "A", "value": "1"}, {"label": "Off", "value": "off"}, {"label": "B", "value": 3}])
    room = in_room(_room(held, n001="Laptop"), INSTALLED)
    assert [one.key for one in name_choices(room, held)][0] == OUT_2[0]
    assert [one and one.words for one in row_names(room, held)] == ["Laptop (Source 001)", None, "Source 003"]
    assert row_names(room, control("plain", "select", options=[{"label": "A", "value": "1"}])) == [None]
    assert row_names(room, control("go")) == []


def test_an_option_with_an_action_of_its_own_stands_for_what_that_action_picks():
    """As the Builder writes a Dropdown: the output they all feed is no option's own."""
    def rows(sent: dict, *values) -> list:
        held = control("pick", "select", options=[{"label": "-", "value": value} for value in values],
                       bindings={"do": {"change": [{"action": "value_map", "map": sent}]}})
        room = in_room(_room(held, n001="Laptop"), INSTALLED)
        return [one and one.words for one in row_names(room, held)]

    def to(output: int, source: int) -> dict:
        return send("switch", "route", output=output, input=source)

    assert rows({"option_1": to(2, 1), "option_2": to(2, 3)}, "option_1", "option_2", "option_3") == ["Laptop (Source 001)", "Source 003", None]
    assert rows({"a": to(1, 3), "b": to(2, 3)}, "a", "B") == ["Display 001", "Display 002"]
    assert rows({"a": to(1, 3)}, "a") == ["Source 003"]  # the source, before the output it feeds
    assert rows({"a": to(1, 3), "b": {"action": "macro", "macro": "off"}, "c": [to(1, 1)]}, "a", "b", "c") == ["Source 003", None, None]


def test_a_control_that_works_none_yet_is_offered_every_one():
    """The sources, which the switch names, and no output: nobody has named one."""
    plain_button, routes = control("go"), control("go", bindings=press(ROUTE))
    options = {"options": [{"label": "A", "value": "1"}]}
    feeds = {"bindings": {"do": {"change": [send("switch", "route", output=2, input="$value")]}}}
    for held, offers in [
        (plain_button, True), (routes, False),
        (control("pick", "select", **options, **feeds), False),
        (control("pick", "select", **options, bindings=press(ROUTE)), True),  # its rows send nothing
    ]:
        every = choices_for(in_room(_room(held, n002="Laptop"), INSTALLED), held, []).every
        assert [one.words for one in every] == (["Source 001", "Laptop (Source 002)", "Source 003", "Source 004"] if offers else [])


def test_the_live_name_a_control_has_is_not_itself_an_offer():
    held = control("go", bindings={"show": _live(ONE)})
    before = deepcopy(held)
    assert _offered(held) == [] and held == before


def test_whose_name_a_key_is():
    room = in_room(_room(n001="Laptop"), INSTALLED)
    assert chosen_name(room, ONE) == (ONE, "Laptop (Source 001)", "Switch")
    assert chosen_name(room, "var.one") is None and chosen_name(room, "device.switch.input.001.signal") is None


def test_the_editor_asks_for_both(client, engine):
    zone = "device.mixer.zone.02.label"
    held = {**control("fade", "fader"), "bindings": {"do": {"change": [send("mixer", "set_level", zone=2, level="$value")]}}}
    answer = ok(client.post("/api/ui/live-names/choices", json={"element": held, "chosen": [zone, "var.x"]}))
    assert [one["key"] for one in answer["choices"]] == [zone] and answer["rows"] == []
    assert answer["chosen"][zone]["key"] == zone and answer["chosen"]["var.x"] is None
    assert ok(client.post("/api/ui/live-names", json={"keys": [zone, "var.x"]}))["names"] == {
        zone: {"not_names": ["zone 2"]}, "var.x": {},
    }


# --- What still names a device, a control or a page's key ---


def test_a_rows_live_name_is_a_use_of_the_device_and_of_a_control():
    held = _room(control("pick", "select", options=[{"label": "1", "value": "1", "label_key": ONE}]))
    found, = find_device_references(held, "switch")
    assert found.where["slots"] == ["options"]
    held = _room(control("rows", "list", items=[{"label": "1", "value": "1", "label_key": "ui.gone.label"}]))
    assert find_control_references(held, "gone") == [{"kind": "binding", "page_id": "main", "element_id": "rows"}]


# --- In a collection ---


@pytest.fixture
def named_makes(monkeypatch):
    """Two makes whose child entities are named in variables of different names."""
    for make, type_, variable in ((makes.ACME, "area", "title"), (makes.RIVAL, "zone", "name")):
        definition = make["child_entity_types"][type_]
        monkeypatch.setitem(definition, "label_field", variable)
        monkeypatch.setitem(definition, "state_variables", {**definition["state_variables"], variable: {"type": "string"}})


AREA = "device.lights.area.02.title"


def _named(**more) -> dict:
    return go(tell("set_area_level", area=2, level=50), **_live(AREA), **more)


def _key(room, id_: str = "go") -> str:
    return element(room, id_).bindings["show"]["label"]["key"]


def test_on_the_same_make_it_follows_the_device_and_the_child_entity(named_makes):
    room = project(devices=(device("den", "acme_dimmer", "Den", count=4),))
    put_in(piece_of(_named()), room, {makes.LIGHTS: "den", "child:lights:area:02": "04"})
    assert _key(room) == "device.den.area.04.title" and element(room, "go").label == "Go"


def test_on_another_make_it_becomes_that_makes_own_name_with_no_question(named_makes):
    piece = piece_of(_named())
    assert all("title" not in key for key in questions(piece))
    room = rival_room()
    put_in(piece, room)
    assert _key(room) == "device.hall.zone.01.name"


def test_a_make_that_names_them_in_no_variable_of_its_own_has_the_one_every_child_entity_has(named_makes, monkeypatch):
    monkeypatch.delitem(makes.RIVAL["child_entity_types"]["zone"], "label_field")
    room = rival_room()
    put_in(piece_of(_named()), room)
    assert _key(room) == "device.hall.zone.01.label"


def test_a_rows_name_goes_where_its_value_does(named_makes):
    held = control(
        "pick", "select", bindings={"do": {"change": [tell("set_area_level", area="$value", level=50)]}},
        options=[{"label": "Bar", "value": "2", "label_key": AREA}],
    )
    room = rival_room()
    put_in(piece_of(held), room, {"child:lights:area:02": "zone:03"})
    row, = element(room, "pick").options
    assert (row["label_key"], str(row["value"]).zfill(2)) == ("device.hall.zone.03.name", "03")


def test_with_no_device_it_waits_and_keeps_its_label(named_makes):
    room = project()
    put_in(piece_of(_named()), room, {makes.LIGHTS: ""})
    assert "not_connected" in _key(room) and element(room, "go").label == "Go"
