// The Color Picker's settings: what it sets the color of, the parts it shows, and its swatch list.

import { useState } from "react";
import { beforeEach, describe, it, expect, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { ColorLight, ColorLights } from "../../../api/colorLights";
import type { UIElement } from "../../../api/types";

vi.mock("../../../api/colorLights", () => ({ getColorLights: vi.fn() }));

import { getColorLights } from "../../../api/colorLights";
import { COLOR_PICKER } from "../../../api/projectValues.gen";
import { createDefaultElement } from "../newElement";
import { ColorPickerFields } from "./ColorPickerFields";

const answer = (lights: ColorLight[], waiting: ColorLights["waiting"] = []) =>
  vi.mocked(getColorLights).mockResolvedValue({ lights, waiting });

beforeEach(() => { answer([]); });

/** The fields over an element that takes its edits, as the Builder's does. */
function edit(patch: Partial<UIElement> = {}) {
  const now = { element: { ...createDefaultElement("color_picker", new Set()), ...patch } as UIElement };
  function Harness() {
    const [element, setElement] = useState(now.element);
    now.element = element;
    return <ColorPickerFields element={element} onChange={(change) => setElement((was) => ({ ...was, ...change }))} />;
  }
  render(<Harness />);
  return now;
}

const box = (name: string) => screen.getByRole("checkbox", { name }) as HTMLInputElement;
const row = (n: number) => within(screen.getByRole("group", { name: `Swatch ${n}` }));

const command = (name: string, params: Record<string, unknown>) =>
  ({ action: "device.command", device: "bridge", command: name, params });

const lamp = (id: number, more: Partial<ColorLight> = {}): ColorLight => ({
  id: `bridge.${id}`, device_id: "bridge", device_name: "Bridge", label: `Lamp ${id}`, kind: "Lamp",
  action: command("set_color", { light: id, color: "$value" }), command_label: "Set Color", reading: null, needs: [],
  dimmer: {
    action: command("set_level", { light: id, level: "$value" }), command_label: "Set Level",
    reading: { key: `device.bridge.light.${id}.level`, label: "Level" }, min: 1, max: 254, needs: [],
  },
  ...more,
});

/** The fields once the lights are in, over one connected to `light`. */
async function onLight(light?: ColorLight, patch: Partial<UIElement> = {}) {
  const change = light ? { bindings: { do: { change: [light.action] } } } as Partial<UIElement> : {};
  let now!: ReturnType<typeof edit>;
  await act(async () => { now = edit({ ...change, ...patch }); });
  return now;
}

describe("what a Color Picker sets the color of", () => {
  it("connects its color and its dimmer in one choice, and says so", async () => {
    answer([lamp(1), lamp(2, { label: "Bridge", dimmer: null })]);
    const now = await onLight();
    fireEvent.click(screen.getByText("Choose a device..."));
    // A bridge's lights are under its name, beside a light with a device of its own.
    expect(screen.getAllByText("Bridge")).toHaveLength(2);
    fireEvent.click(screen.getByText("Lamp 1"));
    expect(now.element.bindings?.do).toEqual({ change: [lamp(1).action], brightness: [lamp(1).dimmer!.action] });
    expect(screen.getByText("Color: Set Color on Bridge")).toBeTruthy();
    expect(screen.getByText("Brightness: Set Level")).toBeTruthy();
    expect(screen.getByText(/runs the light/)).toBeTruthy();
    expect(box("Brightness").checked).toBe(true);
    expect(screen.getByDisplayValue("254")).toBeTruthy();
  });

  it("lists a device that is one light before a bridge's, so it is not read as one of them", async () => {
    answer([lamp(1), lamp(2, { label: "Strip", device_name: "Strip" })]);
    await onLight();
    fireEvent.click(screen.getByText("Choose a device..."));
    const list = document.body.textContent ?? "";
    expect(list.indexOf("Strip")).toBeLessThan(list.indexOf("Bridge"));
  });

  it("marks a room as one beside the lamps in it", async () => {
    answer([lamp(1), lamp(2, { label: "Lobby", kind: "Room" })]);
    await onLight();
    fireEvent.click(screen.getByText("Choose a device..."));
    expect([screen.getByText("Lamp"), screen.getByText("Room")]).toHaveLength(2);
  });

  it("asks for what only the author knows, and says when that is all of it", async () => {
    const channel = { param: "a", label: "First Channel", def: { type: "integer" as const } };
    answer([lamp(1, { needs: [channel, { param: "b", label: "Universe", def: { type: "integer" } }] })]);
    const now = await onLight(lamp(1));
    expect(screen.getByText("Fill in First Channel and Universe to connect this device.")).toBeTruthy();
    fireEvent.change(screen.getByPlaceholderText("Enter First Channel..."), { target: { value: "5" } });
    fireEvent.change(screen.getByPlaceholderText("Enter Universe..."), { target: { value: "2" } });
    expect(now.element.bindings).toEqual({ do: { change: [command("set_color", { light: 1, color: "$value", a: "5", b: "2" })] } });
    expect(screen.getByText("Color: Set Color on Bridge")).toBeTruthy();
  });

  it("says a picker connected by hand is", async () => {
    answer([lamp(1)]);
    const own = { do: { change: [command("tint", { tone: "$value" })] } };
    const now = await onLight(undefined, { bindings: own } as Partial<UIElement>);
    fireEvent.click(screen.getByText("Set under Bindings"));
    fireEvent.click(screen.getAllByText("Set under Bindings").at(-1)!);
    expect(now.element.bindings).toEqual(own);
  });

  it.each([
    [[{ device_id: "a", device_name: "Lobby Bridge" }], /Devices on Lobby Bridge appear here once connected/],
    [[], /No device in this project says it takes a color/],
  ])("says why there is nothing to choose", async (waiting, words) => {
    answer([], waiting);
    await onLight();
    expect(screen.getByText(words)).toBeTruthy();
  });

  it("says where else a color can go, until the picker is connected to something", async () => {
    const elsewhere = /can also go to a variable, a macro, a script/;
    answer([lamp(1)]);
    await onLight();
    expect(screen.getByText(elsewhere)).toBeTruthy();
    fireEvent.click(screen.getByText("Choose a device..."));
    fireEvent.click(screen.getByText("Lamp 1"));
    expect(screen.queryByText(elsewhere)).toBeNull();
  });

  it("does not say it to a picker that sets a variable", async () => {
    await onLight(undefined, { bindings: { show: { value: { source: "state", key: "var.tint", write_back: true } } } } as Partial<UIElement>);
    expect(screen.queryByText(/can also go to/)).toBeNull();
  });

  it("finds a device's commands by its name, and says which device was chosen", async () => {
    const text = (id: string) => lamp(1, {
      id, device_id: id, device_name: id, label: "Show Text", command_label: "Show Text", dimmer: null,
      action: { action: "device.command", device: id, command: "show_text", params: { color: "$value" } },
    });
    answer([text("Lobby Display"), text("Stage Display")]);
    await onLight();
    fireEvent.click(screen.getByText("Choose a device..."));
    fireEvent.change(screen.getByPlaceholderText("Search devices..."), { target: { value: "stage" } });
    fireEvent.click(screen.getByText("Show Text"));
    expect(screen.getByText("Color: Show Text on Stage Display")).toBeTruthy();
  });

  it("asks again while a device has not listed its lights", async () => {
    vi.useFakeTimers();
    try {
      answer([], [{ device_id: "a", device_name: "Lobby Bridge" }]);
      await onLight(lamp(1));
      expect(screen.getByText("Set under Bindings")).toBeTruthy();
      answer([lamp(1)]);
      await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
      expect(screen.getByText("Lamp 1")).toBeTruthy();
      const asked = vi.mocked(getColorLights).mock.calls.length;
      await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
      expect(vi.mocked(getColorLights).mock.calls.length).toBe(asked);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("what the brightness bar does", () => {
  it("offers a light's dimmer to a picker without a bar", async () => {
    answer([lamp(1)]);
    const now = await onLight(lamp(1));
    fireEvent.click(screen.getByText("Add a brightness bar"));
    expect(now.element.show_brightness).toBe(true);
    expect(now.element.bindings?.do).toHaveProperty("brightness");
  });

  it("offers it to a bar that darkens the color", async () => {
    answer([lamp(1)]);
    const now = await onLight(lamp(1), { show_brightness: true });
    expect(screen.queryByText("Brightness: Set Level")).toBeNull();
    fireEvent.click(screen.getByText(/Use the light.s dimmer/));
    expect(now.element.bindings?.do).toHaveProperty("brightness");
    fireEvent.click(box("Brightness"));
    expect(now.element.bindings?.do).toEqual({ change: [lamp(1).action] });
  });

  it("says the color itself gets darker on a light with no dimmer", async () => {
    const plain = lamp(1, { dimmer: null });
    answer([plain]);
    await onLight(plain);
    expect(screen.getByText(/at full brightness/)).toBeTruthy();
    fireEvent.click(box("Brightness"));
    expect(screen.getByText(/makes the color itself darker/)).toBeTruthy();
    expect(screen.queryByText("Max")).toBeNull();
  });
});

describe("the parts a Color Picker shows", () => {
  it("starts with the color area and the swatches", () => {
    edit();
    expect([box("Color area").checked, box("Brightness").checked, box("Swatches").checked]).toEqual([true, false, true]);
  });

  it("keeps the last of the color area and the swatches on", () => {
    const now = edit();
    fireEvent.click(box("Swatches"));
    expect(now.element.show_swatches).toBe(false);
    expect(box("Color area").disabled).toBe(true);
    expect(screen.queryByText("Add Swatch")).toBeNull();
    fireEvent.click(box("Swatches"));
    fireEvent.click(box("Color area"));
    expect(now.element.show_color_area).toBe(false);
    expect(box("Swatches").disabled).toBe(true);
    // A shape is the color area's.
    expect(screen.queryByText("Wheel")).toBeNull();
  });

  it("reads a picker with nothing written as the panel draws it", () => {
    edit({ show_color_area: undefined, show_swatches: undefined, show_brightness: undefined, picker_shape: undefined, swatches: undefined });
    expect([box("Color area").checked, box("Brightness").checked, box("Swatches").checked]).toEqual([true, false, true]);
    expect(screen.getAllByRole("group")).toHaveLength(COLOR_PICKER.default_swatches.length);
  });
});

describe("a Color Picker's swatches", () => {
  it("changes, moves, removes and adds one", () => {
    const now = edit({ swatches: ["#ff0000", "#00ff00", "#0000ff"] });
    fireEvent.change(row(2).getByRole("textbox"), { target: { value: "#123456" } });
    expect(now.element.swatches).toEqual(["#ff0000", "#123456", "#0000ff"]);
    fireEvent.click(row(2).getByTitle("Move up"));
    expect(now.element.swatches).toEqual(["#123456", "#ff0000", "#0000ff"]);
    fireEvent.click(row(1).getByTitle("Move down"));
    expect(now.element.swatches).toEqual(["#ff0000", "#123456", "#0000ff"]);
    fireEvent.click(row(1).getByTitle("Remove swatch"));
    expect(now.element.swatches).toEqual(["#123456", "#0000ff"]);
    fireEvent.click(screen.getByText("Add Swatch"));
    // The first usual color not in the list yet.
    expect(now.element.swatches).toEqual(["#123456", "#0000ff", "#ff0000"]);
  });

  it("cannot move the first one up or the last one down", () => {
    edit({ swatches: ["#ff0000", "#00ff00"] });
    expect(row(1).getByTitle("Move up")).toHaveProperty("disabled", true);
    expect(row(2).getByTitle("Move down")).toHaveProperty("disabled", true);
  });

  it("stops at the most a picker holds", () => {
    const now = edit({ swatches: Array(COLOR_PICKER.most_swatches).fill("#ff0000") });
    const add = screen.getByText("Add Swatch").closest("button")!;
    expect(add.disabled).toBe(true);
    fireEvent.click(add);
    expect(now.element.swatches).toHaveLength(COLOR_PICKER.most_swatches);
  });
});
