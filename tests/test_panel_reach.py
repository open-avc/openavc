"""Which panels a Go to Page and a Show Sub-page move.

Through the real panel socket, on a claimed instance with two approved panels
(Lobby and Stage) and the system's own screen, which is let in without
approval: a control's action and a macro step each say which panels move
(``panels``): every one (the default, also when the field is absent), the
panel that was pressed, or the panels named (``panel_names``), the system's own
screen by its own entry. A name matches as the Dashboard's Panels list shows
it, whatever its case or the spaces around it. A macro started by a press
moves the panel that was pressed, through a Run Macro step too; one started
any other way moves none of them for "the panel that was pressed".
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.core.panel_reach import OWN_SCREEN
from openavc.core.project_loader import ProjectConfig
from tests.panel_access_helpers import (
    TEST_PROJECT,
    approve_a_device,
    cookie_header,
    lan_client,
    loopback_client,
)

PING = "main"
MOVED = "other"


def _button(element_id: str, action: dict[str, Any]) -> dict[str, Any]:
    return {"id": element_id, "type": "button", "label": element_id,
            "bindings": {"do": {"press": [action]}}}


def _project(*buttons: dict[str, Any]) -> ProjectConfig:
    document = {**TEST_PROJECT, "ui": {**TEST_PROJECT["ui"], "pages": [
        {**TEST_PROJECT["ui"]["pages"][0], "elements": list(buttons)},
        {"id": MOVED, "name": "Other", "grid": {"columns": 12, "rows": 8}, "elements": [
            {"id": "tabs", "type": "subpage_container", "pages": []},
        ]},
    ]}}
    return ProjectConfig.model_validate(document)


def _go(**target: Any) -> dict[str, Any]:
    return {"action": "ui.navigate", "page": MOVED, **target}


def _handshake(sock) -> None:
    assert sock.receive_json()["type"] == "state.snapshot"
    assert sock.receive_json()["type"] == "ui.definition"


def _moves(sock) -> list[str]:
    """The page moves this socket was sent before the answer to a round trip
    of its own (a page nav's ``ui.page``, answered to it alone)."""
    sock.send_json({"type": "ui.page", "page_id": PING})
    moved: list[str] = []
    while True:
        msg = sock.receive_json()
        if msg.get("type") == "ui.navigate":
            if msg.get("page_id") == PING:
                return moved
            moved.append(msg["page_id"])
        elif msg.get("type") == "ui.subpage":
            moved.append(f"{msg['container_id']}:{msg['page_id']}")


@pytest.fixture
def panels(claimed_engine, access_mode):
    """Lobby, Stage and the system's own screen, connected, in that order."""
    access_mode("approved")
    lobby_client, stage_client = lan_client(), lan_client()
    lobby = approve_a_device(lobby_client, claimed_engine, name="Lobby")
    stage = approve_a_device(stage_client, claimed_engine, name="Stage")
    with lobby_client.websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, lobby)) as a, \
            stage_client.websocket_connect("/ws?client=panel", headers=cookie_header(claimed_engine, stage)) as b, \
            loopback_client().websocket_connect("/ws?client=panel") as c:
        for sock in (a, b, c):
            _handshake(sock)
        yield claimed_engine, (a, b, c)


def _press(engine, socks, presser: int, *buttons: dict[str, Any]) -> list[list[str]]:
    engine.project = _project(*buttons)
    socks[presser].send_json({"type": "ui.press", "element_id": buttons[0]["id"]})
    return [_moves(sock) for sock in socks]


@pytest.mark.parametrize(("target", "moved"), [
    ({}, [[MOVED], [MOVED], [MOVED]]),
    ({"panels": "all"}, [[MOVED], [MOVED], [MOVED]]),
    ({"panels": "pressed"}, [[MOVED], [], []]),
    ({"panels": "named", "panel_names": ["Stage"]}, [[], [MOVED], []]),
    ({"panels": "named", "panel_names": ["  stage "]}, [[], [MOVED], []]),
    ({"panels": "named", "panel_names": ["Lobby", OWN_SCREEN]}, [[MOVED], [], [MOVED]]),
    ({"panels": "named", "panel_names": ["Nobody"]}, [[], [], []]),
    ({"panels": "named"}, [[], [], []]),
    ({"panels": "a word from a later release"}, [[MOVED], [MOVED], [MOVED]]),
])
def test_a_controls_go_to_page_moves_the_panels_it_names(panels, target, moved):
    engine, socks = panels
    assert _press(engine, socks, 0, _button("go", _go(**target))) == moved


def test_the_pressed_panel_is_the_one_whose_control_was_pressed(panels):
    engine, socks = panels
    assert _press(engine, socks, 1, _button("go", _go(panels="pressed"))) == [[], [MOVED], []]
    assert _press(engine, socks, 2, _button("go", _go(panels="pressed"))) == [[], [], [MOVED]]


def test_a_show_sub_page_takes_the_same_choice(panels):
    engine, socks = panels
    switch = {"action": "ui.subpage", "container": "tabs", "page": "p2", "panels": "named",
              "panel_names": ["Stage"]}
    assert _press(engine, socks, 0, _button("go", switch)) == [[], ["tabs:p2"], []]


def _macros(engine, *macros: dict[str, Any]) -> None:
    engine.macros.load_macros(list(macros))


def test_a_macro_started_by_a_press_moves_the_pressed_panel_through_run_macro(panels):
    engine, socks = panels
    _macros(
        engine,
        {"id": "show", "name": "Show", "steps": [
            {"action": "ui.navigate", "page": MOVED, "panels": "pressed"}]},
        {"id": "outer", "name": "Outer", "steps": [{"action": "macro", "macro": "show"}]},
    )
    engine.project = _project(_button("run", {"action": "macro", "macro": "outer"}))
    socks[1].send_json({"type": "ui.press", "element_id": "run"})
    # The macro runs after the press is answered: wait for its move first.
    assert _moved_within(socks[1]) == [MOVED]
    assert [_moves(socks[0]), _moves(socks[2])] == [[], []]


def _moved_within(sock, rounds: int = 100) -> list[str]:
    """The page moves this socket is sent within ``rounds`` round trips."""
    for _ in range(rounds):
        moved = _moves(sock)
        if moved:
            return moved
    return []


@pytest.mark.asyncio
async def test_a_macro_started_otherwise_moves_no_panel_for_the_pressed_one(tmp_path):
    """A schedule, a trigger or a script has no panel that was pressed."""
    from openavc.core.macro_engine import MacroEngine
    from openavc.core.event_bus import EventBus
    from openavc.core.state_store import StateStore

    moves: list[tuple[str, Any]] = []

    async def move(message, choice, origin):
        moves.append((choice.target, origin))
        return 0

    engine = MacroEngine(StateStore(), EventBus(), devices=None, move_panels=move)
    engine.load_macros([{"id": "show", "name": "Show", "steps": [
        {"action": "ui.navigate", "page": MOVED, "panels": "pressed"}]}])
    assert await engine.execute("show") == "completed"
    assert moves == [("pressed", None)]


class _Hub:
    """The hub as ``core/panel_reach`` reads it: the connections it holds,
    each with how the panel gate let it in."""

    def __init__(self, *connections: tuple[str, str, str | None]) -> None:
        self._held = list(connections)

    def holds(self, conn) -> bool:
        return any(held == conn for held, _, _ in self._held)

    def connections(self):
        return list(self._held)


def test_a_pressed_panel_that_reconnected_is_reached_on_its_new_connection():
    from openavc.core.panel_reach import PRESSED, PanelChoice, PanelOrigin, PanelReach

    def reach(hub, origin):
        return PanelReach(hub, None).reach(PanelChoice(PRESSED), origin)

    hub = _Hub(("lobby-again", "device", "lobby-id"), ("stage", "device", "stage-id"), ("screen", "console", None))
    assert reach(hub, PanelOrigin("lobby-gone", "lobby-id")) == ["lobby-again"]
    assert reach(hub, PanelOrigin("screen-gone", None, console=True)) == ["screen"]
    # A panel let in some other way is gone with its connection.
    assert reach(hub, PanelOrigin("open-gone")) == []
    # While its connection is open, that connection alone: two browsers on the
    # system itself are both its own screen.
    hub = _Hub(("screen-a", "console", None), ("screen-b", "console", None))
    assert reach(hub, PanelOrigin("screen-a", None, console=True)) == ["screen-a"]
