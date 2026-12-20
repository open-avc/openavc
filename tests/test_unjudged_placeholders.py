"""The placeholders a command with no parameters writes, as the Builder hears them.

A command that declares no ``params`` makes no claim about its placeholders,
so the checker leaves them alone: a macro or a script may pass ``{input}``
when it calls the command. The Driver Builder still says which of them name
nothing the platform fills, as a warning that never blocks a save, and it
hears that from ``POST /api/driver-definitions/validate``, which asks the
platform's own names (``declared_names.substitution_names``) and the
templates each send carries (``send_shape.send_templates``). An invented
device (Acme) throughout.
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.api.routes.driver_definitions import validate_driver_definition_draft
from openavc.drivers.declared_names import PLATFORM_SUBSTITUTIONS
from openavc.drivers.driver_loader import validate_driver_issues
from openavc.drivers.unjudged_placeholders import unjudged_placeholder_issues


def _d(commands: dict[str, Any], **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "config_schema": {"host": {"type": "string"}, "port": {"type": "integer"}},
        "commands": commands,
    }
    base.update(over)
    return base


def _said(definition: dict[str, Any]) -> list[tuple[str, str]]:
    return [(i["path"], i["message"]) for i in unjudged_placeholder_issues(definition)]


def test_a_token_the_platform_fills_draws_nothing():
    """The push machinery fills these before a registration goes out, and a
    child's send fills its id: none is the driver's to declare."""
    for token in sorted(PLATFORM_SUBSTITUTIONS):
        definition = _d({"register": {"send": f"CALLBACK {{{token}}}\r"}})
        assert _said(definition) == [], token


def test_an_undeclared_name_draws_one_warning_at_its_template():
    definition = _d({"sign_in": {"send": "AUTH {password}\r"}})
    assert _said(definition) == [(
        "commands.sign_in.send",
        'Command "sign_in" references {password} but no parameter or config field '
        "of that name is declared.",
    )]
    assert all(i["severity"] == "warning" for i in unjudged_placeholder_issues(definition))


def test_a_config_field_from_any_of_its_three_sections_draws_nothing():
    definition = _d(
        {"go": {"send": "GO {host} {zone} {unit} {ws}\r"}},
        default_config={"unit": 1},
        config_derived={"ws": "/w/{zone}"},
    )
    definition["config_schema"]["zone"] = {"type": "string"}
    assert _said(definition) == []


def test_every_template_a_send_carries_is_read():
    definition = _d({
        "fetch": {
            "method": "POST",
            "path": "/a/{p}",
            "body": "{b}",
            "headers": {"X-Key": "{h}"},
            "query_params": {"q": "{q}"},
        },
        "gain": {"address": "/gain/{addr}", "args": [{"type": "f", "value": "{arg}"}]},
    })
    named = [message.split("{")[1].split("}")[0] for _, message in _said(definition)]
    assert named == ["p", "b", "q", "h", "addr", "arg"]


def test_a_name_used_twice_in_one_command_is_said_once():
    definition = _d({"go": {"send": "GO {nope} {nope}\r", "body": "{nope}"}})
    assert len(_said(definition)) == 1


# What the checker judges and what this says never overlap and never leave a
# gap: a command that declares parameters is the checker's (an error that
# refuses the save), every other is this module's (a warning).
_PARAMS_SHAPES = {
    "no params": {},
    "params left empty": {"params": None},
    "params an empty mapping": {"params": {}},
    "params not a mapping": {"params": ["level"]},
    "params declared": {"params": {"level": {"type": "integer"}}},
}


@pytest.mark.parametrize("shape", list(_PARAMS_SHAPES))
def test_an_unknown_name_is_said_once_by_exactly_one_of_the_two(shape):
    definition = _d({"go": {"send": "GO {nope}\r", **_PARAMS_SHAPES[shape]}})
    refused = [
        i for i in validate_driver_issues(definition, strict=True)
        if i["severity"] == "error" and "{nope}" in i["message"]
    ]
    warned = [message for _, message in _said(definition) if "{nope}" in message]
    assert len(refused) + len(warned) == 1, (refused, warned)


async def test_the_validate_route_serves_it_beside_the_checkers_issues():
    definition = _d({"sign_in": {"send": "AUTH {password}\r"}, "set": {"send": "SET {level}\r",
                     "params": {"lvl": {"type": "integer"}}}})
    issues = (await validate_driver_definition_draft(definition))["issues"]
    assert {"severity": "warning", "path": "commands.sign_in.send",
            "message": 'Command "sign_in" references {password} but no parameter or config '
                       "field of that name is declared."} in issues
    assert any(i["severity"] == "error" and "{level}" in i["message"] for i in issues)


async def test_a_clean_draft_stays_clean_through_the_route():
    definition = _d({"register": {"send": "CALLBACK {listener_port} {host}\r"}})
    assert await validate_driver_definition_draft(definition) == {"issues": []}


def test_a_udp_send_and_a_read_back_are_heard_like_the_send():
    """A command's udp: datagram and its read-back query carry templates
    beside its send fields, filled from the same names, so an unfilled name
    there is said the same way."""
    definition = _d(
        {
            "wake": {"udp": {"payload": "WAKE {inptu}", "port": "{udp_prot}"}},
            "mute_on": {"send": "MUTE 1\r", "read_back": "MUTE? {zoen}\r"},
        },
        transport="tcp",
    )
    assert _said(definition) == [
        (
            "commands.wake.udp.payload",
            'Command "wake" references {inptu} but no parameter or config field '
            "of that name is declared.",
        ),
        (
            "commands.wake.udp.port",
            'Command "wake" references {udp_prot} but no parameter or config field '
            "of that name is declared.",
        ),
        (
            "commands.mute_on.read_back",
            'Command "mute_on" references {zoen} but no parameter or config field '
            "of that name is declared.",
        ),
    ]


def test_a_read_back_that_names_a_command_is_that_commands_to_fill():
    definition = _d({
        "mute_query": {"send": "MUTE? {zone}\r", "params": {"zone": {"type": "integer"}}},
        "mute_on": {"send": "MUTE 1\r", "read_back": "mute_query"},
    })
    assert _said(definition) == []
