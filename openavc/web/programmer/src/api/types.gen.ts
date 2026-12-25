// GENERATED FILE - DO NOT EDIT.
// Rendered from the driver-contract registry (openavc/drivers/spec.py).
// Regenerate with:  python -m openavc.drivers.contract_gen
// A test compares this file against a fresh render, so hand edits fail CI.

// --- contract constant tables ---

/**
 * The characters a driver id may hold, as the inside of a regular expression's
 * character class (driverId.ts builds its checks from it).
 */
export const DRIVER_ID_CHARS = "a-z0-9_";

/**
 * The transports a YAML driver may declare, in the schema's order (the yaml
 * column of TRANSPORT_TRAITS; the Builder's Transport Type picker offers
 * them).
 */
export const YAML_TRANSPORTS = ["tcp", "serial", "udp", "http", "osc", "bridge"] as const;

/**
 * Values allowed in the transports: interchangeable list (the interchangeable
 * column of TRANSPORT_TRAITS).
 */
export const INTERCHANGEABLE_TRANSPORTS = ["tcp", "serial", "udp", "http", "osc"] as const;

/** Port kinds a bridge driver may advertise. */
export const BRIDGE_PORT_KINDS = ["serial", "ir", "relay"] as const;

/**
 * The catalog's driver categories (the Builder's labeled list in
 * driverCategories.ts must cover exactly these).
 */
export const DRIVER_CATEGORY_IDS = ["projector", "display", "switcher", "audio", "camera", "video", "streaming", "lighting", "power", "utility"] as const;

/**
 * compatible_models confidence levels, strongest first (confidenceLevels.ts
 * words and ranks them).
 */
export const CONFIDENCE_LEVELS = ["full", "partial", "untested"] as const;

/** Value types for state variables, child state variables, and device settings. */
export const VALUE_TYPES = ["string", "integer", "number", "boolean", "enum", "float"] as const;

/**
 * The types a reply mapping reads its value as: every value type but enum
 * (valueTypeTraits.ts MAPPING_TYPE_OPTIONS, the Type picker's choices, reads
 * it).
 */
export const MAPPING_TYPES = ["string", "integer", "float", "number", "boolean"] as const;

/** Types a command/action parameter may declare. */
export const PARAM_TYPES = ["string", "integer", "number", "boolean", "enum", "child_id"] as const;

/** Sources a param's options_from cascade may read its choices from. */
export const PARAM_OPTIONS_FROM_SOURCES: ReadonlySet<string> = new Set(["child_schema"]);

/** Types a config_schema field may declare. */
export const CONFIG_FIELD_TYPES = ["string", "text", "integer", "number", "float", "boolean", "enum", "table"] as const;

/**
 * Config keys a project keeps in its connections table rather than in the
 * device's config. Such a field cannot be learned_from a state variable.
 */
export const CONNECTION_FIELDS: ReadonlySet<string> = new Set(["base_url", "baudrate", "bridge", "bridge_port", "bytesize", "flow_control", "host", "parity", "password", "port", "ssl", "stopbits", "usb_serial", "username"]);

/** cloud_priority forwarding tiers. */
export const CLOUD_PRIORITIES = ["low", "high"] as const;

/**
 * The whole state variable names whose value reads *** outside the system
 * (maskedReading.ts), unless the variable says secret: false.
 */
export const MASKED_STATE_NAMES: ReadonlySet<string> = new Set(["access_key", "app_key", "bearer", "client_key", "display_key", "pin", "pre_shared_key", "psk", "session_key", "stream_key"]);

/** The words that do the same to any name holding one. */
export const MASKED_STATE_NAME_PARTS = ["password", "passwd", "passphrase", "secret", "token", "api_key", "apikey", "credential", "private", "community", "auth_key", "system_key", "lock_code"] as const;

/**
 * The color_form values that hold a whole color as text, each with orange
 * written that way. A command parameter may also declare one part of a color,
 * below.
 */
export const COLOR_TEXT_FORMS = {"code": "#FF8000", "hex": "FF8000", "rgb": "255,128,0"} as const;

/**
 * The color_form values that are one level, between the parameter's min and
 * max.
 */
export const COLOR_LEVEL_FORMS = ["red", "green", "blue", "hue", "saturation", "brightness"] as const;

/** The color_form values that are a place on the CIE 1931 chart. */
export const COLOR_CHART_FORMS = ["cie_x", "cie_y"] as const;

/**
 * The color_form values a state variable may declare: a whole color, or the
 * light's brightness.
 */
export const COLOR_READING_FORMS = ["code", "hex", "rgb", "brightness"] as const;

/** Action kinds a YAML driver may declare (setup needs a Python driver). */
export const ACTION_KINDS_YAML = ["command", "link"] as const;

/** When an action button shows, relative to connection state. */
export const ACTION_AVAILABILITIES = ["online", "offline", "always"] as const;

/** OSC argument type tags the runtime can encode. */
export const OSC_ARG_TYPES = ["f", "i", "s", "h", "d", "T", "F", "N"] as const;

/** Auth handshake types the runtime implements. */
export const AUTH_TYPES = ["telnet_login"] as const;

/** Push subscription types, in the order spec.PUSH_TYPE_KEYS lists them. */
export const PUSH_TYPES = ["multicast", "sse", "tcp_listener", "http_listener", "udp_listener"] as const;

/** Frame parsers a push: tcp_listener subscription may declare. */
export const PUSH_FRAME_PARSER_TYPES = ["struct_frame", "length_prefix", "fixed_length"] as const;

/** Frame parser types valid on the top-level frame_parser block. */
export const FRAME_PARSER_TYPES = ["length_prefix", "fixed_length"] as const;

/** Legal length_prefix header sizes. */
export const FRAME_HEADER_SIZES: ReadonlySet<number> = new Set([1, 2, 4]);

/** Legal struct_frame length-field sizes. */
export const STRUCT_LENGTH_SIZES: ReadonlySet<number> = new Set([1, 2, 4]);

/** Byte orders a length field may declare. */
export const LENGTH_ENDIANS = ["big", "little"] as const;

/** Send-side frame types. */
export const SEND_FRAME_TYPES = ["length_prefix"] as const;

/** child id_format.type values. */
export const CHILD_ID_TYPES = ["integer", "string"] as const;

/** The mutually exclusive child-roster sources. */
export const INSTANCE_SOURCES = ["count", "count_from", "ids_from", "ids"] as const;

/**
 * Who owns a declarative roster's online: the platform (assumed, the default)
 * or the device (reported).
 */
export const CHILD_PRESENCE_MODES = ["assumed", "reported"] as const;

/**
 * State keys the platform provides on every child, on top of whatever the type
 * declares. A driver never declares these and always may write them, so every
 * picker, validator and column chooser has to know they are real.
 */
export const CHILD_RESERVED_PROPS: ReadonlySet<string> = new Set(["label", "offline_detail", "offline_reason", "online"]);

/**
 * Ports a discovery port_open hint may not use (they match every web/SSH
 * host).
 */
export const DISALLOWED_OPEN_PORTS: ReadonlySet<number> = new Set([22, 80, 443, 8000, 8080, 8443, 8888]);

/**
 * The keys a discovery block may hold, in the schema's order (the discovery
 * reader refuses any other; the Builder's Discovery tab writes them in this
 * order).
 */
export const DISCOVERY_BLOCK_KEYS = ["requires", "mdns", "ssdp", "amx_ddp", "ws_discovery", "tcp_probe", "udp_probe", "python", "oui", "hostname", "port_open", "manufacturer_alias", "snmp_pen"] as const;

/** How long a tcp_probe waits for its answer when it does not say. */
export const TCP_PROBE_TIMEOUT_MS = 3000;

/** How long a udp_probe waits for its answer when it does not say. */
export const UDP_PROBE_TIMEOUT_MS = 2000;

/** The longest a discovery probe, or its then: step, may wait. */
export const MAX_PROBE_TIMEOUT_MS = 10000;

/**
 * The tcp_probe keys that mean something only over TLS: the discovery reader
 * refuses one without tls: true, and the Discovery tab drops each when TLS is
 * turned off.
 */
export const TLS_ONLY_PROBE_KEYS = ["cert_subject"] as const;

/**
 * A probe's then: step as the Discovery tab starts one. It has nothing to send
 * yet, which the server's check names until the author writes it.
 */
export const FOLLOW_UP_STEP_TEMPLATE = {"expect_silence": true, "timeout_ms": 600} as const;

/**
 * The words that mean true, trimmed and apart from case
 * (drivers/truth_words.py; conditionEval.ts readTruth reads them).
 */
export const TRUE_WORDS: ReadonlySet<string> = new Set(["enabled", "on", "true", "yes"]);

/**
 * The words that mean false, trimmed and apart from case
 * (drivers/truth_words.py; conditionEval.ts readTruth reads them).
 */
export const FALSE_WORDS: ReadonlySet<string> = new Set(["disabled", "false", "no", "off"]);

/**
 * The fewest whole seconds a command's restarts_device_for may say
 * (drivers/restart_window.py; restartWindow.ts reads it).
 */
export const RESTART_SECONDS_MIN = 1;

/**
 * The most whole seconds a command's restarts_device_for may say, and the
 * longest window the platform opens for one (drivers/restart_window.py;
 * restartWindow.ts reads it).
 */
export const RESTART_SECONDS_MAX = 600;

/**
 * The fewest times an IR code is sent: its repeat is a whole number from this
 * to IR_REPEAT_MAX (drivers/ir_code.py; the IR Codes editor reads it).
 */
export const IR_REPEAT_MIN = 1;

/**
 * The most times an IR code is sent (drivers/ir_code.py; the IR Codes editor
 * reads it).
 */
export const IR_REPEAT_MAX = 50;

/**
 * What a simulated device does when its buffer is full
 * (simulator.capacity.on_overflow), the default first.
 */
export const SIMULATOR_OVERFLOW_ACTIONS = ["discard", "silence"] as const;

/**
 * What a simulated device that serves one TCP connection at a time does when
 * another arrives (simulator.single_client).
 */
export const SINGLE_CLIENT_MODES = ["newest", "oldest", "reject"] as const;

/**
 * Seconds a simulated device waits before each reply when its simulator does
 * not say (simulator/reply_delay.py; the Builder's Response Delay reads it).
 */
export const DEFAULT_REPLY_DELAY = 0.005;

/**
 * The properties every child has whether its type declares them or not, and
 * the definition each takes when it does not, in the platform's order
 * (drivers/spec.py CHILD_RESERVED_PROP_SCHEMA). Read a child type's variables
 * through childVariables.ts, which adds these as the platform does.
 */
export const CHILD_RESERVED_PROP_SCHEMA: Readonly<Record<string, { readonly type: string; readonly label: string }>> = {
  online: {"type": "boolean", "label": "Online"},
  label: {"type": "string", "label": "Label"},
  offline_reason: {"type": "string", "label": "Fault"},
  offline_detail: {"type": "string", "label": "Fault Detail"},
};

/**
 * Each form a command or a device setting's write is sent in, with the fields
 * that choose it, in the order the runtime tries them. A field that is null,
 * false, zero, or an empty string, list or mapping chooses nothing
 * (drivers/command_form.py).
 */
export const SEND_FORMS = [
  { form: "ir", fields: ["ir"] },
  { form: "udp", fields: ["udp"] },
  { form: "osc", fields: ["address"] },
  { form: "http", fields: ["path", "method"] },
  { form: "raw", fields: ["send"] },
] as const;

/** The forms each origin of a send can take, from SEND_FORMS. */
export const SEND_FORM_ORIGINS = {
  command: ["ir", "udp", "osc", "http", "raw"],
  setting_write: ["osc", "http", "raw"],
} as const;

/**
 * What one transport is and can do: a row of TRANSPORT_TRAITS (drivers/spec.py
 * TransportTraits, where each column is explained).
 */
export interface TransportTraits {
  readonly yaml: boolean;
  readonly interchangeable: boolean;
  readonly addressed: boolean;
  readonly simulator: string | null;
  readonly byte_stream: boolean;
  readonly line_form: string | null;
  readonly request_reply: boolean;
  readonly datagram: boolean;
  readonly holds_session: boolean;
  readonly sign_in: boolean;
  readonly liveness: boolean;
  readonly silence_check: boolean;
  readonly line_gap: boolean;
  readonly delay_only: boolean;
  readonly port_open: boolean;
  readonly probe_first: boolean;
  readonly control_link_push: boolean;
}

/**
 * What each transport is and can do, one row per transport (drivers/spec.py
 * TRANSPORT_TRAITS). Ask a column through transportTraits.ts rather than
 * listing transports by hand.
 */
export const TRANSPORT_TRAITS: Readonly<Record<string, TransportTraits>> = {
  tcp: { yaml: true, interchangeable: true, addressed: true, simulator: "tcp", byte_stream: true, line_form: "raw", request_reply: false, datagram: false, holds_session: true, sign_in: true, liveness: true, silence_check: true, line_gap: true, delay_only: false, port_open: true, probe_first: false, control_link_push: true },
  serial: { yaml: true, interchangeable: true, addressed: false, simulator: "tcp", byte_stream: true, line_form: "raw", request_reply: false, datagram: false, holds_session: true, sign_in: true, liveness: true, silence_check: false, line_gap: true, delay_only: false, port_open: false, probe_first: false, control_link_push: true },
  udp: { yaml: true, interchangeable: true, addressed: true, simulator: "udp", byte_stream: false, line_form: "raw", request_reply: false, datagram: true, holds_session: false, sign_in: false, liveness: true, silence_check: true, line_gap: false, delay_only: true, port_open: false, probe_first: false, control_link_push: true },
  http: { yaml: true, interchangeable: true, addressed: true, simulator: "http", byte_stream: false, line_form: "http", request_reply: true, datagram: false, holds_session: false, sign_in: false, liveness: false, silence_check: false, line_gap: false, delay_only: true, port_open: true, probe_first: true, control_link_push: false },
  osc: { yaml: true, interchangeable: true, addressed: true, simulator: "osc", byte_stream: false, line_form: "osc", request_reply: false, datagram: true, holds_session: false, sign_in: false, liveness: true, silence_check: true, line_gap: false, delay_only: false, port_open: false, probe_first: false, control_link_push: false },
  bridge: { yaml: true, interchangeable: false, addressed: false, simulator: null, byte_stream: false, line_form: null, request_reply: false, datagram: false, holds_session: false, sign_in: false, liveness: false, silence_check: false, line_gap: false, delay_only: false, port_open: false, probe_first: false, control_link_push: false },
  ssh: { yaml: false, interchangeable: true, addressed: true, simulator: "tcp", byte_stream: true, line_form: "raw", request_reply: false, datagram: false, holds_session: true, sign_in: false, liveness: false, silence_check: false, line_gap: false, delay_only: false, port_open: false, probe_first: true, control_link_push: false },
  mqtt: { yaml: false, interchangeable: true, addressed: true, simulator: "mqtt", byte_stream: false, line_form: null, request_reply: false, datagram: false, holds_session: false, sign_in: false, liveness: false, silence_check: false, line_gap: false, delay_only: false, port_open: false, probe_first: true, control_link_push: false },
  snmp: { yaml: false, interchangeable: true, addressed: true, simulator: "snmp", byte_stream: false, line_form: null, request_reply: true, datagram: true, holds_session: false, sign_in: false, liveness: false, silence_check: false, line_gap: false, delay_only: false, port_open: false, probe_first: false, control_link_push: false },
  gpio: { yaml: false, interchangeable: true, addressed: false, simulator: "gpio", byte_stream: false, line_form: null, request_reply: false, datagram: false, holds_session: false, sign_in: false, liveness: false, silence_check: false, line_gap: false, delay_only: false, port_open: false, probe_first: false, control_link_push: false },
};

/**
 * What one value type is and how each reader treats it: a row of
 * VALUE_TYPE_TRAITS (drivers/spec.py ValueTypeTraits, where each column is
 * explained).
 */
export interface ValueTypeTraits {
  readonly numeric: boolean;
  readonly real: boolean;
  readonly zero: string | number | boolean;
  readonly osc_tag: string;
  readonly control: string;
  readonly label: string;
}

/**
 * What each value type of a state variable, a child state variable or a device
 * setting is, one row per type (drivers/spec.py VALUE_TYPE_TRAITS). Ask a
 * column through valueTypeTraits.ts rather than listing types by hand.
 */
export const VALUE_TYPE_TRAITS: Readonly<Record<string, ValueTypeTraits>> = {
  string: { numeric: false, real: false, zero: "", osc_tag: "s", control: "text", label: "String" },
  integer: { numeric: true, real: false, zero: 0, osc_tag: "i", control: "slider", label: "Integer" },
  number: { numeric: true, real: true, zero: 0.0, osc_tag: "f", control: "slider", label: "Number" },
  boolean: { numeric: false, real: false, zero: false, osc_tag: "i", control: "toggle", label: "Boolean" },
  enum: { numeric: false, real: false, zero: "", osc_tag: "s", control: "choice", label: "Enum" },
  float: { numeric: true, real: true, zero: 0.0, osc_tag: "f", control: "slider", label: "Float" },
};

/**
 * One choice a serial line setting may take: its value, the label a picker
 * shows, and the other ways it may be written.
 */
export interface SerialLineChoice {
  readonly value: string | number;
  readonly label?: string;
  readonly spellings?: readonly string[];
}

/**
 * A serial line setting: its label, the value it has when nothing is written,
 * what a refusal says it must be, and either its choices or, for the baud rate
 * (any whole number above zero), the rates a picker offers.
 */
export interface SerialLineSetting {
  readonly label: string;
  readonly default: string | number;
  readonly allowed: string;
  readonly offered?: readonly number[];
  readonly choices?: readonly SerialLineChoice[];
}

export type SerialLineKey = "baudrate" | "bytesize" | "parity" | "stopbits" | "flow_control";

/**
 * THE serial line-setting table: what each setting may be and how each way of
 * writing one reads (serialLine.ts reads it). A value written in a word or as
 * text reads as the choice it names: Even, even and E are one parity.
 */
export const SERIAL_LINE_SETTINGS: Readonly<Record<SerialLineKey, SerialLineSetting>> = {
  baudrate: {"label": "Baud rate", "default": 9600, "allowed": "a whole number, such as 9600", "offered": [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400]},
  bytesize: {"label": "Data bits", "default": 8, "allowed": "5, 6, 7 or 8", "choices": [{"value": 5}, {"value": 6}, {"value": 7}, {"value": 8}]},
  parity: {"label": "Parity", "default": "N", "allowed": "N (none), E (even), O (odd), M (mark) or S (space)", "choices": [{"value": "N", "label": "None"}, {"value": "E", "label": "Even"}, {"value": "O", "label": "Odd"}, {"value": "M", "label": "Mark"}, {"value": "S", "label": "Space"}]},
  stopbits: {"label": "Stop bits", "default": 1, "allowed": "1, 1.5 or 2", "choices": [{"value": 1}, {"value": 1.5}, {"value": 2}]},
  flow_control: {"label": "Flow control", "default": "none", "allowed": "none, hardware (RTS/CTS) or software (XON/XOFF)", "choices": [{"value": "none", "label": "None"}, {"value": "hardware", "label": "Hardware (RTS/CTS)", "spellings": ["rtscts", "rts/cts"]}, {"value": "software", "label": "Software (XON/XOFF)", "spellings": ["xonxoff", "xon/xoff"]}]},
};

// --- driver definition types ---

/**
 * One enum option: a bare wire value, or a {value, label} pair where the label
 * is shown in pickers (and read in macros) while the value goes on the wire. A
 * plain scalar means value == label.
 */
export type EnumOption = string | number | boolean | { value: string | number | boolean; label?: string };

/**
 * The long-form child_set id: which capture group (regex rules) or address
 * segment (OSC rules) holds the wire id, with an optional wire-id -> local-id
 * translation map.
 */
export type DriverChildSetIdSpec = { group?: number | string; segment?: number; map?: Record<string, string | number> };

/**
 * An extract: rule — a static literal, or a regex capture against the probe
 * response.
 */
export type DriverDiscoveryExtractRule = string | { regex: string; group?: number; [key: string]: unknown };

/**
 * A state condition: a single {key, operator, value}, or an {any:[...]} (OR) /
 * {all:[...]} (AND) group. key may use $id for the device's own id.
 */
export type DriverVisibleWhen = DriverVisibleWhenCondition | { any: DriverVisibleWhenCondition[] } | { all: DriverVisibleWhenCondition[] };

/**
 * Run only while the device's own state allows: state variable -> the value it
 * must hold, or a list of values it may hold. Every variable named must hold.
 * A variable the device has not reported yet does not hold the entry back, so
 * a first connect still reads it. Device-level state variables only; each
 * value must suit the variable's type (and enum). A response rule must set the
 * variable back, since a command's sets: is never applied at runtime. Nothing
 * is sent while the gate is shut, so nothing notices a device that goes away
 * meanwhile.
 */
export type DriverWhenState = Record<string, string | number | boolean | (string | number | boolean)[]>;

/**
 * A frame_parser block as the Builder holds it: its type and whatever keys
 * that type reads.
 */
export type DriverFrameParserShape = { type: string; [key: string]: unknown };

/**
 * A send_frame block as the Builder holds it: its type, when it names one, and
 * whatever keys that type reads.
 */
export type DriverSendFrameShape = { type?: string; [key: string]: unknown };

/** One typed OSC argument (type tag + value; see OSC_ARG_TYPES). */
export interface DriverOscArg {
  /**
   * OSC type tag: f=float32, i=int32, s=string, h=int64, d=float64, T=true,
   * F=false, N=nil.
   */
  type?: string;
  value?: unknown;
}

/** Cascade: source this param's options from a sibling param's chosen value. */
export interface ParamOptionsFrom {
  /** The sibling param whose value selects the option set. */
  param: string;
  /**
   * child_schema: offer the controls of the child picked in the sibling
   * child_id param.
   */
  source: "child_schema";
  /**
   * Offer only the controls of these types, e.g. [boolean] for a toggle. Omit
   * to offer every control.
   */
  types?: ("string" | "integer" | "number" | "boolean" | "enum" | "float")[];
  /**
   * Offer only the controls with one of these units (case ignored), e.g. [dB]
   * for a level step. Omit to offer every control.
   */
  units?: string[];
}

/**
 * Make this param's input type follow the control chosen in a sibling cascade.
 * The named param is itself an options_from child_schema cascade; this param
 * then renders as that control's type (number+range, Yes/No, etc.).
 */
export interface ParamTypeFrom {
  /**
   * The sibling options_from(child_schema) param whose chosen control supplies
   * this param's type/min/max.
   */
  param: string;
}

export interface DriverParamDef {
  /**
   * The kind of value the parameter takes. Python drivers may also declare
   * "file": a file the person picks on the device page, which the driver
   * receives as a CommandFile. A command with a file parameter runs only from
   * Send Command on the device page and from a Device Audit.
   */
  type?: string;
  /**
   * The command cannot run without this parameter. Enforced by the runtime at
   * command time for every caller and both driver formats: omitting it (or
   * passing null) is refused before the command reaches the driver, in the
   * names the Programmer shows: "Set Level: Level Value is required." A blank
   * string still counts as supplied. Leave it off for a parameter the driver
   * can do without; a value the driver should assume when the user gives none
   * is a default, not a requirement. Enforced from platform 0.24.0. Before
   * that it only drew the asterisk beside the input, and omitting one surfaced
   * as a generic "Failed to send command".
   */
  required?: boolean;
  label?: string;
  help?: string;
  /**
   * Allowed values for an enum param. Each entry is a bare wire value or a
   * {value, label} pair (label shown in the picker, value sent on the wire).
   * The runtime accepts either the label or the value from any caller and
   * normalizes to the value. List each value once: two entries are one value
   * when they are the same JSON value (1 and 1.0 are one number, true is never
   * 1, text is compared exactly).
   */
  values?: EnumOption[];
  /** For child_id type: the child_entity_types name this parameter targets. */
  child_type?: string;
  /**
   * Make this param a picker sourced from a device-relative state key. The IDE
   * reads device.<id>.<options_state> (a JSON-encoded list of strings or
   * {value,label} objects) and offers it as a dropdown. The driver publishes
   * the enumerable set as a state variable.
   */
  options_state?: string;
  /** Cascade: source this param's options from a sibling param's chosen value. */
  options_from?: ParamOptionsFrom;
  /**
   * Make this param's input type follow the control chosen in a sibling
   * cascade. The named param is itself an options_from child_schema cascade;
   * this param then renders as that control's type (number+range, Yes/No,
   * etc.).
   */
  type_from?: ParamTypeFrom;
  /**
   * Minimum for an integer/number param. Enforced by the runtime at command
   * time; the IDE also flags violations while authoring.
   */
  min?: number;
  /**
   * Maximum for an integer/number param. Enforced by the runtime at command
   * time; the IDE also flags violations while authoring.
   */
  max?: number;
  /**
   * For a number param: round the value to this many decimal places on the
   * wire (0 = whole number). An integer param always coerces to a whole
   * number, so decimals is not needed there. For fixed-width or hex output,
   * use a format spec on the placeholder instead (e.g. {level:03d},
   * {addr:02X}).
   */
  decimals?: number;
  /**
   * Unit shown beside the input when the command is run (e.g. %, ms, dB).
   * Display only: it is never sent on the wire, so the value the device
   * receives is unchanged. Use it where the number alone is ambiguous; the
   * same key on a state variable or device setting means the same thing.
   */
  unit?: string;
  /**
   * Regex a free-text value must fully match: a shape check for values that
   * can't be enumerated (IP, hostname, fixed-length ID). The runtime validates
   * it at command time; the IDE shows an inline error while authoring. Must
   * compile and avoid catastrophic backtracking.
   */
  pattern?: string;
  /**
   * For string params. Default true: leading/trailing whitespace is trimmed
   * before the value goes on the wire. Set false to pass the value through
   * verbatim, for raw payloads where edge whitespace is meaningful (typed
   * text, verbatim titles, relay bodies whose trailing terminator is part of
   * the protocol). Requires platform 0.22.0.
   */
  trim?: boolean;
  /**
   * For a string param that carries a password, PIN or key: the input is
   * masked when the command is run, the value is masked in the log and in a
   * refusal, and a value saved in a macro step or a control's action is kept
   * on this system rather than in the project (the step holds a placeholder,
   * and the driver receives the real value when the step runs). It never
   * changes the value the device receives. Only a string param takes it, since
   * a PIN or code is text: on any other type it is refused. A param named
   * password is a secret without it. The same key on a config_schema field
   * marks a secret setting.
   */
  secret?: boolean;
  default?: unknown;
  /**
   * Says this parameter is a color, or one part of one, and how the device
   * takes it. Whoever sends the command gives the color as a #RRGGBB code and
   * the platform converts it: code is "#FF8000", hex is "FF8000" and rgb is
   * "255,128,0", each on a string parameter; red, green, blue, hue, saturation
   * and brightness are one level each, placed between the parameter's min and
   * max (declare both), on an integer or number parameter; cie_x and cie_y are
   * the color's place on the CIE 1931 chart, on a number parameter. A command
   * that takes a color in parts declares one form on each part. A command that
   * takes brightness and no other part is the light's dimmer. A value that is
   * not a #RRGGBB code is sent as given. The UI Builder reads this to connect
   * a Color Picker to the light and to fill the command in. Takes effect on
   * platform 0.43.0; an older platform ignores it and still runs the driver,
   * so it does not raise min_platform_version.
   */
  color_form?: "code" | "hex" | "rgb" | "red" | "green" | "blue" | "hue" | "saturation" | "brightness" | "cie_x" | "cie_y";
  /**
   * YAML drivers, numeric types only. What one step of the device's own number
   * is worth in real units: the real value is raw × scale + offset (e.g. 0.01
   * for a fader the device reports in hundredths of a dB). Default 1. On a
   * command parameter it converts the other way before sending: raw = (value -
   * offset) / scale, rounded to a whole number. Requires platform 0.37.0.
   */
  scale?: number;
  /**
   * YAML drivers, numeric types only. Added after scale: the real value is raw
   * × scale + offset (e.g. -18 for gain the device sends as 000-060 meaning
   * -18 to +42 dB). Default 0. Declare the same scale and offset on the state
   * variable that holds the value and on the command parameter that sets it; a
   * device setting converts through its state variable. Requires platform
   * 0.37.0.
   */
  offset?: number;
  /**
   * YAML drivers only (a Python driver maps a value in its own code). Wire-
   * value translation applied after validation, before substitution: the
   * validated value is replaced by the wire value of the key it names (the key
   * it spells exactly, else one that differs only in case, else one it equals
   * as a true/false or a number). Values the map does not name pass through
   * unchanged. A boolean param matches the keys "true" and "false" in any
   * case. Most useful on child_id params whose local ids differ from the
   * protocol's channel numbers, and on a boolean the device spells as a word
   * (ON / OFF) or a digit.
   */
  map?: Record<string, string | number>;
  /** Accepted alias for help. Read either, write help. */
  description?: string;
  /**
   * For a file param: the file-name endings it takes, e.g. [".bin"] or
   * [".pem", ".crt"]. Case is ignored. The file picker offers only these, and
   * a file with any other ending is refused before it is uploaded. Omit to
   * take any file. Requires platform 0.37.2.
   */
  accept?: string[];
  /**
   * For a file param: the largest file it takes, in bytes. A larger one is
   * refused before it is uploaded. Omit for the platform limit (1 GiB).
   * Requires platform 0.37.2.
   */
  max_bytes?: number;
}

/**
 * Send this command as one UDP datagram beside the driver's main transport,
 * from a socket opened for the send and closed after it. Needs no connection,
 * so with available_offline it runs while the device is unreachable: the wake
 * a display in standby needs, or a message to a signage presentation's UDP
 * receiver. Declare payload or magic_packet, never both. The datagram is not
 * framed by command_prefix / command_suffix or send_frame; the side channel
 * speaks its own protocol.
 */
export interface DriverUdpSend {
  /**
   * Where the datagram goes. Default: the device's own host. {config}
   * placeholders are substituted.
   */
  host?: string;
  /**
   * UDP port to send to: a number, or a {config} placeholder naming a config
   * field that holds one. Required with payload; a magic_packet defaults to 9.
   */
  port?: number | string;
  /**
   * The datagram bytes. {param} and {config} placeholders and the \xHH, \r, \n
   * escapes work as in send.
   */
  payload?: string;
  /**
   * Send a Wake-on-LAN magic packet instead of a payload. Names the config
   * field holding the device's MAC address, so it can be typed in for a device
   * that has never connected; a state variable of the same name is read first
   * once the device reports one. The packet goes to the broadcast address and
   * directly to host.
   */
  magic_packet?: string;
  /**
   * Send the payload to the broadcast address (255.255.255.255) instead of
   * host. Default false. A magic packet always broadcasts as well as sending
   * to host.
   */
  broadcast?: boolean;
}

/**
 * A command must declare one of: send (TCP/serial/UDP), path/method (HTTP),
 * address (OSC), udp (a datagram beside the main transport), or ir (an IR code
 * through the bound bridge).
 */
export interface DriverCommandDef {
  label?: string;
  help?: string;
  /**
   * Raw bytes to send (TCP/serial/UDP). {param} and {config} placeholders
   * substituted at runtime.
   */
  send?: string;
  /** HTTP method (GET/POST/PUT/DELETE). Default GET. */
  method?: string;
  /** HTTP URL path. */
  path?: string;
  /** HTTP request body. Parsed as JSON when valid, otherwise sent raw. */
  body?: string;
  /** HTTP query parameters with {param} substitution. */
  query_params?: Record<string, unknown>;
  /** Per-request HTTP headers with {param} substitution. */
  headers?: Record<string, unknown>;
  /** OSC address pattern. */
  address?: string;
  /** OSC typed arguments. */
  args?: DriverOscArg[];
  /**
   * Send this command's send string exactly as written, skipping the driver's
   * command_prefix / command_suffix framing. Use it for the odd command that
   * doesn't share the common frame. Requires platform 0.23.0.
   */
  raw?: boolean;
  /** Parameter definitions, keyed by {placeholder} name. */
  params?: Record<string, DriverParamDef>;
  /**
   * Declared state effect: the state variables this command sets on the
   * device, e.g. {power: true} or {master_volume: "{level}"}. A "{param}"
   * value takes that command parameter's value; anything else is a literal.
   * The auto-generated simulator applies these instead of guessing from the
   * command name; keys must name declared state variables. On a command with
   * exactly one child_id parameter, a key may instead name a state variable of
   * that parameter's child type, and the effect then applies to the addressed
   * child. Requires platform 0.24.0.
   */
  sets?: Record<string, string | number | boolean>;
  /**
   * Declares this command as a status query: the device answers it by
   * reporting the named state variable. The auto-generated simulator replies
   * with that variable's current value instead of inferring one from the
   * command name. Must name a declared state variable; on a command with
   * exactly one child_id parameter it may instead name a state variable of
   * that parameter's child type. Requires platform 0.24.0.
   */
  query_for?: string;
  /**
   * YAML drivers only. Queries sent once this command has gone out, each as
   * its own message, so its new value is read straight away instead of at the
   * next poll: for a device whose answer to a set carries no value (an
   * acknowledgement such as "OK"), that never reports a client's own change
   * back to it, or whose document asks for each reply before the next message.
   * A query or a list of them. A command name runs that command with this
   * one's values for its parameters, so each parameter it declares has to be a
   * parameter of this command too. Anything else is sent the way a poll query
   * is: on tcp, serial and udp a raw protocol string (send_frame applies,
   * command_prefix / command_suffix do not), on HTTP a request line (METHOD
   * /path body, a bare path a GET), on OSC an address sent with no arguments;
   * {param} placeholders take this command's parameters as it sent them (after
   * map: and scale) and config fields. true reads back from the command
   * itself: on OSC its own address with no arguments, on HTTP a GET of its own
   * path (without its query_params or body). The queries go out after the
   * command's write (on HTTP, after its response) and are spaced like poll
   * lines; a device that needs each reply before the next message declares
   * inter_command_delay, which spaces them from the command too. None go out
   * while polling.when_state holds the poll. A query already waiting to go out
   * is not queued twice, so a slider dragged through many values is still read
   * back after its last one. Keep the poll that reads these values: it is what
   * reads them on a platform that ignores read_back. Not on a udp: or ir:
   * command. Takes effect on platform 0.39.0; an older platform ignores it and
   * still runs the driver, so it does not raise min_platform_version.
   */
  read_back?: boolean | string | string[];
  /**
   * Let this command run while the device is offline (no live connection).
   * Default false: the platform blocks commands to a disconnected device. Set
   * true only for a command whose handler needs no connection. The canonical
   * case is a Wake-on-LAN power_on that sends a magic packet instead of
   * talking to the device over its (dead) control link. Param validation still
   * runs; the driver's handler must not assume a live transport. When such a
   * command is promoted to a Quick Action button, the button stays available
   * regardless of connection state. Requires platform 0.24.0.
   */
  available_offline?: boolean;
  /** Requires platform 0.34.0. */
  udp?: DriverUdpSend;
  /** Requires platform 0.42.0. */
  ir?: { pronto: string; repeat?: number };
  /**
   * Seconds this command takes the device's control channel away for, because
   * sending it restarts the device. The mirror of available_offline: that one
   * says a command works while the device is away, this one says a command
   * MAKES it go away. While the window is open the platform reports the device
   * as restarting rather than as a fault: no offline_reason is published, so
   * nothing counts it as an error or alerts on it, and the panel says it is
   * coming back instead of telling somebody to check the network. The window
   * ends the moment the device reconnects, when the seconds run out, or
   * immediately if a fault appears that a person has to fix (a rejected login,
   * an untrusted certificate). Set it only from a MEASURED window on real
   * hardware, round up, and leave it unset when the control channel survives
   * the command: a device that stays reachable in standby, or a projector that
   * reports a warming state, needs nothing here. Requires platform 0.34.0.
   */
  restarts_device_for?: number;
  /**
   * The command that wakes the device, when sending THIS command puts it to
   * sleep and takes it off the network until then (a display whose standby
   * closes its control port, a computer told to shut down or sleep). After
   * this command runs and the device drops, the platform reports it as asleep
   * rather than as a fault: device.<id>.asleep is true, no offline_reason is
   * published (nothing counts it as an error or alerts on it), the device page
   * and the panel say "Asleep. <wake command> wakes it.", and panel controls
   * that send the wake command stay live while the rest grey out. The named
   * command must exist, set available_offline: true (it has to work with the
   * device off the network, a Wake-on-LAN power_on for example) and declare
   * restarts_device_for with the MEASURED seconds the device takes to come
   * back, because after it is sent the device that has not returned in that
   * time reads as the real fault. A device still connected 15 minutes after
   * this command did not go to sleep, and a later drop is a fault. Leave it
   * unset when the control channel stays up in standby. Takes effect on
   * platform 0.39.0; an older platform ignores it and still runs the driver,
   * so it does not raise min_platform_version.
   */
  sleeps_device?: string;
  /**
   * Ask before sending this command by hand. true for a generic question, or
   * the sentence to ask, written like help (e.g. "Erases every preset and
   * returns the unit to DHCP."). A person sending it from the device page, the
   * Driver Builder's Live Test or a device audit is asked first, and a Quick
   * Action button for it asks too unless the action sets its own confirm.
   * Macros, triggers and panel buttons send it without asking. Declare it on a
   * command that erases or resets the device. Requires platform 0.36.0.
   */
  confirm?: boolean | string;
  /**
   * Python drivers only. The command hands a file back, such as a
   * configuration backup: the handler returns a DeviceFile, and the device
   * page offers it as a download. Like a command with a file param, it runs
   * only from Send Command on the device page and from a Device Audit.
   * Requires platform 0.37.2.
   */
  returns_file?: boolean;
}

export interface DriverResponseMapping {
  /** Regex capture group index (1-based; 0 is the whole match). */
  group?: number;
  /**
   * json: true rules only: the JSON field to read (dot path allowed), the
   * mappings-list form of a set: value. The Driver Builder writes this form
   * when a rule maps one field to two state variables.
   */
  key?: string;
  /** State variable to update. */
  state?: string;
  /** Coercion applied to the captured value. */
  type?: string;
  /**
   * Lookup table translating raw captured values to friendly values. A reply
   * names the key it spells exactly, else one that differs only in case, else
   * one it equals as a true/false or a number (a JSON true names the key
   * "true"); a reply that names no key is read as it came. Quote every key,
   * and every value where the variable holds text or an enum choice: YAML
   * reads bare digits as a number and a bare on or off as a true/false.
   */
  map?: Record<string, unknown>;
  value?: unknown;
  /** OSC argument index (for OSC responses). */
  arg?: number;
  /**
   * Optional. The matched value is treated as a JSON string: it is parsed and
   * this dot-separated path is walked (object keys and integer list indices,
   * e.g. "data" or "data.name" or "data.0") to the value used before
   * mapping/coercion. A path landing on an array or object yields its length
   * (so a boolean type becomes "is non-empty?" and an integer type becomes the
   * count). Omit for today's positional/raw behavior. Common for OSC devices
   * whose replies carry the value inside a JSON string (e.g. QLab's /reply ...
   * {"data": ...}).
   */
  json_path?: string;
  /**
   * json: true rules only. Instead of storing the value at key, store whether
   * it holds this one: membership for an array (a warnings list of flag names
   * becomes one boolean per flag), a key for an object, a substring for a
   * string, equality otherwise. Pair with a boolean state variable. Also
   * accepted inside a set: value spec ({key, contains}) and a json child_set
   * state spec. Requires platform 0.34.0.
   */
  contains?: string | number | boolean;
}

/**
 * Routes a matched response into one child's state. Regex rules: id is a
 * capture ref ($1), a literal, or {group, map}; state values are capture refs
 * or literals. OSC rules (platform 0.23.0+): id is {segment: N} (0-based index
 * into the /-split address) or a literal; state values are {arg: N}
 * positional-argument specs or literals. json: true rules (platform 0.34.0+):
 * id must be a literal (a JSON body carries no capture to route on, so one
 * entry per child), and state values are JSON paths into the body, the same
 * strings a json set: takes, plain or as {key, type, map}. Values coerce by
 * the child property's declared type.
 */
export interface DriverChildSetEntry {
  /** A declared child_entity_types name. */
  type: string;
  /**
   * A capture ref ($1, regex rules), {segment: N} (OSC rules), a literal child
   * id (the only form a json: true rule takes), or the map long form to
   * translate a wire id (0-based channels, ST codes) to the local child id.
   */
  id: string | number | DriverChildSetIdSpec;
  /**
   * Child property -> capture ref or literal (regex rules); {arg: N[, map,
   * type]}, {value: ...}, or literal (OSC rules); a JSON path, or {key[, type,
   * map]}, (json: true rules).
   */
  state: Record<string, unknown>;
}

/**
 * Spreads a list in one matched reply across many children of one type: a
 * matrix that answers every tie or every mute in one line. The rule's capture
 * `group` holds the list; `element` is the regex for one item of it. With
 * `separator` the list is split on it, each item trimmed and matched whole,
 * and an item that does not match still takes its place in the order; without
 * one, `element` is found again and again along the list (items written side
 * by side). Each item names its child either by its place in the list
 * (counting from `start`) or by a capture of its own (`id`). `state` reads the
 * item's own captures. A one-item list is a list too, so this rule also reads
 * the device's answer about a single child in the same shape. An id the roster
 * does not hold is skipped.
 */
export interface DriverChildListEntry {
  /** A declared child_entity_types name. */
  type: string;
  /** Which capture of the rule's match holds the list. Default 1. */
  group?: number | string;
  /**
   * Regex for one item of the list. Its captures are what id and state refer
   * to ($1 is the item's first capture, not the rule's).
   */
  element: string;
  /**
   * Text between items (a comma, a space). Leave it out when the items are
   * written side by side.
   */
  separator?: string;
  /**
   * The item's capture holding the child id ($1, $2, ...), or {group, map} to
   * translate a wire id to the local child id. Leave it out to name children
   * by their place in the list.
   */
  id?: string | DriverChildSetIdSpec;
  /**
   * By place in the list: the first item's child id, as a number or as a
   * capture of the rule's match ($2) when the reply says where it starts.
   * Default 1. Not used with id.
   */
  start?: number | string;
  /**
   * Child property -> the item's capture ($1), a literal, or {group, map,
   * type} to translate the captured text.
   */
  state: Record<string, unknown>;
}

/**
 * A response must declare match (regex), address (OSC), or json: true (JSON-
 * body).
 */
export interface DriverResponseDef {
  /**
   * When true, the whole reply body is parsed as a JSON object and every
   * set/mappings key is read from it. Unlike regex responses, all json rules
   * are applied to a body (not just the first match), so one JSON reply can
   * populate many state variables. In this mode a set value is the JSON field
   * to read (a string key, dot path allowed) or a {key, type, map, contains}
   * object, not a capture ref; contains stores whether the array, object or
   * string at key holds the given value (platform 0.34.0).
   */
  json?: boolean;
  /**
   * Regex matched against incoming text. Capture groups extract values. A
   * {config_field} placeholder (format spec allowed, as {set_id:02d}) puts in
   * the device's setting as literal text, never as regex.
   */
  match?: string;
  /** OSC address pattern (must start with /). Supports fnmatch wildcards. */
  address?: string;
  /**
   * Shorthand mapping state variables to values. For regex responses, values
   * are capture groups ("$1") or static values. For a json: true response,
   * values are JSON field names (dot path allowed) or {key, type, map,
   * contains} specs. Not read on an OSC rule (address), nor on a json: true
   * rule that has mappings: write the values in mappings there.
   */
  set?: Record<string, unknown>;
  /** Verbose mapping form, supporting type coercion and value maps. */
  mappings?: DriverResponseMapping[];
  /**
   * Route a matched response into child-entity state. Works on regex responses
   * (captures), OSC address rules (address segments + positional args; the OSC
   * form needs platform 0.23.0) and json: true rules (a literal id per entry,
   * values read by JSON path; needs platform 0.34.0). May coexist with
   * set/mappings on the same entry. Requires platform 0.22.0. Alongside
   * "json", requires platform 0.34.0.
   */
  child_set?: DriverChildSetEntry[];
  /**
   * Regex rules only. Spread a list in one reply across many children (every
   * output's tie in one line). Takes the place of child_set on the rule (a
   * rule has one or the other); set/mappings may sit beside it. Requires
   * platform 0.37.0.
   */
  child_list?: DriverChildListEntry;
  /**
   * Optional. Writes this rule at most once per this many seconds. The first
   * matching frame applies at once; frames inside the window are held, and the
   * newest one is written when the window lapses (unless something else
   * changed that value first), so the last value of a burst always lands. For
   * high-rate push telemetry such as level meters or a talker position; do not
   * throttle ordinary replies or state-change notices. Works on regex, json,
   * and OSC rules, with a window per routed child. Requires platform 0.23.0.
   */
  throttle?: number;
  /**
   * Apply this rule only while this state condition holds. For a device that
   * keeps reporting a table which is only in effect in one of its modes: an
   * HDMI matrix with an extracted-audio matrix reports its audio assignments
   * whether or not the ports are taking from them, so without a gate the
   * platform publishes a routed source that is not what anybody can hear.
   * Evaluated against the state store at the moment the frame arrives, so the
   * mode has to be a state variable this driver reads. Poll it, or the gate is
   * stuck at whatever it was on connect. A rule that does not apply is skipped
   * whole, leaving the value it would have written untouched rather than
   * clearing it. Works on regex, json and OSC rules; the condition shape is
   * the one visible_when uses. Requires platform 0.32.0.
   */
  only_when?: DriverVisibleWhen;
  /**
   * json: true rules only. Apply this rule only to bodies carrying the named
   * JSON key (or every key in the list). Scopes a rule when different
   * endpoints on one device reuse a field name with different meanings.
   * Requires platform 0.23.0.
   */
  require?: string | string[];
  /**
   * Regex rules only, and only on a driver that has json: true rules. Keep
   * this rule eligible after a json rule has read the same body. Normally the
   * first json rule to resolve a key consumes the frame and no regex rule sees
   * it, which is right while the json rules read everything the body carries;
   * set this on the one rule that reads something they do not (an error field
   * arriving alongside the values, say). Eligibility is all it changes: the
   * rule still matches, gates and throttles exactly as it would have, and
   * rules that do not declare it still stop at a json rule. Default false.
   * Requires platform 0.34.0.
   */
  after_json?: boolean;
  /**
   * Regex rules only. Queries sent as soon as this rule has applied, for a
   * device that announces a change without saying what changed ("a tie was
   * made at the front panel"): the driver reads the values again at once
   * instead of at the next poll. Entries take the forms polling.queries takes:
   * a query string or command name, {send, when, when_state, query_for}, or
   * {each_child, send} for one query per registered child. In an entry that is
   * not each_child, {child_id} is the id of the child this rule's child_set
   * writes, and query_for names one of that child type's variables. The
   * queries are paced like poll lines, and none go out while
   * polling.when_state holds the poll. A match that arrives while this rule's
   * queries are going out, or within 2 seconds of the last one, sends nothing
   * more (counted per child the rule writes), so a reply that matches this
   * rule again is not asked twice; the next poll reads anything that changes
   * inside that time. A frame a throttle holds sends nothing. Keep the poll
   * that reads these values: it is what reads them on a platform that ignores
   * then_query. Takes effect on platform 0.38.0; an older platform ignores it
   * and still runs the driver, so it does not raise min_platform_version.
   */
  then_query?: (string | DriverEachChildQuery | DriverQueryEntry)[];
}

/**
 * Per-child query template: expands to one query per registered child of the
 * named type, substituting {child_id} with the unpadded local ID. Requires
 * platform 0.22.0.
 */
export interface DriverEachChildQuery {
  /** A declared child_entity_types name (must have an instances: roster). */
  each_child: string;
  /**
   * Query template; must contain {child_id} (a format spec like {child_id:02d}
   * zero-pads; requires platform 0.23.0).
   */
  send: string;
  /**
   * Config field gating this entry: it runs only while that field is truthy.
   * Must name a field declared in config_schema / default_config. Requires
   * platform 0.23.0.
   */
  when?: string;
  when_state?: DriverWhenState;
  /**
   * State variable each reply reports, from the child type's state_variables,
   * or a property every child has (online, label, offline_reason,
   * offline_detail; one the type does not declare needs min_platform_version
   * 0.43.0). Lets the auto-generated simulator answer the query from that
   * child's own state instead of leaving it unmodeled. Requires platform
   * 0.24.0.
   */
  query_for?: string;
  /**
   * Send one query per this many children instead of one per child, for a
   * device whose list read answers a page of children starting at the one
   * asked for (16 outputs a read). {child_id} is the first child of each page:
   * with a roster of 1-32 and page_size 16 the query goes out for 1 and 17.
   * Pair it with a child_list response rule. Requires platform 0.37.0.
   */
  page_size?: number;
}

/**
 * A plain query in mapping form so it can carry extra semantics a bare string
 * cannot: when: gates it on a config field (arm a chatty subscription behind
 * an integrator checkbox), when_state: gates it on the device's own state
 * (leave a unit in standby), and query_for: names the state variable the reply
 * reports so the auto-generated simulator answers it without name-guessing. At
 * least one of the three must be present: a mapping with only send: is just a
 * string query written the long way.
 */
export interface DriverQueryEntry {
  /**
   * Query sent as authored: a raw protocol string on tcp/serial, a command
   * name or path on http/udp.
   */
  send: string;
  /**
   * Config field gating this entry. Must name a field declared in
   * config_schema / default_config. Requires platform 0.23.0.
   */
  when?: string;
  when_state?: DriverWhenState;
  /**
   * State variable the device reports in answer to this query. Must name a
   * declared state variable, or <child_type>.<variable> for a list read that a
   * child_list rule spreads across every child (the simulator then answers
   * with every child in the list). Requires platform 0.24.0.
   */
  query_for?: string;
}

/**
 * An OSC on_connect item that carries typed arguments — a bring-up message
 * that isn't a bare subscription address. when: gates it on a config field
 * like the other entry shapes.
 */
export interface DriverOscConnectItem {
  address: string;
  args?: DriverOscArg[];
  /**
   * Config field gating this entry: it runs only while that field is truthy.
   * Must name a field declared in config_schema / default_config. Requires
   * platform 0.23.0.
   */
  when?: string;
  when_state?: DriverWhenState;
}

export interface DriverVisibleWhenCondition {
  /** State key compared against. May contain $id (replaced with the device id). */
  key: string;
  /**
   * Comparison operator. Default eq. Value "equal" requires platform 0.43.0.
   * Value "greater_or_equal" requires platform 0.43.0. Value "greater_than"
   * requires platform 0.43.0. Value "less_or_equal" requires platform 0.43.0.
   * Value "less_than" requires platform 0.43.0. Value "not_equal" requires
   * platform 0.43.0.
   */
  operator?: "eq" | "ne" | "gt" | "lt" | "gte" | "lte" | "truthy" | "falsy" | "equals" | "not_equals" | "==" | "!=" | ">" | "<" | ">=" | "<=" | "equal" | "not_equal" | "greater_than" | "less_than" | "greater_or_equal" | "less_or_equal";
  /** Value to compare against (not needed for truthy/falsy). */
  value?: unknown;
}

/**
 * A promoted action. kind:"command" must resolve to a declared command (the
 * command field, or the id).
 */
export interface DriverActionDef {
  /** Unique action id within the driver. */
  id: string;
  /**
   * 'command' promotes a declared command (runs online via send_command).
   * 'link' opens a URL (e.g. the device's web interface) in a new tab, client-
   * side. Offline-capable 'setup' provisioning wizards require a Python driver
   * with a run_setup_action() handler. Value "link" requires platform 0.24.0.
   */
  kind?: "command" | "link";
  /** Button label. Defaults to the promoted command's label, else the id. */
  label?: string;
  /** lucide icon name (kebab-case), e.g. power, shield, search, radar. */
  icon?: string;
  /**
   * Confirm before running. true for a generic prompt, or a custom message
   * string.
   */
  confirm?: boolean | string;
  /**
   * When the button shows. online (default) hides while offline; offline shows
   * only while offline; always ignores connection state.
   */
  availability?: "online" | "offline" | "always";
  /** kind:"command" only: the command id to send. Defaults to the action id. */
  command?: string;
  /**
   * kind:"link" only: the URL to open. Supports {host}/{port}/{config_key}
   * substitution from the device config. Defaults to https://{host}.
   */
  url?: string;
  /**
   * Input dialog fields. For kind:"command", defaults to the promoted
   * command's params. Setup actions may receive a CommandFile from a file
   * picker from platform 0.41.0.
   */
  params?: Record<string, DriverParamDef>;
  /** Show the action only while this condition holds. */
  visible_when?: DriverVisibleWhen;
}

export interface DriverDiscoveryMdnsFingerprint {
  service: string;
  txt?: Record<string, unknown>;
  /**
   * A regex the service instance's name must hold a match for, searched
   * without regard to case. For a maker that announces one service type for a
   * whole line and puts the model in the instance name (TesiraForte03117051):
   * each driver claims the type for the names it controls, and a name no
   * driver's pattern matches identifies nothing. Discovery reads it from
   * platform 0.42.1; it does not raise min_platform_version.
   */
  instance_pattern?: string;
  cross_vendor?: boolean;
}

export interface DriverDiscoverySsdpFingerprint {
  device_type: string;
  cross_vendor?: boolean;
  /**
   * Discovery reads it from platform 0.23.0; it does not raise
   * min_platform_version.
   */
  model?: string;
  /**
   * Discovery reads it from platform 0.23.0; it does not raise
   * min_platform_version.
   */
  manufacturer?: string;
  /**
   * Discovery reads it from platform 0.23.0; it does not raise
   * min_platform_version.
   */
  friendly_name?: string;
}

export interface DriverDiscoveryAmxDdpFingerprint {
  make: string;
  model_pattern?: string;
  cross_vendor?: boolean;
}

/**
 * A WS-Discovery type the device answers a Probe for, which a scan asks for on
 * UDP 3702 (ONVIF cameras and encoders: NetworkVideoTransmitter in
 * http://www.onvif.org/ver10/network/wsdl). The device's answer is matched on
 * the type's local name, whatever prefix it writes. The manufacturer, hardware
 * and name filters are matched case-insensitively against the device's
 * onvif://www.onvif.org/<category>/<value> scopes.
 */
export interface DriverDiscoveryWsDiscoveryFingerprint {
  /** The type's local name, without a prefix (NetworkVideoTransmitter). */
  type: string;
  /** The type's namespace (http://www.onvif.org/ver10/network/wsdl). */
  namespace: string;
  manufacturer?: string;
  hardware?: string;
  name?: string;
  cross_vendor?: boolean;
}

/**
 * A tcp_probe / udp_probe declaration. tls, cert_subject and then apply to TCP
 * probes only, reply_port to UDP probes only; UDP probes must declare a send
 * payload and exactly one matcher.
 */
export interface DriverDiscoveryProbe {
  port: number;
  send_hex?: string;
  send_ascii?: string;
  expect?: string;
  expect_regex?: string;
  expect_hex?: string;
  cross_vendor?: boolean;
  /**
   * Wrap the connection in TLS (no cert verification) before send/read, for an
   * HTTPS-only device. Default false. tcp_probe only. Discovery reads it from
   * platform 0.15.0; an older release refuses a YAML driver that uses it, so
   * it raises the driver's min_platform_version.
   */
  tls?: boolean;
  /**
   * Regex matched against the peer TLS certificate's subject (RFC4514 string +
   * SAN DNS names) to identify a device by its self-signed cert's own name,
   * e.g. 'CN=DM-NVX-'. Requires tls: true. A probe with only cert_subject (no
   * send/expect) matches on the cert alone; `extract` rules also run against
   * the subject. Discovery reads it from platform 0.24.0; it does not raise
   * min_platform_version.
   */
  cert_subject?: string;
  /**
   * Answer the device's Telnet option negotiation by refusing every option it
   * offers (DONT to a WILL, WONT to a DO), the way a raw control client does,
   * for a device that holds back its banner until each offer is answered. The
   * match reads what the device said with the negotiation left out. To ask
   * something after the banner, use then:. Default false. tcp_probe only.
   * Discovery reads it from platform 0.42.1; it does not raise
   * min_platform_version.
   */
  telnet?: boolean;
  timeout_ms?: number;
  extract?: Record<string, DriverDiscoveryExtractRule>;
  extract_manufacturer?: string;
  /**
   * A second exchange on the same connection, run only after the first one
   * matched. Exists for identification by ABSENCE: where one model's parameter
   * set is a strict subset of a bigger sibling's, nothing the small one
   * answers is unique to it, and the only discriminator is a question the BIG
   * one answers and the small one does not. Declare send_ascii/send_hex plus
   * either expect_silence: true (this device must NOT answer) or a matcher
   * (expect / expect_regex / expect_hex) for a second positive step. tcp_probe
   * only -- a UDP probe has no connection to reuse. Optional timeout_ms; a
   * silence step spends the whole window proving the negative, so keep it
   * short. Discovery reads it from platform 0.32.0; it does not raise
   * min_platform_version.
   */
  then?: { send_ascii?: string; send_hex?: string; expect_silence?: boolean; expect?: string; expect_regex?: string; expect_hex?: string; timeout_ms?: number };
  /**
   * The port the answer comes back on, for a device that answers by broadcast
   * to a fixed port rather than to the port the probe was sent from. The scan
   * listens there before sending, on every network this computer is on, and
   * keeps only answers from the networks it scanned. Omit it when the device
   * answers the sender, as most do. Discovery reads it from platform 0.37.2;
   * it does not raise min_platform_version.
   */
  reply_port?: number;
}

export interface DriverDiscoveryPython {
  file: string;
  cross_vendor?: boolean;
}

/**
 * Discovery fingerprints and hints. Unknown keys are rejected by the platform
 * and the catalog validator. Discovery reads it from platform 0.11.0; it does
 * not raise min_platform_version.
 */
export interface DriverDiscoveryConfig {
  /**
   * The platform version whose discovery reader understands this block: an
   * older platform skips the block and still runs the driver. Write it when
   * the block uses a key added after the driver's min_platform_version (each
   * key's description names its release). The driver catalog refuses such a
   * block without it, and a YAML driver that writes it with a
   * min_platform_version older than the release that first reads the key,
   * which an older platform refuses. Discovery reads it from platform 0.23.0;
   * it does not raise min_platform_version.
   */
  requires?: string;
  mdns?: string | DriverDiscoveryMdnsFingerprint | (string | DriverDiscoveryMdnsFingerprint)[];
  ssdp?: string | DriverDiscoverySsdpFingerprint | (string | DriverDiscoverySsdpFingerprint)[];
  amx_ddp?: DriverDiscoveryAmxDdpFingerprint | DriverDiscoveryAmxDdpFingerprint[];
  /**
   * Discovery reads it from platform 0.42.1; it does not raise
   * min_platform_version.
   */
  ws_discovery?: DriverDiscoveryWsDiscoveryFingerprint | DriverDiscoveryWsDiscoveryFingerprint[];
  tcp_probe?: DriverDiscoveryProbe;
  udp_probe?: DriverDiscoveryProbe;
  python?: string | DriverDiscoveryPython;
  /**
   * MAC OUI prefixes (vendor) used as a soft hint: three octets (00:0e:dd), or
   * a maker's IEEE MA-M or MA-S block as 7 or 9 hex digits (18:66:96:1).
   */
  oui?: string[];
  /** Hostname regex patterns used as a soft hint. */
  hostname?: string[];
  /** Open-port hints. Generic admin/web/SSH ports are disallowed. */
  port_open?: number[];
  /** Vendor-string aliases matched against discovered banners/TXT records. */
  manufacturer_alias?: string[];
  /** SNMP private enterprise number. */
  snmp_pen?: number;
}

export interface DriverDeviceSettingWrite {
  /** TCP/serial write string. {value} and config placeholders substituted. */
  send?: string;
  /** HTTP method. Default POST. */
  method?: string;
  path?: string;
  body?: string;
  /**
   * HTTP query parameters, {value} and config placeholders substituted. Each
   * value is encoded for the web address, so a name like "Room #2" arrives as
   * written. Requires platform 0.41.0.
   */
  query_params?: Record<string, unknown>;
  headers?: Record<string, unknown>;
  /** OSC address. */
  address?: string;
  args?: DriverOscArg[];
}

/**
 * type, label, help, and default are expected by the IDE; the runtime enforces
 * only the write definition.
 */
export interface DriverDeviceSettingDef {
  type?: string;
  label?: string;
  help?: string;
  /**
   * State variable providing the current value. Left out or empty, the setting
   * key.
   */
  state_key?: string;
  default?: unknown;
  /**
   * Prompt for this setting when adding the device to a project. Default
   * false.
   */
  setup?: boolean;
  /** Generate a non-clashing default (appends device ID). Default false. */
  unique?: boolean;
  /**
   * For a setting that is a login, such as an admin PIN: the Programmer masks
   * its value and its input, the value is masked in the log once written, and
   * it is never queued for a device that is offline (it is entered on the
   * device's page once the device is online). The cloud assistant never writes
   * one. A setting named password is a secret without it. Give it no default.
   * Takes effect on platform 0.42.0; an older platform ignores it and still
   * runs the driver, so it does not raise min_platform_version.
   */
  secret?: boolean;
  /**
   * Allowed values for an enum setting. Each entry is a bare wire value or a
   * {value, label} pair (label shown in the editor, value written to the
   * device). A write that resolves to nothing in the set is rejected. List
   * each value once: two entries are one value when they are the same JSON
   * value (1 and 1.0 are one number, true is never 1, text is compared
   * exactly).
   */
  values?: EnumOption[];
  min?: number;
  max?: number;
  regex?: string;
  /**
   * YAML drivers. The device's own word for each setting value, e.g. {"true":
   * "ON", "false": "OFF"} for a device that writes a flag as ON / OFF. The
   * value chosen in the editor is replaced by the word of the key it names
   * (the key it spells exactly, else one that differs only in case, else one
   * it equals as a true/false or a number) before it is substituted as
   * {value}; a value that names no key is written as it is, through its state
   * variable's conversion. Keys are setting values: true and false on a
   * boolean setting, the declared values on an enum. Quote every key and word,
   * since YAML reads a bare true, on or yes as a boolean. The simulator maps
   * the word back to the setting value. Requires platform 0.37.0.
   */
  map?: Record<string, string | number>;
  write?: DriverDeviceSettingWrite;
}

export interface DriverSimulatorDef {
  /**
   * Push state changes to connected drivers, matching real device feedback
   * behavior.
   */
  push_state?: boolean;
  /** Override initial state values. */
  initial_state?: Record<string, unknown>;
  /** Response delays in seconds, e.g. {command_response: 0.05}. */
  delays?: Record<string, unknown>;
  /** Named error behaviors selectable in the simulator UI. */
  error_modes?: Record<string, unknown>;
  /**
   * The controls the Simulator UI draws on this device's page, in place of the
   * ones it builds from the state variables.
   */
  controls?: Array<Record<string, unknown>>;
  state_machines?: Record<string, Record<string, unknown>>;
  command_handlers?: Array<Record<string, unknown>>;
  /**
   * Unsolicited messages emitted on state change, keyed by state variable. An
   * escape typed in one (\x02) is the byte it names, as in a command's send;
   * an event-stream or HTTP callback message is sent as written.
   */
  notifications?: Record<string, unknown>;
  /**
   * How much the device can take in at once, for the simulator's Capacity
   * setting. Off until it is switched on for a device in the Simulator UI;
   * then the simulated device holds rx_buffer bytes it has not read yet, takes
   * one message every process_ms, and loses what arrives while it is full.
   * Lets a driver that sends faster than the device reads fail in the
   * simulator the way it fails on the device. Declare the numbers the
   * manufacturer documents; a driver that declares nothing gets the
   * simulator's own. Requires platform 0.37.0.
   */
  capacity?: { rx_buffer: number; process_ms: number; on_overflow?: "discard" | "silence" };
  /**
   * For a device that serves one TCP control connection at a time: what it
   * does when another connection arrives. newest: the new connection takes
   * over, and the one already open stops being answered without being closed.
   * oldest: the connection already open keeps the device, and the new one is
   * held open and never answered. reject: the new one is closed at once. The
   * simulated device behaves this way from the start, and the Simulator UI can
   * change it per device. Lets a driver fail in the simulator the way it fails
   * on the device when something else connects to it (a scan, a connection
   * test, a second controller). Leave it out for a device that answers every
   * connection. Takes effect on platform 0.38.0; an older platform ignores it
   * and still runs the driver, so it does not raise min_platform_version.
   */
  single_client?: "newest" | "oldest" | "reject";
}

export interface DriverStateVarDef {
  type?: string;
  /** Human-readable label. Required for top-level state variables. */
  label: string;
  help?: string;
  /**
   * Allowed values for enum type, at least one. Each is a bare value or a
   * {value, label} pair. List each value once: two entries are one value when
   * they are the same JSON value (1 and 1.0 are one number, true is never 1,
   * text is compared exactly).
   */
  values?: EnumOption[];
  min?: number;
  max?: number;
  /**
   * Value resolution for numeric types (e.g. 0.5 for a half-dB fader). Fills a
   * matched control's Step in the UI Builder.
   */
  step?: number;
  /**
   * Unit for numeric values (e.g. dB, Hz, %). Fills a matched control's Unit
   * in the UI Builder; without it the UI falls back to parsing a trailing
   * "(dB)" from the label.
   */
  unit?: string;
  /**
   * Marks a variable an integrator would bind a panel control to (a fader
   * level, a mute). The UI Builder's value picker lists flagged variables
   * first. Ordering only: unflagged variables stay pickable.
   */
  control?: boolean;
  default?: unknown;
  cloud_priority?: "low" | "high";
  /**
   * Says this variable holds a light's color, and how it is written: code is
   * "#FF8000", hex is "FF8000" and rgb is "255,128,0", on a string variable;
   * or that it holds the light's brightness (brightness), on an integer or
   * number variable with min and max. The UI Builder reads this to connect a
   * Color Picker to the light. Takes effect on platform 0.43.0; an older
   * platform ignores it and still runs the driver, so it does not raise
   * min_platform_version.
   */
  color_form?: "code" | "hex" | "rgb" | "brightness";
  /**
   * Only false. Says this value is not a login or a key although its name
   * reads like one: the device's own id for a preset (a token), an access mode
   * (private). OpenAVC Cloud, the AI assistant, a problem report, a device
   * audit and the log show a value named like a credential (a token, a
   * password, a session key) as ***, and show this one as it is. Leave it out
   * for a value that does sign in to something. Takes effect on platform
   * 0.43.0; an older platform ignores it and still runs the driver, so it does
   * not raise min_platform_version.
   */
  secret?: boolean;
  /**
   * YAML drivers, numeric types only. What one step of the device's own number
   * is worth in real units: the real value is raw × scale + offset (e.g. 0.01
   * for a fader the device reports in hundredths of a dB). Default 1. On a
   * command parameter it converts the other way before sending: raw = (value -
   * offset) / scale, rounded to a whole number. Requires platform 0.37.0.
   */
  scale?: number;
  /**
   * YAML drivers, numeric types only. Added after scale: the real value is raw
   * × scale + offset (e.g. -18 for gain the device sends as 000-060 meaning
   * -18 to +42 dB). Default 0. Declare the same scale and offset on the state
   * variable that holds the value and on the command parameter that sets it; a
   * device setting converts through its state variable. Requires platform
   * 0.37.0.
   */
  offset?: number;
  /**
   * YAML drivers, numeric types only. Values the device sends to mean it has
   * no reading (e.g. [255] for an unknown battery temperature): the state
   * variable is set to empty instead. A number matches by value (255 matches
   * 0255); a string matches exactly. A response rule's map: is applied first.
   * Requires platform 0.37.0.
   */
  unknown?: (number | string)[];
}

/**
 * Child state variable. Same shape as device state variables, but label is not
 * required (the platform injects online, label, offline_reason and
 * offline_detail automatically). Declaring one of those four is allowed and
 * keeps your definition; the rest are still added.
 */
export interface DriverChildStateVarDef {
  type?: string;
  label?: string;
  help?: string;
  /**
   * Allowed values for enum type, at least one. Each is a bare value or a
   * {value, label} pair. List each value once: two entries are one value when
   * they are the same JSON value (1 and 1.0 are one number, true is never 1,
   * text is compared exactly).
   */
  values?: EnumOption[];
  min?: number;
  max?: number;
  /**
   * Value resolution for numeric types (e.g. 0.5 for a half-dB fader). Fills a
   * matched control's Step in the UI Builder.
   */
  step?: number;
  /**
   * Unit for numeric values (e.g. dB, Hz, %). Fills a matched control's Unit
   * in the UI Builder's range-match prompt.
   */
  unit?: string;
  /**
   * Marks a settable control (not a read-only mirror or metadata). The UI
   * Builder's value picker lists flagged fields first; an options_from:
   * child_schema cascade offers only them (every field when a child marks none
   * either way).
   */
  control?: boolean;
  default?: unknown;
  cloud_priority?: "low" | "high";
  /**
   * Says this variable holds a light's color, and how it is written: code is
   * "#FF8000", hex is "FF8000" and rgb is "255,128,0", on a string variable;
   * or that it holds the light's brightness (brightness), on an integer or
   * number variable with min and max. The UI Builder reads this to connect a
   * Color Picker to the light. Takes effect on platform 0.43.0; an older
   * platform ignores it and still runs the driver, so it does not raise
   * min_platform_version.
   */
  color_form?: "code" | "hex" | "rgb" | "brightness";
  /**
   * Only false. Says this value is not a login or a key although its name
   * reads like one: the device's own id for a preset (a token), an access mode
   * (private). OpenAVC Cloud, the AI assistant, a problem report, a device
   * audit and the log show a value named like a credential (a token, a
   * password, a session key) as ***, and show this one as it is. Leave it out
   * for a value that does sign in to something. Takes effect on platform
   * 0.43.0; an older platform ignores it and still runs the driver, so it does
   * not raise min_platform_version.
   */
  secret?: boolean;
  /**
   * YAML drivers, numeric types only. What one step of the device's own number
   * is worth in real units: the real value is raw × scale + offset (e.g. 0.01
   * for a fader the device reports in hundredths of a dB). Default 1. On a
   * command parameter it converts the other way before sending: raw = (value -
   * offset) / scale, rounded to a whole number. Requires platform 0.37.0.
   */
  scale?: number;
  /**
   * YAML drivers, numeric types only. Added after scale: the real value is raw
   * × scale + offset (e.g. -18 for gain the device sends as 000-060 meaning
   * -18 to +42 dB). Default 0. Declare the same scale and offset on the state
   * variable that holds the value and on the command parameter that sets it; a
   * device setting converts through its state variable. Requires platform
   * 0.37.0.
   */
  offset?: number;
  /**
   * YAML drivers, numeric types only. Values the device sends to mean it has
   * no reading (e.g. [255] for an unknown battery temperature): the state
   * variable is set to empty instead. A number matches by value (255 matches
   * 0255); a string matches exactly. A response rule's map: is applied first.
   * Requires platform 0.37.0.
   */
  unknown?: (number | string)[];
}

export interface DriverChildIdFormat {
  /**
   * Local child id type. min/max/pad_width apply to integer ids; string ids
   * pair with an instances ids_from roster (letter-addressed matrix outputs)
   * or a literal ids list (main buses st/m; platform 0.23.0+).
   */
  type?: "integer" | "string";
  min?: number;
  max?: number;
  pad_width?: number;
  /**
   * String ids only: maximum id length the runtime accepts at register_child
   * time. Default 128.
   */
  max_length?: number;
}

/**
 * Declarative roster. Makes the child type real at runtime for YAML drivers.
 * Exactly one of count (fixed IDs 1..N), count_from (an integer config field),
 * ids_from (a comma-separated config field; sparse IDs), or ids (a literal
 * fixed list; requires platform 0.23.0). Beside count_from only, an optional
 * count_from_state names a device-reported state var (e.g. num_outputs) the
 * roster follows once connected, with the count_from field as the offline
 * fallback. Children register on connect, reconcile as a want-set (also
 * whenever count_from_state changes), and back the per-device Refresh from
 * Device button.
 */
export interface DriverChildInstances {
  /** Fixed roster: registers integer IDs 1..count. */
  count?: number;
  /**
   * Name of an integer config field (config_schema / default_config) holding
   * the count, so one driver can cover different frame sizes.
   */
  count_from?: string;
  /**
   * Name of a device-reported integer state variable (e.g. num_outputs) the
   * roster follows once the device reports it, auto-sizing the roster to the
   * hardware. Optional companion to count_from only, which stays the offline
   * fallback used before the device answers (a non-positive/absent value falls
   * back to count_from); count, ids and ids_from fix the roster, so beside
   * them it is refused. Requires platform 0.23.0.
   */
  count_from_state?: string;
  /**
   * Name of a comma-separated config field listing the IDs (e.g. "1,2,4"), for
   * sparse or installer-chosen rosters.
   */
  ids_from?: string;
  /**
   * Literal fixed roster (e.g. [st, m]), for protocol-fixed string or sparse-
   * integer IDs that no config field should have to carry. Requires platform
   * 0.23.0.
   */
  ids?: (string | number)[];
  /**
   * Initial label template; {id} substitutes the local ID. A user-set project
   * label always wins.
   */
  label?: string;
  /**
   * Who owns each child's `online`. assumed (default) = every id is real
   * hardware, so the platform holds them online while the device is reachable.
   * reported = the ids are SLOTS that may be empty (AT-LINK extension
   * positions, card-cage slots); the platform registers them offline with
   * reason not_fitted and only the driver's own responses put one in service.
   * Pick reported when the roster's steady state on a bare unit is blank.
   * Requires platform 0.33.0.
   */
  presence?: "assumed" | "reported";
}

export interface DriverChildEntityType {
  label?: string;
  label_plural?: string;
  id_format?: DriverChildIdFormat;
  state_variables?: Record<string, DriverChildStateVarDef>;
  summary_fields?: string[];
  label_field?: string;
  /**
   * Mark a type whose children each carry their own control set, discovered at
   * connect time rather than declared here (a DSP's user-built components, a
   * hub's attached devices). Only a driver that registers children in code can
   * populate one: register_child(..., schema=...) refuses a per-child schema
   * unless the type declares this, and the {source: child_schema} param picker
   * reads those schemas. A declarative roster has nothing to attach a schema
   * to, so leave it off for YAML drivers.
   */
  dynamic?: boolean;
  /** Requires platform 0.22.0. */
  instances?: DriverChildInstances;
}

/**
 * Help text shown in the Add Device dialog and available to the AI assistant.
 * overview + setup are required; connection is optional.
 */
export interface DriverHelpDef {
  overview?: string;
  setup?: string;
  /**
   * Optional short troubleshooting hint shown on the device's offline banner
   * when it can't connect (e.g. a remote-access setting that must be enabled
   * on the device first).
   */
  connection?: string;
}

export interface DriverCompatibleModelsEntry {
  manufacturer: string;
  models: string[];
  confidence: "full" | "partial" | "untested";
  notes?: string | null;
}

/**
 * Telnet-style login handshake. Only valid on tcp/serial transports (it reads
 * a raw byte stream); declaring it on udp/http/osc is rejected at load time.
 * username_prompt and password_prompt are required. All four regexes are
 * checked for catastrophic backtracking since they run on raw pre-auth device
 * bytes. Requires platform 0.9.0.
 */
export interface DriverAuthDef {
  /** Handshake type. Only telnet_login is implemented and accepted. */
  type?: string;
  /** Regex matched against the device's username prompt. Required. */
  username_prompt?: string;
  /** Regex matched against the device's password prompt. Required. */
  password_prompt?: string;
  /** Optional regex indicating successful login. */
  success_pattern?: string;
  /** Optional regex indicating rejected login. */
  failure_pattern?: string;
  /** Config field holding the username. Default "username". */
  username_field?: string;
  /** Config field holding the password. Default "password". */
  password_field?: string;
  /** Skip the handshake when the username config is empty. Default true. */
  skip_if_empty?: boolean;
  /**
   * Set true when the device does not always ask for a sign-in: a unit that
   * asks for its password over the network and not on its serial port, or one
   * that may have no password set. The driver signs in when username_prompt
   * comes; when it has not come within timeout_seconds, the connection carries
   * on with nothing typed, and what the device sent meanwhile goes through the
   * response rules. Default false: a prompt that never comes fails the
   * connection. Takes effect on platform 0.43.0; an older platform ignores it
   * and still runs the driver, so it does not raise min_platform_version.
   */
  prompt_optional?: boolean;
  /** Per-stage handshake timeout in seconds; must be more than 0. Default 10. */
  timeout_seconds?: number;
  /** Line ending appended to credentials. Default "\r\n". */
  line_ending?: string;
}

/**
 * How an sse stream's device session is named and ended. At least one of
 * header or event+key. Every (re)open of the stream is a new session: the
 * platform reads the id, runs the push block's register command(s) with
 * {push_session} bound to it, and withdraws the token when the stream ends.
 * Requires platform 0.34.0.
 */
export interface DriverPushSessionDef {
  /**
   * Response header on the stream's 200 reply that carries the session id
   * (e.g. Content-Location). Read first; the opening event is the fallback.
   */
  header?: string;
  /**
   * Event type (the SSE `event:` field) the device sends first to name the
   * session (e.g. open). Its data is read for `key` and never fed to the
   * response rules.
   */
  event?: string;
  /**
   * JSON key in the opening event's data that carries the session id (e.g.
   * sessionUUID). Requires `event`.
   */
  key?: string;
  /**
   * Optional regex applied to the header value and the event value: the id is
   * the first capture group, or the whole match when the pattern has no group.
   * Use it when the device carries the id inside a path (a Content-Location of
   * /api/ssc/state/subscriptions/{uuid}). Without it the whole value is the
   * id.
   */
  pattern?: string;
  /**
   * Event type the device sends when it ends the session (e.g. close, before a
   * reboot or a password change). The stream drops the connection and reopens
   * at once -- a new session, registered again -- instead of holding a dead
   * one until the idle timeout. Never fed to the response rules.
   */
  close_event?: string;
}

/**
 * One register entry in dict form: the command, an optional `when` config
 * field gating it, and an optional `each_child` child type fanning it out per
 * registered child.
 */
export interface DriverPushRegisterEntry {
  /** The command to run. Must be declared in commands. */
  command: string;
  /**
   * Config field (config_schema / default_config / config_derived) that must
   * be truthy for this entry to run -- the same opt-in gate polling queries
   * take.
   */
  when?: string;
  /**
   * Child type: run the command once per registered child, its local id passed
   * as the command's child_id parameter for that type (the command must
   * declare one).
   */
  each_child?: string;
}

/**
 * Device-initiated push notifications arriving on a channel the platform opens
 * (not the established control connection). type: multicast joins the device's
 * notification group; incoming datagrams feed the driver's responses rules
 * (split on the driver delimiter first) and are accepted only from the
 * device's own address. type: sse holds GET path(s) open on the driver's own
 * HTTP session with Accept: text/event-stream; each event's data block feeds
 * the responses rules whole (pair with json: true rules for JSON payloads). An
 * sse stream the device treats as a session it names (a Content-Location
 * header, an opening event) declares a session block: the platform reads the
 * id, runs the register command(s) against it ({push_session} substitutes the
 * id into their paths and bodies) on every (re)open, reopens the stream when
 * the device sends the close event, and runs unregister on a graceful
 * disconnect. type: tcp_listener opens a local TCP port the device dials back
 * to after a registration command carrying {listener_port} tells it where;
 * frames are parsed by the declared frame_parser, split on the driver
 * delimiter, and accepted only from the device's own address. In every shape
 * the subscription starts before on_connect (and any register command) runs,
 * and stops on disconnect; a dropped SSE stream reconnects with exponential
 * backoff. type: http_listener accepts the device's own HTTP POSTs (webhooks)
 * on a callback path the platform assigns per device. Send the URL to the
 * device from an on_connect registration command, where the token
 * {push_callback_url} substitutes it into command bodies, paths, and headers;
 * request bodies feed the responses rules whole and are accepted only from the
 * device's own address. type: udp_listener opens a local UDP port the device
 * sends packets to, at an address and port set on the device itself (an SNMP
 * agent's trap destination): the port is shared by every device that sends to
 * it, each datagram feeds the responses rules (split on the driver delimiter
 * first) and is accepted only from the device's own address. Requires platform
 * 0.23.0.
 */
export interface DriverPushDef {
  /**
   * Push channel kind. multicast = UDP group listen; sse = Server-Sent Events
   * stream on the HTTP transport; tcp_listener = local port the device dials
   * back to; http_listener = the device POSTs to a callback URL OpenAVC
   * assigns (no other keys; use {push_callback_url} in the registration
   * command); udp_listener = local UDP port the device sends packets to (set
   * on the device; nothing registers). Value "udp_listener" requires platform
   * 0.40.0.
   */
  type?: string;
  /**
   * multicast only: IPv4 multicast group (224.0.0.0 - 239.255.255.255) as a
   * literal, or a {config_field} template naming a declared
   * config_schema/default_config field (use a template when the device's
   * notification target is user-configurable).
   */
  group?: string;
  /**
   * multicast: UDP port (1-65535) as an integer literal, or a {config_field}
   * template string. tcp_listener: local inbound TCP port (0-65535, 0 = OS-
   * assigned) or a {config_field} template. udp_listener: local inbound UDP
   * port (1-65535), the one the device is set to send to, or a {config_field}
   * template.
   */
  port?: number | string;
  /**
   * sse only: event-stream URL path on the device (literal starting with /, or
   * a {config_field} template) - or a list of paths for devices that stream
   * each resource separately.
   */
  path?: string | string[];
  /**
   * sse only, optional: seconds of stream silence (keepalives included) before
   * the connection is presumed dead and reopened. Set above the device's
   * keepalive interval; omit to wait indefinitely.
   */
  idle_timeout?: number;
  /**
   * tcp_listener only, optional: framing for the pushed frames (struct_frame /
   * length_prefix / fixed_length) - the dial-back channel is its own byte
   * stream, independent of the control transport's framing. Omit to dispatch
   * raw reads.
   */
  frame_parser?: DriverFrameParserShape | null;
  /**
   * tcp_listener and sse, optional: the command(s) that register with the
   * device -- for a dial-back listener the command that tells the device where
   * to dial (reference {listener_port} in its path/send string), for an sse
   * session the command(s) that subscribe the session to resources (reference
   * {push_session}). One command name, or a list whose entries are a name or
   * {command, when, each_child}: `when` names a config field the entry needs
   * truthy (an integrator's opt-in switch, e.g. a meter feed), `each_child`
   * names a child type the command runs once per registered child of, passing
   * the child's local id as the command's child_id parameter. Runs after the
   * listener opens or the session is named, and again on every reconnect or
   * reopen. A failed entry is logged and polling carries on. The list form and
   * the dict entries need platform 0.34.0.
   */
  register?: string | (string | DriverPushRegisterEntry)[];
  /**
   * tcp_listener and sse, optional: name of the command that cancels the
   * registration (for an sse session, the one that ends it -- {push_session}
   * substitutes). Runs best-effort on graceful disconnect, freeing the
   * device's receiver slot or session.
   */
  unregister?: string;
  /**
   * sse only, optional: the stream is a session the device names. Declare
   * where the id comes from (a response header, an opening event's JSON key,
   * or both) and which event ends it. The id is exposed to the register /
   * unregister commands as {push_session}. Needs a single path. Requires
   * platform 0.34.0.
   */
  session?: DriverPushSessionDef;
}

/**
 * Dead-link watchdog: send a probe every `interval` seconds and await a reply;
 * after `max_failures` consecutive silent probes the platform drops the
 * connection with a typed no_response fault and reconnects. Only valid on
 * tcp/serial/udp/osc transports (rejected at load time on http, where polling
 * already awaits every response, and on bridge, which owns no transport). Any
 * inbound data during the wait window counts as alive unless `expect` narrows
 * it. Needed for connectionless transports (UDP/OSC, where fire-and-forget
 * polls never notice silence) and push-mostly TCP (no FIN when the device
 * vanishes). Requires platform 0.22.0.
 */
export interface DriverLivenessDef {
  /**
   * Probe payload. Same conventions as polling queries: a raw protocol string
   * with escape processing and {config} substitution (terminator included) for
   * tcp/serial/udp, or an OSC address on osc. Ask something the device answers
   * however it is set up (a status, version or keep-alive query), never an
   * address the integrator configured (a zone, preset, object or first table
   * row): a wrong setting would then drop a working device on every probe, and
   * reconnecting never fixes a setting.
   */
  send?: string;
  /**
   * OSC only: arguments sent with the probe address (same shape as command
   * args).
   */
  args?: unknown[];
  /**
   * Optional regex; only inbound data matching it satisfies the probe. Without
   * it, any inbound data counts. Any answer proves the link is up, so match
   * the device's error reply to the probe as well as the good one, with the
   * whitespace and case the protocol allows. Checked for catastrophic
   * backtracking.
   */
  expect?: string;
  /** Seconds between probes. Default 30. */
  interval?: number;
  /** Seconds to await a qualifying reply. Default 5. */
  timeout?: number;
  /** Consecutive misses before the connection is dropped. Default 2. */
  max_failures?: number;
}

/**
 * One independently routable thing. Every key the block declares can be
 * overridden here, for a device whose planes do not all route the same way.
 */
export interface DriverRoutingPlane {
  /**
   * What to call this plane where somebody picks between them ("Video",
   * "Extracted Audio", "RS-232"). Defaults to the routed property's own label.
   */
  label?: string;
  /**
   * The property reporting what is currently routed here, the one a crosspoint
   * lights from. A state variable of the destination child type, or of the
   * device itself when there is no destination child. This is the one field a
   * plane cannot leave out: without it a Matrix can switch and can never show.
   */
  route_property: string;
  /** Overrides the block's destination child type for this plane. */
  destination_child_type?: string;
  /** Overrides the block's source child type for this plane. */
  source_child_type?: string;
  /**
   * Overrides the block's routing command for this plane. Needed wherever each
   * plane has its own (route_video / route_audio / route_usb).
   */
  command?: string;
  /** Overrides the block's destination parameter for this plane. */
  destination_param?: string;
  /** Overrides the block's source parameter for this plane. */
  source_param?: string;
  /**
   * Fixed extra parameters that select THIS plane, sent with every route on
   * it: a decoder whose one command carries signal: VIDEO / AUDIO / IR, or an
   * encoder whose one command carries stream: usb. This is what a plane name
   * alone cannot supply, and a required parameter left unfilled is a command
   * the device refuses. A plane with params sends them in place of the routing
   * block's params; one without sends the block's.
   */
  params?: Record<string, unknown>;
}

/**
 * Optional. Says where this driver's routing lives, so a Matrix control can be
 * set up from the device instead of typed from the manual. Purely additive: a
 * driver that declares nothing is read by the same inference as before, and
 * nothing about how the driver RUNS changes. This is answered when somebody
 * draws a panel. Declare it when the guess is wrong or incomplete: a routing
 * command that needs a fixed extra parameter the property name cannot supply
 * (a signal/stream selector), a device that routes itself and has no
 * destination child at all, or a driver carrying properties that merely read
 * like routing (a clip indicator, a priority mode). Declaring it REPLACES the
 * guess: these planes are the planes, in this order. Requires platform 0.27.0.
 */
export interface DriverRoutingDef {
  /**
   * Default child type holding the things routed TO, in the driver's own words
   * (output, decoder, rx, window, zone, or input on an audio processor whose
   * channels each select a source). Must name a declared child_entity_type.
   * Omit it when the device IS the destination: an AVoIP endpoint that routes
   * its own display has no destination child, and its matrix has one row.
   */
  destination_child_type?: string;
  /**
   * Default child type enumerating the things routed FROM (input, encoder,
   * tx). Must name a declared child_entity_type. Omit it when the sources come
   * from the routing command's own parameter values or its declared range,
   * which is where they are read from otherwise.
   */
  source_child_type?: string;
  /**
   * Default command that performs a route. Must name a declared command. Omit
   * it only when every plane names its own.
   */
  command?: string;
  /**
   * Which parameter of that command takes the destination. Optional: without
   * it the parameter is worked out from the command, which is right for
   * anything named output/zone/decoder or typed to the destination child type.
   * Say it when the name is unusual, and leave it out entirely when the
   * command addresses the device itself and takes no destination.
   */
  destination_param?: string;
  /**
   * Which parameter of that command takes the source. Optional in the same way
   * as destination_param.
   */
  source_param?: string;
  /**
   * Fixed extra parameters sent with every route on every plane that has no
   * params of its own, on top of the source and destination. Each must be a
   * parameter of that plane's command and neither end of its route. Rarely
   * needed at this level. A signal or stream selector belongs on the plane
   * that selects it.
   */
  params?: Record<string, unknown>;
  /**
   * The independent things this device routes, in the order they should be
   * offered. Usually one. A decoder that routes video, audio, IR, RS-232, USB
   * and CEC independently declares six, because each is a separate Matrix
   * control watching a different property. One destination with six planes is
   * not one destination.
   */
  planes: DriverRoutingPlane[];
}

export interface DriverBridgePortDef {
  /** Port id referenced by a downstream device's bridge_port (e.g. "serial:1"). */
  id: string;
  /**
   * Port kind. A serial port vends a transparent TCP pass-through; an ir port
   * sends each code through the bridge at send time. A relay port can be
   * declared, but no device connects through one yet.
   */
  kind: "serial" | "ir" | "relay";
  /**
   * For serial ports: the TCP port on the bridge host that transparently pipes
   * this serial line (e.g. 4999).
   */
  passthrough_port?: number;
  /** Human-readable port label shown in the connection picker. */
  label?: string;
}

/**
 * Optional. Declares this driver as a bridge: a device that exposes typed
 * ports other devices connect through (e.g. a serial-to-Ethernet or IR
 * bridge). The port declaration is valid in YAML, but the runtime behind a
 * port needs a Python driver: pushing serial line settings to the hardware
 * (prepare_bridge_port), and emitting/learning IR (bridge_emit /
 * bridge_learn_*) for ir ports.
 */
export interface DriverBridgeDef {
  /** The typed ports this bridge advertises. */
  ports: DriverBridgePortDef[];
}

/** A full driver definition — the .avcdriver document as the Builder edits it. */
export interface DriverDefinition {
  /** Unique driver identifier. Lowercase alphanumeric with underscores. */
  id: string;
  /** Human-readable display name. */
  name: string;
  /**
   * Manufacturer name. Must exist in manufacturers.json for catalog
   * submission.
   */
  manufacturer?: string;
  /** Driver category. One of the ten catalog categories. */
  category?: string;
  /** Semantic version, e.g. 1.0.0. */
  version?: string;
  /** Driver author. */
  author?: string;
  /**
   * Transport the driver uses to reach the device. Use "bridge" for a device
   * that has no address of its own and emits through a live bridge instance
   * (an IR device on an emitter port); it opens no socket and routes commands
   * via the bridge. A Python driver uses "gpio" for the digital inputs and
   * outputs of the computer OpenAVC runs on (Linux only).
   */
  transport: string;
  /**
   * Optional. Transports this driver can use interchangeably (e.g. ["tcp",
   * "serial"] for a text protocol whose command/response strings are byte-
   * identical over the network or a serial line). The per-device connection
   * picks the actual transport; listing "serial" makes the device offerable
   * over a direct serial port or through a bridge. Opt-in: only declare it
   * when the strings really are identical across the listed media.
   */
  transports?: string[];
  /**
   * Optional. Declares this driver as a bridge: a device that exposes typed
   * ports other devices connect through (e.g. a serial-to-Ethernet or IR
   * bridge). The port declaration is valid in YAML, but the runtime behind a
   * port needs a Python driver: pushing serial line settings to the hardware
   * (prepare_bridge_port), and emitting/learning IR (bridge_emit /
   * bridge_learn_*) for ir ports.
   */
  bridge?: DriverBridgeDef;
  /** Brief description of what the driver controls. */
  description?: string;
  /**
   * Protocol reference or product documentation URL. Must start with http://
   * or https://.
   */
  source_url?: string;
  /**
   * Message delimiter. Default "\r". Use "\r\n" for CRLF. Escape sequences \r,
   * \n and \xHH are interpreted. In a driver file, write a byte above 7F in
   * single quotes: in double quotes YAML makes it a character, which is sent
   * as two bytes.
   */
  delimiter?: string;
  /**
   * Opt-in constant string prepended to every command's send string (a fixed
   * packet header). Set it once instead of repeating it on each command. Byte-
   * stream transports only (tcp/serial/udp); never applied to OSC or HTTP.
   * Supports the same escape sequences and {config} substitution as send. A
   * command can opt out with raw: true. Requires platform 0.23.0.
   */
  command_prefix?: string;
  /**
   * Opt-in constant string appended to every command's send string (its
   * terminator). Set it once so you don't type \r on each command. Byte-stream
   * transports only (tcp/serial/udp). Supports the same escape sequences and
   * {config} substitution as send. A command can opt out with raw: true.
   * Requires platform 0.23.0.
   */
  command_suffix?: string;
  /**
   * Built-in generic devices only. When true, the device page shows a no-code
   * Commands & Responses editor that stores commands/responses/state_variables
   * in the device config and merges them into this driver at runtime.
   * Community drivers ship their commands and responses in the driver file and
   * should not set this.
   */
  inline_protocol?: boolean;
  /**
   * Marks this as an IR code-set device (a device controlled by an infrared
   * remote through an IR bridge). When true, the device page shows the IR
   * Codes editor (learn / paste Pronto / type sendir / database search / test
   * emit) and each code in the ir_codes map becomes a device command that
   * emits through the bound bridge's IR port. A build-your-own IR device
   * authors codes per-device; a community IR driver ships its code-set in
   * default_config.ir_codes. Codes are stored as vendor-neutral Pronto hex
   * plus a per-command repeat. Use transport "bridge" with this. Requires
   * platform 0.22.0.
   */
  ir_codes?: boolean;
  /** TCP/UDP ports the device listens on (catalog metadata only). */
  ports?: number[];
  /**
   * Protocol names this driver speaks, e.g. ["pjlink"]. Helps discovery match
   * devices to drivers.
   */
  protocols?: string[];
  /**
   * Set by the community catalog from the driver's files: true for every YAML
   * driver, and for a Python driver whose <driver>_sim.py beside it simulates
   * its id. A value written in the driver file is not used.
   */
  simulated?: boolean;
  /** True once the driver has been validated against real hardware. */
  verified?: boolean;
  /**
   * Controls the 'Open Web UI' button. Leave unset for auto-detect: the
   * platform finds a reachable web URL (HTTP devices from config, others from
   * a port probe / discovery scan) and adds the button on its own. true forces
   * it on (opens https://{host}); a string forces it on with that URL template
   * (e.g. "http://{host}:8080") with {host}/{port}/{config_key} substitution;
   * false forces it off. Requires platform 0.24.0.
   */
  web_ui?: boolean | string;
  /**
   * Minimum OpenAVC version required. Blocks install on older platforms
   * missing a needed feature. A release (0.40.0), or a pre-release of one
   * (0.40.0-rc1), which is older than its release: a 0.40.0-rc1 system does
   * not meet a 0.40.0 floor.
   */
  min_platform_version?: string | null;
  /** Search/browse tags. Lowercase, hyphen-separated, alphanumeric. */
  tags?: string[];
  help?: DriverHelpDef;
  /** True if this driver is superseded. Requires replacement_id. */
  deprecated?: boolean;
  /**
   * ID of the driver that replaces this one. Only valid when deprecated is
   * true.
   */
  replacement_id?: string;
  /** Specific device models this driver supports, with confidence levels. */
  compatible_models?: DriverCompatibleModelsEntry[];
  /**
   * Default values for config fields (e.g. host, port, poll_interval,
   * inter_command_delay).
   */
  default_config?: { ir_codes?: Record<string, { label?: string; pronto: string; repeat?: number }>; [key: string]: unknown };
  /**
   * Computed config values, each a template substituted from other config
   * fields, e.g. {"ws": "/workspace/{workspace_id}"}. If any {field} the
   * template references is empty or missing, the derived value is "", so an
   * optional prefixed address segment simply disappears. Computed once when
   * the device connects and visible to every command address, on_connect
   * entry, response, and poll query (just like a real config field). Lets one
   * friendly field (e.g. a workspace id) drive both a bare and a prefixed
   * address form without conditional logic in every command.
   */
  config_derived?: Record<string, string>;
  /**
   * Per-device connection settings shown in the Add Device dialog. Keyed by
   * config field name.
   */
  config_schema?: Record<string, unknown>;
  /**
   * Configurable values that live on the device hardware (polled + writable).
   * Keyed by setting name.
   */
  device_settings?: Record<string, DriverDeviceSettingDef>;
  /**
   * Read-only state properties this driver exposes. Keyed by state variable
   * name.
   */
  state_variables?: Record<string, DriverStateVarDef>;
  /**
   * Sub-units this device manages (encoders, decoders, zones, presets). Keyed
   * by child type name.
   */
  child_entity_types?: Record<string, DriverChildEntityType>;
  /** Commands this driver can send. Keyed by command name. */
  commands?: Record<string, DriverCommandDef>;
  /**
   * Command ids promoted to one-click Quick Action buttons at the top of the
   * device view. Sugar for actions of kind "command". Each id must name a
   * declared command.
   */
  quick_actions?: string[];
  /**
   * Driver-declared actions promoted to buttons in the device view.
   * kind:"command" promotes a declared command (runs online); kind:"setup" is
   * an offline-capable provisioning wizard handled by the driver's
   * run_setup_action().
   */
  actions?: DriverActionDef[];
  /**
   * Patterns for parsing device replies. Regex/OSC rules are checked in order
   * and the first match wins; a json: true rule parses the whole JSON body and
   * applies all of its field mappings, so a multi-field JSON reply fully
   * populates.
   */
  responses?: DriverResponseDef[];
  /**
   * Commands sent immediately after connect, before polling. Strings for
   * TCP/serial/UDP, and on HTTP request lines (METHOD /path body, a bare path
   * a GET); {address, args} mappings for OSC (args carry typed OSC values for
   * a value-setting bring-up message); {each_child, send} templates expand to
   * one query per registered child. Any mapping entry may add when:
   * <config_field> to run only while that field is on, or when_state: to run
   * only while the device's state allows (a reconnect to a unit in standby
   * leaves it there), and a {send} entry may add query_for: <state_var> to
   * name the state variable its reply reports.
   */
  on_connect?: (string | DriverEachChildQuery | DriverQueryEntry | DriverOscConnectItem | Record<string, unknown>)[];
  /**
   * Periodic status query configuration. NOTE: a polling.interval key is inert
   * and rejected by the catalog validator; set the cadence via
   * default_config.poll_interval instead.
   */
  polling?: { queries?: (string | DriverEachChildQuery | DriverQueryEntry)[]; when_state?: DriverWhenState };
  auth?: DriverAuthDef;
  liveness?: DriverLivenessDef;
  push?: DriverPushDef;
  /**
   * Framing for the control transport's inbound byte stream. Top level accepts
   * length_prefix / fixed_length only; struct_frame is push-only
   * (push.frame_parser, for tcp_listener dial-back frames).
   */
  frame_parser?: DriverFrameParserShape | null;
  send_frame?: DriverSendFrameShape | null;
  simulator?: DriverSimulatorDef;
  discovery?: DriverDiscoveryConfig;
  routing?: DriverRoutingDef;
  /**
   * Where the file lives on disk — set by the list endpoint, not authored.
   * builtin ships with the platform (read-only; use Customize a Copy); user
   * lives in driver_repo. Absent on an unsaved draft.
   */
  source?: "builtin" | "user";
}
