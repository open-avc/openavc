import { describe, expect, it } from "vitest";

import type { DriverVisibleWhen } from "../../api/types";
import { onlyWhenSummary } from "./responseBuilderHelpers";

// The Response editor shows a grouped only_when gate as one line and leaves
// the editing to the YAML view. The line names every part the gate reads,
// since the rule applies only while every part holds.

const A = { key: "mode", value: 1 };
const B = { key: "zones", operator: "gt", value: 2 };
const C = { key: "mute", operator: "falsy" };
const summary = (block: unknown) => onlyWhenSummary(block as DriverVisibleWhen);

describe("the only_when summary", () => {
  it("reads one group as it always has", () => {
    expect(summary({ all: [A, B] })).toBe("Only when: 2 conditions, all of which must hold.");
    expect(summary({ any: [A, B, C] })).toBe("Only when: 3 conditions, any of which must hold.");
    expect(summary({ any: [A] })).toBe("Only when: 1 condition, any of which must hold.");
  });

  it("names both groups", () => {
    expect(summary({ all: [A, B], any: [C, A, B] })).toBe(
      "Only when every part holds: all of 2 conditions and any of 3 conditions.",
    );
  });

  it("names a key beside a group", () => {
    expect(summary({ ...C, any: [A, B] })).toBe("Only when every part holds: the condition on mute and any of 2 conditions.");
    expect(summary({ ...C, all: [A], any: [B] })).toBe(
      "Only when every part holds: the condition on mute, all of 1 condition and any of 1 condition.",
    );
  });
});
