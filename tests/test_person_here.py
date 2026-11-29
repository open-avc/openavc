"""A page opened through Remote Access says when somebody is at it.

The cloud ends a Remote Access session nobody has used for an hour, and from
its side of the tunnel the page's own traffic (the heartbeat's ping and the
page's pong, the state this system pushes, a screen's refresh timer) looks
like somebody working, so a tab left open never timed out. The panel and the
Programmer now send ``person.here`` on their socket when somebody touches or
types on them, at most once a minute; the cloud counts the idle time from it
for a system that announces the ``person_here`` capability, and this system
takes the message and does nothing with it.

Held here: the contract carries both names, this release announces the
capability, the socket takes the message from a panel and from a Programmer
without an error, the two pages spell the contract's name and the same minute
and inputs, and the panel's watch keeps that minute.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from openavc.api import ws
from openavc.cloud import agent, protocol, wire_tables
from tests import gates

REPO = Path(__file__).resolve().parents[1]
PANEL_MODULE = REPO / "openavc" / "web" / "panel" / "modules" / "person_here.js"
PROGRAMMER_MODULE = REPO / "openavc" / "web" / "programmer" / "src" / "api" / "personWatch.ts"
SIMULATOR_MODULE = REPO / "openavc" / "web" / "simulator" / "src" / "store" / "personHere.ts"


def _entry(vocab: str, value: str) -> wire_tables.Entry:
    (entry,) = [e for e in wire_tables.VOCABULARIES[vocab] if e.value == value]
    return entry


def test_the_contract_carries_the_message_and_the_capability() -> None:
    assert protocol.PERSON_HERE == "person.here"
    assert _entry("tunnel_page_messages", "person.here").since == _entry("capabilities", "person_here").since


def test_this_release_announces_the_capability() -> None:
    assert "person_here" in agent.DEFAULT_CAPABILITIES


@pytest.mark.asyncio
@pytest.mark.parametrize("client_type", ["panel", "programmer"])
async def test_the_socket_takes_it_and_answers_nothing(monkeypatch, client_type) -> None:
    sent = AsyncMock()
    monkeypatch.setattr(ws, "_send_ws", sent)
    monkeypatch.setattr(ws, "get_engine_optional", lambda: None)
    await ws._handle_message(None, {"type": "person.here"}, client_type=client_type)
    sent.assert_not_awaited()


def _constants(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")

    def string(name: str) -> str:
        return re.search(rf"export const {name} = ['\"]([^'\"]+)['\"]", text).group(1)

    inputs = re.search(r"export const PERSON_INPUTS = \[([^\]]*)\]", text).group(1)
    return {
        "message": string("PERSON_HERE"),
        "every_ms": int(re.search(r"export const PERSON_HERE_EVERY_MS = (\d+)", text).group(1)),
        "inputs": re.findall(r"['\"]([a-z]+)['\"]", inputs),
    }


def _framed(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    return re.search(rf"export const {name} = ['\"]([^'\"]+)['\"]", text).group(1)


def test_every_page_spells_the_contracts_name_and_keeps_the_same_minute() -> None:
    panel = _constants(PANEL_MODULE)
    assert _constants(PROGRAMMER_MODULE) == panel
    assert panel["message"] == protocol.PERSON_HERE
    assert panel["every_ms"] == 60_000


def test_the_simulator_takes_the_programmers_watch_rather_than_a_copy() -> None:
    text = SIMULATOR_MODULE.read_text(encoding="utf-8")
    assert 'from "../../../programmer/src/api/personWatch"' in text
    assert "export const" not in text and "addEventListener" not in text


def test_a_framed_panel_and_the_programmer_name_the_same_message() -> None:
    assert _framed(PANEL_MODULE, "PERSON_HERE_TO_BUILDER") == _framed(PROGRAMMER_MODULE, "PERSON_HERE_FROM_PANEL")


_WATCH = """
const { watchForPerson, PERSON_HERE_EVERY_MS } = await import(process.argv[1]);
const listeners = {};
const target = {
    addEventListener: (type, fn) => { (listeners[type] ||= new Set()).add(fn); },
    removeEventListener: (type, fn) => { listeners[type]?.delete(fn); },
};
const fire = (type) => { for (const fn of listeners[type] || []) fn(); };
const clock = { now: 1000000 };
let open = false;
let told = 0;
const watch = watchForPerson(target, () => { if (open) told += 1; return open; }, () => clock.now);
const seen = [];
fire('pointerdown'); seen.push(told);                       // the socket is shut: not told
open = true;
fire('pointerdown'); seen.push(told);                       // told at once
clock.now += PERSON_HERE_EVERY_MS - 1;
fire('keydown'); fire('wheel'); seen.push(told);            // within the minute: not again
clock.now += 1;
fire('wheel'); seen.push(told);                             // the minute is up: told again
fire('pointermove'); fire('mousemove'); seen.push(told);    // a pointer moving is nobody's word
clock.now += PERSON_HERE_EVERY_MS;
watch.seen(); seen.push(told);                              // a person the page saw some other way
watch.seen(); seen.push(told);                              // within the minute: not again
watch.stop();
clock.now += PERSON_HERE_EVERY_MS;
fire('pointerdown'); seen.push(told);                       // stopped
console.log(JSON.stringify(seen));
"""


def test_the_panels_watch_tells_once_a_minute_and_retries_a_note_that_did_not_leave() -> None:
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _WATCH, PANEL_MODULE.as_uri()],
        capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [0, 1, 1, 2, 2, 3, 3, 3]
