"""Behaviour tests for the panel's Sub-page Container.

A container is a box on a page that shows one sub-page: it draws the
sub-page's elements inside its box, a ``ui.subpage`` frame shows it another,
and no page move lands on a sub-page. These run the real panel (panel.js and
its modules, bundled with esbuild) in a jsdom document through
``tests/fixtures/subpage_harness.cjs``, because most of what is promised here
is about what is on screen and how long it lasts: what a switched-out sub-page
leaves running, what ends with the page or the dialog its container was drawn
on, what a container shows when it is drawn again.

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

HARNESS = OPENAVC_ROOT / "tests" / "fixtures" / "subpage_harness.cjs"
PANEL_JS = OPENAVC_ROOT / "openavc" / "web" / "panel" / "panel.js"
NODE_MODULES = OPENAVC_ROOT / "openavc" / "web" / "programmer" / "node_modules"


def _toolchain_reason() -> str | None:
    if shutil.which("node") is None:
        return "node not installed"
    for pkg in ("esbuild", "jsdom"):
        if not (NODE_MODULES / pkg).is_dir():
            return f"{pkg} not installed (run `npm ci` in openavc/web/programmer)"
    if not HARNESS.is_file():
        return "sub-page harness missing"
    if not PANEL_JS.is_file():
        return "panel.js missing"
    return None


@pytest.fixture(scope="module")
def subpage_results() -> dict:
    reason = _toolchain_reason()
    if reason:
        gates.skip_or_fail(gates.NODE, reason)
    proc = subprocess.run(
        ["node", str(HARNESS), str(PANEL_JS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(OPENAVC_ROOT),
        env={**os.environ, "NODE_PATH": str(NODE_MODULES)},
        timeout=180,
    )
    if proc.returncode != 0:
        raise AssertionError(f"sub-page harness crashed (rc={proc.returncode}):\n{proc.stderr}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:  # pragma: no cover - defensive
        raise AssertionError(
            f"could not parse harness output:\n{proc.stdout}\n---\n{proc.stderr}"
        ) from exc


# One pytest case per harness scenario, so a failure names the exact behaviour.
SCENARIOS = [
    "app_booted",
    # What a container draws.
    "initial_draw_shows_default",
    "switch_frame_swaps_content",
    "switch_to_a_regular_page_is_refused",
    "switch_to_unknown_id_is_ignored",
    "navigation_to_a_subpage_does_nothing",
    "fallback_skips_subpages_on_the_glass",
    "masters_draw_on_the_page_and_not_in_the_box",
    # What a container ends with.
    "host_surface_end_takes_the_container_down",
    "switch_outside_a_draw_lives_on_the_original_host",
    "a_switched_out_sub_page_stops_what_it_started",
    # Which sub-page a container shows.
    "container_without_default_receives_first_switch",
    "a_switch_is_remembered_for_the_next_draw",
    "a_switch_that_comes_while_the_container_is_off_screen_is_kept",
    "the_idle_return_puts_every_container_back_on_its_default",
    "an_idle_return_with_nothing_to_put_back_draws_nothing",
    "a_new_definition_forgets_the_switch_of_a_container_it_changed",
    "preview_shows_a_sub_page_in_the_container_the_builder_names",
    "stale_memory_falls_back_to_default",
    "cycle_draws_empty_instead_of_overflowing",
    "a_refused_switch_keeps_what_the_container_was_switched_to",
    "twin_instances_live_and_switch_together",
    # One sub-page on screen twice: what is told to a control reaches both copies.
    "an_override_shows_on_both_copies_and_clears_on_both",
    "the_unavailable_marks_show_on_both_copies_and_clear_on_both",
    "a_running_macro_marks_both_copies_busy_and_clears_both",
    "a_frame_in_each_copy_is_told_what_changed",
    "a_refused_press_keeps_its_message_clear_of_the_copy_pressed",
    "a_copy_that_went_is_told_nothing_more",
    # What a switch draws that a page draw draws.
    "a_switched_in_sub_page_is_drawn_as_a_page_draw_draws_it",
    "a_sub_page_paints_its_own_background_and_only_its_own",
    "a_custom_sub_page_draws_its_frame_in_the_box",
    "a_container_takes_its_colour_from_state",
    "a_ui_file_change_redraws_a_sub_page_that_draws_one",
    "contain_keeps_the_screen_shape_and_fill_takes_the_box",
    "the_arrangement_drawn_is_the_host_s_again_after_a_container",
]


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_subpage_container_behaviour(subpage_results: dict, scenario: str) -> None:
    result = subpage_results.get(scenario)
    assert result is not None, f"harness did not run scenario {scenario}"
    assert result["pass"], result["detail"]


def test_every_scenario_reported(subpage_results: dict) -> None:
    """A scenario added to the harness must be listed here to be enforced."""
    assert set(subpage_results) == set(SCENARIOS), (
        f"harness scenarios and enforced list disagree: "
        f"{sorted(set(subpage_results) ^ set(SCENARIOS))}"
    )
