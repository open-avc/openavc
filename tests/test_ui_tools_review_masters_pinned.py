"""The AI's whole-project review and its master-element doors, pinned.

Each test records what ``review_ui``, ``add_master_element`` and
``update_master_element`` do today: the reply in full and in order, which
refusal wins when an input is wrong twice, the theme every master review is
measured against, and what the review leaves alone.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.project_loader import ProjectConfig
from openavc.core.project_changes import ApplyOutcome

from tests.test_ui_tools_lookups_pinned import _Devices, _Plugins

#: A project beside a custom theme, ``acme-studio``, that gives every slider a
#: thumb of 80 rem: a slider measured against it says 1120px.
THEMED_ROOM = Path(__file__).parent / "fixtures" / "themed_room" / "project.avc"
BIG_THUMB = "slider thumb is 1120px"
SMALL = {"x": 0, "y": 0, "w": 1, "h": 1}


def _project(*, masters=None, pages=None, theme=True, idle_page=None, macros=()) -> dict:
    settings = {"theme_id": "acme-studio"} if theme else {}
    if idle_page is not None:
        settings["idle_page"] = idle_page
    return {
        "project": {"id": "acme_room", "name": "Acme Room"},
        "devices": [{"id": "amp", "driver": "acme_amp", "name": "Amplifier"}],
        "macros": list(macros),
        "ui": {
            "settings": settings,
            "master_elements": masters if masters is not None else [
                {"id": "m_slide", "type": "slider", "pages": "*",
                 "placements": {"landscape": {"x": 0, "y": 0, "w": 30, "h": 5}}},
                {"id": "m_tiny", "type": "button", "pages": ["main"], "label": "Home",
                 "placements": {"landscape": SMALL}},
                {"id": "m_fine", "type": "button", "pages": "*", "label": "Fine",
                 "placements": {"landscape": {"x": 50, "y": 0, "w": 20, "h": 10}}},
            ],
            "pages": pages if pages is not None else [
                {"id": "main", "name": "Main", "elements": [
                    {"id": "lvl", "type": "slider", "min": 0, "max": 100,
                     "bindings": {"show": {"value": {"key": "device.amp.level"}}}},
                    {"id": "btn", "type": "button", "label": "Go"},
                    {"id": "gone", "type": "button", "label": "Gone",
                     "bindings": {"do": {"press": [{"action": "macro", "macro": "nope"}]}}},
                    {"id": "fill_me", "type": "slider",
                     "bindings": {"show": {"value": {"key": "device.amp.level"}}}},
                    {"id": "cover", "type": "button", "label": "Cover"},
                ], "layouts": [{"id": "landscape", "primary": True, "placements": {
                    "lvl": {"x": 10, "y": 30, "w": 60, "h": 20},
                    "btn": {"x": 10, "y": 60, "w": 20, "h": 15},
                    "gone": {"x": 40, "y": 60, "w": 20, "h": 15},
                    "fill_me": {"x": 10, "y": 80, "w": 60, "h": 15},
                    "cover": {"x": 45, "y": 0, "w": 30, "h": 15},
                }}]},
                {"id": "clean", "name": "Clean", "elements": [
                    {"id": "ok", "type": "button", "label": "OK"},
                ], "layouts": [{"id": "landscape", "primary": True, "placements": {
                    "ok": {"x": 10, "y": 30, "w": 20, "h": 15},
                }}]},
            ],
        },
    }


def _engine(project: dict | None = None):
    engine = MagicMock()
    engine.project = ProjectConfig.model_validate(project or _project())
    engine.project_path = THEMED_ROOM
    engine.plugins = _Plugins()

    async def _apply_edit(mutate):
        new_project = engine.project.model_copy(deep=True)
        mutate(new_project)
        engine.project = new_project
        return ApplyOutcome("1")

    engine.apply_project_edit = AsyncMock(side_effect=_apply_edit)
    return engine


@pytest.fixture(autouse=True)
def _patch_save_project():
    with patch("openavc.core.project_loader.save_project"):
        yield


async def _call(engine, tool: str, payload: dict):
    agent = MagicMock()
    agent.state = MagicMock()
    handler = AIToolHandler(agent, _Devices(), MagicMock(emit=AsyncMock()))
    with patch.object(handler, "_get_engine", return_value=engine):
        return await getattr(handler, f"_{tool}")(payload)


def _master(engine, element_id):
    return next(m for m in engine.project.ui.master_elements if m.id == element_id)


# --- review_ui ---------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["review_ui", "add_master_element", "update_master_element"])
async def test_no_project_is_refused(tool):
    engine = MagicMock()
    engine.project = None
    assert await _call(engine, tool, {"id": "x", "element_id": "x"}) == {
        "error": "No project loaded",
    }
    assert await _call(None, tool, {"id": "x", "element_id": "x"}) == {
        "error": "No project loaded",
    }


@pytest.mark.asyncio
async def test_a_page_that_is_not_there_names_the_pages_that_are():
    assert await _call(_engine(), "review_ui", {"page_id": "nope"}) == {
        "error": "UI page 'nope' not found. The pages are: main, clean",
    }
    empty = _engine(_project(pages=[]))
    assert await _call(empty, "review_ui", {"page_id": "nope"}) == {
        "error": "UI page 'nope' not found. The pages are: (none)",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, {"page_id": ""}, {"page_id": None}])
async def test_the_whole_project_reply_in_full_and_in_order(payload):
    engine = _engine()
    before = engine.project.model_dump(mode="json")
    result = await _call(engine, "review_ui", payload)
    assert list(result) == [
        "pages_checked", "masters_checked", "finding_count", "pages",
        "master_elements", "status", "note",
    ]
    assert result["pages_checked"] == ["main", "clean"]
    assert result["masters_checked"] == 3
    assert list(result["pages"]) == ["main"]
    main = result["pages"]["main"]
    assert any("'nope'" in m for m in main), main
    assert any(m.startswith("lvl: max 100 is above the 6 the driver declares") for m in main), main
    assert any(m.startswith("cover (button) is drawn over the master element m_fine") for m in main), main
    assert any(m.startswith("lvl") and BIG_THUMB in m for m in main), main
    masters = result["master_elements"]
    assert [m.split(" ")[0] for m in masters] == ["m_slide", "m_slide", "m_tiny", "m_tiny"]
    assert BIG_THUMB in masters[0]
    assert result["finding_count"] == len(main) + len(masters)
    assert result["status"] == "findings"
    assert result["note"].startswith("The write landed -- these are warnings")
    # Read-only: the declared range is reported, never filled in.
    assert engine.project.model_dump(mode="json") == before


@pytest.mark.asyncio
async def test_one_page_is_reviewed_without_the_masters():
    result = await _call(_engine(), "review_ui", {"page_id": "main"})
    assert list(result) == [
        "pages_checked", "masters_checked", "finding_count", "pages", "status", "note",
    ]
    assert result["pages_checked"] == ["main"]
    assert result["masters_checked"] == 0
    assert result["finding_count"] == len(result["pages"]["main"])


#: Two pages and a master that hold what a page may not: an id used twice
#: (once on each page, once more as a master), a look's states as a list, an
#: operator nobody knows, a master in a container. Each control has a box and
#: something to draw, so the page review says nothing of its own.
_HELD = _project(
    idle_page="first",
    masters=[{"id": "go", "type": "button", "label": "Go", "pages": "*", "parent": "box",
              "placements": {"landscape": {"x": 80, "y": 80, "w": 15, "h": 15}}}],
    pages=[
        {"id": "first", "name": "First", "elements": [
            {"id": "go", "type": "button", "label": "Go",
             "bindings": {"show": {"look": {"key": "var.on", "states": [{"label": "On"}]},
                                   "visible_when": {"key": "var.mode", "operator": "constructor"}}}},
        ], "layouts": [{"id": "landscape", "primary": True, "placements": {
            "go": {"x": 10, "y": 30, "w": 20, "h": 15}}}]},
        {"id": "second", "name": "Second", "elements": [
            {"id": "go", "type": "button", "label": "Go"},
        ], "layouts": [{"id": "landscape", "primary": True, "placements": {
            "go": {"x": 10, "y": 30, "w": 20, "h": 15}}}]},
    ],
)


@pytest.mark.asyncio
async def test_what_the_pages_hold_that_they_may_not_comes_first_where_it_is():
    result = await _call(_engine(_HELD), "review_ui", {})
    assert result["pages"] == {
        "first": [
            "Element 'go': show.look.states must be an object mapping state values to style props",
            "Element 'go': show.visible_when: operator 'constructor' is not valid, so the panel "
            "reads that condition as false. Use: eq, ne, gt, lt, gte, lte, truthy, falsy",
        ],
        "second": ["Element 'go' already exists on page 'first'"],
    }
    assert result["master_elements"] == [
        "Element 'go' already exists on page 'first'",
        "Master element 'go': a master element is placed on the screen, not inside a container, "
        "so it cannot have a 'parent'.",
    ]
    assert result["finding_count"] == 5
    assert result["status"] == "findings"


@pytest.mark.asyncio
async def test_one_page_named_is_told_of_an_id_another_page_holds_first():
    result = await _call(_engine(_HELD), "review_ui", {"page_id": "second"})
    assert result["pages"] == {"second": ["Element 'go' already exists on page 'first'"]}
    assert "master_elements" not in result
    assert result["finding_count"] == 1


@pytest.mark.asyncio
async def test_two_pages_with_one_id_keep_both_pages_findings():
    pages = [
        {"id": "twin", "name": "One", "elements": [{"id": "a", "type": "label"}]},
        {"id": "twin", "name": "Two", "elements": [{"id": "b", "type": "label"}]},
    ]
    result = await _call(_engine(_project(masters=[], pages=pages)), "review_ui", {})
    said = result["pages"]["twin"]
    assert said[0] == "UI page 'twin' already exists"
    assert any(m.startswith("a (label)") for m in said) and any(m.startswith("b (label)") for m in said)


@pytest.mark.asyncio
async def test_a_clean_page_in_full():
    assert await _call(_engine(), "review_ui", {"page_id": "clean"}) == {
        "pages_checked": ["clean"],
        "masters_checked": 0,
        "finding_count": 0,
        "status": "clean",
        "note": (
            "Nothing to report: every id is used once, every control has a box it fits in, "
            "no two collide, and every binding points at something that exists."
        ),
    }


@pytest.mark.asyncio
async def test_masters_alone_can_make_a_project_dirty():
    engine = _engine(_project(pages=[], idle_page=""))
    result = await _call(engine, "review_ui", {})
    assert list(result) == [
        "pages_checked", "masters_checked", "finding_count", "master_elements",
        "status", "note",
    ]
    assert result["pages_checked"] == []
    # The master review's four, then m_tiny's page 'main', which is gone.
    assert result["finding_count"] == 5
    assert result["master_elements"][-1] == (
        "Master element 'm_tiny' shows on page 'main', which does not exist. The pages are: none."
    )
    assert result["status"] == "findings"
    assert result["note"].startswith("The write landed -- these are warnings")


@pytest.mark.asyncio
async def test_the_master_review_takes_the_projects_theme():
    with_theme = await _call(_engine(), "review_ui", {})
    without = await _call(_engine(_project(theme=False)), "review_ui", {})
    assert BIG_THUMB in with_theme["master_elements"][0]
    assert BIG_THUMB not in without["master_elements"][0]


# --- add_master_element ------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, {"id": ""}, {"id": None}, {"id": 0}])
async def test_a_master_needs_an_id(payload):
    assert await _call(_engine(), "add_master_element", payload) == {
        "error": "Element ID is required",
    }


@pytest.mark.asyncio
async def test_a_new_master_reply_in_full_with_its_grant_and_warnings():
    engine = _engine()
    payload = {
        "id": "m_new", "type": "slider", "pages": "*",
        "placements": {"landscape": {"x": 1.00005, "y": 0, "w": 30, "h": 5},
                       "portrait": {"x": 0, "y": 0, "w": 30.00004, "h": 5}},
        "grant": {"devices": ["amp"]},
    }
    result = await _call(engine, "add_master_element", payload)
    assert list(result) == ["status", "id", "grant", "warnings", "warning_note"]
    assert result["status"] == "created" and result["id"] == "m_new"
    assert result["grant"]["before"] is None
    assert result["grant"]["after"]["devices"] == ["amp"]
    assert any(BIG_THUMB in w for w in result["warnings"])
    stored = _master(engine, "m_new")
    assert stored.placements["landscape"].x == 1.0001
    assert stored.placements["portrait"].w == 30.0
    # The caller's own placements are not rewritten.
    assert payload["placements"]["landscape"]["x"] == 1.00005


@pytest.mark.asyncio
async def test_a_clean_new_master_reply_in_full():
    assert await _call(_engine(), "add_master_element", {
        "id": "m_new", "type": "button", "label": "Fine", "pages": "*",
        "placements": {"landscape": {"x": 50, "y": 50, "w": 20, "h": 10}},
    }) == {"status": "created", "id": "m_new"}


@pytest.mark.asyncio
async def test_an_id_already_in_use_is_refused_after_the_definition():
    engine = _engine()
    assert await _call(engine, "add_master_element", {"id": "btn", "type": "button"}) == {
        "error": "Element 'btn' already exists on page 'main'",
    }
    assert await _call(engine, "add_master_element", {"id": "m_fine", "type": "button"}) == {
        "error": "Master element 'm_fine' already exists",
    }
    retired = await _call(engine, "add_master_element", {
        "id": "btn", "type": "button", "grid_area": "a",
    })
    assert retired["error"].startswith("Master element 'btn': 'grid_area' was removed")
    page_style = await _call(engine, "add_master_element", {
        "id": "m_fine", "type": "button", "placement": SMALL,
    })
    assert page_style["error"].startswith("Master element 'm_fine': use 'placements'")
    bad_bindings = await _call(engine, "add_master_element", {
        "id": "m_fine", "type": "button",
        "bindings": {"do": {"press": [{"action": "nonsense"}]}},
    })
    assert bad_bindings == {"error": "Master element 'm_fine' already exists"}


@pytest.mark.asyncio
@pytest.mark.parametrize("placements", [["landscape"], {"landscape": "x"}, "x"])
async def test_boxes_the_model_refuses_raise(placements):
    engine = _engine()
    with pytest.raises(ValidationError):
        await _call(engine, "add_master_element", {
            "id": "m_new", "type": "button", "placements": placements,
        })
    assert [m.id for m in engine.project.ui.master_elements] == ["m_slide", "m_tiny", "m_fine"]


# --- update_master_element ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, {"element_id": ""}, {"element_id": None}])
async def test_an_update_needs_an_element_id(payload):
    assert await _call(_engine(), "update_master_element", payload) == {
        "error": "element_id is required",
    }


@pytest.mark.asyncio
async def test_an_update_with_nothing_to_change_is_refused():
    engine = _engine()
    before = engine.project.model_dump(mode="json")
    assert await _call(engine, "update_master_element", {"element_id": "m_fine"}) == {
        "error": "No fields to update",
    }
    assert engine.project.model_dump(mode="json") == before


@pytest.mark.asyncio
async def test_an_update_names_what_landed_in_the_order_it_landed():
    engine = _engine()
    result = await _call(engine, "update_master_element", {
        "element_id": "m_slide",
        "label": "Vol",
        "placements": {"portrait": {"x": 0, "y": 0, "w": 30.00004, "h": 5}},
        "bindings": {"do": {"press": {"action": "macro", "macro": "nope"}}},
        "style": {"color": "red"},
        "grant": {"devices": ["amp"]},
    })
    assert list(result) == [
        "status", "element_id", "changed", "grant", "warnings", "warning_note",
    ]
    assert result["changed"] == ["bindings", "placements", "label", "style", "grant"]
    assert result["grant"] == {
        "before": None,
        "after": _master(engine, "m_slide").grant.model_dump(),
    }
    assert any(BIG_THUMB in w for w in result["warnings"])
    stored = _master(engine, "m_slide")
    assert stored.placements["landscape"].w == 30
    assert stored.placements["portrait"].w == 30.0
    assert stored.bindings["do"]["press"] == [{"action": "macro", "macro": "nope"}]


@pytest.mark.asyncio
async def test_a_grant_cleared_is_echoed_both_ways():
    engine = _engine()
    await _call(engine, "update_master_element", {
        "element_id": "m_fine", "grant": {"devices": ["amp"]},
    })
    result = await _call(engine, "update_master_element", {
        "element_id": "m_fine", "grant": None,
    })
    assert result == {
        "status": "updated", "element_id": "m_fine", "changed": ["grant"],
        "grant": {"before": {"devices": ["amp"], "variables": [], "macros": False,
                             "navigate": False},
                  "after": None},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("payload, error", [
    ({"id": "x", "zzz": 1}, "Master element 'm_fine': an id cannot be changed here"),
    ({"zzz": 1, "id": "x"}, "Master element 'm_fine': 'zzz' is not a field on a UI element."),
    ({"label": "a", "grant": "amp"}, "Master element 'm_fine': 'grant' is not shaped right"),
])
async def test_a_plain_field_refusal_is_the_first_in_input_order(payload, error):
    engine = _engine()
    before = engine.project.model_dump(mode="json")
    result = await _call(engine, "update_master_element", {"element_id": "m_fine", **payload})
    assert result["error"].startswith(error), result
    assert engine.project.model_dump(mode="json") == before


@pytest.mark.asyncio
async def test_the_element_door_refuses_an_id_change_too():
    result = await _call(_engine(), "update_ui_element", {"element_id": "btn", "id": "x"})
    assert result == {"error": (
        "Element 'btn': an id cannot be changed here -- delete it and add it "
        "again under the new id."
    )}


#: A project naming a page it does not have outside its pages' controls: the
#: idle page, a master's pages and a macro's page move, inside a branch.
_NAMES_NO_PAGE = _project(
    idle_page="ghost",
    masters=[{"id": "m_nav", "type": "button", "label": "Nav", "pages": ["main", "gone"],
              "placements": {"landscape": {"x": 80, "y": 80, "w": 15, "h": 15}}}],
    macros=[{"id": "evening", "name": "Evening", "steps": [
        {"action": "conditional", "condition": {"key": "var.x", "operator": "truthy"},
         "then_steps": [{"action": "ui.navigate", "page": "lost"}]},
    ]}],
)


@pytest.mark.asyncio
async def test_a_page_the_idle_page_a_master_or_a_macro_names_that_is_not_there_is_reported():
    result = await _call(_engine(_NAMES_NO_PAGE), "review_ui", {})
    assert list(result) == [
        "pages_checked", "masters_checked", "finding_count", "pages", "master_elements",
        "settings", "macros", "status", "note",
    ]
    assert result["settings"] == [
        "The idle page 'ghost' does not exist, so an idle panel returns to 'main' instead. "
        "The pages are: clean, main.",
    ]
    assert result["master_elements"] == [
        "Master element 'm_nav' shows on page 'gone', which does not exist. "
        "The pages are: clean, main.",
    ]
    assert result["macros"] == [
        "Macro 'evening' navigates to page 'lost', which does not exist. The pages are: clean, main.",
    ]
    assert result["finding_count"] == sum(map(len, result["pages"].values())) + 3
    assert result["status"] == "findings"


@pytest.mark.asyncio
async def test_one_page_named_leaves_the_idle_page_and_the_macros_out():
    result = await _call(_engine(_NAMES_NO_PAGE), "review_ui", {"page_id": "clean"})
    assert result == {
        "pages_checked": ["clean"],
        "masters_checked": 0,
        "finding_count": 0,
        "status": "clean",
        "note": (
            "Nothing to report: every id is used once, every control has a box it fits in, "
            "no two collide, and every binding points at something that exists."
        ),
    }
