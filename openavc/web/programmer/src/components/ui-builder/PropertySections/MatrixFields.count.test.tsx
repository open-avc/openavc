import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { ProjectConfig, UIElement } from "../../../api/types";
import { MatrixFields } from "./MatrixFields";

// The Sources and Destinations counts, typed the way a person types them: one
// digit at a time, through numbers that are not the one they mean.

const NAMES = ["Laptop", "PC", "Doc Cam", "Blu-ray", "Signage", "Codec", "Tuner", "Guest"];
const project = { devices: [], macros: [], ui: { pages: [] } } as unknown as ProjectConfig;

let element: UIElement;

function Editor({ first }: { first: UIElement }) {
  const [current, setCurrent] = useState(first);
  element = current;
  return (
    <MatrixFields
      element={current} project={project} macros={[]}
      onChange={(patch) => setCurrent((prev) => ({ ...prev, ...patch }))}
    />
  );
}

const matrix = (id: string, labels: string[]) => ({
  id, type: "matrix",
  matrix_config: { sources: { from: { count: labels.length, labels } }, destinations: { from: { count: 1, labels: ["Main"] } } },
}) as unknown as UIElement;

function sources(): { count: unknown; labels: unknown } {
  const { count, labels } = (element.matrix_config as { sources: { from: { count: unknown; labels: unknown } } }).sources.from;
  return { count, labels };
}

/** The Sources count's own box. */
function countBox(): HTMLInputElement {
  const caption = screen.getByText("Sources", { selector: "label" });
  return caption.parentElement!.querySelector("input")!;
}

function type(...values: string[]) {
  const box = countBox();
  fireEvent.focus(box);
  for (const value of values) fireEvent.change(box, { target: { value } });
  return box;
}

afterEach(cleanup);

describe("a matrix's count, typed", () => {
  it("keeps every label when a longer count passes through a shorter one", () => {
    render(<Editor first={matrix("m", NAMES)} />);
    type("1", "12");
    expect(sources()).toEqual({ count: 12, labels: [...NAMES, "Input 9", "Input 10", "Input 11", "Input 12"] });
  });

  it("keeps the count and the labels when the box is emptied and left", () => {
    render(<Editor first={matrix("m", NAMES)} />);
    fireEvent.blur(type(""));
    expect(sources()).toEqual({ count: 8, labels: NAMES });
    expect(countBox().value).toBe("8");
  });

  it("stays empty while the next number is typed", () => {
    render(<Editor first={matrix("m", NAMES)} />);
    expect(type("").value).toBe("");
  });

  it("cuts the labels to a smaller count, and holds the count to 32", () => {
    render(<Editor first={matrix("m", NAMES)} />);
    type("3");
    expect(sources()).toEqual({ count: 3, labels: NAMES.slice(0, 3) });
    fireEvent.blur(type("40"));
    expect(sources().count).toBe(32);
    expect((sources().labels as string[]).slice(0, 9)).toEqual([...NAMES, "Input 9"]);
  });

  it("leaves a count past 32 alone when the box is only visited", () => {
    const names = Array.from({ length: 64 }, (_, i) => `Port ${i + 1}`);
    render(<Editor first={matrix("m", names)} />);
    fireEvent.blur(type());
    expect(sources()).toEqual({ count: 64, labels: names });
  });

  it("pads from the labels as they are once one of them is edited", () => {
    render(<Editor first={matrix("m", NAMES)} />);
    fireEvent.blur(type("2"));
    fireEvent.change(screen.getByDisplayValue("PC"), { target: { value: "Room PC" } });
    type("3");
    expect(sources()).toEqual({ count: 3, labels: ["Laptop", "Room PC", "Input 3"] });
  });

  it("does not carry one matrix's labels to another", () => {
    const view = render(<Editor key="a" first={matrix("a", NAMES)} />);
    fireEvent.blur(type("1"));
    view.rerender(<Swap from={element} to={matrix("b", ["Laptop"])} />);
    fireEvent.click(screen.getByText("Select the other"));
    type("2");
    expect(sources()).toEqual({ count: 2, labels: ["Laptop", "Input 2"] });
  });
});

function Swap({ from, to }: { from: UIElement; to: UIElement }) {
  const [current, setCurrent] = useState(from);
  element = current;
  return (
    <>
      <MatrixFields
        element={current} project={project} macros={[]}
        onChange={(patch) => setCurrent((prev) => ({ ...prev, ...patch }))}
      />
      <button onClick={() => setCurrent(to)}>Select the other</button>
    </>
  );
}
