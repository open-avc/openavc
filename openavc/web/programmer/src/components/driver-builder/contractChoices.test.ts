import { describe, expect, it } from "vitest";
import {
  CHILD_ID_TYPES,
  CHILD_PRESENCE_MODES,
  CLOUD_PRIORITIES,
  CONFIG_FIELD_TYPES,
  FRAME_HEADER_SIZES,
  FRAME_PARSER_TYPES,
  INSTANCE_SOURCES,
  LENGTH_ENDIANS,
  OSC_ARG_TYPES,
  PUSH_FRAME_PARSER_TYPES,
  PUSH_TYPES,
  SIMULATOR_OVERFLOW_ACTIONS,
  SINGLE_CLIENT_MODES,
  STRUCT_LENGTH_SIZES,
  YAML_TRANSPORTS,
} from "../../api/types";
import {
  byteWidthChoices,
  CHILD_ID_TYPE_CHOICES,
  CHILD_PRESENCE_CHOICES,
  CLOUD_PRIORITY_CHOICES,
  CONFIG_FIELD_TYPE_CHOICES,
  FRAME_PARSER_TYPE_CHOICES,
  INSTANCE_SOURCE_CHOICES,
  LENGTH_ENDIAN_CHOICES,
  OSC_ARG_TYPE_CHOICES,
  PUSH_FRAME_PARSER_TYPE_CHOICES,
  PUSH_TYPE_CHOICES,
  overflowChoices,
  SINGLE_CLIENT_CHOICES,
  TRANSPORT_CHOICES,
  type Choice,
} from "./contractChoices";

// Each Builder choice list offers its contract table, every member in the
// table's order, so a member the contract adds is offered (and its label
// asked for at build time) rather than missing from the picker.
const TABLES: [string, readonly Choice<string>[], readonly string[]][] = [
  ["transports", TRANSPORT_CHOICES, YAML_TRANSPORTS],
  ["OSC argument types", OSC_ARG_TYPE_CHOICES, OSC_ARG_TYPES],
  ["byte orders", LENGTH_ENDIAN_CHOICES, LENGTH_ENDIANS],
  ["frame parsers", FRAME_PARSER_TYPE_CHOICES, FRAME_PARSER_TYPES],
  ["push types", PUSH_TYPE_CHOICES, PUSH_TYPES],
  ["push frame parsers", PUSH_FRAME_PARSER_TYPE_CHOICES, PUSH_FRAME_PARSER_TYPES],
  ["child id types", CHILD_ID_TYPE_CHOICES, CHILD_ID_TYPES],
  ["roster sources", INSTANCE_SOURCE_CHOICES, INSTANCE_SOURCES],
  ["roster presence", CHILD_PRESENCE_CHOICES, CHILD_PRESENCE_MODES],
  ["cloud priorities", CLOUD_PRIORITY_CHOICES, CLOUD_PRIORITIES],
  ["single-connection modes", SINGLE_CLIENT_CHOICES, SINGLE_CLIENT_MODES],
  ["full-buffer actions on a stream", overflowChoices(false), SIMULATOR_OVERFLOW_ACTIONS],
  ["full-buffer actions on a datagram transport", overflowChoices(true), SIMULATOR_OVERFLOW_ACTIONS],
];

describe("the Builder's choice lists", () => {
  for (const [name, choices, table] of TABLES) {
    it(`offer every one of the contract's ${name}, in its order`, () => {
      expect(choices.map((c) => c.value)).toEqual([...table]);
      for (const c of choices) expect(c.label.trim()).not.toBe("");
    });
  }

  it("offer every config field type but a table, whose columns are not edited here", () => {
    expect(CONFIG_FIELD_TYPE_CHOICES.map((c) => c.value)).toEqual(
      CONFIG_FIELD_TYPES.filter((t) => t !== "table"),
    );
  });

  it("name each length width by the integer it holds", () => {
    expect(byteWidthChoices(FRAME_HEADER_SIZES)).toEqual([
      { value: 1, label: "1 (uint8)" },
      { value: 2, label: "2 (uint16)" },
      { value: 4, label: "4 (uint32)" },
    ]);
    expect(byteWidthChoices(STRUCT_LENGTH_SIZES).map((c) => c.value)).toEqual([...STRUCT_LENGTH_SIZES]);
  });
});
