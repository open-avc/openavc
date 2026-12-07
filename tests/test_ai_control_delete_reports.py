"""The AI's delete of a control or a master says what still names it.

A control is gone once the delete lands, and the change ends its ui. keys;
a macro step, a trigger, another control or a variable that names it is
left for the author, and the reply lists each one so the model can update
or remove it (which places name a control: tests/test_ui_control_references.py).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_ui_tools_doors_pinned import _call, _engine


def _project() -> dict:
    return {
        "project": {"id": "acme_room", "name": "Acme Room"},
        "variables": [{"id": "mirror", "type": "string", "default": "", "source_key": "ui.power_btn.label"}],
        "macros": [{
            "id": "show", "name": "Show Laptop",
            "steps": [{"action": "state.set", "key": "ui.power_btn.visible", "value": True}],
            "triggers": [{"id": "on_press", "type": "event", "event_pattern": "ui.press.power_btn"}],
        }],
        "scripts": [{"id": "room", "file": "room.py"}, {"id": "other", "file": "other.py"}],
        "ui": {
            "master_elements": [
                {"id": "header", "type": "label", "bindings": {"show": {"text": {"key": "ui.room_title.label"}}}},
                {"id": "room_title", "type": "label"},
            ],
            "pages": [
                {"id": "main", "name": "Main", "elements": [
                    {"id": "power_btn", "type": "button"},
                    {"id": "plain_btn", "type": "button"},
                ]},
                {"id": "other", "name": "Other", "elements": [
                    {"id": "status", "type": "label",
                     "bindings": {"show": {"text": {"key": "ui.power_btn.label"}}}},
                ]},
            ],
        },
    }


@pytest.mark.asyncio
async def test_deleting_a_control_lists_what_still_names_it():
    engine = _engine(_project())
    result = await _call(engine, "delete_ui_elements", {"element_ids": ["power_btn", "plain_btn"]})
    assert result == {
        "status": "deleted", "element_ids": ["plain_btn", "power_btn"],
        "impact": {"power_btn": {
            "bindings": [{"page_id": "other", "element_id": "status",
                          "message": 'Control "status" on page "Other" still names "power_btn".'}],
            "macros": [{"macro_id": "show",
                        "message": 'Macro "Show Laptop" has steps that still name "power_btn".'}],
            "triggers": [{"macro_id": "show", "trigger_id": "on_press",
                          "message": 'Trigger "on_press" of macro "Show Laptop" still names "power_btn".'}],
            "variables": [{"variable_id": "mirror",
                           "message": 'Variable "mirror" still follows a key of "power_btn".'}],
        }},
    }


@pytest.mark.asyncio
async def test_a_control_deleted_together_with_what_names_it_has_nothing_to_report():
    engine = _engine(_project())
    engine.project.macros = []
    engine.project.variables = []
    result = await _call(engine, "delete_ui_elements", {"element_ids": ["power_btn", "status"]})
    assert result == {"status": "deleted", "element_ids": ["power_btn", "status"]}


@pytest.mark.asyncio
async def test_deleting_a_master_lists_what_still_names_it():
    engine = _engine(_project())
    result = await _call(engine, "delete_master_element", {"element_id": "room_title"})
    assert result == {
        "status": "deleted", "element_id": "room_title",
        "impact": {"room_title": {
            "bindings": [{"element_id": "header",
                          "message": 'Master control "header" still names "room_title".'}],
        }},
    }


@pytest.mark.asyncio
async def test_a_script_that_names_a_key_of_the_deleted_control_is_listed(tmp_path: Path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "room.py").write_text('openavc.state.set("ui.power_btn.label", "Off")\n', encoding="utf-8")
    (scripts / "other.py").write_text('openavc.state.set("ui.power_btn2.label", "Off")\n', encoding="utf-8")
    engine = _engine(_project())
    engine.project_path = tmp_path / "project.avc"
    result = await _call(engine, "delete_ui_elements", {"element_ids": ["power_btn"]})
    assert result["impact"]["power_btn"]["scripts"] == [{"script_id": "room", "file": "room.py"}]


@pytest.mark.asyncio
async def test_deleting_a_page_lists_what_still_names_the_controls_it_took():
    engine = _engine(_project())
    result = await _call(engine, "delete_ui_page", {"page_id": "main"})
    assert result["impact"]["elements_removed"] == 2
    assert result["impact"]["still_named"] == {"power_btn": {
        "bindings": [{"page_id": "other", "element_id": "status",
                      "message": 'Control "status" on page "Other" still names "power_btn".'}],
        "macros": [{"macro_id": "show",
                    "message": 'Macro "Show Laptop" has steps that still name "power_btn".'}],
        "triggers": [{"macro_id": "show", "trigger_id": "on_press",
                      "message": 'Trigger "on_press" of macro "Show Laptop" still names "power_btn".'}],
        "variables": [{"variable_id": "mirror",
                       "message": 'Variable "mirror" still follows a key of "power_btn".'}],
    }}


@pytest.mark.asyncio
async def test_deleting_a_page_whose_controls_nothing_names_reports_only_the_count():
    engine = _engine(_project())
    result = await _call(engine, "delete_ui_page", {"page_id": "other"})
    assert result == {"status": "deleted", "id": "other", "impact": {"elements_removed": 1}}
