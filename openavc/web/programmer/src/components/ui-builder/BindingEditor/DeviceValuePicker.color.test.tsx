/** Choosing the reading a Color Picker shows, on a light that reports one and on a light that does not. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DeviceInfo, ProjectConfig, UIElement } from "../../../api/types";

vi.mock("../../../api/restClient", () => ({
  getDevice: vi.fn(),
  listChildEntities: vi.fn(),
}));

import * as api from "../../../api/restClient";
import { DeviceValuePicker } from "./DeviceValuePicker";

const NONE = /marks no reading as a color/;
const project = { devices: [{ id: "strip", name: "Strip", driver: "acme_widget" }] } as unknown as ProjectConfig;

const NO_LEVEL = /marks no reading as the light's brightness/;

async function show(type: string, reading: Record<string, unknown>, slot?: "brightness", onElementPatch = () => {}) {
  vi.mocked(api.getDevice).mockResolvedValue({ id: "strip", driver_info: { state_variables: reading }, state: {} } as unknown as DeviceInfo);
  await act(async () => {
    render(
      <DeviceValuePicker
        keyValue="device.strip.level" project={project} element={{ id: "c", type } as unknown as UIElement} slot={slot}
        onKeyChange={() => {}} onElementPatch={onElementPatch}
      />,
    );
  });
}

beforeEach(() => {
  vi.mocked(api.listChildEntities).mockResolvedValue({ child_entity_types: {}, children: {} } as never);
});

describe("a Color Picker's reading", () => {
  it("says a driver marks no color, and what the picker does instead", async () => {
    await show("color_picker", { level: { type: "integer", label: "Level" }, color: { type: "string", label: "Color" } });
    expect(screen.getByText(NONE).textContent).toContain("Otherwise leave Color empty");
  });

  it("says nothing of it on a light that reports one", async () => {
    await show("color_picker", { level: { type: "integer" }, tone: { type: "string", label: "Tone", color_form: "rgb" } });
    expect(screen.queryByText(NONE)).toBeNull();
  });

  it("lists the color of each light in the device first, under Colors", async () => {
    vi.mocked(api.listChildEntities).mockResolvedValue({
      child_entity_types: { light: {
        label: "Light", label_plural: "Lights",
        state_variables: { power: { type: "boolean", label: "On" }, tone: { type: "string", label: "Tone", color_form: "code" } },
      } },
      children: { light: [{ local_id: 1, local_id_padded: "1", state: {} }, { local_id: 2, local_id_padded: "2", state: {} }] },
    } as unknown as Awaited<ReturnType<typeof api.listChildEntities>>);
    await show("color_picker", { level: { type: "integer", label: "Level" } });
    expect(screen.queryByText(NONE)).toBeNull();
    fireEvent.click(screen.getByText("Level"));
    const list = document.body.textContent ?? "";
    const places = ["Colors", "Light 1 · Tone", "Light 2 · Tone", "Lights", "Light 1 · On"].map((text) => list.indexOf(text));
    expect(places).toEqual([...places].sort((a, b) => a - b));
    expect(places).not.toContain(-1);
  });

  it("takes the light's level for no color", async () => {
    await show("color_picker", { level: { type: "integer", label: "Level", min: 0, max: 254, color_form: "brightness" } });
    expect(screen.getByText(NONE)).toBeTruthy();
    expect(screen.queryByText("Match range")).toBeNull();
  });

  it("says nothing of it on another control", async () => {
    await show("gauge", { power: { type: "string", label: "Power" } });
    expect(screen.queryByText(NONE)).toBeNull();
  });
});

describe("a brightness bar's reading", () => {
  it("offers the light's level first, and its range", async () => {
    const patched = vi.fn();
    await show("color_picker", { level: { type: "integer", label: "Level", min: 0, max: 254, color_form: "brightness" }, hue: { type: "number", label: "Hue" } }, "brightness", patched);
    expect(screen.queryByText(NO_LEVEL)).toBeNull();
    fireEvent.click(screen.getByText("Match range"));
    expect(patched).toHaveBeenCalledWith({ min: 0, max: 254 });
    fireEvent.click(screen.getByText("Level"));
    const list = document.body.textContent ?? "";
    expect(list.indexOf("Brightness")).toBeLessThan(list.indexOf("Other properties"));
    expect(list.indexOf("Other properties")).toBeLessThan(list.indexOf("Hue"));
  });

  it("says a driver marks no level, and what the bar does instead", async () => {
    await show("color_picker", { level: { type: "integer", label: "Level" } }, "brightness");
    expect(screen.getByText(NO_LEVEL).textContent).toContain("the bar shows the last level set on that panel");
  });
});
