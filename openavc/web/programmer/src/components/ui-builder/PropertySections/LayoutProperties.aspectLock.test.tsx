import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { Placement, UIElement } from "../../../api/types";
import { LayoutProperties } from "./LayoutProperties";

// An aspect lock is a width over a height in pixels, so a typed side sets the
// other through the size of the box the percentages are of. The same
// conversion a drag on the canvas takes (gestureBoxes.ts).

const PARENT = { width: 1280, height: 800 };
const BOX: Placement = { x: 10, y: 20, w: 20, h: 16 };

function mount(aspectLock: unknown, placement = BOX, parentPx = PARENT) {
  const onChangePlacement = vi.fn();
  const onChange = vi.fn();
  render(
    <LayoutProperties
      element={{ id: "dial", type: "gauge", aspect_lock: aspectLock } as unknown as UIElement}
      owner="main/dial"
      placement={placement}
      containers={[]}
      parentPx={parentPx}
      orientation="landscape"
      onChangePlacement={onChangePlacement}
      onChange={onChange}
      onChangeParent={() => {}}
    />,
  );
  return { onChangePlacement, onChange };
}

/** Types into the field under this label and leaves it. */
function type(label: string, value: string) {
  const field = screen.getByText(label).parentElement!.querySelector("input")!;
  fireEvent.focus(field);
  fireEvent.change(field, { target: { value } });
  fireEvent.blur(field);
}

const last = (heard: ReturnType<typeof vi.fn>) => heard.mock.calls[heard.mock.calls.length - 1][0];

afterEach(cleanup);

describe("a side typed on a control with an aspect lock", () => {
  it("sets the height from the width", () => {
    const { onChangePlacement } = mount(2);
    type("Width (%)", "30");
    expect(last(onChangePlacement)).toEqual({ x: 10, y: 20, w: 30, h: 24 });
  });

  it("sets the width from the height", () => {
    const { onChangePlacement } = mount(2);
    type("Height (%)", "10");
    expect(last(onChangePlacement)).toEqual({ x: 10, y: 20, w: 12.5, h: 10 });
  });

  it("rounds the side it sets to four places, and holds it to no floor", () => {
    const { onChangePlacement } = mount(3);
    type("Width (%)", "1");
    expect(last(onChangePlacement)).toEqual({ x: 10, y: 20, w: 1, h: 0.5333 });
  });

  it("leaves the size alone when a position is typed", () => {
    const { onChangePlacement } = mount(2);
    type("X (%)", "5");
    expect(last(onChangePlacement)).toEqual({ x: 5, y: 20, w: 20, h: 16 });
  });

  it.each([[null], [0], [-1], ["2"]])("sets only the typed side when the lock is %j", (lock) => {
    const { onChangePlacement } = mount(lock);
    type("Width (%)", "30");
    expect(last(onChangePlacement)).toEqual({ x: 10, y: 20, w: 30, h: 16 });
  });
});

describe("the Aspect Lock checkbox", () => {
  it("starts from the shape the box has, in pixels", () => {
    const { onChange } = mount(null);
    fireEvent.click(screen.getByRole("checkbox"));
    expect(last(onChange)).toEqual({ aspect_lock: 2 });
  });

  it("starts from a finite ratio in a box with no height", () => {
    const { onChange } = mount(null, { ...BOX, h: 0 });
    fireEvent.click(screen.getByRole("checkbox"));
    expect(last(onChange)).toEqual({ aspect_lock: 2560000 });
  });

  it("clears the lock when unticked", () => {
    const { onChange } = mount(2);
    fireEvent.click(screen.getByRole("checkbox"));
    expect(last(onChange)).toEqual({ aspect_lock: null });
  });
});
