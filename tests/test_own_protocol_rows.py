"""A device's own protocol read row by row: the reading the runtime, the
device page's editor and the save doors share.

Platform tests with an invented device (``acme_widget``) and synthetic rows.
"""

from __future__ import annotations

import logging

from openavc.drivers.inline_protocol import normalize_config_responses


def test_a_reply_rows_group_that_is_not_a_number_skips_that_row_and_never_raises(caplog):
    rows = [
        {"mode": "regex", "pattern": r"P(\d)", "group": "x", "state": "p"},
        {"mode": "contains", "text": "ON", "state": "power", "value": "on"},
    ]
    with caplog.at_level(logging.WARNING):
        out = normalize_config_responses(rows)
    assert out == [{"match": "ON", "mappings": [{"state": "power", "value": "on", "type": "string"}]}]
    assert "response 1" in caplog.text.lower()
