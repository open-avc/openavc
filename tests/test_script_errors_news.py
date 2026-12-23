"""The Programmer is told when what is failing in the scripts changes.

The Scripts view asks ``GET /api/scripts/errors`` when it opens. While it stays
open it asks again on one message, ``script.errors.changed``, sent whenever any
of the three records behind that answer changes: a failure while running, a
script that did not load, and a load that was given up on. It is sent past the
event bus, so the bus's chain limit never holds it back and no script hears it.
"""
from __future__ import annotations

import asyncio
import textwrap
import threading

import pytest

from openavc.core import script_failures
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.script_engine import ScriptEngine
from openavc.core.script_errors_news import ERRORS_CHANGED, ScriptErrorsNews
from openavc.core.state_store import StateStore
from openavc.core.ws_hub import BUS_PUSHES, MESSAGE_AUDIENCE, PROGRAMMER


class _Room:
    """A script engine whose news is kept in ``sent``."""

    def __init__(self, folder) -> None:
        self.folder = folder
        (folder / "scripts").mkdir()
        self.sent: list[dict] = []
        self.state, self.events = StateStore(), EventBus()
        self.state.set_event_bus(self.events)
        self.scripts = ScriptEngine(
            self.state, self.events, DeviceManager(self.state, self.events), folder)
        self.scripts.install(ScriptErrorsNews(self._broadcast).changed)

    async def _broadcast(self, message: dict) -> None:
        self.sent.append(message)

    def write(self, script_id: str, code: str) -> dict:
        path = self.folder / "scripts" / f"{script_id}.py"
        path.write_text(textwrap.dedent(code), encoding="utf-8")
        return {"id": script_id, "file": path.name, "enabled": True}

    async def news(self) -> int:
        """How many messages went out since last asked, once the loop has
        had its turns to send them."""
        for _ in range(5):
            await asyncio.sleep(0)
        count, self.sent = len(self.sent), []
        return count


@pytest.fixture
async def room(tmp_path):
    room = _Room(tmp_path)
    yield room
    room.scripts.unload_all()


GOOD = """\
    from openavc import on_event

    @on_event("custom.go")
    async def go(event):
        pass
"""


def test_the_message_reaches_programmers_and_is_no_bus_event():
    assert MESSAGE_AUDIENCE[ERRORS_CHANGED] == {PROGRAMMER}
    assert ERRORS_CHANGED not in BUS_PUSHES


async def test_a_script_that_fails_to_load_is_news_at_any_door(room):
    broken = room.write("broken", "this is not python\n")
    room.scripts.load_scripts([broken])
    assert room.scripts.get_load_errors()
    assert await room.news() == 1

    room.scripts.reload_script(broken)
    assert await room.news() == 1


async def test_a_script_file_that_is_missing_is_news(room):
    room.scripts.load_scripts([{"id": "gone", "file": "gone.py", "enabled": True}])
    assert room.scripts.get_load_errors()
    assert await room.news() == 1


async def test_load_errors_cleared_by_a_project_with_no_scripts_are_news(room):
    room.scripts.load_scripts([room.write("broken", "this is not python\n")])
    await room.news()

    room.scripts.reload_scripts([])
    assert room.scripts.get_load_errors() == {}
    assert await room.news() == 1


async def test_a_handler_that_fails_is_news(room):
    room.scripts.load_scripts([room.write("buttons", """\
        from openavc import on_event

        @on_event("custom.go")
        async def go(event):
            raise KeyError("laptop")
    """)])
    await room.news()

    await room.events.emit("custom.go", {})
    assert room.scripts.get_runtime_errors()["buttons"]["count"] == 1
    assert await room.news() == 1


async def test_an_event_dropped_at_the_chain_limit_is_news(room):
    """The bus would drop a ``script.error`` there too, so none is sent."""
    room.scripts.load_scripts([room.write("loop", GOOD)])
    await room.news()

    script_failures.report_dropped_emit(room.scripts._scripts["loop"], "Event dropped")
    assert room.scripts.get_runtime_errors()["loop"]["error"] == "Event dropped"
    assert await room.news() == 1


async def test_a_failing_script_unloaded_is_news(room):
    room.scripts.load_scripts([room.write("loop", GOOD)])
    script_failures.report_dropped_emit(room.scripts._scripts["loop"], "Event dropped")
    await room.news()

    room.scripts.unload_script("loop")
    assert room.scripts.get_runtime_errors() == {}
    assert await room.news() == 1


async def test_a_load_given_up_on_is_news_and_so_is_its_end(room, tmp_path):
    room.scripts.SCRIPT_LOAD_TIMEOUT = 0.05
    release = tmp_path / "release"
    room.scripts.load_scripts([room.write("slow", f"""\
        import time
        from pathlib import Path

        while not Path({str(release)!r}).exists():
            time.sleep(0.005)
    """)])
    assert room.scripts.get_abandoned_loads()["slow"]["running"] is True
    assert await room.news() == 1

    release.write_text("")
    for _ in range(200):
        if not room.scripts.get_abandoned_loads()["slow"]["running"]:
            break
        await asyncio.sleep(0.01)
    assert room.scripts.get_abandoned_loads()["slow"]["running"] is False
    assert await room.news() == 1

    # Loaded clean at last, which is the end of the load error and of the record.
    room.scripts.reload_script(room.write("slow", GOOD))
    assert room.scripts.get_load_errors() == room.scripts.get_abandoned_loads() == {}
    assert await room.news() == 1


async def test_scripts_that_load_run_and_unload_clean_say_nothing(room):
    """Every start loads the project's scripts: with none failing, before or
    after, an open Programmer has nothing to ask again for."""
    good = room.write("buttons", GOOD)
    room.scripts.load_scripts([good])
    await room.events.emit("custom.go", {})
    room.scripts.reload_script(good)
    room.scripts.reload_scripts([good])
    room.scripts.unload_script("buttons")
    assert await room.news() == 0


async def test_changes_in_one_turn_of_the_loop_are_one_message(room):
    room.scripts.load_scripts([
        room.write(f"broken{n}", "this is not python\n") for n in range(5)])
    assert await room.news() == 1


async def test_a_change_made_on_another_thread_is_sent_from_the_loop(room):
    heard_on: list[threading.Thread] = []

    async def broadcast(message: dict) -> None:
        heard_on.append(threading.current_thread())

    news = ScriptErrorsNews(broadcast)
    await asyncio.to_thread(news.changed)
    await room.news()
    assert heard_on == [threading.current_thread()]


async def test_news_that_cannot_be_sent_is_logged_and_the_next_still_goes(room, caplog):
    sent: list[dict] = []

    async def broadcast(message: dict) -> None:
        if not sent:
            sent.append({})
            raise RuntimeError("socket gone")
        sent.append(message)

    news = ScriptErrorsNews(broadcast)
    news.changed()
    await room.news()
    assert "socket gone" in caplog.text
    news.changed()
    await room.news()
    assert sent == [{}, {"type": ERRORS_CHANGED}]


def test_a_change_with_no_loop_running_is_left_alone():
    """Scripts loaded before the server's loop runs (and in a bare test) have
    nobody to tell; the Scripts view asks for the record when it opens."""
    sent: list[dict] = []

    async def broadcast(message: dict) -> None:
        sent.append(message)

    ScriptErrorsNews(broadcast).changed()
    assert sent == []
