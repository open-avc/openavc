"""The Driver Builder's import reads a file as the platform reads it.

``POST /api/driver-definitions/parse`` answers the definition a driver file's
text holds: YAML read by the loader's own call (``definition_from_text``,
YAML 1.1, so a bare on or off is a boolean the checker then says to quote),
JSON as JSON. The import used to parse in the browser with another YAML
dialect, so an imported file could mean something else than the same file
installed.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from openavc.api.models import DriverFileTextRequest
from openavc.api.routes import driver_definitions as ROUTES

_YAML = "\n".join([
    "id: acme_widget",
    "name: Acme Widget",
    "transport: tcp",
    "responses:",
    "commands:",
    "  set_state:",
    '    send: "S {state}\\r"',
    "    params:",
    "      state: {type: enum, values: [on, Auto, OFF, yes]}",
    "",
])


async def _parsed(text: str) -> dict:
    return (await ROUTES.parse_driver_file_text(DriverFileTextRequest(text=text)))["definition"]


async def test_a_yaml_file_reads_as_the_loader_reads_it() -> None:
    definition = await _parsed(_YAML)
    assert definition["commands"]["set_state"]["params"]["state"]["values"] == [True, "Auto", False, True]
    assert "responses" not in definition  # a null top-level section is read as absent


async def test_a_json_file_reads_as_json() -> None:
    # PyYAML reads a JSON number without a dot (1e5) as text.
    definition = await _parsed('{"id": "acme_widget", "name": "Acme Widget", "transport": "tcp", "max": 1e5}')
    assert definition["max"] == 100000.0


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("id: [acme_widget\n", "The file is not valid YAML: "),
        ("- acme_widget\n", "The file holds no driver definition: its top level is not a YAML mapping."),
        ("[1, 2]", "The file holds no driver definition: its top level is not a YAML mapping."),
        ("42", "The file holds no driver definition: its top level is not a YAML mapping."),
        ("null", "The file holds no driver definition: its top level is not a YAML mapping."),
        ("", "The file holds no driver definition: its top level is not a YAML mapping."),
        ("{ this: is: not: valid", "The file is not valid YAML: "),
        ("id: acme_widget\nversion: 2024-13-45\n", "The file is not valid YAML: a bare value could not be read"),
        ("id: acme_widget\nlevel: " + "9" * 5000 + "\n", "The file is not valid YAML: a bare value could not be read"),
    ],
)
async def test_text_holding_no_definition_is_refused_in_the_loaders_words(text: str, said: str) -> None:
    with pytest.raises(HTTPException) as refused:
        await _parsed(text)
    assert refused.value.status_code == 422
    assert str(refused.value.detail).startswith(said)


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("id: [acme_widget\n", "The file is not valid YAML: expected ',' or ']', but got '<stream end>' (line 2, column 1)."),
        ("a: b\n c: d\n", "The file is not valid YAML: mapping values are not allowed here (line 2, column 3)."),
    ],
)
async def test_yaml_that_does_not_parse_is_one_line_naming_where(text: str, said: str) -> None:
    # The import dialog and the Installed entry show it as it is.
    with pytest.raises(HTTPException) as refused:
        await _parsed(text)
    assert refused.value.detail == said


def test_the_answer_over_http_is_what_a_read_answers() -> None:
    # A non-finite number goes out as null, as the listing and a read send
    # one, and a map key YAML read as a boolean as its JSON word.
    from fastapi.testclient import TestClient

    from openavc.main import app

    text = _YAML + "default_config: {gain: .inf}\nlabels: {on: lit}\n"
    answer = TestClient(app).post("/api/driver-definitions/parse", json={"text": text})
    assert answer.status_code == 200, answer.text
    definition = answer.json()["definition"]
    assert definition["commands"]["set_state"]["params"]["state"]["values"] == [True, "Auto", False, True]
    assert definition["default_config"] == {"gain": None}
    assert definition["labels"] == {"true": "lit"}
