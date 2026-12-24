"""When two spellings name one model, checked against the corpus the Programmer is checked against.

``openavc/utils/model_key.py`` is the rule the device audit, Discovery and the
community device list ask; ``components/shared/modelKey.ts`` is the copy the
audit's "Which driver?" step asks. Both run ``fixtures/model_key_cases.json``,
so a model typed in the step is listed there exactly when the report says so.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.utils.model_key import model_key, same_model

CORPUS_PATH = Path(__file__).parent / "fixtures" / "model_key_cases.json"
CASES = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_key_and_whether_two_spellings_are_one_model(case):
    assert model_key(case["a"]) == case["key"]
    assert same_model(case["a"], case["b"]) is case["same"]
    assert same_model(case["b"], case["a"]) is case["same"]


def test_a_name_that_is_not_text_is_no_model():
    assert model_key(100) == "" and model_key(None) == ""
    assert same_model(None, None) is False


def test_the_corpus_reaches_both_answers_and_the_empty_key():
    assert {c["same"] for c in CASES} == {True, False}
    assert any(c["key"] == "" for c in CASES) and any("+" in c["key"] for c in CASES)
    assert len({c["name"] for c in CASES}) == len(CASES)
