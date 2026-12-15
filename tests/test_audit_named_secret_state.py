"""A status value under a credential's name, in a Device Audit.

Against a loopback fake widget whose replies set a ``session_token`` status
value that nothing registers as a secret and no setting reads through. The
audit shows it as ``***`` wherever it writes it as that status value (the
connect step's status table, its "reported" line, a command's changes, what
changed), by the rule the cloud, the assistant and a problem report mask
state by. The traffic keeps it as the device sent it: that is what a driver
is graded on. Uses an invented device (Acme).
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile

import pytest

from openavc.audit.commands import commands_for
from openavc.audit.driver_choice import DriverChoice
from openavc.audit.listen import start_listen
from openavc.audit.passes import DriverRun
from openavc.audit.report import report_zip
from openavc.audit.session import AuditOptions, AuditSession, AuditTarget
from openavc.audit.setting_reading import shown_status_records, shown_status_value
from openavc.core.device_traffic import get_traffic_recorder
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.registry import _DRIVER_REGISTRY
from openavc.utils.log_redaction import REDACTED, get_secret_registry

TOKEN = "Tok-55aa-9917"
NEW_TOKEN = "Tok-71cc-3304"
# A relay's own token: a channel's value, read by its own property name.
RELAY_TOKEN = "Rly-77ff-5521"

DRIVER = {
    "id": "acme_widget",
    "name": "Acme Widget",
    "manufacturer": "Acme",
    "category": "utility",
    "transport": "tcp",
    "default_config": {"port": 1, "poll_interval": 0.2},
    "state_variables": {
        "session_token": {"type": "string", "label": "Session"},
        "mode": {"type": "enum", "values": ["auto", "manual"], "label": "Mode"},
    },
    "child_entity_types": {
        "relay": {
            "label": "Relay",
            "id_format": {"type": "integer", "min": 1, "max": 4},
            "state_variables": {
                "token": {"type": "string", "label": "Token"},
                "name": {"type": "string", "label": "Name"},
            },
            "instances": {"count": 1, "label": "Relay {id}"},
        },
    },
    "commands": {"renew": {"label": "Renew session", "send": "RENEW\\r"}},
    "polling": {"queries": ["STATUS?\\r"]},
    "responses": [
        {"match": r"TOKEN=(\S+)", "set": {"session_token": "$1"}},
        {"match": r"MODE=(\w+)", "set": {"mode": "$1"}},
        {"match": r"RELAY=(\d) (\S+)",
         "child_set": [{"type": "relay", "id": "$1", "state": {"token": "$2", "name": "Lobby"}}]},
    ],
}

FAST = {"min_seconds": 0.3, "min_cycles": 1, "max_seconds": 5.0, "flush_seconds": 0.05}
WINDOW = {"window_seconds": 0.3, "query_window_seconds": 0.2, "flush_seconds": 0.05}


@pytest.fixture
def driver():
    _DRIVER_REGISTRY["acme_widget"] = create_configurable_driver_class(DRIVER)
    yield
    _DRIVER_REGISTRY.pop("acme_widget", None)
    get_traffic_recorder().clear()
    get_secret_registry().clear()


async def _fake_widget():
    """Reports its session token (and a mode) to every status query, and
    hands out a new token when asked to renew."""
    state = {"token": TOKEN}

    async def handle(reader, writer):
        try:
            while True:
                line = (await reader.readuntil(b"\r")).decode().strip()
                if line == "RENEW":
                    state["token"] = NEW_TOKEN
                writer.write(f"TOKEN={state['token']}\rMODE=auto\rRELAY=1 {RELAY_TOKEN}\r".encode())
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def _until(predicate, timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.02)


async def _connected(port: int, heard: list):
    session = AuditSession("widget1", AuditTarget("127.0.0.1", "127.0.0.1"), AuditOptions())
    session.subscribe(heard.append)
    run = DriverRun(index=0, choice=DriverChoice(
        driver_id="acme_widget", identity={"name": "Acme Widget", "version": "1.0.0"},
    ))
    run.config = {"host": "127.0.0.1", "port": port}
    session.runs.append(run)
    listen = await start_listen(session, run, **FAST)
    await _until(lambda: listen.sandbox.device_state().get("session_token") is not None)
    await asyncio.sleep(0.2)
    return session, run


def _zip_texts(session: AuditSession) -> dict[str, str]:
    _name, data = report_zip(session)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n).decode("utf-8", "replace") for n in zf.namelist()}


def _paths_holding(value, text: str, path: str = "") -> list[str]:
    """Each path in a JSON tree whose string holds ``text``."""
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in _paths_holding(v, text, f"{path}.{k}")]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _paths_holding(v, text, f"{path}[{i}]")]
    return [path] if isinstance(value, str) and text in value else []


def _outside_the_traffic(tree, text: str) -> list[str]:
    """Each place in ``tree`` that holds ``text`` and is not a traffic entry."""
    return [
        p for p in _paths_holding(tree, text)
        if ".traffic" not in p and not p.startswith(".entries")
    ]


def test_a_contract_event_about_a_token_shows_it_masked():
    """A value of the wrong type under a credential's name, as the event
    records it: the value reads ***, its name and what is wrong stay."""
    event = {"kind": "type_mismatch", "detail": {
        "state": "auth_token", "declared": "integer", "value": TOKEN, "problem": "declared integer, got str",
    }}
    shown = shown_status_records(frozenset(), [event])
    assert shown[0]["detail"] == {**event["detail"], "value": REDACTED}


def test_a_status_value_under_a_credential_s_name_is_shown_masked():
    assert shown_status_value(frozenset(), "session_token", TOKEN) == REDACTED
    assert shown_status_value(frozenset(), "username", "operator7") == REDACTED
    assert shown_status_value(frozenset(), "mode", "auto") == "auto"
    assert shown_status_value(frozenset(), "session_token", "") == ""
    assert shown_status_value(frozenset(), "session_token", None) is None


async def test_the_token_is_masked_where_the_audit_writes_it_as_a_status_value(driver):
    heard: list[dict] = []
    server, port = await _fake_widget()
    session, run = await _connected(port, heard)
    try:
        table = run.listen.to_dict()["status_table"]
        values = {v["name"]: v["value"] for v in table["variables"]}
        assert values == {"session_token": REDACTED, "mode": "auto"}
        relay = table["children"]["relay"]["1"]
        assert (relay["token"], relay["name"]) == (REDACTED, "Lobby")
        trial = await _renewed(session, run)
        moved = {m["key"]: (m["first"], m["last"]) for m in trial["moved"]}
        assert moved["session_token"] == (REDACTED, REDACTED)
        await asyncio.sleep(0.2)
        answered = json.loads(json.dumps(session.to_dict()))
    finally:
        await run.stop()
        server.close()

    _only_in_the_traffic(answered, heard)
    assert f"TOKEN={TOKEN}" in " ".join(_received(heard))
    assert f"RELAY=1 {RELAY_TOKEN}" in " ".join(_received(heard))
    _the_report_keeps_it_only_in_the_traffic(_zip_texts(session))


async def _renewed(session, run) -> dict:
    """Send the widget's renew command and wait for its window to close; the
    trial as the wizard shows it."""
    commands = commands_for(session, run, **WINDOW)
    await commands.send("renew", {})
    await _until(lambda: commands.trials and commands.trials[-1].status == "done")
    return commands.to_dict()["trials"][-1]


def _received(heard: list[dict]) -> list[str]:
    """What the wizard was shown the device sending."""
    return [
        entry["text"] for message in heard if message["type"] == "audit.traffic"
        for entry in message["entries"] if entry["direction"] == "rx"
    ]


def _only_in_the_traffic(answered: dict, heard: list[dict]) -> None:
    """The traffic keeps the token, as the device sent it; nothing else the
    session answers or the wizard hears does."""
    for value in (TOKEN, NEW_TOKEN, RELAY_TOKEN):
        outside = _outside_the_traffic(answered, value)
        assert not outside, f"{value!r} is in the session's answer at {outside}"
        reached = [(m["type"], _outside_the_traffic(m, value)) for m in heard]
        assert not [r for r in reached if r[1]], f"{value!r} reached the wizard at {reached}"


def _the_report_keeps_it_only_in_the_traffic(texts: dict[str, str]) -> None:
    report = json.loads(texts["report.json"])
    for value in (TOKEN, NEW_TOKEN, RELAY_TOKEN):
        assert value not in texts["summary.html"]
        outside = _outside_the_traffic(report, value)
        assert not outside, f"{value!r} outside the traffic at {outside}"
        timeline = [line for line in texts["timeline.txt"].splitlines() if value in line]
        # Only the traffic's own lines: what was received, as received.
        assert timeline and all(" rx " in line for line in timeline), timeline
