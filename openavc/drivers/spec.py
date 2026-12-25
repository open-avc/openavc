"""Single source of the .avcdriver driver-contract constants.

The driver contract — which fields exist, which values they accept, which
capabilities belong to YAML drivers vs. Python drivers — is consumed in
several places: the definition validator (``avcdriver_semantic``), the
runtime loader, the actions runtime, the community catalog's validator,
the published JSON Schema, and the Driver Builder's types. Each constant
here is THE definition; everything else derives from or imports it, so
the surfaces can't disagree about what the contract says.

Purity contract: standard library only. This module is imported by the
simulator, by validation code that runs outside the server (the community
driver catalog vendors it), and by transports — it must never pull in the
runtime, and it must stay import-cycle-free (nothing in openavc/ is above
it).
"""
from __future__ import annotations

import copy
import ipaddress
import re
from typing import Any, NamedTuple

# --- top-level contract ------------------------------------------------------

# Required top-level fields in a driver definition. Ordered (not a set) so
# missing-field errors always report in the same order run to run.
REQUIRED_FIELDS: tuple[str, ...] = ("id", "name", "transport")

# Top-level fields the community catalog additionally requires before a
# driver can publish (the platform loads a definition without them).
# Ordered as they appear in the published schema's required list.
CATALOG_REQUIRED_FIELDS: tuple[str, ...] = (
    "manufacturer", "category", "version", "author", "description", "source_url",
)

# The catalog's driver categories (index.json category values, the Browse
# Drivers filter, and the Builder's category dropdowns).
CATEGORIES: tuple[str, ...] = (
    "projector", "display", "switcher", "audio", "camera",
    "video", "streaming", "lighting", "power", "utility",
)

# compatible_models confidence levels: how much of the driver has been
# confirmed on a listed model, strongest first (the catalog and the
# Programmer rank them in this order). The driver library's contributing
# guide says what each means; a Device Audit suggests one by it.
CONFIDENCE_LEVELS: tuple[str, ...] = ("full", "partial", "untested")

# The text fields of the catalog's Driver test report issue form
# (.github/ISSUE_TEMPLATE/driver-test-report.yml in the driver library), by
# their ids, in the form's order: a Device Audit opens the form with each one
# filled in, by its id in the link.
TEST_REPORT_FIELDS: tuple[str, ...] = (
    "driver", "models", "firmware", "transport", "worked", "didnt", "notes",
)

# Shared shape patterns (regex source strings). One definition so the
# schema, the catalog validator, and the Builder agree on what a legal id,
# version, tag, or reference URL looks like.
# The characters a driver id may hold (a regex character class's inside), and
# the id pattern made of them; ``driver_id`` holds an id to it.
DRIVER_ID_CHARS = "a-z0-9_"
DRIVER_ID_PATTERN = rf"^[{DRIVER_ID_CHARS}]+$"
SEMVER_PATTERN = r"^\d+\.\d+\.\d+(?:[\-+][\w.\-]+)?$"
# A declared platform floor (min_platform_version): a release, or one of its
# pre-releases, in a spelling the version rule (utils/version_rule.py) reads,
# as the install gate reads the floor by that rule and lets through one it
# cannot read.
PLATFORM_VERSION_PATTERN = r"^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}(?:-(?:alpha|beta|rc|dev)\.?[0-9]{1,9})?$"
TAG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
URL_PATTERN = r"^[Hh][Tt][Tt][Pp][Ss]?://"
# A child type's name: a state-key segment (device.<id>.<child_type>...) that
# fnmatch dispatch also reads, so no dot and no glob character.
CHILD_TYPE_NAME_PATTERN = r"^[^.*?\[]+$"
# A reply's capture group named as text ($1, $2 ...).
CAPTURE_GROUP_PATTERN = "^\\$\\d+$"
# A per-child query's line: it names where each child's id goes.
CHILD_ID_SLOT_PATTERN = r"\{child_id(:[^{}]*)?\}"
# A file parameter's accepted extension (.bin, .tar.gz).
FILE_EXTENSION_PATTERN = r"^\.[A-Za-z0-9][A-Za-z0-9._-]*$"
# An OSC address, sent or matched.
OSC_ADDRESS_PATTERN = r"^/"

# --- transports --------------------------------------------------------------


class TransportTraits(NamedTuple):
    """What one transport is and can do: a row of :data:`TRANSPORT_TRAITS`.

    Each column answers one question a reader asks, for every transport, so
    two readers asking the same question cannot get different lists, and a
    new transport is one row rather than a name added to twenty lists.
    """

    #: A YAML (.avcdriver) definition may declare it. The rest need driver
    #: code (message routing hooks, session handling) the declarative runtime
    #: does not model. SNMP is one of those because a request is an OID list,
    #: not a send string: the command and reply model has nothing to fill and
    #: no reply text to match.
    yaml: bool
    #: A driver may list it in its `transports:` set, the ones its device
    #: picks between: a YAML driver when its strings are byte-identical over
    #: each (so only one `yaml` allows), a Python driver any it opens.
    #: "bridge" is a routing sentinel, not a medium either could ride.
    interchangeable: bool
    #: Dials a network address of its own (the device's `host`): the Add
    #: Device dialog's Network (IP) choice, Reach devices through, the address
    #: a connected device holds on the network.
    addressed: bool
    #: The simulator server that stands in for the device: the transport's
    #: own, or "tcp" for a byte pipe the simulator has no server for (the
    #: driver is pointed at TCP while simulated), or None for a device that
    #: opens nothing itself (it rides a bridge, which is simulated instead).
    simulator: str | None
    #: The device's replies arrive as one byte stream the driver splits, on
    #: its line ending or a frame parser. A datagram transport frames one
    #: message per packet.
    byte_stream: bool
    #: The form a line of text a driver sends takes on it: "raw" (the bytes
    #: as written, framed by the command prefix and suffix), "osc" (an OSC
    #: address), "http" (a request line), or None where a driver sends no
    #: text lines (a bridge's IR codes, an MQTT topic, an SNMP OID).
    line_form: str | None
    #: The transport pairs every response with the request it answers, and
    #: hands it back whole.
    request_reply: bool
    #: One message per packet and no connection to open (OSC in its default
    #: UDP mode; a device may set OSC to TCP).
    datagram: bool
    #: Holds a session the device may refuse a second of, so a second
    #: connection to the same place (the Driver Builder's Live Test beside a
    #: running device) collides with the first.
    holds_session: bool
    #: The `auth:` block's login handshake runs on it: it swaps the frame
    #: parser and types credentials over a raw byte stream.
    sign_in: bool
    #: The `liveness:` watchdog runs on it: the socket transports that can die
    #: silently. HTTP polling already awaits every response; a bridge device
    #: owns no transport.
    liveness: bool
    #: The poll loop drops a peer that answers no poll on it
    #: (BaseDriver._watches_for_silence): a driver that polls, reads replies
    #: and has no liveness probe goes `no_response` after `max_missed_polls`
    #: polls that drew nothing. Serial stays out until the check has been
    #: measured against a serial unit. HTTP and SNMP fail a request nobody
    #: answers; ssh runs its own keep-alive (ServerAliveInterval,
    #: transport/ssh.py); MQTT talks to a broker, so one device going quiet
    #: behind it is the driver's call.
    silence_check: bool
    #: A YAML driver spaces its own lines on it (start-up, the poll, follow-up
    #: and read-back queries, the liveness probe) when it declares no
    #: `inter_command_delay` (ConfigurableDriver._pace_line), by
    #: DEFAULT_LINE_GAP_S. With a delay set, the transport waits that long
    #: after every write instead.
    line_gap: bool
    #: The transport waits `inter_command_delay` after each write itself and
    #: the driver adds no gap of its own (the driver validator's poll-time
    #: warning counts that delay alone).
    delay_only: bool
    #: Puts the device on a TCP port of its own, which is what lets a
    #: `discovery.port_open` hint fire at all: the scan behind that hint is a
    #: TCP connect sweep (discovery/port_scanner.py), so a driver whose
    #: transports have none declares a hint the matcher can never match.
    port_open: bool
    #: Connecting is costly enough that a reconnect checks the address
    #: cheaply first: ssh starts a program and negotiates keys, MQTT does a
    #: TLS handshake, HTTP can carry an auth exchange. The rest connect about
    #: as cheaply as a probe would, and on a one-session device an extra
    #: socket is not free.
    probe_first: bool
    #: The YAML simulator pushes a notification on the control link itself:
    #: TCP and serial to every connected client, UDP to the last peer it
    #: heard from. HTTP and OSC have no control-link push, and the YAML
    #: simulator serves no Python-only transport.
    control_link_push: bool


#: THE table of what each transport is: every reader of a transport's traits
#: asks it (through its views below or :func:`transport_traits`), and the
#: Programmer reads it from types.gen.ts. YAML transports first, in the order
#: the schema lists them. tests/test_transport_traits.py holds each row
#: complete, the platform's connection builders and simulator servers to it,
#: and fails a module that writes a list of transports of its own.
TRANSPORT_TRAITS: dict[str, TransportTraits] = {
    "tcp": TransportTraits(
        yaml=True, interchangeable=True, addressed=True, simulator="tcp",
        byte_stream=True, line_form="raw", request_reply=False, datagram=False,
        holds_session=True, sign_in=True, liveness=True, silence_check=True,
        line_gap=True, delay_only=False, port_open=True, probe_first=False,
        control_link_push=True,
    ),
    "serial": TransportTraits(
        yaml=True, interchangeable=True, addressed=False, simulator="tcp",
        byte_stream=True, line_form="raw", request_reply=False, datagram=False,
        holds_session=True, sign_in=True, liveness=True, silence_check=False,
        line_gap=True, delay_only=False, port_open=False, probe_first=False,
        control_link_push=True,
    ),
    "udp": TransportTraits(
        yaml=True, interchangeable=True, addressed=True, simulator="udp",
        byte_stream=False, line_form="raw", request_reply=False, datagram=True,
        holds_session=False, sign_in=False, liveness=True, silence_check=True,
        line_gap=False, delay_only=True, port_open=False, probe_first=False,
        control_link_push=True,
    ),
    "http": TransportTraits(
        yaml=True, interchangeable=True, addressed=True, simulator="http",
        byte_stream=False, line_form="http", request_reply=True, datagram=False,
        holds_session=False, sign_in=False, liveness=False, silence_check=False,
        line_gap=False, delay_only=True, port_open=True, probe_first=True,
        control_link_push=False,
    ),
    "osc": TransportTraits(
        yaml=True, interchangeable=True, addressed=True, simulator="osc",
        byte_stream=False, line_form="osc", request_reply=False, datagram=True,
        holds_session=False, sign_in=False, liveness=True, silence_check=True,
        line_gap=False, delay_only=False, port_open=False, probe_first=False,
        control_link_push=False,
    ),
    # The sentinel for a device that emits through a live bridge instance (an
    # IR device on an emitter port) rather than dialing a host of its own.
    "bridge": TransportTraits(
        yaml=True, interchangeable=False, addressed=False, simulator=None,
        byte_stream=False, line_form=None, request_reply=False, datagram=False,
        holds_session=False, sign_in=False, liveness=False, silence_check=False,
        line_gap=False, delay_only=False, port_open=False, probe_first=False,
        control_link_push=False,
    ),
    "ssh": TransportTraits(
        yaml=False, interchangeable=True, addressed=True, simulator="tcp",
        byte_stream=True, line_form="raw", request_reply=False, datagram=False,
        holds_session=True, sign_in=False, liveness=False, silence_check=False,
        line_gap=False, delay_only=False, port_open=False, probe_first=True,
        control_link_push=False,
    ),
    "mqtt": TransportTraits(
        yaml=False, interchangeable=True, addressed=True, simulator="mqtt",
        byte_stream=False, line_form=None, request_reply=False, datagram=False,
        holds_session=False, sign_in=False, liveness=False, silence_check=False,
        line_gap=False, delay_only=False, port_open=False, probe_first=True,
        control_link_push=False,
    ),
    "snmp": TransportTraits(
        yaml=False, interchangeable=True, addressed=True, simulator="snmp",
        byte_stream=False, line_form=None, request_reply=True, datagram=True,
        holds_session=False, sign_in=False, liveness=False, silence_check=False,
        line_gap=False, delay_only=False, port_open=False, probe_first=False,
        control_link_push=False,
    ),
    # The computer's own digital inputs and outputs (transport/gpio.py): no
    # address, Linux only, simulated by the simulator's GPIO server.
    "gpio": TransportTraits(
        yaml=False, interchangeable=True, addressed=False, simulator="gpio",
        byte_stream=False, line_form=None, request_reply=False, datagram=False,
        holds_session=False, sign_in=False, liveness=False, silence_check=False,
        line_gap=False, delay_only=False, port_open=False, probe_first=False,
        control_link_push=False,
    ),
}


def transport_traits(transport: object) -> TransportTraits | None:
    """The row for ``transport`` as written, or None for a name that is no
    transport (a reader decides what an unknown one means for it)."""
    return TRANSPORT_TRAITS.get(transport) if isinstance(transport, str) else None


def transport_has(transport: object, trait: str) -> bool:
    """Whether ``transport`` has the yes-or-no column ``trait``: False for a
    name that is no transport. An unknown column raises AttributeError."""
    row = transport_traits(transport)
    return row is not None and bool(getattr(row, trait))


def transports_where(trait: str) -> tuple[str, ...]:
    """The transports whose ``trait`` column is true, in the table's order."""
    return tuple(name for name, row in TRANSPORT_TRAITS.items() if getattr(row, trait))


def simulator_stand_in(transport: object) -> str | None:
    """The simulator server a simulated device on ``transport`` is pointed
    at in its place, or None when it is served on its own transport (or by
    none: an unknown transport, or a bridge device)."""
    row = transport_traits(transport)
    if row is None or row.simulator in (None, transport):
        return None
    return row.simulator


# The views the schema, the checks' messages and the Programmer read, each a
# column of TRANSPORT_TRAITS in the table's order.
YAML_TRANSPORTS: tuple[str, ...] = transports_where("yaml")
PYTHON_ONLY_TRANSPORTS: tuple[str, ...] = tuple(
    name for name, row in TRANSPORT_TRAITS.items() if not row.yaml
)
# What a `transports:` list may name: in a Python driver, and in a YAML one.
PYTHON_INTERCHANGEABLE_TRANSPORTS: tuple[str, ...] = transports_where("interchangeable")
INTERCHANGEABLE_TRANSPORTS: tuple[str, ...] = tuple(
    name for name in PYTHON_INTERCHANGEABLE_TRANSPORTS if name in YAML_TRANSPORTS
)

# Port kinds a bridge driver may advertise (bridge.ports[].kind). A serial
# port vends a transparent TCP pass-through; an ir port sends each code through
# the bridge at send time. A relay port can be declared, and no device connects
# through one yet.
BRIDGE_PORT_KINDS: tuple[str, ...] = ("serial", "ir", "relay")

# Driver ids with these prefixes are authoring templates (the built-in
# generic devices). They are exempt from discovery validation — templates
# don't participate in device matching.
GENERIC_ID_PREFIXES: tuple[str, ...] = ("generic_",)

# --- value types -------------------------------------------------------------


class ValueTypeTraits(NamedTuple):
    """What one value type is and how each reader treats it: a row of
    :data:`VALUE_TYPE_TRAITS`.

    How a value a device sent is read as the type (its coercer) follows from
    two columns: a whole number when ``numeric`` and not ``real``, a real
    one when both, otherwise a boolean token for ``boolean`` and text for the
    rest (``compiled_protocol``'s wire forms).
    """

    #: A number: its declared ``min`` and ``max`` bound it, it may carry a
    #: conversion (``scale``, ``offset``, ``unknown``), a capture in another
    #: base decodes to it, and a person types one value for it.
    numeric: bool
    #: Read as a real number rather than a whole one: a value keeps its
    #: fraction, a slider steps by fractions, and its zero is ``0.0``.
    real: bool
    #: What a variable of the type holds when nothing it declares says
    #: otherwise (an integer's ``min`` and an enum's first value do).
    zero: str | int | float | bool
    #: The OSC type tag the simulator sends a value of the type under.
    osc_tag: str
    #: What the Simulator UI draws for it: ``slider`` (over a declared range,
    #: a readout without one), ``toggle``, ``choice`` (over its values) or
    #: ``text``.
    control: str
    #: The name the Driver Builder offers it under.
    label: str


#: THE table of what each value type is, for state variables, child state
#: variables and device settings: every reader of a type's traits asks it
#: (through the views below or :func:`value_type_traits`), and the Programmer
#: and the Simulator UI read it from their generated files.
#: tests/test_value_type_traits.py holds each row complete and fails a module
#: that writes a list of value types of its own. ``float`` is an accepted
#: spelling of ``number``, and every column says so.
VALUE_TYPE_TRAITS: dict[str, ValueTypeTraits] = {
    "string": ValueTypeTraits(
        numeric=False, real=False, zero="", osc_tag="s", control="text", label="String",
    ),
    "integer": ValueTypeTraits(
        numeric=True, real=False, zero=0, osc_tag="i", control="slider", label="Integer",
    ),
    "number": ValueTypeTraits(
        numeric=True, real=True, zero=0.0, osc_tag="f", control="slider", label="Number",
    ),
    "boolean": ValueTypeTraits(
        numeric=False, real=False, zero=False, osc_tag="i", control="toggle", label="Boolean",
    ),
    "enum": ValueTypeTraits(
        numeric=False, real=False, zero="", osc_tag="s", control="choice", label="Enum",
    ),
    "float": ValueTypeTraits(
        numeric=True, real=True, zero=0.0, osc_tag="f", control="slider", label="Float",
    ),
}

# Value types for state variables, child state variables, and device settings,
# in the table's order (the schema's enum and the checks' messages print it).
VALUE_TYPES: tuple[str, ...] = tuple(VALUE_TYPE_TRAITS)

#: The value types that are numbers. A command parameter's and a config
#: field's numeric types are the same names (neither takes another).
NUMERIC_TYPES: tuple[str, ...] = tuple(
    name for name, row in VALUE_TYPE_TRAITS.items() if row.numeric
)

#: The numeric types read as a real number rather than a whole one.
REAL_TYPES: tuple[str, ...] = tuple(
    name for name, row in VALUE_TYPE_TRAITS.items() if row.real
)


#: The types a reply mapping reads its value as (a mapping's ``type``): every
#: value type but ``enum``, whose choice is the text it came as, in the order
#: the schema and the Driver Builder's Type picker list them.
#: tests/test_value_type_traits.py holds it to VALUE_TYPES.
MAPPING_TYPES: tuple[str, ...] = ("string", "integer", "float", "number", "boolean")


def is_value_type(value_type: object) -> bool:
    """Whether a declaration's ``type`` has a row: a value type, or none
    (left out or null, which reads as ``string``). A check reading a file
    the contract has not passed skips one that has no row: the contract's
    own check names it."""
    return value_type is None or (
        isinstance(value_type, str) and value_type in VALUE_TYPE_TRAITS
    )


def value_type_traits(value_type: object) -> ValueTypeTraits:
    """The row for a declaration's ``type``. None (a type left out, or
    written null, which the loader warns on and loads) reads as ``string``.
    Any other name has no row and raises ValueError, for a reader whose answer
    to such a type is a refusal (the scaffold's)."""
    if value_type is None:
        return VALUE_TYPE_TRAITS["string"]
    if not is_value_type(value_type):
        raise ValueError(
            f"{value_type!r} is not a value type; use one of "
            + ", ".join(repr(name) for name in VALUE_TYPE_TRAITS)
        )
    return VALUE_TYPE_TRAITS[value_type]


def value_type_traits_or_text(value_type: object) -> ValueTypeTraits:
    """The row for a declaration's ``type``, a type with no row read as
    ``string``. A YAML file's loader refuses such a type, but a Python driver
    with one loads (the loader warns) and the simulator reads a YAML file as
    written, so a reader there draws or seeds it as the text it reads as
    rather than failing the device."""
    return value_type_traits(value_type if is_value_type(value_type) else "string")


# Types a command/action parameter may declare. No "float" (a number param
# covers it); "child_id" makes the param a picker over a declared child
# entity type's registered children.
PARAM_TYPES: tuple[str, ...] = (
    "string", "integer", "number", "boolean", "enum", "child_id",
)

# Param types only a Python driver may declare. A "file" param is a file the
# person picks on the device page; the driver receives it whole or in chunks
# (drivers/command_files.py), which needs driver code to put on the wire.
PYTHON_ONLY_PARAM_TYPES: tuple[str, ...] = ("file",)

# The largest file a "file" param takes, and what a param without its own
# `max_bytes` is held to. The upload is staged on the server's disk, so the
# free space is checked too.
FILE_PARAM_MAX_BYTES = 1024 * 1024 * 1024

# Keys a "file" param cannot carry: each one shapes a typed or picked value,
# and a file is neither.
FILE_PARAM_EXCLUDED_KEYS: tuple[str, ...] = (
    "default", "values", "child_type", "options_state", "options_from",
    "type_from", "min", "max", "decimals", "unit", "pattern", "trim", "secret",
    "scale", "offset", "map", "color_form",
)


def file_param_names(cmd_def: object) -> list[str]:
    """The params of a command that take a file, in declared order."""
    params = cmd_def.get("params") if isinstance(cmd_def, dict) else None
    if not isinstance(params, dict):
        return []
    return [
        name for name, pdef in params.items()
        if isinstance(pdef, dict) and pdef.get("type") == "file"
    ]


def is_file_command(cmd_def: object) -> bool:
    """Whether a command takes a file or hands one back.

    Such a command runs only where a person can give or take the file (Send
    Command on the device page, the Device Audit); every other door refuses
    it. The one rule the runtime gate, the authoring checks and the pickers
    all ask.
    """
    if not isinstance(cmd_def, dict):
        return False
    return bool(file_param_names(cmd_def)) or cmd_def.get("returns_file") is True

# Types a config_schema field may declare. "text" renders a multi-line box,
# "table" a row editor whose columns carry the scalar types.
CONFIG_FIELD_TYPES: tuple[str, ...] = (
    "string", "text", "integer", "number", "float", "boolean", "enum", "table",
)

# The cloud state relay's forwarding tiers (state_variables.*.cloud_priority).
CLOUD_PRIORITIES: tuple[str, ...] = ("low", "high")

# The forms a device takes or reports a color in (``color_form``), by what
# holds them: text for the whole color (each with orange written that way), one
# level between the value's min and max, or one coordinate on the CIE 1931
# chart. drivers/color_forms.py converts a color to each.
COLOR_TEXT_FORMS: dict[str, str] = {
    "code": "#FF8000", "hex": "FF8000", "rgb": "255,128,0",
}
COLOR_LEVEL_FORMS: tuple[str, ...] = (
    "red", "green", "blue", "hue", "saturation", "brightness",
)
COLOR_CHART_FORMS: tuple[str, ...] = ("cie_x", "cie_y")
COLOR_FORMS: tuple[str, ...] = (*COLOR_TEXT_FORMS, *COLOR_LEVEL_FORMS, *COLOR_CHART_FORMS)
#: How bright a light is. A command that takes this and no other part of a
#: color is the light's dimmer, and a state variable may hold it as well.
COLOR_BRIGHTNESS = "brightness"
#: What a state variable may hold: a whole color, or the light's brightness.
COLOR_READING_FORMS: tuple[str, ...] = (*COLOR_TEXT_FORMS, COLOR_BRIGHTNESS)

# Blocks whose keys become config fields a template/reference may name.
CONFIG_FIELD_SOURCES: tuple[str, ...] = ("config_schema", "default_config", "config_derived")

# Config keys a project keeps in its connections table rather than in the
# device's config: where and how the device is reached (address, sign-in,
# serial line, bridge binding, USB adapter identity). Names match what
# BaseDriver reads at runtime.
CONNECTION_FIELDS: frozenset[str] = frozenset({
    "host", "port", "username", "password", "base_url", "ssl",
    "baudrate", "bytesize", "parity", "stopbits", "flow_control",
    "bridge", "bridge_port", "usb_serial",
})

# The connection field that holds a login. ``username`` is a connection field
# too and is not a secret: it names an account rather than unlocking one.
PASSWORD_FIELD = "password"


def is_secret_setting(name: object, definition: object) -> bool:
    """Whether a setting holds a secret: THE rule every reader asks.

    A secret is the connection ``password``, whatever its definition says, or
    any field whose definition says ``secret: true`` (a config field, a
    command or action parameter, a device setting) or ``type: password``.
    ``type: password`` is not one of the types a field declares
    (``CONFIG_FIELD_TYPES``): it is an older spelling of ``secret: true`` that
    drivers still carry, so it keeps meaning the same thing. ``secret`` counts
    only when it is a real ``true``.

    ``name`` is the field's key, or None where only the definition is at hand.
    The platform adds the secrets that are not a driver's, such as the
    project's mesh key (``utils/log_redaction.py``), and the Programmer
    mirrors this rule (``secretSetting.ts``).
    """
    if name == PASSWORD_FIELD:
        return True
    if not isinstance(definition, dict):
        return False
    return definition.get("secret") is True or definition.get("type") == "password"


def secret_settings(schema: object) -> frozenset[str]:
    """The fields of a ``config_schema`` (or a parameter map) that hold a
    secret by :func:`is_secret_setting`. The connection password is a secret
    whether or not the schema describes it, so a caller that means it adds
    :data:`PASSWORD_FIELD` itself."""
    if not isinstance(schema, dict):
        return frozenset()
    return frozenset(
        str(name) for name, definition in schema.items()
        if is_secret_setting(name, definition)
    )


# THE types that hold typed text, the one kind of value a secret is. A PIN, a
# code or a key is text to the device, and the platform keeps a secret as
# text: saved on this system rather than in the project, and masked as text
# wherever it is shown. A field that declares no type is a string,
# ``password`` is the older spelling of a secret string, and ``text`` is a
# config field's multi-line string.
TEXT_TYPES: tuple[str, ...] = ("string", "text", "password")


def takes_text(definition: object) -> bool:
    """Whether a parameter or field holds typed text: its definition names
    one of :data:`TEXT_TYPES`, or no type at all."""
    return isinstance(definition, dict) and definition.get("type") in (None, *TEXT_TYPES)


def secret_off_text(name: object, definition: object) -> bool:
    """Whether a parameter is a secret (:func:`is_secret_setting`) that takes
    something other than text: a number, a choice, a true/false or a child,
    which the checker refuses where a driver is written. A file parameter is
    the file rules' (``FILE_PARAM_EXCLUDED_KEYS``)."""
    if not isinstance(definition, dict) or definition.get("type") in PYTHON_ONLY_PARAM_TYPES:
        return False
    return is_secret_setting(name, definition) and not takes_text(definition)


def marked_secret(definition: object) -> bool:
    """Whether a definition says ``secret: true`` itself, as a refusal that
    names why a field is secret tells apart from the name ``password``."""
    return isinstance(definition, dict) and definition.get("secret") is True


def marked_not_secret(definition: object) -> bool:
    """Whether a state variable's definition says ``secret: false``: its value
    is not a credential, whatever its name reads like. What an exit that masks
    a value by its name asks first (``utils/secret_exits``)."""
    return isinstance(definition, dict) and definition.get("secret") is False


def refused_secret_mark(definition: dict) -> bool:
    """Whether a state variable's definition says anything of ``secret`` but
    ``false``, the one thing it may say (:func:`marked_not_secret`)."""
    said = definition.get("secret")
    return said is not None and said is not False


# THE words a credential's name ends in, for the checker's warning on a
# parameter or config field that takes text and is not marked secret. A
# warning only: the mark is what makes a value secret (is_secret_setting).
CREDENTIAL_NAME_ENDINGS: tuple[str, ...] = (
    "password", "passphrase", "pin", "psk", "secret", "api_key", "stream_key",
)


def named_like_a_credential(name: object) -> bool:
    """Whether ``name`` ends in one of :data:`CREDENTIAL_NAME_ENDINGS`, read
    without case or separators, so ``streamKey`` and ``stream-key`` end in
    ``stream_key``."""
    return _ends_in_one_of(name, CREDENTIAL_NAME_ENDINGS)


#: THE words a color's name ends in, for the checker's warning on a parameter
#: that takes text and declares no ``color_form``. A warning only: nothing
#: reads a name to decide what a parameter is.
COLOR_NAME_ENDINGS: tuple[str, ...] = ("color", "colour", "rgb")


def named_like_a_color(name: object) -> bool:
    """Whether ``name`` ends in one of :data:`COLOR_NAME_ENDINGS`, read as
    :func:`named_like_a_credential` reads one."""
    return _ends_in_one_of(name, COLOR_NAME_ENDINGS)


def _ends_in_one_of(name: object, words: tuple[str, ...]) -> bool:
    if not isinstance(name, str):
        return False
    folded = _folded_name(name)
    return any(folded.endswith(_folded_name(word)) for word in words)


def _folded_name(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())

# --- transports with extra constraints ---------------------------------------
# Columns of TRANSPORT_TRAITS, named as the checks and their messages read them.

AUTH_TRANSPORTS: tuple[str, ...] = transports_where("sign_in")

# Auth handshake types the runtime implements.
AUTH_TYPES: tuple[str, ...] = ("telnet_login",)

LIVENESS_TRANSPORTS: tuple[str, ...] = transports_where("liveness")
SILENCE_CHECK_TRANSPORTS: tuple[str, ...] = transports_where("silence_check")
LINE_GAP_TRANSPORTS: tuple[str, ...] = transports_where("line_gap")

# Seconds between the lines a YAML driver sends on its own over
# LINE_GAP_TRANSPORTS when it declares no `inter_command_delay`. Sent back to
# back, a poll of any size reaches the device as one burst, and a device that
# reads slower than that keeps what fits in its receive buffer: the rest of
# the replies come back cut short or not at all. Devices differ and nothing
# measured fixes one right value. Some take a burst whole (one unit took 232
# lines 10 ms apart, another 17 lines with no gap at all); the protocols whose
# documents state a minimum ask for 100 to 500 ms, and their drivers declare
# it. So this is a floor for drivers that say nothing. Its cost is time: a
# start-up or a poll of N lines takes N times this (the largest start-up a
# library driver declares is 514 lines, 25.7 s). The driver validator warns
# when a poll takes longer than its interval.
DEFAULT_LINE_GAP_S = 0.05

# Seconds after a response rule's `then_query` lines have gone out during
# which another match of that rule (for the same child) sends nothing more
# (ConfigurableDriver._follow_up). The replies to those lines arrive inside
# this window, so a rule that its own queries' replies match reads once and
# stops instead of asking again for ever. A text protocol does not say which
# frame answers which line, so the bound is a time: wide enough for a device
# answering over a slow serial link, short enough that a second notice a few
# seconds later is read at once. A notice that does fall inside it is read by
# the next poll, as every notice was before then_query.
FOLLOW_UP_SETTLE_S = 2.0

# The transports a `discovery.port_open` hint can fire on (the port_open
# column). The generic-port rule that already guards that field only rejects
# ports that are too broad, never ports on the wrong protocol, so the driver
# validator warns of a hint on none of these.
PORT_OPEN_TRANSPORTS: tuple[str, ...] = transports_where("port_open")

# --- templates ---------------------------------------------------------------

# THE `{name}` or `{name:spec}` placeholder in a template: the name (group 1)
# and the format spec after its colon (group 2), which takes no braces so a
# token never spans two. The name has to be an identifier (ASCII letters,
# digits and underscores, not starting with a digit), so a literal JSON body,
# `{"vol": {level}}`, matches only on the real placeholder and never on the
# brace that opens the object, and `{1x}` or `{été}` is no placeholder at all:
# it goes out as typed. The runtime fills exactly these (pattern_fill's
# safe_substitute, and its fill_pattern for a reply pattern, a value as literal
# text; push's resolve_push_value), and every
# reader of a template reads them: the placeholder check (substitution_checks),
# a udp: port's config field and a sets: reference (bare_placeholder), the
# runtime's warning for one that survives substitution
# (ConfigurableDriver._substitute_for_wire), push's checks, an inline command's
# auto-declared parameters, the simulator's matchers and its validator's
# samples. The simulator's send-template reader keeps a copy, held equal by
# tests/test_placeholder_token.py because that module imports nothing outside
# the standard library; the same test runs every reader over the same
# templates in both directions. The driver model refuses a YAML parameter or
# config field whose name no placeholder can carry (driver_model).
_PLACEHOLDER_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
PLACEHOLDER = re.compile(r"\{(" + _PLACEHOLDER_NAME + r")(?::([^{}]*))?\}")
_IS_PLACEHOLDER_NAME = re.compile(_PLACEHOLDER_NAME)


def placeholder_names(template: str) -> list[str]:
    """The name in each :data:`PLACEHOLDER` of ``template``, in order,
    repeats kept."""
    return [match.group(1) for match in PLACEHOLDER.finditer(template)]


#: What a placeholder's name may be, as every message that asks for one says it.
PLACEHOLDER_NAME_RULE = (
    "use only letters, digits and underscores, starting with a letter or underscore"
)

# Braces round one word, with a format spec or none. A word no token carries
# ({1}, {2nd}) is a placeholder somebody meant: platforms before 0.41.0 asked
# for its value. A name with a space or a hyphen never was one, and a protocol
# may put such a name, or an id, in braces of its own.
_BRACED_WORD = re.compile(r"\{(\w+)(?::[^{}\s\"',]*)?\}")


def misnamed_placeholders(template: str) -> list[str]:
    """Each placeholder of ``template`` as typed whose name no
    :data:`PLACEHOLDER` can carry, once, in order: it is sent as it stands."""
    return list(dict.fromkeys(
        found.group(0) for found in _BRACED_WORD.finditer(template)
        if not is_placeholder_name(found.group(1))
    ))


def is_placeholder_name(name: object) -> bool:
    """Whether a :data:`PLACEHOLDER` can name ``name``: a parameter or config
    field named otherwise is never filled into a template."""
    return isinstance(name, str) and _IS_PLACEHOLDER_NAME.fullmatch(name) is not None


def bare_placeholder(text: object) -> str | None:
    """The name when ``text`` is one :data:`PLACEHOLDER` with no format spec,
    else None: a ``sets:`` value's reference to a parameter, a port's config
    field (a port is a number, so a spec has nothing to format)."""
    match = PLACEHOLDER.fullmatch(text) if isinstance(text, str) else None
    if match is None or match.group(2) is not None:
        return None
    return match.group(1)


# --- framing -----------------------------------------------------------------

# Receive-side frame_parser types a YAML driver may declare, and the
# per-type numeric constraints the runtime parsers accept.
FRAME_PARSER_TYPES: tuple[str, ...] = ("length_prefix", "fixed_length")
LENGTH_HEADER_SIZES: tuple[int, ...] = (1, 2, 4)
LENGTH_ENDIANS: tuple[str, ...] = ("big", "little")

# Send-side send_frame types (the send twin of frame_parser).
SEND_FRAME_TYPES: tuple[str, ...] = ("length_prefix",)

# Frame parsers a push: tcp_listener subscription may declare for its
# dial-back channel, and struct_frame's length-field sizes.
PUSH_FRAME_PARSER_TYPES: tuple[str, ...] = ("struct_frame", "length_prefix", "fixed_length")
STRUCT_LENGTH_SIZES: tuple[int, ...] = (1, 2, 4)

# --- push --------------------------------------------------------------------

# Push subscription types and the keys each accepts. Every type needs its
# own channel machinery in the runtime, so an unknown type is an error, and
# unknown keys are rejected against this table.
PUSH_TYPE_KEYS: dict[str, frozenset[str]] = {
    "multicast": frozenset({"type", "group", "port"}),
    "sse": frozenset({
        "type", "path", "idle_timeout", "session", "register", "unregister",
    }),
    "tcp_listener": frozenset({
        "type", "port", "frame_parser", "register", "unregister",
    }),
    "http_listener": frozenset({"type"}),
    "udp_listener": frozenset({"type", "port"}),
}

# The keys each push type requires (beyond "type" itself). Ordered — the
# schema's per-type required lists are built from these.
PUSH_TYPE_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "multicast": ("group", "port"),
    "sse": ("path",),
    "tcp_listener": ("port",),
    "http_listener": (),
    "udp_listener": ("port",),
}

# The keys a push.session block accepts (sse only): how the device names the
# session it opened, and which event ends it.
PUSH_SESSION_KEYS: tuple[str, ...] = ("header", "event", "key", "pattern", "close_event")

# The keys a push.register list entry accepts in its dict form.
PUSH_REGISTER_ENTRY_KEYS: tuple[str, ...] = ("command", "when", "each_child")

# --- children ----------------------------------------------------------------

# child_entity_types.*.id_format.type values.
CHILD_ID_TYPES: tuple[str, ...] = ("integer", "string")

# The mutually exclusive roster sources an instances: block may declare.
INSTANCE_SOURCES: tuple[str, ...] = ("count", "count_from", "ids_from", "ids")

# Who owns a child's `online` on a declarative roster -- the platform or the
# device. The same `instances: count: N` syntax means two different things and
# only the driver author knows which: six mic inputs on a mixer are always
# fitted, while seven AT-LINK extension slots are places where a device MAY be
# connected and usually are not.
#
#   assumed   the ids are all real hardware. The platform owns presence: online
#             while the device is reachable, offline while it is not. This is
#             the default, and flipping it would take every matrix output and
#             mixer input in the corpus offline until its driver learned to
#             assert presence.
#   reported  the ids are slots. The platform registers them `not_fitted` and
#             says nothing more; the driver's own responses are what put one
#             in service.
CHILD_PRESENCE_MODES: tuple[str, ...] = ("assumed", "reported")

# State keys the platform provides on every registered child, on top of
# whatever the type declares in state_variables. A driver never declares
# these and always may write them; a driver that DOES declare one keeps its
# own definition (label, help, cloud_priority), which is how a driver adds
# wording without taking the key over.
#
# All four are driver-managed — the platform seeds them and then has no
# opinion, because only the driver can see a sub-unit. `online` is presence.
# `label` is the user's friendly name. `offline_reason` / `offline_detail`
# are the child-level pair of the device's own offline_reason/offline_detail:
# a stable code automation can match on, and the sentence a person reads. The
# codes are below (CHILD_DRIVER_FAULT_CODES); what each one means to a person
# is openavc/core/connection_fault.py's.
#
# This tuple is the contract half — the names. It lives here rather than in
# base.py because avcdriver_semantic.py has to see it (a YAML driver writing
# one of these through child_set: is writing a key it never declared) and
# that module is stdlib-only and vendored into openavc-drivers.
# Name -> the state-variable definition each reserved prop gets when the
# driver has not declared one itself. The TYPE half matters beyond the schema:
# the declarative child_set: compiler coerces a captured value by its declared
# type, so without an entry here a YAML driver reporting `online` would land
# the STRING "false" rather than the boolean False -- and a string "false" is
# truthy, so an offline endpoint would draw as a lit green status light.
CHILD_RESERVED_PROP_SCHEMA: dict[str, dict[str, str]] = {
    "online": {"type": "boolean", "label": "Online"},
    "label": {"type": "string", "label": "Label"},
    "offline_reason": {"type": "string", "label": "Fault"},
    "offline_detail": {"type": "string", "label": "Fault Detail"},
}

CHILD_RESERVED_PROPS: tuple[str, ...] = tuple(CHILD_RESERVED_PROP_SCHEMA)

# The codes a child's `offline_reason` may hold, and which of them a driver may
# write. They are the contract's because the checker refuses a YAML driver
# writing any other (child_fault_checks) and reads only the contract; what each
# one means to a person, its sentence and which count as trouble are
# openavc/core/connection_fault.py's, which reads these names.

#: The device lists it, and it is not answering. Go find it: power, cabling,
#: network. This is absence, whether it was unplugged or has left the building.
CHILD_NOT_RESPONDING = "not_responding"
#: It IS answering (presence is fine, its control channel is live) but the
#: function it exists to perform is not running. Power-cycle or restart it.
#: This is the one the boolean could never say.
CHILD_SERVICE_FAULT = "service_fault"
#: The slot is empty: this id is a place something CAN be, and nothing is
#: there. Not a fault, and nothing to go and fix: a mixer with no AT-LINK
#: extensions chained to it is a correctly-configured mixer. Only a roster
#: whose driver reports presence (`instances.presence: reported`) uses it; on
#: an `assumed` roster every id is fitted by definition.
CHILD_NOT_FITTED = "not_fitted"
#: The parent device is unreachable, so nothing under it can be seen. The
#: platform's own: it marks every child in service with it when the device
#: drops and puts exactly those back when it returns. A driver writing it would
#: be claiming what it cannot see (its transport is gone), and the return would
#: put the child back in service against what the device said, so the checker
#: refuses it in a definition and the runtime drops it from any driver.
CHILD_PARENT_OFFLINE = "parent_offline"

#: The codes a driver may write: through ``BaseDriver.child_fault``, a
#: ``child_set:`` or ``child_list:``, or a child write of its own.
CHILD_DRIVER_FAULT_CODES: frozenset[str] = frozenset({
    CHILD_NOT_RESPONDING,
    CHILD_SERVICE_FAULT,
    CHILD_NOT_FITTED,
})

# The ``device.<id>.<key>`` keys the device manager writes for every device:
# its name and switches, whether it is connected, why it is away, its pause,
# sleep and restart, what all of that adds up to (``presence``, one word:
# ``core/device_presence.py``), its reconnect count, its web page. No driver
# declares them, and a reply rule's ``only_when:`` may gate on one by its bare
# name. The AI's property check and the device audit read this too
# (``core/device_info.py`` re-exports it); a new key the manager writes is
# added here, and tests/test_platform_device_keys.py fails until it is.
PLATFORM_DEVICE_KEYS: frozenset[str] = frozenset({
    "name", "enabled", "connected", "offline_reason", "offline_detail",
    "paused", "paused_for", "restarting", "restart_seconds", "asleep", "wake_command",
    "orphaned", "orphan_reason", "driver_not_loaded", "presence", "reconnect_attempt",
    "reconnect_failed", "web_ui_url",
})

# The flat keys a driver writes without declaring them: ``connected`` is
# seeded by the platform and owned by the device manager. The runtime takes a
# write of one without a word (``BaseDriver._check_undeclared_state``), so a
# reply rule writing one is not refused either.
PLATFORM_STATE_PROPS: frozenset[str] = frozenset({"connected"})

# --- OSC ---------------------------------------------------------------------

# OSC argument type tags the ConfigurableDriver runtime can encode from a YAML
# value. 'b' (blob/bytes) is intentionally excluded — there's no unambiguous way
# to express raw bytes in a YAML arg value, so it isn't a declarative type (the
# Driver Builder UI and avcdriver.schema.json omit it too). An unsupported tag
# is dropped silently at send time, yielding a malformed OSC message — catch it
# at load instead. Ordered (float, int, string, the wider 64-bit forms, then
# the argument-less tags) — this is the order pickers and the schema list them.
OSC_ARG_TYPES: tuple[str, ...] = ("f", "i", "s", "h", "d", "T", "F", "N")

# --- what each send carries ----------------------------------------------------

# A command, a device setting's write, a liveness: probe and an OSC on_connect
# message go out through the same builders: a line of the device's protocol,
# an HTTP request, an OSC message. So each field those forms carry is declared
# once here, with how the runtime fills it: a template (TEXT), a mapping whose
# text values are templates (TEXT_VALUES), OSC args whose values are templates
# (OSC_ARGS), or a word sent as written (WORD). The four blocks take their
# send fields from SEND_SHAPES (send_fields below), and the checks read every
# template a send carries off the same table (drivers/send_shape.py). A
# command's udp: and ir: forms are blocks of their own (udpSendEntry, the IR
# code set), sent beside the device's connection.
SEND_TEXT = "text"
SEND_TEXT_VALUES = "text_values"
SEND_OSC_ARGS = "osc_args"
SEND_WORD = "word"

SEND_FIELDS: dict[str, tuple[dict, str]] = {
    "send": ({"type": "string"}, SEND_TEXT),
    "method": ({"type": "string"}, SEND_WORD),
    "path": ({"type": "string"}, SEND_TEXT),
    "body": ({"type": "string"}, SEND_TEXT),
    "query_params": ({"type": "object"}, SEND_TEXT_VALUES),
    "headers": ({"type": "object"}, SEND_TEXT_VALUES),
    "address": ({"type": "string", "pattern": OSC_ADDRESS_PATTERN}, SEND_TEXT),
    "args": ({"type": "array", "items": {"ref": "oscArg"}}, SEND_OSC_ARGS),
}

# Each origin of a send: the fields its block takes, in the order the
# contract lists them. A probe's send is its line, or its OSC address on osc.
SEND_SHAPES: dict[str, tuple[str, ...]] = {
    "command": ("send", "method", "path", "body", "query_params", "headers", "address", "args"),
    "setting_write": ("send", "method", "path", "body", "query_params", "headers", "address", "args"),
    "liveness": ("send", "args"),
    "start_up_message": ("address", "args"),
}

# What fills each origin's templates: the device's config, the values the
# platform supplies (``PLATFORM_SUBSTITUTIONS`` in declared_names: a push
# callback URL, a session, a listener port), the command's own
# parameters, a setting's new {value}. A probe and a start-up message are
# filled from the config alone, long after any command's parameters are gone.
SEND_FILLS: dict[str, tuple[str, ...]] = {
    "command": ("config", "platform", "params"),
    "setting_write": ("config", "platform", "value"),
    "liveness": ("config",),
    "start_up_message": ("config",),
}


def send_fields(origin: str, docs: dict[str, dict] | None = None) -> dict[str, dict]:
    """One origin's send fields as the contract declares them: each field's
    shape from SEND_FIELDS, in SEND_SHAPES' order, with the words (and any
    other key) ``docs`` gives that origin's field."""
    docs = docs or {}
    return {
        name: {**copy.deepcopy(SEND_FIELDS[name][0]), **docs.get(name, {})}
        for name in SEND_SHAPES[origin]
    }


# --- which form a send goes out in --------------------------------------------

# A command goes out in one form, chosen by the fields it fills, in this
# order: an IR code through the bound bridge, a udp: datagram beside the
# connection, an OSC message, an HTTP request, else a line of the device's
# protocol. Each row is the form and the fields that choose it; a field that
# is null, false, zero, or an empty string, list or mapping chooses nothing,
# so a path: "" left beside a send sends the line. A device setting's write takes
# the last three. drivers/command_form.py reads this table for the runtime,
# the checker and the simulator, and the Driver Builder reads it from
# types.gen.ts.
SEND_FORMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ir", ("ir",)),
    ("udp", ("udp",)),
    ("osc", ("address",)),
    ("http", ("path", "method")),
    ("raw", ("send",)),
)

# The forms each origin of a send can take, from SEND_FORMS.
SEND_FORM_ORIGINS: dict[str, tuple[str, ...]] = {
    "command": ("ir", "udp", "osc", "http", "raw"),
    "setting_write": ("osc", "http", "raw"),
}

# --- command params ----------------------------------------------------------

# Sources a param's option list can cascade from (`options_from.source`).
PARAM_OPTIONS_FROM_SOURCES: tuple[str, ...] = ("child_schema",)

# --- routing -----------------------------------------------------------------

# The keys a routing plane takes from the routing: block above it, in the order
# the block declares them: every key but its planes and its params. The load-time
# check (routing_checks) and the runtime that reads the block
# (ui/matrix_inference) both merge a plane over these.
ROUTING_INHERITED: tuple[str, ...] = (
    "destination_child_type",
    "source_child_type",
    "command",
    "destination_param",
    "source_param",
)

# --- actions -----------------------------------------------------------------

# Action kinds the platform understands. "command" promotes an existing command
# (runs online through send_command); "setup" is the offline-capable
# provisioning wizard handled by the driver's run_setup_action(); "link" opens a
# URL (the device's web UI) in a new tab, purely client-side.
ACTION_KINDS: tuple[str, ...] = ("command", "setup", "link")

# The driver method each Python-only action kind runs. The declarative runtime
# has none of them, so a YAML driver cannot declare these kinds.
ACTION_KIND_HANDLERS: dict[str, str] = {"setup": "run_setup_action"}

# Action kinds only a Python driver can declare, and the ones a YAML driver may.
PYTHON_ONLY_ACTION_KINDS: tuple[str, ...] = tuple(ACTION_KIND_HANDLERS)
YAML_ACTION_KINDS: tuple[str, ...] = tuple(
    k for k in ACTION_KINDS if k not in PYTHON_ONLY_ACTION_KINDS
)

# How an action's visibility tracks the device's connection state.
AVAILABILITIES: tuple[str, ...] = ("online", "offline", "always")

# Operators accepted in a visible_when or only_when condition: the shared
# condition evaluator's (core/condition_eval.py OPERATORS, then its
# OPERATOR_ALIASES), written out because this module imports nothing of the
# platform. tests/test_visible_when_operators.py holds the two together.
_SPELLED_OUT_OPERATORS = (
    "equal", "not_equal", "greater_than", "less_than", "greater_or_equal", "less_or_equal",
)
VISIBLE_WHEN_OPERATORS: tuple[str, ...] = (
    "eq", "ne", "gt", "lt", "gte", "lte", "truthy", "falsy",
    "equals", "not_equals", "==", "!=", ">", "<", ">=", "<=",
    *_SPELLED_OUT_OPERATORS,
)

# --- discovery ---------------------------------------------------------------

# Ports a discovery `port_open` hint may NOT use: every web/SSH admin host
# answers on these, so an open-port hint there would match the whole subnet.
# 8000 / 8080 / 8443 / 8888 are admin-UI alternates that show up on far too
# many devices to narrow anything. Ordered for display.
DISALLOWED_OPEN_PORTS: tuple[int, ...] = (22, 80, 443, 8000, 8080, 8443, 8888)

# How long a discovery probe waits for its answer when it does not say
# (timeout_ms), by kind, and the longest it may say: a longer wait stretches
# every scan. A probe's `then:` step waits as long as its probe when it does
# not say. The discovery reader (discovery_block) and the Builder read these.
TCP_PROBE_TIMEOUT_MS: int = 3000
UDP_PROBE_TIMEOUT_MS: int = 2000
MAX_PROBE_TIMEOUT_MS: int = 10000

# The tcp_probe keys that mean something only over TLS: the discovery reader
# refuses one on a probe without tls: true, and the Builder drops each when
# TLS is turned off.
TLS_ONLY_PROBE_KEYS: tuple[str, ...] = ("cert_subject",)

# A `then:` step as the Builder starts one: it expects no answer (the case the
# step exists for) and waits briefly, since proving silence costs the whole
# wait. It has nothing to send yet; the reader names that until it does.
FOLLOW_UP_STEP_TEMPLATE: dict[str, Any] = {"expect_silence": True, "timeout_ms": 600}

# --- shared predicates -------------------------------------------------------


def is_multicast_group(value: str) -> bool:
    """True when ``value`` is an IPv4 multicast group literal (224.0.0.0/4)."""
    try:
        return ipaddress.IPv4Address(value).is_multicast
    except (ipaddress.AddressValueError, ValueError):
        return False


# =============================================================================
# The field registry
# =============================================================================
#
# FIELDS (top-level driver-definition fields) and DEFS (shared sub-object
# shapes) describe every field of the .avcdriver contract: its type, its
# accepted values, its numeric/pattern constraints, which tier requires it,
# and its documentation. The generator (openavc/drivers/contract_gen.py)
# renders them into the published JSON Schemas (avcdriver.schema.json for
# YAML drivers, pythondriver.schema.json for Python DRIVER_INFO) and the
# Programmer IDE's generated driver types — so adding or changing a field
# here updates every authoring and validation surface in one edit.
#
# A field node is a plain dict. Recognized keys:
#
#   type        JSON type name, or a tuple of them ("string", ("string", "null"))
#   enum        accepted values (ordered tuple — usually a constant from above)
#   python_enum wider value set for the Python-driver tier (ssh/mqtt
#               transports, kind: setup); omitted = same as enum
#   const       exact required value
#   pattern     regex the value must match; format = JSON-Schema format tag
#   min / max / emin           minimum / maximum / exclusiveMinimum
#   min_len / min_items / min_props   minLength / minItems / minProperties
#   doc         description shown by editors and docs
#   since       the platform version that first understood this field. A
#               driver that uses it must declare min_platform_version at
#               least this high or it installs on releases that ignore it —
#               see platform_requirements() below. Rendered into the
#               published description, so the floor is documented and
#               enforced from the one annotation.
#   since_values  per-value floors for an enum whose members did not all
#               land together, e.g. {"table": "0.23.0"} on a config field's
#               type. Applies on top of the node's own `since`.
#   yaml_since_values  per-value floors that bind a YAML driver only, for a
#               value an older release's YAML loader refuses (the whole
#               driver fails to load) while its Python loader ignores it
#               (the driver runs without the feature). A Python driver
#               using the value raises no floor: the Python schema renders
#               it as an enhancement. Prove both halves on the older release
#               before choosing it over since_values.
#   since_with  per-context floors, a tuple of {keys, version}: this field
#               needs that version when the entry ALSO carries those sibling
#               keys. For a field that grew a second form later than the
#               field itself — child_set: has worked on regex rules since
#               0.22.0 and on a json: true rule only since 0.34.0, and the
#               difference is not visible in the field's own value. Rendered
#               into the published description like `since`, and applied on
#               top of it by platform_requirements().
#   enhancement_since  the platform version that first ACTS on this field,
#               for a field that only makes a driver better: on an older
#               platform the field is ignored (the loader logs a key it does
#               not know) and the driver still runs correctly, just slower or
#               plainer. It does NOT raise min_platform_version, so a driver
#               that adopts it stays installable on the releases before.
#               Rendered into the published description. Prefer it to `since`
#               whenever that holds; `since` is for a field the driver is
#               wrong without (a conversion, a gate, framing).
#   discovery_since  the platform version whose discovery reader first reads
#               this part of a `discovery:` block: on the block itself, the
#               release that first read it, and on each key a later release
#               added. A key without one is read wherever the block is. It
#               does NOT raise min_platform_version: discovery_release turns
#               it into the `requires:` the block is written with (in the
#               driver file where the block needs more than the driver's
#               floor, discovery_stamp_errors, and in the catalog's index for
#               every block), so an older platform skips the block rather
#               than misreading or refusing it. Rendered into the published
#               description.
#   discovery_since_forms  per-form releases for a discovery value a later
#               release reads differently from the same key: a tuple of
#               {form, says, version}. `form` names the test that recognizes
#               it (discovery_release.FORMS), `says` is how the description
#               names it. Read and rendered like discovery_since.
#   req         top-level requiredness tier: "platform" (loader rejects
#               without it) or "catalog" (community publishing requires it)
#   fields      child fields of an object (ordered dict of nodes)
#   required    required child-field names (ordered tuple)
#   extra       additionalProperties: True/False or a node for map values
#   prop_names  propertyNames constraint node
#   items       array item node
#   one_of / any_of / all_of   alternative shapes (tuple of nodes)
#   not_        negative constraint (raw JSON-Schema fragment)
#   ref         name of a DEFS entry ("$ref" in the schema)
#   raw         raw JSON-Schema fragment merged into the node verbatim —
#               the escape hatch for combinators the keys above don't model
#
# ANY marks a member that accepts any value (JSON Schema `true`).

ANY: dict = {"any": True}

# Value conversion between the number a device sends and the real value.
# Shared by device and child state variables and by command
# params; the runtime applies it in compiled_protocol (reading_from_wire /
# value_to_wire). YAML drivers only: a Python driver converts in code.
#: ``color_form`` on a command parameter and on a state variable.
PARAM_COLOR_FORM: dict = {
    'type': 'string',
    'enum': COLOR_FORMS,
    'doc': "Says this parameter is a color, or one part of one, and how the device takes it. Whoever sends the command gives the color as a #RRGGBB code and the platform converts it: code is \"#FF8000\", hex is \"FF8000\" and rgb is \"255,128,0\", each on a string parameter; red, green, blue, hue, saturation and brightness are one level each, placed between the parameter's min and max (declare both), on an integer or number parameter; cie_x and cie_y are the color's place on the CIE 1931 chart, on a number parameter. A command that takes a color in parts declares one form on each part. A command that takes brightness and no other part is the light's dimmer. A value that is not a #RRGGBB code is sent as given. The UI Builder reads this to connect a Color Picker to the light and to fill the command in.",
    'enhancement_since': '0.43.0',
}
VARIABLE_COLOR_FORM: dict = {
    'type': 'string',
    'enum': COLOR_READING_FORMS,
    'doc': 'Says this variable holds a light\'s color, and how it is written: code is "#FF8000", hex is "FF8000" and rgb is "255,128,0", on a string variable; or that it holds the light\'s brightness (brightness), on an integer or number variable with min and max. The UI Builder reads this to connect a Color Picker to the light.',
    'enhancement_since': '0.43.0',
}
#: ``secret`` on a state variable, a child type's included.
VARIABLE_NOT_SECRET: dict = {
    'type': 'boolean',
    'const': False,
    'doc': 'Only false. Says this value is not a login or a key although its name reads like one: the device\'s own id for a preset (a token), an access mode (private). OpenAVC Cloud, the AI assistant, a problem report, a device audit and the log show a value named like a credential (a token, a password, a session key) as ***, and show this one as it is. Leave it out for a value that does sign in to something.',
    'enhancement_since': '0.43.0',
}
VALUE_SCALE: dict = {
    'type': 'number',
    'doc': "YAML drivers, numeric types only. What one step of the device's own number is worth in real units: the real value is raw × scale + offset (e.g. 0.01 for a fader the device reports in hundredths of a dB). Default 1. On a command parameter it converts the other way before sending: raw = (value - offset) / scale, rounded to a whole number.",
    'since': '0.37.0',
}
VALUE_OFFSET: dict = {
    'type': 'number',
    'doc': "YAML drivers, numeric types only. Added after scale: the real value is raw × scale + offset (e.g. -18 for gain the device sends as 000-060 meaning -18 to +42 dB). Default 0. Declare the same scale and offset on the state variable that holds the value and on the command parameter that sets it; a device setting converts through its state variable.",
    'since': '0.37.0',
}
VALUE_UNKNOWN: dict = {
    'type': 'array',
    'min_items': 1,
    'items': {'type': ['integer', 'number', 'string']},
    'doc': "YAML drivers, numeric types only. Values the device sends to mean it has no reading (e.g. [255] for an unknown battery temperature): the state variable is set to empty instead. A number matches by value (255 matches 0255); a string matches exactly. A response rule's map: is applied first.",
    'since': '0.37.0',
}

# The keys a declaration converts through, in the order the checks name them:
# what compiled_protocol reads off a state variable, and what
# conversion_checks refuses where nothing would apply them. The registry
# entries above carry the same names (tests/test_conversion_keys.py).
CONVERSION_KEYS: tuple[str, ...] = ("scale", "offset", "unknown")
# A command parameter's: it is sent, never read as a reading, so it has no
# unknown, which goes on the state variable a reply sets
# (conversion_checks.param_unknown_issues, compiled_protocol.param_conversion).
PARAM_CONVERSION_KEYS: tuple[str, ...] = ("scale", "offset")

# Column types for a table config field: the scalar config types (a table
# inside a table cell is not a thing).
_COLUMN_TYPES: tuple[str, ...] = tuple(t for t in CONFIG_FIELD_TYPES if t != "table")

# --- simulator controls ------------------------------------------------------

# THE controls the Simulator UI draws from a simulated device's ``controls``
# list (a simulator: section's, or a Python simulator's SIMULATOR_INFO's), one
# row per type, in the order a sentence names them: what it draws (``doc``),
# the fields it reads, each declared by its node, the ones it cannot be drawn
# without (``required``), and ``label_shown`` where it shows its label with
# nothing in its place (one left out reads "undefined": a warning, never a
# refusal). Every other reader is built from this table: the DEFS node
# ``simulatorControl`` (each control's value judged by the form its type
# names), the simulator validator's table (openavc/simulator/control_checks.py)
# and the Simulator UI's ControlDef union (web/simulator/src/store/
# controls.gen.ts, from ``python -m openavc.drivers.contract_gen``). A new type
# is a row here and a card in the Simulator UI, whose build fails until its
# renderer has a case for it. A key a control does not declare is left alone:
# the Simulator UI does not read it.
#: What a simulated device does when bytes arrive while its buffer is full
#: (simulator.capacity.on_overflow); the first is the default. The simulator
#: (simulator/capacity.py), the Driver Builder and the Simulator UI read it.
SIMULATOR_OVERFLOW_ACTIONS: tuple[str, ...] = ("discard", "silence")

#: What a simulated device that serves one TCP connection at a time does when
#: another arrives (simulator.single_client). The simulator
#: (simulator/single_client.py), the Driver Builder and the Simulator UI read it.
SINGLE_CLIENT_MODES: tuple[str, ...] = ("newest", "oldest", "reject")

_CONTROL_KEY: dict = {'type': 'string', 'doc': 'The state key the control shows and sets.'}
_CONTROL_LABEL: dict = {'type': 'string', 'doc': 'The name shown on the control.'}


def _control_names(what: str) -> dict:
    return {'type': 'array', 'items': {'type': 'string'}, 'doc': f'The name of each {what}, in order.'}


def _toggle_value(word: str, examples: str, default: str) -> dict:
    return {
        'type': ('string', 'number', 'boolean'),
        'doc': f'What the state key holds when it is {word}, as the device keeps it ({examples}); {default} when left out.',
        'enhancement_since': '0.43.0',
    }


SIMULATOR_CONTROLS: dict[str, dict] = {
    'power': {
        'doc': 'A power button with a light, for an on/off state key.',
        'fields': {'key': _CONTROL_KEY, 'label': _CONTROL_LABEL},
        'required': ('key',),
    },
    'select': {
        'doc': "A row of buttons, one per option; the one lit is the key's value.",
        'fields': {
            'key': _CONTROL_KEY,
            'options': {
                'type': 'array',
                'items': {'type': ('string', 'number', 'boolean')},
                'doc': 'The values the buttons set, each as the state key holds it.',
            },
            'labels': {
                'type': 'object',
                'extra': {'type': 'string'},
                'doc': "The text on an option's button, keyed by the option; the option itself when left out.",
            },
            'label': _CONTROL_LABEL,
        },
        'required': ('key', 'options'),
    },
    'slider': {
        'doc': 'A slider with its value beside it.',
        'fields': {
            'key': _CONTROL_KEY,
            'min': {'type': 'number', 'doc': 'The value at the left end.'},
            'max': {'type': 'number', 'doc': 'The value at the right end.'},
            'step': {'type': 'number', 'doc': 'How far one notch moves it.'},
            'unit': {'type': 'string', 'doc': 'Shown after the value.'},
            'label': _CONTROL_LABEL,
        },
        'required': ('key', 'min', 'max'),
    },
    'toggle': {
        'doc': 'An on/off button that shows its label with ON or OFF.',
        'fields': {
            'key': _CONTROL_KEY,
            'on_value': _toggle_value('on', '1, "ON"', 'true'),
            'off_value': _toggle_value('off', '0, "OFF"', 'false'),
            'label': _CONTROL_LABEL,
        },
        'required': ('key',),
        'label_shown': True,
    },
    'matrix': {
        'doc': 'An input by output routing grid.',
        'fields': {
            'inputs': {'type': 'integer', 'doc': 'How many inputs, numbered from 1.'},
            'outputs': {'type': 'integer', 'doc': 'How many outputs, numbered from 1.'},
            'state_pattern': {
                'type': 'string',
                'doc': "The state key holding an output's input, with {output} for its number.",
            },
            'label': _CONTROL_LABEL,
            'input_labels': _control_names('input'),
            'output_labels': _control_names('output'),
        },
        'required': ('inputs', 'outputs', 'state_pattern'),
    },
    'meters': {
        'doc': 'Level meter bars, one per channel.',
        'fields': {
            'channels': {'type': 'integer', 'doc': 'How many channels, numbered from 1.'},
            'key_pattern': {
                'type': 'string',
                'doc': "The state key holding a channel's level, with {ch} for its number.",
            },
            'mute_pattern': {
                'type': 'string',
                'doc': "The state key holding a channel's mute, with {ch} for its number.",
            },
            'label': _CONTROL_LABEL,
        },
        'required': ('channels', 'key_pattern'),
    },
    'presets': {
        'doc': 'Preset buttons, numbered (count) or named (names).',
        'fields': {
            'key': _CONTROL_KEY,
            'count': {'type': 'integer', 'doc': 'How many numbered presets.'},
            'names': _control_names('preset'),
            'label': _CONTROL_LABEL,
        },
        'required': ('key',),
    },
    'group': {
        'doc': 'Other controls under one label.',
        'fields': {
            'label': _CONTROL_LABEL,
            'controls': {'type': 'array', 'items': {'ref': 'simulatorControl'}},
        },
        'required': ('controls',),
        'label_shown': True,
    },
    'indicator': {
        'doc': "A read-only display of the key's value.",
        'fields': {
            'key': {'type': 'string', 'doc': 'The state key the control shows.'},
            'label': _CONTROL_LABEL,
            'color_map': {
                'type': 'object',
                'extra': {'type': 'string'},
                'doc': 'The color shown for a value, keyed by the value.',
            },
        },
        'required': ('key',),
        'label_shown': True,
    },
}


def _control_form(name: str, declared: dict) -> dict:
    """One control type's form in ``simulatorControl``: a mapping whose
    ``type`` is ``name``, holding the fields the type declares."""
    return {
        'type': 'object',
        'doc': declared['doc'],
        'fields': {'type': {'const': name}, **declared['fields']},
        'required': ('type', *declared['required']),
        'extra': True,
    }


def _ir_code_fields() -> dict:
    """An IR code's two fields, as a command's ``ir:`` block and one code of
    an ``ir_codes`` map each hold them. The repeat's range is the one rule's
    (drivers/ir_code.py reads it here)."""
    return {
        'pronto': {
            'type': 'string',
            'min_len': 1,
            'doc': 'The code as Pronto hex: space-separated four-digit hex words (a learned code starts 0000). The bridge driver converts it to its own wire format when it sends.',
        },
        'repeat': {
            'type': 'integer',
            'min': 1,
            'max': 50,
            'doc': 'How many times the code is sent, a whole number from 1 to 50. Default 1. A device whose saved repeat is outside the range sends the nearest the range allows, a fraction rounded down, and its page says so.',
        },
    }


# Why a query line is written as a mapping rather than a string: a ``{send}``
# entry carries at least one of these (``queryEntry``'s any_of is built from
# it). The one reading of an entry's form is drivers/query_entry.py.
QUERY_ENTRY_REASONS = ('when', 'query_for', 'when_state')


FIELDS = {
    'id': {
        'req': 'platform',
        'type': 'string',
        'pattern': DRIVER_ID_PATTERN,
        'doc': 'Unique driver identifier. Lowercase alphanumeric with underscores.',
    },
    'name': {
        'req': 'platform',
        'type': 'string',
        'doc': 'Human-readable display name.',
    },
    'manufacturer': {
        'req': 'catalog',
        'type': 'string',
        'doc': 'Manufacturer name. Must exist in manufacturers.json for catalog submission.',
    },
    'category': {
        'req': 'catalog',
        'type': 'string',
        'enum': CATEGORIES,
        'doc': 'Driver category. One of the ten catalog categories.',
    },
    'version': {
        'req': 'catalog',
        'type': 'string',
        'pattern': SEMVER_PATTERN,
        'doc': 'Semantic version, e.g. 1.0.0.',
    },
    'author': {
        'req': 'catalog',
        'type': 'string',
        'doc': 'Driver author.',
    },
    'transport': {
        'req': 'platform',
        'type': 'string',
        'enum': YAML_TRANSPORTS,
        'python_enum': YAML_TRANSPORTS + PYTHON_ONLY_TRANSPORTS,
        'since_values': {'snmp': '0.34.0', 'gpio': '0.42.1'},
        'doc': 'Transport the driver uses to reach the device. Use "bridge" for a device that has no address of its own and emits through a live bridge instance (an IR device on an emitter port); it opens no socket and routes commands via the bridge. A Python driver uses "gpio" for the digital inputs and outputs of the computer OpenAVC runs on (Linux only).',
    },
    'transports': {
        'type': 'array',
        'doc': 'Optional. Transports this driver can use interchangeably (e.g. ["tcp", "serial"] for a text protocol whose command/response strings are byte-identical over the network or a serial line). The per-device connection picks the actual transport; listing "serial" makes the device offerable over a direct serial port or through a bridge. Opt-in: only declare it when the strings really are identical across the listed media.',
        'items': {
            'type': 'string',
            'enum': INTERCHANGEABLE_TRANSPORTS,
            'python_enum': PYTHON_INTERCHANGEABLE_TRANSPORTS,
        },
    },
    'bridge': {
        'type': 'object',
        'doc': 'Optional. Declares this driver as a bridge: a device that exposes typed ports other devices connect through (e.g. a serial-to-Ethernet or IR bridge). The port declaration is valid in YAML, but the runtime behind a port needs a Python driver: pushing serial line settings to the hardware (prepare_bridge_port), and emitting/learning IR (bridge_emit / bridge_learn_*) for ir ports.',
        'fields': {
            'ports': {
                'type': 'array',
                'doc': 'The typed ports this bridge advertises.',
                'items': {
                    'type': 'object',
                    'fields': {
                        'id': {
                            'type': 'string',
                            'doc': 'Port id referenced by a downstream device\'s bridge_port (e.g. "serial:1").',
                        },
                        'kind': {
                            'type': 'string',
                            'enum': BRIDGE_PORT_KINDS,
                            'doc': 'Port kind. A serial port vends a transparent TCP pass-through; an ir port sends each code through the bridge at send time. A relay port can be declared, but no device connects through one yet.',
                        },
                        'passthrough_port': {
                            'type': 'integer',
                            'min': 1,
                            'max': 65535,
                            'doc': 'For serial ports: the TCP port on the bridge host that transparently pipes this serial line (e.g. 4999).',
                        },
                        'label': {
                            'type': 'string',
                            'doc': 'Human-readable port label shown in the connection picker.',
                        },
                    },
                    'required': ('id', 'kind'),
                },
            },
        },
        'required': ('ports',),
    },
    'description': {
        'req': 'catalog',
        'type': 'string',
        'doc': 'Brief description of what the driver controls.',
    },
    'source_url': {
        'req': 'catalog',
        'type': 'string',
        'pattern': URL_PATTERN,
        'doc': 'Protocol reference or product documentation URL. Must start with http:// or https://.',
    },
    'delimiter': {
        'type': 'string',
        'doc': 'Message delimiter. Default "\\r". Use "\\r\\n" for CRLF. Escape sequences \\r, \\n and \\xHH are interpreted. In a driver file, write a byte above 7F in single quotes: in double quotes YAML makes it a character, which is sent as two bytes.',
    },
    'command_prefix': {
        'type': 'string',
        'doc': "Opt-in constant string prepended to every command's send string (a fixed packet header). Set it once instead of repeating it on each command. Byte-stream transports only (tcp/serial/udp); never applied to OSC or HTTP. Supports the same escape sequences and {config} substitution as send. A command can opt out with raw: true.",
        'since': '0.23.0',
    },
    'command_suffix': {
        'type': 'string',
        'doc': "Opt-in constant string appended to every command's send string (its terminator). Set it once so you don't type \\r on each command. Byte-stream transports only (tcp/serial/udp). Supports the same escape sequences and {config} substitution as send. A command can opt out with raw: true.",
        'since': '0.23.0',
    },
    'inline_protocol': {
        'type': 'boolean',
        'doc': 'Built-in generic devices only. When true, the device page shows a no-code Commands & Responses editor that stores commands/responses/state_variables in the device config and merges them into this driver at runtime. Community drivers ship their commands and responses in the driver file and should not set this.',
    },
    'ir_codes': {
        'type': 'boolean',
        'doc': 'Marks this as an IR code-set device (a device controlled by an infrared remote through an IR bridge). When true, the device page shows the IR Codes editor (learn / paste Pronto / type sendir / database search / test emit) and each code in the ir_codes map becomes a device command that emits through the bound bridge\'s IR port. A build-your-own IR device authors codes per-device; a community IR driver ships its code-set in default_config.ir_codes. Codes are stored as vendor-neutral Pronto hex plus a per-command repeat. Use transport "bridge" with this.',
        'since': '0.22.0',
    },
    'ports': {
        'type': 'array',
        'doc': 'TCP/UDP ports the device listens on (catalog metadata only).',
        'items': {
            'type': 'integer',
            'min': 1,
            'max': 65535,
        },
    },
    'protocols': {
        'type': 'array',
        'doc': 'Protocol names this driver speaks, e.g. ["pjlink"]. Helps discovery match devices to drivers.',
        'items': {
            'type': 'string',
            'min_len': 1,
        },
    },
    'simulated': {
        'type': 'boolean',
        'doc': 'Set by the community catalog from the driver\'s files: true for every YAML driver, and for a Python driver whose <driver>_sim.py beside it simulates its id. A value written in the driver file is not used.',
    },
    'verified': {
        'type': 'boolean',
        'doc': 'True once the driver has been validated against real hardware.',
    },
    'web_ui': {
        'type': ['boolean', 'string'],
        'doc': 'Controls the \'Open Web UI\' button. Leave unset for auto-detect: the platform finds a reachable web URL (HTTP devices from config, others from a port probe / discovery scan) and adds the button on its own. true forces it on (opens https://{host}); a string forces it on with that URL template (e.g. "http://{host}:8080") with {host}/{port}/{config_key} substitution; false forces it off.',
        'since': '0.24.0',
    },
    'min_platform_version': {
        'type': ['string', 'null'],
        'pattern': PLATFORM_VERSION_PATTERN,
        'doc': 'Minimum OpenAVC version required. Blocks install on older platforms missing a needed feature. A release (0.40.0), or a pre-release of one (0.40.0-rc1), which is older than its release: a 0.40.0-rc1 system does not meet a 0.40.0 floor.',
    },
    'tags': {
        'type': 'array',
        'doc': 'Search/browse tags. Lowercase, hyphen-separated, alphanumeric.',
        'items': {
            'type': 'string',
            'pattern': TAG_PATTERN,
        },
    },
    'help': {
        'ref': 'helpBlock',
    },
    'deprecated': {
        'type': 'boolean',
        'doc': 'True if this driver is superseded. Requires replacement_id.',
    },
    'replacement_id': {
        'type': 'string',
        'doc': 'ID of the driver that replaces this one. Only valid when deprecated is true.',
    },
    'compatible_models': {
        'type': 'array',
        'doc': 'Specific device models this driver supports, with confidence levels.',
        'items': {
            'ref': 'compatibleModelsEntry',
        },
    },
    'default_config': {
        'type': 'object',
        'doc': 'Default values for config fields (e.g. host, port, poll_interval, inter_command_delay).',
        'fields': {
            'ir_codes': {
                'type': 'object',
                'doc': "An IR code-set driver's shipped codes (with ir_codes: true), keyed by command name. Each device of the driver gets them as commands, and a device's own code of the same name replaces one.",
                'extra': {
                    'ref': 'irCodeEntry',
                },
            },
        },
        'extra': True,
    },
    'config_derived': {
        'type': 'object',
        'doc': 'Computed config values, each a template substituted from other config fields, e.g. {"ws": "/workspace/{workspace_id}"}. If any {field} the template references is empty or missing, the derived value is "", so an optional prefixed address segment simply disappears. Computed once when the device connects and visible to every command address, on_connect entry, response, and poll query (just like a real config field). Lets one friendly field (e.g. a workspace id) drive both a bare and a prefixed address form without conditional logic in every command.',
        'extra': {
            'type': 'string',
        },
    },
    'config_schema': {
        'type': 'object',
        'doc': 'Per-device connection settings shown in the Add Device dialog. Keyed by config field name.',
        'extra': {
            'ref': 'configSchemaEntry',
        },
    },
    'device_settings': {
        'type': 'object',
        'doc': 'Configurable values that live on the device hardware (polled + writable). Keyed by setting name.',
        'extra': {
            'ref': 'deviceSettingEntry',
        },
    },
    'state_variables': {
        'type': 'object',
        'doc': 'Read-only state properties this driver exposes. Keyed by state variable name.',
        'extra': {
            'ref': 'stateVariableEntry',
        },
    },
    'child_entity_types': {
        'type': 'object',
        'doc': 'Sub-units this device manages (encoders, decoders, zones, presets). Keyed by child type name.',
        'extra': {
            'ref': 'childEntityType',
        },
        'prop_names': {
            'pattern': CHILD_TYPE_NAME_PATTERN,
            'doc': 'Child type names become state-key segments (device.<id>.<child_type>...) and feed fnmatch dispatch, so they must not contain dots or glob metacharacters (. * ? [).',
        },
    },
    'commands': {
        'type': 'object',
        'doc': 'Commands this driver can send. Keyed by command name.',
        'extra': {
            'ref': 'commandEntry',
        },
    },
    'quick_actions': {
        'type': 'array',
        'doc': 'Command ids promoted to one-click Quick Action buttons at the top of the device view. Sugar for actions of kind "command". Each id must name a declared command.',
        'items': {
            'type': 'string',
            'min_len': 1,
        },
    },
    'actions': {
        'type': 'array',
        'doc': 'Driver-declared actions promoted to buttons in the device view. kind:"command" promotes a declared command (runs online); kind:"setup" is an offline-capable provisioning wizard handled by the driver\'s run_setup_action().',
        'items': {
            'ref': 'actionEntry',
        },
    },
    'responses': {
        'type': 'array',
        'doc': 'Patterns for parsing device replies. Regex/OSC rules are checked in order and the first match wins; a json: true rule parses the whole JSON body and applies all of its field mappings, so a multi-field JSON reply fully populates.',
        'items': {
            'ref': 'responseEntry',
        },
    },
    'on_connect': {
        'type': 'array',
        'doc': "Commands sent immediately after connect, before polling. Strings for TCP/serial/UDP, and on HTTP request lines (METHOD /path body, a bare path a GET); {address, args} mappings for OSC (args carry typed OSC values for a value-setting bring-up message); {each_child, send} templates expand to one query per registered child. Any mapping entry may add when: <config_field> to run only while that field is on, or when_state: to run only while the device's state allows (a reconnect to a unit in standby leaves it there), and a {send} entry may add query_for: <state_var> to name the state variable its reply reports.",
        'items': {
            'one_of': (
                {
                    'type': 'string',
                },
                {
                    'ref': 'eachChildQuery',
                },
                {
                    'ref': 'queryEntry',
                },
                {
                    'type': 'object',
                    'fields': {
                        **send_fields('start_up_message'),
                        'when': {
                            'type': 'string',
                            'doc': 'Config field gating this entry: it runs only while that field is truthy. Must name a field declared in config_schema / default_config.',
                            'since': '0.23.0',
                        },
                        'when_state': {
                            'ref': 'whenStateGate',
                        },
                    },
                    'required': ('address',),
                    'extra': False,
                },
            ),
        },
    },
    'polling': {
        'type': 'object',
        'doc': 'Periodic status query configuration. NOTE: a polling.interval key is inert and rejected by the catalog validator; set the cadence via default_config.poll_interval instead.',
        'extra': False,
        'fields': {
            'queries': {
                'type': 'array',
                'doc': 'Query strings (or command names) sent each poll cycle, on HTTP a request line (METHOD /path body, a bare path a GET); {each_child, send} templates expand to one query per registered child; when: <config_field> gates an entry on a config field; query_for: <state_var> on a mapping entry names the state variable the reply reports (drives the auto-generated simulator). Cadence comes from default_config.poll_interval.',
                'items': {
                    'one_of': (
                        {
                            'type': 'string',
                        },
                        {
                            'ref': 'eachChildQuery',
                        },
                        {
                            'ref': 'queryEntry',
                        },
                    ),
                },
            },
            'when_state': {
                'ref': 'whenStateGate',
                'doc': "Hold the whole poll while the device's state is outside this gate (a matrix that any command wakes, left in standby). A cycle that sends nothing is not counted as a missed poll.",
            },
        },
        'not_': {"required": ["interval"]},
    },
    'auth': {
        'ref': 'authBlock',
    },
    'liveness': {
        'ref': 'livenessBlock',
    },
    'push': {
        'ref': 'pushBlock',
    },
    'frame_parser': {
        'doc': "Framing for the control transport's inbound byte stream. Top level accepts length_prefix / fixed_length only; struct_frame is push-only (push.frame_parser, for tcp_listener dial-back frames).",
        'all_of': (
            {
                'ref': 'frameParser',
            },
            {
                'fields': {
                    'type': {
                        'enum': FRAME_PARSER_TYPES,
                    },
                },
            },
        ),
    },
    'send_frame': {
        'ref': 'sendFrame',
    },
    'simulator': {
        'ref': 'simulatorSection',
    },
    'discovery': {
        'ref': 'discoveryBlock',
    },
    'routing': {
        'ref': 'routingBlock',
    },
}

_VALUES_ONCE = 'List each value once: two entries are one value when they are the same JSON value (1 and 1.0 are one number, true is never 1, text is compared exactly).'

DEFS = {
    'enumValue': {
        'doc': 'One enum option: a bare wire value, or a {value, label} pair where the label is shown in pickers (and read in macros) while the value goes on the wire. A plain scalar means value == label.',
        'one_of': (
            {
                'type': ['string', 'number', 'boolean'],
            },
            {
                'type': 'object',
                'fields': {
                    'value': {
                        'type': ['string', 'number', 'boolean'],
                        'doc': 'The value sent on the wire.',
                    },
                    'label': {
                        'type': 'string',
                        'doc': 'Human-readable label shown in the picker. Defaults to the value.',
                    },
                },
                'required': ('value',),
                'extra': False,
            },
        ),
    },
    'helpBlock': {
        'type': 'object',
        'doc': 'Help text shown in the Add Device dialog and available to the AI assistant. overview + setup are required; connection is optional.',
        'fields': {
            'overview': {
                'type': 'string',
                'min_len': 1,
            },
            'setup': {
                'type': 'string',
                'min_len': 1,
            },
            'connection': {
                'type': 'string',
                'min_len': 1,
                'doc': "Optional short troubleshooting hint shown on the device's offline banner when it can't connect (e.g. a remote-access setting that must be enabled on the device first).",
            },
        },
        'required': ('overview', 'setup'),
        'extra': False,
    },
    'compatibleModelsEntry': {
        'type': 'object',
        'fields': {
            'manufacturer': {
                'type': 'string',
            },
            'models': {
                'type': 'array',
                'min_items': 1,
                'items': {
                    'type': 'string',
                    'min_len': 1,
                },
            },
            'confidence': {
                'type': 'string',
                'enum': CONFIDENCE_LEVELS,
            },
            'notes': {
                'type': ['string', 'null'],
            },
        },
        'required': ('manufacturer', 'models', 'confidence'),
        'extra': False,
    },
    'stateVariableEntry': {
        'type': 'object',
        'fields': {
            'type': {
                'type': 'string',
                'enum': VALUE_TYPES,
            },
            'label': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Human-readable label. Required for top-level state variables.',
            },
            'help': {
                'type': 'string',
            },
            'values': {
                'type': 'array',
                'doc': f'Allowed values for enum type, at least one. Each is a bare value or a {{value, label}} pair. {_VALUES_ONCE}',
                'min_items': 1,
                'items': {
                    'ref': 'enumValue',
                },
            },
            'min': {
                'type': 'number',
            },
            'max': {
                'type': 'number',
            },
            'step': {
                'type': 'number',
                'doc': "Value resolution for numeric types (e.g. 0.5 for a half-dB fader). Fills a matched control's Step in the UI Builder.",
            },
            'unit': {
                'type': 'string',
                'doc': 'Unit for numeric values (e.g. dB, Hz, %). Fills a matched control\'s Unit in the UI Builder; without it the UI falls back to parsing a trailing "(dB)" from the label.',
            },
            'control': {
                'type': 'boolean',
                'doc': "Marks a variable an integrator would bind a panel control to (a fader level, a mute). The UI Builder's value picker lists flagged variables first. Ordering only: unflagged variables stay pickable.",
            },
            'default': ANY,
            'cloud_priority': {
                'type': 'string',
                'enum': CLOUD_PRIORITIES,
            },
            'color_form': VARIABLE_COLOR_FORM,
            'secret': VARIABLE_NOT_SECRET,
            'scale': VALUE_SCALE,
            'offset': VALUE_OFFSET,
            'unknown': VALUE_UNKNOWN,
        },
        'required': ('label',),
        'extra': False,
    },
    'childStateVariableEntry': {
        'type': 'object',
        'doc': 'Child state variable. Same shape as device state variables, but label is not required (the platform injects online, label, offline_reason and offline_detail automatically). Declaring one of those four is allowed and keeps your definition; the rest are still added.',
        'fields': {
            'type': {
                'type': 'string',
                'enum': VALUE_TYPES,
            },
            'label': {
                'type': 'string',
            },
            'help': {
                'type': 'string',
            },
            'values': {
                'type': 'array',
                'doc': f'Allowed values for enum type, at least one. Each is a bare value or a {{value, label}} pair. {_VALUES_ONCE}',
                'min_items': 1,
                'items': {
                    'ref': 'enumValue',
                },
            },
            'min': {
                'type': 'number',
            },
            'max': {
                'type': 'number',
            },
            'step': {
                'type': 'number',
                'doc': "Value resolution for numeric types (e.g. 0.5 for a half-dB fader). Fills a matched control's Step in the UI Builder.",
            },
            'unit': {
                'type': 'string',
                'doc': "Unit for numeric values (e.g. dB, Hz, %). Fills a matched control's Unit in the UI Builder's range-match prompt.",
            },
            'control': {
                'type': 'boolean',
                'doc': "Marks a settable control (not a read-only mirror or metadata). The UI Builder's value picker lists flagged fields first; an options_from: child_schema cascade offers only them (every field when a child marks none either way).",
            },
            'default': ANY,
            'cloud_priority': {
                'type': 'string',
                'enum': CLOUD_PRIORITIES,
            },
            'color_form': VARIABLE_COLOR_FORM,
            'secret': VARIABLE_NOT_SECRET,
            'scale': VALUE_SCALE,
            'offset': VALUE_OFFSET,
            'unknown': VALUE_UNKNOWN,
        },
        'extra': False,
    },
    'childEntityType': {
        'type': 'object',
        'fields': {
            'label': {
                'type': 'string',
            },
            'label_plural': {
                'type': 'string',
            },
            'id_format': {
                'type': 'object',
                'fields': {
                    'type': {
                        'type': 'string',
                        'enum': CHILD_ID_TYPES,
                        'doc': 'Local child id type. min/max/pad_width apply to integer ids; string ids pair with an instances ids_from roster (letter-addressed matrix outputs) or a literal ids list (main buses st/m; platform 0.23.0+).',
                    },
                    'min': {
                        'type': 'integer',
                    },
                    'max': {
                        'type': 'integer',
                    },
                    'pad_width': {
                        'type': 'integer',
                        'min': 0,
                    },
                    'max_length': {
                        'type': 'integer',
                        'min': 1,
                        'doc': 'String ids only: maximum id length the runtime accepts at register_child time. Default 128.',
                    },
                },
                'extra': True,
            },
            'state_variables': {
                'type': 'object',
                'extra': {
                    'ref': 'childStateVariableEntry',
                },
            },
            'summary_fields': {
                'type': 'array',
                'items': {
                    'type': 'string',
                },
            },
            'label_field': {
                'type': 'string',
            },
            'dynamic': {
                'type': 'boolean',
                'doc': 'Mark a type whose children each carry their own control set, discovered at connect time rather than declared here (a DSP\'s user-built components, a hub\'s attached devices). Only a driver that registers children in code can populate one: register_child(..., schema=...) refuses a per-child schema unless the type declares this, and the {source: child_schema} param picker reads those schemas. A declarative roster has nothing to attach a schema to, so leave it off for YAML drivers.',
            },
            'instances': {
                'ref': 'childInstances',
                'since': '0.22.0',
            },
        },
        'extra': False,
    },
    'childInstances': {
        'type': 'object',
        'doc': 'Declarative roster. Makes the child type real at runtime for YAML drivers. Exactly one of count (fixed IDs 1..N), count_from (an integer config field), ids_from (a comma-separated config field; sparse IDs), or ids (a literal fixed list; requires platform 0.23.0). Beside count_from only, an optional count_from_state names a device-reported state var (e.g. num_outputs) the roster follows once connected, with the count_from field as the offline fallback. Children register on connect, reconcile as a want-set (also whenever count_from_state changes), and back the per-device Refresh from Device button.',
        'fields': {
            'count': {
                'type': 'integer',
                'min': 1,
                'doc': 'Fixed roster: registers integer IDs 1..count.',
            },
            'count_from': {
                'type': 'string',
                'doc': 'Name of an integer config field (config_schema / default_config) holding the count, so one driver can cover different frame sizes.',
            },
            'count_from_state': {
                'type': 'string',
                'doc': 'Name of a device-reported integer state variable (e.g. num_outputs) the roster follows once the device reports it, auto-sizing the roster to the hardware. Optional companion to count_from only, which stays the offline fallback used before the device answers (a non-positive/absent value falls back to count_from); count, ids and ids_from fix the roster, so beside them it is refused.',
                'since': '0.23.0',
            },
            'ids_from': {
                'type': 'string',
                'doc': 'Name of a comma-separated config field listing the IDs (e.g. "1,2,4"), for sparse or installer-chosen rosters.',
            },
            'ids': {
                'type': 'array',
                'min_items': 1,
                'doc': 'Literal fixed roster (e.g. [st, m]), for protocol-fixed string or sparse-integer IDs that no config field should have to carry.',
                'since': '0.23.0',
                'items': {
                    'one_of': (
                        {
                            'type': 'string',
                        },
                        {
                            'type': 'integer',
                        },
                    ),
                },
            },
            'label': {
                'type': 'string',
                'doc': 'Initial label template; {id} substitutes the local ID. A user-set project label always wins.',
            },
            'presence': {
                'type': 'string',
                'enum': CHILD_PRESENCE_MODES,
                'doc': "Who owns each child's `online`. assumed (default) = every id is real hardware, so the platform holds them online while the device is reachable. reported = the ids are SLOTS that may be empty (AT-LINK extension positions, card-cage slots); the platform registers them offline with reason not_fitted and only the driver's own responses put one in service. Pick reported when the roster's steady state on a bare unit is blank.",
                'since': '0.33.0',
            },
        },
        'extra': False,
        # Exactly one roster source, derived from the INSTANCE_SOURCES table.
        'one_of': tuple({'required': (s,)} for s in INSTANCE_SOURCES),
    },
    'childSetEntry': {
        'type': 'object',
        'doc': "Routes a matched response into one child's state. Regex rules: id is a capture ref ($1), a literal, or {group, map}; state values are capture refs or literals. OSC rules (platform 0.23.0+): id is {segment: N} (0-based index into the /-split address) or a literal; state values are {arg: N} positional-argument specs or literals. json: true rules (platform 0.34.0+): id must be a literal (a JSON body carries no capture to route on, so one entry per child), and state values are JSON paths into the body, the same strings a json set: takes, plain or as {key, type, map}. Values coerce by the child property's declared type.",
        'fields': {
            'type': {
                'type': 'string',
                'doc': 'A declared child_entity_types name.',
            },
            'id': {
                'doc': 'A capture ref ($1, regex rules), {segment: N} (OSC rules), a literal child id (the only form a json: true rule takes), or the map long form to translate a wire id (0-based channels, ST codes) to the local child id.',
                'one_of': (
                    {
                        'type': 'string',
                    },
                    {
                        'type': 'integer',
                    },
                    {
                        'type': 'object',
                        'fields': {
                            'group': {
                                'doc': 'Which capture group holds the wire id.',
                                'one_of': (
                                    {
                                        'type': 'integer',
                                        'min': 1,
                                    },
                                    {
                                        'type': 'string',
                                        'pattern': CAPTURE_GROUP_PATTERN,
                                    },
                                ),
                            },
                            'map': {
                                'type': 'object',
                                'min_props': 1,
                                'doc': "Wire id -> local child id translation. A captured id the map doesn't cover skips the entry.",
                                'extra': {
                                    'one_of': (
                                        {
                                            'type': 'string',
                                        },
                                        {
                                            'type': 'integer',
                                        },
                                    ),
                                },
                            },
                        },
                        'required': ('group',),
                        'extra': False,
                    },
                    {
                        'type': 'object',
                        'fields': {
                            'segment': {
                                'type': 'integer',
                                'min': 0,
                                'doc': 'OSC rules only: which address segment holds the wire id (0-based over the /-split address; in /ch/07/mix/fader, segment 1 is "07").',
                            },
                            'map': {
                                'type': 'object',
                                'min_props': 1,
                                'doc': "Wire id -> local child id translation. A segment value the map doesn't cover skips the entry.",
                                'extra': {
                                    'one_of': (
                                        {
                                            'type': 'string',
                                        },
                                        {
                                            'type': 'integer',
                                        },
                                    ),
                                },
                            },
                        },
                        'required': ('segment',),
                        'extra': False,
                    },
                ),
            },
            'state': {
                'type': 'object',
                'min_props': 1,
                'doc': 'Child property -> capture ref or literal (regex rules); {arg: N[, map, type]}, {value: ...}, or literal (OSC rules); a JSON path, or {key[, type, map]}, (json: true rules).',
            },
        },
        'required': ('type', 'id', 'state'),
        'extra': False,
    },
    'childListEntry': {
        'type': 'object',
        'doc': "Spreads a list in one matched reply across many children of one type: a matrix that answers every tie or every mute in one line. The rule's capture `group` holds the list; `element` is the regex for one item of it. With `separator` the list is split on it, each item trimmed and matched whole, and an item that does not match still takes its place in the order; without one, `element` is found again and again along the list (items written side by side). Each item names its child either by its place in the list (counting from `start`) or by a capture of its own (`id`). `state` reads the item's own captures. A one-item list is a list too, so this rule also reads the device's answer about a single child in the same shape. An id the roster does not hold is skipped.",
        'fields': {
            'type': {
                'type': 'string',
                'doc': 'A declared child_entity_types name.',
            },
            'group': {
                'doc': "Which capture of the rule's match holds the list. Default 1.",
                'one_of': (
                    {
                        'type': 'integer',
                        'min': 1,
                    },
                    {
                        'type': 'string',
                        'pattern': CAPTURE_GROUP_PATTERN,
                    },
                ),
            },
            'element': {
                'type': 'string',
                'min_len': 1,
                'doc': "Regex for one item of the list. Its captures are what id and state refer to ($1 is the item's first capture, not the rule's).",
            },
            'separator': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Text between items (a comma, a space). Leave it out when the items are written side by side.',
            },
            'id': {
                'doc': "The item's capture holding the child id ($1, $2, ...), or {group, map} to translate a wire id to the local child id. Leave it out to name children by their place in the list.",
                'one_of': (
                    {
                        'type': 'string',
                        'pattern': CAPTURE_GROUP_PATTERN,
                    },
                    {
                        'type': 'object',
                        'fields': {
                            'group': {
                                'doc': "Which of the item's captures holds the wire id.",
                                'one_of': (
                                    {
                                        'type': 'integer',
                                        'min': 1,
                                    },
                                    {
                                        'type': 'string',
                                        'pattern': CAPTURE_GROUP_PATTERN,
                                    },
                                ),
                            },
                            'map': {
                                'type': 'object',
                                'min_props': 1,
                                'doc': "Wire id -> local child id translation. An id the map doesn't cover is skipped.",
                                'extra': {
                                    'one_of': (
                                        {
                                            'type': 'string',
                                        },
                                        {
                                            'type': 'integer',
                                        },
                                    ),
                                },
                            },
                        },
                        'required': ('group',),
                        'extra': False,
                    },
                ),
            },
            'start': {
                'doc': "By place in the list: the first item's child id, as a number or as a capture of the rule's match ($2) when the reply says where it starts. Default 1. Not used with id.",
                'one_of': (
                    {
                        'type': 'integer',
                    },
                    {
                        'type': 'string',
                        'pattern': CAPTURE_GROUP_PATTERN,
                    },
                ),
            },
            'state': {
                'type': 'object',
                'min_props': 1,
                'doc': "Child property -> the item's capture ($1), a literal, or {group, map, type} to translate the captured text.",
            },
        },
        'required': ('type', 'element', 'state'),
        'extra': False,
    },
    'whenStateGate': {
        'type': 'object',
        'min_props': 1,
        'doc': "Run only while the device's own state allows: state variable -> the value it must hold, or a list of values it may hold. Every variable named must hold. A variable the device has not reported yet does not hold the entry back, so a first connect still reads it. Device-level state variables only; each value must suit the variable's type (and enum). A response rule must set the variable back, since a command's sets: is never applied at runtime. Nothing is sent while the gate is shut, so nothing notices a device that goes away meanwhile.",
        'since': '0.37.0',
        'extra': {
            'one_of': (
                {
                    'type': 'string',
                },
                {
                    'type': 'number',
                },
                {
                    'type': 'boolean',
                },
                {
                    'type': 'array',
                    'min_items': 1,
                    'items': {
                        'one_of': (
                            {
                                'type': 'string',
                            },
                            {
                                'type': 'number',
                            },
                            {
                                'type': 'boolean',
                            },
                        ),
                    },
                },
            ),
        },
    },
    'eachChildQuery': {
        'type': 'object',
        'doc': 'Per-child query template: expands to one query per registered child of the named type, substituting {child_id} with the unpadded local ID.',
        'since': '0.22.0',
        'fields': {
            'each_child': {
                'type': 'string',
                'doc': 'A declared child_entity_types name (must have an instances: roster).',
            },
            'send': {
                'type': 'string',
                'pattern': CHILD_ID_SLOT_PATTERN,
                'doc': 'Query template; must contain {child_id} (a format spec like {child_id:02d} zero-pads; requires platform 0.23.0).',
            },
            'when': {
                'type': 'string',
                'doc': 'Config field gating this entry: it runs only while that field is truthy. Must name a field declared in config_schema / default_config.',
                'since': '0.23.0',
            },
            'when_state': {
                'ref': 'whenStateGate',
            },
            'query_for': {
                'type': 'string',
                'doc': "State variable each reply reports, from the child type's state_variables, or a property every child has (online, label, offline_reason, offline_detail; one the type does not declare needs min_platform_version 0.43.0). Lets the auto-generated simulator answer the query from that child's own state instead of leaving it unmodeled.",
                'since': '0.24.0',
            },
            'page_size': {
                'type': 'integer',
                'min': 2,
                'doc': "Send one query per this many children instead of one per child, for a device whose list read answers a page of children starting at the one asked for (16 outputs a read). {child_id} is the first child of each page: with a roster of 1-32 and page_size 16 the query goes out for 1 and 17. Pair it with a child_list response rule.",
                'since': '0.37.0',
            },
        },
        'required': ('each_child', 'send'),
        'extra': False,
    },
    'queryEntry': {
        'type': 'object',
        'doc': "A plain query in mapping form so it can carry extra semantics a bare string cannot: when: gates it on a config field (arm a chatty subscription behind an integrator checkbox), when_state: gates it on the device's own state (leave a unit in standby), and query_for: names the state variable the reply reports so the auto-generated simulator answers it without name-guessing. At least one of the three must be present: a mapping with only send: is just a string query written the long way.",
        'fields': {
            'send': {
                'type': 'string',
                'doc': 'Query sent as authored: a raw protocol string on tcp/serial, a command name or path on http/udp.',
            },
            'when': {
                'type': 'string',
                'doc': 'Config field gating this entry. Must name a field declared in config_schema / default_config.',
                'since': '0.23.0',
            },
            'when_state': {
                'ref': 'whenStateGate',
            },
            'query_for': {
                'type': 'string',
                'doc': 'State variable the device reports in answer to this query. Must name a declared state variable, or <child_type>.<variable> for a list read that a child_list rule spreads across every child (the simulator then answers with every child in the list).',
                'since': '0.24.0',
            },
        },
        'required': ('send',),
        'any_of': tuple({'required': (reason,)} for reason in QUERY_ENTRY_REASONS),
        'extra': False,
    },
    'paramEntry': {
        'type': 'object',
        'fields': {
            'type': {
                'type': 'string',
                'enum': PARAM_TYPES,
                'python_enum': PARAM_TYPES + PYTHON_ONLY_PARAM_TYPES,
                'since_values': {'file': '0.37.2'},
                'doc': 'The kind of value the parameter takes. Python drivers may also declare "file": a file the person picks on the device page, which the driver receives as a CommandFile. A command with a file parameter runs only from Send Command on the device page and from a Device Audit.',
            },
            'required': {
                'type': 'boolean',
                'doc': "The command cannot run without this parameter. Enforced by the runtime at command time for every caller and both driver formats: omitting it (or passing null) is refused before the command reaches the driver, in the names the Programmer shows: \"Set Level: Level Value is required.\" A blank string still counts as supplied. Leave it off for a parameter the driver can do without; a value the driver should assume when the user gives none is a default, not a requirement. Enforced from platform 0.24.0. Before that it only drew the asterisk beside the input, and omitting one surfaced as a generic \"Failed to send command\".",
            },
            'label': {
                'type': 'string',
            },
            'help': {
                'type': 'string',
            },
            'values': {
                'type': 'array',
                'doc': 'Allowed values for an enum param. Each entry is a bare wire value or a {value, label} pair (label shown in the picker, value sent on the wire). The runtime accepts either the label or the value from any caller and normalizes to the value. ' + _VALUES_ONCE,
                'items': {
                    'ref': 'enumValue',
                },
            },
            'child_type': {
                'type': 'string',
                'doc': 'For child_id type: the child_entity_types name this parameter targets.',
            },
            'options_state': {
                'type': 'string',
                'doc': 'Make this param a picker sourced from a device-relative state key. The IDE reads device.<id>.<options_state> (a JSON-encoded list of strings or {value,label} objects) and offers it as a dropdown. The driver publishes the enumerable set as a state variable.',
            },
            'options_from': {
                'type': 'object',
                'doc': "Cascade: source this param's options from a sibling param's chosen value.",
                'fields': {
                    'param': {
                        'type': 'string',
                        'doc': 'The sibling param whose value selects the option set.',
                    },
                    'source': {
                        'type': 'string',
                        'enum': PARAM_OPTIONS_FROM_SOURCES,
                        'doc': 'child_schema: offer the controls of the child picked in the sibling child_id param.',
                    },
                    'types': {
                        'type': 'array',
                        'min_items': 1,
                        'doc': 'Offer only the controls of these types, e.g. [boolean] for a toggle. Omit to offer every control.',
                        'items': {
                            'type': 'string',
                            'enum': VALUE_TYPES,
                        },
                    },
                    'units': {
                        'type': 'array',
                        'min_items': 1,
                        'doc': 'Offer only the controls with one of these units (case ignored), e.g. [dB] for a level step. Omit to offer every control.',
                        'items': {
                            'type': 'string',
                            'min_len': 1,
                        },
                    },
                },
                'required': ('param', 'source'),
                'extra': False,
            },
            'type_from': {
                'type': 'object',
                'doc': "Make this param's input type follow the control chosen in a sibling cascade. The named param is itself an options_from child_schema cascade; this param then renders as that control's type (number+range, Yes/No, etc.).",
                'fields': {
                    'param': {
                        'type': 'string',
                        'doc': "The sibling options_from(child_schema) param whose chosen control supplies this param's type/min/max.",
                    },
                },
                'required': ('param',),
                'extra': False,
            },
            'min': {
                'type': 'number',
                'doc': 'Minimum for an integer/number param. Enforced by the runtime at command time; the IDE also flags violations while authoring.',
            },
            'max': {
                'type': 'number',
                'doc': 'Maximum for an integer/number param. Enforced by the runtime at command time; the IDE also flags violations while authoring.',
            },
            'decimals': {
                'type': 'integer',
                'min': 0,
                'doc': 'For a number param: round the value to this many decimal places on the wire (0 = whole number). An integer param always coerces to a whole number, so decimals is not needed there. For fixed-width or hex output, use a format spec on the placeholder instead (e.g. {level:03d}, {addr:02X}).',
            },
            'unit': {
                'type': 'string',
                'doc': 'Unit shown beside the input when the command is run (e.g. %, ms, dB). Display only: it is never sent on the wire, so the value the device receives is unchanged. Use it where the number alone is ambiguous; the same key on a state variable or device setting means the same thing.',
            },
            'pattern': {
                'type': 'string',
                'format': 'regex',
                'doc': "Regex a free-text value must fully match: a shape check for values that can't be enumerated (IP, hostname, fixed-length ID). The runtime validates it at command time; the IDE shows an inline error while authoring. Must compile and avoid catastrophic backtracking.",
            },
            'trim': {
                'type': 'boolean',
                'doc': 'For string params. Default true: leading/trailing whitespace is trimmed before the value goes on the wire. Set false to pass the value through verbatim, for raw payloads where edge whitespace is meaningful (typed text, verbatim titles, relay bodies whose trailing terminator is part of the protocol).',
                'since': '0.22.0',
            },
            'secret': {
                'type': 'boolean',
                'doc': "For a string param that carries a password, PIN or key: the input is masked when the command is run, the value is masked in the log and in a refusal, and a value saved in a macro step or a control's action is kept on this system rather than in the project (the step holds a placeholder, and the driver receives the real value when the step runs). It never changes the value the device receives. Only a string param takes it, since a PIN or code is text: on any other type it is refused. A param named password is a secret without it. The same key on a config_schema field marks a secret setting.",
            },
            'default': ANY,
            'color_form': PARAM_COLOR_FORM,
            'scale': VALUE_SCALE,
            'offset': VALUE_OFFSET,
            'map': {
                'type': 'object',
                'min_props': 1,
                'doc': "YAML drivers only (a Python driver maps a value in its own code). Wire-value translation applied after validation, before substitution: the validated value is replaced by the wire value of the key it names (the key it spells exactly, else one that differs only in case, else one it equals as a true/false or a number). Values the map does not name pass through unchanged. A boolean param matches the keys \"true\" and \"false\" in any case. Most useful on child_id params whose local ids differ from the protocol's channel numbers, and on a boolean the device spells as a word (ON / OFF) or a digit.",
                'extra': {
                    # any_of, not one_of: an integer wire value is also a
                    # number, and one_of refused every integer map value.
                    'any_of': (
                        {
                            'type': 'string',
                        },
                        {
                            'type': 'integer',
                        },
                        {
                            'type': 'number',
                        },
                    ),
                },
            },
            'description': {
                'type': 'string',
                'doc': 'Accepted alias for help. Read either, write help.',
            },
            'accept': {
                'type': 'array',
                'min_items': 1,
                'doc': 'For a file param: the file-name endings it takes, e.g. [".bin"] or [".pem", ".crt"]. Case is ignored. The file picker offers only these, and a file with any other ending is refused before it is uploaded. Omit to take any file.',
                'since': '0.37.2',
                'items': {
                    'type': 'string',
                    'pattern': FILE_EXTENSION_PATTERN,
                },
            },
            'max_bytes': {
                'type': 'integer',
                'min': 1,
                'max': FILE_PARAM_MAX_BYTES,
                'doc': 'For a file param: the largest file it takes, in bytes. A larger one is refused before it is uploaded. Omit for the platform limit (1 GiB).',
                'since': '0.37.2',
            },
        },
        'extra': False,
    },
    'oscArg': {
        'type': 'object',
        'fields': {
            'type': {
                'type': 'string',
                'enum': OSC_ARG_TYPES,
                'doc': 'OSC type tag: f=float32, i=int32, s=string, h=int64, d=float64, T=true, F=false, N=nil.',
            },
            'value': ANY,
        },
        'extra': False,
    },
    'irSendEntry': {
        'type': 'object',
        'doc': "Send this command as an IR code through the IR bridge port the device is bound to, never over a connection of the device's own. A driver that ships a code-set for its devices to edit declares it in default_config.ir_codes instead.",
        'fields': _ir_code_fields(),
        'required': ('pronto',),
        'extra': False,
    },
    'irCodeEntry': {
        'type': 'object',
        'doc': "One code of an IR code-set (default_config.ir_codes, or a device's own): a device command of the same name that sends the code through the bound bridge.",
        'fields': {
            'label': {
                'type': 'string',
                'doc': "The command's name as people see it. Defaults to the code's name.",
            },
            **_ir_code_fields(),
        },
        'required': ('pronto',),
        'extra': False,
    },
    'udpSendEntry': {
        'type': 'object',
        'doc': "Send this command as one UDP datagram beside the driver's main transport, from a socket opened for the send and closed after it. Needs no connection, so with available_offline it runs while the device is unreachable: the wake a display in standby needs, or a message to a signage presentation's UDP receiver. Declare payload or magic_packet, never both. The datagram is not framed by command_prefix / command_suffix or send_frame; the side channel speaks its own protocol.",
        'fields': {
            'host': {
                'type': 'string',
                'doc': "Where the datagram goes. Default: the device's own host. {config} placeholders are substituted.",
            },
            'port': {
                'type': ['integer', 'string'],
                'doc': 'UDP port to send to: a number, or a {config} placeholder naming a config field that holds one. Required with payload; a magic_packet defaults to 9.',
            },
            'payload': {
                'type': 'string',
                'doc': 'The datagram bytes. {param} and {config} placeholders and the \\xHH, \\r, \\n escapes work as in send.',
            },
            'magic_packet': {
                'type': 'string',
                'doc': "Send a Wake-on-LAN magic packet instead of a payload. Names the config field holding the device's MAC address, so it can be typed in for a device that has never connected; a state variable of the same name is read first once the device reports one. The packet goes to the broadcast address and directly to host.",
            },
            'broadcast': {
                'type': 'boolean',
                'doc': 'Send the payload to the broadcast address (255.255.255.255) instead of host. Default false. A magic packet always broadcasts as well as sending to host.',
            },
        },
        'extra': False,
    },
    'commandEntry': {
        'type': 'object',
        'doc': 'A command must declare one of: send (TCP/serial/UDP), path/method (HTTP), address (OSC), udp (a datagram beside the main transport), or ir (an IR code through the bound bridge).',
        'fields': {
            'label': {
                'type': 'string',
            },
            'help': {
                'type': 'string',
            },
            **send_fields('command', {
                'send': {'doc': 'Raw bytes to send (TCP/serial/UDP). {param} and {config} placeholders substituted at runtime.'},
                'method': {'doc': 'HTTP method (GET/POST/PUT/DELETE). Default GET.'},
                'path': {'doc': 'HTTP URL path.'},
                'body': {'doc': 'HTTP request body. Parsed as JSON when valid, otherwise sent raw.'},
                'query_params': {'doc': 'HTTP query parameters with {param} substitution.'},
                'headers': {'doc': 'Per-request HTTP headers with {param} substitution.'},
                'address': {'doc': 'OSC address pattern.'},
                'args': {'doc': 'OSC typed arguments.'},
            }),
            'raw': {
                'type': 'boolean',
                'doc': "Send this command's send string exactly as written, skipping the driver's command_prefix / command_suffix framing. Use it for the odd command that doesn't share the common frame.",
                'since': '0.23.0',
            },
            'params': {
                'type': 'object',
                'doc': 'Parameter definitions, keyed by {placeholder} name.',
                'extra': {
                    'ref': 'paramEntry',
                },
            },
            'sets': {
                'type': 'object',
                'doc': 'Declared state effect: the state variables this command sets on the device, e.g. {power: true} or {master_volume: "{level}"}. A "{param}" value takes that command parameter\'s value; anything else is a literal. The auto-generated simulator applies these instead of guessing from the command name; keys must name declared state variables. On a command with exactly one child_id parameter, a key may instead name a state variable of that parameter\'s child type, and the effect then applies to the addressed child.',
                'since': '0.24.0',
                'extra': {
                    'type': ['string', 'integer', 'number', 'boolean'],
                },
            },
            'query_for': {
                'type': 'string',
                'doc': 'Declares this command as a status query: the device answers it by reporting the named state variable. The auto-generated simulator replies with that variable\'s current value instead of inferring one from the command name. Must name a declared state variable; on a command with exactly one child_id parameter it may instead name a state variable of that parameter\'s child type.',
                'since': '0.24.0',
            },
            'read_back': {
                'doc': "YAML drivers only. Queries sent once this command has gone out, each as its own message, so its new value is read straight away instead of at the next poll: for a device whose answer to a set carries no value (an acknowledgement such as \"OK\"), that never reports a client's own change back to it, or whose document asks for each reply before the next message. A query or a list of them. A command name runs that command with this one's values for its parameters, so each parameter it declares has to be a parameter of this command too. Anything else is sent the way a poll query is: on tcp, serial and udp a raw protocol string (send_frame applies, command_prefix / command_suffix do not), on HTTP a request line (METHOD /path body, a bare path a GET), on OSC an address sent with no arguments; {param} placeholders take this command's parameters as it sent them (after map: and scale) and config fields. true reads back from the command itself: on OSC its own address with no arguments, on HTTP a GET of its own path (without its query_params or body). The queries go out after the command's write (on HTTP, after its response) and are spaced like poll lines; a device that needs each reply before the next message declares inter_command_delay, which spaces them from the command too. None go out while polling.when_state holds the poll. A query already waiting to go out is not queued twice, so a slider dragged through many values is still read back after its last one. Keep the poll that reads these values: it is what reads them on a platform that ignores read_back. Not on a udp: or ir: command.",
                'enhancement_since': '0.39.0',
                'one_of': (
                    {
                        'type': 'boolean',
                        'const': True,
                    },
                    {
                        'type': 'string',
                        'min_len': 1,
                    },
                    {
                        'type': 'array',
                        'min_items': 1,
                        'items': {
                            'type': 'string',
                            'min_len': 1,
                        },
                    },
                ),
            },
            'available_offline': {
                'type': 'boolean',
                'doc': "Let this command run while the device is offline (no live connection). Default false: the platform blocks commands to a disconnected device. Set true only for a command whose handler needs no connection. The canonical case is a Wake-on-LAN power_on that sends a magic packet instead of talking to the device over its (dead) control link. Param validation still runs; the driver's handler must not assume a live transport. When such a command is promoted to a Quick Action button, the button stays available regardless of connection state.",
                'since': '0.24.0',
            },
            'udp': {
                'ref': 'udpSendEntry',
                'since': '0.34.0',
            },
            'ir': {
                'ref': 'irSendEntry',
                'since': '0.42.0',
            },
            'restarts_device_for': {
                'type': 'integer',
                'min': 1,
                'max': 600,
                'doc': "Seconds this command takes the device's control channel away for, because sending it restarts the device. The mirror of available_offline: that one says a command works while the device is away, this one says a command MAKES it go away. While the window is open the platform reports the device as restarting rather than as a fault: no offline_reason is published, so nothing counts it as an error or alerts on it, and the panel says it is coming back instead of telling somebody to check the network. The window ends the moment the device reconnects, when the seconds run out, or immediately if a fault appears that a person has to fix (a rejected login, an untrusted certificate). Set it only from a MEASURED window on real hardware, round up, and leave it unset when the control channel survives the command: a device that stays reachable in standby, or a projector that reports a warming state, needs nothing here.",
                'since': '0.34.0',
            },
            'sleeps_device': {
                'type': 'string',
                'doc': "The command that wakes the device, when sending THIS command puts it to sleep and takes it off the network until then (a display whose standby closes its control port, a computer told to shut down or sleep). After this command runs and the device drops, the platform reports it as asleep rather than as a fault: device.<id>.asleep is true, no offline_reason is published (nothing counts it as an error or alerts on it), the device page and the panel say \"Asleep. <wake command> wakes it.\", and panel controls that send the wake command stay live while the rest grey out. The named command must exist, set available_offline: true (it has to work with the device off the network, a Wake-on-LAN power_on for example) and declare restarts_device_for with the MEASURED seconds the device takes to come back, because after it is sent the device that has not returned in that time reads as the real fault. A device still connected 15 minutes after this command did not go to sleep, and a later drop is a fault. Leave it unset when the control channel stays up in standby.",
                'enhancement_since': '0.39.0',
            },
            'confirm': {
                'type': ['boolean', 'string'],
                'doc': "Ask before sending this command by hand. true for a generic question, or the sentence to ask, written like help (e.g. \"Erases every preset and returns the unit to DHCP.\"). A person sending it from the device page, the Driver Builder's Live Test or a device audit is asked first, and a Quick Action button for it asks too unless the action sets its own confirm. Macros, triggers and panel buttons send it without asking. Declare it on a command that erases or resets the device.",
                'since': '0.36.0',
            },
            'returns_file': {
                'type': 'boolean',
                'doc': 'Python drivers only. The command hands a file back, such as a configuration backup: the handler returns a DeviceFile, and the device page offers it as a download. Like a command with a file param, it runs only from Send Command on the device page and from a Device Audit.',
                'since': '0.37.2',
            },
        },
        'extra': False,
        'any_of': (
            {
                'required': ('send',),
            },
            {
                'required': ('path',),
            },
            {
                'required': ('method',),
            },
            {
                'required': ('address',),
            },
            {
                'required': ('udp',),
            },
            {
                'required': ('ir',),
            },
        ),
    },
    'actionEntry': {
        'type': 'object',
        'doc': 'A promoted action. kind:"command" must resolve to a declared command (the command field, or the id).',
        'fields': {
            'id': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Unique action id within the driver.',
            },
            'kind': {
                'type': 'string',
                'enum': YAML_ACTION_KINDS,
                'python_enum': ACTION_KINDS,
                'since_values': {'link': '0.24.0'},
                'doc': "'command' promotes a declared command (runs online via send_command). 'link' opens a URL (e.g. the device's web interface) in a new tab, client-side. Offline-capable 'setup' provisioning wizards require a Python driver with a run_setup_action() handler.",
            },
            'label': {
                'type': 'string',
                'doc': "Button label. Defaults to the promoted command's label, else the id.",
            },
            'icon': {
                'type': 'string',
                'doc': 'lucide icon name (kebab-case), e.g. power, shield, search, radar.',
            },
            'confirm': {
                'type': ['boolean', 'string'],
                'doc': 'Confirm before running. true for a generic prompt, or a custom message string.',
            },
            'availability': {
                'type': 'string',
                'enum': AVAILABILITIES,
                'doc': 'When the button shows. online (default) hides while offline; offline shows only while offline; always ignores connection state.',
            },
            'command': {
                'type': 'string',
                'doc': 'kind:"command" only: the command id to send. Defaults to the action id.',
            },
            'url': {
                'type': 'string',
                'min_len': 1,
                'doc': 'kind:"link" only: the URL to open. Supports {host}/{port}/{config_key} substitution from the device config. Defaults to https://{host}.',
            },
            'params': {
                'type': 'object',
                'doc': 'Input dialog fields. For kind:"command", defaults to the promoted command\'s params. Setup actions may receive a CommandFile from a file picker from platform 0.41.0.',
                'extra': {
                    'ref': 'actionParamEntry',
                },
            },
            'visible_when': {
                'ref': 'visibleWhen',
                'doc': 'Show the action only while this condition holds.',
            },
        },
        'required': ('id',),
        'extra': False,
    },
    'visibleWhen': {
        'doc': "A state condition: a single {key, operator, value}, or an {any:[...]} (OR) / {all:[...]} (AND) group. key may use $id for the device's own id.",
        'any_of': (
            {
                'ref': 'visibleWhenCondition',
            },
            {
                'type': 'object',
                'fields': {
                    'any': {
                        'type': 'array',
                        'min_items': 1,
                        'items': {
                            'ref': 'visibleWhenCondition',
                        },
                    },
                },
                'required': ('any',),
            },
            {
                'type': 'object',
                'fields': {
                    'all': {
                        'type': 'array',
                        'min_items': 1,
                        'items': {
                            'ref': 'visibleWhenCondition',
                        },
                    },
                },
                'required': ('all',),
            },
        ),
    },
    'visibleWhenCondition': {
        'type': 'object',
        'fields': {
            'key': {
                'type': 'string',
                'min_len': 1,
                'doc': 'State key compared against. May contain $id (replaced with the device id).',
            },
            'operator': {
                'type': 'string',
                'enum': VISIBLE_WHEN_OPERATORS,
                'since_values': dict.fromkeys(_SPELLED_OUT_OPERATORS, '0.43.0'),
                'doc': 'Comparison operator. Default eq.',
            },
            'value': {
                'doc': 'Value to compare against (not needed for truthy/falsy).',
            },
        },
        'required': ('key',),
        'extra': False,
    },
    'mappingEntry': {
        'type': 'object',
        'fields': {
            'group': {
                'type': 'integer',
                'doc': 'Regex capture group index (1-based; 0 is the whole match).',
            },
            'key': {
                'type': 'string',
                'doc': 'json: true rules only: the JSON field to read (dot path allowed), the mappings-list form of a set: value. The Driver Builder writes this form when a rule maps one field to two state variables.',
            },
            'state': {
                'type': 'string',
                'doc': 'State variable to update.',
            },
            'type': {
                'type': 'string',
                'enum': MAPPING_TYPES,
                'doc': 'Coercion applied to the captured value.',
            },
            'map': {
                'type': 'object',
                'doc': "Lookup table translating raw captured values to friendly values. A reply names the key it spells exactly, else one that differs only in case, else one it equals as a true/false or a number (a JSON true names the key \"true\"); a reply that names no key is read as it came. Quote every key, and every value where the variable holds text or an enum choice: YAML reads bare digits as a number and a bare on or off as a true/false.",
            },
            'value': ANY,
            'arg': {
                'type': 'integer',
                'doc': 'OSC argument index (for OSC responses).',
            },
            'json_path': {
                'type': 'string',
                'doc': 'Optional. The matched value is treated as a JSON string: it is parsed and this dot-separated path is walked (object keys and integer list indices, e.g. "data" or "data.name" or "data.0") to the value used before mapping/coercion. A path landing on an array or object yields its length (so a boolean type becomes "is non-empty?" and an integer type becomes the count). Omit for today\'s positional/raw behavior. Common for OSC devices whose replies carry the value inside a JSON string (e.g. QLab\'s /reply ... {"data": ...}).',
            },
            'contains': {
                'type': ['string', 'integer', 'number', 'boolean'],
                'since': '0.34.0',
                'doc': 'json: true rules only. Instead of storing the value at key, store whether it holds this one: membership for an array (a warnings list of flag names becomes one boolean per flag), a key for an object, a substring for a string, equality otherwise. Pair with a boolean state variable. Also accepted inside a set: value spec ({key, contains}) and a json child_set state spec.',
            },
        },
        'extra': False,
    },
    'responseEntry': {
        'type': 'object',
        'doc': 'A response must declare match (regex), address (OSC), or json: true (JSON-body).',
        'fields': {
            'json': {
                'type': 'boolean',
                'doc': 'When true, the whole reply body is parsed as a JSON object and every set/mappings key is read from it. Unlike regex responses, all json rules are applied to a body (not just the first match), so one JSON reply can populate many state variables. In this mode a set value is the JSON field to read (a string key, dot path allowed) or a {key, type, map, contains} object, not a capture ref; contains stores whether the array, object or string at key holds the given value (platform 0.34.0).',
            },
            'match': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Regex matched against incoming text. Capture groups extract values. A {config_field} placeholder (format spec allowed, as {set_id:02d}) puts in the device\'s setting as literal text, never as regex.',
            },
            'address': {
                'type': 'string',
                'pattern': OSC_ADDRESS_PATTERN,
                'doc': 'OSC address pattern (must start with /). Supports fnmatch wildcards.',
            },
            'set': {
                'type': 'object',
                'doc': 'Shorthand mapping state variables to values. For regex responses, values are capture groups ("$1") or static values. For a json: true response, values are JSON field names (dot path allowed) or {key, type, map, contains} specs. Not read on an OSC rule (address), nor on a json: true rule that has mappings: write the values in mappings there.',
            },
            'mappings': {
                'type': 'array',
                'doc': 'Verbose mapping form, supporting type coercion and value maps.',
                'items': {
                    'ref': 'mappingEntry',
                },
            },
            'child_set': {
                'type': 'array',
                'min_items': 1,
                'doc': 'Route a matched response into child-entity state. Works on regex responses (captures), OSC address rules (address segments + positional args; the OSC form needs platform 0.23.0) and json: true rules (a literal id per entry, values read by JSON path; needs platform 0.34.0). May coexist with set/mappings on the same entry.',
                'since': '0.22.0',
                'since_with': (
                    {'keys': ('json',), 'version': '0.34.0'},
                ),
                'items': {
                    'ref': 'childSetEntry',
                },
            },
            'child_list': {
                'ref': 'childListEntry',
                'doc': 'Regex rules only. Spread a list in one reply across many children (every output\'s tie in one line). Takes the place of child_set on the rule (a rule has one or the other); set/mappings may sit beside it.',
                'since': '0.37.0',
            },
            'throttle': {
                'type': 'number',
                'emin': 0,
                'doc': 'Optional. Writes this rule at most once per this many seconds. The first matching frame applies at once; frames inside the window are held, and the newest one is written when the window lapses (unless something else changed that value first), so the last value of a burst always lands. For high-rate push telemetry such as level meters or a talker position; do not throttle ordinary replies or state-change notices. Works on regex, json, and OSC rules, with a window per routed child.',
                'since': '0.23.0',
            },
            'only_when': {
                'ref': 'visibleWhen',
                'doc': "Apply this rule only while this state condition holds. For a device that keeps reporting a table which is only in effect in one of its modes: an HDMI matrix with an extracted-audio matrix reports its audio assignments whether or not the ports are taking from them, so without a gate the platform publishes a routed source that is not what anybody can hear. Evaluated against the state store at the moment the frame arrives, so the mode has to be a state variable this driver reads. Poll it, or the gate is stuck at whatever it was on connect. A rule that does not apply is skipped whole, leaving the value it would have written untouched rather than clearing it. Works on regex, json and OSC rules; the condition shape is the one visible_when uses.",
                'since': '0.32.0',
            },
            'require': {
                'type': ['string', 'array'],
                'min_len': 1,
                'doc': 'json: true rules only. Apply this rule only to bodies carrying the named JSON key (or every key in the list). Scopes a rule when different endpoints on one device reuse a field name with different meanings.',
                'since': '0.23.0',
                'items': {
                    'type': 'string',
                    'min_len': 1,
                },
            },
            'after_json': {
                'type': 'boolean',
                'doc': "Regex rules only, and only on a driver that has json: true rules. Keep this rule eligible after a json rule has read the same body. Normally the first json rule to resolve a key consumes the frame and no regex rule sees it, which is right while the json rules read everything the body carries; set this on the one rule that reads something they do not (an error field arriving alongside the values, say). Eligibility is all it changes: the rule still matches, gates and throttles exactly as it would have, and rules that do not declare it still stop at a json rule. Default false.",
                'since': '0.34.0',
            },
            'then_query': {
                'type': 'array',
                'min_items': 1,
                'doc': "Regex rules only. Queries sent as soon as this rule has applied, for a device that announces a change without saying what changed (\"a tie was made at the front panel\"): the driver reads the values again at once instead of at the next poll. Entries take the forms polling.queries takes: a query string or command name, {send, when, when_state, query_for}, or {each_child, send} for one query per registered child. In an entry that is not each_child, {child_id} is the id of the child this rule's child_set writes, and query_for names one of that child type's variables. The queries are paced like poll lines, and none go out while polling.when_state holds the poll. A match that arrives while this rule's queries are going out, or within 2 seconds of the last one, sends nothing more (counted per child the rule writes), so a reply that matches this rule again is not asked twice; the next poll reads anything that changes inside that time. A frame a throttle holds sends nothing. Keep the poll that reads these values: it is what reads them on a platform that ignores then_query.",
                'enhancement_since': '0.38.0',
                'items': {
                    'one_of': (
                        {
                            'type': 'string',
                        },
                        {
                            'ref': 'eachChildQuery',
                        },
                        {
                            'ref': 'queryEntry',
                        },
                    ),
                },
            },
        },
        'extra': False,
        'any_of': (
            {
                'required': ('match',),
            },
            {
                'required': ('address',),
            },
            {
                'required': ('json',),
            },
        ),
    },
    'pushBlock': {
        'type': 'object',
        'doc': "Device-initiated push notifications arriving on a channel the platform opens (not the established control connection). type: multicast joins the device's notification group; incoming datagrams feed the driver's responses rules (split on the driver delimiter first) and are accepted only from the device's own address. type: sse holds GET path(s) open on the driver's own HTTP session with Accept: text/event-stream; each event's data block feeds the responses rules whole (pair with json: true rules for JSON payloads). An sse stream the device treats as a session it names (a Content-Location header, an opening event) declares a session block: the platform reads the id, runs the register command(s) against it ({push_session} substitutes the id into their paths and bodies) on every (re)open, reopens the stream when the device sends the close event, and runs unregister on a graceful disconnect. type: tcp_listener opens a local TCP port the device dials back to after a registration command carrying {listener_port} tells it where; frames are parsed by the declared frame_parser, split on the driver delimiter, and accepted only from the device's own address. In every shape the subscription starts before on_connect (and any register command) runs, and stops on disconnect; a dropped SSE stream reconnects with exponential backoff. type: http_listener accepts the device's own HTTP POSTs (webhooks) on a callback path the platform assigns per device. Send the URL to the device from an on_connect registration command, where the token {push_callback_url} substitutes it into command bodies, paths, and headers; request bodies feed the responses rules whole and are accepted only from the device's own address. type: udp_listener opens a local UDP port the device sends packets to, at an address and port set on the device itself (an SNMP agent's trap destination): the port is shared by every device that sends to it, each datagram feeds the responses rules (split on the driver delimiter first) and is accepted only from the device's own address.",
        'since': '0.23.0',
        'fields': {
            'type': {
                'type': 'string',
                'enum': tuple(PUSH_TYPE_KEYS),
                'doc': 'Push channel kind. multicast = UDP group listen; sse = Server-Sent Events stream on the HTTP transport; tcp_listener = local port the device dials back to; http_listener = the device POSTs to a callback URL OpenAVC assigns (no other keys; use {push_callback_url} in the registration command); udp_listener = local UDP port the device sends packets to (set on the device; nothing registers).',
                # A release before it refuses a YAML driver that names it and
                # runs a Python one without it (v0.34.0, v0.36.0, v0.39.0).
                'yaml_since_values': {'udp_listener': '0.40.0'},
            },
            'group': {
                'type': ['string'],
                'doc': "multicast only: IPv4 multicast group (224.0.0.0 - 239.255.255.255) as a literal, or a {config_field} template naming a declared config_schema/default_config field (use a template when the device's notification target is user-configurable).",
            },
            'port': {
                'type': ['integer', 'string'],
                'doc': 'multicast: UDP port (1-65535) as an integer literal, or a {config_field} template string. tcp_listener: local inbound TCP port (0-65535, 0 = OS-assigned) or a {config_field} template. udp_listener: local inbound UDP port (1-65535), the one the device is set to send to, or a {config_field} template.',
            },
            'path': {
                'type': ['string', 'array'],
                'doc': 'sse only: event-stream URL path on the device (literal starting with /, or a {config_field} template) - or a list of paths for devices that stream each resource separately.',
                'items': {
                    'type': 'string',
                },
            },
            'idle_timeout': {
                'type': 'number',
                'emin': 0,
                'doc': "sse only, optional: seconds of stream silence (keepalives included) before the connection is presumed dead and reopened. Set above the device's keepalive interval; omit to wait indefinitely.",
            },
            'frame_parser': {
                'ref': 'frameParser',
                'doc': "tcp_listener only, optional: framing for the pushed frames (struct_frame / length_prefix / fixed_length) - the dial-back channel is its own byte stream, independent of the control transport's framing. Omit to dispatch raw reads.",
            },
            'register': {
                'type': ['string', 'array'],
                'doc': "tcp_listener and sse, optional: the command(s) that register with the device -- for a dial-back listener the command that tells the device where to dial (reference {listener_port} in its path/send string), for an sse session the command(s) that subscribe the session to resources (reference {push_session}). One command name, or a list whose entries are a name or {command, when, each_child}: `when` names a config field the entry needs truthy (an integrator's opt-in switch, e.g. a meter feed), `each_child` names a child type the command runs once per registered child of, passing the child's local id as the command's child_id parameter. Runs after the listener opens or the session is named, and again on every reconnect or reopen. A failed entry is logged and polling carries on. The list form and the dict entries need platform 0.34.0.",
                'items': {
                    'one_of': (
                        {
                            'type': 'string',
                        },
                        {
                            'ref': 'pushRegisterEntry',
                        },
                    ),
                },
            },
            'unregister': {
                'type': 'string',
                'doc': "tcp_listener and sse, optional: name of the command that cancels the registration (for an sse session, the one that ends it -- {push_session} substitutes). Runs best-effort on graceful disconnect, freeing the device's receiver slot or session.",
            },
            'session': {
                'ref': 'pushSession',
                'since': '0.34.0',
                'doc': "sse only, optional: the stream is a session the device names. Declare where the id comes from (a response header, an opening event's JSON key, or both) and which event ends it. The id is exposed to the register / unregister commands as {push_session}. Needs a single path.",
            },
        },
        'required': ('type',),
        'extra': False,
        # Per-type key gating, derived from the push tables above: each type
        # requires its PUSH_TYPE_REQUIRED_KEYS and accepts only its
        # PUSH_TYPE_KEYS.
        'all_of': tuple(
            {
                'raw': {
                    "if": {"properties": {"type": {"const": t}}},
                    "then": {
                        "required": ["type", *PUSH_TYPE_REQUIRED_KEYS[t]],
                        "properties": {k: True for k in sorted(PUSH_TYPE_KEYS[t])},
                        "additionalProperties": False,
                    },
                },
            }
            for t in PUSH_TYPE_KEYS
        ),
    },
    'pushSession': {
        'type': 'object',
        'doc': "How an sse stream's device session is named and ended. At least one of header or event+key. Every (re)open of the stream is a new session: the platform reads the id, runs the push block's register command(s) with {push_session} bound to it, and withdraws the token when the stream ends.",
        'since': '0.34.0',
        'fields': {
            'header': {
                'type': 'string',
                'min_len': 1,
                'doc': "Response header on the stream's 200 reply that carries the session id (e.g. Content-Location). Read first; the opening event is the fallback.",
            },
            'event': {
                'type': 'string',
                'min_len': 1,
                'doc': "Event type (the SSE `event:` field) the device sends first to name the session (e.g. open). Its data is read for `key` and never fed to the response rules.",
            },
            'key': {
                'type': 'string',
                'min_len': 1,
                'doc': "JSON key in the opening event's data that carries the session id (e.g. sessionUUID). Requires `event`.",
            },
            'pattern': {
                'type': 'string',
                'format': 'regex',
                'doc': "Optional regex applied to the header value and the event value: the id is the first capture group, or the whole match when the pattern has no group. Use it when the device carries the id inside a path (a Content-Location of /api/ssc/state/subscriptions/{uuid}). Without it the whole value is the id.",
            },
            'close_event': {
                'type': 'string',
                'min_len': 1,
                'doc': "Event type the device sends when it ends the session (e.g. close, before a reboot or a password change). The stream drops the connection and reopens at once -- a new session, registered again -- instead of holding a dead one until the idle timeout. Never fed to the response rules.",
            },
        },
        'extra': False,
    },
    'pushRegisterEntry': {
        'type': 'object',
        'doc': "One register entry in dict form: the command, an optional `when` config field gating it, and an optional `each_child` child type fanning it out per registered child.",
        'fields': {
            'command': {
                'type': 'string',
                'min_len': 1,
                'doc': 'The command to run. Must be declared in commands.',
            },
            'when': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Config field (config_schema / default_config / config_derived) that must be truthy for this entry to run -- the same opt-in gate polling queries take.',
            },
            'each_child': {
                'type': 'string',
                'min_len': 1,
                'doc': "Child type: run the command once per registered child, its local id passed as the command's child_id parameter for that type (the command must declare one).",
            },
        },
        'required': ('command',),
        'extra': False,
    },
    'authBlock': {
        'type': 'object',
        'doc': 'Telnet-style login handshake. Only valid on tcp/serial transports (it reads a raw byte stream); declaring it on udp/http/osc is rejected at load time. username_prompt and password_prompt are required. All four regexes are checked for catastrophic backtracking since they run on raw pre-auth device bytes.',
        'since': '0.9.0',
        'fields': {
            'type': {
                'type': 'string',
                'enum': AUTH_TYPES,
                'doc': 'Handshake type. Only telnet_login is implemented and accepted.',
            },
            'username_prompt': {
                'type': 'string',
                'doc': "Regex matched against the device's username prompt. Required.",
            },
            'password_prompt': {
                'type': 'string',
                'doc': "Regex matched against the device's password prompt. Required.",
            },
            'success_pattern': {
                'type': 'string',
                'doc': 'Optional regex indicating successful login.',
            },
            'failure_pattern': {
                'type': 'string',
                'doc': 'Optional regex indicating rejected login.',
            },
            'username_field': {
                'type': 'string',
                'doc': 'Config field holding the username. Default "username".',
            },
            'password_field': {
                'type': 'string',
                'doc': 'Config field holding the password. Default "password".',
            },
            'skip_if_empty': {
                'type': 'boolean',
                'doc': 'Skip the handshake when the username config is empty. Default true.',
            },
            'prompt_optional': {
                'type': 'boolean',
                'doc': "Set true when the device does not always ask for a sign-in: a unit that asks for its password over the network and not on its serial port, or one that may have no password set. The driver signs in when username_prompt comes; when it has not come within timeout_seconds, the connection carries on with nothing typed, and what the device sent meanwhile goes through the response rules. Default false: a prompt that never comes fails the connection.",
                'enhancement_since': '0.43.0',
            },
            'timeout_seconds': {
                'type': 'number',
                'doc': 'Per-stage handshake timeout in seconds; must be more than 0. Default 10.',
            },
            'line_ending': {
                'type': 'string',
                'doc': 'Line ending appended to credentials. Default "\\r\\n".',
            },
        },
        'required': ('username_prompt', 'password_prompt'),
        'extra': False,
    },
    'livenessBlock': {
        'type': 'object',
        'doc': 'Dead-link watchdog: send a probe every `interval` seconds and await a reply; after `max_failures` consecutive silent probes the platform drops the connection with a typed no_response fault and reconnects. Only valid on tcp/serial/udp/osc transports (rejected at load time on http, where polling already awaits every response, and on bridge, which owns no transport). Any inbound data during the wait window counts as alive unless `expect` narrows it. Needed for connectionless transports (UDP/OSC, where fire-and-forget polls never notice silence) and push-mostly TCP (no FIN when the device vanishes).',
        'since': '0.22.0',
        'fields': {
            **send_fields('liveness', {
                'send': {
                    'min_len': 1,
                    'doc': 'Probe payload. Same conventions as polling queries: a raw protocol string with escape processing and {config} substitution (terminator included) for tcp/serial/udp, or an OSC address on osc. Ask something the device answers however it is set up (a status, version or keep-alive query), never an address the integrator configured (a zone, preset, object or first table row): a wrong setting would then drop a working device on every probe, and reconnecting never fixes a setting.',
                },
                'args': {'doc': 'OSC only: arguments sent with the probe address (same shape as command args).'},
            }),
            'expect': {
                'type': 'string',
                'min_len': 1,
                'doc': "Optional regex; only inbound data matching it satisfies the probe. Without it, any inbound data counts. Any answer proves the link is up, so match the device's error reply to the probe as well as the good one, with the whitespace and case the protocol allows. Checked for catastrophic backtracking.",
            },
            'interval': {
                'type': 'number',
                'min': 1,
                'doc': 'Seconds between probes. Default 30.',
            },
            'timeout': {
                'type': 'number',
                'min': 0.1,
                'doc': 'Seconds to await a qualifying reply. Default 5.',
            },
            'max_failures': {
                'type': 'integer',
                'min': 1,
                'doc': 'Consecutive misses before the connection is dropped. Default 2.',
            },
        },
        'required': ('send',),
        'extra': False,
    },
    'frameParser': {
        'type': 'object',
        'fields': {
            'type': {
                'type': 'string',
                'enum': PUSH_FRAME_PARSER_TYPES,
                'doc': 'Frame parser kind interpreted at runtime. struct_frame (fixed reserved regions around a length field and payload - common in device dial-back notification containers) requires platform 0.23.0.',
            },
            'header_size': {
                'type': 'integer',
                'enum': LENGTH_HEADER_SIZES,
                'doc': 'length_prefix: bytes holding the body length. Must be 1, 2, or 4. Default 2.',
            },
            'header_offset': {
                'type': 'integer',
                'doc': 'length_prefix: added to the length the header decodes to. Use a negative value (e.g. -header_size) when the length field counts the header bytes themselves, so only the body is read. Default 0.',
            },
            'include_header': {
                'type': 'boolean',
                'doc': 'length_prefix: whether the parsed frame includes the header bytes (true) or just the body (false). Default false.',
            },
            'length_offset': {
                'type': 'integer',
                'min': 0,
                'doc': "length_prefix: constant bytes before the length field (magic + fixed header fields) when the length isn't first on the wire. e.g. eISCP puts its 4-byte length at offset 8. Default 0.",
                'since': '0.23.0',
            },
            'header_extra': {
                'type': 'integer',
                'min': 0,
                'doc': "length_prefix: constant bytes after the length field, before the data (e.g. eISCP's version + reserved = 4). Full fixed header = length_offset + header_size + header_extra. Default 0.",
                'since': '0.23.0',
            },
            'length_endian': {
                'type': 'string',
                'enum': LENGTH_ENDIANS,
                'doc': 'length_prefix / struct_frame: byte order of the length field. Default big.',
                'since': '0.23.0',
            },
            'length': {
                'type': 'integer',
                'doc': 'fixed_length: frame size in bytes. Default 1.',
            },
            'header_reserve': {
                'type': 'integer',
                'min': 0,
                'doc': 'struct_frame: reserved bytes before the length field (discarded). Default 0.',
                'since': '0.23.0',
            },
            'length_size': {
                'type': 'integer',
                'enum': STRUCT_LENGTH_SIZES,
                'doc': 'struct_frame: bytes holding the length field. Default 2.',
                'since': '0.23.0',
            },
            'length_adjust': {
                'type': 'integer',
                'doc': 'struct_frame: added to the decoded length value to get the payload byte count, for length fields that include constant overhead (Panasonic camera containers count payload + 8, so -8). Default 0.',
                'since': '0.23.0',
            },
            'mid_reserve': {
                'type': 'integer',
                'min': 0,
                'doc': 'struct_frame: reserved bytes between the length field and the payload (discarded). Default 0.',
                'since': '0.23.0',
            },
            'trailer_reserve': {
                'type': 'integer',
                'min': 0,
                'doc': 'struct_frame: reserved bytes after the payload (discarded). Default 0.',
                'since': '0.23.0',
            },
        },
        'extra': False,
    },
    'sendFrame': {
        'type': 'object',
        'doc': 'Send-side packet framing, the send twin of frame_parser. Wraps every byte-stream command in a binary header whose data-length is computed per message (e.g. eISCP).',
        'since': '0.23.0',
        'fields': {
            'type': {
                'type': 'string',
                'enum': SEND_FRAME_TYPES,
                'doc': 'Send frame kind. Only length_prefix is supported.',
            },
            'header': {
                'type': 'string',
                'doc': 'Constant bytes emitted before the computed length field (magic + fixed header fields). Literal-escape string (\\r, \\n, \\xHH). For eISCP: "ISCP\\x00\\x00\\x00\\x10" (magic + header-size 16).',
            },
            'length_size': {
                'type': 'integer',
                'min': 1,
                'doc': 'Width in bytes of the computed data-length field. eISCP uses 4. Default 4.',
            },
            'length_endian': {
                'type': 'string',
                'enum': LENGTH_ENDIANS,
                'doc': 'Byte order of the length field. Default big.',
            },
            'after_length': {
                'type': 'string',
                'doc': 'Constant bytes emitted after the length field, before the command data (e.g. eISCP\'s version + reserved = "\\x01\\x00\\x00\\x00"). Literal-escape string.',
            },
        },
        'extra': False,
    },
    'configSchemaEntry': {
        'type': 'object',
        'fields': {
            'type': {
                'type': 'string',
                'enum': CONFIG_FIELD_TYPES,
                'since_values': {'table': '0.23.0'},
            },
            'label': {
                'type': 'string',
            },
            'default': ANY,
            'required': {
                'type': 'boolean',
            },
            'description': {
                'type': 'string',
            },
            'help': {
                'type': 'string',
            },
            'values': {
                'type': 'array',
                'doc': f'Allowed values for enum type. {_VALUES_ONCE}',
            },
            'row_label': {
                'type': 'string',
                'doc': 'Singular noun for a table field\'s Add-row button (e.g. "register").',
            },
            'columns': {
                'type': 'object',
                'doc': 'For type: table. Map of column id -> column spec (scalar field spec: type/label/required/default/values/min/max/help). Rendered by the device-page table editor.',
                'extra': {
                    'type': 'object',
                    'fields': {
                        'type': {
                            'type': 'string',
                            'enum': _COLUMN_TYPES,
                        },
                        'label': {
                            'type': 'string',
                        },
                        'help': {
                            'type': 'string',
                        },
                        'required': {
                            'type': 'boolean',
                        },
                        'default': ANY,
                        'values': {
                            'type': 'array',
                        },
                        'min': {
                            'type': 'number',
                        },
                        'max': {
                            'type': 'number',
                        },
                    },
                    'extra': True,
                },
            },
            'secret': {
                'type': 'boolean',
                'doc': (
                    'Render as a masked password field. A default may still be '
                    'given and is stored in plain text in the driver file, so '
                    'use it only for a factory default the manufacturer '
                    'publishes -- never a real site password.'
                ),
            },
            'advanced': {
                'type': 'boolean',
                'doc': (
                    'Collapse this field behind "Advanced" when adding or '
                    'editing the device. For a setting whose answer is not '
                    'known at the moment the device is added -- it depends on '
                    'something that gets configured later, or on a decision '
                    'nobody has made yet. It stays editable; it just stops '
                    'being a question asked before it can be answered. Default '
                    'false.'
                ),
            },
            'min': {
                'type': 'number',
            },
            'max': {
                'type': 'number',
            },
            'regex': {
                'type': 'string',
            },
            'learned_from': {
                'type': 'string',
                'doc': (
                    'Name of a state variable the device reports this value in. '
                    'While the device is connected to real equipment (never '
                    'while simulated), a reported value the field accepts '
                    'replaces what is saved in the device settings, so a value '
                    'chosen before the equipment existed is corrected the first '
                    'time it connects. For a model, a channel or bay count, a '
                    'MAC address. Not on a connection field, a secret or a '
                    'table.'
                ),
                'enhancement_since': '0.37.0',
            },
        },
        'extra': False,
    },
    'deviceSettingEntry': {
        'type': 'object',
        'doc': 'type, label, help, and default are expected by the IDE; the runtime enforces only the write definition.',
        'fields': {
            'type': {
                'type': 'string',
                'enum': VALUE_TYPES,
            },
            'label': {
                'type': 'string',
            },
            'help': {
                'type': 'string',
            },
            'state_key': {
                'type': 'string',
                'doc': 'State variable providing the current value. Left out or empty, the setting key.',
            },
            'default': ANY,
            'setup': {
                'type': 'boolean',
                'doc': 'Prompt for this setting when adding the device to a project. Default false.',
            },
            'unique': {
                'type': 'boolean',
                'doc': 'Generate a non-clashing default (appends device ID). Default false.',
            },
            'secret': {
                'type': 'boolean',
                'doc': (
                    "For a setting that is a login, such as an admin PIN: the "
                    "Programmer masks its value and its input, the value is "
                    "masked in the log once written, and it is never queued for "
                    "a device that is offline (it is entered on the device's page "
                    "once the device is online). The cloud assistant never writes "
                    "one. A setting named password is a secret without it. Give "
                    "it no default."
                ),
                'enhancement_since': '0.42.0',
            },
            'values': {
                'type': 'array',
                'doc': 'Allowed values for an enum setting. Each entry is a bare wire value or a {value, label} pair (label shown in the editor, value written to the device). A write that resolves to nothing in the set is rejected. ' + _VALUES_ONCE,
                'items': {
                    'ref': 'enumValue',
                },
            },
            'min': {
                'type': 'number',
            },
            'max': {
                'type': 'number',
            },
            'regex': {
                'type': 'string',
            },
            'map': {
                'type': 'object',
                'min_props': 1,
                'doc': "YAML drivers. The device's own word for each setting value, e.g. {\"true\": \"ON\", \"false\": \"OFF\"} for a device that writes a flag as ON / OFF. The value chosen in the editor is replaced by the word of the key it names (the key it spells exactly, else one that differs only in case, else one it equals as a true/false or a number) before it is substituted as {value}; a value that names no key is written as it is, through its state variable's conversion. Keys are setting values: true and false on a boolean setting, the declared values on an enum. Quote every key and word, since YAML reads a bare true, on or yes as a boolean. The simulator maps the word back to the setting value.",
                'since': '0.37.0',
                'extra': {
                    # any_of, not one_of: an integer wire value is also a
                    # number, and one_of refused every integer map value.
                    'any_of': (
                        {
                            'type': 'string',
                        },
                        {
                            'type': 'integer',
                        },
                        {
                            'type': 'number',
                        },
                    ),
                },
            },
            'write': {
                'ref': 'deviceSettingWrite',
            },
        },
        'extra': False,
    },
    'deviceSettingWrite': {
        'type': 'object',
        'fields': send_fields('setting_write', {
            'send': {'doc': 'TCP/serial write string. {value} and config placeholders substituted.'},
            'method': {'doc': 'HTTP method. Default POST.'},
            'query_params': {
                'doc': 'HTTP query parameters, {value} and config placeholders substituted. Each value is encoded for the web address, so a name like "Room #2" arrives as written.',
                'since': '0.41.0',
            },
            'address': {'doc': 'OSC address.'},
        }),
        'extra': False,
    },
    'simulatorControl': {
        'type': 'object',
        'doc': 'One control the Simulator UI draws; its type says which.',
        'one_of': tuple(_control_form(name, declared) for name, declared in SIMULATOR_CONTROLS.items()),
    },
    'simulatorSection': {
        'type': 'object',
        'fields': {
            'push_state': {
                'type': 'boolean',
                'doc': 'Push state changes to connected drivers, matching real device feedback behavior.',
            },
            'initial_state': {
                'type': 'object',
                'doc': 'Override initial state values.',
            },
            'delays': {
                'type': 'object',
                'doc': 'Response delays in seconds, e.g. {command_response: 0.05}.',
            },
            'error_modes': {
                'type': 'object',
                'doc': 'Named error behaviors selectable in the simulator UI.',
            },
            'controls': {
                'type': 'array',
                'items': {'ref': 'simulatorControl'},
                'doc': "The controls the Simulator UI draws on this device's page, in place of the ones it builds from the state variables.",
            },
            'state_machines': {
                'type': 'object',
                'extra': {
                    'type': 'object',
                    'fields': {
                        'states': {
                            'type': 'array',
                        },
                        'initial': {

                        },
                        'transitions': {

                        },
                    },
                    'required': ('states', 'initial', 'transitions'),
                    'extra': True,
                },
            },
            'command_handlers': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'fields': {
                        'receive': {
                            'type': 'string',
                            'doc': 'Regex pattern matched against incoming commands (template handler).',
                        },
                        'match': {
                            'type': 'string',
                            'doc': 'Regex pattern matched against incoming commands (template or script handler).',
                        },
                        'address': {
                            'type': 'string',
                            'doc': 'OSC address fnmatch pattern (OSC script handler).',
                        },
                        'respond': {
                            'type': 'string',
                            'doc': "Response template with {1}, {state.key} placeholders. An escape typed in it (\\r, \\xFE) is the byte it names, as in a command's send; an HTTP body is sent as written.",
                        },
                        'set_state': {
                            'type': 'object',
                            'doc': 'State updates with template values.',
                        },
                        'handler': {
                            'type': 'string',
                            'doc': 'Inline Python handler body.',
                        },
                    },
                    'extra': True,
                },
            },
            'notifications': {
                'type': 'object',
                'doc': "Unsolicited messages emitted on state change, keyed by state variable. An escape typed in one (\\x02) is the byte it names, as in a command's send; an event-stream or HTTP callback message is sent as written.",
            },
            'capacity': {
                'type': 'object',
                'doc': "How much the device can take in at once, for the simulator's Capacity setting. Off until it is switched on for a device in the Simulator UI; then the simulated device holds rx_buffer bytes it has not read yet, takes one message every process_ms, and loses what arrives while it is full. Lets a driver that sends faster than the device reads fail in the simulator the way it fails on the device. Declare the numbers the manufacturer documents; a driver that declares nothing gets the simulator's own.",
                'since': '0.37.0',
                'fields': {
                    'rx_buffer': {
                        'type': 'integer',
                        'min': 1,
                        'max': 1048576,
                        'doc': 'Bytes the device holds before it reads them. What arrives while they are all in use is lost.',
                    },
                    'process_ms': {
                        'type': 'number',
                        'min': 0,
                        'max': 60000,
                        'doc': 'Milliseconds the device spends on each message before it takes the next. Not the reply delay (delays.command_response): the device answers one message at a time, so a message takes the longer of the two.',
                    },
                    'on_overflow': {
                        'type': 'string',
                        'enum': SIMULATOR_OVERFLOW_ACTIONS,
                        'doc': 'What the device does when it loses bytes. discard (the default): carries on with what it kept. silence: stops answering until the connection closes; over UDP or OSC, until Capacity is switched off.',
                    },
                },
                'required': ('rx_buffer', 'process_ms'),
                'extra': False,
            },
            'single_client': {
                'type': 'string',
                'enum': SINGLE_CLIENT_MODES,
                'doc': "For a device that serves one TCP control connection at a time: what it does when another connection arrives. newest: the new connection takes over, and the one already open stops being answered without being closed. oldest: the connection already open keeps the device, and the new one is held open and never answered. reject: the new one is closed at once. The simulated device behaves this way from the start, and the Simulator UI can change it per device. Lets a driver fail in the simulator the way it fails on the device when something else connects to it (a scan, a connection test, a second controller). Leave it out for a device that answers every connection.",
                'enhancement_since': '0.38.0',
            },
        },
        'extra': False,
    },
    'routingBlock': {
        'type': 'object',
        'doc': 'Optional. Says where this driver\'s routing lives, so a Matrix control can be set up from the device instead of typed from the manual. Purely additive: a driver that declares nothing is read by the same inference as before, and nothing about how the driver RUNS changes. This is answered when somebody draws a panel. Declare it when the guess is wrong or incomplete: a routing command that needs a fixed extra parameter the property name cannot supply (a signal/stream selector), a device that routes itself and has no destination child at all, or a driver carrying properties that merely read like routing (a clip indicator, a priority mode). Declaring it REPLACES the guess: these planes are the planes, in this order.',
        'since': '0.27.0',
        'fields': {
            'destination_child_type': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Default child type holding the things routed TO, in the driver\'s own words (output, decoder, rx, window, zone, or input on an audio processor whose channels each select a source). Must name a declared child_entity_type. Omit it when the device IS the destination: an AVoIP endpoint that routes its own display has no destination child, and its matrix has one row.',
            },
            'source_child_type': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Default child type enumerating the things routed FROM (input, encoder, tx). Must name a declared child_entity_type. Omit it when the sources come from the routing command\'s own parameter values or its declared range, which is where they are read from otherwise.',
            },
            'command': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Default command that performs a route. Must name a declared command. Omit it only when every plane names its own.',
            },
            'destination_param': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Which parameter of that command takes the destination. Optional: without it the parameter is worked out from the command, which is right for anything named output/zone/decoder or typed to the destination child type. Say it when the name is unusual, and leave it out entirely when the command addresses the device itself and takes no destination.',
            },
            'source_param': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Which parameter of that command takes the source. Optional in the same way as destination_param.',
            },
            'params': {
                'type': 'object',
                'doc': "Fixed extra parameters sent with every route on every plane that has no params of its own, on top of the source and destination. Each must be a parameter of that plane's command and neither end of its route. Rarely needed at this level. A signal or stream selector belongs on the plane that selects it.",
                'extra': ANY,
            },
            'planes': {
                'type': 'array',
                'min_items': 1,
                'doc': 'The independent things this device routes, in the order they should be offered. Usually one. A decoder that routes video, audio, IR, RS-232, USB and CEC independently declares six, because each is a separate Matrix control watching a different property. One destination with six planes is not one destination.',
                'items': {
                    'ref': 'routingPlane',
                },
            },
        },
        'required': ('planes',),
        'extra': False,
    },
    'routingPlane': {
        'type': 'object',
        'doc': 'One independently routable thing. Every key the block declares can be overridden here, for a device whose planes do not all route the same way.',
        'fields': {
            'label': {
                'type': 'string',
                'min_len': 1,
                'doc': 'What to call this plane where somebody picks between them ("Video", "Extracted Audio", "RS-232"). Defaults to the routed property\'s own label.',
            },
            'route_property': {
                'type': 'string',
                'min_len': 1,
                'doc': 'The property reporting what is currently routed here, the one a crosspoint lights from. A state variable of the destination child type, or of the device itself when there is no destination child. This is the one field a plane cannot leave out: without it a Matrix can switch and can never show.',
            },
            'destination_child_type': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Overrides the block\'s destination child type for this plane.',
            },
            'source_child_type': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Overrides the block\'s source child type for this plane.',
            },
            'command': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Overrides the block\'s routing command for this plane. Needed wherever each plane has its own (route_video / route_audio / route_usb).',
            },
            'destination_param': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Overrides the block\'s destination parameter for this plane.',
            },
            'source_param': {
                'type': 'string',
                'min_len': 1,
                'doc': 'Overrides the block\'s source parameter for this plane.',
            },
            'params': {
                'type': 'object',
                'doc': "Fixed extra parameters that select THIS plane, sent with every route on it: a decoder whose one command carries signal: VIDEO / AUDIO / IR, or an encoder whose one command carries stream: usb. This is what a plane name alone cannot supply, and a required parameter left unfilled is a command the device refuses. A plane with params sends them in place of the routing block's params; one without sends the block's.",
                'extra': ANY,
            },
        },
        'required': ('route_property',),
        'extra': False,
    },
    'discoveryBlock': {
        'type': 'object',
        'doc': 'Discovery fingerprints and hints. Unknown keys are rejected by the platform and the catalog validator.',
        'discovery_since': '0.11.0',
        'fields': {
            'requires': {
                'type': 'string',
                'pattern': '^[0-9]+(\\.[0-9]+)*([-+].*)?$',
                'doc': 'The platform version whose discovery reader understands this block: an older platform skips the block and still runs the driver. Write it when the block uses a key added after the driver\'s min_platform_version (each key\'s description names its release). The driver catalog refuses such a block without it, and a YAML driver that writes it with a min_platform_version older than the release that first reads the key, which an older platform refuses.',
                'discovery_since': '0.23.0',
            },
            'mdns': {
                'ref': 'mdnsField',
            },
            'ssdp': {
                'ref': 'ssdpField',
            },
            'amx_ddp': {
                'ref': 'amxDdpField',
            },
            'ws_discovery': {
                'ref': 'wsDiscoveryField',
                'discovery_since': '0.42.1',
            },
            'tcp_probe': {
                'ref': 'tcpProbe',
            },
            'udp_probe': {
                'ref': 'udpProbe',
            },
            'python': {
                'ref': 'pythonProbe',
            },
            'oui': {
                'type': 'array',
                'doc': 'MAC OUI prefixes (vendor) used as a soft hint: three octets (00:0e:dd), or a maker\'s IEEE MA-M or MA-S block as 7 or 9 hex digits (18:66:96:1).',
                'items': {
                    'type': 'string',
                    'min_len': 1,
                    # A release before 0.36.0 cuts a block to its first three
                    # octets and credits its maker with the whole shared block.
                    'discovery_since_forms': (
                        {'form': 'oui_block', 'says': 'Written as an MA-M or MA-S block', 'version': '0.36.0'},
                    ),
                },
            },
            'hostname': {
                'type': 'array',
                'doc': 'Hostname regex patterns used as a soft hint.',
                'items': {
                    'type': 'string',
                    'min_len': 1,
                },
            },
            'port_open': {
                'type': 'array',
                'doc': 'Open-port hints. Generic admin/web/SSH ports are disallowed.',
                'items': {
                    'type': 'integer',
                    'min': 1,
                    'max': 65535,
                    'not_': {"enum": list(DISALLOWED_OPEN_PORTS)},
                },
            },
            'manufacturer_alias': {
                'type': 'array',
                'doc': 'Vendor-string aliases matched against discovered banners/TXT records.',
                'items': {
                    'type': 'string',
                    'min_len': 1,
                },
            },
            'snmp_pen': {
                'type': 'integer',
                'min': 1,
                'doc': 'SNMP private enterprise number.',
            },
        },
        'extra': False,
    },
    'mdnsItem': {
        'any_of': (
            {
                'type': 'string',
                'min_len': 1,
            },
            {
                'type': 'object',
                'fields': {
                    'service': {
                        'type': 'string',
                        'min_len': 1,
                    },
                    'txt': {
                        'type': 'object',
                    },
                    'instance_pattern': {
                        'type': 'string',
                        'min_len': 1,
                        'discovery_since': '0.42.1',
                        'doc': (
                            'A regex the service instance\'s name must hold a '
                            'match for, searched without regard to case. For a '
                            'maker that announces one service type for a whole '
                            'line and puts the model in the instance name '
                            '(TesiraForte03117051): each driver claims the type '
                            'for the names it controls, and a name no driver\'s '
                            'pattern matches identifies nothing.'
                        ),
                    },
                    'cross_vendor': {
                        'type': 'boolean',
                    },
                },
                'required': ('service',),
                'extra': False,
            },
        ),
    },
    'mdnsField': {
        'any_of': (
            {
                'ref': 'mdnsItem',
            },
            {
                'type': 'array',
                'items': {
                    'ref': 'mdnsItem',
                },
            },
        ),
    },
    'ssdpItem': {
        'any_of': (
            {
                'type': 'string',
                'min_len': 1,
            },
            {
                'type': 'object',
                'fields': {
                    'device_type': {
                        'type': 'string',
                        'min_len': 1,
                    },
                    'cross_vendor': {
                        'type': 'boolean',
                    },
                    # A release before 0.23.0 reads past these three and
                    # matches the entry on its device type alone.
                    'model': {'type': 'string', 'min_len': 1, 'discovery_since': '0.23.0'},
                    'manufacturer': {'type': 'string', 'min_len': 1, 'discovery_since': '0.23.0'},
                    'friendly_name': {'type': 'string', 'min_len': 1, 'discovery_since': '0.23.0'},
                },
                'required': ('device_type',),
                'extra': False,
            },
        ),
    },
    'ssdpField': {
        'any_of': (
            {
                'ref': 'ssdpItem',
            },
            {
                'type': 'array',
                'items': {
                    'ref': 'ssdpItem',
                },
            },
        ),
    },
    'amxDdpItem': {
        'type': 'object',
        'fields': {
            'make': {
                'type': 'string',
                'min_len': 1,
            },
            'model_pattern': {
                'type': 'string',
            },
            'cross_vendor': {
                'type': 'boolean',
            },
        },
        'required': ('make',),
        'extra': False,
    },
    'amxDdpField': {
        'any_of': (
            {
                'ref': 'amxDdpItem',
            },
            {
                'type': 'array',
                'items': {
                    'ref': 'amxDdpItem',
                },
            },
        ),
    },
    'wsDiscoveryItem': {
        'type': 'object',
        'doc': "A WS-Discovery type the device answers a Probe for, which a scan asks for on UDP 3702 (ONVIF cameras and encoders: NetworkVideoTransmitter in http://www.onvif.org/ver10/network/wsdl). The device's answer is matched on the type's local name, whatever prefix it writes. The manufacturer, hardware and name filters are matched case-insensitively against the device's onvif://www.onvif.org/<category>/<value> scopes.",
        'fields': {
            'type': {
                'type': 'string',
                'min_len': 1,
                'pattern': '^[^:]+$',
                'doc': "The type's local name, without a prefix (NetworkVideoTransmitter).",
            },
            'namespace': {
                'type': 'string',
                'min_len': 1,
                'doc': "The type's namespace (http://www.onvif.org/ver10/network/wsdl).",
            },
            'manufacturer': {'type': 'string', 'min_len': 1},
            'hardware': {'type': 'string', 'min_len': 1},
            'name': {'type': 'string', 'min_len': 1},
            'cross_vendor': {
                'type': 'boolean',
            },
        },
        'required': ('type', 'namespace'),
        'extra': False,
    },
    'wsDiscoveryField': {
        'any_of': (
            {
                'ref': 'wsDiscoveryItem',
            },
            {
                'type': 'array',
                'items': {
                    'ref': 'wsDiscoveryItem',
                },
            },
        ),
    },
    'extractField': {
        'any_of': (
            {
                'type': 'string',
            },
            {
                'type': 'object',
                'fields': {
                    'regex': {
                        'type': 'string',
                        'min_len': 1,
                    },
                    'group': {
                        'type': 'integer',
                        'min': 0,
                    },
                },
                'required': ('regex',),
                'extra': True,
            },
        ),
    },
    'tcpProbe': {
        'type': 'object',
        'doc': 'TCP probe. Connect-only probes may omit send and expect. If it sends bytes, exactly one matcher is required.',
        'fields': {
            'port': {
                'type': 'integer',
                'min': 1,
                'max': 65535,
            },
            'send_hex': {
                'type': 'string',
            },
            'send_ascii': {
                'type': 'string',
            },
            'expect': {
                'type': 'string',
                'min_len': 1,
            },
            'expect_regex': {
                'type': 'string',
                'min_len': 1,
            },
            'expect_hex': {
                'type': 'string',
            },
            'cross_vendor': {
                'type': 'boolean',
            },
            'tls': {
                'type': 'boolean',
                'doc': 'Wrap the connection in TLS (no cert verification) before send/read, for an HTTPS-only device. Default false. tcp_probe only.',
                'discovery_since': '0.15.0',
            },
            'cert_subject': {
                'type': 'string',
                'min_len': 1,
                'doc': "Regex matched against the peer TLS certificate's subject (RFC4514 string + SAN DNS names) to identify a device by its self-signed cert's own name, e.g. 'CN=DM-NVX-'. Requires tls: true. A probe with only cert_subject (no send/expect) matches on the cert alone; `extract` rules also run against the subject.",
                'discovery_since': '0.24.0',
            },
            'telnet': {
                'type': 'boolean',
                'discovery_since': '0.42.1',
                'doc': (
                    'Answer the device\'s Telnet option negotiation by '
                    'refusing every option it offers (DONT to a WILL, WONT to '
                    'a DO), the way a raw control client does, for a device '
                    'that holds back its banner until each offer is answered. '
                    'The match reads what the device said with the '
                    'negotiation left out. To ask something after the banner, '
                    'use then:. Default false. tcp_probe only.'
                ),
            },
            'timeout_ms': {
                'type': 'integer',
                'min': 1,
                'max': MAX_PROBE_TIMEOUT_MS,
            },
            'extract': {
                'type': 'object',
                'extra': {
                    'ref': 'extractField',
                },
            },
            'extract_manufacturer': {
                'type': 'string',
                'min_len': 1,
            },
            'then': {
                'type': 'object',
                # A release before this one would read the probe as a plain
                # one-shot, which matches the bigger sibling as well.
                'discovery_since': '0.32.0',
                'doc': (
                    'A second exchange on the same connection, run only after '
                    'the first one matched. Exists for identification by '
                    'ABSENCE: where one model\'s parameter set is a strict '
                    'subset of a bigger sibling\'s, nothing the small one '
                    'answers is unique to it, and the only discriminator is a '
                    'question the BIG one answers and the small one does not. '
                    'Declare send_ascii/send_hex plus either expect_silence: '
                    'true (this device must NOT answer) or a matcher '
                    '(expect / expect_regex / expect_hex) for a second '
                    'positive step. tcp_probe only -- a UDP probe has no '
                    'connection to reuse. Optional timeout_ms; a silence step '
                    'spends the whole window proving the negative, so keep it '
                    'short.'
                ),
                'fields': {
                    'send_ascii': {'type': 'string'},
                    'send_hex': {'type': 'string'},
                    'expect_silence': {'type': 'boolean'},
                    'expect': {'type': 'string'},
                    'expect_regex': {'type': 'string'},
                    'expect_hex': {'type': 'string'},
                    'timeout_ms': {'type': 'integer', 'min': 1, 'max': MAX_PROBE_TIMEOUT_MS},
                },
                # The discovery reader refuses any other key here
                # (discovery_probes._KNOWN_FOLLOW_UP_KEYS), so the schema does too.
                'extra': False,
            },
        },
        'required': ('port',),
        'extra': False,
        'all_of': (
            {
                'not_': {"anyOf": [{"required": ["expect", "expect_regex"]}, {"required": ["expect", "expect_hex"]}, {"required": ["expect_regex", "expect_hex"]}]},
            },
            {
                'raw': {"if": {"anyOf": [{"required": ["send_hex"]}, {"required": ["send_ascii"]}]}, "then": {"anyOf": [{"required": ["expect"]}, {"required": ["expect_regex"]}, {"required": ["expect_hex"]}]}},
            },
        ),
        'not_': {"required": ["send_hex", "send_ascii"]},
    },
    'udpProbe': {
        'type': 'object',
        'doc': 'UDP probe. Must declare a send payload (send_hex or send_ascii) and exactly one matcher.',
        'fields': {
            'port': {
                'type': 'integer',
                'min': 1,
                'max': 65535,
            },
            'send_hex': {
                'type': 'string',
            },
            'send_ascii': {
                'type': 'string',
            },
            'expect': {
                'type': 'string',
                'min_len': 1,
            },
            'expect_regex': {
                'type': 'string',
                'min_len': 1,
            },
            'expect_hex': {
                'type': 'string',
            },
            'cross_vendor': {
                'type': 'boolean',
            },
            'timeout_ms': {
                'type': 'integer',
                'min': 1,
                'max': MAX_PROBE_TIMEOUT_MS,
            },
            'extract': {
                'type': 'object',
                'extra': {
                    'ref': 'extractField',
                },
            },
            'extract_manufacturer': {
                'type': 'string',
                'min_len': 1,
            },
            'reply_port': {
                'type': 'integer',
                'min': 1,
                'max': 65535,
                'discovery_since': '0.37.2',
                'doc': (
                    'The port the answer comes back on, for a device that '
                    'answers by broadcast to a fixed port rather than to the '
                    'port the probe was sent from. The scan listens there '
                    'before sending, on every network this computer is on, '
                    'and keeps only answers from the networks it scanned. '
                    'Omit it when the device answers the sender, as most do.'
                ),
            },
        },
        'required': ('port',),
        'extra': False,
        'all_of': (
            {
                'any_of': (
                    {
                        'required': ('send_hex',),
                    },
                    {
                        'required': ('send_ascii',),
                    },
                ),
            },
            {
                'any_of': (
                    {
                        'required': ('expect',),
                    },
                    {
                        'required': ('expect_regex',),
                    },
                    {
                        'required': ('expect_hex',),
                    },
                ),
            },
            {
                'not_': {"anyOf": [{"required": ["expect", "expect_regex"]}, {"required": ["expect", "expect_hex"]}, {"required": ["expect_regex", "expect_hex"]}]},
            },
        ),
        'not_': {"required": ["send_hex", "send_ascii"]},
    },
    'pythonProbe': {
        'doc': 'Python discovery escape-hatch. Bare path string or {file, cross_vendor} mapping. The companion .py must ship alongside the driver.',
        'any_of': (
            {
                'type': 'string',
                'min_len': 1,
            },
            {
                'type': 'object',
                'fields': {
                    'file': {
                        'type': 'string',
                        'min_len': 1,
                    },
                    'cross_vendor': {
                        'type': 'boolean',
                    },
                },
                'required': ('file',),
                'extra': False,
            },
        ),
    },
}


# Action dialogs gained file upload after Send Command. Share every other
# parameter rule while recording the actual floor of this particular door.
DEFS['actionParamEntry'] = {
    **DEFS['paramEntry'],
    'fields': {
        **DEFS['paramEntry']['fields'],
        'type': {
            **DEFS['paramEntry']['fields']['type'],
            'since_values': {'file': '0.41.0'},
        },
    },
}


# THE top-level fields a null reads as absent for: every one a definition
# may leave out (no `req`). An empty YAML key (`polling:` with nothing under
# it) is common and harmless once read as absent, so the definition walk,
# the runtime, the simulator and the published schema all read it so. A
# field the platform or the catalog requires is not among them: a null there
# is the field missing, and named so.
NULL_AS_ABSENT: tuple[str, ...] = tuple(
    name for name, node in FIELDS.items() if "req" not in node
)


# THE top-level fields whose own keys a null reads as absent for too, each
# with the block that declares those keys: a simulated device's settings
# (``without_null_settings``). The published schema lets each of those keys
# take a null.
NULL_AS_ABSENT_WITHIN: dict[str, str] = {
    'simulator': 'simulatorSection',
}


def without_null_sections(definition: object) -> object:
    """The definition as every reader reads it: each top-level field in
    ``NULL_AS_ABSENT`` written as a null left out, and each key written as a
    null left out of a field in ``NULL_AS_ABSENT_WITHIN``. A new mapping when
    anything is left out; the same object when nothing is (or it is not a
    mapping)."""
    if not isinstance(definition, dict):
        return definition
    nulls = [name for name in NULL_AS_ABSENT if name in definition and definition[name] is None]
    within = {
        name: read for name in NULL_AS_ABSENT_WITHIN if name in definition
        if (read := without_null_settings(definition[name])) is not definition[name]
    }
    if not nulls and not within:
        return definition
    return {
        key: within.get(key, value) for key, value in definition.items() if key not in nulls
    }


# THE keys a Python simulator's ``SIMULATOR_INFO`` carries beside a YAML
# driver's ``simulator:`` section's own (``DEFS['simulatorSection']``): which
# device it stands in for and how it is served. A YAML driver's simulator
# takes these from the definition itself. ``SIMULATOR_INFO_FIELDS`` is every
# key a ``SIMULATOR_INFO`` may carry, each declared by its node: the checks
# read it (``simulator_info.check_simulator_info``), and one reader takes the
# settings of both forms (``openavc/simulator/base.py``).
SIMULATOR_IDENTITY: dict[str, dict] = {
    'driver_id': {
        'type': 'string',
        'doc': "The id of the driver this simulator stands in for, as its DRIVER_INFO declares it.",
    },
    'name': {
        'type': 'string',
        'doc': 'The name the Simulator UI shows for the device; the driver id when left out.',
    },
    'transport': {
        'type': 'string',
        'doc': "The transport the simulator answers on; tcp when left out.",
    },
    'default_port': {
        'type': 'integer',
        'doc': 'The port the simulator listens on when the device names none.',
    },
    'category': {
        'type': 'string',
        'doc': 'The category the Simulator UI files the device under; generic when left out.',
    },
    'delimiter': {
        'doc': 'What ends each message a TCP simulator reads, as text or bytes; a line ending when left out.',
    },
    'tls': {
        'type': 'boolean',
        'doc': 'Serve TLS, with a certificate made when the simulator starts (HTTP and MQTT simulators).',
    },
}
SIMULATOR_INFO_FIELDS: dict[str, dict] = {
    **DEFS['simulatorSection']['fields'],
    **SIMULATOR_IDENTITY,
}


def without_null_settings(settings: object) -> object:
    """A simulated device's settings (a ``simulator:`` section, a
    ``SIMULATOR_INFO``) as every reader reads them: each key written as a null
    left out, as for a definition's top-level sections. A new mapping when one
    is left out; the same object when none is (or it is not a mapping)."""
    if not isinstance(settings, dict) or not any(value is None for value in settings.values()):
        return settings
    return {key: value for key, value in settings.items() if value is not None}


def block_has_fixed_keys(node: dict) -> bool:
    """True when a block's declared ``fields`` are its whole legal key set.

    The unknown-key check asks this before flagging anything, so the Python
    validator, the Builder's generated key tables, and the published schema
    all draw the line in the same place.

    Two things disqualify a block. An open one (``extra`` is not False) takes
    any key by design. And one whose combinator branches narrow *properties*
    per value — ``push:``, whose legal keys depend on its ``type:`` — has no
    single key set to check against; the union would accept keys the contract
    refuses for that variant, so those blocks carry their own tailored check.
    Branches that only add ``required`` constrain presence, not vocabulary,
    and leave the key set fixed.
    """
    if node.get("extra") is not False or not isinstance(node.get("fields"), dict):
        return False
    for combinator in ("one_of", "any_of", "all_of"):
        for branch in node.get(combinator, ()):
            if set(branch) - {"required"}:
                return False
    return True


def node_doc(node: dict, values: object = None, tier: str = "yaml") -> str | None:
    """A registry node's documentation, its platform floor appended.

    The floor is written once as ``since`` and rendered from there into
    every published surface (both JSON Schemas, the Builder's types), so
    the sentence an author reads and the version the catalog enforces are
    the same annotation and cannot drift apart. ``enhancement_since`` is
    rendered the same way and enforces nothing, and so is
    ``discovery_since``, which the catalog's ``requires:`` stamp reads.

    ``values`` is the enum the caller is publishing. A field whose Python
    and YAML enums differ would otherwise carry a floor for a value the
    surface being generated does not offer -- the YAML schema telling a
    `.avcdriver` author what version "snmp" needs, when a YAML driver
    cannot declare it at all.

    ``tier`` is the surface ("yaml" or "python"): a ``yaml_since_values``
    entry is a floor in the YAML one and an enhancement in the Python one.
    """
    published = None if values is None else set(values)
    parts = [node["doc"]] if node.get("doc") else []
    if node.get("since"):
        parts.append(f"Requires platform {node['since']}.")
    for value, version in _published(node.get("since_values"), published):
        parts.append(f'Value "{value}" requires platform {version}.')
    for value, version in _published(node.get("yaml_since_values"), published):
        parts.append(_yaml_value_note(value, version, tier))
    for gate in node.get("since_with") or ():
        named = ", ".join(f'"{k}"' for k in gate["keys"])
        parts.append(f"Alongside {named}, requires platform {gate['version']}.")
    parts.extend(_no_floor_note(key, note, node[key], tier) for key, note in _NO_FLOOR_NOTES if node.get(key))
    parts.extend(
        f"{form['says']}, discovery reads it from platform {form['version']}; it "
        f"does not raise min_platform_version."
        for form in node.get("discovery_since_forms") or ()
    )
    return " ".join(parts) or None


# The annotations that name a release without raising min_platform_version,
# and the sentence each is published as.
_NO_FLOOR_NOTES: tuple[tuple[str, str], ...] = (
    ("enhancement_since",
     "Takes effect on platform {}; an older platform ignores it and still runs "
     "the driver, so it does not raise min_platform_version."),
    ("discovery_since",
     "Discovery reads it from platform {}; it does not raise min_platform_version."),
)


def _no_floor_note(key: str, note: str, version: str, tier: str) -> str:
    """The sentence a no-floor annotation is published as, except a discovery
    key that floors a YAML driver (``yaml_discovery_floor``), published as one
    in the YAML surface."""
    if key == "discovery_since" and _floors_this_tier(version, tier):
        return (
            f"Discovery reads it from platform {version}; an older release refuses "
            f"a YAML driver that uses it, so it raises the driver's "
            f"min_platform_version."
        )
    return note.format(version)


def _floors_this_tier(version: str, tier: str) -> bool:
    """Whether a discovery key read from ``version`` floors a ``tier`` driver."""
    return tier == "yaml" and yaml_discovery_floor(version)


def yaml_discovery_floor(version: object) -> bool:
    """Whether a discovery key first read at ``version`` is a YAML driver's floor.

    From the release whose reader first read a ``discovery:`` block, a YAML
    loader refuses the whole driver over a key its reader does not know, and a
    ``requires:`` stamp keeps a release out only from the release that first
    reads the stamp. A key first read in between reaches releases no stamp
    reaches, so a YAML driver that uses it declares its release. A Python
    driver's hints are skipped there and the driver runs, so its floor does
    not move. ``discovery_release.discovery_stamp_errors`` asks it of a file.
    """
    block = DEFS["discoveryBlock"]
    read = parse_version(version)
    first = parse_version(block["discovery_since"])
    stamp = parse_version(block["fields"]["requires"]["discovery_since"])
    return read is not None and first < read < stamp


def _published(floors: dict | None, published: set | None) -> list[tuple[str, str]]:
    """The per-value floors for the values the surface being published offers."""
    ordered = sorted((floors or {}).items())
    if published is None:
        return ordered
    return [(value, version) for value, version in ordered if value in published]


def _yaml_value_note(value: str, version: str, tier: str) -> str:
    """A ``yaml_since_values`` entry: a floor in the YAML surface, an
    enhancement in the Python one."""
    if tier == "python":
        return (
            f'Value "{value}" takes effect on platform {version}; an older '
            f"platform ignores it and still runs a Python driver, so it "
            f"does not raise min_platform_version."
        )
    return f'Value "{value}" requires platform {version}.'


def parse_version(value: object) -> tuple[int, ...] | None:
    """Parse ``X.Y.Z`` into a comparable tuple; None if it isn't one.

    For the contract's own release numbers (a field's ``since``), which are
    plain releases. A running version, a driver's declared
    ``min_platform_version`` and a discovery block's ``requires:`` are read by
    the version rule (``utils/version_rule.py``), where a pre-release is
    older than its release; this module stays import-free.
    """
    if not isinstance(value, str):
        return None
    core = re.split(r"[-+]", value.strip(), maxsplit=1)[0]
    parts = core.split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def _fits(node: dict, value: object) -> bool:
    """Whether a combinator branch is plausibly the one this value satisfies.

    A ``one_of``/``any_of`` list holds alternative shapes, and only the one
    the value actually matches imposes its floors — an ``on_connect`` entry
    written as ``{send, when}`` is a plain query, not the per-child template
    that happens to sit in the same list. Deciding that exactly would mean
    running a JSON Schema validator here; requiredness plus the declared key
    set discriminates every branch the registry actually has, and a branch
    this misjudges is caught by the min() in the caller.
    """
    if "ref" in node:
        node = DEFS.get(node["ref"], {})
    declared = node.get("type")
    if declared is not None:
        names = (declared,) if isinstance(declared, str) else tuple(declared)
        actual = (
            "object" if isinstance(value, dict)
            else "array" if isinstance(value, list)
            else "boolean" if isinstance(value, bool)
            else "string" if isinstance(value, str)
            else "number" if isinstance(value, (int, float))
            else "null" if value is None
            else None
        )
        if actual not in names and not (
            actual == "number" and "integer" in names
        ):
            return False
    if not isinstance(value, dict):
        return True
    fields = node.get("fields")
    if isinstance(fields, dict):
        if any(key not in value for key in node.get("required", ())):
            return False
        if node.get("extra") is False and set(value) - set(fields):
            return False
    return True


def platform_requirements(
    driver_def: object, tier: str = "yaml"
) -> list[tuple[str, str]]:
    """Platform-version floors this definition's own fields impose.

    Returns ``(location, version)`` pairs — ``("commands.set_input.query_for",
    "0.24.0")`` — one per field or enum value carrying a ``since``. The
    highest of them is the lowest platform release that understands the
    driver; declaring ``min_platform_version`` below it ships a driver that
    installs on releases which silently ignore part of it.

    Only what the definition *declares* is visible here. A Python driver
    that reaches for a platform API in code, or builds part of its
    DRIVER_INFO at runtime, can need a newer platform than this can see —
    the result is a floor, never a ceiling.

    ``tier`` is the driver's format, "yaml" (a ``.avcdriver``) or "python"
    (a DRIVER_INFO): ``yaml_since_values`` floors count for YAML only.
    """
    found: dict[str, tuple[int, ...]] = {}
    text: dict[str, str] = {}

    def record(location: str, version: str) -> None:
        parsed = parse_version(version)
        if parsed is None:
            return
        # min(): where several branches fit, the definition only has to be
        # valid under one of them, so the lowest floor is the honest answer.
        if location not in found or parsed < found[location]:
            found[location] = parsed
            text[location] = version

    def walk(node: object, value: object, loc: str, depth: int = 0) -> None:
        if not _sets_floors(node, depth):
            return
        if "ref" in node:
            if node.get("since"):
                record(loc, node["since"])
            walk(DEFS.get(node["ref"]), value, loc, depth + 1)
            return
        if node.get("since"):
            record(loc, node["since"])
        since_values = node.get("since_values")
        if since_values and isinstance(value, str) and value in since_values:
            record(f"{loc}: {value}", since_values[value])
        yaml_values = node.get("yaml_since_values") if tier == "yaml" else None
        if yaml_values and isinstance(value, str) and value in yaml_values:
            record(f"{loc}: {value}", yaml_values[value])
        if isinstance(value, list):
            item = node.get("items")
            for index, entry in enumerate(value):
                walk(item, entry, f"{loc}[{index}]", depth + 1)
        elif isinstance(value, dict):
            fields = node.get("fields") or {}
            extra = node.get("extra")
            for key, sub in value.items():
                where = f"{loc}.{key}" if loc else str(key)
                if key in fields:
                    # A `since_with` floor is decided by the SIBLING keys, so
                    # it is read here, where the whole entry is in hand, and
                    # recorded under its own location — the field's plain
                    # `since` is a different (lower) floor at `where`, and
                    # record() keeps the minimum per location.
                    for gate in fields[key].get("since_with") or ():
                        if all(k in value for k in gate["keys"]):
                            named = " + ".join(gate["keys"])
                            record(f"{where} with {named}", gate["version"])
                    walk(fields[key], sub, where, depth + 1)
                elif isinstance(extra, dict):
                    walk(extra, sub, where, depth + 1)
        for combinator in ("one_of", "any_of", "all_of"):
            for branch in node.get(combinator, ()):
                if combinator == "all_of" or _fits(branch, value):
                    walk(branch, value, loc, depth + 1)

    if isinstance(driver_def, dict):
        for name, value in driver_def.items():
            if name in FIELDS:
                walk(FIELDS[name], value, name)
    # Highest floor first — the caller's answer is requirements[0] — and
    # within one floor by location, so a message that lists several reads
    # forwards rather than backwards.
    ordered = sorted((loc, text[loc]) for loc in found)
    ordered.sort(key=lambda item: found[item[0]], reverse=True)
    return ordered


def _sets_floors(node: object, depth: int) -> bool:
    """Whether ``platform_requirements`` reads floors at ``node``: a node, not
    too deep, and not an enhancement. Nothing inside an enhancement sets a
    floor: the driver runs correctly on a platform that ignores the field, so
    it does on one that acts on the field but not yet on something inside it."""
    if not isinstance(node, dict) or depth > 40:
        return False
    return not node.get("enhancement_since")


def required_platform_version(driver_def: object, tier: str = "yaml") -> str | None:
    """The highest platform floor in a definition, or None if it has none."""
    requirements = platform_requirements(driver_def, tier)
    return requirements[0][1] if requirements else None


# --- the equipment model -----------------------------------------------------

# THE surface of an equipment model: the declaration a manufacturer's product
# serves at /v1/description over the equipment protocol (equipment_protocol.py),
# built into its firmware by the manufacturer SDK's tools. Two halves: what a
# product file may declare, and what the SDK's own build adds around it (an
# HTTP transport with its settings, and each command's request), which the
# platform reads past. The SDK's build refuses a product key outside the first
# half. A connect keeps both halves and leaves out any other key, naming it on
# the device page instead of copying it into the device
# (openavc/drivers/equipment.py). Every name is a FIELDS key, or a field of a
# command's entry (tests/test_equipment_surface.py).
EQUIPMENT_PRODUCT_FIELDS: tuple[str, ...] = (
    "id", "name", "manufacturer", "category", "version", "author", "source_url",
    "description", "tags", "compatible_models", "state_variables",
    "child_entity_types", "commands", "device_settings", "quick_actions", "actions",
)
EQUIPMENT_BUILD_FIELDS: tuple[str, ...] = ("transport", "config_schema")
EQUIPMENT_PRODUCT_COMMAND_FIELDS: tuple[str, ...] = (
    "label", "help", "params", "sets", "query_for", "confirm", "restarts_device_for",
)
EQUIPMENT_BUILD_COMMAND_FIELDS: tuple[str, ...] = ("method", "path")

# The equipment surface's floor: the first platform release that speaks the
# equipment protocol. A product is offered to every release from this one, so
# a model uses only what this release understands. A field newer than it joins
# the surface together with a new protocol.
EQUIPMENT_SINCE = "0.37.0"


def equipment_floor_problems(model: object) -> list[str]:
    """Each field ``model`` uses that the equipment surface's floor release
    does not understand, as a sentence naming the field and the release it
    needs. Empty for a model every equipment release reads in full."""
    floor = parse_version(EQUIPMENT_SINCE) or ()
    return [
        f"{location} needs OpenAVC {version}; a product works with every "
        f"release from {EQUIPMENT_SINCE}, so describe it without this"
        for location, version in platform_requirements(model, "python")
        if (parse_version(version) or ()) > floor
    ]


# Cross-field rules that live at the document root (JSON Schema allOf):
# a deprecated driver must name its replacement, and naming a replacement
# implies deprecation.
CROSS_FIELD_RULES: tuple[dict, ...] = (
    {
        "if": {
            "properties": {"deprecated": {"const": True}},
            "required": ["deprecated"],
        },
        "then": {"required": ["replacement_id"]},
    },
    {
        "if": {"required": ["replacement_id"]},
        "then": {
            "properties": {"deprecated": {"const": True}},
            "required": ["deprecated"],
        },
    },
)
