import { describe, expect, it } from "vitest";
import { groupLabel, peerKeyEntry } from "./variableKeyPickerHelpers";

describe("a peer's key in the picker", () => {
  it("is listed under the peer's name, by the key it shares", () => {
    const entry = peerKeyEntry("isc.4f1c.device.matrix.output_3", { "4f1c": "Core" });
    expect(entry).toEqual({
      key: "isc.4f1c.device.matrix.output_3",
      label: "device.matrix.output_3",
      group: "isc:4f1c",
      groupDesc: "State this peer shares through Inter-System",
      deviceName: "Core",
    });
    expect(groupLabel(entry.group, entry.deviceName)).toBe("Peer: Core");
  });

  it("is headed by the peer's id until its name is known", () => {
    const entry = peerKeyEntry("isc.4f1c.var.room_mode", {});
    expect(groupLabel(entry.group, entry.deviceName)).toBe("Peer: 4f1c");
  });
});
