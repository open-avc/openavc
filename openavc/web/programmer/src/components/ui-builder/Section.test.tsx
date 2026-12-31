import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { showBindings, useShownBindings } from "../../store/shownBindings";
import { Section } from "./Section";

// A control's actions, brought into view when something points a person at them.

const scrolled = vi.fn();
Element.prototype.scrollIntoView = scrolled;
const draw = (element?: string) => <Section title="Bindings" of={element}>Actions</Section>;

afterEach(() => {
  scrolled.mockReset();
  useShownBindings.setState({ of: null });
});

describe("the actions of a control", () => {
  it("come into view each time they are asked for, opened if they were closed", () => {
    render(draw("mute"));
    act(() => showBindings("mute"));
    expect(scrolled).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Bindings" }));
    expect(screen.queryByText("Actions")).toBeNull();
    act(() => showBindings("mute"));
    expect(scrolled).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Actions")).toBeInTheDocument();
  });

  it("come into view when the control is selected by the same press", () => {
    showBindings("mute");
    const drawn = render(draw("level"));
    expect(scrolled).not.toHaveBeenCalled();
    drawn.rerender(draw("mute"));
    expect(scrolled).toHaveBeenCalledOnce();
  });

  it("stay where they are when nobody asks, as any other heading does", () => {
    render(<>{draw("mute")}{draw()}</>);
    expect(scrolled).not.toHaveBeenCalled();
  });
});
