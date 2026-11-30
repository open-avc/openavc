"""A command parameter's value is checked once on the server
(``drivers/param_validation.normalize_and_validate_command_params``), and the
Programmer checks it the same way before a form sends it: every command form
asks ``validateParam`` and ``paramLeftBlank`` (``paramValidation.ts``), and
Send Command posts what ``coerceCommandParams`` makes of the boxes. Both run
the same rows (``paramValidation.test.ts``, from
``tests/fixtures/param_value_cases.json``).

Each row is a parameter's declaration, the text a person typed, and one
outcome: refused, the parameters the form posts, or held by the form though
the server would take it. The server judges the typed text as a macro or the
REST API would send it, and takes what the form posts as well.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from openavc.drivers.param_validation import (
    CommandParamError,
    normalize_and_validate_command_params,
)

CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "param_value_cases.json").read_text(encoding="utf-8")
)["cases"]
_OUTCOMES = ("refused", "posts", "form_holds")
_POSTED = [case for case in CASES if "posts" in case]


def _ids(cases: list[dict[str, Any]]) -> list[str]:
    return [case["name"] for case in cases]


def _gate(param: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    return normalize_and_validate_command_params("cmd", {"p": param}, params)


def test_each_row_says_one_outcome():
    names = _ids(CASES)
    assert len(names) == len(set(names)), "two rows share a name"
    for case in CASES:
        assert [key for key in _OUTCOMES if key in case] in (["refused"], ["posts"], ["form_holds"]), case["name"]
        if "refused" in case:
            assert case["refused"] is True, case["name"]


@pytest.mark.parametrize("case", CASES, ids=_ids(CASES))
def test_the_server_reads_each_row(case: dict[str, Any]):
    if case.get("refused"):
        with pytest.raises(CommandParamError):
            _gate(case["param"], {"p": case["typed"]})
    else:
        # A row the form holds is still one the server takes: it is the
        # form's own reading of an empty-looking box, not the server's.
        _gate(case["param"], {"p": case["typed"]})


@pytest.mark.parametrize("case", _POSTED, ids=_ids(_POSTED))
def test_the_server_takes_what_the_form_posts(case: dict[str, Any]):
    _gate(case["param"], dict(case["posts"]))
