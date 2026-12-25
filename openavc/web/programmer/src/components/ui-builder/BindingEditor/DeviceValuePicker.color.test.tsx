/** Choosing the reading a Color Picker shows, on a light that reports one and on a light that does not. */
import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { DeviceInfo, ProjectConfig, UIElement } from "../../../api/types";

vi.mock("../../../api/restClient", () => ({
  getDevice: vi.fn(),
  listChildEntities: vi.fn(async () => ({ child_entity_types: {}, children: {} })),
}));

import * as api from "../../../api/restClient";
import { DeviceValuePicker } from "./DeviceValuePicker";

const NONE = /This device reports no color/;
const project = { devices: [{ id: "strip", name: "Strip", driver: "acme_widget" }] } as unknown as ProjectConfig;

async function show(type: string, reading: Record<string, unknown>) {
  vi.mocked(api.getDevice).mockResolvedValue({ id: "strip", driver_info: { state_variables: reading }, state: {} } as unknown as DeviceInfo);
  await act(async () => {
    render(
      <DeviceValuePicker
        keyValue="device.strip.level" project={project} element={{ id: "c", type } as unknown as UIElement}
        onKeyChange={() => {}} onElementPatch={() => {}}
      />,
    );
  });
}

describe("a Color Picker's reading", () => {
  it("says a light has no color to show, and what the picker does instead", async () => {
    await show("color_picker", { level: { type: "integer", label: "Level" } });
    expect(screen.getByText(NONE).textContent).toContain("Leave Value empty");
  });

  it("says nothing of it on a light that reports one", async () => {
    await show("color_picker", { level: { type: "integer" }, color: { type: "string", label: "Color" } });
    expect(screen.queryByText(NONE)).toBeNull();
  });

  it("says nothing of it on another control", async () => {
    await show("gauge", { power: { type: "string", label: "Power" } });
    expect(screen.queryByText(NONE)).toBeNull();
  });
});
