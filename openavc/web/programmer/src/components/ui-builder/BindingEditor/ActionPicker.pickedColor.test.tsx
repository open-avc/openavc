import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

/**
 * Setting up a Color Picker's command: the commands that take a color come
 * first, choosing one fills the color in, in the form the light takes, and the
 * box says it is the picked color.
 */

const mocks = vi.hoisted(() => {
  const byte = { type: "integer", min: 0, max: 255 };
  return {
    device: {
      id: "strip", driver: "acme_widget", state: {},
      commands: {
        blackout: { label: "Blackout", params: {} },
        show_color: { label: "Show Color", params: { color: { type: "string", label: "Color", required: true }, fade: { type: "number", label: "Fade" } } },
        mix: { label: "Mix Color", params: { red: { ...byte, label: "Red" }, green: { ...byte, label: "Green" }, blue: { ...byte, label: "Blue" } } },
      },
    },
    projectState: { project: { devices: [{ id: "strip", name: "Strip", driver: "acme_widget" }], macros: [], variables: [], ui: { pages: [] } } },
  };
});

vi.mock("../../../api/restClient", () => ({
  getDevice: vi.fn(async () => mocks.device),
  listChildEntities: vi.fn(async () => ({ child_entity_types: {}, children: {} })),
  listPlugins: vi.fn(async () => []),
  getScriptFunctions: vi.fn(async () => []),
}));
vi.mock("../../../store/projectStore", () => ({
  useProjectStore: Object.assign((selector: (s: unknown) => unknown) => selector(mocks.projectState), { getState: () => mocks.projectState }),
}));

import type { ProjectConfig } from "../../../api/types";
import { ActionPicker } from "./ActionPicker";
import { eventTokensFor } from "./eventTokens";

const project = mocks.projectState.project as unknown as ProjectConfig;
let saved: Record<string, unknown>;

function Editor({ type }: { type: string }) {
  const [value, setValue] = useState<Record<string, unknown>>({ action: "device.command", device: "strip", command: "", params: {} });
  saved = value;
  return <ActionPicker value={value} project={project} onChange={setValue} forChangeBinding eventTokens={eventTokensFor(type, "change")} />;
}

async function openCommands(type: string) {
  await act(async () => { render(<Editor type={type} />); });
  await waitFor(() => expect(screen.getByText("Select command...")).toBeTruthy());
  fireEvent.click(screen.getByText("Select command..."));
}

async function choose(type: string, command: string) {
  await openCommands(type);
  await act(async () => { fireEvent.click(screen.getByText(command)); });
}

describe("a Color Picker's command", () => {
  it("lists the commands that take a color first", async () => {
    await openCommands("color_picker");
    const listed = document.body.textContent ?? "";
    const order = ["Commands that take a color", "Show Color", "Mix Color", "Other commands", "Blackout"].map((t) => listed.indexOf(t));
    expect(order.every((at) => at >= 0)).toBe(true);
    expect(order).toEqual([...order].sort((a, b) => a - b));
  });

  it("fills the color in and says so", async () => {
    await choose("color_picker", "Show Color");
    expect(saved.params).toEqual({ color: "$value" });
    expect(screen.getByText("Picked color")).toBeTruthy();
  });

  it("fills in red, green and blue for a light that takes them apart", async () => {
    await choose("color_picker", "Mix Color");
    expect(saved.params).toEqual({ red: "$red", green: "$green", blue: "$blue" });
    expect(screen.getByText("Picked green, 0 to 255")).toBeTruthy();
  });

  it("puts the same form back when $ is pressed again", async () => {
    await choose("color_picker", "Mix Color");
    const greens = () => screen.getAllByText("$")[1];
    await act(async () => { fireEvent.click(greens()); });
    expect(saved.params).toEqual({ red: "$red", green: "", blue: "$blue" });
    await act(async () => { fireEvent.click(greens()); });
    expect(saved.params).toEqual({ red: "$red", green: "$green", blue: "$blue" });
  });

  it("shows each form with what orange is in it", async () => {
    await choose("color_picker", "Show Color");
    fireEvent.click(screen.getByText("Picked color"));
    expect(screen.getByText("#FF8000")).toBeTruthy();
    expect(screen.getByText("255,128,0")).toBeTruthy();
  });

  it("fills nothing in on another control", async () => {
    await choose("slider", "Show Color");
    expect(saved.params).toEqual({});
    expect(screen.queryByText("Commands that take a color")).toBeNull();
  });
});
