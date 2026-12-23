import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

// Panel Settings > Automatic behavior: each thing the panel does on its own has
// a switch, a row that is off opens to what to do in its place, and what is
// chosen, the example put in the stylesheet included, is what the sample panel
// beside the list is handed.

import type { UISettings } from "../../api/types";
import { BEHAVIORS } from "../../components/ui-builder/automatic/behaviors";
import type { PanelPreviewFrameProps } from "../../components/ui-builder/PanelPreviewFrame";
import { projectWith } from "../../test/panelSettings";
import { PanelSettingsDialog } from "./PanelSettingsDialog";

const shown = vi.hoisted(() => ({ props: null as unknown }));
vi.mock("../../components/ui-builder/PanelPreviewFrame", () => ({
  PanelPreviewFrame: (props: unknown) => { shown.props = props; return null; },
}));
const sample = () => shown.props as PanelPreviewFrameProps;

const SETTINGS = { theme: "dark", theme_id: "dark-default", theme_overrides: {}, accent_color: "", lock_code: "" } as unknown as UISettings;

function open(settings: Partial<UISettings> = {}, css?: string) {
  const onUpdate = vi.fn();
  render(
    <PanelSettingsDialog
      project={projectWith({ ...SETTINGS, ...settings }, [], css)}
      themeVariables={null}
      startOn="automatic"
      onUpdate={onUpdate}
      onClose={() => {}}
    />,
  );
  return onUpdate;
}

const choice = (label: string) => screen.queryByRole("switch", { name: label }) ?? screen.getByRole("combobox", { name: label });
const turnOff = (label: string) => {
  const control = choice(label);
  if (control.getAttribute("role") === "switch") fireEvent.click(control);
  else fireEvent.change(control, { target: { value: "off" } });
};
const ownWay = (label: string) => screen.queryByRole("group", { name: `${label}: do it your own way` });
const save = () => fireEvent.click(screen.getByRole("button", { name: "Save" }));

describe("Panel Settings: Automatic behavior", () => {
  it.each(BEHAVIORS.map((behavior) => [behavior.label, behavior] as const))("%s can be turned off, and says what to use instead", (label, behavior) => {
    const onUpdate = open();
    expect(ownWay(label)).toBeNull();
    turnOff(label);
    const box = ownWay(label) as HTMLElement;
    expect(box.textContent).toContain(behavior.off);
    for (const { name } of [...(behavior.styles ?? []), ...(behavior.keys ?? []), ...(behavior.event ? [behavior.event] : [])]) {
      expect(within(box).getByText(name)).toBeTruthy();
    }
    expect(within(box).getByRole("link", { name: /More examples/ }).getAttribute("href")).toMatch(new RegExp(`#${behavior.anchor}$`));
    expect(sample().showAs).toBe(behavior.showAs);
    save();
    const off = behavior.setting === "auto_macro_running" ? "off" : false;
    expect(onUpdate).toHaveBeenCalledWith(expect.objectContaining({ [behavior.setting]: off }));
  });

  it("shows a case on the sample panel, drawn with the choices in the dialog", () => {
    open();
    expect(sample().showAs).toBe("normal");
    fireEvent.click(screen.getByRole("button", { name: "Show me: Device away" }));
    expect(sample().showAs).toBe("device_away");
    expect(sample().demoState).toMatchObject({ "device.sample_projector.presence": "offline" });
    fireEvent.change(choice("While a macro runs"), { target: { value: "wheel" } });
    expect(sample().showAs).toBe("macro_running");
    expect(sample().project.ui.settings.auto_macro_running).toBe("wheel");
    expect(ownWay("While a macro runs")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Back to normal" }));
    expect(sample().showAs).toBe("normal");
  });

  it("puts an example in the stylesheet, saved with the settings as one edit, and takes it out again", () => {
    const onUpdate = open({}, ".brand { color: red; }\n");
    turnOff("Device away");
    const box = () => within(ownWay("Device away") as HTMLElement);
    fireEvent.click(box().getByRole("button", { name: "Add to stylesheet" }));
    expect(sample().project.ui.custom_css).toContain(".device-offline");
    fireEvent.click(box().getByRole("button", { name: "Remove from stylesheet" }));
    expect(sample().project.ui.custom_css).toBe(".brand { color: red; }\n");
    fireEvent.click(box().getByRole("button", { name: "Add to stylesheet" }));
    save();
    expect(onUpdate).toHaveBeenCalledTimes(1);
    const [settings, css] = onUpdate.mock.calls[0];
    expect(settings.auto_device_away).toBe(false);
    expect(css).toMatch(/^\.brand \{ color: red; \}\n\n\/\* Device away\./);
  });

  it("offers to take the example out when the behavior is turned back on", () => {
    open();
    turnOff("No value yet");
    fireEvent.click(screen.getByRole("button", { name: "Add to stylesheet" }));
    fireEvent.click(choice("No value yet"));
    expect(ownWay("No value yet")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove from stylesheet" }));
    expect(sample().project.ui.custom_css).toBe("");
  });

  it("leaves a changed example alone", () => {
    open({ auto_no_value: false }, "/* No value yet. */\n.no-value { color: gold; }\n");
    expect(within(ownWay("No value yet") as HTMLElement).queryByRole("button", { name: /stylesheet/ })).toBeNull();
    expect(screen.getByText("Your stylesheet has its own version of this.")).toBeTruthy();
  });

  it("knows its example by the mark it styles, once the comment is rewritten too", () => {
    open({ auto_device_away: false }, '/* Projector */\n.device-offline::after { content: "Projector unavailable"; }\n');
    expect(within(ownWay("Device away") as HTMLElement).queryByRole("button", { name: /stylesheet/ })).toBeNull();
    expect(screen.getByText("Your stylesheet has its own version of this.")).toBeTruthy();
  });
});
