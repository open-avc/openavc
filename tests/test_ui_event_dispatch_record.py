"""A UI interaction reports what it DID, not only what it changed.

The defect this closes is a verification tool that could not verify the
commonest binding there is. ``simulate_ui_action`` watched the state store, and
a ``device.command`` writes no state key directly -- it goes out the wire and
comes back on a poll or a push -- so a button that fired came back as
``{"success": true, "state_changes": []}``, which is byte-identical to what a
button with no binding at all returns. Asked to verify its own work, the cloud
AI read that as "the command silently failed" and it was right to.

Every device and macro here is invented. This tests a platform capability.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from openavc.core.panel_reach import Interaction
from openavc.core.engine import Engine
from openavc.core.project_loader import load_project
from openavc.drivers.base import CommandRefusedError


def _project(tmp_path: Path, elements: list[dict], macros: list[dict] | None = None) -> Path:
    path = tmp_path / "project.avc"
    path.write_text(json.dumps({
        "openavc_version": "0.8.0",
        "project": {"id": "sim", "name": "Sim", "description": ""},
        "devices": [],
        "macros": macros or [],
        "variables": [{"id": "level", "type": "number", "default": 0}],
        "ui": {
            "settings": {},
            "pages": [{"id": "main", "name": "Main", "elements": elements, "layouts": []}],
        },
    }), encoding="utf-8")
    return path


def _engine(tmp_path: Path, elements: list[dict], macros: list[dict] | None = None) -> Engine:
    engine = Engine(_project(tmp_path, elements, macros))
    engine.project = load_project(engine.project_path)
    # The macro engine is loaded here rather than left empty because a binding
    # that names a macro now asks whether that macro is there before starting
    # it -- so an engine holding no macros is a room where every macro button
    # is broken, which is not what these cases are about.
    engine.macros.load_macros([m.model_dump() for m in engine.project.macros])
    # No device is loaded here (each case stands in for the send), and a
    # device with no live driver has no declaration to say which parameters
    # are secret, so its record would show none of them: these cases read the
    # record as an Acme driver that marks none secret writes it.
    engine.devices.params_shown = lambda _device_id, _command, params: params
    return engine


@pytest.mark.asyncio
async def test_a_command_that_fired_says_so(tmp_path) -> None:
    """The exact case that read as a silent failure."""
    sent: list[tuple] = []

    engine = _engine(tmp_path, [{
        "id": "btn_mute", "type": "button", "label": "Mute",
        "bindings": {"do": {"press": [{
            "action": "device.command", "device": "acme_amp",
            "command": "mute_on", "params": {"channel": "01"},
        }]}},
    }])

    async def send(device_id, command, params):
        sent.append((device_id, command, params))

    engine.devices.send_command = send

    dispatched = await engine.handle_ui_event("press", "btn_mute")

    assert sent == [("acme_amp", "mute_on", {"channel": "01"})]
    assert dispatched == [{
        "action": "device.command", "device": "acme_amp", "command": "mute_on",
        "params": {"channel": "01"}, "sent": True,
    }]


@pytest.mark.asyncio
async def test_a_command_that_raised_is_not_reported_as_sent(tmp_path) -> None:
    """A driver that refused is a different answer from one that was never asked."""
    engine = _engine(tmp_path, [{
        "id": "btn_mute", "type": "button",
        "bindings": {"do": {"press": [
            {"action": "device.command", "device": "acme_amp", "command": "mute_on"},
        ]}},
    }])

    async def send(device_id, command, params):
        raise CommandRefusedError("The amplifier is offline")

    engine.devices.send_command = send

    dispatched = await engine.handle_ui_event("press", "btn_mute")

    assert dispatched[0]["sent"] is False
    assert dispatched[0]["error"] == "The amplifier is offline"


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout_type", [
    TimeoutError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout,
])
@pytest.mark.parametrize("host", ["10.0.0.9", ""])
async def test_a_failure_with_nothing_to_say_still_says_something(
    tmp_path, timeout_type, host,
) -> None:
    """A bare timeout stringifies to nothing at all.

    The record is the last trace of the failure -- the action list carries on
    past it, so the exception is gone by the time anyone reads this -- and it
    is what a panel puts in front of whoever pressed the button. Written down
    as ``str(exc)`` this one is an empty string: a message with no text in it,
    which is exactly the silence it is supposed to end.
    """
    engine = _engine(tmp_path, [{
        "id": "btn_power", "type": "button",
        "bindings": {"do": {"press": [
            {"action": "device.command", "device": "acme_projector", "command": "power_on"},
        ]}},
    }])
    engine.state.set("device.acme_projector.name", "Ceiling Projector", source="test")
    if host:
        engine.state.set("device.acme_projector.host", host, source="test")

    async def send(device_id, command, params):
        raise timeout_type("")

    engine.devices.send_command = send

    dispatched = await engine.handle_ui_event("press", "btn_power")

    assert dispatched[0]["sent"] is False
    message = dispatched[0]["error"]
    assert message.strip()
    # The device is named the way the room names it, not by its id, and the
    # address is there because that is what somebody has to go and check.
    assert "Ceiling Projector" in message
    if host:
        assert host in message
    assert "did not respond in time" in message
    assert "retry" in message


@pytest.mark.asyncio
async def test_the_commonest_failure_of_all_reads_as_one_sentence(tmp_path) -> None:
    """Pressing a control for a device that is not there.

    This is the sentence a panel puts in front of a person, so it is worth
    pinning: the device is named the way the room names it, once, and the
    reason is given once.
    """
    engine = _engine(tmp_path, [{
        "id": "btn_power", "type": "button",
        "bindings": {"do": {"press": [
            {"action": "device.command", "device": "acme_projector", "command": "power_on"},
        ]}},
    }])
    engine.state.set("device.acme_projector.name", "Ceiling Projector", source="test")

    async def send(device_id, command, params):
        raise ConnectionError(f"Device '{device_id}' is not connected")

    engine.devices.send_command = send

    dispatched = await engine.handle_ui_event("press", "btn_power")

    assert dispatched[0]["error"] == "Ceiling Projector is not connected."


@pytest.mark.asyncio
async def test_an_object_shaped_binding_dispatches_and_is_recorded(tmp_path) -> None:
    """The shape the report called a silent failure. It runs, and now it shows.

    `ui_events` wraps a non-list before executing, which is why rejecting this
    shape would refuse something the runtime does execute.
    """
    sent: list[tuple] = []
    engine = _engine(tmp_path, [{
        "id": "btn_obj", "type": "button",
        "bindings": {"do": {"press": {
            "action": "device.command", "device": "acme_amp", "command": "mute_on",
        }}},
    }])

    async def send(device_id, command, params):
        sent.append((device_id, command))

    engine.devices.send_command = send

    dispatched = await engine.handle_ui_event("press", "btn_obj")

    assert sent == [("acme_amp", "mute_on")]
    assert [d["action"] for d in dispatched] == ["device.command"]


@pytest.mark.asyncio
async def test_a_value_map_that_matched_nothing_says_so(tmp_path) -> None:
    """The quiet failure this binding shape invites.

    A select whose value matches no key in the map runs nothing at all, and
    every other signal available said the interaction succeeded.
    """
    engine = _engine(tmp_path, [{
        "id": "sel_src", "type": "select",
        "options": [{"label": "A", "value": "a"}],
        "bindings": {"do": {"change": [{"action": "value_map", "map": {
            "a": {"action": "state.set", "key": "var.level", "value": 1},
        }}]}},
    }])

    matched = await engine.handle_ui_event("change", "sel_src", {"value": "a"})
    assert [d["action"] for d in matched] == ["value_map", "state.set"]
    assert matched[0]["matched"] is True

    missed = await engine.handle_ui_event("change", "sel_src", {"value": "zzz"})
    assert missed == [{"action": "value_map", "value": "zzz", "matched": False}]


@pytest.mark.asyncio
@pytest.mark.parametrize(("option", "held"), [
    ([{"action": "state.set", "key": "var.level", "value": 1}], "a list of actions, and an option runs one"),
    ("state.set", "no action"),
])
async def test_an_option_that_holds_no_action_runs_nothing_and_says_so(tmp_path, option, held) -> None:
    """An option runs one action. One written as a list, or as anything else,
    runs nothing: the record says the value picked it and why nothing ran,
    with no error for the panel to show the room."""
    engine = _engine(tmp_path, [{
        "id": "sel_src", "type": "select",
        "options": [{"label": "A", "value": "a"}],
        "bindings": {"do": {"change": [{"action": "value_map", "map": {"a": option}}]}},
    }])

    dispatched = await engine.handle_ui_event("change", "sel_src", {"value": "a"})

    assert dispatched == [{
        "action": "value_map", "value": "a", "matched": True, "ran": False,
        "refused": f"the option 'a' holds {held}, so choosing it runs nothing",
    }]
    assert engine.state.get("var.level") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("keys", "sent", "picks"), [
    (("HDMI1", "hdmi1 "), "hdmi1", "HDMI1"),  # apart from case, when no key is spelled the same
    (("HDMI1", "hdmi1"), "HDMI1", "HDMI1"),   # the exact key first
    (("1", "2"), 1.0, "1"),                   # a whole number by value, not Python's spelling "1.0"
    (("on", "off"), True, "on"),              # a boolean picks the word that means it
    (("2.0",), "2", None),                    # text is never a number spelled another way
])
async def test_a_value_map_picks_its_key_as_every_map_does(tmp_path, keys, sent, picks) -> None:
    engine = _engine(tmp_path, [{
        "id": "sel_src", "type": "select",
        "options": [{"label": "A", "value": "a"}],
        "bindings": {"do": {"change": [{"action": "value_map", "map": {
            key: {"action": "state.set", "key": "var.picked", "value": key} for key in keys
        }}]}},
    }])

    dispatched = await engine.handle_ui_event("change", "sel_src", {"value": sent})
    assert dispatched[0]["matched"] is (picks is not None)
    if picks is not None:
        assert dispatched[1]["value"] == picks


@pytest.mark.asyncio
async def test_nothing_bound_dispatches_nothing(tmp_path) -> None:
    engine = _engine(tmp_path, [{"id": "lbl", "type": "label", "text": "Hi"}])
    assert await engine.handle_ui_event("press", "lbl") == []


@pytest.mark.asyncio
async def test_a_macro_start_is_recorded(tmp_path) -> None:
    engine = _engine(
        tmp_path,
        [{"id": "btn_go", "type": "button",
          "bindings": {"do": {"press": [{"action": "macro", "macro": "system_on"}]}}}],
        macros=[{"id": "system_on", "name": "On", "steps": []}],
    )
    started: list[str] = []

    async def execute(macro_id, context=None, *, panel=None):
        started.append(macro_id)

    engine.macros.execute = execute

    dispatched = await engine.handle_ui_event("press", "btn_go")

    assert dispatched == [{"action": "macro", "macro": "system_on", "started": True}]


@pytest.mark.asyncio
async def test_a_button_whose_macro_is_gone_says_so_instead_of_starting_it(
    tmp_path,
) -> None:
    """The macro was deleted and the button that runs it was not.

    Starting it used to be recorded as started, because the start is a
    background task and nothing waited to see it fail -- so the press reached
    the engine, raised inside a task nobody was reading, and the room got
    silence. That is the failure this whole surface exists to end.
    """
    engine = _engine(
        tmp_path,
        [{"id": "btn_go", "type": "button",
          "bindings": {"do": {"press": [{"action": "macro", "macro": "system_on"}]}}}],
        macros=[],
    )
    started: list[str] = []

    async def execute(macro_id, context=None, *, panel=None):
        started.append(macro_id)

    engine.macros.execute = execute

    dispatched = await engine.handle_ui_event("press", "btn_go")

    assert dispatched == [{
        "action": "macro", "macro": "system_on", "started": False,
        "error": "No macro named 'system_on'.",
    }]
    # And nothing was started: the record is not a report on a task that ran
    # anyway.
    assert started == []


@pytest.mark.asyncio
async def test_a_macro_a_dry_run_names_is_still_checked(tmp_path) -> None:
    """A preview of a button whose macro is gone is a preview of nothing.

    The dry run is what the AI reads back to verify its own write, and a
    ``started: False`` with no reason is exactly what it reads for a normal
    preview -- so without the sentence the two are indistinguishable.
    """
    engine = _engine(
        tmp_path,
        [{"id": "btn_go", "type": "button",
          "bindings": {"do": {"press": [{"action": "macro", "macro": "system_on"}]}}}],
        macros=[],
    )

    dispatched = await engine.handle_ui_event("press", "btn_go", run=Interaction(dry_run=True))

    assert dispatched == [{
        "action": "macro", "macro": "system_on", "started": False,
        "error": "No macro named 'system_on'.", "would_run": True,
    }]


# --- A matrix destination may override the element's route action ------------


def _matrix(destinations: list[dict]) -> dict:
    """A matrix wired the ordinary way, with a per-destination override in it."""
    return {
        "id": "mx", "type": "matrix",
        "matrix_config": {
            "sources": {"from": {"count": 2}},
            "destinations": destinations,
        },
        "bindings": {"do": {"route": [{
            "action": "device.command", "device": "acme_mx", "command": "route",
            "params": {"input": "$input", "output": "$output"},
        }]}},
    }


@pytest.mark.asyncio
async def test_an_ordinary_destination_runs_the_elements_own_route(tmp_path) -> None:
    """The common case, which the override must not disturb."""
    sent: list[tuple] = []
    engine = _engine(tmp_path, [_matrix([
        {"value": 1, "label": "Main LCD", "route_key": "device.acme_mx.output.1.input"},
    ])])

    async def send(device_id, command, params):
        sent.append((device_id, command, params))

    engine.devices.send_command = send

    await engine.handle_ui_event("route", "mx", {"input": 2, "output": 1})

    # The values reach the device UNSTRINGIFIED, which matters once they are
    # opaque: a frame that wants the integer 2 must not be sent "2".
    assert sent == [("acme_mx", "route", {"input": 2, "output": 1})]


@pytest.mark.asyncio
async def test_one_destination_can_do_something_else_entirely(tmp_path) -> None:
    """The point of a per-destination override: an 8x8 frame plus a 'Stream'
    row that starts an encoder rather than moving a crosspoint."""
    sent: list[tuple] = []
    engine = _engine(
        tmp_path,
        [_matrix([
            {"value": 1, "label": "Main LCD",
             "route_key": "device.acme_mx.output.1.input"},
            {"value": "stream", "label": "Stream",
             "route": [{"action": "macro", "macro": "start_stream"}]},
        ])],
        macros=[{"id": "start_stream", "name": "Stream", "steps": []}],
    )

    async def send(device_id, command, params):
        sent.append((device_id, command, params))

    async def execute(macro_id, context=None, *, panel=None):
        pass

    engine.devices.send_command = send
    engine.macros.execute = execute

    dispatched = await engine.handle_ui_event(
        "route", "mx", {"input": 2, "output": "stream"})

    assert dispatched == [{"action": "macro", "macro": "start_stream", "started": True}]
    assert sent == [], "the element's own route must not also have fired"


@pytest.mark.asyncio
async def test_a_destination_is_found_by_value_however_it_is_spelled(tmp_path) -> None:
    """A dropdown reads '2' out of the DOM where the project wrote 2."""
    engine = _engine(
        tmp_path,
        [_matrix([
            {"value": 2, "label": "Confidence",
             "route": [{"action": "macro", "macro": "start_stream"}]},
        ])],
        macros=[{"id": "start_stream", "name": "Stream", "steps": []}],
    )

    async def execute(macro_id, context=None, *, panel=None):
        pass

    engine.macros.execute = execute

    dispatched = await engine.handle_ui_event("route", "mx", {"input": 1, "output": "2"})

    assert dispatched == [{"action": "macro", "macro": "start_stream", "started": True}]


@pytest.mark.asyncio
async def test_an_override_authored_empty_is_a_row_that_does_nothing(tmp_path) -> None:
    """Not the same as absent. Falling back to the element default would route a
    destination somebody deliberately made inert."""
    sent: list[tuple] = []
    engine = _engine(tmp_path, [_matrix([
        {"value": 1, "label": "Reserved", "route": []},
    ])])

    async def send(device_id, command, params):
        sent.append((device_id, command, params))

    engine.devices.send_command = send

    assert await engine.handle_ui_event("route", "mx", {"input": 1, "output": 1}) == []
    assert sent == []
