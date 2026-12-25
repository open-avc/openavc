/** A device's commands arrive after it is chosen. One chosen and then changed
 *  must not have its late answer put its commands under the next one's name. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { DeviceInfo, ProjectConfig } from "../../../api/types";

vi.mock("../../../api/restClient", () => ({ getDevice: vi.fn() }));

import * as api from "../../../api/restClient";
import { DeviceCommandConfig } from "./DeviceCommandConfig";

const project = { devices: [{ id: "a", name: "A" }, { id: "b", name: "B" }] } as unknown as ProjectConfig;
const chosen = (device: string) => (
  <DeviceCommandConfig value={{ action: "device.command", device }} project={project} onChange={() => {}} />
);
const info = (id: string, label: string) =>
  ({ id, driver: "acme_widget", state: {}, commands: { go: { label } } }) as unknown as DeviceInfo;

describe("choosing a device, then another", () => {
  it("lists the second one's commands, however late the first one answers", async () => {
    const answers: Record<string, (found: DeviceInfo) => void> = {};
    vi.mocked(api.getDevice).mockImplementation((id) => new Promise((resolve) => { answers[id] = resolve; }));
    const view = render(chosen("a"));
    view.rerender(chosen("b"));
    await act(async () => { answers.b(info("b", "Second")); });
    await act(async () => { answers.a(info("a", "First")); });
    fireEvent.click(screen.getByText("Select command..."));
    expect(screen.getByText("Second")).toBeTruthy();
    expect(screen.queryByText("First")).toBeNull();
  });
});
