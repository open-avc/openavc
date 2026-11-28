import { describe, it, expect } from "vitest";
import { render } from "@testing-library/react";

// The swatch under the Shadow picker draws the shadow the panel draws. A glow
// takes the text colour of the style the panel paints the control with: the
// control's own, else the theme's own default for its type. The stylesheet's
// button-text colour the Properties panel shows as the theme default is not
// that style, so a plain button glows in the panel's default accent.

import type { UIElement } from "../../../api/types";
import { StyleProperties } from "./StyleProperties";

function swatchShadow(style: Record<string, unknown>, themeOwnDefaults?: Record<string, unknown>) {
  const element = { id: "b1", type: "button", style } as unknown as UIElement;
  const { container } = render(
    <StyleProperties
      element={element}
      onChange={() => {}}
      themeDefaults={{ text_color: "#cccccc" }}
      themeOwnDefaults={themeOwnDefaults && { button: themeOwnDefaults }}
    />,
  );
  const swatch = [...container.querySelectorAll<HTMLElement>("div")].find((d) => d.style.boxShadow);
  return swatch?.style.boxShadow ?? null;
}

describe("the shadow swatch", () => {
  it("glows in the control's own text colour", () => {
    expect(swatchShadow({ box_shadow: "glow", text_color: "#ff8800" })).toBe("0 0 12px #ff8800");
  });

  it("glows in the theme's own text colour for the type", () => {
    expect(swatchShadow({ box_shadow: "glow" }, { text_color: "#e0e0e0" })).toBe("0 0 12px #e0e0e0");
  });

  it("glows in the panel's default accent when neither names one", () => {
    expect(swatchShadow({ box_shadow: "glow", text_color: undefined })).toMatch(/^0 0 12px rgba\(33, ?150, ?243, ?0\.5\)$/);
  });

  it("draws a named shadow at the panel's reference size", () => {
    expect(swatchShadow({ box_shadow: "md" })).toMatch(/^0 4px 8px rgba\(0, ?0, ?0, ?0\.3\)$/);
  });

  it("is not drawn for none", () => {
    expect(swatchShadow({ box_shadow: "none" })).toBeNull();
    expect(swatchShadow({})).toBeNull();
  });
});
