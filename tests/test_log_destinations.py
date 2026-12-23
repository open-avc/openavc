"""Where each line the server logs goes: the console, the log file, the in-app log.

On a service install something saves the console output, and nothing trims it on
macOS, on Windows or in a container, so it carries warnings and errors only.
The log file, which starts over at a size and keeps a few before it, has the
rest at the level Settings > Logging sets, the web server's request log
included. A device's traffic is held in memory only: none of it reaches either
one at any level.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import io
import logging
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from openavc import restart
from openavc import config as server_config
from openavc.api import request_log, security_log
from openavc.core import simulation
from openavc.updater import platform
from openavc.utils import log_buffer
from openavc.utils import logger as lg

_NAMES = ("uvicorn", "uvicorn.access", "uvicorn.error", "openavc.transport", lg.SIGN_IN_RECORD,
          *lg._THIRD_PARTY_LEVELS)


@pytest.fixture
def loggers_put_back():
    """Every logger a start sets up, as it was before the test."""
    loggers = [logging.getLogger(), *(logging.getLogger(name) for name in _NAMES)]
    before = [(one, one.level, one.propagate, one.handlers[:], one.filters[:]) for one in loggers]
    yield
    for one, level, propagate, handlers, filters in before:
        one.setLevel(level)
        one.propagate = propagate
        one.handlers[:], one.filters[:] = handlers, filters


def _forget_the_last_start(monkeypatch) -> None:
    """The logger module as a process that has not started yet has it."""
    logging.getLogger().handlers[:] = []
    for name in ("_console_handler", "_file_handler", "_console_saved", "_file_problem"):
        monkeypatch.setattr(lg, name, None)
    monkeypatch.setattr(lg, "_configured", False)
    monkeypatch.setattr(lg, "_log_level", logging.INFO)


@pytest.fixture
def start(monkeypatch, tmp_path, loggers_put_back):
    """``start(level=, **env)``: the logging of a server just started at that
    Log level, on a log folder, console and in-app log of its own."""
    for name in ("OPENAVC_SERVICE_MANAGED", "INVOCATION_ID", "OPENAVC_RESTARTING"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(platform, "detect_deployment_type", lambda: platform.DeploymentType.GIT_DEV)
    monkeypatch.setattr(restart.os, "getpid", lambda: 4242)
    monkeypatch.setattr("openavc.system_config.get_log_dir", lambda: tmp_path)
    buffer = log_buffer.LogBuffer()
    monkeypatch.setattr(log_buffer, "get_log_buffer", lambda: buffer)

    def _start(level="info", *, terminal=False, settings=None, **env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        held = {"level": level, "file_enabled": True, **(settings or {})}
        monkeypatch.setattr(
            "openavc.system_config.get_system_config",
            lambda: SimpleNamespace(get=lambda _section, key, default=None: held.get(key, default)),
        )
        console = io.StringIO()
        console.isatty = lambda: terminal
        monkeypatch.setattr(sys, "stdout", console)
        _forget_the_last_start(monkeypatch)
        lg.set_log_level(level)

        def file_text():
            log = tmp_path / "openavc.log"
            return log.read_text(encoding="utf-8") if log.exists() else ""

        return SimpleNamespace(
            console=console.getvalue, file=file_text, held=held,
            in_app=lambda: "\n".join(e["message"] for e in buffer.get_recent(500)),
        )

    yield _start
    if lg._file_handler is not None:
        lg._file_handler.close()


SERVICE = {"OPENAVC_SERVICE_MANAGED": "1"}


def _say(name: str, level: int, message: str) -> None:
    logging.getLogger(name).log(level, message)


# -- the console output ------------------------------------------------------


@pytest.mark.parametrize("level", ["debug", "info"])
def test_a_service_s_console_carries_warnings_and_errors_only(start, level):
    logs = start(level, **SERVICE)
    _say("openavc.core.engine", logging.INFO, "project loaded")
    _say("openavc.core.engine", logging.WARNING, "a plugin did not start")

    assert "project loaded" not in logs.console()
    assert "a plugin did not start" in logs.console()
    assert "project loaded" in logs.file() and "a plugin did not start" in logs.file()


@pytest.mark.parametrize("level, heard", [("debug", True), ("info", True), ("warning", False)])
def test_run_by_hand_the_console_follows_the_log_level(start, level, heard):
    logs = start(level)
    _say("openavc.core.engine", logging.INFO, "project loaded")
    assert ("project loaded" in logs.console()) is heard


def test_appliance_hardware_s_console_is_saved_too(start, monkeypatch):
    monkeypatch.setattr(
        platform, "detect_deployment_type", lambda: platform.DeploymentType.ANDROID_APPLIANCE,
    )
    logs = start()
    _say("openavc.core.engine", logging.INFO, "project loaded")
    assert "project loaded" not in logs.console()


def test_a_restart_s_replacement_writes_its_console_to_a_file(start, monkeypatch):
    """Started by a restart in a run by hand (restart.spawn_replacement), whose
    output goes to restart-child.log. The start clears the variable that says
    so, and the console stays as it was decided."""
    logs = start(OPENAVC_RESTARTING="1")
    monkeypatch.delenv("OPENAVC_RESTARTING")
    assert lg.set_log_level("debug")
    _say("openavc.core.engine", logging.INFO, "project loaded")
    assert "project loaded" not in logs.console()


@pytest.mark.parametrize("env, heard", [
    ({"INVOCATION_ID": "a1"}, True),    # a desktop's terminal is itself a systemd unit
    (SERVICE, False),                   # a container given a terminal still saves its output
])
def test_a_terminal_someone_reads_shows_every_line_unless_a_service_says_otherwise(start, env, heard):
    logs = start(terminal=True, **env)
    _say("openavc.core.engine", logging.INFO, "project loaded")
    assert ("project loaded" in logs.console()) is heard


# -- the log file ------------------------------------------------------------


@pytest.mark.parametrize("level, kept", [
    ("debug", ["detail", "info", "warning", "error"]),
    ("info", ["info", "warning", "error"]),
    ("warning", ["warning", "error"]),
    ("error", ["error"]),
])
def test_the_log_level_sets_the_log_file(start, level, kept):
    logs = start(level, **SERVICE)
    for said, at in (("detail", 10), ("info", 20), ("warning", 30), ("error", 40)):
        _say("openavc.core.macro_engine", at, f"a line of {said}")
    assert [said for said in ("detail", "info", "warning", "error") if f"a line of {said}" in logs.file()] == kept


def test_the_log_level_applies_at_once_in_both_directions(start):
    logs = start("info", **SERVICE)
    _say("openavc.core.macro_engine", logging.DEBUG, "before")
    assert lg.set_log_level("debug")
    _say("openavc.core.macro_engine", logging.DEBUG, "while")
    assert lg.set_log_level("info")
    _say("openavc.core.macro_engine", logging.DEBUG, "after")
    for text in (logs.file(), logs.in_app()):
        assert [w for w in ("before", "while", "after") if w in text] == ["while"]


def test_a_level_that_is_not_one_changes_nothing(start):
    start("info", **SERVICE)
    assert not lg.set_log_level("loud")
    assert lg._log_level == logging.INFO


TRAFFIC = [
    "openavc.transport.tcp",                # what was sent and received
    "openavc.drivers.configurable",         # a YAML driver's commands and replies
    "openavc_driver_acme_widget",           # an installed Python driver's own lines
    "_openavc_driver_validate_acme_widget",  # the same driver while it is checked
    "openavc.core.device_manager",
    "gmqtt.mqtt.handler",                   # a library a connection runs on
]


@pytest.mark.parametrize("env", [SERVICE, {"OPENAVC_RESTARTING": "1"}])
@pytest.mark.parametrize("name", TRAFFIC)
def test_a_device_s_traffic_reaches_neither_one_at_debug(start, name, env):
    logs = start("debug", **env)
    _say(name, logging.DEBUG, "[acme_1] RX 02 41 0d")
    _say(name, logging.INFO, "[acme_1] Connected")

    assert "RX 02 41 0d" not in logs.file() + logs.console()
    assert "[acme_1] Connected" in logs.file()
    assert "RX 02 41 0d" in logs.in_app()


@pytest.mark.parametrize("level", ["info", "warning"])
def test_a_device_s_traffic_is_in_the_in_app_log_at_any_level(start, level):
    logs = start(level, **SERVICE)
    _say("openavc.transport.tcp", logging.DEBUG, "[acme_1] RX 02 41 0d")
    assert "RX 02 41 0d" in logs.in_app()


@pytest.mark.parametrize("name", ["openavc.core.script_api", "openavc_user_scripts.lights"])
def test_a_script_s_debug_line_is_in_the_log_file_at_debug(start, name):
    logs = start("debug", **SERVICE)
    _say(name, logging.DEBUG, "[script] level is 40")
    assert "level is 40" in logs.file()


@pytest.mark.parametrize("level", ["warning", "error"])
def test_a_sign_in_is_recorded_whatever_the_level(start, level):
    logs = start(level, **SERVICE)
    assert security_log.log.name == lg.SIGN_IN_RECORD
    security_log.log.info("Signed in to the Programmer from 10.0.0.9")
    assert "Signed in to the Programmer from 10.0.0.9" in logs.file()
    assert "Signed in" not in logs.console()


def test_a_log_file_that_cannot_be_opened_is_said_on_the_console(start, monkeypatch, tmp_path):
    (tmp_path / "taken").write_text("a file, where the folder would go")
    monkeypatch.setattr("openavc.system_config.get_log_dir", lambda: tmp_path / "taken" / "logs")
    logs = start(**SERVICE)
    lg.say_log_file_problem()
    assert "The log file could not be opened" in logs.console()


def test_nothing_is_said_of_a_log_file_that_opened(start):
    logs = start(**SERVICE)
    lg.say_log_file_problem()
    assert "log file" not in logs.console()


# -- the web server's lines --------------------------------------------------


async def _answer(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"0")]})
    await send({"type": "http.response.body", "body": b""})


async def _requests(config: uvicorn.Config, *paths: str) -> None:
    """Serve ``config`` on a port of its own and ask it for each path."""
    config.app, config.lifespan = _answer, "off"
    sock = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(config)
    server.capture_signals = contextlib.nullcontext
    serving = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        async with httpx.AsyncClient(base_url=base, trust_env=False) as client:
            for path in paths:
                for _ in range(100):
                    try:
                        await client.request("POST" if "/push/" in path else "GET", path)
                        break
                    except httpx.ConnectError:
                        await asyncio.sleep(0.01)
    finally:
        server.should_exit = True
        await serving


@pytest.fixture
def listeners(start, monkeypatch):
    """The server's own listener settings (openavc.main), its side listener
    made after the main one, as a start with HTTPS or Short URLs makes them."""
    from openavc import listen_sockets, main

    def _listeners(level="info", **env):
        logs = start(level, **env)
        request_log.leave_out_routine_requests()
        main_config = main._main_http_config()
        aux = []
        monkeypatch.setattr(server_config, "listen_plan", lambda: None)
        monkeypatch.setattr(listen_sockets, "bind_for_plan", lambda *a, **k: ([], None))
        monkeypatch.setattr(
            listen_sockets, "quiet_server", lambda server: aux.append(server.config) or server,
        )
        serve, _error = main._make_aux_redirect_server(_answer, 80)
        serve.close()
        return logs, main_config, aux[0]

    return _listeners


async def test_the_request_log_is_in_the_log_file_and_not_the_console(listeners):
    logs, config, _aux = listeners(**SERVICE)
    await _requests(config, "/panel?room=1")
    assert '"GET /panel?room=1 HTTP/1.1" 200' in logs.file()
    assert "/panel" not in logs.console()
    assert "/panel" not in logs.in_app()


async def test_a_side_listener_s_requests_are_in_it_too(listeners):
    logs, _config, aux = listeners(**SERVICE)
    await _requests(aux, "/programmer")
    assert '"GET /programmer HTTP/1.1" 200' in logs.file()


async def test_run_by_hand_the_request_log_is_on_the_console_as_well(listeners):
    logs, config, _aux = listeners()
    await _requests(config, "/panel")
    assert '"GET /panel HTTP/1.1" 200' in logs.console()


async def test_above_info_no_request_is_logged(listeners):
    logs, config, _aux = listeners("warning", **SERVICE)
    await _requests(config, "/panel")
    assert "/panel" not in logs.file()


async def test_a_device_s_update_and_an_answered_health_check_are_left_out(listeners):
    logs, config, _aux = listeners(**SERVICE)
    await _requests(
        config, "/api/push/acme_1?level=40", *request_log.ROUTINE_CHECKS, "/api/status",
    )
    text = logs.file()
    assert "/api/push/" not in text
    assert request_log.ROUTINE_CHECKS and not [path for path in request_log.ROUTINE_CHECKS if path in text]
    assert '"GET /api/status HTTP/1.1" 200' in text


@pytest.mark.parametrize("client, status, kept", [
    ("127.0.0.1:52100", 200, False),
    ("::1:52100", 200, False),
    ("127.0.0.1:52100", 503, True),
    ("10.0.0.9:52100", 200, True),
    ("", 200, True),
])
def test_only_this_computer_s_own_answered_health_checks_are_left_out(client, status, kept):
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 0, '%s - "%s %s HTTP/%s" %d',
        (client, "GET", "/api/health", "1.1", status), None,
    )
    assert request_log.LeftOut().filter(record) is kept


def test_the_web_server_s_errors_reach_both(start):
    logs = start(**SERVICE)
    _say("uvicorn.error", logging.INFO, "connection open")
    _say("uvicorn.error", logging.ERROR, "Exception in ASGI application")
    assert "connection open" in logs.file() and "connection open" not in logs.console()
    assert "Exception in ASGI application" in logs.file()
    assert "Exception in ASGI application" in logs.console()


@pytest.mark.parametrize("env", [SERVICE, {}])
def test_the_web_server_s_frames_are_never_written(start, env):
    """At Debug its WebSocket library logs each frame, a panel's state with it."""
    logs = start("debug", **env)
    _say("uvicorn.error", logging.DEBUG, "> TEXT '{\"type\": \"state\"}'")
    assert "TEXT" not in logs.file() + logs.console() + logs.in_app()


def test_file_logging_turned_off_and_on_takes_the_request_log_with_it(start):
    logs = start(**SERVICE)
    logs.held["file_enabled"] = False
    lg.set_file_logging()
    _say("uvicorn.access", logging.INFO, "while off")
    logs.held["file_enabled"] = True
    lg.set_file_logging()
    _say("uvicorn.access", logging.INFO, "back on")
    assert "while off" not in logs.file() and "back on" in logs.file()


def _listeners_made_in(source: Path) -> list[tuple[str, dict[str, str]]]:
    """Where a file makes a uvicorn listener, and the settings it gives it."""
    calls = [node for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
             if isinstance(node, ast.Call) and ast.unparse(node.func) in ("uvicorn.Config", "uvicorn.run")]
    return [(f"{source.name}:{call.lineno}", {k.arg: ast.unparse(k.value) for k in call.keywords})
            for call in calls]


def test_every_listener_leaves_logging_as_the_server_set_it():
    """uvicorn's own logging settings are the process's, not a listener's: one
    listener asking for warnings only stopped the request log of them all."""
    package = Path(lg.__file__).resolve().parents[1]
    sources = [one for one in package.rglob("*.py")
               if not {"web", "simulator"} & set(one.relative_to(package).parts)]
    calls = [call for source in sources for call in _listeners_made_in(source)]
    assert len(calls) >= 4, "the HTTPS, HTTP, side and push listeners"
    for where, given in calls:
        assert given.get("log_config") == "None", where
        assert not {"log_level", "access_log"} & set(given), where


def test_the_simulator_s_ready_line_stays_on_its_error_output():
    """The simulator is a process and a web server of its own, and the server
    reads its error output for the line that says it is ready
    (core/simulation.py). Loading its app loads the logger too, which took the
    line away, so every start waited out the whole time a start is given."""
    said = "import logging; from openavc.simulator.__main__ import server_config; " \
           "server_config('127.0.0.1', 0).load(); logging.getLogger('uvicorn.error').info('Uvicorn running')"
    run = subprocess.run([sys.executable, "-c", said], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert simulation._says_ready(run.stderr)
