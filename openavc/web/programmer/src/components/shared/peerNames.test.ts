import { describe, expect, it } from "vitest";
import { namesOf } from "./peerNames";

describe("the peers' names", () => {
  it("are each listed peer's name by its instance id", () => {
    expect(namesOf([
      { instance_id: "4f1c", name: "Core", host: "10.0.0.2" },
      { instance_id: "9a0b", name: "" },
      { name: "No id" },
      null,
      "junk",
    ])).toEqual({ "4f1c": "Core" });
  });
});
