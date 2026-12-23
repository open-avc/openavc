import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// Style > Automatic behavior: a control differs from the project only where it
// says so, and only over what can happen to its type.

import type { UIElement } from "../../../api/types";
import { AutomaticProperties, MacroLookRow } from "./AutomaticProperties";
import { AutomaticPanelContext } from "./automaticPanel";

const element = (type: string, automatic?: UIElement["automatic"]) =>
  ({ id: "e", type, style: {}, bindings: {}, automatic }) as UIElement;

function open(el: UIElement, settings = {}) {
  const onChange = vi.fn();
  const onOpenAutomatic = vi.fn();
  render(
    <AutomaticPanelContext.Provider value={{ settings, open: onOpenAutomatic }}>
      <AutomaticProperties element={el} onChange={onChange} />
    </AutomaticPanelContext.Provider>,
  );
  const header = screen.queryByRole("button", { name: /Automatic behavior/ });
  if (header) fireEvent.click(header);
  return { onChange, onOpenAutomatic };
}
const names = () => screen.queryAllByRole("combobox").map((list) => (list.parentElement as HTMLElement).firstChild!.textContent);

describe("a control's own automatic behavior", () => {
  it.each([
    ["button", ["Device away", "While a macro runs", "Command refused", "Show a message when a control fails", "Touch effects"]],
    ["label", ["Device away", "No value yet"]],
    ["fader", ["Device away", "No value yet", "Command refused", "Show a message when a control fails", "Touch effects"]],
    ["image", ["Device away", "Notes"]],
    ["custom", ["Show a message when a control fails", "Notes"]],
    ["spacer", []],
  ])("a %s offers what can happen to it", (type, expected) => {
    open(element(type));
    expect(names()).toEqual(expected);
  });

  it("starts at the project's choice, by name", () => {
    open(element("button"), { auto_macro_running: "wheel", auto_device_away: false });
    expect(screen.getByLabelText("While a macro runs")).toHaveDisplayValue("Same as panel (Loading wheel)");
    expect(screen.getByLabelText("Device away")).toHaveDisplayValue("Same as panel (Off)");
    expect(screen.getByText(/Style it with \.device-offline, \.action-offline/)).toBeTruthy();
  });

  it("says what off leaves a button doing, and what shows its macro elsewhere", () => {
    open(element("button", { macro_running: "off" }));
    expect(screen.getByText(/a second press starts the macro again. To ignore that press, set the macro's Overlap to Skip/)).toBeTruthy();
    expect(screen.getByText(/in another control, use system\.macro\.<id>\.running, system\.macro\.<id>\.progress/)).toBeTruthy();
  });

  it("keeps only what differs", () => {
    const { onChange } = open(element("button", { device_away: false }));
    fireEvent.change(screen.getByLabelText("While a macro runs"), { target: { value: "progress" } });
    expect(onChange).toHaveBeenLastCalledWith({ automatic: { device_away: false, macro_running: "progress" } });
    fireEvent.change(screen.getByLabelText("Device away"), { target: { value: "" } });
    expect(onChange).toHaveBeenLastCalledWith({ automatic: undefined });
  });

  it("opens the panel's own choices", () => {
    const { onOpenAutomatic } = open(element("label"));
    fireEvent.click(screen.getByRole("button", { name: /change the whole panel/ }));
    expect(onOpenAutomatic).toHaveBeenCalledOnce();
  });

  it("offers the running look beside the actions of a control that runs a macro", () => {
    const onChange = vi.fn();
    const pressing = (action: Record<string, unknown>) => ({ ...element("button"), bindings: { do: { press: [action] } } }) as UIElement;
    const { rerender } = render(<MacroLookRow element={pressing({ action: "page", page: "main" })} onChange={onChange} />);
    expect(screen.queryByRole("combobox")).toBeNull();
    rerender(<MacroLookRow element={pressing({ action: "macro", macro: "on" })} onChange={onChange} />);
    const list = screen.getByLabelText("While its macro runs");
    expect([...list.querySelectorAll("option")].map((o) => o.textContent)).toEqual(["Same as panel (Pulse)", "Pulse", "Loading wheel", "Progress bar", "Off"]);
    fireEvent.change(list, { target: { value: "wheel" } });
    expect(onChange).toHaveBeenCalledWith({ automatic: { macro_running: "wheel" } });
  });
});
