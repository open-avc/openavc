"""What a project still names a deleted control from.

``tests/fixtures/control_reference_cases.json`` is the answer for each place
a control can be named; the UI Builder's delete reads the same cases
(``projectRewrites.test.ts``), so the AI's delete and the Builder's say the
same thing. Each case is read as JSON and as a project model alike.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc.core.project_loader import ProjectConfig
from openavc.ui.control_references import find_control_references

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "control_reference_cases.json").read_text(encoding="utf-8")
)["cases"]


def _as_model(project: dict) -> ProjectConfig:
    return ProjectConfig(**{
        "openavc_version": "0.19.0",
        "project": {"id": "p", "name": "P"},
        **project,
    })


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_each_place_a_control_is_named_from_as_json(case):
    assert find_control_references(case["project"], case["control"]) == case["references"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_each_place_a_control_is_named_from_as_a_project(case):
    assert find_control_references(_as_model(case["project"]), case["control"]) == case["references"]


def test_the_cases_name_every_kind_of_holder():
    kinds = {ref["kind"] for case in CASES for ref in case["references"]}
    assert kinds == {"binding", "macro", "trigger", "variable"}


def test_any_json_reads_without_raising():
    for project in ({}, {"ui": None}, {"ui": {"pages": [None, {"elements": [None, 3]}]}},
                    {"macros": [{"steps": [None], "triggers": [None]}], "variables": [None]}):
        assert find_control_references(project, "power_btn") == []
