"""The Web Page element in the project schema, and what reads it besides the panel.

The panel's half is ``tests/test_web_frame.py``. This is what a saved project
may hold for one (the fields, their ranges, which permissions there are), that
a project with none is saved exactly as before, and that the generated tables,
the AI element tools and the authoring guide all read those from the model
rather than restating them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from openavc.core.project_loader import (
    WEB_OFFSET_MAX,
    WEB_PAGE_HEIGHT_MAX,
    WEB_PAGE_HEIGHT_MIN,
    WEB_PAGE_WIDTH_MAX,
    WEB_PAGE_WIDTH_MIN,
    WEB_SANDBOX_WORDS,
    WEB_ZOOM_MAX,
    WEB_ZOOM_MIN,
    UIElement,
    choice_rule,
    load_project,
    save_project,
)

OPENAVC_ROOT = Path(__file__).resolve().parents[1]

#: Each number that chooses the part of the page shown, and its range.
VIEW_NUMBERS = {
    "web_page_width": (WEB_PAGE_WIDTH_MIN, WEB_PAGE_WIDTH_MAX),
    "web_page_height": (WEB_PAGE_HEIGHT_MIN, WEB_PAGE_HEIGHT_MAX),
    "web_zoom": (WEB_ZOOM_MIN, WEB_ZOOM_MAX),
    "web_left": (0, WEB_OFFSET_MAX),
    "web_top": (0, WEB_OFFSET_MAX),
}

WEB_FIELDS = ("url", "sandbox_permissions", *VIEW_NUMBERS, "web_scroll_lock")


def _project(element: dict) -> dict:
    return {
        "project": {"id": "p", "name": "P"},
        "ui": {"pages": [{"id": "main", "name": "Main", "elements": [element]}]},
    }


# --- what a project may hold --------------------------------------------------


def test_every_web_field_is_unset_until_somebody_sets_it():
    element = UIElement(id="page", type="web")
    assert {field: getattr(element, field) for field in WEB_FIELDS} == dict.fromkeys(WEB_FIELDS)


def test_a_project_with_no_web_page_is_saved_with_every_web_field_unset(tmp_path):
    """A save writes every field a control has. On a project from before these
    existed each one is written unset, which is what draws the page whole."""
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(_project({"id": "power", "type": "button", "label": "Power"})), encoding="utf-8")
    save_project(path, load_project(path))
    saved = json.loads(path.read_text(encoding="utf-8"))["ui"]["pages"][0]["elements"][0]
    assert {field: saved[field] for field in WEB_FIELDS} == dict.fromkeys(WEB_FIELDS)


def test_a_web_page_is_saved_as_it_was_written(tmp_path):
    written = {
        "id": "camera", "type": "web", "url": "http://192.168.1.50/live#controls",
        "sandbox_permissions": ["allow-forms", "allow-same-origin"],
        "web_page_width": 1280, "web_zoom": 250, "web_left": 40, "web_top": 600,
        "web_scroll_lock": True,
    }
    path = tmp_path / "project.avc"
    path.write_text(json.dumps(_project(written)), encoding="utf-8")
    save_project(path, load_project(path))
    saved = json.loads(path.read_text(encoding="utf-8"))["ui"]["pages"][0]["elements"][0]
    assert {field: saved[field] for field in written} == written


@pytest.mark.parametrize("field", VIEW_NUMBERS)
def test_a_view_number_is_held_to_its_range(field):
    least, most = VIEW_NUMBERS[field]
    for inside in (least, most):
        assert getattr(UIElement(id="page", type="web", **{field: inside}), field) == inside
    for outside in (least - 1, most + 1):
        with pytest.raises(ValidationError):
            UIElement(id="page", type="web", **{field: outside})


def test_the_ranges_leave_room_for_a_real_page():
    """A phone-width page to an 8K one, the page as it is to ten times the
    size, and far enough down a long page to reach its last control."""
    assert WEB_PAGE_WIDTH_MIN <= 320 and WEB_PAGE_WIDTH_MAX >= 7680
    # A window as short as a phone held sideways, and as tall as the
    # furthest down the box can be told to start.
    assert WEB_PAGE_HEIGHT_MIN <= 320 and WEB_PAGE_HEIGHT_MAX >= WEB_OFFSET_MAX
    assert WEB_ZOOM_MIN == 100 and WEB_ZOOM_MAX >= 1000
    assert WEB_OFFSET_MAX >= 10000


def test_the_permissions_are_the_four_that_keep_the_page_in_its_box():
    """Scripts always run and are not a choice. Nothing here lets the page
    replace the panel it is shown on, start a download or take the pointer."""
    assert choice_rule(UIElement, "sandbox_permissions").words == WEB_SANDBOX_WORDS == (
        "allow-forms", "allow-modals", "allow-popups", "allow-same-origin",
    )
    assert not [word for word in WEB_SANDBOX_WORDS if "navigation" in word or "download" in word]


def test_permissions_are_a_list_of_words():
    with pytest.raises(ValidationError):
        UIElement(id="page", type="web", sandbox_permissions="allow-forms")
    with pytest.raises(ValidationError):
        UIElement(id="page", type="web", sandbox_permissions=[7])


# --- the tables read from the model -------------------------------------------


def test_the_generated_tables_carry_the_ranges_and_the_permission_words():
    """The panel reads its ranges and words from this table (``web.js``), and
    the Builder its field ranges and checkboxes: the test pinning both files to
    the model is ``test_project_values_generated.py``; this says the Web Page
    rows are among them."""
    from openavc.core.project_values_gen import project_values

    rows = project_values()["UIElement"]
    assert rows["sandbox_permissions"]["words"] == list(WEB_SANDBOX_WORDS)
    assert rows["sandbox_permissions"]["otherwise"] is None
    for field, (least, most) in VIEW_NUMBERS.items():
        assert (rows[field]["min"], rows[field]["max"], rows[field]["integer"]) == (least, most, True)


def test_the_ai_element_tools_declare_every_web_field():
    from openavc.cloud.tool_declarations import ELEMENT_FIELDS

    assert set(WEB_FIELDS) <= set(ELEMENT_FIELDS)


def test_the_authoring_guide_says_the_ranges_and_words_the_model_holds():
    guide = (OPENAVC_ROOT / "openavc" / "ui" / "panel_authoring_guide.md").read_text(encoding="utf-8")
    section = guide[guide.index("## A page from another address, shown in a box"):]
    section = section[:section.index("\n## ", 3)]
    for word in WEB_SANDBOX_WORDS:
        assert f"`{word}`" in section
    for field, (least, most) in VIEW_NUMBERS.items():
        assert f"`{field}`" in section
        assert str(most) in section, f"{field}'s upper end"
        assert least == 0 or str(least) in section, f"{field}'s lower end"
    assert "`web_scroll_lock: true`" in section


# --- the page review ----------------------------------------------------------


def _findings(element: dict) -> list[tuple[str, str]]:
    from openavc.core.project_loader import ProjectConfig
    from openavc.ui.page_review import review_page

    data = _project(element)
    data["ui"]["pages"][0]["layouts"] = [{
        "id": "landscape", "orientation": "landscape", "primary": True,
        "placements": {element["id"]: {"x": 10, "y": 10, "w": 40, "h": 40}},
    }]
    project = ProjectConfig(**data)
    findings, _ = review_page(project.ui.pages[0])
    return [(f.kind, f.message) for f in findings]


def test_a_web_page_with_no_address_is_named():
    assert _findings({"id": "camera", "type": "web"}) == [(
        "nothing_to_draw",
        "camera (web) has no url, and no show.value to supply one, so it draws an empty box. "
        "Set url to the http:// or https:// address of the page to show.",
    )]


@pytest.mark.parametrize("element", [
    {"id": "camera", "type": "web", "url": "http://192.168.1.50/"},
    {"id": "camera", "type": "web", "bindings": {"show": {"value": {"key": "var.camera_page"}}}},
    {"id": "camera", "type": "web", "url": "http://192.168.1.50/", "sandbox_permissions": ["allow-forms"],
     "web_page_width": 1280, "web_zoom": 200, "web_left": 0, "web_top": 0, "web_scroll_lock": False},
])
def test_a_web_page_with_an_address_and_any_of_its_settings_is_quiet(element):
    assert _findings(element) == []


@pytest.mark.parametrize("field,value", [
    ("url", "http://192.168.1.50/"),
    ("sandbox_permissions", ["allow-forms"]),
    ("web_zoom", 200),
    ("web_scroll_lock", True),
])
def test_a_web_setting_on_another_control_is_named_as_not_drawn(field, value):
    found = _findings({"id": "power", "type": "button", "label": "Power", field: value})
    assert [kind for kind, _ in found] == ["property_not_rendered"]
    assert field in found[0][1]
