import { describe, it, expect } from "vitest";
import { buildStateUsageMap, buildUsageMap } from "./variablesShared";
import type { ProjectConfig } from "../../api/types";

// What the Variables view lists under Used By, and what Delete Unused treats
// as unused: a variable nobody reads is offered for deletion, so every place
// that reads one has to be counted.

const cond = (key: string, value: unknown = "on") => ({ key, operator: "eq", value });

function project(parts: Partial<Record<"macros" | "elements" | "masters", unknown[]>>): ProjectConfig {
  return {
    project: { id: "p", name: "P" },
    devices: [],
    variables: [{ id: "shown" }, { id: "wanted" }, { id: "limit" }, { id: "on_master" }],
    macros: parts.macros ?? [],
    ui: {
      settings: {},
      master_elements: parts.masters ?? [],
      pages: [{ id: "main", name: "Main", elements: parts.elements ?? [], layouts: [] }],
    },
  } as unknown as ProjectConfig;
}

const shownWhen = (id: string, visible_when: unknown) => ({ id, type: "label", bindings: { show: { visible_when } } });

describe("Used By counts what a control's visibility reads", () => {
  it("counts a visibility condition's key, on a page and on a master element", () => {
    const p = project({
      elements: [shownWhen("l1", { any: [cond("var.shown"), cond("device.proj.power")] })],
      masters: [shownWhen("m1", cond("var.on_master"))],
    });
    const vars = buildUsageMap(p);
    expect(vars.get("shown")?.map((u) => u.detail)).toEqual(["Visibility condition"]);
    expect(vars.get("on_master")?.map((u) => u.detail)).toEqual(["Visibility condition"]);
    const keys = buildStateUsageMap(p);
    expect(keys.get("device.proj.power")?.map((u) => u.detail)).toEqual(["Visibility condition"]);
  });

  it("counts the key a visibility condition's value names", () => {
    const p = project({ elements: [shownWhen("l1", cond("device.proj.power", "$var.wanted"))] });
    expect(buildUsageMap(p).get("wanted")?.map((u) => u.detail)).toEqual(["Visibility condition"]);
    expect(buildStateUsageMap(p).get("var.wanted")?.map((u) => u.detail)).toEqual(["Visibility condition"]);
  });
});

const macro_ = (parts: Record<string, unknown>) => ({ id: "m2", name: "M2", steps: [], ...parts });

describe("Used By counts the key a macro or trigger condition's value names", () => {
  const macros = [{
    id: "m", name: "M",
    steps: [
      { action: "delay", seconds: 1, skip_if: cond("device.proj.power", "$var.wanted") },
      { action: "conditional", condition: cond("device.proj.input", "$var.wanted") },
    ],
    triggers: [
      { id: "t1", type: "event", event_pattern: "go", conditions: [cond("device.proj.power", "$var.wanted")] },
      { id: "t2", type: "state_change", state_key: "var.shown", state_operator: "gte", state_value: "$var.limit" },
    ],
  }];

  it("names each place in the Variables list", () => {
    const vars = buildUsageMap(project({ macros }));
    expect(vars.get("wanted")?.map((u) => u.detail)).toEqual([
      "Skip-if guard: compared with",
      "Conditional condition: compared with",
      'Trigger "t1": guard condition: compared with',
    ]);
    expect(vars.get("limit")?.map((u) => u.detail)).toEqual(['Trigger "t2": compared with on a state change']);
  });

  it("reads no value on a State Change trigger that fires on any change", () => {
    const any = macro_({ triggers: [{ id: "t3", type: "state_change", state_key: "var.shown", state_value: "$var.limit" }] });
    expect(buildUsageMap(project({ macros: [any] })).get("limit")).toBeUndefined();
  });

  it("names each place in the state list", () => {
    const keys = buildStateUsageMap(project({ macros }));
    expect(keys.get("var.wanted")?.length).toBe(3);
    expect(keys.get("var.limit")?.length).toBe(1);
  });
});

describe("Used By counts a custom control's grant", () => {
  it("counts a variable granted to a custom page, a custom control and a custom master", () => {
    const p = project({
      elements: [{ id: "map", type: "custom", label: "Map", grant: { variables: ["shown"] } }],
      masters: [{ id: "clock", type: "custom", grant: { variables: ["on_master"] } }],
    });
    Object.assign(p.ui.pages[0], { render_mode: "custom", grant: { variables: ["wanted"] } });
    const vars = buildUsageMap(p);
    expect(vars.get("shown")?.map((u) => u.detail)).toEqual(["Granted to this custom control"]);
    expect(vars.get("on_master")?.map((u) => u.detail)).toEqual(["Granted to this custom control"]);
    expect(vars.get("wanted")?.map((u) => [u.label, u.detail])).toEqual([["Main", "Granted to this custom page"]]);
  });
});

describe("Used By counts the plugin settings that read a variable", () => {
  const setting = (plugin_id: string, plugin_name: string, type: string, value: string, place: string) => (
    { plugin_id, plugin_name, type, value, place }
  );

  it("counts a state key setting on the variable, one use per place, with where it is", () => {
    const uses = buildUsageMap(project({}), [], [
      setting("acme_bridge", "Acme Bridge", "state_key", "var.shown", "Outbound, row 1, State Key"),
      setting("acme_keypad", "Acme Keypad", "state_key", "var.shown", "Key 2"),
      setting("acme_keypad", "Acme Keypad", "device_ref", "widget", "Key 2"),
      setting("acme_keypad", "Acme Keypad", "state_key", "var.shown", "Key 2"),
    ]).get("shown");
    expect(uses?.map((u) => [u.type, u.label, u.detail])).toEqual([
      ["plugin", "Acme Bridge", "Outbound, row 1, State Key"],
      ["plugin", "Acme Keypad", "Key 2"],
    ]);
    expect(uses?.[0].nav).toEqual({ view: "plugins", focus: { type: "plugin", id: "acme_bridge" } });
  });

  it("counts nothing for a device's key, another setting type, or a variable it does not name", () => {
    const uses = buildUsageMap(project({}), [], [
      setting("acme_bridge", "Acme Bridge", "state_key", "device.widget.power", "Outbound, row 1, State Key"),
      setting("acme_bridge", "Acme Bridge", "macro_ref", "var.shown", "Inbound, row 1, Macro"),
      setting("acme_bridge", "Acme Bridge", "state_key", "var.shown_2", "Outbound, row 2, State Key"),
    ]);
    expect(uses.get("shown")).toBeUndefined();
  });
});
