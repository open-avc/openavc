import { describe, expect, it } from "vitest";
import { liveKeyRow, uiKeyRow } from "./liveKeyRows";

const names = {
  devices: { proj1: "Projector" },
  deviceLabels: (id: string) => (id === "proj1" ? { power: "Power" } : undefined),
  peers: { "4f1c": "Core" },
  macros: { on: "System On" },
};

describe("a live key's row in the picker", () => {
  it("names a device's property by its driver's label, under the device", () => {
    expect(liveKeyRow("device.proj1.power", names)).toEqual({
      key: "device.proj1.power", label: "Power", group: "device:proj1",
      groupDesc: "Live hardware state reported by this device", deviceName: "Projector",
    });
    expect(liveKeyRow("device.amp.out.1.mute", names)).toEqual({
      key: "device.amp.out.1.mute", label: "out.1.mute", group: "device:amp",
      groupDesc: "Live hardware state reported by this device", deviceName: "amp",
    });
  });

  it("lists the system's and a plugin's keys under their own groups", () => {
    expect(liveKeyRow("system.isc.peer_count", names)).toEqual({
      key: "system.isc.peer_count", label: "isc.peer_count", group: "system",
      groupDesc: "System-level values (uptime, status)",
    });
    expect(liveKeyRow("plugin.p1.level", names)).toEqual({
      key: "plugin.p1.level", label: "level", group: "plugin:p1",
      groupDesc: "State from a running plugin", deviceName: "p1",
    });
  });

  it("lists how far a macro is under the macro's name, in words", () => {
    expect(liveKeyRow("system.macro.on.progress", names)).toEqual({
      key: "system.macro.on.progress", label: "Progress, 0 to 100", group: "macro:on",
      groupDesc: "How far this macro is, for a label, a gauge or a level meter", deviceName: "System On",
    });
    expect(liveKeyRow("system.macro.on.running", names)?.label).toBe("Running");
    expect(liveKeyRow("system.macro.gone.step", names)).toMatchObject({ label: "Step it is on", deviceName: "gone" });
  });

  it("lists a peer's key by the key it shares, under the peer's name or its id", () => {
    expect(liveKeyRow("isc.4f1c.device.matrix.output_3", names)).toEqual({
      key: "isc.4f1c.device.matrix.output_3", label: "device.matrix.output_3", group: "isc:4f1c",
      groupDesc: "State this peer shares through Inter-System", deviceName: "Core",
    });
    expect(liveKeyRow("isc.9a0b.var.mode", names)?.deviceName).toBe("9a0b");
  });

  it("leaves a ui. key and anything else to the next row", () => {
    expect(liveKeyRow("ui.btn.label", names)).toBeNull();
    expect(liveKeyRow("var.mode", names)).toBeNull();
    expect(liveKeyRow("constructor.x", names)).toBeNull();
  });
});

describe("a ui. key's row in the picker", () => {
  const places = { offered: new Set(["ui.btn.label"]), elements: new Set(["btn", "lamp"]), pageNames: { lamp: "Main" } };

  it("is under its element when the project has it, else under UI", () => {
    expect(uiKeyRow("ui.lamp.color", places)).toEqual({
      key: "ui.lamp.color", label: "lamp.color", group: "ui:lamp",
      groupDesc: "Override element appearance from macros or scripts", deviceName: "Main",
    });
    expect(uiKeyRow("ui.gone.color", places)?.group).toBe("ui");
  });

  it("is left out when the project already offers it, and for any other key", () => {
    expect(uiKeyRow("ui.btn.label", places)).toBeNull();
    expect(uiKeyRow("var.mode", places)).toBeNull();
  });
});
