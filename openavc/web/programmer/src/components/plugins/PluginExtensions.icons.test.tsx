import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

// A plugin names an icon for each card, action and device panel it adds. The
// Programmer draws that one, and its own default for an entry that names none
// or one the icon set does not have.

const mocks = vi.hoisted(() => ({ extensions: {} as Record<string, unknown[]> }));

vi.mock("../../store/pluginStore", () => {
  const state = {
    get extensions() {
      return {
        views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
        ...mocks.extensions,
      };
    },
  };
  return { usePluginStore: (selector: (s: unknown) => unknown) => selector(state) };
});

import { ContextActionRenderer, DevicePanelSlot, StatusCardSlot } from "./PluginExtensions";

const PLUGIN = { plugin_id: "acme_widget", plugin_name: "Acme Widget" };

/** The icons drawn in the box that holds `label`, by their names. */
function iconsBeside(label: string): string[] {
  const box = screen.getByText(label);
  return [...box.querySelectorAll("svg")].map((svg) => svg.classList[1]);
}

beforeEach(() => {
  mocks.extensions = {};
});

describe("the icon a plugin names", () => {
  it.each([
    { of: "a status card", list: "status_cards", more: {}, slot: <StatusCardSlot />, own: ["lucide-activity"] },
    {
      of: "an action", list: "context_actions", more: { context: "global", event: "action.go" },
      slot: <ContextActionRenderer place={{ page: "plugin", pluginId: "acme_widget" }} />, own: ["lucide-zap"],
    },
    {
      of: "a panel on a device's page, which has no icon of its own", list: "device_panels", more: {},
      slot: <DevicePanelSlot deviceId="w1" driverId="acme_widget" />, own: [],
    },
  ])("is drawn on $of, and the default for none or an unknown one", ({ list, more, slot, own }) => {
    mocks.extensions = {
      [list]: [
        { ...PLUGIN, ...more, id: "a", label: "Named", icon: "volume-x" },
        { ...PLUGIN, ...more, id: "b", label: "Unnamed" },
        { ...PLUGIN, ...more, id: "c", label: "Unknown", icon: "no-such-icon" },
      ],
    };
    render(slot);
    expect(iconsBeside("Named")).toEqual(["lucide-volume-x"]);
    expect(iconsBeside("Unnamed")).toEqual(own);
    expect(iconsBeside("Unknown")).toEqual(own);
  });
});
