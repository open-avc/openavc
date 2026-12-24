"""Inline-protocol parsing for the no-code Generic devices.

A Generic device can carry its own ``commands`` / ``responses`` /
``state_variables`` in its project-file config; these are merged over the
(usually empty) driver-file definition so the existing ConfigurableDriver
engine runs a config-authored protocol. The helpers here coerce the friendly,
possibly hand- or AI-authored config shapes into the engine's canonical forms.

Pure and stdlib-only on purpose: the one merge of a device's own protocol
(``openavc.drivers.inline_merge.own_protocol``), which the driver runtime and
the device simulator both ask, reads the config through these, so they must
not pull in the driver runtime or transport stack.

Each row of a device's own protocol is read once, here: ``read_command``,
``read_response``, ``read_state_variable`` and ``read_ir_code`` are THE
readings, which the normalisers build the engine's forms from and the device
page's editors edit (through ``own_protocol_rows``), so the two never read a
row two ways. A reader never raises: a row the device cannot use says why,
and a normaliser skips it with a warning naming it. An IR code's repeat is
read by the one rule (``ir_code.ir_repeat``).

The public names below are that shared surface — the readers and what they
read with (``own_section``, ``COMMAND_FIELDS``, ``RESPONSE_FIELDS``,
``IR_CODE_FIELDS``), ``canonical_response``, ``normalize_config_*``,
``derive_command_params``, ``declare_command_params``,
``derive_state_vars_from_responses`` and ``normalize_ir_codes``. Everything underscore-prefixed is internal to this
module and free to change: sharing is the whole reason this file exists, so
"private" has to mean something narrower here than "not imported yet".
"""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

from openavc.drivers.ir_code import ir_repeat, ir_repeat_problem
from openavc.drivers.reply_rule import listed_mappings
from openavc.drivers.spec import placeholder_names
from openavc.utils.logger import get_logger

log = get_logger(__name__)


# Capture pattern for the "after a prefix, take the number" response mode:
# an optional sign followed by a run of digits/dot. Matches 42, -3, 21.5 — the
# shapes AV gear reports for volume/levels/counts. Kept as a single flat group
# (no nested group) so the simulator can reverse it into an emit template.
_NUMBER_CAPTURE = r"(-?[\d.]+)"


def _as_dict(raw: Any) -> dict[str, Any]:
    """Coerce a config value that should be a dict.

    Accepts a dict, or a JSON object string (hand- or AI-edited configs
    sometimes store the map as text). Anything else → ``{}`` so a malformed
    value degrades to "no inline protocol" instead of crashing driver init.
    """
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _as_list(raw: Any) -> list[Any]:
    """Coerce a config value that should be a list (dict/JSON-string tolerant)."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            return []
        return parsed if isinstance(parsed, list) else []
    return []


def own_section(config: Any, section: str) -> Any:
    """``section`` of a device's own protocol in ``config`` as its readers
    take it: the replies a list, every other section a map; a JSON text read
    as its value, anything else as empty."""
    raw = config.get(section) if isinstance(config, dict) else None
    return _as_list(raw) if section == "responses" else _as_dict(raw)


#: The fields of a device's own command the device page's editor edits; a
#: command's other keys (its params, headers, help) are kept as written.
COMMAND_FIELDS = ("label", "send", "method", "path", "body", "poll")


class CommandReading(NamedTuple):
    """One of a device's own commands as read: the command's settings
    (``command``, a copy, a text value promoted to ``{"send": ...}``), the
    editor's fields of it and every other key (``kept``), and why the device
    cannot use it (``problem``, the command then None)."""

    command: dict[str, Any] | None
    fields: dict[str, Any]
    kept: dict[str, Any]
    problem: str | None


def read_command(value: Any) -> CommandReading:
    """THE reading of one of a device's own commands: a text value is the
    line it sends (the legacy Generic TCP shape), a mapping is the command's
    settings; anything else the device cannot use."""
    if isinstance(value, str):
        return CommandReading({"send": value}, {"send": value}, {}, None)
    if not isinstance(value, dict):
        return CommandReading(None, {}, {}, "is neither text to send nor a command's settings")
    fields = {k: value[k] for k in COMMAND_FIELDS if k in value}
    kept = {k: v for k, v in value.items() if k not in COMMAND_FIELDS}
    return CommandReading(dict(value), fields, kept, None)


def normalize_config_commands(raw: Any) -> dict[str, Any]:
    """Normalize device-config ``commands`` into the canonical command map.

    Each command is read by ``read_command``, so a migrated config and the
    friendly editor produce identical runtime behavior; one the device
    cannot use is skipped with a warning. Each is a copy, as written: how a
    device's own command is framed is ``send_framing.framed_commands``.
    """
    out: dict[str, Any] = {}
    for name, val in _as_dict(raw).items():
        reading = read_command(val)
        if reading.command is None:
            log.warning("inline command %r %s; skipped", name, reading.problem)
            continue
        out[str(name)] = reading.command
    return out


def derive_command_params(
    send: str, config_keys: set[str], existing: Any,
) -> dict[str, Any]:
    """Auto-declare a string param for each ``{placeholder}`` in a send string.

    So a friendly-editor command like ``VOL {level}`` prompts for ``level`` in
    the Send Command card and substitutes it at send time — without the user
    authoring a params table. Placeholders that name a config field (e.g.
    ``{host}``) are skipped: those resolve from config, not a prompt. Explicit
    params already declared on the command are preserved.
    """
    params: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    for ph in placeholder_names(send):
        if ph in config_keys or ph in params:
            continue
        params[ph] = {"type": "string"}
    return params


def declare_command_params(
    commands: dict[str, dict[str, Any]], config_keys: set[str],
) -> None:
    """Give every command a param for each ``{placeholder}`` it carries, in
    place: its send string (byte-stream) plus its path and body (HTTP), where
    placeholders can appear. ``derive_command_params`` decides which."""
    for cmd in commands.values():
        source = " ".join(
            str(cmd[f]) for f in ("send", "path", "body") if isinstance(cmd.get(f), str)
        )
        if "{" in source:
            cmd["params"] = derive_command_params(source, config_keys, cmd.get("params"))


#: The fields of one of a device's IR codes the IR Codes editor edits; a
#: code's other keys are kept as written.
IR_CODE_FIELDS = ("label", "pronto", "repeat")


class IrCodeReading(NamedTuple):
    """One of a device's IR codes as read: the command it becomes
    (``command``, None when the device cannot use it), the editor's fields
    of it (``IR_CODE_FIELDS``: its label, defaulting to its name, its code,
    and its repeat as the rule reads it) and every other key (``kept``), and
    what the device page says of it (``problem``): why the device cannot use
    it, or how the rule reads a repeat it does not take as written."""

    command: dict[str, Any] | None
    fields: dict[str, Any]
    kept: dict[str, Any]
    problem: str | None


def read_ir_code(name: str, value: Any) -> IrCodeReading:
    """THE reading of one of a device's IR codes, ``name`` its command name:
    a mapping of its label, its code as Pronto text and its repeat
    (``ir_code.ir_repeat``). One with no code to send, or that is not a
    mapping, the device cannot use. The bridge driver judges the Pronto text
    when it sends."""
    if not isinstance(value, dict):
        return IrCodeReading(None, {}, {}, "is not a code's settings (its label, code and repeat)")
    pronto = value.get("pronto")
    pronto = pronto if isinstance(pronto, str) else ""
    repeat = ir_repeat(value.get("repeat"))
    fields = {"label": value.get("label", name), "pronto": pronto, "repeat": repeat}
    kept = {k: v for k, v in value.items() if k not in IR_CODE_FIELDS}
    if not pronto.strip():
        return IrCodeReading(None, fields, kept, "has no code to send; learn or paste its code, or remove it")
    command = {"label": fields["label"], "params": {}, "ir": {"pronto": pronto, "repeat": repeat}}
    return IrCodeReading(command, fields, kept, ir_repeat_problem(value.get("repeat")))


def normalize_ir_codes(raw: Any) -> dict[str, Any]:
    """Normalize an ``ir_codes`` map into canonical IR command definitions.

    An IR device's code-set is a map of ``{name: {label, pronto, repeat}}``
    (authored per-device in the device config, or shipped as a community IR
    driver's ``default_config.ir_codes``). Each entry, read by
    ``read_ir_code``, becomes a command with an ``ir`` payload the runtime
    emits through the bound bridge: the same command surface as any other
    device command, so panel buttons and macros bind to it via
    ``do: device.command`` with no IR-specific UI. One the device cannot use
    is skipped with a warning; a repeat the rule does not take as written is
    sent as the rule reads it, with a warning.
    """
    out: dict[str, Any] = {}
    for name, val in _as_dict(raw).items():
        reading = read_ir_code(str(name), val)
        if reading.problem:
            log.warning("IR code %r %s%s", name, reading.problem, "" if reading.command else "; skipped")
        if reading.command is not None:
            out[str(name)] = reading.command
    return out


def read_state_variable(value: Any) -> dict[str, Any] | None:
    """THE reading of one of a device's own state variables: a mapping is
    its declaration, a text value its type (``{name: "integer"}``); None
    for anything else, which the device cannot use."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        return {"type": value}
    return None


#: Why the device cannot use a state variable ``read_state_variable`` reads
#: as None.
STATE_VARIABLE_UNREAD = "is neither a type nor a variable's settings"


def normalize_config_state_vars(raw: Any) -> dict[str, Any]:
    """Normalize device-config ``state_variables`` into the canonical schema,
    each read by ``read_state_variable``; one the device cannot use is
    skipped with a warning."""
    out: dict[str, Any] = {}
    for name, val in _as_dict(raw).items():
        declared = read_state_variable(val)
        if declared is None:
            log.warning("inline state variable %r %s; skipped", name, STATE_VARIABLE_UNREAD)
            continue
        out[str(name)] = declared
    return out


#: The friendly ways to read a reply, each with the fields it reads, in the
#: order the device page's editor shows them: what ``read_response`` returns
#: in ``fields`` for a row in that mode, and all the editor writes back.
#:   - ``contains``:      reply contains ``text`` -> set ``state`` = ``value``
#:   - ``prefix_number``: number after ``prefix`` -> ``state`` (numeric)
#:   - ``prefix_text``:   text after ``prefix`` (rest of line) -> ``state``
#:   - ``regex``:         raw ``pattern`` + capture ``group`` -> ``state``
#:   - ``json``:          one ``field`` of a JSON body (dot path allowed)
RESPONSE_FIELDS: dict[str, tuple[str, ...]] = {
    "contains": ("text", "state", "value", "type"),
    "prefix_number": ("prefix", "state", "type"),
    "prefix_text": ("prefix", "state", "type"),
    "regex": ("pattern", "group", "state", "type"),
    "json": ("field", "state", "type"),
}

# Each field's other spellings, which a hand- or AI-authored row may use;
# read once, so the editor writes the field by its own name.
_SPELLINGS: dict[str, tuple[str, ...]] = {
    "text": ("contains",),
    "prefix": ("after",),
    "pattern": ("match",),
    "field": ("key",),
}

# The keys that say which mode a row is in when it names none.
_MODE_HINTS = ("mode", "number", "json")


class ResponseReading(NamedTuple):
    """One of a device's own reply rules as read: its friendly ``mode`` and
    that mode's ``fields`` (``RESPONSE_FIELDS``, other spellings read), or
    no mode for a rule written in the engine's own form (``mappings`` or
    ``set``), which is kept whole; every other key (``kept``, a ``map`` among
    them); and why the device cannot use it (``problem``)."""

    mode: str | None
    fields: dict[str, Any]
    kept: dict[str, Any]
    problem: str | None


# The mode a row that names none is read in, by the first of these fields
# it holds, in this order.
_MODE_BY_FIELDS = (
    (("contains", "text"), "contains"),
    (("after", "prefix"), "prefix"),
    (("json", "field"), "json"),
    (("pattern", "match"), "regex"),
)


def _inferred_mode(entry: dict[str, Any]) -> str | None:
    """The mode of a hand- or AI-authored row that names none, from whichever
    friendly field it holds. The editor always writes one."""
    mode = next((m for fields, m in _MODE_BY_FIELDS if any(f in entry for f in fields)), None)
    if mode == "prefix":
        return "prefix_number" if entry.get("number") else "prefix_text"
    return mode


def _field_value(entry: dict[str, Any], field: str) -> Any:
    """``field`` as the reply reader has always read it from ``entry``: the
    text, pattern and JSON field by the first spelling that is filled in
    (the JSON field's ``key`` first), the prefix by the first one written."""
    if field == "prefix":
        return entry.get("prefix", entry.get("after", ""))
    if field == "field":
        return entry.get("key") or entry.get("field") or ""
    if field in _SPELLINGS:
        return entry.get(field) or entry.get(_SPELLINGS[field][0]) or ""
    return entry.get(field)


def _whole_group(value: Any) -> int | None:
    """A capture group as a whole number from 0 up, or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    return value if isinstance(value, int) and value >= 0 else None


def _mode_fields(mode: str, entry: dict[str, Any]) -> dict[str, Any]:
    """The fields of ``mode`` read from ``entry``, each defaulted as the
    reader has always defaulted it."""
    fields = {f: _field_value(entry, f) for f in RESPONSE_FIELDS[mode]}
    fields["state"] = "" if fields["state"] is None else str(fields["state"])
    fields["type"] = fields["type"] or ("number" if mode == "prefix_number" else "string")
    if "value" in fields:
        fields["value"] = entry.get("value", "")
    if "group" in fields:
        fields["group"] = entry.get("group", 1)
    return fields


def _mode_problem(mode: str, fields: dict[str, Any]) -> str | None:
    """Why a row in ``mode`` with ``fields`` cannot be used, or None."""
    blank = {f for f in ("text", "pattern", "field") if f in fields and not str(fields[f])}
    if blank:
        return {
            "text": "has no text to look for",
            "pattern": "has no pattern to match",
            "field": "names no JSON field",
        }[blank.pop()]
    if not fields["state"].strip():
        return "sets no variable"
    if "group" in fields and _whole_group(fields["group"]) is None:
        return "names a capture group that is not a whole number"
    return None


def read_response(entry: Any) -> ResponseReading:
    """THE reading of one of a device's own reply rules (``ResponseReading``):
    the runtime builds the engine's rule from it (``canonical_response``) and
    the device page's editor edits it, so the two never read a row two ways.
    Never raises: a row the device cannot use says why."""
    if not isinstance(entry, dict):
        return ResponseReading(None, {}, {}, "is not a reply rule")
    if "mappings" in entry or "set" in entry:
        return ResponseReading(None, {}, dict(entry), None)
    mode = entry.get("mode") or _inferred_mode(entry)
    if mode not in RESPONSE_FIELDS:
        return ResponseReading(None, {}, dict(entry), _unknown_mode(mode))
    return _friendly_reading(mode, entry)


def _unknown_mode(mode: Any) -> str:
    if mode:
        return f"reads a reply as {mode!r}, which is not a way to read one"
    return "says nothing to look for"


def _friendly_reading(mode: str, entry: dict[str, Any]) -> ResponseReading:
    """A row in one of the friendly ``mode``s: its fields, and every key the
    mode does not read, under any spelling, kept."""
    fields = _mode_fields(mode, entry)
    read = set(_MODE_HINTS) | set(RESPONSE_FIELDS[mode])
    read.update(s for f in RESPONSE_FIELDS[mode] for s in _SPELLINGS.get(f, ()))
    kept = {k: v for k, v in entry.items() if k not in read}
    return ResponseReading(mode, fields, kept, _mode_problem(mode, fields))


def canonical_response(reading: ResponseReading) -> dict[str, Any] | None:
    """The engine's rule for a row ``read_response`` read: one in the
    engine's own form as written, a friendly one translated (``match`` and
    ``mappings``, or a ``json: true`` set-rule); None for one the device
    cannot use."""
    if reading.problem is not None:
        return None
    if reading.mode is None:
        return reading.kept
    return _ENGINE_RULES[reading.mode](reading.fields, reading.kept)


def _with_map(spec: dict[str, Any], kept: dict[str, Any]) -> dict[str, Any]:
    """``spec`` with the row's value ``map``, when it keeps one."""
    if isinstance(kept.get("map"), dict):
        spec["map"] = kept["map"]
    return spec


def _contains_rule(f: dict[str, Any], _kept: dict[str, Any]) -> dict[str, Any]:
    return {
        "match": re.escape(str(f["text"])),
        "mappings": [{"state": f["state"], "value": f["value"], "type": f["type"]}],
    }


def _prefix_rule(capture: str) -> Any:
    def rule(f: dict[str, Any], _kept: dict[str, Any]) -> dict[str, Any]:
        return {
            "match": re.escape(str(f["prefix"])) + capture,
            "mappings": [{"group": 1, "state": f["state"], "type": f["type"]}],
        }
    return rule


def _regex_rule(f: dict[str, Any], kept: dict[str, Any]) -> dict[str, Any]:
    mapping = _with_map({"group": _whole_group(f["group"]), "state": f["state"], "type": f["type"]}, kept)
    return {"match": str(f["pattern"]), "mappings": [mapping]}


def _json_rule(f: dict[str, Any], kept: dict[str, Any]) -> dict[str, Any]:
    # One field of a JSON-object body by key (dot path allowed). One row =
    # one field; json rows are additive at runtime, so several fields from
    # the same body each populate.
    return {"json": True, "set": {f["state"]: _with_map({"key": str(f["field"]), "type": f["type"]}, kept)}}


# The engine's rule each friendly mode is built as.
_ENGINE_RULES = {
    "contains": _contains_rule,
    "prefix_number": _prefix_rule(_NUMBER_CAPTURE),
    "prefix_text": _prefix_rule(r"(.+)"),
    "regex": _regex_rule,
    "json": _json_rule,
}


def _normalize_one_response(entry: Any) -> dict[str, Any] | None:
    """One row's engine rule (``read_response``, then ``canonical_response``)."""
    return canonical_response(read_response(entry))


def normalize_config_responses(raw: Any) -> list[dict[str, Any]]:
    """Normalize a device-config ``responses`` list into canonical entries,
    each row read by ``read_response``; one the device cannot use is
    skipped with a warning naming it by its place (counting from 1)."""
    out: list[dict[str, Any]] = []
    for place, entry in enumerate(_as_list(raw), start=1):
        reading = read_response(entry)
        canon = canonical_response(reading)
        if canon is None:
            log.warning("inline response %d %s; skipped", place, reading.problem)
            continue
        out.append(canon)
    return out


def derive_state_vars_from_responses(
    responses: list[dict[str, Any]],
) -> dict[str, Any]:
    """Auto-declare a state variable for every ``state`` a response writes.

    So the var seeds an initial value and shows on the device card before the
    first matching reply arrives. The merge (``inline_merge``) keeps only
    those no declaration names: a variable the file or the device declares
    keeps its declaration.
    """
    out: dict[str, Any] = {}
    for resp in responses:
        for m in listed_mappings(resp):
            if not isinstance(m, dict):
                continue
            s = m.get("state")
            if s and str(s) not in out:
                out[str(s)] = {"type": m.get("type", "string")}
        # Set-shorthand rows (incl. json: true) name their state vars as the
        # keys of `set`; seed those too so the var shows before the first reply.
        set_map = resp.get("set")
        if isinstance(set_map, dict):
            for state_key, spec in set_map.items():
                if str(state_key) in out:
                    continue
                vtype = spec.get("type", "string") if isinstance(spec, dict) else "string"
                out[str(state_key)] = {"type": vtype}
    return out
