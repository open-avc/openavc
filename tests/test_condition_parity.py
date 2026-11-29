"""The condition rule, checked against the corpus its copies are checked against.

``openavc/core/condition_eval.py`` is the one comparison of a reading with what
an author wrote: a trigger's and a macro's conditions, a panel press the
server resolves, a select's value map. The trigger editor shows the same
decision as "Evaluated now" through its mirror, ``conditionEval.ts``, and the
panel asks ``modules/compare.js``. All three run this corpus and compare
answer for answer, in both of the rule's modes, so a preview, a panel and the
runtime cannot judge one condition differently.

The guards below keep the corpus honest: every operator has to come out both
true and false, every alias has to appear, the surface mode has to answer
differently somewhere, and every tier of the key order has to pick, or parity
over it proves nothing about the cases it skips.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.condition_eval import (
    OPERATOR_ALIASES,
    DECIDE,
    MODES,
    SURFACE,
    block_conditions,
    block_holds,
    block_parts,
    eval_operator,
    match_key,
)

#: In ``fixtures/``, not ``data/``: .gitignore carries a bare ``data/`` rule.
CORPUS_PATH = Path(__file__).parent / "fixtures" / "condition_parity_cases.json"
CORPUS = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
CASES = CORPUS["cases"]
KEYS = CORPUS["keys"]
BLOCKS = CORPUS["blocks"]
OPERATORS = ("eq", "ne", "gt", "lt", "gte", "lte", "truthy", "falsy")


def expected_in(case: dict, mode: str):
    """What a reader in ``mode`` answers: a surface reader's own answer where the case names one."""
    return case.get("surface", case["expected"]) if mode == SURFACE else case["expected"]


@pytest.mark.parametrize("mode", [DECIDE, SURFACE])
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_corpus_case(case, mode):
    if case["expected"] == "error":
        with pytest.raises(ValueError):
            eval_operator(case["op"], case["actual"], case["target"], mode)
    else:
        assert eval_operator(case["op"], case["actual"], case["target"], mode) is expected_in(case, mode)


def test_a_reader_that_acts_is_the_default():
    for case in CASES:
        if case["expected"] != "error":
            assert eval_operator(case["op"], case["actual"], case["target"]) is case["expected"]


def test_the_modes_are_the_two_the_corpus_names():
    assert set(MODES) == {DECIDE, SURFACE}


def test_the_surface_mode_answers_differently_somewhere():
    assert any("surface" in c and c["surface"] != c["expected"] for c in CASES)


@pytest.mark.parametrize("case", KEYS, ids=[c["name"] for c in KEYS])
def test_key_case(case):
    assert match_key(case["keys"], case["reading"]) == case["expected"]


@pytest.mark.parametrize("case", KEYS, ids=[c["name"] for c in KEYS])
def test_the_key_order_is_not_the_authored_order(case):
    """JavaScript lists a map's number-like keys first, so the order cannot be the author's."""
    assert match_key(list(reversed(case["keys"])), case["reading"]) == case["expected"]


def test_every_tier_of_the_key_order_picks_a_key():
    tiers = {"exact": False, "case": False, "value": False, "none": False}
    for case in KEYS:
        picked = case["expected"]
        if picked is None:
            tiers["none"] = True
            continue
        reading = case["reading"]
        if isinstance(reading, str) and picked == reading:
            tiers["exact"] = True
        elif isinstance(reading, str) and picked.casefold() == reading.casefold():
            tiers["case"] = True
        elif not isinstance(reading, str):
            tiers["value"] = True
    assert all(tiers.values()), tiers


#: The cases whose operator is text: the rest are refusals of one that is not.
NAMED = [c for c in CASES if isinstance(c["op"], str)]


def test_every_operator_comes_out_both_ways():
    seen = {(c["op"], c["expected"]) for c in NAMED}
    missing = [(op, want) for op in OPERATORS for want in (True, False) if (op, want) not in seen]
    assert missing == []


def test_every_alias_is_in_the_corpus():
    used = {c["op"] for c in NAMED}
    assert set(OPERATOR_ALIASES) <= used


def block_answer(case: dict, mode: str) -> bool:
    """A block case judged the way the corpus says: each condition in it by the
    rule, against the case's state, ``eq`` when it names no operator."""
    state = case["state"]

    def holds(condition) -> bool:
        return eval_operator(condition.get("operator") or "eq", state.get(condition.get("key")), condition.get("value"), mode)

    return block_holds(case["block"], holds)


@pytest.mark.parametrize("mode", [DECIDE, SURFACE])
@pytest.mark.parametrize("case", BLOCKS, ids=[c["name"] for c in BLOCKS])
def test_block_case(case, mode):
    assert block_answer(case, mode) is expected_in(case, mode)


def test_every_part_of_a_block_is_read_for_its_keys():
    block = {"key": "power", "value": "on", "all": [{"key": "input", "value": "hdmi"}, "x"], "any": [{"key": "level"}]}
    assert [c.get("key") for c in block_conditions(block)] == ["power", "input", "level"]
    assert block_conditions({"key": "power"}) == [{"key": "power"}]
    assert block_conditions({"all": [], "key": "power"}) == [{"all": [], "key": "power"}]


def test_a_block_is_read_into_what_must_hold():
    """``every`` must each hold and one of ``some`` when it has any: the own
    key and ``all`` first, ``any`` apart, a group with no condition asking
    nothing, and a block with no group one condition."""
    block = {"key": "power", "value": "on", "all": [{"key": "input"}, "x"], "any": [{"key": "level"}, 3]}
    every, some = block_parts(block)
    assert [c.get("key") for c in every] == ["power", "input"]
    assert [c.get("key") for c in some] == ["level"]
    assert block_parts({"key": "power"}) == ([{"key": "power"}], [])
    assert block_parts({"all": [], "key": "power"}) == ([{"all": [], "key": "power"}], [])
    assert block_parts({"key": "", "any": [{"key": "level"}]}) == ([], [{"key": "level"}])
    assert block_parts({"any": ["x"], "all": [{"key": "input"}]}) == ([{"key": "input"}], [])


def test_the_blocks_reach_every_part():
    """Both groups together, a key beside each, a group that asks nothing and a
    surface answer: the shapes every copy has to read alike."""
    shapes = {(("key" in c["block"]) and bool(c["block"].get("key")), "all" in c["block"], "any" in c["block"]) for c in BLOCKS}
    assert {(False, True, True), (True, True, False), (True, False, True), (True, True, True)} <= shapes
    assert any(c["block"].get("all") == [] or c["block"].get("any") == [] for c in BLOCKS)
    assert any("surface" in c and c["surface"] != c["expected"] for c in BLOCKS)
    assert {c["expected"] for c in BLOCKS} == {True, False}
