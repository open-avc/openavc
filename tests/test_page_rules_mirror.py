"""The panel's page rules, held to the project schema's.

What a page is, how a way onto it opens it, which page stands in for one that
is missing, whether a master element draws on a page, the navigation words and
the box an overlay draws in are the page rules
(``openavc/ui/page_rules.py``), rendered into the panel's generated module as
``PAGE_RULES``. The panel asks them through ``web/panel/modules/pages.js``,
whose functions also decide what to do with what the table says: a type it
reads, a list it falls back through, a box side it reads as a number, the types
it draws (its renderer table, ``web/panel/modules/dispatch.js``, which
``RENDERED_TYPES`` is held to). Node runs
those functions over one corpus and the answers are compared with the Python
functions over the same corpus, so a change to either lands in both.

Left out of the corpus, because the two sides answer differently today:
- a box side written as text that starts with a number and goes on
  (``"40px"``), or as a list holding one: the panel reads that number, the
  rules the default (the project schema takes neither);
- a master's ``hidden`` written as an empty list or mapping: the panel reads it
  as hidden, the rules as shown (the project schema takes a true or false).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from openavc.ui import page_rules
from openavc.ui.page_review import RENDERED_TYPES
from openavc.ui.page_rules import (
    any_master_draws,
    destination_ids,
    fallback_page,
    is_navigation_word,
    is_subpage,
    master_draws_on,
    names_no_page,
    opens_over,
    overlay_box,
    page_type_of,
    reaches,
    stand_in,
    subpage_container_ids,
    subpage_ids,
)
from tests import gates

PANEL_MODULES = Path(__file__).resolve().parents[1] / "openavc" / "web" / "panel" / "modules"

#: Stands for a key nobody wrote: it is left out.
ABSENT = "<absent>"

#: A page's type as a project, a Builder draft or a hand-edited file holds it.
WRITTEN_TYPES = [
    ABSENT, None, "", "page", "overlay", "sidebar", "subpage", "modal", "popup", "Overlay", " sidebar", "Subpage",
    5, True,
]

#: The types a page in a list the panel falls back through is written as: the
#: four words, the blanks, and words this release does not know.
KNOWN_TYPES = {
    "main": ABSENT, "home": "page", "blank": "", "none": None, "dialog": "overlay", "drawer": "sidebar",
    "inset": "subpage", "tab": "subpage", "confirm": "modal", "popup": "popup", "shouted": "Overlay",
}

#: Page lists, by the ids of KNOWN_TYPES, in order.
PAGE_LISTS = [
    [], ["main"], ["dialog"], ["dialog", "drawer"], ["dialog", "main", "home"], ["drawer", "dialog", "home"],
    ["blank", "dialog"], ["dialog", "none"], ["home", "main"], ["drawer", "dialog", "blank", "main"],
    ["dialog", "confirm", "home"], ["drawer", "popup"], ["shouted", "dialog"], ["confirm", "dialog"],
    ["inset"], ["inset", "tab"], ["inset", "main"], ["inset", "dialog"], ["tab", "drawer", "home"],
    ["main", "inset"], ["dialog", "inset", "tab"],
]

#: The page asked for, for each list: one of its pages, one it does not hold, none.
WANTED = ["main", "home", "dialog", "drawer", "inset", "lobby", None]

#: What an overlay page's own box settings can say.
OVERLAY_SETTINGS = [
    ABSENT, None, {}, {"width": 50}, {"height": 20}, {"width": 50, "height": 60},
    {"width": "40", "height": " 12.5 "}, {"width": None, "height": None}, {"width": 0, "height": 0},
    {"width": 200, "height": -5}, {"width": "NaN", "height": "Infinity"}, {"width": "1e999"},
    {"width": True, "height": False}, {"width": "", "height": "abc"}, "wide", 7,
]

#: The types a box is asked of: the two that open over, and three that do not.
BOX_TYPES = ["overlay", "sidebar", "page", "subpage", "modal"]

#: What a master element's type, pages and hidden can say. Types the panel
#: draws, one it does not, names every object has, and values that are no name.
MASTER_TYPES = [ABSENT, None, "", "button", "custom", "hologram", "constructor", "__proto__", 5, ["button"]]
MASTER_PAGES = [ABSENT, None, "*", "", "home", ["home"], ["other"], [], ["other", "home"], ["*"], 5]
MASTER_HIDDEN = [ABSENT, None, False, True, 0, 1, "", "yes"]

#: The pages a master is asked about: two it may name, and the first again as
#: each type a page is written with.
MASTER_PAGES_ASKED = [
    {"id": "home"},
    {"id": "other"},
    {"id": "home", "page_type": "subpage"},
    {"id": "home", "page_type": "overlay"},
    {"id": "home", "page_type": "sidebar"},
]

#: What a navigation target can say: the two words, other words with and
#: without the prefix, a page id, blanks, and values that are no text.
TARGETS = ["$back", "$dismiss", "$home", "$", "back", "home", " $back", "", None, 5, ["$back"], {}]


def _page(page_id: str, written: object, **more: object) -> dict:
    page = {"id": page_id, **more}
    if written != ABSENT:
        page["page_type"] = written
    return page


def _known(page_id: str) -> dict:
    return _page(page_id, KNOWN_TYPES[page_id])


def _boxed(written: str, settings: object) -> dict:
    return _page("p", written) if settings == ABSENT else _page("p", written, overlay=settings)


def _master(written_type: object, pages: object, hidden: object) -> dict:
    master: dict = {"id": "m"}
    for key, value in (("type", written_type), ("pages", pages), ("hidden", hidden)):
        if value != ABSENT:
            master[key] = value
    return master


# The corpus goes in on stdin: on the command line it is past the length
# Windows allows (WinError 206).
_SCRIPT = """
const pages = await import(process.argv[1]);
const { readFileSync } = await import('node:fs');
const corpus = JSON.parse(readFileSync(0, 'utf8'));
const out = {
    opens_over: [], subpage: [], fallback: [], stand_in: [], on_canvas: [], boxes: [], draws_on: [],
    draws_nothing: [], runs_markup: [], names_no_page: [], words: { back: pages.BACK, dismiss: pages.DISMISS },
};
const id = (page) => (page ? page.id : null);
for (const page of corpus.typed) {
    out.opens_over.push(pages.opensOver(page));
    out.subpage.push(pages.isSubpage(page));
}
for (const list of corpus.lists) {
    out.fallback.push(id(pages.fallbackPage(list)));
    for (const wanted of corpus.wanted) {
        out.stand_in.push(id(pages.standIn(list, wanted)));
        out.on_canvas.push(id(pages.pageOnCanvas(list, wanted)));
    }
}
for (const page of corpus.boxed) out.boxes.push(pages.overlayBox(page));
for (const target of corpus.targets) out.names_no_page.push(pages.namesNoPage(target));
for (const master of corpus.masters) {
    for (const asked of corpus.master_pages_asked) {
        const empty = { ...asked, elements: [] };
        out.draws_on.push(pages.masterDrawsOn(master, empty));
        out.draws_nothing.push(pages.pageDrawsNothing(empty, [master]));
        const plain = { ...asked, elements: [{ id: 'l', type: 'label' }] };
        out.runs_markup.push(pages.pageRunsAuthorMarkup({ pages: [plain], master_elements: [master] }, asked.id));
    }
}
console.log(JSON.stringify(out));
"""


def _corpus() -> dict:
    return {
        "typed": [_page("p", written) for written in WRITTEN_TYPES],
        "lists": [[_known(page_id) for page_id in ids] for ids in PAGE_LISTS],
        "wanted": WANTED,
        "boxed": [_boxed(t, settings) for t in BOX_TYPES for settings in OVERLAY_SETTINGS],
        "masters": [
            _master(t, pages, hidden) for t in MASTER_TYPES for pages in MASTER_PAGES for hidden in MASTER_HIDDEN
        ],
        "master_pages_asked": MASTER_PAGES_ASKED,
        "targets": TARGETS,
    }


@pytest.fixture(scope="module")
def panel_answers() -> dict:
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _SCRIPT, (PANEL_MODULES / "pages.js").as_uri()],
        input=json.dumps(_corpus()), capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _id(page: dict | None) -> str | None:
    return page["id"] if page else None


def test_a_page_opens_over_the_one_on_screen_as_the_rules_say(panel_answers: dict) -> None:
    for page, got in zip(_corpus()["typed"], panel_answers["opens_over"], strict=True):
        assert got == opens_over(page), page


def test_a_page_is_a_sub_page_where_the_rules_say(panel_answers: dict) -> None:
    for page, got in zip(_corpus()["typed"], panel_answers["subpage"], strict=True):
        assert got is is_subpage(page), page


def test_the_panel_falls_back_to_the_page_the_rules_name(panel_answers: dict) -> None:
    for pages, got in zip(_corpus()["lists"], panel_answers["fallback"], strict=True):
        assert got == _id(fallback_page(pages)), [p["id"] for p in pages]


def test_the_page_standing_in_for_a_missing_one_is_the_rules_stand_in(panel_answers: dict) -> None:
    answers = iter(panel_answers["stand_in"])
    for pages in _corpus()["lists"]:
        for wanted in WANTED:
            assert next(answers) == _id(stand_in(pages, wanted)), ([p["id"] for p in pages], wanted)


def test_the_design_canvas_draws_the_page_named_whatever_its_type(panel_answers: dict) -> None:
    """The canvas draws a sub-page flat to author it; a page that is not there
    is stood in for as on the glass."""
    answers = iter(panel_answers["on_canvas"])
    for pages in _corpus()["lists"]:
        held = {p["id"] for p in pages}
        for wanted in WANTED:
            expected = wanted if wanted in held else _id(stand_in(pages, wanted))
            assert next(answers) == expected, ([p["id"] for p in pages], wanted)


def test_no_sub_page_stands_in_and_no_move_lands_on_one() -> None:
    pages = [_known(page_id) for page_id in ("inset", "dialog", "tab", "main")]
    assert _id(fallback_page(pages)) == "main"
    assert _id(stand_in(pages, "inset")) == "main"
    assert _id(fallback_page([_known("inset"), _known("dialog")])) == "dialog"
    assert fallback_page([_known("inset"), _known("tab")]) is None
    assert destination_ids(pages) == ["dialog", "main"]
    assert subpage_ids(pages) == ["inset", "tab"]
    landed = [t for t in ("main", "dialog", "inset", "$back", "lobby") if reaches(t, destination_ids(pages))]
    assert landed == ["main", "dialog", "$back"]


def test_the_sub_page_containers_are_each_pages_then_the_masters() -> None:
    held = {"id": "frame", "type": "subpage_container"}
    pages = [
        {"id": "main", "elements": [{"id": "title", "type": "label"}, held]},
        {"id": "inset", "page_type": "subpage", "elements": [{"id": "nested", "type": "subpage_container"}]},
        {"id": "bare"},
    ]
    masters = [{"id": "strip", "type": "subpage_container"}, {"id": "logo", "type": "image"}]
    assert subpage_container_ids(pages, masters) == ["frame", "nested", "strip"]
    assert subpage_container_ids([], []) == []


def test_an_overlay_draws_in_the_box_the_rules_give_it(panel_answers: dict) -> None:
    for page, got in zip(_corpus()["boxed"], panel_answers["boxes"], strict=True):
        assert got == overlay_box(page), page


def _masters_asked() -> list[tuple[dict, dict]]:
    return [(master, page) for master in _corpus()["masters"] for page in MASTER_PAGES_ASKED]


def test_a_master_draws_on_the_pages_the_rules_say(panel_answers: dict) -> None:
    for (master, page), got in zip(_masters_asked(), panel_answers["draws_on"], strict=True):
        assert got is master_draws_on(master, page, RENDERED_TYPES), (master, page)


def test_a_page_with_nothing_of_its_own_draws_nothing_unless_a_master_draws_on_it(panel_answers: dict) -> None:
    """The empty-page notice: a page with no elements of its own says it has no
    controls yet unless a master draws on it."""
    for (master, page), got in zip(_masters_asked(), panel_answers["draws_nothing"], strict=True):
        assert got is not master_draws_on(master, page, RENDERED_TYPES), (master, page)


def test_a_plain_page_runs_author_markup_only_under_a_custom_master_that_draws_on_it(panel_answers: dict) -> None:
    """A ui/ file changing redraws a plain page only when a custom-control
    master draws on it."""
    for (master, page), got in zip(_masters_asked(), panel_answers["runs_markup"], strict=True):
        expected = master.get("type") == "custom" and master_draws_on(master, page, RENDERED_TYPES)
        assert got is expected, (master, page)


def test_the_corpus_reaches_every_answer(panel_answers: dict) -> None:
    """Each answer the rules can give is in the corpus, so none goes unheld."""
    assert set(panel_answers["opens_over"]) == set(panel_answers["subpage"]) == {True, False}
    assert {got for got in panel_answers["fallback"]} >= {
        None, "main", "home", "dialog", "blank", "none", "confirm", "popup", "shouted",
    }
    boxes = {json.dumps(box, sort_keys=True) for box in panel_answers["boxes"]}
    defaults = {json.dumps(overlay_box(_page("p", t)), sort_keys=True) for t in ("overlay", "sidebar")}
    assert defaults < boxes
    assert set(panel_answers["draws_on"]) == set(panel_answers["runs_markup"]) == {True, False}


@pytest.mark.parametrize(
    "master, page_id, draws",
    [
        ({"type": "button", "pages": "*"}, "home", True),
        ({"type": "button"}, "home", True),
        ({"type": "button", "pages": None}, "home", False),
        ({"type": "button", "pages": ["home"]}, "home", True),
        ({"type": "button", "pages": ["other"]}, "home", False),
        ({"type": "button", "pages": []}, "home", False),
        ({"type": "button", "pages": "home"}, "home", False),
        ({"type": "button", "pages": "*", "hidden": True}, "home", False),
        ({"type": "hologram", "pages": "*"}, "home", False),
        ({"pages": "*"}, "home", False),
    ],
    ids=[
        "every page", "blank pages", "null pages", "listed", "listed elsewhere", "listed nowhere",
        "a page id as text", "hidden", "a type the panel does not draw", "no type",
    ],
)
def test_a_master_draws_on_a_page_it_names_unhidden_and_of_a_drawn_type(master, page_id, draws) -> None:
    assert master_draws_on(master, {"id": page_id}, RENDERED_TYPES) is draws


@pytest.mark.parametrize("pages", ["*", ABSENT, ["home"]], ids=["every page", "blank pages", "listed"])
def test_no_master_draws_on_a_sub_page_whatever_names_it(pages) -> None:
    """A Sub-page Container draws a sub-page's controls and no master, so a
    project whose only pages are sub-pages has no master on screen either."""
    master = _master("button", pages, ABSENT)
    sub = {"id": "home", "page_type": "subpage"}
    assert master_draws_on(master, {"id": "home"}, RENDERED_TYPES) is True
    assert master_draws_on(master, sub, RENDERED_TYPES) is False
    assert any_master_draws([master], [sub], RENDERED_TYPES) is False
    assert any_master_draws([master], [sub, {"id": "home"}], RENDERED_TYPES) is True


@pytest.mark.parametrize("pages", ["*", ABSENT, ["home"]], ids=["every page", "blank pages", "listed"])
@pytest.mark.parametrize("opens", ["overlay", "sidebar"])
def test_no_master_draws_on_a_dialog_or_a_sidebar_whatever_names_it(pages, opens) -> None:
    """A dialog and a sidebar open over a page that keeps its own masters, and
    draw none in their own box. A type this release does not know reads as a
    regular page, which a master draws on."""
    master = _master("button", pages, ABSENT)
    over = {"id": "home", "page_type": opens}
    assert master_draws_on(master, over, RENDERED_TYPES) is False
    assert master_draws_on(master, {"id": "home", "page_type": "modal"}, RENDERED_TYPES) is True
    assert any_master_draws([master], [over], RENDERED_TYPES) is False
    assert any_master_draws([master], [over, {"id": "home"}], RENDERED_TYPES) is True


# What the panel does not ask through pages.js yet: the rules alone.


def test_a_type_this_release_does_not_know_reads_as_a_regular_page() -> None:
    for written in WRITTEN_TYPES:
        page = _page("p", written)
        known = written if written in page_rules.PAGE_TYPES else "page"
        assert page_type_of(page) == known, written


def test_the_builder_reads_a_page_type_as_the_rules_do() -> None:
    """The Builder's page-type reader (``components/shared/pageType.ts``) runs
    the same cases in its own test."""
    cases = json.loads((Path(__file__).parent / "fixtures" / "page_type_cases.json").read_text(encoding="utf-8"))
    for case in cases:
        assert page_type_of(case["page"]) == case["reads_as"], case["page"]
    held = {json.dumps(case["page"].get("page_type", ABSENT)) for case in cases}
    assert held == {json.dumps(written) for written in WRITTEN_TYPES}


def test_the_panel_names_the_moves_the_rules_name(panel_answers: dict) -> None:
    assert panel_answers["words"] == {"back": page_rules.BACK, "dismiss": page_rules.DISMISS}
    assert tuple(panel_answers["words"].values()) == page_rules.NAVIGATION_WORDS


def test_a_target_names_no_page_where_the_rules_say(panel_answers: dict) -> None:
    for target, got in zip(TARGETS, panel_answers["names_no_page"], strict=True):
        assert got is names_no_page(target), target


def test_the_navigation_words_are_moves_and_the_prefix_names_no_page() -> None:
    assert [w for w in ("$back", "$dismiss", "$home", "back", "", None) if is_navigation_word(w)] == [
        "$back", "$dismiss",
    ]
    assert [t for t in ("$back", "$dismiss", "$home", "home", "", None, 5) if names_no_page(t)] == [
        "$back", "$dismiss", "$home",
    ]
