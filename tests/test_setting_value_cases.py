"""A device setting's value is read once on the server
(``drivers/param_validation.validate_device_setting_value``), and the
Programmer reads it the same way before it sends one: the setup dialog and
the device page both ask ``readSettingValue`` (``settingValue.ts``), which runs
the same rows (``settingValue.test.ts``, from
``tests/fixtures/setting_value_cases.json``).

Each row is a setting's declaration, the text a person typed, and what is
written: the value, or refused. A value the Programmer sends is the one the
row names, so the server has to take that value back as it is, too.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from openavc.drivers.param_validation import (
    DeviceSettingValueError,
    validate_device_setting_value,
)

CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "setting_value_cases.json").read_text(encoding="utf-8")
)["cases"]
_ACCEPTED = [case for case in CASES if not case.get("refused")]


def _ids(cases: list[dict[str, Any]]) -> list[str]:
    return [case["name"] for case in cases]


def test_each_row_says_one_outcome():
    names = _ids(CASES)
    assert len(names) == len(set(names)), "two rows share a name"
    for case in CASES:
        assert ("value" in case) != bool(case.get("refused")), case["name"]


@pytest.mark.parametrize("case", CASES, ids=_ids(CASES))
def test_the_server_reads_each_row(case: dict[str, Any]):
    if case.get("refused"):
        with pytest.raises(DeviceSettingValueError):
            validate_device_setting_value("k", case["setting"], case["typed"])
    else:
        assert validate_device_setting_value("k", case["setting"], case["typed"]) == case["value"]


@pytest.mark.parametrize("case", _ACCEPTED, ids=_ids(_ACCEPTED))
def test_the_server_takes_the_written_value_back_as_it_is(case: dict[str, Any]):
    value = validate_device_setting_value("k", case["setting"], case["value"])
    assert value == case["value"]
    assert type(value) is type(case["value"])
