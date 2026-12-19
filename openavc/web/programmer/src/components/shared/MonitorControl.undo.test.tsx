import { describe, it, expect, beforeEach, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// Typing in the Monitor form made one undo step per keystroke, and Undo said
// the reading's state key. One edit of a field is now one step, and Undo
// names the reading.

import { MonitorControl } from "./MonitorControl";
import { useMonitorEdits } from "./useMonitorEdits";
import { useProjectStore } from "../../store/projectStore";
import type { MonitorConfig } from "../../api/types";

const KEY = "device.proj.lamp_hours";
const declared = { label: "Lamp Hours", unit: "h", type: "integer" };

function Form() {
  const monitors = useProjectStore((s) => s.project?.monitors ?? []);
  const onChange = useMonitorEdits();
  return (
    <MonitorControl stateKey={KEY} declared={declared} monitors={monitors} onChange={onChange} open />
  );
}

function start(monitor: MonitorConfig) {
  useProjectStore.setState({
    project: { devices: [], macros: [], monitors: [monitor] } as never,
    undoStack: [],
    redoStack: [],
    lastUndoDescription: "",
    debouncedSave: vi.fn(),
  } as never);
  render(<Form />);
}

function type(box: HTMLElement, ...texts: string[]) {
  for (const text of texts) fireEvent.change(box, { target: { value: text } });
}

const monitor = () => useProjectStore.getState().project!.monitors![0];
const store = () => useProjectStore.getState();

describe("the Monitor form's undo", () => {
  beforeEach(() => start({ key: KEY, label: "Lamp Hours", unit: "h", type: "integer" }));

  it("makes one step of typing in a field, which one Undo takes back", () => {
    const box = screen.getByPlaceholderText("Lamp Hours");
    fireEvent.focus(box);
    type(box, "Lamp Hours ", "Lamp Hours 1", "Lamp Hours 1!");
    expect(monitor().label).toBe("Lamp Hours 1!");
    expect(store().undoStack).toHaveLength(1);

    store().undo();
    expect(monitor().label).toBe("Lamp Hours");
  });

  it("names the reading, not its state key", () => {
    const box = screen.getByPlaceholderText("Lamp Hours");
    fireEvent.focus(box);
    type(box, "Lamp");
    store().undo();
    expect(store().lastUndoDescription).toBe("Undo: Rename monitor Lamp Hours");
  });

  it("makes a step of each visit to a field", () => {
    const max = screen.getByPlaceholderText("no maximum");
    fireEvent.focus(max);
    type(max, "2", "20", "200");
    fireEvent.blur(max);
    fireEvent.focus(max);
    type(max, "2000");
    expect(store().undoStack).toHaveLength(2);

    store().undo();
    expect(monitor().normal_max).toBe(200);
  });

  it("makes a step of each field", () => {
    const min = screen.getByPlaceholderText("no minimum");
    const max = screen.getByPlaceholderText("no maximum");
    fireEvent.focus(min);
    type(min, "1", "10");
    fireEvent.focus(max);
    type(max, "9", "90");
    expect(store().undoStack).toHaveLength(2);

    store().undo();
    expect(monitor().normal_min).toBe(10);
    expect(monitor().normal_max).toBeUndefined();
  });

  it("starts a new step after an undo, rather than joining the one before", () => {
    const box = screen.getByPlaceholderText("Lamp Hours");
    fireEvent.focus(box);
    type(box, "A");
    fireEvent.blur(box);
    const max = screen.getByPlaceholderText("no maximum");
    fireEvent.focus(max);
    type(max, "5");
    store().undo();
    type(max, "6");
    expect(store().undoStack).toHaveLength(2);
    store().undo();
    expect(monitor().normal_max).toBeUndefined();
    expect(monitor().label).toBe("A");
  });
});
