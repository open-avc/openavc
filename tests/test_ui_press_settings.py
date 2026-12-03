"""The press settings a ``do.press`` list's first entry holds, as
``openavc.ui.press_settings`` reads them.

The corpus is the one the Builder's ``pressSettingsAlone`` is held to as well
(``buttonBindingHelpers.test.ts``), so the two sides give one answer for every
entry in it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.ui import page_structure as ps
from openavc.ui import press_settings as pset

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "press_settings_alone_cases.json").read_text(encoding="utf-8")
)["cases"]

KEEP = {"action": "macro", "macro": "m"}
HOLD_ONLY = {"mode": "tap_hold", "hold_action": KEEP}


@pytest.mark.parametrize("case", CASES, ids=lambda case: json.dumps(case["entry"])[:60])
def test_a_first_press_entry_holds_the_press_settings_alone_when_its_mode_runs_what_it_holds(case):
    assert pset.press_settings_alone(case["entry"]) is case["alone"], case["why"]


def test_the_corpus_holds_both_answers_for_each_mode_that_runs_an_action_of_its_own():
    alone = {case["entry"]["mode"] for case in CASES if case["alone"]}
    assert alone == set(pset.MODE_ACTION_FIELDS)
    refused = {
        case["entry"].get("mode") for case in CASES
        if not case["alone"] and isinstance(case["entry"], dict) and isinstance(case["entry"].get("mode"), str)
    }
    assert refused >= set(ps.PRESS_MODES)


def test_only_a_press_list_opens_with_the_settings_alone():
    assert pset.settings_first("press", [HOLD_ONLY]) is True
    assert pset.settings_first("press", [HOLD_ONLY, KEEP]) is True
    assert pset.settings_first("press", [KEEP, HOLD_ONLY]) is False
    assert pset.settings_first("release", [HOLD_ONLY]) is False
    assert pset.settings_first("press", [{"mode": "tap_hold"}]) is False
    assert pset.settings_first("press", []) is False


def test_the_actions_of_a_list_keep_their_places_and_leave_the_settings_out():
    assert pset.action_places("press", [HOLD_ONLY, KEEP]) == [(1, KEEP)]
    assert pset.action_places("press", [KEEP, HOLD_ONLY]) == [(0, KEEP), (1, HOLD_ONLY)]
    assert pset.action_places("release", [HOLD_ONLY]) == [(0, HOLD_ONLY)]
    assert pset.action_places("press", []) == []


def test_a_press_runs_what_follows_the_settings_and_any_other_list_runs_whole():
    assert pset.actions_run("press", [HOLD_ONLY, KEEP, KEEP]) == [KEEP, KEEP]
    assert pset.actions_run("press", [HOLD_ONLY]) == []
    assert pset.actions_run("press", [KEEP]) == [KEEP]
    assert pset.actions_run("change", [HOLD_ONLY, KEEP]) == [HOLD_ONLY, KEEP]


def test_an_action_sheds_the_press_settings_and_keeps_the_rest():
    carried = {field: 1 for field in pset.PRESS_SETTING_FIELDS}
    assert pset.without_press_settings({**KEEP, **carried}) == KEEP
    assert pset.without_press_settings({}) == {}
