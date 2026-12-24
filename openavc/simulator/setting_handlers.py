"""How a generated simulator answers a ``device_settings`` write: each
setting's ``write`` read into the handler a command would get
(command_handler), so a write is matched, lands in its variable and is
reported back.

A setting's ``write`` carries the same templates a command's ``send`` does,
and its ``state_key`` names where the value lands, so the pair is everything
a handler needs. Without one, a write reached the end of the dispatch chain
and was dropped as an unrecognized command. The rules worth knowing before
changing anything here:

* **Reporting the value back is the point.** A setting write waits for the
  device to say the value took, so a handler that changed state silently
  would leave the setting pending forever and re-sent on every connect. The
  reply comes from the ``responses:`` rule the real driver reads the
  device's report with.
* **The write form is the runtime's** (``command_form``, which
  ``setting_writes.py`` asks too): an ``address`` write is OSC and never
  reaches this chain (OSC answers from the response address map), then
  ``path`` / ``method`` is HTTP, predicted as the line the request arrives
  as (``http_request_line.sent_line``: POST by default, ``query_params``
  included, a JSON body written compactly as the client writes it, so a
  value carried in the query or the body is captured), then ``send``. A
  field that is null or empty chooses nothing, on both sides.
* **No command_prefix.** ``set_device_setting`` substitutes, escape-decodes,
  applies ``send_frame`` and sends; it never adds the prefix a command gets,
  so neither does the pattern.
* **One line carries the value.** A write may be a set and a read-back sent
  as one blob that arrives as separate lines: only the segment holding
  ``{value}`` is the write. Its ``{config_field}`` placeholders are filled
  from the instance's config, as the driver fills them, before the pattern
  is built.
* **The capture follows the setting's type**, except that a setting with a
  ``map`` writes the device's own words, so it captures like a string and
  the word is read back.

It logs as yaml_auto, whose log the validator mutes while it builds a
simulator.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterator
from typing import Any

from openavc.drivers.command_form import command_form
from openavc.drivers.compiled_protocol import conversion_of, safe_substitute
from openavc.drivers.http_commands import request_target
from openavc.drivers.setting_model import read_setting
from openavc.drivers.spec import placeholder_names
from openavc.simulator.command_handler import CommandHandler
from openavc.simulator.driver_sends import with_config
from openavc.simulator.http_request_line import sent_line
from openavc.simulator.send_templates import (
    as_it_arrives,
    as_written,
    send_param_specs,
    send_regex,
    spec_int_base,
    words_read,
)
from openavc.transport.binary_helpers import sent_text

logger = logging.getLogger("openavc.simulator.yaml_auto")

#: A setting's declared type, read as the command-parameter type whose capture
#: matches the same wire form. `enum` and `float` have no param equivalent: an
#: enum's members are wire tokens of any shape, so it captures like a string,
#: and a float captures like a number.
_SETTING_PARAM_TYPE: dict[str, str] = {
    "string": "string",
    "integer": "integer",
    "number": "number",
    "float": "number",
    "boolean": "boolean",
    "enum": "string",
}


def setting_handlers(
    driver_def: dict,
    instance_config: Callable[[], dict],
    var_def_for_key: Callable[[str], dict],
) -> Iterator[CommandHandler]:
    """A handler for each setting whose write reaches the command chain, in
    the order the driver declares them. ``instance_config`` gives the fields
    a write's placeholders are filled from, asked only for a line that has
    one; ``var_def_for_key`` gives a state key's variable."""
    settings = driver_def.get("device_settings") or {}
    if not isinstance(settings, dict):
        return
    for name, entry in settings.items():
        handler = _handler(name, entry, instance_config, var_def_for_key)
        if handler is not None:
            yield handler


def _handler(
    name: str,
    entry: Any,
    instance_config: Callable[[], dict],
    var_def_for_key: Callable[[str], dict],
) -> CommandHandler | None:
    """One setting's handler, or None when its write never reaches this chain
    or puts no value on the wire."""
    line = _value_line(entry, instance_config)
    if line is None:
        return None
    value_map = _value_map(entry)
    params = {"value": {"type": _capture_type(entry, value_map)}}
    pattern = _pattern(name, line, params)
    if pattern is None:
        return None
    state_key = read_setting(name, entry).state_key
    base = spec_int_base(send_param_specs(line, params).get("value", ""))
    conversion = conversion_of(var_def_for_key(state_key))
    return CommandHandler(
        name=f"setting:{name}",
        pattern=pattern,
        state_changes={state_key: 1},
        response_var=state_key,
        group_bases={1: base} if base else {},
        group_conversions={1: conversion} if conversion else None,
        group_value_maps={1: value_map} if value_map else None,
    )


def _value_line(entry: Any, instance_config: Callable[[], dict]) -> str | None:
    """The line of a setting's write that carries the value, or None."""
    if not isinstance(entry, dict):
        return None
    write = entry.get("write")
    if not isinstance(write, dict):
        return None
    if command_form(write, "setting_write") == "http":
        line = _http_line(write, instance_config())
        # A write whose request names no {value} sets nothing it can read.
        return line if line and "value" in placeholder_names(line) else None
    template = write_template(write)
    if not template:
        return None
    # None when every segment was a query, or config substitution left
    # nothing addressable: a handler with no {value} capture would set the
    # state key to nothing on every match.
    return wire_line(template, instance_config)


def write_template(write: dict, config: dict | None = None) -> str | None:
    """The line a ``device_settings`` write puts on this transport, in the
    form the runtime writes it (``command_form``): an HTTP write's request as
    its line arrives (``_http_line``, ``config`` filled in), a line's
    ``send`` as written; None for an OSC write, which never reaches this
    chain, and an empty one."""
    form = command_form(write, "setting_write")
    if form == "http":
        return _http_line(write, config or {})
    return _filled(write.get("send")) if form == "raw" else None


#: The name a write's value fills, which the config never fills.
_VALUE = {"value": {}}


def _http_line(write: dict, config: dict) -> str | None:
    """An HTTP write as the line it arrives as (``http_request_line.sent_line``):
    POST when it names no method and the root when it names no path
    (``request_target``), ``config`` filled into the path, the body and each
    query value as the driver fills them (``driver_sends.with_config``),
    ``{value}`` left for the capture; None for a request the client will not
    build."""
    method, path = request_target(write, "POST")
    query = write.get("query_params")
    if isinstance(query, dict):
        query = {key: with_config(value, config, _VALUE) for key, value in query.items()}
    body = with_config(write.get("body"), config, _VALUE)
    return sent_line(method, with_config(path, config, _VALUE), query, body)


def _filled(value: Any) -> str | None:
    """A write field that is text with something in it, else None."""
    return value if isinstance(value, str) and value else None


def wire_line(template: str, instance_config: Callable[[], dict]) -> str | None:
    """The one segment of a write that holds ``{value}`` (the one name the
    runtime always fills with the value being written, with or without a
    format spec), its config placeholders filled from the instance's config
    as the driver fills them, stripped; None when no segment holds it. Its
    escapes read as the line the driver's bytes arrive as
    (``binary_helpers.sent_text``). ``{value}`` is never a config key: it is
    left for ``send_regex`` to turn into the capture."""
    segments = [
        s for s in sent_text(template).replace("\r", "\n").split("\n")
        if s.strip()
    ]
    wire = next((s for s in segments if "value" in placeholder_names(s)), None)
    if wire is None:
        return None
    if "{" in wire:
        fields = instance_config()
        fields.pop("value", None)
        wire = safe_substitute(wire, fields)
    return wire.strip() or None


def _value_map(entry: dict) -> dict | None:
    """The setting's value -> device word table, when it declares one, each
    word as the write that carries it arrives (``send_templates.words_read``)."""
    value_map = entry.get("map")
    if not isinstance(value_map, dict) or not value_map:
        return None
    is_http = command_form(entry["write"], "setting_write") == "http"
    return words_read(value_map, as_written if is_http else as_it_arrives)


def _capture_type(entry: dict, value_map: dict | None) -> str:
    """The param type whose capture matches what the write puts on the
    wire: the setting's own type, or a string for a mapped setting's word."""
    if value_map:
        return "string"
    return _SETTING_PARAM_TYPE.get(str(entry.get("type", "")), "string")


def _pattern(name: str, line: str, params: dict) -> re.Pattern | None:
    # The line is already the one that arrives (``wire_line``, ``_http_line``).
    pattern_str = send_regex(line, params, reads=as_written)
    try:
        return re.compile(f"^{pattern_str}$")
    except re.error:
        logger.warning("Invalid regex from setting '%s': %s", name, pattern_str)
        return None
