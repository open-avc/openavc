import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";

// The idle dim delay box: the deck never dims on a delay that is not above 0,
// and the plugin's settings check refuses a save that adds one, so the box
// never writes one. A box emptied to retype keeps the saved delay, and one
// left below its floor of 1 second is raised to it.

import { BrightnessEditor } from "./BrightnessEditor";

// Keeps the config each change hands back, as the deck view does.
function Deck({ initial, onConfigChange }: {
  initial: Record<string, unknown>;
  onConfigChange: (config: Record<string, unknown>) => void;
}) {
  const [config, setConfig] = useState(initial);
  return (
    <BrightnessEditor
      owner="layout"
      config={config}
      onConfigChange={(next) => {
        onConfigChange(next);
        setConfig(next);
      }}
    />
  );
}

function renderEditor(idleDim: Record<string, unknown> = { after_seconds: 300, level: 10 }) {
  const onConfigChange = vi.fn();
  render(<Deck initial={{ idle_dim: idleDim }} onConfigChange={onConfigChange} />);
  const box = screen.getByDisplayValue(String(idleDim.after_seconds)) as HTMLInputElement;
  return { box, onConfigChange };
}

function delaysWritten(onConfigChange: ReturnType<typeof vi.fn>) {
  return onConfigChange.mock.calls.map(([c]) => (c.idle_dim as { after_seconds?: unknown }).after_seconds);
}

describe("the idle dim delay box", () => {
  it("writes nothing while emptied, and shows the saved delay again when left", () => {
    const { box, onConfigChange } = renderEditor();
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "" } });
    fireEvent.blur(box);
    expect(onConfigChange).not.toHaveBeenCalled();
    expect(box.value).toBe("300");
  });

  it("writes a delay at or above its floor as it is typed", () => {
    const { box, onConfigChange } = renderEditor();
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "60" } });
    expect(delaysWritten(onConfigChange)).toEqual([60]);
    fireEvent.blur(box);
    expect(delaysWritten(onConfigChange)).toEqual([60]);
  });

  it("never writes 0, and raises a delay below its floor to 1 second when left", () => {
    const { box, onConfigChange } = renderEditor();
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "0" } });
    fireEvent.change(box, { target: { value: "-5" } });
    expect(onConfigChange).not.toHaveBeenCalled();
    fireEvent.blur(box);
    expect(delaysWritten(onConfigChange)).toEqual([1]);
  });

  it("keeps a short delay the deck can use", () => {
    const { box, onConfigChange } = renderEditor();
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "2" } });
    fireEvent.blur(box);
    expect(delaysWritten(onConfigChange)).toEqual([2]);
  });

  it("raises a saved delay of 0 to its floor once the box is left", () => {
    const { box, onConfigChange } = renderEditor({ after_seconds: 0, level: 10 });
    fireEvent.focus(box);
    fireEvent.blur(box);
    expect(delaysWritten(onConfigChange)).toEqual([1]);
  });

  it("keeps the level beside the delay it writes", () => {
    const { box, onConfigChange } = renderEditor({ after_seconds: 300, level: 25 });
    fireEvent.focus(box);
    fireEvent.change(box, { target: { value: "120" } });
    expect(onConfigChange).toHaveBeenLastCalledWith({ idle_dim: { after_seconds: 120, level: 25 } });
  });
});

// A level or delay the deck reads as none shows an empty box: the deck never
// dims, or skips the rule, so no number it does not apply is shown.
describe("a level or delay the deck has none of", () => {
  it("leaves the idle dim's level box empty", () => {
    render(<Deck initial={{ idle_dim: { after_seconds: 60 } }} onConfigChange={vi.fn()} />);
    expect(screen.queryByDisplayValue("10")).toBeNull();
    expect(screen.getByDisplayValue("60")).toBeTruthy();
  });

  it("leaves the idle dim's delay box empty", () => {
    render(<Deck initial={{ idle_dim: { level: 15 } }} onConfigChange={vi.fn()} />);
    expect(screen.queryByDisplayValue("300")).toBeNull();
    expect(screen.getByDisplayValue("15")).toBeTruthy();
  });

  it("writes nothing when the empty delay box is entered and left", () => {
    const onConfigChange = vi.fn();
    render(<Deck initial={{ idle_dim: { level: 15 } }} onConfigChange={onConfigChange} />);
    const box = screen.getAllByRole("spinbutton").find((b) => (b as HTMLInputElement).value === "");
    fireEvent.focus(box!);
    fireEvent.blur(box!);
    expect(onConfigChange).not.toHaveBeenCalled();
  });

  it("leaves a rule's level box empty", () => {
    render(
      <Deck
        initial={{ auto_brightness: [{ when: { key: "var.on", operator: "truthy" } }] }}
        onConfigChange={vi.fn()}
      />
    );
    expect(screen.queryByDisplayValue("70")).toBeNull();
  });
});

// Each brightness rule shows its number, by its place in the list, which is
// how the Stream Deck plugin names it when a device or variable it reads is
// deleted ("Brightness automation, Rule 2").
describe("the brightness rules", () => {
  it("are numbered by their place in the list", () => {
    const reads = { key: "var.night", operator: "truthy" };
    render(<Deck initial={{ auto_brightness: [{ level: 20, when: reads }, { level: 90, when: reads }] }}
      onConfigChange={vi.fn()} />);
    expect(screen.getAllByText(/^Rule \d+$/).map((el) => el.textContent)).toEqual(["Rule 1", "Rule 2"]);
  });
});
