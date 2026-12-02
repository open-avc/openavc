"""Sub-pages on the server: what checks them, and what switching one sends.

A sub-page is a page of type ``subpage`` that draws only inside a
``subpage_container`` element, shown by ``ui.subpage`` (the one spelling for
the control's action, the macro step and the WS frame). It is no destination:
a Page Nav or a ``ui.navigate`` aimed at one is said as that, by every report.
A switch names two ids of two kinds, a container and a sub-page, and each is
held to its own kind: a regular page named in a switch is the wrong page
picked, not an unknown id.

Every device, page and macro here is invented. This tests a platform capability.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openavc.cloud.ai_tool_handler import AIToolHandler
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.macro_engine import MacroEngine
from openavc.core.macro_validation import validate_macro
from openavc.core.project_loader import ProjectConfig, UIElement, load_project, reads_as
from openavc.core.state_store import StateStore
from openavc.ui.missing_pages import (
    IDLE_PAGE_MISSING,
    MACRO_PAGE_MISSING,
    PageNames,
    missing_pages,
)
from openavc.ui.page_references import reference_findings

PAGES = {"main", "media_sub"}
SUBPAGES = {"media_sub"}
CONTAINERS = {"cam_box"}

SWITCH = {"action": "ui.subpage", "container": "cam_box", "page": "media_sub"}
FRAME = {"type": "ui.subpage", "container_id": "cam_box", "page_id": "media_sub"}


def _press(*actions) -> dict:
    return {"bindings": {"do": {"press": list(actions)}}}


def _ui(main_elements: list | None = None, **ui_extra) -> dict:
    held = [{"id": "cam_box", "type": "subpage_container", "default_page": "media_sub"}]
    return {
        "settings": {},
        "pages": [
            {"id": "main", "name": "Main", "layouts": [],
             "elements": held if main_elements is None else main_elements},
            {"id": "media_sub", "name": "Media", "page_type": "subpage", "elements": []},
        ],
        **ui_extra,
    }


def _project(main_elements: list | None = None, macros: list | None = None, **ui_extra) -> ProjectConfig:
    return ProjectConfig.model_validate({
        "project": {"id": "acme_room", "name": "Acme Room", "description": ""},
        "macros": macros or [],
        "ui": _ui(main_elements, **ui_extra),
    })


def _macro(*steps: dict) -> dict:
    return {"id": "show", "name": "Show", "steps": list(steps), "triggers": []}


# --- What the project file holds ------------------------------------------------


def test_a_container_s_fit_reads_as_fill_unless_it_says_contain() -> None:
    assert reads_as(UIElement, "subpage_fit", "contain") == "contain"
    for written in (None, "", "fill", "cover", "Contain"):
        assert reads_as(UIElement, "subpage_fit", written) == "fill", written


def test_a_container_and_a_switch_step_keep_what_was_written() -> None:
    project = _project(macros=[_macro(SWITCH)])
    box = project.ui.pages[0].elements[0]
    step = project.macros[0].steps[0]
    assert (box.default_page, box.subpage_fit) == ("media_sub", None)
    assert (step.container, step.page) == ("cam_box", "media_sub")
    assert project.ui.pages[1].page_type == "subpage"


# --- The names a move and a switch are held to ----------------------------------


def test_the_names_are_read_from_a_project_s_pages_and_masters() -> None:
    ui = _ui(master_elements=[{"id": "strip", "type": "subpage_container", "pages": "*"}])
    for held in (ui, ProjectConfig.model_validate({"project": {"id": "a", "name": "A"}, "ui": ui}).ui):
        names = PageNames.of(held)
        assert names.pages == PAGES
        assert names.subpages == SUBPAGES
        assert names.containers == {"cam_box", "strip"}
        assert names.destinations == ["main"]


@pytest.mark.parametrize("ui", [
    None, 5, "pages", [], {"pages": 5}, {"pages": [5, None, {"id": 7}, {"id": "a", "elements": "x"}]},
    {"pages": [{"id": "a", "elements": [5, None, {"id": {"x": 1}, "type": "subpage_container"}]}]},
    {"pages": [{"id": "a", "page_type": ["subpage"]}], "master_elements": [None, "m"]},
])
def test_any_json_is_read_without_raising(ui) -> None:
    PageNames.of(ui)
    missing_pages(ui, [{"id": "m", "steps": [{"action": "ui.subpage", "container": {"x": 1}, "page": [1]}]}])


# --- The macro save's log lines -------------------------------------------------


def _warned(caplog, *steps: dict) -> str:
    with caplog.at_level("WARNING", logger="openavc.core.macro_validation"):
        refusal = validate_macro(list(steps), [], _project())
    assert refusal is None
    return " ".join(r.message for r in caplog.records)


def test_a_switch_of_a_real_container_to_a_real_sub_page_is_not_warned(caplog) -> None:
    assert _warned(caplog, SWITCH) == ""


@pytest.mark.parametrize(("step", "said"), [
    pytest.param(
        {**SWITCH, "container": "ghost_box"},
        "Sub-page Container 'ghost_box' not found in project", id="no such container",
    ),
    pytest.param(
        {**SWITCH, "container": "media_sub"},
        "Sub-page Container 'media_sub' not found in project", id="a page named as the container",
    ),
    pytest.param(
        {**SWITCH, "page": "main"}, "page 'main' is not a sub-page in the project", id="a regular page",
    ),
    pytest.param(
        {**SWITCH, "page": "nowhere"}, "page 'nowhere' is not a sub-page in the project", id="no such page",
    ),
    pytest.param(
        {"action": "ui.navigate", "page": "media_sub"},
        "page 'media_sub' is a sub-page, which no page move lands on", id="a move to a sub-page",
    ),
])
def test_a_step_naming_the_wrong_thing_is_warned(caplog, step, said) -> None:
    logged = _warned(caplog, step)
    assert said in logged
    assert "page 'media_sub' not found" not in logged


@pytest.mark.parametrize("step", [
    {"action": "ui.subpage"},
    {"action": "ui.subpage", "container": "cam_box"},
    {"action": "ui.subpage", "page": "media_sub"},
])
def test_a_switch_step_without_both_ids_is_refused(step) -> None:
    refusal = validate_macro([step], [], _project())
    assert refusal is not None
    assert "ui.subpage step requires" in refusal


# --- What a control names -------------------------------------------------------


def _messages(elements: list, **lookups) -> list[str]:
    lookups = {"subpage_ids": SUBPAGES, "container_ids": CONTAINERS, **lookups}
    page = _project(main_elements=elements).ui.pages[0]
    found = reference_findings(page, page_ids=PAGES, device_ids=set(), macro_ids=set(), **lookups)
    assert all(f.kind == "dangling_reference" for f in found)
    return [f.message for f in found]


@pytest.mark.parametrize(("element", "said"), [
    pytest.param(
        {"id": "nav", "type": "page_nav", "target_page": "media_sub"},
        "navigates to page 'media_sub', which is a sub-page. A sub-page is shown in a "
        "Sub-page Container, by a Show Sub-page action.",
        id="a page nav to a sub-page",
    ),
    pytest.param(
        {"id": "btn", "type": "button", **_press({"action": "ui.navigate", "page": "media_sub"})},
        "navigates to page 'media_sub', which is a sub-page.",
        id="a navigate to a sub-page",
    ),
    pytest.param(
        {"id": "btn", "type": "button", **_press({"action": "ui.navigate", "page": "lobby"})},
        "navigates to page 'lobby', which does not exist. The pages are: main.",
        id="the pages a move may name leave the sub-pages out",
    ),
    pytest.param(
        {"id": "btn", "type": "button", **_press({**SWITCH, "container": "ghost_box"})},
        "switches 'ghost_box', which is not a Sub-page Container. The Sub-page Containers are: cam_box.",
        id="no such container",
    ),
    pytest.param(
        {"id": "btn", "type": "button", **_press({**SWITCH, "page": "main"})},
        "shows page 'main', which is not a sub-page. The sub-pages are: media_sub.",
        id="a regular page in a switch",
    ),
    pytest.param(
        {"id": "btn", "type": "button", **_press({**SWITCH, "page": "nowhere"})},
        "shows sub-page 'nowhere', which does not exist. The sub-pages are: media_sub.",
        id="no such sub-page",
    ),
    pytest.param(
        {"id": "btn", "type": "button",
         **_press({"action": "macro", "macro": "", "off_action": {**SWITCH, "page": "nowhere"}})},
        "shows sub-page 'nowhere', which does not exist.",
        id="a switch an action carries",
    ),
    pytest.param(
        {"id": "cam_box", "type": "subpage_container", "default_page": "main"},
        "opens with page 'main', which is not a sub-page. The sub-pages are: media_sub.",
        id="a default that is a regular page",
    ),
    pytest.param(
        {"id": "cam_box", "type": "subpage_container", "default_page": "nowhere"},
        "opens with sub-page 'nowhere', which does not exist. The sub-pages are: media_sub.",
        id="a default that is no page",
    ),
])
def test_a_control_naming_the_wrong_thing_is_said(element, said) -> None:
    messages = _messages([element])
    assert len(messages) == 1 and said in messages[0], messages


def test_a_switch_wrong_twice_is_said_twice() -> None:
    button = {"id": "btn", "type": "button", **_press({**SWITCH, "container": "ghost_box", "page": "main"})}
    messages = _messages([button])
    assert len(messages) == 2
    assert "switches 'ghost_box'" in messages[0]
    assert "shows page 'main'" in messages[1]


def test_a_correct_container_and_switch_say_nothing() -> None:
    elements = [
        {"id": "cam_box", "type": "subpage_container", "default_page": "media_sub"},
        {"id": "empty_box", "type": "subpage_container"},
        {"id": "btn", "type": "button", **_press(SWITCH)},
        {"id": "half", "type": "button", **_press({"action": "ui.subpage", "container": "", "page": ""})},
    ]
    assert _messages(elements) == []


def test_a_caller_that_cannot_list_them_has_no_opinion() -> None:
    elements = [
        {"id": "nav", "type": "page_nav", "target_page": "media_sub"},
        {"id": "btn", "type": "button", **_press({**SWITCH, "container": "ghost_box", "page": "main"})},
        {"id": "cam_box", "type": "subpage_container", "default_page": "main"},
    ]
    assert _messages(elements, subpage_ids=None, container_ids=None) == []


# --- What the project names outside its controls --------------------------------


def test_a_project_that_names_everything_right_reports_nothing() -> None:
    project = _project(macros=[_macro(SWITCH, {"action": "ui.navigate", "page": "main"})], settings={
        "idle_page": "main",
    })
    assert missing_pages(project.ui, project.macros) == []


def test_an_idle_page_that_is_a_sub_page_is_said_with_where_the_panel_goes() -> None:
    project = _project(settings={"idle_page": "media_sub"})
    [said] = missing_pages(project.ui, project.macros)
    assert said.code == IDLE_PAGE_MISSING
    assert said.message == (
        "The idle page 'media_sub' is a sub-page, so an idle panel returns to 'main' instead. "
        "The pages are: main."
    )


def test_a_macro_s_moves_and_switches_are_said_at_their_steps() -> None:
    macro = _macro(
        {"action": "ui.navigate", "page": "media_sub"},
        {"action": "conditional", "condition": {"key": "var.a", "operator": "eq", "value": 1},
         "then_steps": [{**SWITCH, "container": "ghost_box", "page": "main"}],
         "else_steps": [{**SWITCH, "page": "nowhere"}]},
        SWITCH,
    )
    project = _project(macros=[macro])
    for macros in (project.macros, [macro]):
        found = missing_pages(project.ui, macros)
        assert {said.code for said in found} == {MACRO_PAGE_MISSING}
        assert {said.macro for said in found} == {"show"}
        assert [(said.step, said.message) for said in found] == [
            ("steps[0]",
             "Macro 'show' navigates to page 'media_sub', which is a sub-page. A sub-page is shown "
             "in a Sub-page Container, by a Show Sub-page action."),
            ("steps[1].then_steps[0]",
             "Macro 'show' switches 'ghost_box', which is not a Sub-page Container. "
             "The Sub-page Containers are: cam_box."),
            ("steps[1].then_steps[0]",
             "Macro 'show' shows page 'main', which is not a sub-page. The sub-pages are: media_sub."),
            ("steps[1].else_steps[0]",
             "Macro 'show' shows sub-page 'nowhere', which does not exist. The sub-pages are: media_sub."),
        ]


# --- What a switch sends --------------------------------------------------------


class _Events:
    """The events a press emits, as the trigger engine would hear them."""

    def __init__(self) -> None:
        self.emitted: list[tuple] = []

    async def emit(self, name: str, payload: dict | None = None) -> None:
        self.emitted.append((name, payload))


async def _run_press(tmp_path: Path, action: dict) -> tuple[list, list]:
    """Press a button holding ``action``: the (events, frames) the runtime sent."""
    from openavc.core.engine import Engine

    path = tmp_path / "project.avc"
    project = _project(main_elements=[{"id": "btn", "type": "button", **_press(action)}])
    path.write_text(json.dumps(project.model_dump(mode="json", exclude_none=True)), encoding="utf-8")
    engine = Engine(path)
    engine.project = load_project(path)
    engine.events = _Events()
    frames: list = []

    async def _broadcast(message: dict) -> None:
        frames.append(message)

    engine.broadcast_ws = _broadcast  # type: ignore[method-assign]
    await engine.handle_ui_event("press", "btn")
    return engine.events.emitted, frames


async def test_a_press_emits_the_event_and_broadcasts_the_frame(tmp_path) -> None:
    events, frames = await _run_press(tmp_path, SWITCH)
    assert ("ui.subpage.cam_box", {"element_id": "cam_box", "page_id": "media_sub"}) in events
    assert frames == [FRAME]


@pytest.mark.parametrize("action", [
    {"action": "ui.subpage", "container": "cam_box"},
    {"action": "ui.subpage", "page": "media_sub"},
])
async def test_a_press_with_an_id_missing_sends_nothing(tmp_path, action) -> None:
    """As a page move naming no page: the editor marks it Incomplete, and a
    hand-written one does nothing, never half a switch."""
    events, frames = await _run_press(tmp_path, action)
    assert not [name for name, _ in events if name.startswith("ui.subpage.")]
    assert frames == []


def _macro_engine(broadcast) -> tuple[MacroEngine, list]:
    state, events = StateStore(), EventBus()
    devices = DeviceManager(state, events)
    devices.send_command = AsyncMock()
    heard: list = []

    async def _hear(event: str, payload: dict | None) -> None:
        heard.append((event, payload))

    events.on("ui.subpage.*", _hear)
    return MacroEngine(state, events, devices, broadcast_ws=broadcast), heard


async def test_a_macro_step_sends_what_a_press_sends() -> None:
    broadcast = AsyncMock()
    engine, heard = _macro_engine(broadcast)
    engine.load_macros([_macro(SWITCH)])
    await engine.execute("show")
    broadcast.assert_awaited_once_with(FRAME)
    assert heard == [("ui.subpage.cam_box", {"element_id": "cam_box", "page_id": "media_sub"})]


async def test_a_macro_step_with_an_id_missing_sends_nothing() -> None:
    broadcast = AsyncMock()
    engine, heard = _macro_engine(broadcast)
    engine.load_macros([_macro({"action": "ui.subpage", "container": "cam_box"})])
    await engine.execute("show")
    broadcast.assert_not_awaited()
    assert heard == []


# --- The AI's page delete -------------------------------------------------------


class _Devices:
    def get_driver(self, _device_id):
        return None

    def list_devices(self) -> list:
        return []


class _Plugins:
    def get_all_extensions(self) -> dict:
        return {"panel_elements": []}


def _door_engine(project: ProjectConfig):
    engine = MagicMock()
    engine.project = project
    engine.project_path = None
    engine.plugins = _Plugins()
    engine.broadcast_ws = AsyncMock()

    async def _apply_edit(mutate):
        new_project = engine.project.model_copy(deep=True)
        mutate(new_project)
        engine.project = new_project
        return 1

    engine.apply_project_edit = AsyncMock(side_effect=_apply_edit)
    return engine


async def _delete_page(project: ProjectConfig, page_id: str) -> ProjectConfig:
    engine = _door_engine(project)
    agent = MagicMock()
    agent.state = MagicMock()
    handler = AIToolHandler(agent, _Devices(), MagicMock(emit=AsyncMock()))
    with (
        patch("openavc.core.project_loader.save_project"),
        patch.object(handler, "_get_engine", return_value=engine),
    ):
        result = await handler._delete_ui_page({"page_id": page_id})
    assert result["status"] == "deleted", result
    return engine.project


def _two_pages_of_controls() -> ProjectConfig:
    """A page holding a container, and a second page whose controls switch it
    and a container of their own, with a macro that does the same."""
    other = {"action": "ui.subpage", "container": "lobby_box", "page": "media_sub"}
    lobby = {
        "id": "lobby", "name": "Lobby", "layouts": [],
        "elements": [
            {"id": "lobby_box", "type": "subpage_container", "default_page": "media_sub"},
            {"id": "both", "type": "button", **_press(SWITCH, other, {"action": "macro", "macro": "show"})},
            {"id": "carried", "type": "button", **_press({
                "action": "macro", "macro": "show", "mode": "toggle", "off_action": dict(SWITCH),
            })},
        ],
    }
    project = _project(macros=[_macro(SWITCH, other)], settings={"idle_page": "main"})
    project.ui.pages.append(type(project.ui.pages[0]).model_validate(lobby))
    return project


def _press_actions(project: ProjectConfig, page_id: str, element_id: str) -> list:
    page = next(p for p in project.ui.pages if p.id == page_id)
    element = next(e for e in page.elements if e.id == element_id)
    return element.bindings["do"]["press"]


async def test_deleting_a_page_takes_the_switches_of_the_containers_it_held() -> None:
    after = await _delete_page(_two_pages_of_controls(), "main")
    other = {"action": "ui.subpage", "container": "lobby_box", "page": "media_sub"}
    assert _press_actions(after, "lobby", "both") == [other, {"action": "macro", "macro": "show"}]
    assert _press_actions(after, "lobby", "carried") == [{"action": "macro", "macro": "show", "mode": "toggle"}]
    assert [(s.container, s.page) for s in after.macros[0].steps] == [("lobby_box", "media_sub")]
    # The idle page was the page deleted, and no sub-page takes its place.
    assert [p.id for p in after.ui.pages] == ["media_sub", "lobby"]
    assert after.ui.settings.idle_page == "lobby"
    assert missing_pages(after.ui, after.macros) == []


async def test_deleting_a_sub_page_empties_what_showed_it() -> None:
    after = await _delete_page(_two_pages_of_controls(), "media_sub")
    assert _press_actions(after, "lobby", "both") == [{"action": "macro", "macro": "show"}]
    assert _press_actions(after, "lobby", "carried") == [{"action": "macro", "macro": "show", "mode": "toggle"}]
    assert after.macros[0].steps == []
    boxes = {e.id: e.default_page for page in after.ui.pages for e in page.elements if e.type == "subpage_container"}
    assert boxes == {"cam_box": "", "lobby_box": ""}
    assert after.ui.settings.idle_page == "main"


async def test_deleting_another_page_leaves_a_switch_alone() -> None:
    project = _two_pages_of_controls()
    project.ui.pages.append(type(project.ui.pages[0]).model_validate({"id": "spare", "name": "Spare"}))
    project.macros[0].steps[0].container = "ghost_box"
    after = await _delete_page(project, "spare")
    assert _press_actions(after, "lobby", "both")[0] == SWITCH
    assert [(s.container, s.page) for s in after.macros[0].steps] == [
        ("ghost_box", "media_sub"), ("lobby_box", "media_sub"),
    ]
