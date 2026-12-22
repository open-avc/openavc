"""A framing byte above 7F written so that it is sent as two is named.

YAML reads ``"\\xFE"`` in double quotes as the character U+00FE, and every
character goes out as its UTF-8, so the byte FE leaves as C3 BE and the device
never answers. In single quotes the four characters reach the platform's escape
decoder, which makes the one byte. A field that holds framing bytes is named
when it holds such a character; a command's text is not, since a message on a
display may carry an accent.

An invented device (``acme_widget``) throughout.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from openavc.drivers.avcdriver_semantic import validate_driver_issues
from openavc.drivers.check import check_driver_file
from openavc.drivers.driver_loader import read_driver_file
from openavc.drivers.line_ending import decode_delimiter

DRIVER = """
id: acme_widget
name: Acme Widget
manufacturer: Acme
category: utility
version: 1.0.0
transport: tcp
commands:
  noop: {{ label: No-op, send: "{send}" }}
{fields}
"""


def _written(fields: str, send: str = "NOOP") -> dict[str, Any]:
    return yaml.safe_load(DRIVER.format(fields=fields, send=send))


def _warned(definition: dict[str, Any]) -> list[tuple[str, str]]:
    issues = validate_driver_issues(definition, strict=True)
    assert [i for i in issues if i["severity"] == "error"] == []
    return [(i["path"], i["message"]) for i in issues if "sent as two bytes" in i["message"]]


def test_the_two_spellings_are_different_bytes():
    assert decode_delimiter(_written('delimiter: "\\xFE"')["delimiter"]) == b"\xc3\xbe"
    assert decode_delimiter(_written("delimiter: '\\xFE'")["delimiter"]) == b"\xfe"


def test_a_high_byte_in_double_quotes_is_named_with_the_spelling_that_works():
    assert _warned(_written('delimiter: "\\xFE"')) == [(
        "delimiter",
        "delimiter: the character \u00fe is sent as two bytes (C3 BE). To send the byte FE, "
        "write \\xFE (in a driver file, in single quotes: '\\xFE')",
    )]
    assert _warned(_written("delimiter: '\\xFE'")) == []


@pytest.mark.parametrize(("fields", "place"), [
    ('command_prefix: "\\xAA"', "command_prefix"),
    ('command_suffix: "\\xAA"', "command_suffix"),
    ('default_config: { host: "", delimiter: "\\xAA" }', "default_config.delimiter"),
    ('send_frame: { type: length_prefix, header: "\\xAA" }', "send_frame.header"),
    ('send_frame: { type: length_prefix, after_length: "\\xAA" }', "send_frame.after_length"),
    ('auth: { username_prompt: "u", password_prompt: "p", line_ending: "\\xAA" }', "auth.line_ending"),
])
def test_every_field_that_holds_framing_bytes_is_read(fields, place):
    ((path, message),) = _warned(_written(fields))
    assert path == place
    assert message.startswith(f"{place}: the character \u00aa is sent as two bytes (C2 AA)")


def test_the_whole_value_is_respelled_when_it_holds_several():
    """A character that does not print is named by its number."""
    ((_, message),) = _warned(_written('command_prefix: "\\x80\\x01\\r\'\\xFE\\xFE"'))
    assert message == (
        "command_prefix: the characters U+0080, \u00fe are each sent as two bytes (C2 80, C3 BE). "
        "To send the bytes 80, FE, write \\x80, \\xFE (in a driver file, in single quotes: "
        "'\\x80\\x01\\r''\\xFE\\xFE')"
    )
    respelled = message.rsplit("quotes: ", 1)[1][:-1]
    assert decode_delimiter(yaml.safe_load(respelled)) == b"\x80\x01\r'\xfe\xfe"


@pytest.mark.parametrize("written", ['"\\r\\n"', '"\\x7F"', '"\\x03"', "'\\xFE\\x01'", '"\u2014"', '""'])
def test_a_byte_the_two_spellings_agree_on_draws_nothing(written):
    assert _warned(_written(f"delimiter: {written}")) == []


def test_text_in_a_command_may_carry_an_accent():
    assert _warned(_written("", send="MSG caf\u00e9")) == []


@pytest.mark.parametrize("value", [5, ["\u00fe"], {"a": "\u00fe"}, None, True])
def test_a_value_that_is_not_text_is_left_to_the_checks_that_name_it(value):
    issues = validate_driver_issues({**_written(""), "delimiter": value, "send_frame": value, "auth": value})
    assert not [i for i in issues if "sent as two bytes" in i["message"]]
    assert not [i for i in issues if "could not be checked" in i["message"]]


def test_it_is_said_by_the_checker_and_where_the_driver_loads(tmp_path: Path):
    path = tmp_path / "acme_widget.avcdriver"
    path.write_text(DRIVER.format(fields='delimiter: "\\xFE"', send="NOOP"), encoding="utf-8")
    checked = check_driver_file(path)
    assert checked.errors == []
    assert [w for w in checked.warnings if "sent as two bytes" in w]
    read = read_driver_file(path)
    assert read.definition is not None
    assert [n for n in read.notices if "sent as two bytes" in n]


def test_a_python_drivers_delimiter_is_named_in_its_own_spelling(tmp_path: Path):
    """Python reads ``"\\xFE"`` as the same character; the escape is typed with
    its backslash doubled."""
    path = tmp_path / "acme_widget.py"
    path.write_text(
        "from openavc.drivers.base import BaseDriver\n\n\n"
        "class AcmeWidget(BaseDriver):\n"
        "    DRIVER_INFO = {\n"
        "        'id': 'acme_widget', 'name': 'Acme Widget', 'manufacturer': 'Acme',\n"
        "        'category': 'utility', 'version': '1.0.0', 'transport': 'tcp',\n"
        "        'delimiter': '\\xFE',\n"
        "    }\n",
        encoding="utf-8",
    )
    (warning,) = [w for w in check_driver_file(path).warnings if "sent as two bytes" in w]
    assert warning.endswith("write \\xFE (in Python, '\\\\xFE')")
