import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, cleanup, render, screen } from "@testing-library/react";
import type { PluginSetting } from "../../api/pluginReferences";
import type { ProjectConfig } from "../../api/types";

const pluginReferences = vi.fn();
vi.mock("../../api/pluginReferences", () => ({
  pluginReferences: (...args: unknown[]) => pluginReferences(...args),
}));

import { DeviceUses } from "./DeviceUses";

/** A reply the test answers when it chooses. */
function pending() {
  let answer: (settings: PluginSetting[] | undefined) => void = () => {};
  const reply = new Promise<PluginSetting[] | undefined>((resolve) => { answer = resolve; });
  pluginReferences.mockReturnValueOnce(reply);
  return (settings: PluginSetting[] | undefined) => act(async () => { answer(settings); await reply; });
}

const PROJECT = {
  device_groups: [{ id: "wall", name: "Video Wall", device_ids: ["widget"] }],
  macros: [],
  ui: { pages: [], master_elements: [] },
} as unknown as ProjectConfig;

const SETTINGS: PluginSetting[] = [
  { plugin_id: "acme_bridge", plugin_name: "Acme Bridge", type: "device_ref", value: "widget", place: "Inbound, row 1, Device", field: "inbound[0].device_id" },
  { plugin_id: "acme_bridge", plugin_name: "Acme Bridge", type: "device_ref", value: "widget10", place: "Inbound, row 2, Device" },
  { plugin_id: "acme_bridge", plugin_name: "Acme Bridge", type: "macro_ref", value: "widget", place: "Startup Macro" },
];

beforeEach(() => {
  pluginReferences.mockReset();
});

afterEach(() => {
  cleanup();
});

describe("DeviceUses", () => {
  it("lists the project's uses at once and the plugin settings once they arrive", async () => {
    const answer = pending();
    render(<DeviceUses project={PROJECT} deviceId="widget" />);
    expect(screen.getByText('Device group "Video Wall"')).toBeTruthy();
    expect(screen.getByText("Checking plugin settings...")).toBeTruthy();

    await answer(SETTINGS);
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      'Device group "Video Wall"',
      'Plugin "Acme Bridge": Inbound, row 1, Device',
    ]);
    expect(screen.queryByText("Checking plugin settings...")).toBeNull();
  });

  it("says when the plugin settings could not be checked, never that nothing names it", async () => {
    const answer = pending();
    render(<DeviceUses project={{ ...PROJECT, device_groups: [] } as ProjectConfig} deviceId="widget" />);
    await answer(undefined);
    expect(screen.getByText("Could not check plugin settings.")).toBeTruthy();
    expect(screen.queryAllByRole("listitem")).toEqual([]);
  });
});
