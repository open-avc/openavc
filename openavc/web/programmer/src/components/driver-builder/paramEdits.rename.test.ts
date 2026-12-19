import { describe, it, expect } from "vitest";
import { paramsRenamed, type Params } from "./paramEdits";

// A parameter's choices can come from a sibling (Choices Come From) and its
// input type can follow one (Input Type Follows). Renaming the sibling carries
// both references to the new name, so neither is left naming a parameter the
// list no longer has.

const PARAMS: Params = {
  block: { type: "child_id", child_type: "block" },
  control: { type: "string", options_from: { param: "block", source: "child_schema", types: ["boolean"] } },
  value: { type: "string", type_from: { param: "control" } },
};

describe("renaming a parameter others follow", () => {
  it("carries a sibling's Choices Come From to the new name", () => {
    const out = paramsRenamed(PARAMS, "block", "zone");
    expect(Object.keys(out.params ?? {})).toEqual(["zone", "control", "value"]);
    expect(out.params?.control.options_from).toEqual({ param: "zone", source: "child_schema", types: ["boolean"] });
    expect(out.params?.value.type_from).toEqual({ param: "control" });
  });

  it("carries a sibling's Input Type Follows to the new name", () => {
    const out = paramsRenamed(PARAMS, "control", "knob");
    expect(out.params?.value.type_from).toEqual({ param: "knob" });
    expect(out.params?.knob.options_from).toEqual({ param: "block", source: "child_schema", types: ["boolean"] });
  });

  it("leaves the list it was given as it was", () => {
    paramsRenamed(PARAMS, "block", "zone");
    expect(PARAMS.control.options_from?.param).toBe("block");
  });

  it("changes nothing else on a parameter that follows another", () => {
    const out = paramsRenamed(PARAMS, "value", "amount");
    expect(out.params?.control).toBe(PARAMS.control);
    expect(out.params?.amount).toBe(PARAMS.value);
  });
});

describe("a renamed parameter's follower", () => {
  it("gains no field it did not have", () => {
    const out = paramsRenamed(PARAMS, "block", "zone");
    expect("type_from" in (out.params?.control ?? {})).toBe(false);
  });
});
