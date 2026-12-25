"""Render the driver-contract registry into the Programmer IDE's types.

Produces ``openavc/web/programmer/src/api/types.gen.ts``: the driver-definition
interfaces the Builder edits, plus the validator constant tables, all from
the field registry in ``openavc/drivers/spec.py``. The registry decides
WHAT exists (fields, accepted values, which members a driver must write,
docs); the tables in this module decide only how each member is spelled in
TypeScript (a string enum as ``string``, a block by an interface's name, a
loose ``Record``). A field added to the registry therefore appears in the
generated types automatically — mechanically mapped when no presentation
override names it.

The types say what a driver file may hold, not what an editor draft holds
(the Builder's ``DriverDraft`` adds the collections its draft fills in). So
a spelling may be wider than the contract, never narrower, and a member is
required only where the registry requires it or every door refuses a driver
without it (``RUNTIME_REQUIRED``). ``render_types_ts`` refuses to render
anything else: ``ts_type_check`` holds THE rule.

Part of ``python -m openavc.drivers.contract_gen``; pure stdlib.
"""

from __future__ import annotations

import json
import textwrap
from dataclasses import dataclass
from typing import Any, Callable, NamedTuple

from openavc.drivers import ir_code, restart_window, serial_line, spec, truth_words, ts_type_check
from openavc.simulator import reply_delay
from openavc.utils import log_redaction, secret_exits

BANNER = """\
// GENERATED FILE - DO NOT EDIT.
// Rendered from the driver-contract registry (openavc/drivers/spec.py).
// Regenerate with:  python -m openavc.drivers.contract_gen
// A test compares this file against a fresh render, so hand edits fail CI.

"""

# Names for shared definitions when another node references them ($ref).
DEF_TS_NAMES: dict[str, str] = {
    "enumValue": "EnumOption",
    "commandEntry": "DriverCommandDef",
    "udpSendEntry": "DriverUdpSend",
    "paramEntry": "DriverParamDef",
    "actionParamEntry": "DriverParamDef",  # Same editor shape; setup files have a later version floor.
    "oscArg": "DriverOscArg",
    "mappingEntry": "DriverResponseMapping",
    "responseEntry": "DriverResponseDef",
    "childSetEntry": "DriverChildSetEntry",
    "childListEntry": "DriverChildListEntry",
    "eachChildQuery": "DriverEachChildQuery",
    "queryEntry": "DriverQueryEntry",
    "whenStateGate": "DriverWhenState",
    "actionEntry": "DriverActionDef",
    "visibleWhen": "DriverVisibleWhen",
    "visibleWhenCondition": "DriverVisibleWhenCondition",
    "helpBlock": "DriverHelpDef",
    "compatibleModelsEntry": "DriverCompatibleModelsEntry",
    "stateVariableEntry": "DriverStateVarDef",
    "childStateVariableEntry": "DriverChildStateVarDef",
    "childEntityType": "DriverChildEntityType",
    "childInstances": "DriverChildInstances",
    "deviceSettingEntry": "DriverDeviceSettingDef",
    "deviceSettingWrite": "DriverDeviceSettingWrite",
    "simulatorSection": "DriverSimulatorDef",
    "authBlock": "DriverAuthDef",
    "livenessBlock": "DriverLivenessDef",
    "pushBlock": "DriverPushDef",
    "pushSession": "DriverPushSessionDef",
    "pushRegisterEntry": "DriverPushRegisterEntry",
    "routingBlock": "DriverRoutingDef",
    "routingPlane": "DriverRoutingPlane",
    "discoveryBlock": "DriverDiscoveryConfig",
    "amxDdpItem": "DriverDiscoveryAmxDdpFingerprint",
    "wsDiscoveryItem": "DriverDiscoveryWsDiscoveryFingerprint",
    "extractField": "DriverDiscoveryExtractRule",
    "tcpProbe": "DriverDiscoveryProbe",
    "udpProbe": "DriverDiscoveryProbe",
    "frameParser": "DriverFrameParserShape",
    "sendFrame": "DriverSendFrameShape",
}

def _doc_block(doc: str, indent: str) -> str:
    wrapped = textwrap.wrap(doc, width=76 - len(indent))
    if len(wrapped) == 1:
        return f"{indent}/** {wrapped[0]} */\n"
    lines = "\n".join(f"{indent} * {line}" for line in wrapped)
    return f"{indent}/**\n{lines}\n{indent} */\n"


def _union(parts: list[str]) -> str:
    seen: list[str] = []
    for part in parts:
        if part not in seen:
            seen.append(part)
    return " | ".join(seen)


def _scalar_ts(type_name: str, node: dict[str, Any]) -> str:
    if type_name == "string":
        enum = node.get("enum")
        if enum and all(isinstance(v, str) for v in enum):
            return _union([f'"{v}"' for v in enum])
        return "string"
    if type_name in ("integer", "number"):
        return "number"
    if type_name == "boolean":
        return "boolean"
    if type_name == "null":
        return "null"
    if type_name == "array":
        item = node.get("items")
        item_ts = _mechanical_ts(item) if item else "unknown"
        return f"({item_ts})[]" if "|" in item_ts else f"{item_ts}[]"
    if type_name == "object":
        return _object_ts(node)
    raise ValueError(f"unmapped scalar type: {type_name!r}")


def _object_ts(node: dict[str, Any]) -> str:
    """An object node: its declared fields, open to any other key when its
    ``extra`` is true (default_config's fields); else a map of its ``extra``."""
    fields = node.get("fields")
    if fields:
        required = set(node.get("required", ()))
        members = [
            f"{name}{'' if name in required else '?'}: {_mechanical_ts(sub)}"
            for name, sub in fields.items()
        ]
        if node.get("extra") is True:
            members.append("[key: string]: unknown")
        return "{ " + "; ".join(members) + " }"
    extra = node.get("extra")
    if isinstance(extra, dict) and extra.get("any") is not True:
        return f"Record<string, {_mechanical_ts(extra)}>"
    return "Record<string, unknown>"


def _mechanical_ts(node: dict[str, Any]) -> str:
    """Default registry-node -> TypeScript type mapping: a node an interface
    presents by that interface's name, a definition DEF_TS_NAMES names by
    its name, any other definition written out."""
    named = _named_ts(node)
    if named is not None:
        return named
    if "ref" in node:
        return _ref_ts(node["ref"])
    for comb in ("one_of", "any_of"):
        if comb in node:
            return _union([_mechanical_ts(sub) for sub in node[comb]])
    node_type = node.get("type")
    if node_type is None:
        return "unknown"
    if isinstance(node_type, (tuple, list)):
        return _union([_scalar_ts(t, node) for t in node_type])
    return _scalar_ts(node_type, node)


def _named_ts(node: dict[str, Any]) -> str | None:
    """``unknown`` for a node that takes anything, an interface's name for
    the node it presents, else None."""
    if node.get("any") is True:
        return "unknown"
    return _interface_presenting(node)


def _ref_ts(ref: str) -> str:
    """A definition by its name when DEF_TS_NAMES gives one, else written
    out; inside itself, ``unknown`` (no narrower)."""
    if ref in DEF_TS_NAMES:
        return DEF_TS_NAMES[ref]
    if ref in _EXPANDING:
        return "unknown"
    _EXPANDING.add(ref)
    try:
        return _mechanical_ts(spec.DEFS[ref])
    finally:
        _EXPANDING.discard(ref)


_PRESENTED: list[tuple[dict[str, Any], str]] = []
_EXPANDING: set[str] = set()


def _interface_presenting(node: dict[str, Any]) -> str | None:
    """The interface whose source is this very node, if one is."""
    if not _PRESENTED:
        _PRESENTED.extend((getter(), name) for name, getter, *_ in INTERFACES)
    return next((name for source, name in _PRESENTED if source is node), None)


# --- interface emission table ------------------------------------------------
#
# (interface name, node getter, member presentation overrides, options)
#
# Member override keys: "type" (TS type text, no narrower than the node),
# "doc" (replaces the registry doc), "skip" (omit member). Requiredness is
# never an override: it is the node's own, plus RUNTIME_REQUIRED.
# Options: "all_optional" (every member optional), "extra_members" (TS-only
# members appended, never required), "doc" (interface JSDoc; defaults to the
# node's doc).

_D = dict  # keep the table compact


def _either_probe() -> dict[str, Any]:
    """tcpProbe's node with udpProbe's own fields appended: the Builder edits
    both probes through one type, so a UDP-only field has to be on it too."""
    tcp, udp = spec.DEFS["tcpProbe"], spec.DEFS["udpProbe"]
    fields = dict(tcp["fields"])
    for name, node in udp["fields"].items():
        fields.setdefault(name, node)
    return {**tcp, "fields": fields}

INTERFACES: tuple[tuple[str, Callable[[], dict], dict[str, dict], dict], ...] = (
    (
        "DriverOscArg",
        lambda: spec.DEFS["oscArg"],
        {
            "type": _D(type="string"),
        },
        _D(doc="One typed OSC argument (type tag + value; see OSC_ARG_TYPES)."),
    ),
    (
        "ParamOptionsFrom",
        lambda: spec.DEFS["paramEntry"]["fields"]["options_from"],
        {},
        _D(),
    ),
    (
        "ParamTypeFrom",
        lambda: spec.DEFS["paramEntry"]["fields"]["type_from"],
        {},
        _D(),
    ),
    (
        "DriverParamDef",
        lambda: spec.DEFS["paramEntry"],
        {
            "type": _D(type="string"),
        },
        _D(),
    ),
    (
        "DriverUdpSend",
        lambda: spec.DEFS["udpSendEntry"],
        {},
        _D(all_optional=True),
    ),
    (
        "DriverCommandDef",
        lambda: spec.DEFS["commandEntry"],
        {},
        _D(),
    ),
    (
        "DriverResponseMapping",
        lambda: spec.DEFS["mappingEntry"],
        {
            "type": _D(type="string"),
        },
        _D(),
    ),
    (
        "DriverChildSetEntry",
        lambda: spec.DEFS["childSetEntry"],
        {
            "id": _D(type="string | number | DriverChildSetIdSpec"),
        },
        _D(),
    ),
    (
        "DriverChildListEntry",
        lambda: spec.DEFS["childListEntry"],
        {
            "id": _D(type="string | DriverChildSetIdSpec"),
        },
        _D(),
    ),
    (
        "DriverResponseDef",
        lambda: spec.DEFS["responseEntry"],
        {},
        _D(),
    ),
    (
        "DriverEachChildQuery",
        lambda: spec.DEFS["eachChildQuery"],
        {},
        _D(),
    ),
    (
        "DriverQueryEntry",
        lambda: spec.DEFS["queryEntry"],
        {},
        _D(),
    ),
    (
        "DriverOscConnectItem",
        lambda: spec.FIELDS["on_connect"]["items"]["one_of"][3],
        {},
        _D(doc=(
            "An OSC on_connect item that carries typed arguments — a "
            "bring-up message that isn't a bare subscription address. "
            "when: gates it on a config field like the other entry shapes."
        )),
    ),
    (
        "DriverVisibleWhenCondition",
        lambda: spec.DEFS["visibleWhenCondition"],
        {},
        _D(),
    ),
    (
        "DriverActionDef",
        lambda: spec.DEFS["actionEntry"],
        {},
        _D(),
    ),
    (
        "DriverDiscoveryMdnsFingerprint",
        lambda: spec.DEFS["mdnsItem"]["any_of"][1],
        {},
        _D(),
    ),
    (
        "DriverDiscoverySsdpFingerprint",
        lambda: spec.DEFS["ssdpItem"]["any_of"][1],
        {},
        _D(),
    ),
    (
        "DriverDiscoveryAmxDdpFingerprint",
        lambda: spec.DEFS["amxDdpItem"],
        {},
        _D(),
    ),
    (
        "DriverDiscoveryWsDiscoveryFingerprint",
        lambda: spec.DEFS["wsDiscoveryItem"],
        {},
        _D(),
    ),
    (
        "DriverDiscoveryProbe",
        lambda: _either_probe(),
        {},
        _D(doc=(
            "A tcp_probe / udp_probe declaration. tls, cert_subject and then "
            "apply to TCP probes only, reply_port to UDP probes only; UDP "
            "probes must declare a send payload and exactly one matcher."
        )),
    ),
    (
        "DriverDiscoveryPython",
        lambda: spec.DEFS["pythonProbe"]["any_of"][1],
        {},
        _D(),
    ),
    (
        "DriverDiscoveryConfig",
        lambda: spec.DEFS["discoveryBlock"],
        {},
        _D(),
    ),
    (
        "DriverDeviceSettingWrite",
        lambda: spec.DEFS["deviceSettingWrite"],
        {},
        _D(),
    ),
    (
        "DriverDeviceSettingDef",
        lambda: spec.DEFS["deviceSettingEntry"],
        {
            "type": _D(type="string"),
        },
        _D(),
    ),
    (
        "DriverSimulatorDef",
        lambda: spec.DEFS["simulatorSection"],
        {
            "controls": _D(type="Array<Record<string, unknown>>"),
            "command_handlers": _D(type="Array<Record<string, unknown>>"),
            "state_machines": _D(type="Record<string, Record<string, unknown>>"),
        },
        _D(),
    ),
    (
        "DriverStateVarDef",
        lambda: spec.DEFS["stateVariableEntry"],
        {
            "type": _D(type="string"),
        },
        _D(),
    ),
    (
        "DriverChildStateVarDef",
        lambda: spec.DEFS["childStateVariableEntry"],
        {
            "type": _D(type="string"),
        },
        _D(),
    ),
    (
        "DriverChildIdFormat",
        lambda: spec.DEFS["childEntityType"]["fields"]["id_format"],
        {},
        _D(),
    ),
    (
        "DriverChildInstances",
        lambda: spec.DEFS["childInstances"],
        {},
        _D(),
    ),
    (
        "DriverChildEntityType",
        lambda: spec.DEFS["childEntityType"],
        {},
        _D(),
    ),
    (
        "DriverHelpDef",
        lambda: spec.DEFS["helpBlock"],
        {},
        _D(all_optional=True),
    ),
    (
        "DriverCompatibleModelsEntry",
        lambda: spec.DEFS["compatibleModelsEntry"],
        {},
        _D(),
    ),
    (
        "DriverAuthDef",
        lambda: spec.DEFS["authBlock"],
        {"type": _D(type="string")},
        _D(all_optional=True),
    ),
    (
        "DriverPushSessionDef",
        lambda: spec.DEFS["pushSession"],
        {},
        _D(all_optional=True),
    ),
    (
        "DriverPushRegisterEntry",
        lambda: spec.DEFS["pushRegisterEntry"],
        {},
        _D(),
    ),
    (
        "DriverPushDef",
        lambda: spec.DEFS["pushBlock"],
        {
            "type": _D(type="string"),
            "frame_parser": _D(type="DriverFrameParserShape | null"),
        },
        _D(all_optional=True),
    ),
    (
        "DriverLivenessDef",
        lambda: spec.DEFS["livenessBlock"],
        {"args": _D(type="unknown[]")},
        _D(all_optional=True),
    ),
    (
        "DriverRoutingPlane",
        lambda: spec.DEFS["routingPlane"],
        {},
        _D(),
    ),
    (
        "DriverRoutingDef",
        lambda: spec.DEFS["routingBlock"],
        {},
        _D(),
    ),
    (
        "DriverBridgePortDef",
        lambda: spec.FIELDS["bridge"]["fields"]["ports"]["items"],
        {},
        _D(),
    ),
    (
        "DriverBridgeDef",
        lambda: spec.FIELDS["bridge"],
        {},
        _D(),
    ),
    (
        "DriverDefinition",
        # A driver is refused at every door without the fields REQUIRED_FIELDS
        # names; the published schema's other required fields are the
        # catalog's, which a driver on this system may leave out.
        lambda: {
            "type": "object", "fields": spec.FIELDS, "required": spec.REQUIRED_FIELDS, "extra": False,
        },
        {
            "category": _D(type="string"),
            "transport": _D(type="string"),
            "transports": _D(type="string[]"),
            "config_schema": _D(type="Record<string, unknown>"),
            "on_connect": _D(type=(
                "(string | DriverEachChildQuery | DriverQueryEntry | "
                "DriverOscConnectItem | Record<string, unknown>)[]"
            )),
            "frame_parser": _D(type="DriverFrameParserShape | null"),
            "send_frame": _D(type="DriverSendFrameShape | null"),
        },
        _D(
            doc=(
                "A full driver definition — the .avcdriver document as the "
                "Builder edits it."
            ),
            extra_members=(
                (
                    "source",
                    '"builtin" | "user"',
                    "Where the file lives on disk — set by the list "
                    "endpoint, not authored. builtin ships with the "
                    "platform (read-only; use Customize a Copy); user "
                    "lives in driver_repo. Absent on an unsaved draft.",
                    True,
                ),
            ),
        ),
    ),
)

# Members every door refuses a driver without, though the registry node they
# sit on leaves them optional: the definition walk's own rules, not the shape
# walk's. Each renders required, and tests/test_driver_types_contract.py
# proves each one with a driver missing it that the loader refuses.
RUNTIME_REQUIRED: dict[str, tuple[str, ...]] = {
    # state_variable_checks: "State variable '<name>': missing 'label'"
    "DriverStateVarDef": ("label",),
    # framing_checks: "frame_parser: missing 'type'" (top level and push:)
    "DriverFrameParserShape": ("type",),
}


@dataclass(frozen=True)
class Alias:
    """A type alias in the rendered file. ``source`` names the registry
    definition it presents: rendered from it when ``ts`` is None, and
    checked against it either way. One with no ``source`` presents a shape
    the Builder edits several definitions through, checked wherever a
    member uses it."""

    name: str
    doc: Callable[[], str]
    source: str | None = None
    ts: str | None = None

    def text(self) -> str:
        if self.ts is not None:
            return self.ts
        assert self.source is not None
        return _mechanical_ts(spec.DEFS[self.source])


ALIASES: tuple[Alias, ...] = (
    Alias("EnumOption", lambda: spec.DEFS["enumValue"]["doc"], source="enumValue"),
    Alias(
        "DriverChildSetIdSpec",
        lambda: (
            "The long-form child_set id: which capture group (regex rules) "
            "or address segment (OSC rules) holds the wire id, with an "
            "optional wire-id -> local-id translation map."
        ),
        ts=(
            "{ group?: number | string; segment?: number; "
            "map?: Record<string, string | number> }"
        ),
    ),
    Alias(
        "DriverDiscoveryExtractRule",
        lambda: (
            "An extract: rule — a static literal, or a regex capture "
            "against the probe response."
        ),
        source="extractField",
    ),
    Alias("DriverVisibleWhen", lambda: spec.DEFS["visibleWhen"]["doc"], source="visibleWhen"),
    Alias("DriverWhenState", lambda: spec.DEFS["whenStateGate"]["doc"], source="whenStateGate"),
    # Framing blocks as the editors hold them: a type tag plus free-form
    # keys, so a hand-authored variant round-trips.
    Alias(
        "DriverFrameParserShape",
        lambda: (
            "A frame_parser block as the Builder holds it: its type and "
            "whatever keys that type reads."
        ),
        source="frameParser",
        ts="{ type: string; [key: string]: unknown }",
    ),
    Alias(
        "DriverSendFrameShape",
        lambda: (
            "A send_frame block as the Builder holds it: its type, when it "
            "names one, and whatever keys that type reads."
        ),
        source="sendFrame",
        ts="{ type?: string; [key: string]: unknown }",
    ),
)

# Constant tables consumed by the Builder's validator and editors, emitted
# in the shapes those consumers use (arrays for pickers, Sets for checks).
_LIST = "list"
_SET = "set"
_NUM_SET = "num_set"
_TEXT = "text"
_NUMBER = "number"
_OBJECT = "object"

CONSTANTS: tuple[tuple[str, str, Callable[[], Any], str], ...] = (
    ("DRIVER_ID_CHARS", _TEXT, lambda: spec.DRIVER_ID_CHARS,
     "The characters a driver id may hold, as the inside of a regular "
     "expression's character class (driverId.ts builds its checks from it)."),
    ("YAML_TRANSPORTS", _LIST, lambda: spec.YAML_TRANSPORTS,
     "The transports a YAML driver may declare, in the schema's order (the "
     "yaml column of TRANSPORT_TRAITS; the Builder's Transport Type picker "
     "offers them)."),
    ("INTERCHANGEABLE_TRANSPORTS", _LIST, lambda: spec.INTERCHANGEABLE_TRANSPORTS,
     "Values allowed in the transports: interchangeable list (the "
     "interchangeable column of TRANSPORT_TRAITS)."),
    ("BRIDGE_PORT_KINDS", _LIST, lambda: spec.BRIDGE_PORT_KINDS,
     "Port kinds a bridge driver may advertise."),
    ("DRIVER_CATEGORY_IDS", _LIST, lambda: spec.CATEGORIES,
     "The catalog's driver categories (the Builder's labeled list in "
     "driverCategories.ts must cover exactly these)."),
    ("CONFIDENCE_LEVELS", _LIST, lambda: spec.CONFIDENCE_LEVELS,
     "compatible_models confidence levels, strongest first (confidenceLevels.ts "
     "words and ranks them)."),
    ("VALUE_TYPES", _LIST, lambda: spec.VALUE_TYPES,
     "Value types for state variables, child state variables, and device settings."),
    ("MAPPING_TYPES", _LIST, lambda: spec.MAPPING_TYPES,
     "The types a reply mapping reads its value as: every value type but "
     "enum (valueTypeTraits.ts MAPPING_TYPE_OPTIONS, the Type picker's "
     "choices, reads it)."),
    ("PARAM_TYPES", _LIST, lambda: spec.PARAM_TYPES,
     "Types a command/action parameter may declare."),
    ("PARAM_OPTIONS_FROM_SOURCES", _SET,
     lambda: spec.PARAM_OPTIONS_FROM_SOURCES,
     "Sources a param's options_from cascade may read its choices from."),
    ("CONFIG_FIELD_TYPES", _LIST, lambda: spec.CONFIG_FIELD_TYPES,
     "Types a config_schema field may declare."),
    ("CONNECTION_FIELDS", _SET, lambda: spec.CONNECTION_FIELDS,
     "Config keys a project keeps in its connections table rather than in "
     "the device's config. Such a field cannot be learned_from a state "
     "variable."),
    ("CLOUD_PRIORITIES", _LIST, lambda: spec.CLOUD_PRIORITIES,
     "cloud_priority forwarding tiers."),
    ("MASKED_STATE_NAMES", _SET, lambda: secret_exits.MASKED_STATE_NAMES,
     "The whole state variable names whose value reads *** outside the system "
     "(maskedReading.ts), unless the variable says secret: false."),
    ("MASKED_STATE_NAME_PARTS", _LIST, lambda: log_redaction.SECRET_KEY_SUBSTRINGS,
     "The words that do the same to any name holding one."),
    ("COLOR_TEXT_FORMS", _OBJECT, lambda: spec.COLOR_TEXT_FORMS,
     "The color_form values that hold a whole color as text, each with orange "
     "written that way. A command parameter may also declare one part of a "
     "color, below."),
    ("COLOR_LEVEL_FORMS", _LIST, lambda: spec.COLOR_LEVEL_FORMS,
     "The color_form values that are one level, between the parameter's min "
     "and max."),
    ("COLOR_CHART_FORMS", _LIST, lambda: spec.COLOR_CHART_FORMS,
     "The color_form values that are a place on the CIE 1931 chart."),
    ("COLOR_READING_FORMS", _LIST, lambda: spec.COLOR_READING_FORMS,
     "The color_form values a state variable may declare: a whole color, or "
     "the light's brightness."),
    ("ACTION_KINDS_YAML", _LIST,
     lambda: spec.YAML_ACTION_KINDS,
     "Action kinds a YAML driver may declare (setup needs a Python driver)."),
    ("ACTION_AVAILABILITIES", _LIST, lambda: spec.AVAILABILITIES,
     "When an action button shows, relative to connection state."),
    ("OSC_ARG_TYPES", _LIST, lambda: spec.OSC_ARG_TYPES,
     "OSC argument type tags the runtime can encode."),
    ("AUTH_TYPES", _LIST, lambda: spec.AUTH_TYPES,
     "Auth handshake types the runtime implements."),
    ("PUSH_TYPES", _LIST, lambda: tuple(spec.PUSH_TYPE_KEYS),
     "Push subscription types, in the order spec.PUSH_TYPE_KEYS lists them."),
    ("PUSH_FRAME_PARSER_TYPES", _LIST, lambda: spec.PUSH_FRAME_PARSER_TYPES,
     "Frame parsers a push: tcp_listener subscription may declare."),
    ("FRAME_PARSER_TYPES", _LIST, lambda: spec.FRAME_PARSER_TYPES,
     "Frame parser types valid on the top-level frame_parser block."),
    ("FRAME_HEADER_SIZES", _NUM_SET, lambda: spec.LENGTH_HEADER_SIZES,
     "Legal length_prefix header sizes."),
    ("STRUCT_LENGTH_SIZES", _NUM_SET, lambda: spec.STRUCT_LENGTH_SIZES,
     "Legal struct_frame length-field sizes."),
    ("LENGTH_ENDIANS", _LIST, lambda: spec.LENGTH_ENDIANS,
     "Byte orders a length field may declare."),
    ("SEND_FRAME_TYPES", _LIST, lambda: spec.SEND_FRAME_TYPES,
     "Send-side frame types."),
    ("CHILD_ID_TYPES", _LIST, lambda: spec.CHILD_ID_TYPES,
     "child id_format.type values."),
    ("INSTANCE_SOURCES", _LIST, lambda: spec.INSTANCE_SOURCES,
     "The mutually exclusive child-roster sources."),
    ("CHILD_PRESENCE_MODES", _LIST, lambda: spec.CHILD_PRESENCE_MODES,
     "Who owns a declarative roster's online: the platform (assumed, the "
     "default) or the device (reported)."),
    ("CHILD_RESERVED_PROPS", _SET, lambda: spec.CHILD_RESERVED_PROPS,
     "State keys the platform provides on every child, on top of whatever "
     "the type declares. A driver never declares these and always may write "
     "them, so every picker, validator and column chooser has to know they "
     "are real."),
    ("DISALLOWED_OPEN_PORTS", _NUM_SET, lambda: spec.DISALLOWED_OPEN_PORTS,
     "Ports a discovery port_open hint may not use (they match every "
     "web/SSH host)."),
    ("DISCOVERY_BLOCK_KEYS", _LIST, lambda: tuple(spec.DEFS["discoveryBlock"]["fields"]),
     "The keys a discovery block may hold, in the schema's order (the "
     "discovery reader refuses any other; the Builder's Discovery tab "
     "writes them in this order)."),
    ("TCP_PROBE_TIMEOUT_MS", _NUMBER, lambda: spec.TCP_PROBE_TIMEOUT_MS,
     "How long a tcp_probe waits for its answer when it does not say."),
    ("UDP_PROBE_TIMEOUT_MS", _NUMBER, lambda: spec.UDP_PROBE_TIMEOUT_MS,
     "How long a udp_probe waits for its answer when it does not say."),
    ("MAX_PROBE_TIMEOUT_MS", _NUMBER, lambda: spec.MAX_PROBE_TIMEOUT_MS,
     "The longest a discovery probe, or its then: step, may wait."),
    ("TLS_ONLY_PROBE_KEYS", _LIST, lambda: spec.TLS_ONLY_PROBE_KEYS,
     "The tcp_probe keys that mean something only over TLS: the discovery "
     "reader refuses one without tls: true, and the Discovery tab drops each "
     "when TLS is turned off."),
    ("FOLLOW_UP_STEP_TEMPLATE", _OBJECT, lambda: spec.FOLLOW_UP_STEP_TEMPLATE,
     "A probe's then: step as the Discovery tab starts one. It has nothing to "
     "send yet, which the server's check names until the author writes it."),
    ("TRUE_WORDS", _SET, lambda: truth_words.TRUE_WORDS,
     "The words that mean true, trimmed and apart from case "
     "(drivers/truth_words.py; conditionEval.ts readTruth reads them)."),
    ("FALSE_WORDS", _SET, lambda: truth_words.FALSE_WORDS,
     "The words that mean false, trimmed and apart from case "
     "(drivers/truth_words.py; conditionEval.ts readTruth reads them)."),
    ("RESTART_SECONDS_MIN", _NUMBER, lambda: restart_window.RESTART_SECONDS_MIN,
     "The fewest whole seconds a command's restarts_device_for may say "
     "(drivers/restart_window.py; restartWindow.ts reads it)."),
    ("RESTART_SECONDS_MAX", _NUMBER, lambda: restart_window.RESTART_SECONDS_MAX,
     "The most whole seconds a command's restarts_device_for may say, and "
     "the longest window the platform opens for one "
     "(drivers/restart_window.py; restartWindow.ts reads it)."),
    ("IR_REPEAT_MIN", _NUMBER, lambda: ir_code.IR_REPEAT_MIN,
     "The fewest times an IR code is sent: its repeat is a whole number from "
     "this to IR_REPEAT_MAX (drivers/ir_code.py; the IR Codes editor reads it)."),
    ("IR_REPEAT_MAX", _NUMBER, lambda: ir_code.IR_REPEAT_MAX,
     "The most times an IR code is sent (drivers/ir_code.py; the IR Codes "
     "editor reads it)."),
    ("SIMULATOR_OVERFLOW_ACTIONS", _LIST, lambda: spec.SIMULATOR_OVERFLOW_ACTIONS,
     "What a simulated device does when its buffer is full "
     "(simulator.capacity.on_overflow), the default first."),
    ("SINGLE_CLIENT_MODES", _LIST, lambda: spec.SINGLE_CLIENT_MODES,
     "What a simulated device that serves one TCP connection at a time does "
     "when another arrives (simulator.single_client)."),
    ("DEFAULT_REPLY_DELAY", _NUMBER, lambda: reply_delay.DEFAULT_REPLY_DELAY,
     "Seconds a simulated device waits before each reply when its simulator "
     "does not say (simulator/reply_delay.py; the Builder's Response Delay "
     "reads it)."),
)


def _quoted(values: Any) -> str:
    return ", ".join(f'"{v}"' for v in values)


# Each shape's declaration, from the constant's name and its values.
_CONSTANT_SHAPES: dict[str, Callable[[str, Any], str]] = {
    _LIST: lambda name, values: f"export const {name} = [{_quoted(values)}] as const;\n",
    _SET: lambda name, values: (
        f"export const {name}: ReadonlySet<string> = new Set([{_quoted(sorted(values))}]);\n"
    ),
    _NUM_SET: lambda name, values: (
        f"export const {name}: ReadonlySet<number> = "
        f"new Set([{', '.join(str(v) for v in values)}]);\n"
    ),
    _TEXT: lambda name, values: f"export const {name} = {json.dumps(values)};\n",
    _NUMBER: lambda name, values: f"export const {name} = {values};\n",
    _OBJECT: lambda name, values: f"export const {name} = {json.dumps(values)} as const;\n",
}


def _render_constant(name: str, shape: str, values: Any, doc: str) -> str:
    if shape not in _CONSTANT_SHAPES:
        raise ValueError(shape)
    return _doc_block(doc, "") + _CONSTANT_SHAPES[shape](name, values)


def _child_reserved_prop_schema() -> str:
    """Emit the properties every child has and the definition each takes when
    its type does not declare it (``spec.CHILD_RESERVED_PROP_SCHEMA``), in
    the table's order, for ``childVariables.ts``."""
    out = _doc_block(
        "The properties every child has whether its type declares them or "
        "not, and the definition each takes when it does not, in the "
        "platform's order (drivers/spec.py CHILD_RESERVED_PROP_SCHEMA). Read "
        "a child type's variables through childVariables.ts, which adds these "
        "as the platform does.", "",
    )
    out += (
        "export const CHILD_RESERVED_PROP_SCHEMA: Readonly<Record<string, "
        "{ readonly type: string; readonly label: string }>> = {\n"
    )
    for name, decl in spec.CHILD_RESERVED_PROP_SCHEMA.items():
        out += f"  {name}: {json.dumps(decl)},\n"
    out += "};\n"
    return out


def _ts_value(value: Any) -> str:
    """A table cell as TypeScript: a boolean, a string, or null."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(value)


#: A table cell's TypeScript kind, in the order a column's union names them.
_CELL_KINDS: tuple[tuple[str, Callable[[Any], bool]], ...] = (
    ("string", lambda v: isinstance(v, str)),
    ("number", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)),
    ("boolean", lambda v: isinstance(v, bool)),
    ("null", lambda v: v is None),
)


def _column_ts(values: list[Any]) -> str:
    """A table column's TypeScript type: the kinds its cells hold."""
    kinds = [name for name, holds in _CELL_KINDS if any(holds(v) for v in values)]
    unknown = [v for v in values if not any(holds(v) for _name, holds in _CELL_KINDS)]
    if unknown or not kinds:
        raise ValueError(f"a table cell that is no string, number, boolean or null: {unknown!r}")
    return " | ".join(kinds)


class TraitsTable(NamedTuple):
    """A spec table of NamedTuple rows and how its TypeScript is named."""

    table: dict[str, Any]
    interface: str
    name: str
    row_doc: str
    table_doc: str


def traits_table(spec_table: TraitsTable) -> str:
    """A spec table of NamedTuple rows as an interface (one member per column,
    typed by what its cells hold) and a constant with one row per key."""
    rows = list(spec_table.table.values())
    columns = type(rows[0])._fields
    out = _doc_block(spec_table.row_doc, "")
    out += f"export interface {spec_table.interface} {{\n"
    for column in columns:
        out += f"  readonly {column}: {_column_ts([getattr(row, column) for row in rows])};\n"
    out += "}\n\n"
    out += _doc_block(spec_table.table_doc, "")
    out += f"export const {spec_table.name}: Readonly<Record<string, {spec_table.interface}>> = {{\n"
    for key, row in spec_table.table.items():
        cells = ", ".join(f"{column}: {_ts_value(getattr(row, column))}" for column in columns)
        out += f"  {key}: {{ {cells} }},\n"
    out += "};\n"
    return out


def _transport_traits() -> str:
    """Emit THE transport table (spec.TRANSPORT_TRAITS), one row per
    transport and one column per question, for transportTraits.ts."""
    return traits_table(TraitsTable(
        spec.TRANSPORT_TRAITS, "TransportTraits", "TRANSPORT_TRAITS",
        "What one transport is and can do: a row of TRANSPORT_TRAITS "
        "(drivers/spec.py TransportTraits, where each column is explained).",
        "What each transport is and can do, one row per transport "
        "(drivers/spec.py TRANSPORT_TRAITS). Ask a column through "
        "transportTraits.ts rather than listing transports by hand.",
    ))


def value_type_traits_ts(accessor: str) -> str:
    """Emit THE value type table (spec.VALUE_TYPE_TRAITS), one row per value
    type, for the accessor module named."""
    return traits_table(TraitsTable(
        spec.VALUE_TYPE_TRAITS, "ValueTypeTraits", "VALUE_TYPE_TRAITS",
        "What one value type is and how each reader treats it: a row of "
        "VALUE_TYPE_TRAITS (drivers/spec.py ValueTypeTraits, where each column "
        "is explained).",
        "What each value type of a state variable, a child state variable or "
        "a device setting is, one row per type (drivers/spec.py "
        f"VALUE_TYPE_TRAITS). Ask a column through {accessor} rather than "
        "listing types by hand.",
    ))


def _send_forms() -> str:
    """Emit the form table a command's form is read from (spec.SEND_FORMS)
    and which forms each origin takes, for ``commandForm`` in
    validateDriver.ts."""
    out = _doc_block(
        "Each form a command or a device setting's write is sent in, with the "
        "fields that choose it, in the order the runtime tries them. A field "
        "that is null, false, zero, or an empty string, list or mapping "
        "chooses nothing (drivers/command_form.py).", "",
    )
    out += "export const SEND_FORMS = [\n"
    for form, fields in spec.SEND_FORMS:
        out += f'  {{ form: "{form}", fields: [{_quoted(fields)}] }},\n'
    out += "] as const;\n\n"
    out += _doc_block("The forms each origin of a send can take, from SEND_FORMS.", "")
    out += "export const SEND_FORM_ORIGINS = {\n"
    for origin, forms in spec.SEND_FORM_ORIGINS.items():
        out += f"  {origin}: [{_quoted(forms)}],\n"
    out += "} as const;\n"
    return out


def _serial_line_settings() -> str:
    """Emit the serial line-setting table (``serial_line.SERIAL_LINE_SETTINGS``) for
    the Builder's Connection tab and the device form, which read it through
    ``components/shared/serialLine.ts``. Each setting is its JSON, as the
    table holds it."""
    out = _doc_block(
        "One choice a serial line setting may take: its value, the label a "
        "picker shows, and the other ways it may be written.", "",
    )
    out += (
        "export interface SerialLineChoice {\n"
        "  readonly value: string | number;\n"
        "  readonly label?: string;\n"
        "  readonly spellings?: readonly string[];\n"
        "}\n\n"
    )
    out += _doc_block(
        "A serial line setting: its label, the value it has when nothing is "
        "written, what a refusal says it must be, and either its choices or, "
        "for the baud rate (any whole number above zero), the rates a picker "
        "offers.", "",
    )
    out += (
        "export interface SerialLineSetting {\n"
        "  readonly label: string;\n"
        "  readonly default: string | number;\n"
        "  readonly allowed: string;\n"
        "  readonly offered?: readonly number[];\n"
        "  readonly choices?: readonly SerialLineChoice[];\n"
        "}\n\n"
    )
    keys = " | ".join(f'"{key}"' for key in serial_line.SERIAL_LINE_SETTINGS)
    out += f"export type SerialLineKey = {keys};\n\n"
    out += _doc_block(
        "THE serial line-setting table: what each setting may be and how "
        "each way of writing one reads (serialLine.ts reads it). A value "
        "written in a word or as text reads as the choice it names: Even, "
        "even and E are one parity.", "",
    )
    out += (
        "export const SERIAL_LINE_SETTINGS: "
        "Readonly<Record<SerialLineKey, SerialLineSetting>> = {\n"
    )
    for key, setting in serial_line.SERIAL_LINE_SETTINGS.items():
        out += f"  {key}: {json.dumps(setting, ensure_ascii=False)},\n"
    out += "};\n"
    return out


@dataclass(frozen=True)
class _Member:
    """One member as the interface renders it."""

    name: str
    node: dict[str, Any]
    ts: str
    required: bool
    doc: str


_OVERRIDE_KEYS = frozenset({"type", "doc", "skip"})


def _check_overrides(ts_name: str, fields: dict[str, Any], overrides: dict[str, dict]) -> None:
    """Refuse an override for a member the node lacks, or one that is more
    than presentation."""
    unknown = set(overrides) - set(fields)
    if unknown:
        raise ValueError(f"{ts_name}: overrides for unknown members {sorted(unknown)}")
    for member, override in overrides.items():
        extra = set(override) - _OVERRIDE_KEYS
        if extra:
            raise ValueError(
                f"{ts_name}.{member}: override keys {sorted(extra)} are not presentation "
                f"(type, doc, skip); requiredness comes from the registry or RUNTIME_REQUIRED"
            )


def _member(name: str, node: dict[str, Any], override: dict[str, Any], required: bool) -> _Member:
    # The Builder edits .avcdriver files, so a member's floors are the YAML
    # enum's -- never python_enum's, whose values it cannot offer.
    return _Member(
        name,
        node,
        override.get("type") or _mechanical_ts(node),
        required,
        override.get("doc", spec.node_doc(node, node.get("enum"))),
    )


def _members(
    ts_name: str,
    node: dict[str, Any],
    overrides: dict[str, dict],
    options: dict[str, Any],
) -> list[_Member]:
    """The members one interface renders, in the registry's order: each
    one's TypeScript type (its override's spelling, else the mechanical
    mapping) and whether it is required (the node's ``required``, plus
    ``RUNTIME_REQUIRED``; none in an ``all_optional`` interface)."""
    fields = node.get("fields")
    if not isinstance(fields, dict):
        raise ValueError(f"{ts_name}: source node has no fields")
    _check_overrides(ts_name, fields, overrides)
    required = (
        set() if options.get("all_optional")
        else set(node.get("required", ())) | set(RUNTIME_REQUIRED.get(ts_name, ()))
    )
    return [
        _member(name, sub, overrides.get(name, {}), name in required)
        for name, sub in fields.items()
        if not overrides.get(name, {}).get("skip")
    ]


def _render_interface(
    ts_name: str,
    node: dict[str, Any],
    overrides: dict[str, dict],
    options: dict[str, Any],
) -> str:
    doc = options.get("doc", spec.node_doc(node))
    out = _doc_block(doc, "") if doc else ""
    out += f"export interface {ts_name} {{\n"
    for member in _members(ts_name, node, overrides, options):
        out += _doc_block(member.doc, "  ") if member.doc else ""
        out += f"  {member.name}{'' if member.required else '?'}: {member.ts};\n"
    for extra_name, extra_type, extra_doc, extra_opt in options.get(
        "extra_members", ()
    ):
        out += _doc_block(extra_doc, "  ")
        out += f"  {extra_name}{'?' if extra_opt else ''}: {extra_type};\n"
    out += "}\n"
    return out


def contract_narrowings() -> list[str]:
    """Where the rendered types promise more than the contract, one
    sentence each (``ts_type_check``); [] when nowhere."""
    interfaces: dict[str, dict[str, tuple[str, bool]]] = {}
    members: list[tuple[str, str, Any]] = []
    sources: list[tuple[str, dict[str, Any]]] = []
    for ts_name, getter, overrides, options in INTERFACES:
        node = getter()
        rendered = _members(ts_name, node, overrides, options)
        interfaces[ts_name] = {m.name: (m.ts, m.required) for m in rendered}
        for extra_name, extra_type, _doc, extra_opt in options.get("extra_members", ()):
            interfaces[ts_name][extra_name] = (extra_type, not extra_opt)
        members.extend((f"{ts_name}.{m.name}", m.ts, m.node) for m in rendered)
        sources.append((ts_name, node))
    table = ts_type_check.TypeTable(
        interfaces,
        {alias.name: alias.text() for alias in ALIASES},
        spec.DEFS,
        RUNTIME_REQUIRED,
    )
    presented = [(a.name, spec.DEFS[a.source]) for a in ALIASES if a.source]
    return ts_type_check.narrowings(table, members, sources, presented)


def render_types_ts() -> str:
    sections = [BANNER]

    sections.append("// --- contract constant tables ---\n\n")
    for name, shape, getter, doc in CONSTANTS:
        sections.append(_render_constant(name, shape, getter(), doc) + "\n")
    sections.append(_child_reserved_prop_schema() + "\n")
    sections.append(_send_forms() + "\n")
    sections.append(_transport_traits() + "\n")
    sections.append(value_type_traits_ts("valueTypeTraits.ts") + "\n")
    sections.append(_serial_line_settings() + "\n")

    sections.append("// --- driver definition types ---\n\n")
    rendered = {name for name, *_ in INTERFACES}
    for alias in ALIASES:
        sections.append(_doc_block(alias.doc(), ""))
        sections.append(f"export type {alias.name} = {alias.text()};\n\n")
        rendered.add(alias.name)
    for ts_name, getter, overrides, options in INTERFACES:
        sections.append(
            _render_interface(ts_name, getter(), overrides, options) + "\n"
        )

    text = "".join(sections).rstrip("\n") + "\n"
    _check_rendered(text, rendered)
    return text


def _named_not_defined(name: str, text: str) -> bool:
    defined = f"export interface {name} " in text or f"export type {name} =" in text
    return name in text and not defined


def _check_rendered(text: str, rendered: set[str]) -> None:
    """Refuse a rendered file that names a type it never defines (an
    override typo would otherwise only surface at tsc time), or whose types
    promise more than the contract (code reading a value a driver may not
    have)."""
    for name in set(DEF_TS_NAMES.values()) | rendered:
        if _named_not_defined(name, text):
            raise ValueError(f"type {name} is referenced but never rendered")
    narrowed = contract_narrowings()
    if narrowed:
        raise ValueError(
            "the driver types promise more than the contract:\n  " + "\n  ".join(narrowed)
        )
