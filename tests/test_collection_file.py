"""The collections file: brought up to date, refused when newer, judged one by one."""

import json
import time

import pytest

from openavc.core.collection_check import problem_in
from openavc.core.collection_file import Children, Collection, CollectionUnusable, open_file, open_one, write_file
from openavc.core.project_migration import CURRENT_VERSION
from tests.collection_helpers import control, page, project, saved


def _file(**changes) -> dict:
    piece = saved(project(page("main", control("go", text="Go"))), "go").collection
    return json.loads(write_file([piece])) | changes


def _raw(data: dict) -> bytes:
    return json.dumps(data).encode()


def test_one_from_an_older_format_opens_as_the_project_would():
    data = _file(project_format_version="0.9.0")
    data["collections"][0]["controls"]["elements"].append({
        "id": "routes", "type": "matrix", "matrix_config": {
            "input_count": 2, "output_count": 2, "route_key_pattern": "device.frame.output.*.input",
        },
    })
    matrix = open_one(_raw(data)).controls.elements[1].model_dump(exclude_none=True)["matrix_config"]
    assert "input_count" not in matrix


def test_one_from_a_newer_format_names_the_release_it_needs():
    with pytest.raises(CollectionUnusable, match="OpenAVC 9.1.0"):
        open_file(_raw(_file(project_format_version="9.0.0", saved_with="9.1.0")))


def test_one_that_cannot_be_used_does_not_take_the_others_with_it():
    data = _file()
    data["collections"].append({"id": "f" * 32, "name": "Broken", "scripts": {"a": {"source": "def ("}}})
    data["collections"].append({"id": "nope", "name": "Odd"})
    data["collections"].append("text")
    opened = open_file(_raw(data))
    assert [c.name for c in opened.collections] == ["Piece"]
    assert [name for name, _why in opened.unusable] == ["Broken", "Odd", "A collection with no name"]


@pytest.mark.parametrize("raw", [
    b"", b"[]", b"{", b'{"a":1,"a":2}', b'{"collections": NaN}', b"[" * 5000 + b"]" * 5000, b'{"collections": {}}',
])
def test_anything_else_is_refused_in_a_sentence(raw):
    with pytest.raises(CollectionUnusable, match="collections file"):
        open_file(raw)


def test_a_collection_needs_something_in_it_and_no_name_twice():
    assert problem_in(Collection(name="Empty")) == "There is nothing in it."
    piece = saved(project(page("main", control("go"))), "go").collection
    piece.scripts = {"a": {"source": ""}, "A": {"source": ""}}
    assert "two things named" in problem_in(piece)


def test_a_step_this_release_does_not_have_is_refused():
    data = _file()
    data["collections"][0]["macros"] = [{"id": "m", "name": "M", "steps": [{"action": "room.levitate"}]}]
    assert "room.levitate" in open_file(_raw(data)).unusable[0][1]


def test_a_picture_that_is_not_one_is_refused():
    data = _file()
    data["collections"][0]["images"] = {"../x.png": "AAAA"}
    assert open_file(_raw(data)).unusable
    data["collections"][0]["images"] = {"x.svg": "PHNjcmlwdD4="}
    assert open_file(_raw(data)).unusable


def test_the_file_says_what_format_its_content_is_in():
    assert _file()["project_format_version"] == CURRENT_VERSION


@pytest.mark.parametrize("kind, held", [
    ("macros", [{"id": f"m{n}", "name": "M", "steps": []} for n in range(600)]),
    ("variables", [{"id": f"v{n}", "type": "string"} for n in range(600)]),
    ("images", {f"i{n}.png": "AAAA" for n in range(600)}),
    ("triggers", [{"id": "m", "name": "M", "steps": [], "triggers": [{"id": f"t{n}", "type": "startup"} for n in range(600)]}]),
])
def test_more_of_one_kind_than_a_system_can_take_is_refused(kind, held):
    data = _file()
    data["collections"][0]["macros" if kind == "triggers" else kind] = held
    assert open_file(_raw(data)).unusable[0][1] == f"It holds more than 512 {kind}."


@pytest.mark.parametrize("axis", [{"from": {"count": 1_500_000}}, {"from": {"count": "1500000"}}, list(range(20_000))])
def test_a_matrix_no_panel_can_draw_is_refused_without_working_it_out(axis):
    data = _file()
    data["collections"][0]["controls"]["elements"].append(
        {"id": "routes", "type": "matrix", "matrix_config": {"sources": [1], "destinations": axis}})
    started = time.perf_counter()
    assert "matrices" in open_file(_raw(data)).unusable[0][1]
    assert time.perf_counter() - started < 1


def test_a_script_whose_name_no_file_can_have_is_refused():
    data = _file()
    data["collections"][0]["scripts"] = {"my room": {"source": "x = 1\n"}}
    assert "my room" in open_file(_raw(data)).unusable[0][1]


@pytest.mark.parametrize("change", [
    lambda held: held["elements"].append({"id": "c", "type": "custom", "custom_file": "x.html"}),
    lambda held: held["elements"].append({"id": "p", "type": "plugin", "plugin_id": "sip"}),
    lambda held: held["elements"][0].update(grant={"macros": True}),
    lambda held: held.update(render_mode="custom", custom_file="x.html"),
])
def test_a_file_made_by_hand_cannot_bring_code_from_outside_it(change):
    data = _file()
    change(data["collections"][0]["controls"])
    assert "a collection cannot" in open_file(_raw(data)).unusable[0][1]


@pytest.mark.parametrize("given, kept", [
    ({"type": "integer", "pad_width": 200_000_000, "min": 0}, {"type": "integer", "min": 0}),
    ({"type": ["integer"], "min": {}, "max": "9", "pad_width": True, "more": 1}, {}),
    ({"type": "string", "min": 1, "max": 32, "pad_width": 3}, {"type": "string", "min": 1, "max": 32, "pad_width": 3}),
])
def test_how_a_zones_id_is_spelled_is_only_what_can_be_read_as_that(given, kept):
    """A file must not have every id written out a million digits long."""
    assert Children(id_format=given).id_format == kept
