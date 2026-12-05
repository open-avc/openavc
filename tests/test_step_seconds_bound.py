"""A Delay step's seconds and a Wait Until step's timeout are a number of
seconds: finite, 0 or more, and a number rather than true or false.

The macro lint holds them to the rule it holds a trigger's times to
(``macro_validation._is_seconds``). A delay of Infinity waited for ever, and
one of true waited a second; both read as valid.
"""

from __future__ import annotations

import math

import pytest

from openavc.core.macro_validation import macro_issues

_WAIT = {"action": "wait_until", "condition": {"key": "var.ready", "operator": "truthy"}}


@pytest.mark.parametrize("seconds", [True, False, math.inf, -math.inf, math.nan, "5", -1], ids=repr)
def test_a_delay_of_no_number_of_seconds_is_reported(seconds):
    issues = macro_issues([{"action": "delay", "seconds": seconds}], [])
    assert [i["message"] for i in issues] == ["delay 'seconds' must be a non-negative number"]


@pytest.mark.parametrize("seconds", [0, 2.5, 30])
def test_a_delay_in_seconds_is_not_reported(seconds):
    assert macro_issues([{"action": "delay", "seconds": seconds}], []) == []


@pytest.mark.parametrize("timeout", [True, math.inf, math.nan, "5", -1], ids=repr)
def test_a_wait_timeout_of_no_number_of_seconds_is_reported(timeout):
    issues = macro_issues([{**_WAIT, "timeout": timeout}], [])
    assert [i["message"] for i in issues] == ["wait_until 'timeout' must be a non-negative number or null"]


@pytest.mark.parametrize("timeout", [0, 10, None])
def test_a_wait_timeout_in_seconds_or_null_is_not_reported(timeout):
    assert macro_issues([{**_WAIT, "timeout": timeout}], []) == []
