"""The shortest address a panel types, as the server says it, on shared cases.

``listen.Running.typed_endpoint`` is the rule (HTTPS alone has no http://
address, a listener on port 80 drops the port) and the setup screen formats
it. The Programmer keeps one copy, ``panelBase`` in ``views/panelAccessUrls.ts``,
because Settings shows the addresses a choice not yet saved would give, which
the server cannot answer for. Both run ``fixtures/panel_address_cases.json``
(``panelAccessUrls.test.ts`` on the Programmer's side), so the copy cannot
drift from the rule.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openavc import listen
from openavc.api.routes.setup import _base_url

_ROOT = Path(__file__).resolve().parents[1]
_CASES = json.loads((_ROOT / "tests" / "fixtures" / "panel_address_cases.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _CASES, ids=[c["name"] for c in _CASES])
def test_the_server_gives_each_case_its_address(case):
    serving = listen.Running(**case["listener"])
    scheme, port = serving.typed_endpoint()
    assert _base_url(scheme, case["host"], port) == case["base"]


def test_the_programmer_runs_the_same_cases():
    test = (
        _ROOT / "openavc" / "web" / "programmer" / "src" / "views" / "panelAccessUrls.test.ts"
    ).read_text(encoding="utf-8")
    assert "tests/fixtures/panel_address_cases.json" in test
