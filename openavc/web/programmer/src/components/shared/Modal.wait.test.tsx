import { describe, it, expect } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { Modal } from "./Modal";

// A window with nothing in it to press, which holds everything behind it back
// while something is under way.

const frame = () => act(async () => { await new Promise((resolve) => requestAnimationFrame(() => resolve(null))); });

describe("a window that only waits", () => {
  it("has the focus, and Tab does not take it to what is behind", async () => {
    render(<><button>Behind</button><Modal label="Adding">Adding…</Modal></>);
    await frame();
    const panel = screen.getByRole("dialog", { name: "Adding" });
    expect(panel).toHaveFocus();
    expect(fireEvent.keyDown(panel, { key: "Tab" })).toBe(false);
    expect(fireEvent.keyDown(panel, { key: "Tab", shiftKey: true })).toBe(false);
  });

  it("gives the focus back to what had it", async () => {
    const behind = <button>Behind</button>;
    const drawn = render(<>{behind}</>);
    screen.getByRole("button", { name: "Behind" }).focus();
    drawn.rerender(<>{behind}<Modal label="Adding">Adding…</Modal></>);
    await frame();
    drawn.rerender(<>{behind}</>);
    expect(screen.getByRole("button", { name: "Behind" })).toHaveFocus();
  });
});
