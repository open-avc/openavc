"""A Generic device's inline protocol, as a generated simulator plays it.

A Generic device writes its commands, responses and state variables in the
device's config (the no-code Commands & Responses editor), not in a driver
file. The simulator merges them into the definition it builds from, and
answers two things a file driver's simulator never does:

* **The device's own words set its state.** Such a device often uses one
  string both to set a value and to report it ("PWR ON"), so a line the
  panel sends that matches one of its response patterns applies that rule's
  state changes and is echoed back as the device's confirmation.
* **An HTTP device's status poll.** A command marked Poll is answered with
  one JSON body holding every JSON field's current value, a dotted key
  nested the way the driver reads it. A device with no JSON field answers
  nothing: a body none of its responses read would only look like the wrong
  driver.

The rules worth knowing before changing anything here: the device's
protocol is merged over its driver's file by the driver's own merge
(``drivers.inline_merge.own_protocol``), handed the settings the running
driver merges with, so the simulator holds the definition the driver does:
the same commands, framed as the driver frames a command the device
authored, the same replies, as the driver reads them, and the same state
variables. Its ``authored`` names say which commands the device wrote, so
they are not framed again as file commands. A device that authors none of
its protocol is not an inline one, and the definition is used as it is.

It logs as yaml_auto, whose log the validator mutes while it builds a
simulator.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any, NamedTuple

from openavc.drivers.command_form import command_form
from openavc.drivers.http_commands import request_target
from openavc.drivers.inline_merge import own_protocol
from openavc.drivers.pattern_fill import declared_defaults
from openavc.drivers.reply_rule import REGEX, read_reply_rule
from openavc.simulator.reply_rules import mappings_to_set
from openavc.simulator.http_request_line import ANY_BODY, sent_line
from openavc.simulator.send_templates import placeholder_pattern

logger = logging.getLogger("openavc.simulator.yaml_auto")


class InlineDevice(NamedTuple):
    """What a simulator builds from: its ``definition``, with the device's
    own protocol merged over the file (the file's as it is when it authors
    none); whether it is an ``inline`` device, one that speaks a protocol of
    its own on its link (IR codes alone are not: they go out through its
    bridge); and the names of the commands the device ``authored``, already
    framed."""

    definition: dict
    inline: bool
    authored: frozenset[str]


def merge_inline_protocol(driver_def: dict, config: dict | None) -> InlineDevice:
    """The device's own protocol over its driver's file, by the driver's own
    merge (``inline_merge.own_protocol``), handed the settings the running
    driver merges with: the driver's ``default_config`` under the device's
    own."""
    own = own_protocol(driver_def, {**declared_defaults(driver_def), **(config or {})})
    if own is None:
        return InlineDevice(driver_def, False, frozenset())
    return InlineDevice(own.definition, not own.ir_only, own.authored)


def response_handlers(responses: list, driver_id: str) -> list[tuple[re.Pattern, dict]]:
    """Each text rule that sets something, as (its whole-line pattern, what
    it sets in the ``set`` shorthand); a pattern that will not compile is
    skipped with a warning."""
    handlers: list[tuple[re.Pattern, dict]] = []
    for match_pattern, set_dict in filter(None, map(_line_rule, responses)):
        try:
            pattern = re.compile(f"^{match_pattern}$")
        except re.error:
            logger.warning(
                "%s: skipping bad inline response pattern %r", driver_id, match_pattern
            )
            continue
        handlers.append((pattern, set_dict))
    return handlers


def _line_rule(resp: Any) -> tuple[str, dict] | None:
    """A text rule's pattern and what it sets, its ``mappings:`` and its
    ``set:`` read as the driver reads them (``reply_rule``) into the ``set``
    shorthand; None for a rule of another form, with no pattern or setting
    nothing."""
    if not isinstance(resp, dict):
        return None
    rule = read_reply_rule(resp)
    if rule.form != REGEX:
        return None
    set_dict = mappings_to_set(list(rule.mappings))
    match_pattern = resp.get("match", "")
    return (match_pattern, set_dict) if match_pattern and set_dict else None


def json_fields(driver_def: dict) -> list[dict]:
    """The JSON fields a status poll answers with: every JSON rule's mapping
    that names a state and a key, other than a ``contains`` test."""
    state_vars = driver_def.get("state_variables") or {}
    fields: list[dict] = []
    for resp in driver_def.get("responses") or []:
        if isinstance(resp, dict) and resp.get("json"):
            fields.extend(m for m in read_reply_rule(resp, state_vars).mappings if _answered(m))
    return fields


def _answered(mapping: dict) -> bool:
    if "contains" in mapping:
        return False
    return bool(mapping.get("state") and mapping.get("key"))


def json_polls(driver_def: dict) -> list[re.Pattern]:
    """The line each HTTP command marked Poll arrives as (``METHOD
    /path?query``, with or without a body section); a ``{placeholder}`` in
    it matches whatever the driver filled in. A poll the client will not
    build has none."""
    patterns = (
        _poll_pattern(cmd)
        for cmd in (driver_def.get("commands") or {}).values()
        if _is_http_poll(cmd)
    )
    return [pattern for pattern in patterns if pattern is not None]


def _is_http_poll(cmd: Any) -> bool:
    """A polled command the runtime sends as an HTTP request (``command_form``)."""
    return command_form(cmd) == "http" and bool(cmd.get("poll"))


def _poll_pattern(cmd: dict) -> re.Pattern | None:
    """The line the poll's request arrives as (``http_request_line``), its
    query included; a placeholder matches whatever was filled in."""
    line = sent_line(*request_target(cmd), cmd.get("query_params"))
    if line is None:
        return None
    pattern = placeholder_pattern(line, lambda m: r"[^\s|]+")
    return re.compile(f"^{pattern}{ANY_BODY}$")


def json_body(fields: list[dict], get_state: Callable[[str], Any]) -> bytes:
    """A JSON body holding each field's current value, a dotted key nested
    the way the driver reads it; a field with no value, or a key with no
    name in it, is left out."""
    body: dict[str, Any] = {}
    for mapping in fields:
        value = get_state(mapping["state"])
        segments = [s for s in str(mapping["key"]).split(".") if s]
        if value is None or not segments:
            continue
        _place(body, segments, value)
    return json.dumps(body).encode()


def _place(body: dict, segments: list[str], value: Any) -> None:
    """``value`` at the end of the path ``segments`` names, making each
    object on the way; a value in the way of a nested key is replaced."""
    node = body
    for seg in segments[:-1]:
        if not isinstance(node.get(seg), dict):
            node[seg] = {}
        node = node[seg]
    node[segments[-1]] = value
