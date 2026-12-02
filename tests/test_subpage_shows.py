"""Which Sub-page Containers show which sub-pages, and how a sub-page comes to
be drawn around a container.

The server (``openavc/ui/subpage_shows.py``) and the Builder
(``subpageShows.ts``) each read a project for this, and two readers ask them:
the page review, for how large a sub-page is drawn, and the checks that name a
container told to show a sub-page it is drawn inside. One corpus holds both to
the same answers: ``tests/fixtures/subpage_shows_cases.json``, which
``subpageShows.test.ts`` runs too. The answers that matter are also written out
here by hand, so the corpus is not its own witness.

Every page, container and macro here is invented. This tests a platform capability.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.project_loader import ProjectConfig
from openavc.ui.subpage_shows import SubpageShows

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "subpage_shows_cases.json").read_text(encoding="utf-8")
)
BY_NAME = {case["name"]: case for case in CASES}


def _shows(case: dict) -> SubpageShows:
    return SubpageShows(case["ui"], case["macros"])


def _chain(found: list | None) -> list | None:
    return None if found is None else [list(link) for link in found]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_corpus_is_answered_as_written(case) -> None:
    shows = _shows(case)
    assert sorted(shows.containers) == case["containers"]
    assert {page: shows.shown_in(page) for page in case["shown_in"]} == case["shown_in"]
    assert {
        box: (shows.page_of(box) or {}).get("id") for box in case["page_of"]
    } == case["page_of"]
    for asked in case["around"]:
        found = _chain(shows.chain_around(asked["container"], asked["page"]))
        assert found == asked["chain"], asked


def test_the_corpus_asks_every_kind_of_question() -> None:
    """A chain of each length, a container that is drawn inside nothing, and a
    sub-page two containers show."""
    chains = [asked["chain"] for case in CASES for asked in case["around"]]
    assert None in chains
    assert {len(chain) for chain in chains if chain is not None} >= {0, 1, 2}
    assert any(len(boxes) > 1 for case in CASES for boxes in case["shown_in"].values())


def test_a_switch_is_read_wherever_one_is_written() -> None:
    """A container's default, a press, the off action a press carries, a
    select's option, a matrix row's own route and a macro step in a branch."""
    shows = _shows(BY_NAME["every place a switch is written"])
    assert shows.shown_in("sub_a") == ["box_a"]          # a default
    assert shows.shown_in("sub_b") == ["box_b"]          # a press
    assert shows.shown_in("sub_c") == ["box_a", "box_b"]  # an option, an off action
    assert shows.shown_in("sub_d") == ["box_a", "box_b"]  # a matrix row, a macro's else branch
    assert shows.shown_in("sub_e") == ["m_box"]          # a master element's default


def test_a_name_that_is_no_container_or_no_sub_page_shows_nothing() -> None:
    shows = _shows(BY_NAME["every place a switch is written"])
    assert sorted(shows.containers) == ["box_a", "box_b", "m_box"]
    assert shows.shown_in("main") == []
    assert shows.shown_in("ghost") == []
    assert shows.shown_in(None) == []
    assert shows.page_of("by_press") is None
    assert shows.page_of(["box_a"]) is None


def test_of_two_containers_under_one_id_the_page_s_is_the_one_read() -> None:
    """The master element under ``box_a`` opens on ``sub_unshown``, and the
    container a press reaches is the page's, so nothing shows that sub-page."""
    shows = _shows(BY_NAME["every place a switch is written"])
    assert shows.page_of("box_a")["id"] == "main"
    assert shows.shown_in("sub_unshown") == []


def test_a_chain_is_read_from_the_sub_page_inward() -> None:
    shows = _shows(BY_NAME["a sub-page drawn around a container"])
    # On a regular page: nothing is drawn around it.
    assert shows.chain_around("top", "a") is None
    # On the sub-page it is asked about.
    assert shows.chain_around("self_box", "a") == []
    # One container between: 'a' shows 'b' in to_b, and back_a is on 'b'.
    assert shows.chain_around("back_a", "a") == [("to_b", "b")]
    # Two between: 'a' shows 'b' in to_b, 'b' shows 'c' in to_c, and deep is on 'c'.
    assert shows.chain_around("deep", "a") == [("to_b", "b"), ("to_c", "c")]
    # A sub-page that shows the container's own only through a switch.
    assert shows.chain_around("to_b", "b") == [("back_a", "a")]
    # A page that is no sub-page is around nothing.
    assert shows.chain_around("self_box", "main") is None


def test_a_loaded_project_is_read_as_its_json_is() -> None:
    for case in CASES:
        project = ProjectConfig.model_validate({
            "project": {"id": "acme_room", "name": "Acme Room", "description": ""},
            "ui": {"settings": {}, **case["ui"]},
            "macros": case["macros"],
        })
        loaded = SubpageShows(project.ui, project.macros)
        assert sorted(loaded.containers) == case["containers"]
        assert {page: loaded.shown_in(page) for page in case["shown_in"]} == case["shown_in"]
        for asked in case["around"]:
            found = _chain(loaded.chain_around(asked["container"], asked["page"]))
            assert found == asked["chain"], asked


@pytest.mark.parametrize("ui", [
    None, 7, "ui", [], {},
    {"pages": "x", "master_elements": 3},
    {"pages": [None, 4, "p", [], {"elements": "x"}, {"id": 5, "elements": [None, 1, "e", []]}]},
    {"pages": [{"id": "a", "page_type": "subpage", "elements": [
        {"id": "box", "type": "subpage_container", "default_page": ["a"]},
        {"id": ["box"], "type": "subpage_container", "default_page": "a"},
        {"id": "odd_do", "type": "button", "bindings": {"do": [1, 2]}},
        {"id": "odd_press", "type": "button", "bindings": {"do": {"press": "go", "hold": [3, None]}}},
        {"id": "odd_matrix", "type": "matrix", "matrix_config": {"destinations": {"from": {"count": "x"}}}},
        {"id": "odd_rows", "type": "matrix", "matrix_config": {"destinations": [1, "a", None, {"route": 5}]}},
        {"id": "odd_names", "type": "button", "bindings": {"do": {"press": [
            {"action": "ui.subpage", "container": {"id": "box"}, "page": 3},
        ]}}},
    ]}], "master_elements": [None, "m", {"id": "box", "type": "subpage_container"}]},
])
def test_any_json_is_answered_without_raising(ui) -> None:
    macros = [{"id": "m", "steps": [{"action": "ui.subpage", "container": "box", "page": "a"}, 5,
                                    {"then_steps": "x", "else_steps": [None]}]}, 9, None]
    for asked in (macros, None, "macros", [[]]):
        shows = SubpageShows(ui, asked)
        assert isinstance(shows.shown_in("a"), list)
        assert shows.chain_around("box", "a") in (None, [])
        assert shows.chain_around(None, None) is None
