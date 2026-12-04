import { describe, expect, it } from "vitest";
import type { PluginScriptMethod } from "../../api/pluginClient";
import { SCRIPT_API, SCRIPT_EVENTS } from "../../api/scriptApi.gen";
import type { ProjectConfig } from "../../api/types";
import { uiOverridesFor } from "../shared/uiOverrideProperties";
import { scriptCompletions, type ScriptCompletion } from "./scriptCompletions";

const PROJECT = {
  devices: [{ id: "proj1", name: "Projector", driver: "acme_widget" }],
  macros: [{ id: "all_off", name: "All Off", steps: [] }],
  variables: [{ id: "volume", label: "Volume", type: "number" }],
  ui: {
    pages: [{
      id: "main",
      elements: [
        { id: "btn_power", type: "button", label: "Power" },
        { id: "vol", type: "slider", label: "" },
      ],
    }],
  },
} as unknown as ProjectConfig;

const LIVE_STATE = { "device.proj1.power": "on", "var.volume": 40, "system.version": "1" };

const PLUGIN_METHODS = [
  { plugin_id: "acme_player", plugin_name: "Acme Player", method: "play", sync: false, doc: "" },
] as unknown as PluginScriptMethod[];

function complete(text: string): ScriptCompletion[] {
  return scriptCompletions(text, {
    project: PROJECT,
    liveState: LIVE_STATE,
    pluginMethods: PLUGIN_METHODS,
  });
}

function labels(text: string): string[] {
  return complete(text).map((c) => c.label);
}

function member(text: string, label: string): ScriptCompletion {
  const found = complete(text).find((c) => c.label === label);
  expect(found, `${text}${label}`).toBeDefined();
  return found!;
}

describe("script editor completions", () => {
  it("offers every name a script can import", () => {
    const imports = labels("from openavc import ");
    expect(imports).toEqual(SCRIPT_API.map((n) => n.name));
    expect(imports).toContain("cancel_all_timers");
  });

  it("offers state.delete", () => {
    expect(labels("state.")).toContain("delete");
  });

  it("says devices.list returns the device records", () => {
    expect(member("devices.", "list").detail).toBe("() -> list[dict[str, Any]]");
  });

  it("marks what is awaited and what is not", () => {
    expect(member("devices.", "send").documentation).toContain("await devices.send(");
    expect(member("macros.", "start").documentation).not.toContain("await macros.start(");
  });

  it("offers the system events the platform sends, and no others", () => {
    const events = labels('@on_event("');
    expect(events).toEqual(expect.arrayContaining([
      "system.started", "system.stopping", "system.project.reloaded",
    ]));
    for (const gone of ["system.startup", "system.shutdown", "schedule.*"]) {
      expect(events).not.toContain(gone);
    }
  });

  it("offers each family of events, and each device's and macro's own", () => {
    const events = labels("@on_event('");
    expect(events).toEqual(expect.arrayContaining([
      "custom.*", "ui.hold.*", "device.error.*", "help.requested",
      "device.connected.proj1", "device.error.proj1", "macro.completed.all_off",
    ]));
  });

  it("gives an event its meaning", () => {
    const family = SCRIPT_EVENTS.find((f) => f.name === "device.error.<device_id>")!;
    expect(member('@on_event("', "device.error.proj1").detail).toBe(
      `Projector: ${family.description}`,
    );
  });

  it("offers an object's members after openavc. too, and not after another object's", () => {
    expect(labels("openavc.devices.")).toContain("send");
    expect(labels("self.state.")).not.toContain("get_namespace");
  });

  it("offers the project's ids and keys where a script names them", () => {
    expect(labels('devices.send("')).toEqual(["proj1"]);
    expect(labels('macros.start("')).toEqual(["all_off"]);
    expect(labels('state.get("')).toEqual([
      "var.volume",
      "ui.btn_power.label", "ui.btn_power.visible", "ui.btn_power.bg_color",
      "ui.btn_power.text_color", "ui.btn_power.opacity",
      "ui.vol.label", "ui.vol.visible", "ui.vol.bg_color", "ui.vol.text_color", "ui.vol.opacity",
      "device.proj1.power", "system.version", "device.proj1.asleep",
    ]);
  });

  it("offers each control the overrides the panel draws on it, masters included", () => {
    const project = {
      ui: {
        pages: [{ id: "main", elements: [{ id: "cam", type: "web", label: "Camera" }] }],
        master_elements: [{ id: "home", type: "button", label: "Home" }],
      },
    } as unknown as ProjectConfig;
    const keys = scriptCompletions('state.set("', { project, liveState: {}, pluginMethods: [] })
      .map((c) => c.label);
    expect(keys).toEqual([
      ...uiOverridesFor("web").map((p) => `ui.cam.${p.name}`),
      ...uiOverridesFor("button").map((p) => `ui.home.${p.name}`),
    ]);
    expect(keys).toContain("ui.cam.url");
    expect(keys).toContain("ui.home.visible");
    expect(keys).not.toContain("ui.home.url");
  });

  it("offers a press for each button and a change for each slider", () => {
    const events = complete('@on_event("');
    expect(events.find((c) => c.label === "ui.press.btn_power")?.detail).toBe("Button press: Power");
    expect(events.find((c) => c.label === "ui.change.vol")?.detail).toBe("Value change: slider");
  });

  it("offers a master control's press and change, as the server raises them", () => {
    const project = {
      devices: [],
      macros: [],
      ui: {
        pages: [{ id: "main", elements: [] }],
        master_elements: [
          { id: "home", type: "button", label: "Home" },
          { id: "room_vol", type: "slider", label: "Room" },
        ],
      },
    } as unknown as ProjectConfig;
    const events = scriptCompletions('@on_event("', { project, liveState: {}, pluginMethods: [] });
    expect(events.find((c) => c.label === "ui.press.home")?.detail).toBe("Button press: Home");
    expect(events.find((c) => c.label === "ui.change.room_vol")?.detail).toBe("Value change: Room");
  });

  it("offers a running plugin's methods", () => {
    expect(labels("plugins.")).toEqual(["acme_player"]);
    expect(labels("plugins.acme_player.")).toEqual(["play"]);
  });

  it("offers each decorator with a handler the engine loads", () => {
    expect(member("@", "on_event").insertText).toContain("(event):");
    expect(member("@", "on_state_change").insertText).toContain("(key, old_value, new_value):");
  });
});
