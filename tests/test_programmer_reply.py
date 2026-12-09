"""A failure the Programmer reads over REST leaves as its live connection gives it.

The Programmer's WebSocket masks every registered secret and an address's
password in each frame (``core/ws_hub.frame_as``). The same failures are read
over REST when a screen is opened again: a plugin's card and its health, a
trigger's last run, a script's errors, a test run's answer, a file command's
run. ``api/programmer_reply.programmer_reply`` is that door: these hold each
route that reads a kept failure to it, and the door to what it keeps (the
names an entry is found by) and what it leaves alone (a ``Response`` the
route built itself).
"""

from __future__ import annotations

import ast
import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse

from openavc.api import _engine as engine_slot
from openavc.api import plugins as plugins_api
from openavc.api.programmer_reply import programmer_reply, reply_as_programmer
from openavc.core import plugin_outcome
from openavc.main import app
from openavc.utils.log_redaction import REDACTED, get_secret_registry

API = Path(__file__).resolve().parent.parent / "openavc" / "api"

PASSWORD = "Widget-Pass-9931"
# A second login, spelled inside the ids below.
SHORT_KEY = "widget7"
STREAM = "rtsp://acme_operator:Stream-Key-4417@10.0.0.9/live"
SAID = f"Login refused for key {PASSWORD} at {STREAM}"


@pytest.fixture
def registry():
    reg = get_secret_registry()
    reg.clear()
    reg.set_config_secrets("acme_widget", {PASSWORD, SHORT_KEY}, set())
    yield reg
    reg.clear()


def _clear(text: str) -> bool:
    """Whether ``text`` carries none of the secrets above."""
    return PASSWORD not in text and "Stream-Key-4417" not in text


# --- The door ---------------------------------------------------------------------


def test_a_reply_is_masked_at_any_depth(registry):
    reply = {"plugins": [{"plugin_id": "acme_bridge", "error": SAID, "problems": [SAID]}]}

    shown = reply_as_programmer(reply)

    entry = shown["plugins"][0]
    assert _clear(entry["error"]) and REDACTED in entry["error"]
    assert "rtsp://acme_operator:***@10.0.0.9/live" in entry["error"]
    assert _clear(entry["problems"][0])
    assert reply["plugins"][0]["error"] == SAID, "the reply handed in is never changed"


def test_the_names_an_entry_is_found_by_stay_at_any_depth(registry):
    named = f"acme-{SHORT_KEY}-bridge"
    reply = {"triggers": [{"id": named, "trigger_id": named, "macro_id": named,
                           "plugin_id": named, "run_id": named, "device_id": named,
                           "script_id": named, "command": named, "status": "error",
                           "name": named}]}

    entry = reply_as_programmer(reply)["triggers"][0]

    for key in ("id", "trigger_id", "macro_id", "plugin_id", "run_id", "device_id",
                "script_id", "command"):
        assert entry[key] == named, key
    assert entry["name"] == "acme-***-bridge", "a display name is masked like any text"


def test_keys_numbers_and_flags_are_sent_as_they_are(registry):
    when = datetime.datetime(2026, 12, 9, 12, 30)
    reply = {PASSWORD: {"count": 3, "ok": False, "at": when, "none": None}}

    shown = reply_as_programmer(reply)

    assert shown == {PASSWORD: {"count": 3, "ok": False, "at": "2026-12-09T12:30:00", "none": None}}


async def test_a_refusal_s_sentence_is_masked(registry):
    @programmer_reply
    async def refuses() -> dict[str, Any]:
        raise HTTPException(status_code=409, detail=SAID)

    with pytest.raises(HTTPException) as refused:
        await refuses()

    assert refused.value.status_code == 409
    assert _clear(refused.value.detail)


async def test_a_response_the_route_built_is_sent_as_it_is(registry):
    built = PlainTextResponse(SAID)

    @programmer_reply
    async def answers() -> PlainTextResponse:
        return built

    assert await answers() is built


# --- The routes that read a kept failure ----------------------------------------------


class _Ended:
    """How a run ended, as the macro and trigger engines answer it."""

    def __init__(self, answer: dict[str, Any]):
        self._answer = answer

    def answer(self) -> dict[str, Any]:
        return dict(self._answer)


class _Run:
    def __init__(self, fields: dict[str, Any]):
        self._fields = fields

    def to_dict(self) -> dict[str, Any]:
        return dict(self._fields)


class _Plugins:
    def list_plugins(self) -> list[dict[str, Any]]:
        return [{"plugin_id": "acme_bridge", "status": "error", "installed": False, "error": SAID}]

    def get_plugin_info(self, plugin_id: str) -> dict[str, Any]:
        return {"plugin_id": plugin_id, "status": plugin_outcome.LOAD_FAILED, "error": SAID}

    async def get_health(self, plugin_id: str) -> dict[str, Any]:
        return {"status": "error", "message": f"Health check failed: {SAID}"}


class _Triggers:
    def list_triggers(self) -> list[dict[str, Any]]:
        return [{"id": "acme_trigger", "macro_id": "acme_macro", "last_outcome": "failed",
                 "last_error": SAID, "last_reason": {"code": "x", "message": SAID}}]

    async def test_trigger(self, trigger_id: str) -> _Ended:
        return _Ended({"status": "failed", "message": SAID})


class _Macros:
    async def execute_detached(self, macro_id: str) -> _Ended:
        return _Ended({"status": "skipped", "code": "x", "message": SAID})


class _Scripts:
    def get_load_errors(self) -> dict[str, str]:
        return {"acme_script": SAID}

    def get_abandoned_loads(self) -> dict[str, Any]:
        return {}

    def get_runtime_errors(self) -> dict[str, Any]:
        return {"acme_script": {"count": 1, "message": SAID, "traceback": f"Traceback:\n  {SAID}"}}


class _CommandRuns:
    def for_device(self, device_id: str) -> list[_Run]:
        return [_Run({"run_id": "acme_run", "device_id": device_id, "status": "failed",
                      "error": SAID, "result": STREAM})]


@pytest.fixture
def client(registry):
    engine = SimpleNamespace(
        project=SimpleNamespace(plugins={}),
        plugin_loader=_Plugins(),
        triggers=_Triggers(),
        macros=_Macros(),
        scripts=_Scripts(),
        command_runs=_CommandRuns(),
    )
    engine_slot.set_engine(engine)
    plugins_api.set_engine(engine)
    try:
        yield TestClient(app)
    finally:
        engine_slot.set_engine(None)
        plugins_api.set_engine(None)


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/plugins"),
    ("GET", "/api/plugins/acme_bridge"),
    ("GET", "/api/plugins/acme_bridge/health"),
    ("POST", "/api/plugins/acme_bridge/enable"),
    ("GET", "/api/triggers"),
    ("POST", "/api/triggers/acme_trigger_reply/test"),
    ("POST", "/api/macros/acme_macro_reply/execute"),
    ("GET", "/api/scripts/errors"),
    ("GET", "/api/devices/acme_widget/command-runs"),
])
def test_a_screen_opened_again_reads_the_failure_masked(client, method, path):
    answered = client.request(method, path)

    assert answered.status_code < 500, answered.text
    assert _clear(answered.text), answered.text
    assert REDACTED in answered.text


def test_the_ids_a_screen_matches_its_rows_by_are_kept(client):
    triggers = client.get("/api/triggers").json()["triggers"]
    runs = client.get("/api/devices/acme_widget/command-runs").json()["runs"]

    assert (triggers[0]["id"], triggers[0]["macro_id"]) == ("acme_trigger", "acme_macro")
    assert (runs[0]["run_id"], runs[0]["device_id"]) == ("acme_run", "acme_widget")


# --- Every route that reads a kept failure goes through the door -----------------------

# What hands out a kept failure, or a run's or a health check's own words: the
# plugin loader's lists and health, an install's or an update's answer, the
# trigger and macro engines' runs, the script engine's errors and every
# file-command run (``engine.command_runs``).
_FAILURE_READS = frozenset({
    "list_plugins", "get_plugin_info", "get_health", "activate_plugin",
    "install_plugin", "update_plugin", "retry_dependencies", "list_installed_plugins",
    "list_triggers", "test_trigger", "execute_detached",
    "get_load_errors", "get_abandoned_loads", "get_runtime_errors",
})
_RUN_STORE = "command_runs"
_VERBS = {"get", "post", "put", "patch", "delete"}


def _is_route(decorator: ast.expr) -> bool:
    return (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr in _VERBS)


def _reads(call: ast.Call) -> bool:
    """Whether ``call`` hands out a kept failure: a read named above, called
    on its store or imported by name, or anything asked of the run store."""
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in _FAILURE_READS
    if not isinstance(func, ast.Attribute):
        return False
    store = func.value
    return func.attr in _FAILURE_READS or (
        isinstance(store, ast.Attribute) and store.attr == _RUN_STORE)


def _reads_a_failure(node: ast.AST) -> bool:
    return any(isinstance(call, ast.Call) and _reads(call) for call in ast.walk(node))


def _unguarded(source: str) -> list[str]:
    """Each route in ``source`` that reads a kept failure without the door."""
    return [
        f"{node.lineno} {node.name}"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(_is_route(d) for d in node.decorator_list)
        and _reads_a_failure(node)
        and not any(isinstance(d, ast.Name) and d.id == "programmer_reply"
                    for d in node.decorator_list)
    ]


def test_every_route_that_reads_a_kept_failure_goes_through_the_door():
    found = [
        f"{path.relative_to(API.parent)}:{route}"
        for path in sorted(API.rglob("*.py"))
        for route in _unguarded(path.read_text(encoding="utf-8"))
    ]
    assert not found, (
        "these routes read a kept failure without api/programmer_reply's door; "
        f"wrap each in @programmer_reply: {found}"
    )


def test_the_sweep_sees_a_route_without_the_door():
    stray = (
        "@router.get('/acme')\n"
        "async def acme():\n"
        "    return {'runs': [r.to_dict() for r in engine.command_runs.for_device('x')]}\n"
        "@router.get('/acme/health')\n"
        "@programmer_reply\n"
        "async def acme_health():\n"
        "    return await engine.plugin_loader.get_health('x')\n"
    )
    assert _unguarded(stray) == ["2 acme"]
