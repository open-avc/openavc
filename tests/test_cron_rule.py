"""Which schedules the scheduler can run: the cron corpus, held to croniter.

``tests/fixtures/cron_cases.json`` is the one list of examples. This file
holds the server's rule (``macro_validation.cron_fault``) to it, and holds the
corpus itself to the scheduler: a cron listed as valid is one the trigger
engine's own call reads, and a cron listed as unreadable or never due is one
that call refuses. The IDE's ``isValidCron`` runs the same corpus
(``cronRule.test.ts``), so the editor, Validate and the scheduler agree.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from openavc.core.macro_validation import cron_fault, validate_trigger

croniter = pytest.importorskip("croniter").croniter

CORPUS = json.loads(
    (Path(__file__).parent / "fixtures" / "cron_cases.json").read_text(encoding="utf-8")
)
GROUPS = ("valid", "unreadable", "never_due", "random")
ROWS = [(group, cron) for group in GROUPS for cron in CORPUS[group]]

# The engine reads a schedule against the wall clock; any fixed moment works
# for every row, since no row's year field ends before it.
NOW = datetime(2026, 12, 4, 12, 0)


def _engine_reads(cron: str) -> bool:
    """The trigger engine's own call (``_schedule_prev_due``)."""
    try:
        croniter(cron, NOW).get_prev(datetime)
    except Exception:
        return False
    return True


def test_the_corpus_has_rows_of_every_kind():
    assert set(CORPUS) - {"_about"} == set(GROUPS)
    for group in GROUPS:
        assert CORPUS[group], group


@pytest.mark.parametrize(("group", "cron"), ROWS)
def test_the_rule_sorts_each_cron_as_the_corpus_does(group, cron):
    assert cron_fault(cron) == (None if group == "valid" else group)


@pytest.mark.parametrize(
    ("group", "cron"), [row for row in ROWS if row[0] != "random"],
)
def test_the_scheduler_runs_exactly_the_valid_rows(group, cron):
    assert _engine_reads(cron) is (group == "valid")


def _cron_findings(cron: str) -> list[str]:
    return validate_trigger({"id": "t1", "type": "schedule", "cron": cron}, "triggers[0]")


@pytest.mark.parametrize("cron", ["@daily", "0 8 L * *", "0 8 * * * 0", "0 8 * * 1#1"])
def test_validate_passes_a_cron_the_scheduler_runs(cron):
    assert _cron_findings(cron) == []


@pytest.mark.parametrize("cron", ["0 25 * * *", "0 8 * * 8", "*/0 * * * *"])
def test_validate_reports_a_cron_the_scheduler_cannot_read(cron):
    (finding,) = _cron_findings(cron)
    assert f"'{cron}'" in finding
    assert "never fires" in finding


def test_validate_reports_a_date_that_never_comes():
    (finding,) = _cron_findings("0 0 31 2 *")
    assert "never comes" in finding


def test_validate_reports_a_random_field():
    (finding,) = _cron_findings("R 8 * * *")
    assert "random" in finding
