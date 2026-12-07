import { afterEach, describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A macro's and a trigger's Overlap menus offer the project schema's words,
// show a blank or unknown word as the one it runs as, and a macro stores its
// blank as no value: each read from the generated table, not written again.

import { PROJECT_VALUES } from "../../api/projectValues.gen";
import { MACRO_OVERLAP_LABELS, MacroOverlap } from "./MacroOverlap";
import { TRIGGER_OVERLAP_LABELS, TriggerEditor } from "./TriggerEditor";
import { useConnectionStore } from "../../store/connectionStore";
import { useProjectStore } from "../../store/projectStore";
import type { MacroConfig, TriggerConfig } from "../../api/types";

const MACRO = PROJECT_VALUES.MacroConfig.overlap;
const TRIGGER = PROJECT_VALUES.TriggerConfig.overlap;

afterEach(() => {
  useConnectionStore.setState({ connected: false, liveState: {} });
  useProjectStore.setState({ project: null });
});

function choices(select: HTMLSelectElement): string[] {
  return Array.from(select.options).map((option) => option.value).sort();
}

describe("a macro's own Overlap", () => {
  const macro = (overlap?: string): MacroConfig =>
    ({ id: "m", name: "M", steps: [], triggers: [], overlap } as MacroConfig);

  it("offers every word the schema declares, each with its label", () => {
    expect(Object.keys(MACRO_OVERLAP_LABELS).sort()).toEqual([...MACRO.words].sort());
    render(<MacroOverlap macro={macro()} onUpdate={() => {}} />);
    expect(choices(screen.getByRole("combobox") as HTMLSelectElement)).toEqual([...MACRO.words].sort());
  });

  it("shows a blank, and a word it doesn't know, as the one the macro runs as", () => {
    const { unmount } = render(<MacroOverlap macro={macro()} onUpdate={() => {}} />);
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe(MACRO.default);
    unmount();
    render(<MacroOverlap macro={macro("twice")} onUpdate={() => {}} />);
    expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe(MACRO.otherwise);
  });

  it("stores the blank as no value and another word as itself", () => {
    const onUpdate = vi.fn();
    render(<MacroOverlap macro={macro("skip")} onUpdate={onUpdate} />);
    fireEvent.change(screen.getByRole("combobox"), { target: { value: MACRO.default } });
    expect(onUpdate.mock.calls[0][0].overlap).toBeUndefined();
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "queue" } });
    expect(onUpdate.mock.calls[1][0].overlap).toBe("queue");
  });
});

describe("a trigger's Overlap", () => {
  const trigger = (overlap?: string): TriggerConfig =>
    ({ id: "t", type: "startup", enabled: true, overlap } as TriggerConfig);

  function overlapMenu(): HTMLSelectElement {
    fireEvent.click(screen.getByText("Advanced"));
    return screen.getByText("Overlap").parentElement!.querySelector("select")!;
  }

  it("offers every word the schema declares, each with its label", () => {
    expect(Object.keys(TRIGGER_OVERLAP_LABELS).sort()).toEqual([...TRIGGER.words].sort());
    render(<TriggerEditor trigger={trigger()} onChange={() => {}} />);
    expect(choices(overlapMenu())).toEqual([...TRIGGER.words].sort());
  });

  it("shows a blank, and a word it doesn't know, as the one the trigger runs as", () => {
    const { unmount } = render(<TriggerEditor trigger={trigger()} onChange={() => {}} />);
    expect(overlapMenu().value).toBe(TRIGGER.default);
    unmount();
    render(<TriggerEditor trigger={trigger("twice")} onChange={() => {}} />);
    expect(overlapMenu().value).toBe(TRIGGER.otherwise);
  });
});
