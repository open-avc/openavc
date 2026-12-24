"""A simulator reply has to end where the driver splits the stream.

The driver reads replies by splitting incoming bytes on its ``delimiter``, so a
reply that arrives without one never completes a frame and the driver parses
nothing it carries — no state, no liveness answer — while the connection and
every other check look correct.

The simulator terminates the handlers it generates, a query answer, and every
push. The two forms an author writes by hand — a ``respond:`` template and a
``respond()`` call in a handler — go out verbatim, so on those the terminator
is theirs to add, and both are checked here.

None of it is readable off the page (a reply built from a concatenation or an
f-string resolves to nothing static), so the check builds a real simulator and
reads the bytes. These pin both directions — it fires on an unterminated reply
and stays quiet on a terminated one — plus the transports that frame their own
messages and need no terminator at all.

A reply whose lines are terminated but which trails text after the last
delimiter is read, all but that text. A device that prints a prompt after each
reply does that on purpose, and is noted; any other trailing text is a line
read one reply late, and is a warning.
"""

from __future__ import annotations

import itertools

import pytest

from openavc.simulator.reply_framing import check_reply_framing
from openavc.simulator.validate import ValidationResult
from openavc.simulator.validator_simulator import built_simulator


def _run(driver_def: dict) -> ValidationResult:
    result = ValidationResult(driver_path="x", driver_id=driver_def["id"], driver_type="yaml")
    return _run_with(driver_def, built_simulator(result, driver_def), result)


def _run_with(driver_def: dict, simulator, result: ValidationResult | None = None) -> ValidationResult:
    result = result or ValidationResult("x", driver_def["id"], "yaml")
    check_reply_framing(result, driver_def, simulator)
    return result


def _driver(handler: str, **over) -> dict:
    """An invented one-command device whose only reply comes from code."""
    base = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        # What yaml.safe_load hands back for `delimiter: "\r\n"` — the real
        # control characters, not the two-character escape.
        "delimiter": "\r\n",
        "state_variables": {"power": {"type": "integer", "label": "Power"}},
        "responses": [{"match": r"PWR (\d)", "set": {"power": "$1"}}],
        "commands": {"query_power": {"label": "Query Power", "send": "PWR?\r\n"}},
        "simulator": {
            "initial_state": {"power": 1},
            "command_handlers": [{"match": r"PWR\?", "handler": handler}],
        },
    }
    base.update(over)
    return base


def test_a_reply_with_no_terminator_is_an_error():
    result = _run(_driver('respond("PWR " + str(state["power"]))'))
    assert not result.passed
    (issue,) = result.errors
    assert issue.check == "reply_framing"
    # The finding has to carry the delimiter and the offending reply, or the
    # author cannot tell which of their handlers is the one at fault.
    assert "\\r\\n" in issue.message
    assert "PWR 1" in issue.message


def test_a_terminated_reply_passes():
    result = _run(_driver('respond("PWR " + str(state["power"]) + "\\r\\n")'))
    assert result.passed
    assert not result.errors


def test_the_check_reads_a_reply_no_static_pass_could_resolve():
    """The reply is an f-string over live state — nothing to read as source."""
    unframed = _run(_driver('respond(f"PWR {state[\'power\']}")'))
    framed = _run(_driver('respond(f"PWR {state[\'power\']}\\r\\n")'))
    assert not unframed.passed
    assert framed.passed


def test_a_respond_template_is_judged_the_same_way():
    """The other hand-written reply form is also sent verbatim."""
    driver = _driver("")
    driver["simulator"]["command_handlers"] = [{"receive": r"PWR\?", "respond": "PWR 1"}]
    assert not _run(driver).passed

    driver["simulator"]["command_handlers"] = [
        {"receive": r"PWR\?", "respond": "PWR 1\r\n"}
    ]
    assert _run(driver).passed


def test_a_generated_handler_is_terminated_by_the_simulator():
    """A driver with no hand-written handler at all must never be flagged:
    the simulator builds the reply from responses: and frames it itself."""
    driver = _driver("")
    del driver["simulator"]["command_handlers"]
    assert _run(driver).passed


def test_a_datagram_transport_frames_its_own_messages():
    """One message per packet — a terminator is not what completes it."""
    driver = _driver('respond("PWR " + str(state["power"]))', transport="udp")
    assert _run(driver).passed


def test_a_driver_that_declares_no_delimiter_is_judged_by_cr():
    """The driver splits on CR when its file and its defaults name nothing, so
    a hand-written reply without one never completes a frame there either."""
    driver = _driver('respond("PWR 1")')
    del driver["delimiter"]
    result = _run(driver)
    assert [i.check for i in result.errors] == ["reply_framing"]
    assert "'\\r'" in result.errors[0].message
    driver = _driver('respond("PWR 1\\r")')
    del driver["delimiter"]
    assert _run(driver).passed


def test_a_driver_whose_frame_parser_frames_its_replies_is_not_judged():
    """Its replies arrive whole, in the frame the parser reads, never split on
    a line ending."""
    driver = _driver('respond("PWR 1")')
    driver["frame_parser"] = {"type": "length_prefix", "header_size": 1}
    assert _run(driver).passed


def test_a_handler_that_raises_is_not_a_framing_finding():
    """No reply is no evidence. handler_syntax owns the broken handler."""
    result = _run(_driver('respond(1 / 0)'))
    assert result.passed
    assert not result.errors


def _prompting_driver(handler: str, *, prompt_rule: bool = True) -> dict:
    """A device that answers each line with CR LF, the value, CR LF, and then
    its ``>`` prompt with no line ending, the prompt-after-reply shape of a
    serial command line."""
    driver = _driver(handler)
    if prompt_rule:
        driver["responses"] = [{"match": r"^>\s*$", "set": {}}] + driver["responses"]
    return driver


def test_a_prompt_after_each_reply_is_noted_not_flagged():
    """Every line is terminated and read; only the prompt waits, and the next
    reply's leading delimiter completes it as a line a rule reads."""
    result = _run(_prompting_driver('respond("\\r\\nPWR " + str(state["power"]) + "\\r\\n>")'))
    assert result.passed
    assert not result.errors and not result.warnings
    (note,) = [i for i in result.infos if i.check == "reply_framing"]
    assert "'>'" in note.message and "prompt" in note.message


def test_trailing_text_no_rule_reads_is_a_warning():
    result = _run(
        _prompting_driver(
            'respond("\\r\\nPWR " + str(state["power"]) + "\\r\\n>")', prompt_rule=False,
        )
    )
    assert result.passed
    (issue,) = result.warnings
    assert issue.check == "reply_framing"
    assert "joined to its first line" in issue.message
    assert "PWR 1" in issue.message


def test_a_last_line_that_lost_its_delimiter_is_a_warning():
    """Two lines, the second unterminated, and the reply does not open with
    the delimiter: the second line is read late, glued to the next reply."""
    driver = _driver('respond("PWR " + str(state["power"]) + "\\r\\nPWR 0")')
    result = _run(driver)
    assert result.passed
    (issue,) = result.warnings
    assert issue.check == "reply_framing"
    assert "joined to its first line" in issue.message


def test_whitespace_after_the_last_delimiter_is_read_as_nothing():
    """The driver strips each message, so a stray LF after the CR it splits on
    is read as nothing in front of the next reply, not as a late line."""
    driver = _driver('respond("PWR 1\\r\\n")', delimiter="\r")
    result = _run(driver)
    assert not result.errors and not result.warnings
    (note,) = [i for i in result.infos if i.check == "reply_framing"]
    assert "terminated with" in note.message


def _gated_driver(order: list[str]) -> dict:
    """An invented device that answers its input command only while it is on,
    with a reply that forgot its delimiter; its commands in ``order``."""
    driver = _driver("")
    sends = {"power_off": "PWR 0\r\n", "set_input": "INP 2\r\n", "query_power": "PWR?\r\n"}
    driver["commands"] = {name: {"label": name, "send": sends[name]} for name in order}
    driver["simulator"]["command_handlers"] = [
        {"match": r"PWR 0", "handler": 'state["power"] = 0\nrespond("PWR 0\\r\\n")'},
        {"match": r"PWR\?", "handler": 'respond("PWR " + str(state["power"]) + "\\r\\n")'},
        {"match": r"INP (\d)", "handler": 'if state["power"]:\n    respond("INP " + match.group(1))'},
    ]
    return driver


@pytest.mark.parametrize("order", list(itertools.permutations(["power_off", "set_input", "query_power"])))
def test_the_order_of_the_commands_does_not_change_the_verdict(order):
    """Each line is asked of the device as it starts, so one that switched it
    off does not silence the reply that lost its delimiter."""
    (issue,) = _run(_gated_driver(list(order))).errors
    assert "1 of 3 simulator replies" in issue.message
    assert "INP 2" in issue.message


def test_a_state_machine_an_earlier_line_moved_is_put_back():
    """A device that ignores every command while it is off is asked each one
    from the state it starts in."""
    driver = _gated_driver(["power_off", "set_input", "query_power"])
    driver["simulator"]["state_machines"] = {
        "power": {
            "states": ["on", "off"], "initial": "on",
            "transitions": [
                {"from": "on", "to": "off", "trigger": "power_off"},
                {"from": "off", "trigger": "*", "reject": True},
            ],
        }
    }
    driver["simulator"]["command_handlers"] = []
    driver["commands"]["set_input"]["sets"] = {"input": "2"}
    driver["commands"]["power_off"]["sets"] = {"input": "0"}
    driver["state_variables"]["input"] = {"type": "string", "label": "Input"}
    driver["responses"].append({"match": r"INP (\d)", "set": {"input": "$1"}})
    simulator = built_simulator(ValidationResult("x", "acme_widget", "yaml"), driver)
    before = simulator.state
    _run_with(driver, simulator)
    assert simulator.state == before
    assert simulator._state_machines["power"].current == "on"
