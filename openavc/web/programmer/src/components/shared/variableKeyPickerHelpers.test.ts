import { describe, expect, it } from "vitest";
import { groupLabel } from "./variableKeyPickerHelpers";

describe("a peer's group in the picker", () => {
  it("is headed by the peer's name, or its id until the name is known", () => {
    expect(groupLabel("isc:4f1c", "Core")).toBe("Peer: Core");
    expect(groupLabel("isc:4f1c", "4f1c")).toBe("Peer: 4f1c");
  });
});
