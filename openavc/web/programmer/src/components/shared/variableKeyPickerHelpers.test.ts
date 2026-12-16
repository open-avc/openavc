import { describe, expect, it } from "vitest";
import { groupLabel, liveKeyEntry, peerKeyEntry } from "./variableKeyPickerHelpers";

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

describe("a live key's row in the picker", () => {
  const names = {
    devices: { proj1: "Projector" },
    deviceLabels: (id: string) => (id === "proj1" ? { power: "Power" } : undefined),
    peers: { "4f1c": "Core" },
  };

  it("names a device's property by its driver's label, under the device", () => {
    expect(liveKeyEntry("device.proj1.power", names)).toEqual({
      key: "device.proj1.power", label: "Power", group: "device:proj1",
      groupDesc: "Live hardware state reported by this device", deviceName: "Projector",
    });
    expect(liveKeyEntry("device.amp.mute", names)).toEqual({
      key: "device.amp.mute", label: "mute", group: "device:amp",
      groupDesc: "Live hardware state reported by this device", deviceName: "amp",
    });
  });

  it("lists the system's, a plugin's and a peer's keys under their own groups", () => {
    expect(liveKeyEntry("system.uptime", names)).toEqual({
      key: "system.uptime", label: "uptime", group: "system", groupDesc: "System-level values (uptime, status)",
    });
    expect(liveKeyEntry("plugin.p1.level", names)).toEqual({
      key: "plugin.p1.level", label: "level", group: "plugin:p1",
      groupDesc: "State from a running plugin", deviceName: "p1",
    });
    expect(liveKeyEntry("isc.4f1c.var.mode", names)?.group).toBe("isc:4f1c");
  });

  it("leaves a ui. key and anything else to the picker", () => {
    expect(liveKeyEntry("ui.btn.label", names)).toBeNull();
    expect(liveKeyEntry("var.mode", names)).toBeNull();
  });
});
