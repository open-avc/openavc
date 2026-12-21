import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";
import type { UIElement } from "../../../api/types";
import { LayoutProperties } from "./LayoutProperties";

// The Layout panel states a control's floor as a share of the box it sits in.
// A container with no height has no share to give on that axis: the panel says
// the container is the thing to size, never "height Infinity%".

const led = { id: "led", type: "status_led", label: "Power", parent: "grp" } as unknown as UIElement;

function warning(parentPx: { width: number; height: number }): string {
  const { container } = render(
    <LayoutProperties
      element={led}
      owner="main/landscape/led"
      placement={{ x: 0, y: 0, w: 1, h: 1 }}
      containers={[{ id: "grp", label: "grp" }]}
      parentPx={parentPx}
      orientation="landscape"
      onChangePlacement={() => {}}
      onChange={() => {}}
      onChangeParent={() => {}}
    />,
  );
  return container.textContent ?? "";
}

describe("the Layout panel's floor in a container with no size", () => {
  it("gives the share on the axis the container has, and names the axis it lacks", () => {
    const text = warning({ width: 384, height: 0 });
    expect(text).not.toMatch(/Infinity|NaN/);
    expect(text).toContain("which here is width 7.55% of the container.");
    expect(text).toContain("The container is 0px tall, so nothing in it shows until it has a height.");
  });

  it("gives no share at all in a container with no size", () => {
    const text = warning({ width: 0, height: 0 });
    expect(text).not.toMatch(/Infinity|NaN|which here is/);
    expect(text).toContain("The container is 0px wide and tall, so nothing in it shows until it has a size.");
  });

  it("gives both shares in a container with room", () => {
    const text = warning({ width: 400, height: 300 });
    expect(text).toContain("which here is width 7.25% and height 6.67% of the container.");
    expect(text).not.toContain("The container is 0px");
  });
});
