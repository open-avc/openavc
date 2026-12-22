"""A client that connects while a macro runs is told which macros are running.

Every other word about a run is a frame sent as it happens (``macro.started``,
``macro.progress``, its end), so a panel that loads, reloads or reconnects
partway through one heard nothing until the run's next step, and never that it
had started: its buttons read idle, and a press started a second run beside
the first. One ``macro.running`` for each macro in flight is sent as the client
connects, after the state and the page.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from openavc.api import ws as ws_api
from openavc.core.event_bus import EventBus
from openavc.core.macro_runs_in_flight import RunsInFlight
from openavc.core.state_store import StateStore
from openavc.core.ws_hub import PANEL, WSHub

STARTED = {"type": "macro.started", "macro_id": "warm_up", "name": "Warm Up", "total_steps": 3}
STEP = {
    "type": "macro.progress", "macro_id": "warm_up", "step_index": 1, "total_steps": 3,
    "step_path": [1], "action": "delay", "description": "Waiting for the lamp", "status": "running",
}
ENDED = {"type": "macro.completed", "macro_id": "warm_up", "name": "Warm Up", "outcome": "completed"}


def _always(_macro_id: str) -> bool:
    return True


def _record(*frames: dict) -> RunsInFlight:
    runs = RunsInFlight()
    for frame in frames:
        runs.take(frame)
    return runs


# --- What the record holds ----------------------------------------------------


def test_a_run_that_has_not_reported_a_step_is_on_its_first():
    assert _record(STARTED).frames(_always) == [{
        "type": "macro.running", "macro_id": "warm_up", "name": "Warm Up", "count": 1,
        "step_index": 0, "total_steps": 3,
    }]


def test_a_run_is_on_the_step_it_last_named():
    assert _record(STARTED, STEP).frames(_always) == [{
        "type": "macro.running", "macro_id": "warm_up", "name": "Warm Up", "count": 1, "step_index": 1, "total_steps": 3,
        "step_path": [1], "action": "delay", "description": "Waiting for the lamp",
    }]


@pytest.mark.parametrize("told", [
    {"status": "waiting", "action": "wait_until", "condition_key": "var.a"},
    {"status": "skipped", "action": "help.request", "code": "help_cooldown"},
    {"status": "evaluated", "action": "conditional", "branch": "then"},
])
def test_a_word_about_a_step_does_not_move_the_run_off_it(told):
    runs = _record(STARTED, STEP, {"type": "macro.progress", "macro_id": "warm_up", **told})
    assert runs.frames(_always) == _record(STARTED, STEP).frames(_always)


@pytest.mark.parametrize("ending", ["macro.completed", "macro.error", "macro.cancelled"])
def test_every_way_a_run_ends_takes_it_away(ending):
    runs = _record(STARTED, STEP, {**ENDED, "type": ending})
    assert runs.frames(_always) == []


def test_overlapping_runs_of_one_macro_are_counted():
    runs = _record(STARTED, STARTED, STEP)
    assert [run["count"] for run in runs.frames(_always)] == [2]
    runs.take(ENDED)
    assert [run["count"] for run in runs.frames(_always)] == [1]
    runs.take(ENDED)
    assert runs.frames(_always) == []


def test_an_end_nobody_saw_start_leaves_the_next_run_counted_once():
    runs = _record(ENDED, STARTED)
    assert [run["count"] for run in runs.frames(_always)] == [1]


def test_a_run_the_macro_engine_no_longer_has_is_not_told():
    """A run whose end was never announced must not mark its buttons busy, and
    refuse their presses, on every panel that connects from then on."""
    assert _record(STARTED, STEP).frames(lambda _macro_id: False) == []


# --- What a connecting client is sent -----------------------------------------


class _Socket:
    """One client's socket: what it was sent, and something to do as the state
    snapshot goes out. Its first read is the disconnect."""

    def __init__(self, during_snapshot=None):
        self.sent: list[dict] = []
        self._during_snapshot = during_snapshot
        self.scope = {"type": "websocket", "headers": [], "client": ("127.0.0.1", 1)}

    async def accept(self, subprotocol=None):
        pass

    async def send_json(self, message):
        self.sent.append(message)
        if message["type"] == "state.snapshot" and self._during_snapshot:
            await self._during_snapshot()

    async def send_text(self, text):
        self.sent.append(json.loads(text))

    async def receive_text(self):
        for _ in range(5):
            await asyncio.sleep(0)
        raise ws_api.WebSocketDisconnect(1000)

    def types(self) -> list[str]:
        return [message["type"] for message in self.sent]


def _engine(running: set[str]) -> SimpleNamespace:
    from openavc.core.engine import Engine

    state = StateStore()
    engine = SimpleNamespace(
        ws=WSHub(state), state=state, events=EventBus(), project=object(),
        panel_peer_keys=None, panel_devices=None,
        macros=SimpleNamespace(is_macro_running=lambda macro_id: macro_id in running),
        panel_definition_frame=lambda: {"type": "ui.definition", "ui": {}},
    )
    engine.macro_runs_frames = lambda: Engine.macro_runs_frames(engine)
    return engine


async def _connect(engine, socket) -> None:
    with patch.object(ws_api, "get_engine_optional", lambda: engine):
        await ws_api._run_ws_connection(socket, {}, {}, PANEL)


async def test_a_client_that_connects_mid_run_is_told_the_run_after_the_page():
    engine = _engine({"warm_up"})
    await engine.ws.broadcast(STARTED)
    await engine.ws.broadcast(STEP)
    socket = _Socket()
    await _connect(engine, socket)
    assert socket.types() == ["state.snapshot", "ui.definition", "macro.running"]
    run = socket.sent[2]
    assert (run["macro_id"], run["count"], run["description"]) == ("warm_up", 1, "Waiting for the lamp")


async def test_a_client_that_connects_with_nothing_running_is_sent_the_state_and_the_page():
    socket = _Socket()
    await _connect(_engine(set()), socket)
    assert socket.types() == ["state.snapshot", "ui.definition"]


async def test_a_macro_spelled_like_a_password_keeps_its_name():
    """A client finds the macro's buttons by ``macro_id``, so it is never
    masked; the step's own words still are."""
    from openavc.utils.log_redaction import get_secret_registry

    engine = _engine({"warm_up"})
    await engine.ws.broadcast(STARTED)
    await engine.ws.broadcast({**STEP, "description": "Sending warm_up to the lamp"})
    get_secret_registry().add_runtime_secret("acme_widget", "warm_up")
    socket = _Socket()
    try:
        await _connect(engine, socket)
    finally:
        get_secret_registry().forget("acme_widget")
    assert socket.sent[2]["macro_id"] == "warm_up"
    assert "warm_up" not in socket.sent[2]["description"]


async def test_a_run_that_starts_while_the_client_connects_is_told_once():
    """Its ``macro.started`` waits for the client and is sent after, so the
    list must not have counted it already: counted twice, its one end would
    leave the button busy for good."""
    running: set[str] = set()
    engine = _engine(running)

    async def start():
        running.add("warm_up")
        await engine.ws.broadcast(STARTED)

    socket = _Socket(during_snapshot=start)
    await _connect(engine, socket)
    assert socket.types() == ["state.snapshot", "ui.definition", "macro.started"]


async def test_a_run_that_ends_while_the_client_connects_is_told_and_then_ended():
    running = {"warm_up"}
    engine = _engine(running)
    await engine.ws.broadcast(STARTED)

    async def end():
        running.clear()
        await engine.ws.broadcast(ENDED)

    socket = _Socket(during_snapshot=end)
    await _connect(engine, socket)
    assert socket.types() == [
        "state.snapshot", "ui.definition", "macro.running", "macro.completed",
    ]
