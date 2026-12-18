"""Behaviour tests for the panel's Web Page element.

A Web Page element shows a page from another address in a box: a sandboxed
frame the panel says nothing to and hears nothing from. These run the real
panel (panel.js and its modules, bundled with esbuild) in a jsdom document
through ``tests/fixtures/web_harness.cjs``, and say what the panel writes:
which address a frame is given and with which permissions, what the box says
when an address is refused, the frame's box for a chosen part of the page,
when somebody using the page counts as somebody at the panel, and what a
redraw keeps.

jsdom loads no frame and lays nothing out, so what a browser then does with
those (a page boxed off from the panel, a touch landing where it is aimed, a
page that cannot be scrolled) is ``tests/e2e/test_web_page_element.py``.

Which addresses are shown is one rule with two copies, the panel's
(``addressRefusal`` in ``web/panel/modules/web.js``) and the Builder's
(``webAddress.ts``, which says it at the URL field). Both run
``tests/fixtures/web_address_cases.json``: the panel's here, the Builder's in
``webAddress.test.ts``.

Like the other Node harnesses these skip when Node, esbuild or jsdom are not
installed, and fail instead when a run promised them (OPENAVC_REQUIRE_NODE=1).
Run them locally after `npm ci` in openavc/web/programmer.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gates

OPENAVC_ROOT = Path(__file__).resolve().parents[1]

HARNESS = OPENAVC_ROOT / "tests" / "fixtures" / "web_harness.cjs"
ADDRESS_CASES = OPENAVC_ROOT / "tests" / "fixtures" / "web_address_cases.json"
VIEW_CASES = OPENAVC_ROOT / "tests" / "fixtures" / "web_view_cases.json"
PANEL_JS = OPENAVC_ROOT / "openavc" / "web" / "panel" / "panel.js"
WEB_JS = OPENAVC_ROOT / "openavc" / "web" / "panel" / "modules" / "web.js"
NODE_MODULES = OPENAVC_ROOT / "openavc" / "web" / "programmer" / "node_modules"

#: Runs the panel's own rule over every case and prints what it answered.
_ASK_THE_PANEL = """
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [rulePath, casesPath] = process.argv.slice(1);
const { addressRefusal } = await import(pathToFileURL(rulePath).href);
const { cases } = JSON.parse(readFileSync(casesPath, 'utf-8'));
console.log(JSON.stringify(cases.map((c) => addressRefusal(c.address, c.page))));
"""


#: Runs the panel's own sum for From Left's limit over every case.
_ASK_THE_PANEL_HOW_FAR = """
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [rulePath, casesPath] = process.argv.slice(1);
const { furthestLeft } = await import(pathToFileURL(rulePath).href);
const { cases } = JSON.parse(readFileSync(casesPath, 'utf-8'));
console.log(JSON.stringify(cases.map((c) => furthestLeft(c.page_width, c.zoom / 100))));
"""


def _toolchain_reason() -> str | None:
    if shutil.which("node") is None:
        return "node not installed"
    for pkg in ("esbuild", "jsdom"):
        if not (NODE_MODULES / pkg).is_dir():
            return f"{pkg} not installed (run `npm ci` in openavc/web/programmer)"
    if not HARNESS.is_file():
        return "web harness missing"
    if not PANEL_JS.is_file():
        return "panel.js missing"
    return None


def _node(args: list[str]) -> str:
    reason = _toolchain_reason()
    if reason:
        gates.skip_or_fail(gates.NODE, reason)
    proc = subprocess.run(
        ["node", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(OPENAVC_ROOT),
        env={**os.environ, "NODE_PATH": str(NODE_MODULES)},
        timeout=180,
    )
    if proc.returncode != 0:
        raise AssertionError(f"node {args[0]} crashed (rc={proc.returncode}):\n{proc.stderr}")
    return proc.stdout


@pytest.fixture(scope="module")
def web_results() -> dict:
    out = _node([str(HARNESS), str(PANEL_JS)])
    try:
        return json.loads(out)
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise AssertionError(f"could not parse harness output:\n{out}") from exc


# One pytest case per harness scenario, so a failure names the exact behaviour.
SCENARIOS = [
    "app_booted",
    # What is drawn.
    "no_url_says_so",
    "frame_is_given_the_address_and_boxed",
    "ticked_permissions_reach_the_frame",
    "a_permission_not_offered_is_never_given",
    "permissions_that_are_no_list_give_scripts_alone",
    "the_design_canvas_shows_the_page",
    # Nothing is said to the page, and nothing it says is heard.
    "nothing_is_said_to_the_page",
    "nothing_the_page_says_is_listened_for",
    # Which address shows: an override, then a bound key, then the element's own.
    "a_bound_key_holding_nothing_leaves_the_elements_own_url",
    "a_bound_key_at_draw_time_is_shown",
    "a_bound_key_changing_switches_the_page",
    "the_same_address_is_not_loaded_again",
    "an_override_switches_the_page",
    "an_override_beats_the_binding_which_beats_the_url",
    "an_override_at_draw_time_is_shown",
    "clearing_an_override_puts_back_what_was_under_it",
    "a_url_override_on_another_control_does_nothing",
    "the_other_overrides_still_reach_a_web_page",
    # What is refused, wherever the address came from.
    "an_address_that_is_not_http_is_refused_wherever_it_comes_from",
    "a_refused_override_does_not_fall_back_to_the_url_under_it",
    "this_systems_own_address_is_refused_wherever_it_comes_from",
    "another_port_or_name_is_another_address",
    "a_page_that_moved_to_this_systems_own_address_is_taken_down",
    "a_page_at_another_address_stays_up_when_it_loads",
    "a_page_that_never_arrives_says_it_could_not_be_shown",
    "a_frame_no_longer_shown_takes_nothing_down_when_it_loads",
    # Which part of the page shows.
    "no_part_chosen_leaves_the_frame_the_box",
    "a_chosen_part_sizes_scales_and_shifts_the_frame",
    "zoom_alone_draws_the_page_at_the_boxs_width",
    "left_never_goes_past_the_pages_right_edge",
    "a_page_height_makes_the_pages_window_taller_than_the_box_reaches",
    "a_page_height_under_what_the_box_shows_changes_nothing",
    "a_page_height_alone_is_a_part_chosen",
    "a_number_outside_its_range_is_held_to_it",
    "words_where_a_number_goes_are_read_as_not_set",
    "scroll_lock_is_on_the_frame_before_it_loads",
    # Somebody using the page is somebody at the panel.
    "a_first_touch_in_the_page_counts_as_somebody_there",
    "the_window_losing_focus_elsewhere_does_not",
    "a_touch_the_browser_reports_counts_as_somebody_there",
    "nothing_is_asked_with_no_frame_on_screen",
    # A redraw of the page the element is on.
    "a_redraw_keeps_the_frame_where_the_browser_can_move_it",
    "two_redraws_in_one_go_keep_the_frame",
    "a_redraw_moves_the_view_without_a_new_frame",
    "a_redraw_with_another_address_or_permission_loads_anew",
    "a_master_keeps_its_page_across_a_page_move_that_draws_it",
    "the_idle_return_loads_a_used_page_afresh_and_keeps_an_untouched_one",
    "leaving_the_page_keeps_nothing",
    "a_redraw_loads_anew_where_the_browser_cannot_move_a_frame",
]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_web_page_behaviour(web_results: dict, scenario: str) -> None:
    result = web_results.get(scenario)
    assert result is not None, f"harness did not run scenario {scenario}"
    assert result["pass"], result["detail"]


def test_every_scenario_reported(web_results: dict) -> None:
    """A scenario added to the harness must be listed here to be enforced."""
    assert set(web_results) == set(SCENARIOS), (
        f"harness scenarios and enforced list disagree: "
        f"{sorted(set(web_results) ^ set(SCENARIOS))}"
    )


def _address_cases() -> list[dict]:
    return json.loads(ADDRESS_CASES.read_text(encoding="utf-8"))["cases"]


def test_the_panel_answers_every_address_case() -> None:
    """The panel's rule, over the cases the Builder's copy of it runs too."""
    cases = _address_cases()
    out = _node(["--input-type=module", "-e", _ASK_THE_PANEL, str(WEB_JS), str(ADDRESS_CASES)])
    answered = json.loads(out)
    assert len(answered) == len(cases)
    wrong = [
        f"{case['address']!r} at {case['page']}: expected {case['refusal']!r}, the panel said {got!r}"
        for case, got in zip(cases, answered)
        if got != case["refusal"]
    ]
    assert not wrong, "\n".join(wrong)


def test_the_panel_answers_every_view_case() -> None:
    """How far From Left goes, over the cases the Builder's copy of the sum
    runs too: the Builder says the limit under the field, and the panel is
    what holds a view to it."""
    cases = json.loads(VIEW_CASES.read_text(encoding="utf-8"))["cases"]
    out = _node(["--input-type=module", "-e", _ASK_THE_PANEL_HOW_FAR, str(WEB_JS), str(VIEW_CASES)])
    answered = json.loads(out)
    assert len(answered) == len(cases)
    for case, got in zip(cases, answered):
        assert got == pytest.approx(case["furthest_left"], abs=1e-6), case
    # A zoom of 100 with nowhere to go, and one where there is.
    assert {case["furthest_left"] == 0 for case in cases} == {True, False}


def test_the_address_cases_cover_every_answer_and_every_way_in() -> None:
    """A corpus that only ever says 'shown' would pass any rule at all.

    Every answer is there, and the own-address answer is there for each thing
    that makes an address the system's own: the same name, another scheme on
    the same port, and a computer's other names for itself.
    """
    cases = _address_cases()
    assert {case["refusal"] for case in cases} == {"none", "not_web", "own", None}
    own = {(case["address"], case["page"]) for case in cases if case["refusal"] == "own"}
    assert ("http://192.168.1.10:8080/programmer", "http://192.168.1.10:8080/panel") in own
    assert ("https://192.168.1.10:8080/x", "http://192.168.1.10:8080/panel") in own
    assert ("http://127.0.0.1:8080/programmer", "http://localhost:8080/panel") in own
    shown = {(case["address"], case["page"]) for case in cases if case["refusal"] is None}
    # Another port on the same computer is another program's page.
    assert ("http://192.168.1.10:1880/ui", "http://192.168.1.10:8080/panel") in shown
    # A loopback name means the panel's own computer, which is the system's
    # only when the panel is open on the system itself.
    assert ("http://127.0.0.1:8080/", "http://192.168.1.10:8080/panel") in shown
