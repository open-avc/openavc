import { describe, expect, it } from "vitest";
import { groupLabel, holdsEveryWord, typedStateKey } from "./variableKeyPickerHelpers";

describe("a peer's group in the picker", () => {
  it("is headed by the peer's name, or its id until the name is known", () => {
    expect(groupLabel("isc:4f1c", "Core")).toBe("Peer: Core");
    expect(groupLabel("isc:4f1c", "4f1c")).toBe("Peer: 4f1c");
  });
});

describe("holdsEveryWord", () => {
  it("holds a row with each word in any of its fields, in any order", () => {
    expect(holdsEveryWord(["device.projector_1.connected", "connected", "Projector"], "projector connect")).toBe(true);
    expect(holdsEveryWord(["device.projector_1.connected", "connected", "Projector"], "CONNECT projector")).toBe(true);
  });

  it("does not hold a row missing one word", () => {
    expect(holdsEveryWord(["device.projector_1.connected", "connected", "Projector"], "projector volume")).toBe(false);
  });

  it("holds every row for a blank search, and passes over a field that is not there", () => {
    expect(holdsEveryWord(["var.room", "Room", undefined], "   ")).toBe(true);
    expect(holdsEveryWord(["var.room", "Room", undefined], "room")).toBe(true);
  });
});

describe("typedStateKey", () => {
  it("is a single word under one of the state store's first parts", () => {
    expect(typedStateKey("  device.ghost.level ", [])).toBe("device.ghost.level");
    expect(typedStateKey("var.room_on", [])).toBe("var.room_on");
  });

  it("is null for words, a bare first part, a trailing dot or an unknown first part", () => {
    for (const search of ["", "projector connect", "device.", "device.ghost.", "ghost.level", "trigger.value"]) {
      expect(typedStateKey(search, [])).toBeNull();
    }
  });

  it("is null under a prefix the picked key is refused under", () => {
    expect(typedStateKey("system.ghost", ["system.", "isc."])).toBeNull();
    expect(typedStateKey("var.ghost", ["system.", "isc."])).toBe("var.ghost");
  });
});
