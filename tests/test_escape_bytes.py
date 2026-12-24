"""A typed backslash escape is one set of bytes, whoever reads it.

A driver file writes a byte it cannot type as an escape (``\\r``, ``\\x03``,
``\\xFE``). The running driver sends and splits on the bytes
``binary_helpers.encode_escape_sequences`` makes of it: a byte for each
``\\xHH``, every other character as UTF-8. The simulator reads the same text
when it recognises a line the driver sends, so it reads the line the driver's
bytes arrive as (decoded the way its dispatcher decodes what arrives), not a
character of its own: ``\\xFE`` is byte FE on the wire, which no character's
UTF-8 is.

The line ending itself is ``test_line_ending.py``'s, and the raw probe's text
is ``test_driver_test_raw_probe.py``'s. An invented device throughout.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.configurable import create_configurable_driver_class
from openavc.drivers.line_ending import decode_delimiter
from openavc.simulator.driver_sends import probed_lines
from openavc.simulator.handler_replies import check_response_parsing
from openavc.simulator.notification_checks import check_notifications
from openavc.simulator.reply_framing import check_reply_framing
from openavc.simulator.send_coverage import check_command_coverage
from openavc.simulator.tcp_simulator import TCPSimulator
from openavc.simulator.validation_result import ValidationResult
from openavc.simulator.validator_simulator import built_simulator, simulated, state_keys
from openavc.simulator.yaml_auto import YAMLAutoSimulator
from openavc.transport.binary_helpers import (
    encode_escape_sequences,
    has_incomplete_byte_escape,
    received_text,
    sent_text,
)


@pytest.mark.parametrize(("written", "on_the_wire"), [
    pytest.param("\\r\\n", b"\r\n", id="CR-LF-escaped"),
    pytest.param("\r\n", b"\r\n", id="CR-LF-as-characters"),
    pytest.param("\\t", b"\t", id="a-tab"),
    pytest.param("\\x03", b"\x03", id="a-control-byte"),
    pytest.param("\\xFE", b"\xfe", id="a-byte-above-7F"),
    pytest.param("\\\\", b"\\", id="an-escaped-backslash"),
    pytest.param("\\q", b"\\q", id="an-unknown-escape-as-typed"),
    pytest.param("#", b"#", id="a-terminator-of-its-own"),
    pytest.param("\u00fe", "\u00fe".encode(), id="a-character-is-its-UTF-8-never-a-byte"),
    pytest.param("", b"", id="none"),
    pytest.param(b"\x03", b"\x03", id="bytes-as-they-are"),
])
def test_a_line_ending_is_the_bytes_the_one_decoder_makes(written, on_the_wire):
    assert decode_delimiter(written) == on_the_wire


@pytest.mark.parametrize(("typed", "incomplete"), [
    pytest.param("PWR\\x", True, id="a-bare-x"),
    pytest.param("PWR\\x0", True, id="one-hex-digit"),
    pytest.param("\\xZZ", True, id="not-hex"),
    pytest.param("\\x0D", False, id="a-whole-byte"),
    pytest.param("A\\\\x", False, id="an-escaped-backslash-then-x"),
    pytest.param("A\\\\\\x", True, id="an-escaped-backslash-then-a-bare-x"),
    pytest.param("PWR?\\r", False, id="no-byte-escape"),
])
def test_an_incomplete_byte_escape_is_one_the_decoder_sends_as_typed(typed, incomplete):
    assert has_incomplete_byte_escape(typed) is incomplete


def test_a_sent_line_reads_as_its_bytes_arrive():
    """What the simulator matches a driver's line by: an escaped byte above
    7F is not valid UTF-8 alone, so it reads as U+FFFD, as it arrives."""
    assert sent_text("\\x02PWR\\x03\\r") == "\x02PWR\x03\r"
    assert sent_text("PWR?\\xFE") == "PWR?\ufffd"
    assert sent_text("Caf\u00e9") == "Caf\u00e9"


def _widget(**over) -> dict:
    definition = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "delimiter": "\r",
        "state_variables": {
            "power": {"type": "integer", "label": "Power"},
            "level": {"type": "integer", "label": "Level"},
        },
        "commands": {},
        "responses": [{"match": r"PWR (\d)", "set": {"power": "$1"}}],
    }
    definition.update(over)
    return definition


@pytest.fixture(autouse=True)
def _quiet_simulator_log():
    """The simulator's INFO lines held back for these tests, and its level put
    back after, so a later test in the same process still sees them."""
    log = logging.getLogger("openavc.simulator.yaml_auto")
    level = log.level
    log.setLevel(logging.WARNING)
    yield
    log.setLevel(level)


def _simulator(definition: dict) -> YAMLAutoSimulator:
    return YAMLAutoSimulator("widget_1", {}, driver_def=definition)


@pytest.mark.parametrize("query", [
    pytest.param("\\x02PWR?\\x03", id="control-bytes"),
    pytest.param("PWR?\\xFE", id="a-byte-above-7F"),
])
def test_the_simulator_answers_a_poll_line_as_the_driver_sends_it(query):
    sim = _simulator(_widget(
        polling={"interval": 5, "queries": [{"send": query, "query_for": "power"}]},
    ))
    sent = encode_escape_sequences(query + "\\r")  # the driver's bytes

    assert sim.handle_command(sent) is not None


def test_the_simulator_reads_a_setting_write_as_the_driver_sends_it():
    sim = _simulator(_widget(device_settings={
        "level": {
            "type": "integer", "label": "Level", "state_key": "level",
            "write": {"send": "LVL\\xA7{value}\\r"},
        },
    }))

    sim.handle_command(encode_escape_sequences("LVL\\xA77\\r"))

    assert sim.get_state("level") == 7


# ── A command, as the driver sends it ──

#: Sends as a file writes them in single quotes, each naming ``{level}``.
_SENDS = [
    pytest.param("\\x02LVL{level}\\x03\\r", id="control-bytes"),
    pytest.param("\\xFELVL{level}\\r", id="a-byte-above-7F"),
    pytest.param("LVL{level}\\xA7\\xFE", id="bytes-above-7F-and-no-line-ending"),
    pytest.param("LVL\\\\{level}\\r\\n", id="an-escaped-backslash"),
    pytest.param("LVL\\q{level}\\x0D", id="an-unknown-escape-as-typed"),
    pytest.param("\\tLVL {level} \\x0a", id="whitespace-the-dispatcher-strips"),
    pytest.param("LVL\\xC3\\xA9{level}\\r", id="two-bytes-that-are-one-character"),
    pytest.param("LVL(\\x02)*{level}\\r", id="characters-a-pattern-reads-as-its-own"),
]


def _with_command(send: str, **over) -> dict:
    return _widget(commands={"set_level": {
        "label": "Set Level", "send": send, "sets": {"level": "{level}"},
        "params": {"level": {"type": "integer", "label": "Level", "min": 7, "max": 9}},
    }}, **over)


def _driver_bytes(definition: dict, command: str, params: dict) -> bytes:
    """What the running driver puts on the wire for one of its commands."""
    driver = create_configurable_driver_class(definition)("dev1", {}, StateStore(), EventBus())
    return driver.build_wire(command, params)


@pytest.mark.parametrize("send", _SENDS)
def test_the_simulator_carries_out_a_command_as_the_driver_sends_it(send):
    definition = _with_command(send)
    sim = _simulator(definition)

    sim.handle_command(_driver_bytes(definition, "set_level", {"level": 8}))

    assert sim.get_state("level") == 8


@pytest.mark.parametrize("send", _SENDS)
def test_the_validator_probes_a_command_as_the_driver_sends_it(send):
    definition = _with_command(send)
    arrives = received_text(_driver_bytes(definition, "set_level", {"level": 7})).strip()
    result = ValidationResult("x", "acme_widget", "yaml")

    check_command_coverage(result, definition["commands"], [], definition)

    assert arrives in probed_lines(definition)
    assert result.issues == []


def test_the_simulator_reads_a_mapped_word_as_the_driver_sends_it():
    """A parameter's ``map:`` word, and a setting's, may be a byte too."""
    words = {"map": {7: "\\x01", 8: "\\xFE"}}
    sim = _simulator(_widget(
        commands={"set_level": {
            "label": "Set Level", "send": "LVL{level};\\r", "sets": {"level": "{level}"},
            "params": {"level": {"type": "integer", "label": "Level", **words}},
        }},
        device_settings={"power": {
            "type": "integer", "label": "Power", "state_key": "power", **words,
            "write": {"send": "PWR{value};\\r"},
        }},
    ))

    sim.handle_command(b"LVL\xfe;\r")
    sim.handle_command(b"PWR\x01;\r")

    assert (sim.get_state("level"), sim.get_state("power")) == (8, 7)


def test_a_send_that_cannot_be_encoded_builds_a_simulator_all_the_same():
    """The driver cannot send a lone surrogate, so no line matches it."""
    definition = _with_command("LVL\ud800{level}\r")
    assert _simulator(definition).handle_command(b"LVL7") is None
    assert len(probed_lines(definition)) == 1


# ── A reply, as its author writes it ──


def _answering(**handler) -> dict:
    return _widget(simulator={"initial_state": {"level": 7}, "command_handlers": [handler]})


def _reply(definition: dict, line: bytes = b"GO x") -> bytes | None:
    return _simulator(definition).handle_command(line)


@pytest.mark.parametrize(("respond", "sent"), [
    pytest.param("\\x02PWR 1\\x03\\r", b"\x02PWR 1\x03\r", id="control-bytes"),
    pytest.param("PWR 1\\xFE", b"PWR 1\xfe", id="a-byte-above-7F"),
    pytest.param("PWR 1\r\n", b"PWR 1\r\n", id="characters-as-they-are"),
    pytest.param("Caf\u00e9 {state.level}\\r", "Caf\u00e9 7\r".encode(), id="text-as-UTF-8"),
])
def test_a_reply_template_s_escapes_are_the_bytes_they_name(respond, sent):
    assert _reply(_answering(receive="GO (.*)", respond=respond)) == sent


def test_a_value_filled_into_a_reply_is_never_read_for_escapes():
    """Only what the author typed names bytes: a captured or held value goes
    out as it is, a backslash included."""
    definition = _answering(receive="GO (.*)", respond="{1}|{state.path}\\x03")
    definition["simulator"]["initial_state"]["path"] = "C:\\new"
    assert _reply(definition, b"GO a\\rb") == b"a\\rb|C:\\new\x03"


def test_an_http_reply_is_its_text_as_written():
    """A body is text of its own (JSON writes escapes too), never read for bytes."""
    definition = _answering(receive="GET /x", respond='{"note": "a\\nb"}')
    assert _reply({**definition, "transport": "http"}, b"GET /x") == b'{"note": "a\\nb"}'


@pytest.mark.parametrize(("call", "sent"), [
    pytest.param('respond("PWR\\\\x03\\r")', b"PWR\\x03\r", id="text-as-the-code-says-it"),
    pytest.param('respond(b"PWR 1\\xfe")', b"PWR 1\xfe", id="bytes-as-they-are"),
])
def test_a_script_sends_what_its_code_says(call, sent):
    assert _reply(_answering(match="GO (.*)", handler=call)) == sent


@pytest.mark.parametrize("handler", [
    pytest.param({"receive": "PWR\\?", "respond": "PWR 1\\xFE"}, id="a-template"),
    pytest.param({"match": "PWR\\?", "handler": 'respond(b"PWR 1\\xfe")'}, id="a-script"),
])
def test_the_validator_reads_a_reply_ending_in_a_byte_above_7f(handler):
    definition = _widget(
        delimiter="\\xFE",
        polling={"interval": 5, "queries": ["PWR?\\r"]},
        simulator={"initial_state": {"power": 0}, "command_handlers": [handler]},
    )
    result = ValidationResult("x", "acme_widget", "yaml")
    simulator = built_simulator(result, definition)

    check_reply_framing(result, definition, simulator)
    check_response_parsing(result, simulated(definition["simulator"], simulator, definition), definition)

    assert [i.severity for i in result.issues] == ["info"], result.issues
    assert "1 simulator reply checked, all terminated" in result.issues[0].message


def test_the_validator_splits_a_reply_only_where_the_device_ends_a_line():
    """A script that sends a backslash and an ``r`` sends two characters, and
    the driver reads them as text."""
    definition = _answering(match="PWR\\?", handler='respond("PWR 1\\\\rPWR 2\\r")')
    definition["polling"] = {"interval": 5, "queries": ["PWR?\\r"]}
    definition["responses"] = [{"match": r"^PWR (\d)$", "set": {"power": "$1"}}]
    result = ValidationResult("x", "acme_widget", "yaml")

    device = simulated(definition["simulator"], built_simulator(result, definition), definition)
    check_response_parsing(result, device, definition)

    assert [i.severity for i in result.issues] == ["warning"]


# ── A notification ──


def _notified(definition: dict, monkeypatch) -> list[bytes]:
    """What the simulated device sends unprompted when its power changes."""
    sim = _simulator(definition)
    sent: list[bytes] = []
    monkeypatch.setattr(sim, "_control_link_open", lambda: True)
    monkeypatch.setattr(sim, "_send_on_control_link", sent.append)
    monkeypatch.setattr(sim, "push_sse_event", lambda text: sent.append(text.encode()))
    sim.set_state("power", 1)
    return sent


def test_a_notification_s_escapes_are_the_bytes_they_name(monkeypatch):
    definition = _widget(delimiter="\\xFE", simulator={
        "initial_state": {"power": 0, "path": "C:\\new"},
        "notifications": {"power": "\\x02PWR {value}\\xA7{state.path}"},
    })
    assert _notified(definition, monkeypatch) == [b"\x02PWR 1\xa7C:\\new\xfe"]


def test_an_event_stream_s_notification_is_its_text_as_written(monkeypatch):
    definition = _widget(
        transport="http", push={"type": "sse", "path": "/events"},
        simulator={"initial_state": {"power": 0}, "notifications": {"power": '{"note": "a\\nb"}'}},
    )
    assert _notified(definition, monkeypatch) == [b'{"note": "a\\nb"}']


def test_the_validator_reads_a_notification_as_the_driver_does():
    definition = _widget(
        simulator={"initial_state": {"power": 0}, "notifications": {"power": "\\x02PWR {value}\\x03"}},
        responses=[{"match": "^\x02PWR (\\d)\x03$", "set": {"power": "$1"}}],
    )
    result = ValidationResult("x", "acme_widget", "yaml")
    simulator = built_simulator(result, definition)
    device = simulated(definition["simulator"], simulator, definition)
    check_notifications(result, device, definition, state_keys(definition["state_variables"], simulator))
    assert result.issues == []


@pytest.mark.parametrize("send", [
    pytest.param("SUB {listener_port}\\r", id="a-typed-line-ending"),
    pytest.param("SUB {listener_port}\r", id="a-real-one"),
    pytest.param("\\x02SUB\\xFE{listener_port}\\x03\\r\\n", id="bytes-around-it"),
])
def test_the_simulator_knows_a_dial_back_registration_sent_as_a_line(send):
    """The command that names the port to call back on is recognised as the
    driver sends it, its line ending gone, so notifications have a target."""
    definition = _widget(
        commands={"subscribe": {"label": "Subscribe", "send": send}},
        push={"type": "tcp_listener", "register": "subscribe"},
    )
    sim = _simulator(definition)
    sim.handle_command(encode_escape_sequences(send.replace("{listener_port}", "5001")))
    assert [port for _host, port in sim._push_tcp_subscribers] == [5001]


# ── A Python simulator's line ending ──


@pytest.mark.parametrize(("delimiter", "splits_on"), [
    pytest.param("\\xFE", b"\xfe", id="a-byte-above-7F"),
    pytest.param("\\r\\n", b"\r\n", id="CR-LF-escaped"),
    pytest.param("\r", b"\r", id="a-character"),
    pytest.param(b"\x03", b"\x03", id="bytes-as-they-are"),
])
def test_a_python_simulator_splits_on_the_bytes_its_line_ending_names(delimiter, splits_on):
    class Widget(TCPSimulator):
        SIMULATOR_INFO = {"driver_id": "acme_widget", "name": "Acme Widget", "delimiter": delimiter}

        def handle_command(self, data: bytes) -> bytes | None:
            return None

    assert Widget("widget_1")._delimiter == splits_on


# ── Over a real connection ──


async def test_a_driver_and_its_simulator_talk_in_the_bytes_the_file_names():
    """The driver's own connection to its simulated device: a command typed
    with escapes on both sides of 7F, and a reply split at a byte above it."""
    definition = _widget(
        delimiter="\\xFE",
        commands={
            "set_level": {
                "label": "Set Level", "send": "\\x02LVL{level}\\x03\\r", "sets": {"level": "{level}"},
                "params": {"level": {"type": "integer", "label": "Level"}},
            },
            "power_on": {"label": "Power On", "send": "\\xA7PWR 1\\xFE\\r"},
        },
        simulator={"initial_state": {"power": 0, "level": 0}, "command_handlers": [
            {"receive": ".PWR 1.*", "respond": "PWR {state.power}\\xFE", "set_state": {"power": "1"}},
        ]},
    )
    sim = _simulator(definition)
    await sim.start(0)
    state = StateStore()
    driver = create_configurable_driver_class(definition)(
        "dev1", {"host": "127.0.0.1", "port": sim.port, "poll_interval": 0}, state, EventBus(),
    )
    try:
        await driver.connect()
        await driver.send_command("set_level", {"level": 7})
        await driver.send_command("power_on", {})
        async with asyncio.timeout(5):
            while state.get("device.dev1.power") != 1 or sim.get_state("level") != 7:
                await asyncio.sleep(0.01)
    finally:
        await driver.disconnect()
        await sim.stop()
