/** The Driver Builder's choice lists for the driver contract's vocabularies.
 *  Each is its generated table in types.gen.ts (from drivers/spec.py), in the
 *  table's order, under a label. A label map is typed by its table, so a
 *  member the contract adds fails the build until it has a label here, and
 *  no editor writes the choices out itself. A sentinel an editor offers
 *  beside them ("none", "default") stays in that editor. No React. */

import {
  CHILD_ID_TYPES,
  CHILD_PRESENCE_MODES,
  CLOUD_PRIORITIES,
  CONFIG_FIELD_TYPES,
  FRAME_PARSER_TYPES,
  INSTANCE_SOURCES,
  LENGTH_ENDIANS,
  OSC_ARG_TYPES,
  PUSH_FRAME_PARSER_TYPES,
  PUSH_TYPES,
  SIMULATOR_OVERFLOW_ACTIONS,
  SINGLE_CLIENT_MODES,
  YAML_TRANSPORTS,
} from "../../api/types";

/** One choice: the value written to the driver file, and what it is called. */
export interface Choice<T extends string | number = string> {
  value: T;
  label: string;
}

const choicesOf = <T extends string>(
  values: readonly T[],
  labels: Readonly<Record<T, string>>,
): readonly Choice<T>[] => values.map((value) => ({ value, label: labels[value] }));

/** A driver's transport (YAML_TRANSPORTS: the yaml column of TRANSPORT_TRAITS). */
export const TRANSPORT_CHOICES = choicesOf(YAML_TRANSPORTS, {
  tcp: "TCP",
  serial: "Serial",
  udp: "UDP",
  http: "HTTP / REST API",
  osc: "OSC (Open Sound Control)",
  bridge: "Bridge (no address of its own)",
});

/** A config_schema field's type. A table's columns are not edited here, so
 *  the editor shows a loaded table field's type beside these instead. */
export type AuthoredConfigFieldType = Exclude<(typeof CONFIG_FIELD_TYPES)[number], "table">;
export const CONFIG_FIELD_TYPE_CHOICES = choicesOf(
  CONFIG_FIELD_TYPES.filter((t): t is AuthoredConfigFieldType => t !== "table"),
  {
    string: "String",
    text: "Text (multi-line)",
    integer: "Integer",
    number: "Number",
    float: "Float",
    boolean: "Boolean",
    enum: "Enum (dropdown)",
  },
);

/** An OSC argument's type tag. */
export const OSC_ARG_TYPE_CHOICES = choicesOf(OSC_ARG_TYPES, {
  f: "Float (f)",
  i: "Integer (i)",
  s: "String (s)",
  h: "Int64 (h)",
  d: "Double (d)",
  T: "True (T)",
  F: "False (F)",
  N: "Nil (N)",
});

/** A length field's byte order. */
export const LENGTH_ENDIAN_CHOICES = choicesOf(LENGTH_ENDIANS, {
  big: "Big-endian",
  little: "Little-endian",
});

/** The top-level frame_parser's type. */
export const FRAME_PARSER_TYPE_CHOICES = choicesOf(FRAME_PARSER_TYPES, {
  length_prefix: "Length-prefix (header → body)",
  fixed_length: "Fixed-length (every frame is N bytes)",
});

/** A push subscription's type. */
export const PUSH_TYPE_CHOICES = choicesOf(PUSH_TYPES, {
  multicast: "Multicast",
  sse: "SSE (Server-Sent Events)",
  tcp_listener: "TCP Listener (device dials back)",
  http_listener: "HTTP Listener (device posts to OpenAVC)",
  udp_listener: "UDP Listener (device sends packets to a port)",
});

/** A tcp_listener push's frame parser. */
export const PUSH_FRAME_PARSER_TYPE_CHOICES = choicesOf(PUSH_FRAME_PARSER_TYPES, {
  struct_frame: "Struct frame (reserve + length + reserve + payload + reserve)",
  length_prefix: "Length-prefix",
  fixed_length: "Fixed-length",
});

/** A child type's id_format type. */
export const CHILD_ID_TYPE_CHOICES = choicesOf(CHILD_ID_TYPES, {
  integer: "Integer",
  string: "String",
});

/** Where a child roster comes from (an instances: block's one source). */
export const INSTANCE_SOURCE_CHOICES = choicesOf(INSTANCE_SOURCES, {
  count: "Fixed count",
  count_from: "Config field (how many)",
  ids_from: "Config field (list of IDs)",
  ids: "Fixed list of IDs",
});

/** Whether a roster's ids are fitted hardware or slots (instances.presence). */
export const CHILD_PRESENCE_CHOICES = choicesOf(CHILD_PRESENCE_MODES, {
  assumed: "Fitted hardware",
  reported: "Slots that may be empty",
});

/** How often the cloud agent sends a state variable (cloud_priority). */
export const CLOUD_PRIORITY_CHOICES = choicesOf(CLOUD_PRIORITIES, {
  low: "Low (30s, verbose state)",
  high: "High (2s, like top-level)",
});

/** What a simulated device that serves one connection at a time does when
 *  another arrives (simulator.single_client). */
export const SINGLE_CLIENT_CHOICES = choicesOf(SINGLE_CLIENT_MODES, {
  newest: "Answer only the new one",
  oldest: "Ignore the new one",
  reject: "Close the new one",
});

/** What a simulated device does when its buffer is full
 *  (simulator.capacity.on_overflow), worded for its transport: a datagram
 *  device has no connection to wait for. */
export function overflowChoices(datagram: boolean): readonly Choice<(typeof SIMULATOR_OVERFLOW_ACTIONS)[number]>[] {
  return choicesOf(SIMULATOR_OVERFLOW_ACTIONS, {
    discard: "Discard what does not fit",
    silence: datagram
      ? "Stop answering until Capacity is switched off"
      : "Stop answering until it reconnects",
  });
}

/** A length field's width in bytes, from one of the contract's size tables
 *  (FRAME_HEADER_SIZES, STRUCT_LENGTH_SIZES), each named by the unsigned
 *  integer it holds. */
export function byteWidthChoices(sizes: Iterable<number>): readonly Choice<number>[] {
  return [...sizes].map((value) => ({ value, label: `${value} (uint${value * 8})` }));
}
