"""Where a control holds actions: the one walk, and the readers held to it.

``ui_events.action_slots`` hands out every place a control holds actions,
with the interaction that runs each. The dispatch is held to it both ways over
a corpus that puts one marked action in every slot and more in places that
look like slots and are not (an Off action on a release, a second press
action's Long Press, an Off action inside another, a ``do`` list no panel
sends, a destination another with the same value comes before): what a run
reaches is exactly what the walk hands out.

Every reader that asks what a press can do (``READERS``) is held to the walk
through its own door, the corpus written the way that reader sees a marked
action: it reaches nothing the walk does not hold, and exactly what it should
of what the walk does (``EXPECTED``). A reader that asks what still NAMES a
device or a page (``NAMERS``) looks wider, at every place one is written, and
is held the other way: it finds every place the walk holds. Every other
reader's own copy of a slot name is held to the table, so a reader cannot
learn a slot the table does not have.

Every control here is invented. This tests a platform capability.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from openavc.cloud.tools.ui_rewrites import scrub_page_references
from openavc.cloud.tools.ui_simulate import simulate_ui_action
from openavc.core.device_references import find_device_references
from openavc.core.engine import Engine
from openavc.core.press_rule import panel_sends
from openavc.core.project_loader import load_project
from openavc.core.ui_events import (
    DESTINATION_ROUTE,
    DISPATCHED_INTERACTIONS,
    PRESS_HELD_ACTIONS,
    VALUE_MAP_ENTRIES,
    action_slots,
    find_element,
)
from openavc.ui.page_references import ACTION_SLOTS, reference_findings
from openavc.ui.page_review import do_action_findings
from openavc.ui.press_settings import MODE_ACTION_FIELDS, PRESS_SETTING_FIELDS

BINDING_ACTIONS_TS = (
    Path(__file__).resolve().parents[1] / "openavc" / "web" / "programmer" / "src"
    / "components" / "ui-builder" / "bindingActions.ts"
)

#: The values and outputs the corpus maps or routes, each sent with every
#: interaction, plus ones nothing maps or routes.
SENT_VALUES = ("a", "b", "c", "x", "nothing mapped")
SENT_OUTPUTS = (1, 2, 3, 4, 99)


def go(page: str, **more: Any) -> dict[str, Any]:
    """An action that says, in the run's record, which one it was."""
    return {"action": "ui.navigate", "page": page, **more}


def button(element_id: str, do: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"id": element_id, "type": "button", "label": element_id, "bindings": {"do": do}, **more}


CORPUS = [
    button(
        "every_slot",
        {
            "press": [
                go(
                    "press_0", mode="toggle", toggle_key="var.on", toggle_value="on",
                    off_action=go("off_held", off_action=go("decoy_off_inside_off")),
                    hold_action=go("hold_held", hold_action=go("decoy_hold_inside_hold")),
                ),
                go("press_1", off_action=go("decoy_second_off"), hold_action=go("decoy_second_hold")),
            ],
            "release": [go("release_0", off_action=go("decoy_off_on_release"))],
            "change": [{
                "action": "value_map",
                VALUE_MAP_ENTRIES: {
                    "a": go("map_a"),
                    "b": {"action": "value_map", VALUE_MAP_ENTRIES: {"b": go("map_b_b")}},
                    "c": go("map_c", off_action=go("decoy_off_in_map_entry")),
                },
            }],
            "select": [go("select_0")],
            "submit": go("submit_alone"),
            "no_such_interaction": [go("decoy_do_list_no_panel_sends")],
        },
        matrix_config={"destinations": [{"value": 1, DESTINATION_ROUTE: [go("decoy_route_on_a_button")]}]},
    ),
    button(
        "own_lists_first",
        {
            "press": [go("own_press", mode="toggle", toggle_key="var.on", toggle_value="on",
                         off_action=go("decoy_off_behind_own_list"),
                         hold_action=go("decoy_hold_behind_own_list"))],
            "toggle_off": [go("own_toggle_off")],
            "hold": [go("own_hold")],
        },
    ),
    button(
        "empty_hold_list",
        {"press": [go("ehl_press", mode="tap_hold", hold_action=go("ehl_held"))], "hold": []},
    ),
    button(
        "first_holder_wins",
        {"press": [go("fhw_0", mode="toggle", toggle_key="var.on", off_action=None),
                   go("fhw_1", off_action=go("decoy_off_after_an_empty_one"))]},
    ),
    button(
        "settings_alone",
        {"press": [{"mode": "tap_hold", "hold_action": go("sa_held")}, go("sa_tap")]},
    ),
    # A tap carrying an Off and a Long Press action its mode never sends: the
    # server runs them when they arrive, a panel never sends them.
    button(
        "tap_leftovers",
        {"press": [go("tl_tap", off_action=go("tl_off"), hold_action=go("tl_held"))]},
    ),
    {
        "id": "matrix", "type": "matrix", "label": "Matrix",
        "bindings": {"do": {
            "route": [go("mx_route")],
            "audio_route": [go("mx_audio_route")],
            "mute_route": [go("mx_mute_route")],
            "audio_mute_route": [go("mx_audio_mute_route")],
        }},
        "matrix_config": {
            "sources": [{"value": 1}],
            "destinations": [
                {"value": 1, "label": "One", DESTINATION_ROUTE: [go("dest_1")]},
                {"value": 2, "label": "Two"},
                {"value": "1", "label": "One again", DESTINATION_ROUTE: [go("decoy_destination_behind_another")]},
                {"value": 3, "label": "Three", DESTINATION_ROUTE: []},
                {"value": 4, "label": "Four", DESTINATION_ROUTE: [
                    go("dest_4"), {"action": "value_map", VALUE_MAP_ENTRIES: {"x": go("dest_4_x")}},
                ]},
            ],
        },
    },
]


def _marked(value: Any, written: Callable[[str], dict[str, Any]]) -> Any:
    """``value`` with every marked action written as ``written`` writes its
    mark, the rest of the action (its mode, what it holds) kept."""
    if isinstance(value, list):
        return [_marked(item, written) for item in value]
    if not isinstance(value, dict):
        return value
    kept = {key: _marked(item, written) for key, item in value.items()}
    if kept.get("action") != "ui.navigate":
        return kept
    mark = kept.pop("page")
    kept.pop("action")
    return {**written(mark), **kept}


def _engine(tmp_path: Path, written: Callable[[str], dict[str, Any]] | None = None) -> Engine:
    path = tmp_path / "project.avc"
    elements = CORPUS if written is None else _marked(CORPUS, written)
    path.write_text(json.dumps({
        "openavc_version": "0.11.0",
        "project": {"id": "slots", "name": "Slots", "description": ""},
        "devices": [],
        "macros": [],
        "variables": [],
        "ui": {"settings": {}, "pages": [{"id": "main", "name": "Main", "elements": elements, "layouts": []}]},
    }), encoding="utf-8")
    engine = Engine(path)
    engine.project = load_project(engine.project_path)
    return engine


def _walked(element: Any) -> set[tuple[str, str]]:
    """(interaction, marked action) for every marked action the walk hands out."""
    return {
        (slot.interaction, action["page"])
        for slot in action_slots(element)
        for action in slot.actions
        if action.get("action") == "ui.navigate"
    }


async def _dispatched_pairs(engine: Engine, element_id: str) -> set[tuple[str, str]]:
    """(interaction, marked action) for every marked action a run reaches, over
    every interaction, value and output a panel can send."""
    sent = [{}] + [{"value": v} for v in SENT_VALUES] + [
        {"output": o, "value": v} for o in SENT_OUTPUTS for v in SENT_VALUES
    ]
    reached = set()
    for interaction in DISPATCHED_INTERACTIONS:
        for data in sent:
            records = await engine.handle_ui_event(interaction, element_id, dict(data), dry_run=True)
            reached |= {(interaction, r["page"]) for r in records if r["action"] == "ui.navigate"}
    return reached


# --- Each reader through its own door, as the marks it reaches ----------------


def _a_command(mark: str) -> dict[str, Any]:
    return {"action": "device.command", "device": mark, "command": "go"}


async def _dispatched(tmp_path: Path, element_id: str) -> set[str]:
    return {page for _, page in await _dispatched_pairs(_engine(tmp_path), element_id)}


async def _marked_offline(tmp_path: Path, element_id: str) -> set[str]:
    """The devices the served definition says a press commands (``Engine.panel_ui``)."""
    ui = _engine(tmp_path, _a_command).panel_ui()
    element = next(el for el in ui["pages"][0]["elements"] if el["id"] == element_id)
    return {*element.get("action_devices", ()), *element.get("wake_devices", ())}


async def _reviewed(tmp_path: Path, element_id: str) -> set[str]:
    """Each marked action written as an action nothing dispatches, as the page review reports it."""
    element = find_element(_engine(tmp_path, lambda mark: {"action": mark}).project, element_id)
    return {
        finding.key[3] for finding in do_action_findings(element.model_dump())
        if finding.kind == "binding_not_dispatched"
    }


async def _referenced(tmp_path: Path, element_id: str) -> set[str]:
    """Each marked action written as a run of a macro that is not there, as the reference check reports it."""
    project = _engine(tmp_path, lambda mark: {"action": "macro", "macro": mark}).project
    findings = reference_findings(project.ui.pages[0], page_ids={"main"}, device_ids=set(), macro_ids=set())
    return {
        found.group(1) for finding in findings if finding.element_id == element_id
        for found in [re.search(r"runs macro '([^']+)'", finding.message)] if found
    }


async def _simulated(tmp_path: Path, element_id: str) -> set[str]:
    """What the AI's simulated touches reach, with the toggles off and then on."""
    engine = _engine(tmp_path)
    touches = [{"action": a} for a in ("press", "release", "hold")] + [
        {"action": a, "value": v} for a in ("change", "submit") for v in SENT_VALUES
    ]
    reached = set()
    for lit in (None, "on"):
        engine.state.set("var.on", lit)
        for touch in touches:
            result = await simulate_ui_action(
                engine, engine.state, {**touch, "element_id": element_id, "dry_run": True},
            )
            reached |= {r["page"] for r in result.get("dispatched", []) if r["action"] == "ui.navigate"}
    return reached


#: Every reader that asks what a press can do, through its own door: the
#: marks it reaches.
READERS: dict[str, Callable[[Path, str], Awaitable[set[str]]]] = {
    "the dispatch": _dispatched,
    "the panel's action-offline mark": _marked_offline,
    "the page review": _reviewed,
    "the page references": _referenced,
    "the AI's simulated press": _simulated,
}

#: The interactions the AI's simulated press sends, a toggle's Off resolved
#: from a press the way the panel resolves it.
SIMULATED = {"press", "release", "hold", "toggle_off", "change", "submit"}

#: What each reader should reach of what the walk holds, by the element and
#: its walk. The action-offline mark counts only what a panel sends the
#: interaction for, and the AI's simulated press a toggle's Off only when the
#: toggle can be lit.
EXPECTED: dict[str, Callable[[Any, set[tuple[str, str]]], set[str]]] = {
    "the dispatch": lambda element, walked: {page for _, page in walked},
    "the panel's action-offline mark": lambda element, walked: {
        page for interaction, page in walked if panel_sends(element, interaction)
    },
    "the page review": lambda element, walked: {page for _, page in walked},
    "the page references": lambda element, walked: {page for _, page in walked},
    "the AI's simulated press": lambda element, walked: {
        page for interaction, page in walked
        if interaction in SIMULATED and (interaction != "toggle_off" or panel_sends(element, interaction))
    },
}


def _named_device(project: Any, element_id: str, mark: str) -> bool:
    """Whether the delete dialog for device ``mark`` lists the element."""
    return any(ref.where.get("element_id") == element_id for ref in find_device_references(project, mark))


def _navigates_to(value: Any, page: str) -> bool:
    if isinstance(value, list):
        return any(_navigates_to(item, page) for item in value)
    if not isinstance(value, dict):
        return False
    if value.get("action") == "ui.navigate" and value.get("page") == page:
        return True
    return any(_navigates_to(item, page) for item in value.values())


def _named_page(project: Any, element_id: str, mark: str) -> bool:
    """Whether deleting page ``mark`` takes the moves to it off the element."""
    project = copy.deepcopy(project)
    scrub_page_references(project, mark)
    return not _navigates_to(find_element(project, element_id).model_dump(), mark)


#: Every reader that asks what still names a device or a page, by the corpus
#: it reads and whether it names a mark on an element.
NAMERS: dict[str, tuple[Callable[[str], dict[str, Any]] | None, Callable[[Any, str, str], bool]]] = {
    "the device delete dialog": (_a_command, _named_device),
    "a page delete": (None, _named_page),
}

CORPUS_IDS = [el["id"] for el in CORPUS]


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("element_id", CORPUS_IDS)
async def test_a_reader_walks_no_slot_the_table_does_not_hold(tmp_path, reader, element_id) -> None:
    reached = await READERS[reader](tmp_path, element_id)
    element = find_element(_engine(tmp_path).project, element_id)
    walked = _walked(element)
    held = {page for _, page in walked}
    assert reached <= held, f"{reader} reaches what the table does not hold: {sorted(reached - held)}"
    assert reached == EXPECTED[reader](element, walked)


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", READERS)
async def test_the_corpus_exercises_every_reader(tmp_path, reader) -> None:
    project = _engine(tmp_path).project
    expected = {el: EXPECTED[reader](find_element(project, el), _walked(find_element(project, el))) for el in CORPUS_IDS}
    assert sum(1 for marks in expected.values() if marks) >= len(CORPUS_IDS) - 1, expected


@pytest.mark.parametrize("namer", NAMERS)
@pytest.mark.parametrize("element_id", CORPUS_IDS)
def test_a_reader_of_names_finds_every_slot_the_table_holds(tmp_path, namer, element_id) -> None:
    written, names = NAMERS[namer]
    walked = {page for _, page in _walked(find_element(_engine(tmp_path).project, element_id))}
    project = _engine(tmp_path, written).project
    missed = {mark for mark in walked if not names(project, element_id, mark)}
    assert not missed, f"{namer} misses what the table holds: {sorted(missed)}"


@pytest.mark.asyncio
@pytest.mark.parametrize("element_id", CORPUS_IDS)
async def test_the_table_holds_only_what_a_run_reaches(tmp_path, element_id) -> None:
    engine = _engine(tmp_path)
    walked = _walked(find_element(engine.project, element_id))
    reached = await _dispatched_pairs(engine, element_id)
    assert walked == reached


def test_the_offline_mark_leaves_out_what_the_mode_never_sends(tmp_path) -> None:
    """The corpus reaches both sides of ``panel_sends``, so the mark's filter is exercised."""
    project = _engine(tmp_path).project
    left_out = {
        page for el in CORPUS_IDS for interaction, page in _walked(find_element(project, el))
        if not panel_sends(find_element(project, el), interaction)
    }
    assert left_out == {"hold_held", "own_hold", "tl_off", "tl_held"}


@pytest.mark.asyncio
async def test_the_corpus_puts_something_in_every_slot_and_its_decoys_nowhere(tmp_path) -> None:
    engine = _engine(tmp_path)
    slots = [s for el in CORPUS_IDS for s in action_slots(find_element(engine.project, el))]
    assert {s.kind for s in slots} == {"do", *PRESS_HELD_ACTIONS, DESTINATION_ROUTE, VALUE_MAP_ENTRIES}
    assert {s.interaction for s in slots if s.kind == "do"} == set(DISPATCHED_INTERACTIONS)
    marked = {page for el in CORPUS_IDS for _, page in _walked(find_element(engine.project, el))}
    assert not {page for page in marked if page.startswith("decoy_")}


def _slot(element: dict[str, Any], kind: str, interaction: str):
    return next(s for s in action_slots(element) if s.kind == kind and s.interaction == interaction)


def test_a_held_action_names_the_press_action_holding_it() -> None:
    first = {"mode": "tap_hold", "hold_action": go("held")}
    element = button("b", {"press": [first, go("tap")]})
    held = _slot(element, "hold_action", "hold")
    holder, place = held.held_by
    assert (holder.kind, holder.interaction, place) == ("do", "press", 0)
    # The first entry holds the press's settings alone, so it is not one of the press's.
    assert holder.entries == ((1, go("tap")),)


def test_a_map_entry_names_its_value_and_the_action_holding_it() -> None:
    element = button("b", {"select": [go("first"), {"action": "value_map", "map": {"on": go("lit")}}]})
    entry = _slot(element, VALUE_MAP_ENTRIES, "select")
    holder, place = entry.held_by
    assert (entry.key, entry.actions, holder.interaction, place) == ("on", [go("lit")], "select", 1)


def test_a_destination_route_names_its_destination() -> None:
    element = {"id": "m", "type": "matrix", "matrix_config": {"destinations": [
        {"value": "hall", "label": "Hall", "route": [go("to_hall")]},
    ]}}
    route = _slot(element, DESTINATION_ROUTE, "route")
    assert (route.destination["label"], route.actions) == ("Hall", [go("to_hall")])


def test_one_action_written_alone_is_a_list_of_one() -> None:
    element = button("b", {"press": go("alone", off_action=go("off"))})
    assert _slot(element, "do", "press").actions == [go("alone", off_action=go("off"))]
    assert _slot(element, "off_action", "toggle_off").actions == [go("off")]


def test_a_control_with_no_actions_has_no_slots() -> None:
    assert action_slots({"id": "t", "type": "text"}) == []
    assert action_slots(button("b", {"press": [], "release": None})) == []


# --- Each reader's own copy of a slot name -----------------------------------


def _ts_list(name: str) -> tuple[str, ...]:
    source = BINDING_ACTIONS_TS.read_text(encoding="utf-8")
    block = re.search(rf"export const {name} = \[(.*?)\] as const;", source, re.S)
    assert block, f"bindingActions.ts no longer declares {name}: teach this test where it went"
    return tuple(re.findall(r'"([\w_]+)"', block.group(1)))


def test_the_interactions_the_builder_authors_are_the_ones_dispatched_less_toggle_off() -> None:
    authored = set(DISPATCHED_INTERACTIONS) - {"toggle_off"}
    assert set(ACTION_SLOTS) == authored
    assert set(_ts_list("ACTION_SLOTS")) == authored


def test_the_held_action_fields_every_reader_names_are_the_tables() -> None:
    assert set(_ts_list("NESTED_ACTION_FIELDS")) == set(PRESS_HELD_ACTIONS)
    # They are the press's settings, and each is the action a press mode runs.
    assert set(PRESS_HELD_ACTIONS) <= set(PRESS_SETTING_FIELDS)
    assert set(MODE_ACTION_FIELDS.values()) == set(PRESS_HELD_ACTIONS)
