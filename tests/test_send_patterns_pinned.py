"""What the send-template inversion does at the edges the simulator tests never reach.

``send_regex`` turns a command's ``send`` template back into the regex the
auto-generated simulator matches an incoming line with, and the validator
checks its coverage with. It is the decode twin of ``safe_substitute``: what
the runtime puts on the wire for a template, the inversion of that template
must match. These pin that agreement for each parameter type and format spec,
the capture class each one inverts to (a boolean with a numeric spec among
them), the terminators dropped, the passthrough test, which spec and which
capture group a parameter gets, and that a placeholder name that is not an
identifier is no placeholder to either. On an invented Acme device.
"""

from __future__ import annotations

import enum
import re

import pytest

from openavc.drivers.compiled_protocol import safe_substitute
from openavc.simulator.send_templates import (
    as_written,
    is_passthrough_send,
    send_param_groups,
    send_param_specs,
    send_regex,
    spec_int_base,
)


def _param(ptype: str) -> dict:
    return {"v": {"type": ptype}}


# ── The round trip: what safe_substitute sends, send_regex matches ──


@pytest.mark.parametrize(
    "template, ptype, value",
    [
        ("VOL {v}", "integer", 26),
        ("VOL {v}", "integer", -12),
        ("VOL {v:03d}", "integer", 7),
        ("MVL{v:02X}", "integer", 26),
        ("MVL{v:x}", "integer", 255),
        ("OCT{v:o}", "integer", 8),
        ("BIN{v:08b}", "integer", 5),
        ("CH{v}", "child_id", 3),
        ("CH{v:02d}", "child_id", 3),
        ("CH{v:X}", "child_id", 12),
        ("LVL {v}", "number", -7.5),
        ("LVL {v:.1f}", "number", 2.25),
        ("FLAG{v:d}", "boolean", True),
        ("FLAG{v:02d}", "boolean", False),
        ("FLAG{v:02X}", "boolean", True),
        ("FLAG{v}", "boolean", "true"),
        ("FLAG{v}", "boolean", 0),
        ("NAME {v}", "string", "Lead (Vox)"),
        ("s({v})*", "string", "a.b"),
        ("SEL{v}", "enum", "HDMI1"),
    ],
)
def test_the_inversion_matches_what_the_substitution_sends(template, ptype, value):
    params = _param(ptype)
    wire = safe_substitute(template, {"v": value})
    assert re.fullmatch(send_regex(template, params), wire)


@pytest.mark.parametrize(
    "template, ptype, value, wire",
    [
        # A Python bool fills a bare placeholder as "True": the inversion's
        # word set is lower case, so the line goes unmatched.
        ("FLAG{v}", "boolean", True, "FLAGTrue"),
        # An integer captured as a run of digits never takes a sign, and a
        # hex value with a sign is not a run of hex digits.
        ("CH{v}", "child_id", -3, "CH-3"),
        ("MVL{v:02X}", "integer", -26, "MVL-1A"),
        # Exponent notation is not a run of digits and dots.
        ("LVL {v:e}", "number", 1.5, "LVL 1.500000e+00"),
    ],
)
def test_where_the_inversion_does_not_match_the_substitution(template, ptype, value, wire):
    assert safe_substitute(template, {"v": value}) == wire
    assert not re.fullmatch(send_regex(template, _param(ptype)), wire)


# ── The capture class each parameter type and spec inverts to ──


@pytest.mark.parametrize(
    "spec, capture",
    [
        ("", r"(true|false|0|1)"),
        ("d", r"(\d+)"),
        ("02d", r"(\d+)"),
        ("x", r"([0-9a-fA-F]+)"),
        ("02X", r"([0-9a-fA-F]+)"),
        ("#x", r"([0-9a-fA-F]+)"),
        ("o", r"([0-7]+)"),
        ("08b", r"([01]+)"),
        ("s", r"(true|false|0|1)"),
        (">3", r"(true|false|0|1)"),
        ("c", r"(true|false|0|1)"),
        ("e", r"(true|false|0|1)"),
    ],
)
def test_a_boolean_inverts_by_its_spec(spec, capture):
    template = "F{v:" + spec + "}" if spec else "F{v}"
    assert send_regex(template, _param("boolean")) == "F" + capture


def test_an_empty_spec_is_a_bare_placeholder():
    assert send_regex("F{v:}", _param("boolean")) == r"F(true|false|0|1)"
    assert send_regex("F{v:}", _param("integer")) == r"F(-?\d+)"


@pytest.mark.parametrize(
    "ptype, captures",
    [
        ("integer", [r"(-?\d+)", r"([0-9a-fA-F]+)", r"([0-7]+)", r"([01]+)", r"(-?\d+)", r"(-?\d+)"]),
        ("child_id", [r"(\d+)", r"([0-9a-fA-F]+)", r"([0-7]+)", r"([01]+)", r"(\d+)", r"(\d+)"]),
        ("number", [r"(-?[\d.]+)"] * 6),
        ("string", [r"(.+)"] * 6),
        ("enum", [r"(.+)"] * 6),
        ("acme_kind", [r"(.+)"] * 6),
    ],
)
def test_each_type_inverts_by_its_spec(ptype, captures):
    specs = ["", "X", "o", "b", "03d", ".1f"]
    got = [send_regex("{v:" + s + "}" if s else "{v}", _param(ptype)) for s in specs]
    assert got == captures


def test_a_param_with_no_type_or_no_definition_is_a_string():
    assert send_regex("A{v}", {"v": "not a definition"}) == "A(.+)"
    assert send_regex("A{v}", {"v": {}}) == "A(.+)"


def test_every_regex_special_in_the_literal_text_is_escaped():
    assert send_regex("^$.*+?|[]{}()\\", {}) == r"\^\$\.\*\+\?\|\[\]\{\}\(\)\\"


def test_each_occurrence_is_its_own_capture_and_an_undeclared_token_is_text():
    params = {"a": {"type": "integer"}, "b": {"type": "string"}}
    assert send_regex("{a}{x}{b}{a}", params) == r"(-?\d+)\{x\}(.+)(-?\d+)"


# ── Terminators ──


@pytest.mark.parametrize(
    "template, expected",
    [
        ("X \\r\\n", "X"),
        ("X\r\n\\r", "X"),
        ("X\\n \\r ", "X"),
        ("\\r", ""),
        ("  ", ""),
        ("X\\x0D\\x0a", "X"),
        # Only trailing ones go; one mid-template is the character it names.
        ("X\\r\\n\\rY\\r", "X\r\n\rY"),
    ],
)
def test_trailing_terminators_are_dropped(template, expected):
    assert send_regex(template, {}) == expected


def test_an_escaped_backslash_before_an_r_is_text_and_not_a_terminator():
    """What the driver sends for it is a backslash and an ``r``."""
    assert re.fullmatch(send_regex("X\\\\r", {}), "X\\r")


def test_a_line_that_is_already_the_one_that_arrives_keeps_its_backslashes():
    """An HTTP request's body writes escapes of its own (JSON's)."""
    body = 'POST /x {"note": "a\\nb"}'
    assert re.fullmatch(send_regex(body, {}, reads=as_written), body)
    assert is_passthrough_send("{c}\\r", {"c": {}}, as_written) is False


# ── Passthrough ──


@pytest.mark.parametrize(
    "template, expected",
    [
        ("{c}\\r", True),
        (" {c:02d} \\n ", True),
        ("{c}", True),
        ("{c}\r\n", True),
        ("{d}", False),
        ("X{c}", False),
        ("{c}{c}", False),
        ("{c:{x}}", False),
        ("", False),
    ],
)
def test_a_passthrough_is_one_declared_param_and_its_terminators(template, expected):
    assert is_passthrough_send(template, {"c": {}}) is expected


# ── Which spec and which capture group a param gets ──


def test_a_param_takes_the_spec_of_its_first_occurrence():
    specs = send_param_specs("{v:02X}{v:d}{volume:03d}", {"v": {}, "volume": {}, "vol": {}})
    assert specs == {"v": "02X", "volume": "03d", "vol": ""}


def test_a_param_takes_its_first_occurrences_group_in_template_order():
    assert send_param_groups("{a}{x}{b}{a}", {"a": {}, "b": {}}) == {"a": 1, "b": 2}
    assert send_param_groups("{b}{a:02d}", {"a": {}, "b": {}}) == {"b": 1, "a": 2}


def test_an_empty_spec_still_counts_as_the_params_placeholder():
    assert send_param_specs("{v:}", {"v": {}}) == {"v": ""}
    assert send_param_groups("{a:}{b}", {"a": {}, "b": {}}) == {"a": 1, "b": 2}


def test_a_placeholder_name_that_is_not_an_identifier_is_neither_filled_nor_inverted():
    # The fill and the inversion read one token, so a name that is not an
    # identifier goes out as typed and is matched as typed, and the group
    # numbering counts only the placeholders the inversion captures.
    assert safe_substitute("A{1x}B", {"1x": 5}) == "A{1x}B"
    assert send_regex("A{1x}B", {"1x": {"type": "integer"}}) == r"A\{1x\}B"
    assert safe_substitute("A{été}B", {"été": 5}) == "A{été}B"
    assert send_regex("A{été}B", {"été": {"type": "integer"}}) == "A\\{été\\}B"
    assert send_param_groups("{1x}{a}", {"1x": {}, "a": {}}) == {"a": 1}
    assert send_regex("{1x}{a}", {"1x": {}, "a": {}}) == r"\{1x\}(.+)"
    assert send_param_specs("{1x:02d}{a:x}", {"1x": {}, "a": {}}) == {"1x": "", "a": "x"}


@pytest.mark.parametrize(
    "spec, base",
    [("X", 16), ("#x", 16), ("x", 16), ("o", 8), (">8b", 2), ("d", None), ("c", None), ("", None)],
)
def test_the_base_an_integer_spec_puts_on_the_wire(spec, base):
    assert spec_int_base(spec) == base


# ── A read-back line's placeholders (the same token, read off a query) ──


def test_a_read_back_names_its_child_id_param_as_child_id_and_keeps_the_spec():
    from openavc.simulator.reread_queries import read_back_queries

    definition = {
        "child_entity_types": {"zone": {"state_variables": {"level": {"type": "integer"}}}},
        "commands": {
            "set": {
                "send": "Z{ch} {level}",
                "params": {
                    "ch": {"type": "child_id", "child_type": "zone"},
                    "level": {"type": "integer"},
                },
                "sets": {"level": "{level}"},
                "read_back": [
                    "Z{ch:}?", "Z{ch}?", "Z{ch:02d}?", "Z{ch}{ch:x}?",
                    "Z{ch:{x}}?", "Z{chx}?", "Z{1}?",
                ],
            }
        },
    }
    each = {"each_child": "zone", "query_for": "level"}
    assert read_back_queries(definition) == [
        {**each, "send": "Z{child_id:}?"},
        {**each, "send": "Z{child_id}?"},
        {**each, "send": "Z{child_id:02d}?"},
        {**each, "send": "Z{child_id}{child_id:x}?"},
        # No declared param in it: a line of its own, as written.
        "Z{ch:{x}}?",
        "Z{chx}?",
        "Z{1}?",
    ]


# ── A declared type that is not a plain name ──


class _AcmeKind(str, enum.Enum):
    INT = "integer"


@pytest.mark.parametrize(
    "ptype, bare, hex_spec",
    [
        # A hand-written type that is not a name captures the rest of the field.
        (["integer"], "LVL (.+)", "LVL (.+)"),
        ({"type": "integer"}, "LVL (.+)", "LVL (.+)"),
        (["boolean"], "LVL (.+)", "LVL (.+)"),
        # A text value equal to a type name is that type, however it hashes.
        (_AcmeKind.INT, r"LVL (-?\d+)", "LVL ([0-9a-fA-F]+)"),
    ],
)
def test_a_type_that_is_not_a_plain_name_is_compared_not_looked_up(ptype, bare, hex_spec):
    params = {"x": {"type": ptype}}
    assert send_regex("LVL {x}", params) == bare
    assert send_regex("LVL {x:02X}", params) == hex_spec


def test_the_simulator_builds_a_handler_for_a_param_typed_as_a_list():
    from openavc.simulator.yaml_auto import YAMLAutoSimulator

    driver = {
        "id": "acme_amp",
        "transport": "tcp",
        "delimiter": "\\r",
        "state_variables": {"level": {"type": "integer"}},
        "commands": {"set_level": {"send": "LVL {x}", "params": {"x": {"type": ["integer"]}}}},
        "responses": [],
    }
    sim = YAMLAutoSimulator(device_id="acme1", config={}, driver_def=driver)
    assert [(h.name, h.pattern.pattern, h.state_changes, h.response_var) for h in sim._command_handlers] == [
        ("set_level", "^LVL (.+)$", {"level": 1}, "level"),
    ]
