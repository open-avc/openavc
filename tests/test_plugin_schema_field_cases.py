"""The walk of a plugin's CONFIG_SCHEMA against its shared case file.

``core/plugin_config.schema_fields`` and the settings form's copy
(``web/programmer/src/components/plugins/pluginSchemaFields.ts``, whose test
runs the same file) answer each case alike: the fields a schema declares, by
their path through groups, which are groups and which hold a login, and the
value saved at each field's path. A case added to the file holds both sides.
"""

import json
from pathlib import Path

import pytest

from openavc.core.plugin_config import _holder, schema_fields

CASES = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "plugin_schema_field_cases.json").read_text(encoding="utf-8")
)["cases"]


def _values(case: dict) -> dict:
    """Each field's value where one is saved at its path, by its dotted name."""
    found = {}
    for field in schema_fields(case["schema"]):
        holder = None if field.is_group else _holder(case["config"], field)
        if holder is not None and field.path[-1] in holder:
            found[field.name] = holder[field.path[-1]]
    return found


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_walk_answers_each_case(case):
    assert [
        {"path": list(f.path), "group": f.is_group, "login": f.is_login}
        for f in schema_fields(case["schema"])
    ] == case["fields"]
    assert _values(case) == case["values"]


def test_the_cases_reach_every_answer_the_walk_gives():
    """A case of each: a login, a group, a field inside a group, a group
    that holds nothing, a field passed over and a saved null."""
    fields = [f for c in CASES for f in c["fields"]]
    assert any(f["login"] for f in fields)
    assert any(f["group"] for f in fields)
    assert any(len(f["path"]) > 2 for f in fields)
    assert any(f["group"] and not c["values"] for c in CASES for f in c["fields"])
    assert any(len(c["fields"]) < len(c["schema"]) for c in CASES)
    assert any(None in c["values"].values() for c in CASES)
