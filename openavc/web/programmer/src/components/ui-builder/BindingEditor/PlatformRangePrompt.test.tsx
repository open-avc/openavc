import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

/**
 * A new level meter runs from -60 to 0, so one showing how far a macro is reads
 * full before the macro starts. The key's range is known, so it is offered.
 */
import type { UIElement } from "../../../api/types";
import { MatchDriverRangeRow, PlatformRangePrompt } from "./DeviceValuePicker";

const KEY = "system.macro.system_on.progress";
const meter = (extra: object = {}) =>
  ({ id: "bar", type: "level_meter", min: -60, max: 0, bindings: { show: { value: { key: KEY } } }, ...extra }) as unknown as UIElement;

describe("the range of a macro's progress", () => {
  it("is offered where the key is picked", () => {
    const onElementPatch = vi.fn();
    render(<PlatformRangePrompt keyValue={KEY} element={meter()} onElementPatch={onElementPatch} />);
    expect(screen.getByText(/defined range of 0 to 100. Match this level meter to it/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Match range" }));
    expect(onElementPatch).toHaveBeenCalledWith({ min: 0, max: 100 });
  });

  it("is offered beside Min and Max", () => {
    const onElementPatch = vi.fn();
    render(<MatchDriverRangeRow element={meter()} onElementPatch={onElementPatch} />);
    fireEvent.click(screen.getByRole("button", { name: "Match the value's range (0 to 100)" }));
    expect(onElementPatch).toHaveBeenCalledWith({ min: 0, max: 100 });
  });

  it.each([
    ["a meter that has it already", KEY, meter({ min: 0, max: 100 })],
    ["a macro's other keys", "system.macro.system_on.step", meter()],
    ["any other key", "var.volume", meter()],
  ])("is not offered for %s", (_name, key, element) => {
    const { container } = render(<PlatformRangePrompt keyValue={key} element={element} onElementPatch={vi.fn()} />);
    expect(container.textContent).toBe("");
  });
});
