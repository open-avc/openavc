import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { MasterElement, Placement, ProjectConfig, UIElement, UIPage } from "../../../api/types";
import { useUIBuilderStore } from "../../../store/uiBuilderStore";
import { PropertiesPanel } from "../PropertiesPanel";

// A slider, a fader and a level meter turned on its side takes its box with it,
// on a page and as a master, and the turned box stays on the page.

const { toasts } = vi.hoisted(() => ({ toasts: [] as string[] }));
vi.mock("../../../store/toastStore", async (orig) => ({
  ...await orig<typeof import("../../../store/toastStore")>(),
  showInfo: (message: string) => { toasts.push(message); },
}));

const TURNS = [
  { type: "slider", from: "horizontal", to: "vertical" },
  { type: "fader", from: "vertical", to: "horizontal" },
  { type: "level_meter", from: "vertical", to: "horizontal" },
];

const orientationField = () =>
  screen.getByText("Orientation").parentElement!.querySelector("select") as HTMLSelectElement;

function pageWith(elements: UIElement[], placements: Record<string, Placement>): UIPage {
  return {
    id: "main", name: "Main", elements,
    layouts: [{ id: "land", primary: true, orientation: "landscape", placements }],
  } as unknown as UIPage;
}

function projectWith(page: UIPage, masters: MasterElement[] = []): ProjectConfig {
  return {
    devices: [], macros: [], variables: [], scripts: [],
    ui: { settings: {}, pages: [page], master_elements: masters },
  } as unknown as ProjectConfig;
}

/** A control on a page in this box, and what the panel sends when it changes. */
function onPage(type: string, box: Placement, more: Partial<UIElement> = {}) {
  const element = { id: "ctl", type, style: {}, bindings: {}, ...more } as unknown as UIElement;
  const page = pageWith([element], { ctl: box });
  const onChange = vi.fn();
  const onPageChange = vi.fn();
  render(
    <PropertiesPanel element={element} page={page} project={projectWith(page)} onChange={onChange} onPageChange={onPageChange} />,
  );
  return { onChange, onPageChange };
}

/** The same control as a master, with a box for each orientation. */
function asMaster(type: string, placements: Record<string, Placement>) {
  const master = { id: "ctl", type, pages: "*", style: {}, bindings: {}, placements } as unknown as MasterElement;
  const page = pageWith([], {});
  const onMasterElementChange = vi.fn();
  render(
    <PropertiesPanel
      element={null} masterElement={master} page={page} project={projectWith(page, [master])}
      onChange={() => {}} onMasterElementChange={onMasterElementChange}
    />,
  );
  return onMasterElementChange;
}

beforeEach(() => {
  toasts.length = 0;
  useUIBuilderStore.setState({ activeLayoutId: null });
});
afterEach(cleanup);

describe.each(TURNS)("a $type turned from $from to $to", ({ type, from, to }) => {
  it("turns its box on the page and says so", () => {
    const { onChange, onPageChange } = onPage(type, { x: 10, y: 20, w: 8, h: 50 });
    expect(orientationField().value).toBe(from);
    fireEvent.change(orientationField(), { target: { value: to } });
    expect(onChange).toHaveBeenCalledWith("ctl", { orientation: to });
    expect(onPageChange.mock.calls[0][0].layouts[0].placements.ctl).toEqual({ x: 10, y: 20, w: 50, h: 8 });
    expect(toasts).toEqual([`Swapped the box to 50.0% x 8.0% for ${to} layout`]);
  });

  it("keeps the turned box on the page", () => {
    const { onPageChange } = onPage(type, { x: 85, y: 20, w: 8, h: 50 });
    fireEvent.change(orientationField(), { target: { value: to } });
    expect(onPageChange.mock.calls[0][0].layouts[0].placements.ctl).toEqual({ x: 50, y: 20, w: 50, h: 8 });
  });

  it("turns a locked shape too, so the next resize keeps the turned one", () => {
    // 10% x 40% of a 1280x800 page is 128x320 px, a ratio of 0.4; turned, 512x80 px.
    const { onChange } = onPage(type, { x: 10, y: 20, w: 10, h: 40 }, { aspect_lock: 0.4 });
    fireEvent.change(orientationField(), { target: { value: to } });
    expect(onChange.mock.calls).toEqual([["ctl", { orientation: to, aspect_lock: 6.4 }]]);
  });

  it("leaves the box alone when the orientation it has is chosen again", () => {
    const { onPageChange } = onPage(type, { x: 10, y: 20, w: 8, h: 50 });
    fireEvent.change(orientationField(), { target: { value: from } });
    expect(onPageChange).not.toHaveBeenCalled();
    expect(toasts).toEqual([]);
  });

  it("turns a master's box for the orientation on screen, and leaves its other box", () => {
    const portrait = { x: 0, y: 0, w: 20, h: 30 };
    const onMasterElementChange = asMaster(type, { landscape: { x: 85, y: 20, w: 8, h: 50 }, portrait });
    fireEvent.change(orientationField(), { target: { value: to } });
    expect(onMasterElementChange.mock.calls).toEqual([
      ["ctl", { orientation: to }],
      ["ctl", { placements: { landscape: { x: 50, y: 20, w: 50, h: 8 }, portrait } }],
    ]);
    expect(toasts).toHaveLength(1);
  });
});

describe("a slider's output range", () => {
  it.each(["slider", "fader"])("takes a decimal on a %s", (type) => {
    onPage(type, { x: 10, y: 20, w: 8, h: 50 });
    for (const label of ["Output Min", "Output Max"]) {
      const field = screen.getByText(label).parentElement!.querySelector("input")!;
      fireEvent.change(field, { target: { value: "-12.5" } });
      expect(field.step).toBe("any");
    }
  });
});
