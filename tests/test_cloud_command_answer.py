"""What a device command sent from the cloud answers: one answer record.

The cloud is told what the command did the way Send Command tells the
Programmer: on success, that it was sent and what the driver handed back; on
failure, the same sentence and, for a failure that carries an outcome, the
same ``command_incomplete`` code and outcome. The record is the
``command_result`` the contract declares (``cloud/wire_tables.py``), built by
``answer.build_answer_payload``.

Every device here is invented (Acme).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from openavc.api.error_messages import command_sent_text
from openavc.cloud import answer, protocol
from openavc.cloud.command_handler import CommandHandler
from openavc.core.device_manager import DeviceManager
from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers import command_outcome
from openavc.drivers.base import BaseDriver
from openavc.drivers.command_outcome import CommandOutcomeError, CommandPartialError

CASES = Path(__file__).resolve().parent / "fixtures" / "command_sent_cases.json"

PRIVATE = "socket to 10.9.8.7 refused: token=abc123"


class _AcmeAnswering(BaseDriver):
    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_widget_answers",
        "name": "Acme Widget",
        "transport": "tcp",
        "commands": {
            "get_level": {"label": "Get Level", "params": {}},
            "power_on": {"label": "Power On", "params": {}},
            "status": {"params": {}},
        },
    }

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def _rig(answer: Any) -> tuple[CommandHandler, AsyncMock]:
    state = StateStore()
    events = EventBus()
    state.set_event_bus(events)
    devices = DeviceManager(state=state, events=events)
    driver = _AcmeAnswering("acme1", {}, state, events)
    driver.answer = answer
    state.set("device.acme1.connected", True)
    devices._devices["acme1"] = driver
    devices._device_configs["acme1"] = {}
    agent = MagicMock()
    agent.send_message = AsyncMock()
    return CommandHandler(agent, devices, events), agent.send_message


async def _answer(answer: Any, command: str = "get_level") -> dict[str, Any]:
    handler, send = _rig(answer)
    await handler._handle_device_command(
        {"device_id": "acme1", "command": command, "params": {}}, "r1", "someone",
    )
    assert send.await_count == 1
    msg_type, payload = send.await_args.args
    assert msg_type == protocol.COMMAND_RESULT
    return payload


# --- what a command that ran answers ----------------------------------------


async def test_the_cloud_is_told_what_the_driver_handed_back():
    payload = await _answer(-12.5)
    assert payload["success"] is True
    assert payload["result"] == -12.5
    assert payload["error"] is None
    assert payload["sentence"] == "Get Level sent. The device answered: -12.5"
    assert "code" not in payload and "outcome" not in payload


async def test_a_command_that_handed_back_nothing_is_sent_and_says_so():
    for nothing in (None, True):
        payload = await _answer(nothing, "power_on")
        assert payload["success"] is True
        assert payload["result"] is nothing
        assert payload["sentence"] == "Power On sent."


async def test_a_structured_answer_rides_whole_and_the_line_ends_in_a_colon():
    payload = await _answer({"power": "on", "input": 2}, "status")
    assert payload["result"] == {"power": "on", "input": 2}
    # No label declared: the command's name, as Send Command names it.
    assert payload["sentence"] == "status sent. The device answered:"


@pytest.mark.parametrize("value, carried", [
    (b"PWR=1\r", "PWR=1\r"),
    (bytearray(b"\xffok"), "\ufffdok"),
    ({"raw": b"OK"}, {"raw": "OK"}),
])
async def test_bytes_are_carried_as_their_text(value, carried):
    payload = await _answer(value)
    assert payload["success"] is True
    assert payload["result"] == carried
    json.dumps(payload, allow_nan=False)


@pytest.mark.parametrize("value", [
    math.nan,
    {"level": math.inf},
    {(1, 2): "pair"},
    object(),
    {"inner": object()},
])
async def test_a_value_json_cannot_hold_is_left_out_and_the_command_still_ran(value):
    payload = await _answer(value)
    assert payload["success"] is True
    assert payload["result"] is None
    assert payload["sentence"] == "Get Level sent."
    json.dumps(payload, allow_nan=False)


async def test_an_http_commands_response_never_reaches_the_cloud():
    """What an HTTP command hands back is the response itself, headers and
    all; the device's readings come from its reply rules instead."""
    from openavc.transport.http_client import HTTPResponse

    response = HTTPResponse(
        status_code=200, headers={"Set-Cookie": "session=s3cr3t"}, text='{"level": -12.5}',
        json_data={"level": -12.5},
    )
    payload = await _answer(response)
    assert payload["success"] is True
    assert payload["result"] is None
    assert payload["sentence"] == "Get Level sent."
    assert "s3cr3t" not in json.dumps(payload)
    assert "HTTPResponse" not in json.dumps(payload)


async def test_an_answer_too_large_to_carry_is_left_out_and_the_line_says_so():
    payload = await _answer("x" * protocol.ANSWER_RESULT_MAX_BYTES)
    assert payload["success"] is True
    assert payload["result"] is None
    assert payload["sentence"] == "Get Level sent. The device's answer is too large to show here."


# --- what the cloud may carry of an answer ----------------------------------

SECRET = "Hunter2-Acme-Answer"


@pytest.fixture
def known_secret():
    """A login this system knows, as the registry holds a device's."""
    from openavc.utils.log_redaction import get_secret_registry

    registry = get_secret_registry()
    registry.add_runtime_secret("acme1", SECRET)
    yield SECRET
    registry.forget("acme1")


async def test_a_known_secret_in_the_answer_reaches_the_cloud_masked(known_secret):
    """The cloud keeps the answer: a login the device quotes back is masked
    in the result and in the sentence that quotes it."""
    payload = await _answer(f"LOGIN admin {known_secret} OK")
    assert payload["success"] is True
    assert payload["result"] == "LOGIN admin *** OK"
    assert payload["sentence"] == "Get Level sent. The device answered: LOGIN admin *** OK"
    assert known_secret not in json.dumps(payload)


async def test_a_stream_addresss_password_reaches_the_cloud_masked():
    payload = await _answer({"stream": "rtsp://admin:pw-5521@192.0.2.9/live", "level": 3}, "status")
    assert payload["result"] == {"stream": "rtsp://admin:***@192.0.2.9/live", "level": 3}
    assert "pw-5521" not in json.dumps(payload)


async def test_a_known_secret_in_a_structured_answer_is_masked_at_any_depth(known_secret):
    payload = await _answer({"auth": {"token": known_secret}, "rows": [known_secret, 2]}, "status")
    assert payload["result"] == {"auth": {"token": "***"}, "rows": ["***", 2]}
    assert known_secret not in json.dumps(payload)


async def test_a_drivers_failure_sentence_reaches_the_cloud_masked(known_secret):
    payload = await _answer(CommandPartialError(f"Login {known_secret} was refused; the port is off."))
    assert payload["outcome"] == "partial"
    assert known_secret not in json.dumps(payload)
    assert "Login *** was refused" in payload["sentence"]


# --- what a command that did not run answers --------------------------------


@pytest.mark.parametrize("outcome", sorted(command_outcome.MESSAGES))
async def test_a_failure_with_an_outcome_carries_it_as_send_command_does(outcome):
    payload = await _answer(CommandOutcomeError(outcome))
    assert payload["success"] is False
    assert payload["code"] == "command_incomplete"
    assert payload["outcome"] == outcome
    assert payload["sentence"] == payload["error"]
    assert payload["result"] is None


async def test_a_partly_done_command_carries_the_drivers_sentence_and_its_outcome():
    left = "The port was cut and could not be restored; it is off."
    payload = await _answer(CommandPartialError(left))
    assert payload["outcome"] == "partial"
    assert payload["code"] == "command_incomplete"
    assert left in payload["sentence"]


async def test_a_plain_failure_carries_the_worded_sentence_and_no_outcome():
    payload = await _answer(RuntimeError(PRIVATE))
    assert payload["success"] is False
    assert "code" not in payload and "outcome" not in payload
    assert payload["sentence"] == payload["error"]
    assert payload["sentence"] == (
        "acme1 couldn't run Get Level. The Device Log on its page has the details."
    )
    assert PRIVATE not in json.dumps(payload)


# --- the record and the contract --------------------------------------------


def test_the_records_codes_are_the_platforms():
    assert set(answer.COMMAND_OUTCOMES) == set(command_outcome.MESSAGES)
    assert command_outcome.INCOMPLETE in answer.ANSWER_CODES


def test_a_record_refuses_a_code_the_contract_lacks():
    with pytest.raises(ValueError):
        answer.Answer(False, "No.", code="nope")
    with pytest.raises(ValueError):
        answer.Answer(False, "No.", code="command_incomplete", outcome="nope")


def test_every_field_the_record_sends_is_one_command_result_declares():
    row = protocol.MESSAGE_ROWS[protocol.COMMAND_RESULT]
    declared = {f.name for f in row.fields}
    full = answer.build_answer_payload("r1", answer.Answer(
        False, "Not confirmed.", code="command_incomplete", outcome="uncertain",
    ))
    assert set(full) <= declared
    assert set(full) == declared
    plain = answer.build_answer_payload("r1", answer.Answer(True, "Power On sent."))
    # What every release reads is always there.
    assert {"request_id", "success", "result", "error"} <= set(plain)


# --- the same words as the Programmer's Send Command ------------------------


@pytest.mark.parametrize("case", json.loads(CASES.read_text(encoding="utf-8")),
                         ids=lambda c: c["name"])
def test_the_line_is_the_one_send_command_writes(case):
    """``tests/fixtures/command_sent_cases.json`` is read by the Programmer's
    ``commandResultText`` test too."""
    assert command_sent_text(case["label"], case["result"]) == case["text"]


# --- a request that failed in a way nothing worded ---------------------------

#: What every request answers when it raised something nothing worded.
NOT_FINISHED = "This system could not finish the request. The Programmer's Log has the details."


def _plain_handler(**kwargs: Any) -> tuple[CommandHandler, AsyncMock]:
    agent = MagicMock()
    agent.send_message = AsyncMock()
    devices = MagicMock()
    events = MagicMock()
    events.emit = AsyncMock()
    return CommandHandler(agent, devices, events, **kwargs), agent.send_message


async def test_a_request_that_raised_is_answered_in_words_not_the_exceptions_text():
    handler, send = _plain_handler()
    handler._handle_restart = AsyncMock(side_effect=RuntimeError(PRIVATE))
    await handler.handle({"type": "restart", "payload": {"request_id": "r1"}})
    payload = send.await_args.args[1]
    assert payload["success"] is False
    assert payload["error"] == NOT_FINISHED
    assert PRIVATE not in json.dumps(payload)


async def test_a_diagnostic_that_raised_is_answered_in_words(monkeypatch):
    from openavc.cloud import command_handler

    async def boom(target, params):
        raise RuntimeError(PRIVATE)

    monkeypatch.setattr(command_handler, "_diagnostic_dns_lookup", boom)
    handler, send = _plain_handler()
    await handler._handle_diagnostic(
        {"action": "dns_lookup", "target": "lobby.example"}, "r1", "someone",
    )
    payload = send.await_args.args[1]
    assert payload["error"] == NOT_FINISHED
    assert PRIVATE not in json.dumps(payload)


async def test_a_project_read_that_raised_is_answered_in_words():
    handler, send = _plain_handler(read_fn=AsyncMock(side_effect=RuntimeError(PRIVATE)))
    await handler._handle_get_project({}, "r1", "someone")
    payload = send.await_args.args[1]
    assert payload["success"] is False
    assert payload["error"] == NOT_FINISHED


async def test_a_command_list_that_raised_is_answered_in_words():
    handler, send = _plain_handler()
    handler._devices.list_devices.side_effect = RuntimeError(PRIVATE)
    await handler._handle_get_device_commands({}, "r1", "someone")
    payload = send.await_args.args[1]
    assert payload["success"] is False
    assert payload["error"] == NOT_FINISHED
