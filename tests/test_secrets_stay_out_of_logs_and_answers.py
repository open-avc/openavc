"""A login that reaches a log line or an assistant's answer by a way that is
not its own setting.

Four ways one used to: typed into a device's address
(``admin:secret@10.0.0.5``), which an HTTP device dials with; read back by a
driver as a number, a PIN; quoted by what refused it, a project file's models
or a device; and written by the web server's own loggers, which keep their own
handlers.

Product-agnostic: an invented device (``acme_widget``) and synthetic values.
"""

from __future__ import annotations

import json
import logging
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from openavc.api.plugin_ext import install_server_log_redaction
from openavc.cloud.state_relay import cloud_state_value
from openavc.cloud.tools.device_tools import DeviceToolsMixin
from openavc.cloud.tools.macro_tools import MacroToolsMixin
from openavc.cloud.tools.system_tools import SystemToolsMixin
from openavc.cloud.tools.ui_simulate import _shown_record
from openavc.core.project_loader import ProjectConfig
from openavc.utils.log_redaction import (
    REDACTED,
    collect_secret_values,
    get_secret_registry,
    register_config_secrets,
)
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import state_value_as
from openavc.utils.typed_login import mask_typed_login

PASSWORD = "Lobby-7731"


@pytest.fixture(autouse=True)
def _clean_registry():
    get_secret_registry().clear()
    yield
    get_secret_registry().clear()


# --- A login typed into the address ---------------------------------------------------


@pytest.mark.parametrize(("config", "found"), [
    ({"host": f"admin:{PASSWORD}@10.0.0.5"}, {PASSWORD}),
    ({"host": f"http://admin:{PASSWORD}@cam.local"}, {PASSWORD}),
    ({"host": "admin:p@ss/word@10.0.0.5"}, {"p@ss/word"}),
    ({"stream": f"rtsp://op:{PASSWORD}@10.0.0.5/live"}, {PASSWORD}),
    ({"host": "10.0.0.5"}, set()),
    ({"host": "10.0.0.5:8080"}, set()),
    ({"host": "fe80::1"}, set()),
    ({"host": "admin@10.0.0.5"}, set()),
    # Not an address: a label that holds the same characters.
    ({"label": "note: ask front desk @ 9"}, set()),
])
def test_the_password_in_an_address_is_one_of_the_device_s_secrets(config, found):
    assert collect_secret_values(config) == found


def test_an_http_device_s_log_lines_do_not_show_it():
    from openavc.transport.http_client import HTTPClientTransport
    from openavc.utils.log_redaction import SecretRedactionFilter

    register_config_secrets("acme_widget", {"host": f"admin:{PASSWORD}@10.0.0.5"}, None)
    client = HTTPClientTransport(base_url=f"http://admin:{PASSWORD}@10.0.0.5:80")
    record = logging.LogRecord(
        "openavc.transport.http_client", logging.INFO, __file__, 0,
        f"HTTP client opened: {client.base_url}", None, None,
    )
    SecretRedactionFilter().filter(record)
    assert record.getMessage() == f"HTTP client opened: http://admin:{REDACTED}@10.0.0.5:80"


@pytest.mark.parametrize(("host", "shown"), [
    (f"admin:{PASSWORD}@10.0.0.5", "admin:***@10.0.0.5"),
    ("10.0.0.5:8080", "10.0.0.5:8080"),
])
def test_the_username_and_the_address_stay_readable(host, shown):
    assert mask_typed_login(host) == shown


class _Tools(DeviceToolsMixin, MacroToolsMixin, SystemToolsMixin):
    def __init__(self, engine=None, devices=None):
        self._engine, self._devices = engine, devices
        self._events = SimpleNamespace(emit=AsyncMock())

    def _get_engine(self):
        return self._engine


async def test_the_assistant_is_given_the_address_without_the_password():
    host = f"admin:{PASSWORD}@10.0.0.5"
    register_config_secrets("acme_widget", {"host": host}, None)
    listed = {
        "id": "acme_widget", "connection": {"host": host, "port": 80},
        "actions": [{"url": f"http://{host}/"}],
    }
    devices = MagicMock()
    devices.list_devices.return_value = [listed]
    devices.get_device_info.return_value = {**listed, "state": {}, "commands": {}}
    tools = _Tools(devices=devices)
    answers = [await tools._list_devices({}), await tools._get_device_info({"device_id": "acme_widget"})]
    assert PASSWORD not in json.dumps(answers)
    assert answers[0][0]["connection"] == {"host": f"admin:{REDACTED}@10.0.0.5", "port": 80}
    # The device manager's own record is left as it is.
    assert listed["connection"]["host"] == host


# --- A secret read back as a number ---------------------------------------------------


@pytest.mark.parametrize(("key", "value", "shown"), [
    ("device.acme_widget.pin", 482913, REDACTED),
    # Under a name nothing would guess, registered from the setting it reads.
    ("device.acme_widget.door_code", 775521, REDACTED),
    ("device.acme_widget.level", 775522, 775522),
    ("device.acme_widget.has_password", True, True),
    ("device.acme_widget.level", 0, 0),
])
def test_a_number_leaves_for_the_cloud_only_when_it_is_no_secret(key, value, shown):
    get_secret_registry().add_runtime_secret("acme_widget", "775521")
    assert cloud_state_value(key, value) == shown
    assert state_value_as(Exit.DRIVER_STATE, key, value) == value


# --- What a refusal quotes --------------------------------------------------------------


def test_a_project_refused_by_its_models_is_not_quoted_in_the_refusal_s_text():
    with pytest.raises(ValidationError) as refused:
        ProjectConfig(**{
            "project": {"id": "room", "name": "Room"},
            "devices": [{"id": "w1", "driver": "acme_widget", "name": "W", "config": PASSWORD}],
        })
    assert PASSWORD not in str(refused.value)
    assert "devices.0.config" in str(refused.value)


async def test_a_failed_tool_s_answer_is_masked_whole():
    from openavc.cloud.ai_tool_handler import AIToolHandler

    get_secret_registry().add_runtime_secret("acme_widget", PASSWORD)
    agent = SimpleNamespace(send_message=AsyncMock())
    handler = AIToolHandler(agent, MagicMock(), MagicMock())
    said = f"The device answered: bad key {PASSWORD}"
    await handler._send_result("req-1", False, result={"error": said, "tried": [said]}, error=said)
    sent = json.dumps(agent.send_message.call_args[0][1])
    assert PASSWORD not in sent
    assert "bad key ***" in sent


@pytest.mark.parametrize(("record", "shown"), [
    ({"action": "state.set", "key": "var.note", "value": f"code {PASSWORD}"},
     {"action": "state.set", "key": "var.note", "value": "code ***"}),
    ({"action": "state.set", "key": "device.w1.auth_token", "value": "tok-0091"},
     {"action": "state.set", "key": "device.w1.auth_token", "value": REDACTED}),
    ({"action": "device.command", "device": "w1", "params": {"text": PASSWORD}, "sent": True},
     {"action": "device.command", "device": "w1", "params": {"text": REDACTED}, "sent": True}),
])
def test_what_a_simulated_press_dispatched_is_masked(record, shown):
    get_secret_registry().add_runtime_secret("acme_widget", PASSWORD)
    assert _shown_record(record) == shown


async def test_what_a_test_fire_handed_the_macro_is_masked(monkeypatch):
    get_secret_registry().add_runtime_secret("acme_widget", PASSWORD)
    monkeypatch.setattr("openavc.api._engine._test_call_retry_after", lambda *_: 0)
    monkeypatch.setattr("openavc.cloud.tools.macro_tools._run_answer", lambda end, **kw: dict(kw))
    fired = SimpleNamespace(end=None, fired_with=f"Fired with new_value = {PASSWORD}.")
    engine = SimpleNamespace(triggers=SimpleNamespace(test_trigger=AsyncMock(return_value=fired)))
    answer = await _Tools(engine)._test_trigger({"trigger_id": "t1"})
    assert answer["fired_with"] == "Fired with new_value = ***."


async def test_another_system_s_answer_to_a_command_is_masked():
    get_secret_registry().add_runtime_secret("acme_widget", PASSWORD)
    engine = SimpleNamespace(isc=SimpleNamespace(send_command=AsyncMock(return_value={"said": PASSWORD})))
    answer = await _Tools(engine)._send_isc_command(
        {"instance_id": "peer", "device_id": "w1", "command": "read"},
    )
    assert answer == {"success": True, "result": {"said": REDACTED}}


# --- The web server's own log --------------------------------------------------------------


@pytest.fixture
def server_loggers():
    loggers = [logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")]
    before = [list(logger.filters) for logger in loggers]
    for logger in loggers:
        logger.filters.clear()
    install_server_log_redaction()
    yield loggers
    for logger, filters in zip(loggers, before):
        logger.filters[:] = filters


def test_the_web_server_s_request_line_is_masked_and_still_one_it_can_write(server_loggers):
    from uvicorn.logging import AccessFormatter

    get_secret_registry().add_runtime_secret("acme_widget", PASSWORD)
    access, _error = server_loggers
    record = access.makeRecord(
        access.name, logging.INFO, __file__, 0, '%s - "%s %s HTTP/%s" %d',
        ("10.0.0.9:5000", "GET", f"/api/x?code={PASSWORD}", "1.1", 200), None,
    )
    assert access.filter(record)
    line = AccessFormatter('%(client_addr)s "%(request_line)s" %(status_code)s', use_colors=False).format(record)
    assert line == '10.0.0.9:5000 "GET /api/x?code=*** HTTP/1.1" 200 OK'


def test_a_plugin_page_s_token_is_masked_in_the_address_of_the_socket_it_opens(server_loggers):
    _access, error = server_loggers
    record = error.makeRecord(
        error.name, logging.INFO, __file__, 0, '%s - "WebSocket %s" [accepted]',
        ("10.0.0.9:5000", "/api/plugins/acme/ext/live?_plugin_token=SEKRET&room=1"), None,
    )
    assert error.filter(record)
    assert record.getMessage() == (
        '10.0.0.9:5000 - "WebSocket /api/plugins/acme/ext/live?_plugin_token=REDACTED&room=1" [accepted]'
    )


def test_the_web_server_s_traceback_is_masked(server_loggers):
    get_secret_registry().add_runtime_secret("acme_widget", PASSWORD)
    _access, error = server_loggers
    try:
        raise RuntimeError(f"no route to http://admin:{PASSWORD}@10.0.0.5")
    except RuntimeError:
        record = error.makeRecord(
            error.name, logging.ERROR, __file__, 0, "Exception in ASGI application\n", (), sys.exc_info(),
        )
    assert error.filter(record)
    written = logging.Formatter("%(message)s").format(record)
    assert PASSWORD not in written
    assert "RuntimeError: no route to http://admin:***@10.0.0.5" in written


def test_a_rotated_cloud_session_is_logged_without_either_token(caplog):
    from openavc.cloud.session import Session

    held = Session.__new__(Session)
    held.__dict__.update(
        session_token="old-token-1", signing_key=b"old", session_expires=None,
        _pending_token="new-token-2", _pending_signing_key=b"new", _pending_expires=None,
        _rotate_at_downstream_seq=5,
    )
    with caplog.at_level(logging.INFO):
        held.check_rotation(5)
    assert held.session_token == "new-token-2"
    assert "old-toke" not in caplog.text and "new-toke" not in caplog.text
