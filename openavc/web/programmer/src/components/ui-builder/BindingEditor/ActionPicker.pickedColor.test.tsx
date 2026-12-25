import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

/**
 * Setting up a Color Picker's command: the commands whose driver says they take
 * a color come first, choosing one fills the picked color in, and a command
 * whose driver says nothing offers the color in every form.
 */

const mocks = vi.hoisted(() => {
  const byte = { type: "integer", min: 0, max: 255 };
  return {
    device: {
      id: "strip", driver: "acme_widget", state: {},
      commands: {
        blackout: { label: "Blackout", params: {} },
        show_color: { label: "Show Color", params: { color: { type: "string", label: "Color", required: true, color_form: "code" }, fade: { type: "number", label: "Fade" } } },
        mix: { label: "Mix Color", params: { red: { ...byte, label: "Red", color_form: "red" }, green: { ...byte, label: "Green", color_form: "green" }, blue: { ...byte, label: "Blue", color_form: "blue" } } },
        tint: { label: "Tint", params: { color: { type: "string", label: "Color" } } },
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
  return <ActionPicker value={value} project={project} onChange={setValue} forChangeBinding eventTokens={eventTokensFor({ type }, "change")} />;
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
    const order = ["Commands that take a color", "Show Color", "Mix Color", "Other commands", "Blackout", "Tint"].map((t) => listed.indexOf(t));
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
    expect(saved.params).toEqual({ red: "$value", green: "$value", blue: "$value" });
    expect(screen.getAllByText("Picked color")).toHaveLength(3);
  });

  it("puts the color back when $ is pressed again", async () => {
    await choose("color_picker", "Mix Color");
    const greens = () => screen.getAllByText("$")[1];
    await act(async () => { fireEvent.click(greens()); });
    expect(saved.params).toEqual({ red: "$value", green: "", blue: "$value" });
    await act(async () => { fireEvent.click(greens()); });
    expect(saved.params).toEqual({ red: "$value", green: "$value", blue: "$value" });
  });

  it("offers every form, with what orange is in it, where the driver says nothing", async () => {
    await choose("color_picker", "Tint");
    expect(saved.params).toEqual({});
    expect(screen.getByText(/does not say how this command takes a color/)).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByText("$")); });
    expect(saved.params).toEqual({ color: "$value" });
    expect(screen.queryByText(/does not say how this command takes a color/)).toBeNull();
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
