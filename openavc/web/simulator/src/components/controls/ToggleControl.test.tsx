import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { ToggleControl } from "./ToggleControl";
import type { ToggleControlDef } from "../../store/controls.gen";

// A toggle wrote true or false whatever its state key holds, so pressing one
// over a key a device keeps as 1 or 0 left a boolean there. It writes the
// values the control declares, and true and false when it declares none.

function press(control: ToggleControlDef, value: unknown) {
  const onStateChange = vi.fn();
  render(<ToggleControl control={control} state={{ [control.key]: value }} onStateChange={onStateChange} />);
  const button = screen.getByRole("button");
  const shown = button.textContent;
  fireEvent.click(button);
  return { shown, wrote: onStateChange.mock.calls };
}

const PLAIN: ToggleControlDef = { type: "toggle", key: "mute", label: "Mute" };
const NUMBERS: ToggleControlDef = { ...PLAIN, on_value: 1, off_value: 0 };
const WORDS: ToggleControlDef = { ...PLAIN, on_value: "ON", off_value: "OFF" };

describe("a toggle", () => {
  it.each([
    ["a boolean, off", PLAIN, false, "Mute: OFF", true],
    ["a boolean, on", PLAIN, true, "Mute: ON", false],
    ["a key with no value yet", PLAIN, undefined, "Mute: OFF", true],
    ["a number, off", NUMBERS, 0, "Mute: OFF", 1],
    ["a number, on", NUMBERS, 1, "Mute: ON", 0],
    ["a number the device holds as text", NUMBERS, "1", "Mute: ON", 0],
    ["a word, off", WORDS, "OFF", "Mute: OFF", "ON"],
    ["a word, on", WORDS, "ON", "Mute: ON", "OFF"],
    ["a declared pair with no value yet", WORDS, undefined, "Mute: OFF", "ON"],
    ["only an on value, on", { ...PLAIN, on_value: "MUTED" }, "MUTED", "Mute: ON", false],
    ["only an off value, off", { ...PLAIN, off_value: "OPEN" }, "OPEN", "Mute: OFF", true],
  ] as const)("over %s shows it and writes what the key holds", (_name, control, value, shown, wrote) => {
    expect(press(control as ToggleControlDef, value)).toEqual({ shown, wrote: [["mute", wrote]] });
  });
});
