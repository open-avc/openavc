"""Where a control holds actions: the one walk, and the readers held to it.

``ui_events.action_slots`` hands out every place a control holds actions,
with the interaction that runs each. The dispatch is held to it both ways over
a corpus that puts one marked action in every slot and more in places that
look like slots and are not (an Off action on a release, a second press
action's Long Press, an Off action inside another, a ``do`` list no panel
sends, a destination another with the same value comes before): what a run
reaches is exactly what the walk hands out. Every other reader's own copy of a
slot name is held to the table, so a reader cannot learn a slot the table does
not have.

Every control here is invented. This tests a platform capability.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.core.ui_events import (
    DESTINATION_ROUTE,
    DISPATCHED_INTERACTIONS,
    PRESS_HELD_ACTIONS,
    VALUE_MAP_ENTRIES,
    action_slots,
    find_element,
)
from openavc.ui import page_review
from openavc.ui.page_references import ACTION_SLOTS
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
            "press": [go("own_press", mode="toggle", toggle_key="var.on",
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


def _engine(tmp_path: Path) -> Engine:
    path = tmp_path / "project.avc"
    path.write_text(json.dumps({
        "openavc_version": "0.11.0",
        "project": {"id": "slots", "name": "Slots", "description": ""},
        "devices": [],
        "macros": [],
        "variables": [],
        "ui": {"settings": {}, "pages": [{"id": "main", "name": "Main", "elements": CORPUS, "layouts": []}]},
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


async def _dispatched(engine: Engine, element_id: str) -> set[tuple[str, str]]:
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


#: Every reader that walks a control's actions through ``action_slots``, by
#: what it is: what it reaches, as (interaction, marked action).
READERS = {"the dispatch": _dispatched}

CORPUS_IDS = [el["id"] for el in CORPUS]


@pytest.mark.asyncio
@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("element_id", CORPUS_IDS)
async def test_a_reader_walks_no_slot_the_table_does_not_hold(tmp_path, reader, element_id) -> None:
    engine = _engine(tmp_path)
    reached = await READERS[reader](engine, element_id)
    walked = _walked(find_element(engine.project, element_id))
    assert reached, f"{reader} reached nothing on {element_id}: the corpus no longer exercises it"
    assert reached <= walked, f"{reader} reaches what the table does not hold: {sorted(reached - walked)}"


@pytest.mark.asyncio
@pytest.mark.parametrize("element_id", CORPUS_IDS)
async def test_the_table_holds_only_what_a_run_reaches(tmp_path, element_id) -> None:
    engine = _engine(tmp_path)
    walked = _walked(find_element(engine.project, element_id))
    reached = await _dispatched(engine, element_id)
    assert walked == reached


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
    assert set(page_review._NESTED_ACTION_FIELDS) == set(PRESS_HELD_ACTIONS)
    assert set(_ts_list("NESTED_ACTION_FIELDS")) == set(PRESS_HELD_ACTIONS)
    # They are the press's settings, and each is the action a press mode runs.
    assert set(PRESS_HELD_ACTIONS) <= set(PRESS_SETTING_FIELDS)
    assert set(MODE_ACTION_FIELDS.values()) == set(PRESS_HELD_ACTIONS)
